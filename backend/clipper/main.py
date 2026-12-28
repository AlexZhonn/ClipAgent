import json
import logging
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from threading import BoundedSemaphore
from typing import Any, Callable

from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from clipper.config import Settings
from clipper.database import Database
from clipper.services.advanced import translate_captions, detect_scenes, diarize
from clipper.services.editing import EditOptions, TrimRequest, render_clip, grounded_pov
from clipper.services.highlight import HighlightOptions, generate_highlights
from clipper.services.llm import CompatibleProvider, CompletionProvider, LLMError
from clipper.services.media import MediaError, extract_audio, probe_video
from clipper.services.transcription import transcribe, validate_transcript, from_json3
from clipper.services.youtube import YouTubeSource, IngestionError, youtube_url
from clipper.services.live import LiveSource
from clipper.services.workflow import run_workflow

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s %(message)s')
logger = logging.getLogger('clipper')


class IngestRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    url: str = Field(min_length=1, max_length=2048)
    authorized: bool
    download_permitted: bool
    automatic: bool = True


class LiveRequest(IngestRequest):
    capture_seconds: int = Field(default=120, ge=30, le=300)


class BatchRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    urls: list[str] = Field(min_length=1, max_length=10)
    authorized: bool
    download_permitted: bool
    automatic: bool = True


class WorkflowOptions(BaseModel):
    model_config = ConfigDict(extra='forbid')
    highlights: HighlightOptions = Field(default_factory=HighlightOptions)
    editing: EditOptions = Field(default_factory=lambda: EditOptions(aspect='portrait'))


class TemplateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=60, pattern=r'^[\w -]+$')
    options: EditOptions


def create_app(settings: Settings | None = None,
               transcriber: Callable[[Path, Settings], dict[str, Any]] = transcribe,
               highlight_provider: CompletionProvider | None = None,
               youtube_source: Any | None = None,
               live_source: Any | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    root = settings.storage_dir.resolve()
    for directory in ('sources', 'audio', 'transcripts', 'clips'):
        (root / directory).mkdir(parents=True, exist_ok=True)
    db = Database(root / 'clipper.sqlite3')
    db.initialize_ingestion()
    source_provider = youtube_source or YouTubeSource(settings)
    worker_slots = BoundedSemaphore(2)
    render_slots = BoundedSemaphore(2)

    @asynccontextmanager
    async def lifespan(app):
        db.recover_interrupted()
        # Interrupted render scratch files contain only derived data.
        import shutil
        for folder in (root / 'clips').glob('render-*'):
            if folder.is_dir():
                shutil.rmtree(folder)
        for pattern in ('*.download.mp4', '*.capture.mp4', '*.part', '*.ytdl'):
            for scratch in (root / 'sources').glob(pattern):
                scratch.unlink(missing_ok=True)
        for scratch in (root / 'audio').glob('*.tmp.wav'):
            scratch.unlink(missing_ok=True)
        for folder in (root / 'sources').glob('*.live'):
            if folder.is_dir():
                shutil.rmtree(folder)
        yield

    app = FastAPI(title='YouTube AI Video Clipper', lifespan=lifespan)

    def provider() -> CompletionProvider:
        try:
            return highlight_provider or CompatibleProvider(settings)
        except LLMError as exc:
            raise HTTPException(503, str(exc)) from None

    def video_or_404(video_id: str) -> dict:
        video = db.get_video(video_id)
        if video is None:
            raise HTTPException(404, 'Video not found')
        return video

    def public_video(video: dict) -> dict:
        return {key: video[key] for key in ('id', 'original_name', 'status', 'metadata', 'error', 'created_at', 'stage', 'progress')}

    def transcript_for(video_id: str) -> dict:
        path = root / 'transcripts' / f'{video_id}.json'
        if not path.is_file():
            raise HTTPException(409, 'Transcript is not ready')
        return json.loads(path.read_text(encoding='utf-8'))

    def ingest(video_id: str) -> None:
        video = video_or_404(video_id)
        source_path = Path(video['source_path'])
        db.set_status(video_id, 'processing')
        if source_path.is_file():
            probe_video(source_path)
            return
        try:
            db.progress(video_id, 'metadata', 2)
            metadata = source_provider.metadata(video['metadata']['url'])
            db.update_metadata(video_id, metadata)
            db.progress(video_id, 'downloading', 5)
            staging = source_path.with_suffix('.download.mp4')
            metadata = source_provider.download(metadata['url'], staging,
                lambda value: db.progress(video_id, 'downloading', value))
            os.replace(staging, source_path)
            db.update_metadata(video_id, metadata)
        except Exception:
            source_path.unlink(missing_ok=True)
            source_path.with_suffix('.download.mp4').unlink(missing_ok=True)
            raise

    def transcription(video_id: str) -> None:
        video = video_or_404(video_id)
        source_path = Path(video['source_path'])
        audio_path = root / 'audio' / f'{video_id}.wav'
        transcript_path = root / 'transcripts' / f'{video_id}.json'
        temporary = transcript_path.with_suffix('.json.tmp')
        if not transcript_path.is_file():
            try:
                if not audio_path.is_file():
                    db.progress(video_id, 'extracting_audio', 45)
                    audio_staging = audio_path.with_suffix('.tmp.wav')
                    try:
                        extract_audio(source_path, audio_staging)
                        os.replace(audio_staging, audio_path)
                    finally:
                        audio_staging.unlink(missing_ok=True)
                db.progress(video_id, 'transcribing', 55)
                captions = sorted(source_path.parent.glob(source_path.stem + '.*.json3'))
                transcript = next((result for caption in captions if (result := from_json3(caption, video['metadata']['duration']))), None)
                transcript = transcript or transcriber(audio_path, settings)
                validate_transcript(transcript, video['metadata']['duration'])
                if settings.diarization_model:
                    db.progress(video_id, 'diarizing', 85)
                    transcript = diarize(audio_path, transcript, settings.diarization_model, settings.hf_token)
                transcript['video_id'] = video_id
                temporary.write_text(json.dumps(transcript, ensure_ascii=False, indent=2), encoding='utf-8')
                os.replace(temporary, transcript_path)
            except Exception:
                audio_path.unlink(missing_ok=True)
                temporary.unlink(missing_ok=True)
                raise
        db.progress(video_id, 'ready', 100)
        db.set_status(video_id, 'ready')

    def safe_error(exc: Exception) -> str:
        return str(exc) if isinstance(exc, (IngestionError, LLMError)) else 'Processing failed; verify dependencies and retry'

    def process(video_id: str) -> None:
        with worker_slots:
            try:
                ingest(video_id)
                transcription(video_id)
                logger.info(json.dumps({'event': 'video_ready', 'video_id': video_id}))
            except Exception as exc:
                db.set_status(video_id, 'failed', safe_error(exc))
                logger.error(json.dumps({'event': 'video_failed', 'video_id': video_id, 'error_type': type(exc).__name__}))

    def render(video_id: str, request: TrimRequest, clip_id: str | None = None) -> dict:
        video = video_or_404(video_id)
        if video['status'] != 'ready':
            raise HTTPException(409, 'Video processing is not complete')
        if request.end_time > video['metadata']['duration'] + .05:
            raise HTTPException(422, 'end_time exceeds video duration')
        transcript = transcript_for(video_id)
        if not grounded_pov(request.pov_text, transcript, request.start_time, request.end_time):
            raise HTTPException(422, 'POV text must be a verbatim quote from complete transcript segments inside this clip')
        clip_id = clip_id or uuid.uuid4().hex
        destination = root / 'clips' / f'{clip_id}.mp4'
        if not db.get_clip(clip_id) or not destination.is_file():
            try:
                with render_slots:
                    render_clip(Path(video['source_path']), destination, transcript, request,
                                translator=lambda captions, language: translate_captions(captions, language, provider()))
                db.add_clip(clip_id, video_id, request.start_time, request.end_time, destination)
            except Exception:
                destination.unlink(missing_ok=True)
                destination.with_suffix('.srt').unlink(missing_ok=True)
                raise
        return {'id': clip_id, 'video_id': video_id, 'start_time': request.start_time,
                'end_time': request.end_time, 'download_url': f'/api/clips/{clip_id}/download',
                'subtitles_url': f'/api/clips/{clip_id}/subtitles'}

    def automatic(video_id: str) -> None:
        with worker_slots:
            job = db.get_workflow(video_id)
            options = WorkflowOptions.model_validate(job['options'])
            thread_id = job['thread_id']

            def run_ingestion(state):
                ingest(video_id)
                return {}

            def run_transcription(state):
                transcription(video_id)
                return {}

            def detection(state):
                result = generate_highlights(transcript_for(video_id), video_or_404(video_id)['metadata']['duration'],
                                             options.highlights, provider())
                db.claim_highlights(video_id, options.highlights.model_dump())
                db.finish_highlights(video_id, result=result)
                return {'highlights': result['highlights']}

            def evaluation(state):
                # Selection already applies grounding, bounds, score and overlap validation.
                return {'highlights': [item for item in state['highlights'] if grounded_pov(
                    item['pov_text'], transcript_for(video_id), item['start_time'], item['end_time'])]}

            def captions(state):
                validate_transcript(transcript_for(video_id), video_or_404(video_id)['metadata']['duration'])
                return {}

            def pov(state):
                if options.editing.pov_text:
                    raise ValueError('Automatic clips use grounded per-highlight POV text; custom POV belongs in the timeline editor')
                return {}

            def rendering(state):
                def one(index_item):
                    index, item = index_item
                    clip_id = uuid.uuid5(uuid.NAMESPACE_URL, f'{thread_id}:{index}').hex
                    request = TrimRequest(**{**options.editing.model_dump(), 'pov_text': item['pov_text']},
                                          start_time=item['start_time'], end_time=item['end_time'])
                    return render(video_id, request, clip_id)['id']
                with ThreadPoolExecutor(max_workers=2) as executor:
                    ids = list(executor.map(one, enumerate(state['highlights'])))
                return {'clip_ids': ids}

            def quality(state):
                for clip_id in state['clip_ids']:
                    probe_video(Path(db.get_clip(clip_id)['path']))
                return {}

            try:
                run_workflow(root / 'workflow-checkpoints.sqlite3', thread_id, video_id,
                    dict(zip(['ingestion', 'transcription', 'highlight_detection', 'content_evaluation',
                              'caption_generation', 'pov_generation', 'video_rendering', 'quality_validation'],
                             [run_ingestion, run_transcription, detection, evaluation, captions, pov, rendering, quality])),
                    lambda stage: db.workflow_status(video_id, 'processing', stage))
                db.workflow_status(video_id, 'ready', 'complete')
            except Exception as exc:
                job = db.get_workflow(video_id)
                db.workflow_status(video_id, 'failed', job['stage'], safe_error(exc))
                if video_or_404(video_id)['status'] != 'ready':
                    db.set_status(video_id, 'failed', safe_error(exc))
                logger.error(json.dumps({'event': 'workflow_failed', 'video_id': video_id, 'stage': job['stage'], 'error_type': type(exc).__name__}))

    def authorize(request) -> None:
        if not request.authorized or not request.download_permitted:
            raise HTTPException(400, 'Confirm ownership or permission and that downloading is permitted by the platform')

    def canonical_url(url: str) -> tuple[str, str]:
        try:
            return youtube_url(url)
        except IngestionError as exc:
            raise HTTPException(422, str(exc)) from None

    def submit(request: IngestRequest, tasks: BackgroundTasks) -> dict:
        authorize(request)
        youtube_id, url = canonical_url(request.url)
        if request.automatic:
            provider()  # Fail before any media work if automatic editing is unconfigured.
        video_id = uuid.uuid4().hex
        video, created = db.claim_ingestion(video_id, youtube_id, url, root / 'sources' / f'{video_id}.mp4')
        video_id = video['id']
        if request.automatic and (created or video['status'] in {'ready', 'failed'}):
            if db.claim_workflow(video_id, uuid.uuid4().hex, WorkflowOptions().model_dump()):
                tasks.add_task(automatic, video_id)
        elif created:
            tasks.add_task(process, video_id)
        return {**public_video(video), 'cached': not created}

    @app.get('/api/health')
    def health() -> dict:
        return {'status': 'ok', 'automatic_configured': bool(highlight_provider or settings.llm_model and settings.llm_base_url)}

    @app.post('/api/videos/metadata')
    def preview_metadata(request: IngestRequest) -> dict:
        authorize(request)
        _, url = canonical_url(request.url)
        try:
            return source_provider.metadata(url)
        except IngestionError as exc:
            raise HTTPException(422, str(exc)) from None

    @app.post('/api/videos', status_code=202)
    def ingest_video(request: IngestRequest, background_tasks: BackgroundTasks) -> dict:
        return submit(request, background_tasks)

    @app.post('/api/batch', status_code=202)
    def batch(request: BatchRequest, background_tasks: BackgroundTasks) -> list[dict]:
        authorize(request)
        # Validate the whole batch before inserting any jobs.
        urls = list(dict.fromkeys(canonical_url(url)[1] for url in request.urls))
        if request.automatic:
            provider()
        return [submit(IngestRequest(url=url, authorized=True, download_permitted=True,
                                     automatic=request.automatic), background_tasks) for url in urls]

    def capture_live(video_id: str, request: LiveRequest) -> None:
        try:
            with worker_slots:
                db.set_status(video_id, 'processing')
                db.progress(video_id, 'capturing_live', 0)
                source_path = Path(video_or_404(video_id)['source_path'])
                capture_path = source_path.with_suffix('.capture.mp4')
                metadata = (live_source or LiveSource(settings)).capture(
                    request.url, capture_path, request.capture_seconds,
                    lambda value: db.progress(video_id, 'capturing_live', value),
                    lambda: db.livestream_stopped(video_id))
                os.replace(capture_path, source_path)
                db.update_metadata(video_id, metadata)
                db.livestream_status(video_id, 'ready')
            if request.automatic:
                db.claim_workflow(video_id, uuid.uuid4().hex, WorkflowOptions().model_dump())
                automatic(video_id)
            else:
                process(video_id)
        except Exception as exc:
            Path(video_or_404(video_id)['source_path']).with_suffix('.capture.mp4').unlink(missing_ok=True)
            db.set_status(video_id, 'failed', safe_error(exc))
            db.livestream_status(video_id, 'failed')

    @app.post('/api/streams', status_code=202)
    def start_stream(request: LiveRequest, background_tasks: BackgroundTasks) -> dict:
        authorize(request)
        _, url = canonical_url(request.url)
        if request.automatic:
            provider()
        video_id = uuid.uuid4().hex
        db.add_video(video_id, 'Live capture', root / 'sources' / f'{video_id}.mp4',
                     {'url': url, 'duration': 0, 'width': 0, 'height': 0})
        db.add_livestream(video_id)
        background_tasks.add_task(capture_live, video_id, request)
        return public_video(video_or_404(video_id))

    @app.post('/api/streams/{video_id}/stop')
    def stop_stream(video_id: str) -> dict:
        video_or_404(video_id)
        if not db.stop_livestream(video_id):
            raise HTTPException(409, 'No active capture for this video')
        return {'status': 'stopping', 'video_id': video_id}

    @app.get('/api/videos')
    def list_videos() -> list[dict]:
        return [public_video(video) for video in db.list_videos()]

    @app.get('/api/videos/{video_id}')
    def get_video(video_id: str) -> dict:
        return public_video(video_or_404(video_id))

    @app.post('/api/videos/{video_id}/retry', status_code=202)
    def retry(video_id: str, background_tasks: BackgroundTasks) -> dict:
        video_or_404(video_id)
        live = db.get_livestream(video_id)
        if live and live['status'] != 'ready':
            raise HTTPException(409, 'Interrupted live capture must be started again')
        workflow = db.get_workflow(video_id)
        if workflow['status'] in {'processing', 'queued'}:
            raise HTTPException(409, 'The automatic workflow is already running')
        if not db.retry_video(video_id):
            raise HTTPException(409, 'Only failed jobs can be retried')
        background_tasks.add_task(process, video_id)
        return public_video(video_or_404(video_id))

    @app.get('/api/videos/{video_id}/workflow')
    def workflow(video_id: str) -> dict:
        video_or_404(video_id)
        return db.get_workflow(video_id)

    @app.post('/api/videos/{video_id}/workflow', status_code=202)
    def start_workflow(video_id: str, options: WorkflowOptions, background_tasks: BackgroundTasks) -> dict:
        video = video_or_404(video_id)
        live = db.get_livestream(video_id)
        if live and live['status'] != 'ready':
            raise HTTPException(409, 'Interrupted live capture must be started again')
        provider()
        if video['status'] in {'queued', 'processing'} and db.get_workflow(video_id)['status'] == 'not_started':
            raise HTTPException(409, 'Wait for ingestion to complete')
        if options.editing.pov_text:
            raise HTTPException(422, 'Automatic clips use per-highlight POV text')
        if not db.claim_workflow(video_id, uuid.uuid4().hex, options.model_dump()):
            raise HTTPException(409, 'Workflow is already running or complete')
        background_tasks.add_task(automatic, video_id)
        return db.get_workflow(video_id)

    @app.get('/api/videos/{video_id}/source')
    def get_source(video_id: str) -> FileResponse:
        video = video_or_404(video_id)
        if not Path(video['source_path']).is_file():
            raise HTTPException(409, 'Source is not available yet')
        return FileResponse(video['source_path'])

    @app.get('/api/videos/{video_id}/transcript')
    def get_transcript(video_id: str) -> dict:
        video_or_404(video_id)
        return transcript_for(video_id)

    def analyze(video_id: str, options: HighlightOptions, llm: CompletionProvider) -> None:
        try:
            result = generate_highlights(transcript_for(video_id), video_or_404(video_id)['metadata']['duration'], options, llm)
            db.finish_highlights(video_id, result=result)
        except Exception as exc:
            db.finish_highlights(video_id, error=safe_error(exc))

    @app.post('/api/videos/{video_id}/highlights', status_code=202)
    def start_highlights(video_id: str, options: HighlightOptions, background_tasks: BackgroundTasks) -> dict:
        video = video_or_404(video_id)
        if video['status'] != 'ready':
            raise HTTPException(409, 'Transcript must be ready before highlight analysis')
        if db.get_workflow(video_id)['status'] in {'queued', 'processing'}:
            raise HTTPException(409, 'Automatic analysis is already running')
        llm = provider()
        if not db.claim_highlights(video_id, options.model_dump()):
            raise HTTPException(409, 'Highlight analysis is already running for this video')
        background_tasks.add_task(analyze, video_id, options, llm)
        return db.get_highlights(video_id)

    @app.get('/api/videos/{video_id}/highlights')
    def get_highlights(video_id: str) -> dict:
        video_or_404(video_id)
        return db.get_highlights(video_id)

    @app.post('/api/videos/{video_id}/clips', status_code=201)
    def create_clip(video_id: str, request: TrimRequest) -> dict:
        try:
            return render(video_id, request)
        except LLMError as exc:
            raise HTTPException(502, str(exc)) from None
        except MediaError:
            raise HTTPException(500, 'Rendering failed. Check FFmpeg, OpenCV and CLIPPER_FONT_PATH, then retry.') from None

    @app.get('/api/videos/{video_id}/clips')
    def list_clips(video_id: str) -> list[dict]:
        video_or_404(video_id)
        return [{key: value for key, value in clip.items() if key != 'path'} |
                {'download_url': f"/api/clips/{clip['id']}/download", 'subtitles_url': f"/api/clips/{clip['id']}/subtitles"}
                for clip in db.list_clips(video_id)]

    @app.get('/api/clips/{clip_id}/subtitles')
    def subtitles(clip_id: str) -> FileResponse:
        clip = db.get_clip(clip_id)
        if clip is None or not Path(clip['path']).with_suffix('.srt').is_file():
            raise HTTPException(404, 'Subtitles not found')
        return FileResponse(Path(clip['path']).with_suffix('.srt'), media_type='application/x-subrip', filename=f'{clip_id}.srt')

    @app.get('/api/clips/{clip_id}/download')
    def download_clip(clip_id: str) -> FileResponse:
        clip = db.get_clip(clip_id)
        if clip is None or not Path(clip['path']).is_file():
            raise HTTPException(404, 'Clip not found')
        return FileResponse(clip['path'], media_type='video/mp4', filename=f'clip-{clip_id}.mp4')

    @app.post('/api/videos/{video_id}/scenes')
    def scenes(video_id: str) -> dict:
        video = video_or_404(video_id)
        if video['status'] != 'ready':
            raise HTTPException(409, 'Source must be ready')
        cached = root / 'transcripts' / f'{video_id}.scenes.json'
        if cached.is_file():
            return json.loads(cached.read_text())
        result = {'scenes': detect_scenes(Path(video['source_path']))}
        temporary = cached.with_suffix('.tmp')
        temporary.write_text(json.dumps(result))
        os.replace(temporary, cached)
        return result

    @app.get('/api/templates')
    def templates() -> list[dict]:
        return db.list_templates()

    @app.post('/api/templates', status_code=201)
    def save_template(request: TemplateRequest) -> dict:
        db.save_template(request.name, request.options.model_dump())
        return request.model_dump()

    frontend = Path(__file__).resolve().parents[2] / 'frontend' / 'dist'
    if frontend.is_dir():
        from fastapi.staticfiles import StaticFiles
        app.mount('/', StaticFiles(directory=frontend, html=True), name='studio')
    return app


app = create_app()
