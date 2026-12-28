<<<<<<< HEAD
# ClipAgent

A local YouTube clipping studio built with React, FastAPI, SQLite, LangGraph, faster-whisper and FFmpeg. Import an authorized recording, discover highlights, create captioned 1080p clips, refine them in the timeline editor, and download MP4 and SRT files. Local uploads are not supported.

The roadmap implementation and verification status are tracked in [PROJECT_PLAN.md](PROJECT_PLAN.md). The included demo uses synthetic silent video and fixture transcripts; it does not download YouTube content or call a paid provider.

## Start the studio
=======
## Requirements
>>>>>>> 7d8c75390da53e07746517b26bf3f0c50cdd34db

Requirements: Python 3.12, Node.js 20.19+ or 22+, FFmpeg and FFprobe on `PATH`. A Unicode TrueType font is required for subtitles; common system fonts are detected, or set `CLIPPER_FONT_PATH`.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
cd frontend
npm ci
npm run build
cd ..
cp .env.example .env
# Edit .env to configure your provider and optional models.
set -a
source .env
set +a
PYTHONPATH=backend uvicorn clipper.main:app --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000**. FastAPI serves the built studio and API from the same origin. Use one API worker; startup recovery assumes a single process owns the storage directory. The app does not load `.env` automatically.

For frontend development, run `npm run dev` inside `frontend`; Vite proxies `/api` to port 8000. Rebuild after UI changes when using the FastAPI-hosted studio.

After installing dependencies, you can start both development servers from the project root:

```bash
make dev
```

Open **http://127.0.0.1:5173**. The backend runs on port 8000 with automatic code reload and loads `.env` before starting. Press **Ctrl+C** to stop both services. Use `make backend` or `make frontend` to start either service separately, and `make help` to list commands. Ollama must be running separately when configured as your LLM provider.

Configure `CLIPPER_LLM_BASE_URL`, `CLIPPER_LLM_MODEL` and, if needed, `CLIPPER_LLM_API_KEY` for a Chat Completions compatible endpoint with JSON-object responses. No provider is selected by default. Remote endpoints require HTTPS; local loopback endpoints may use HTTP. Credentials stay in the backend. Disable **Automatically find and render highlights** to import and transcribe without an LLM. Whisper may download its model on first use.

For local Ollama, use `CLIPPER_LLM_BASE_URL=http://127.0.0.1:11434/v1`, `CLIPPER_LLM_MODEL=qwen3:4b`, an empty API key, and `CLIPPER_LLM_TIMEOUT_SECONDS=300`. The standard local Ollama endpoint (loopback port 11434, `/v1`) is routed through its native `/api/chat` API with thinking disabled and a JSON schema for highlights. This prevents thinking output or unrelated JSON objects from being treated as highlight results. Restart `make dev` after changing `.env`, then click **Retry workflow** for an existing failed task.

## Workflow

1. Paste a YouTube video URL, or up to ten URLs on separate lines.
2. Confirm that you own or may process the content and that the platform permits downloading it.
3. Preview metadata, or import directly. Automatic mode sends the transcript to the configured provider, selects 30–90 second highlights and renders portrait clips.
4. Watch progress, inspect highlights and transcript, then adjust the selected range, framing, captions and POV text.
5. Render the selection and preview or download it from the gallery. Templates save editing settings; imported recordings and exports survive reloads.

Only single HTTPS YouTube video URLs are accepted (`watch`, `shorts`, `live`, `embed`, or `youtu.be`). Playlist parameters are discarded; playlists and channel pages are not imported. Canonical video IDs provide the cache key. Existing files and transcript results are reused on retry.

Unavailable, private, age-restricted, paid, DRM-protected and unfinished recordings fail with a visible error. No account cookies, browser sessions, credentials or geographic-restriction workarounds are used. A user attestation is required; the software cannot independently establish content rights or platform permission.

## Editing and analysis

- **Video:** 1920×1080 landscape or 1080×1920 portrait, H.264/AAC MP4. Small sources are upscaled; export resolution does not imply additional source detail.
- **Framing:** sample faces across the selection. A crop is centered around the detected face group when the group fits; otherwise the full frame is padded to preserve speakers. No detected face also selects full-frame fitting. Center crop and full-frame fit are explicit alternatives. This is a sampled framing heuristic, not continuous active-speaker tracking.
- **Captions:** real word timestamps drive active-word highlighting. Font size, colors and top/bottom positioning are configurable. Pillow-generated overlays avoid a dependency on FFmpeg's optional libass filters. No user text enters shell or filter expressions. SRT files use the rendered timeline.
- **Text styles:** Vivid uses a bold POV title card, four-word caption phrases, and a bright active-word pill. Phrases stay visible between word timestamps without inventing speech timing. Classic caption bars remain available. The editor includes a typography preview and a transcript that highlights the current spoken word. Existing exports keep their original appearance; render again to apply a new style.
- **POV:** automatic POV and custom overlays must be verbatim quotes from complete transcript segments within the selected interval. Empty POV text is allowed for manual exports. Titles, summaries and scores remain model judgments to review against the source.
- **Silence removal:** speech timestamps define retained ranges with small margins; subtitles are remapped after concatenating those ranges. This removes transcript-defined gaps, not every acoustically silent sample.
- **Translation:** enter a target language to translate captions through the configured provider. Segment timing is preserved. Translated captions use segment timing without invented word alignments or active-word highlighting. Translation accuracy is not guaranteed by structural validation.
- **Scene markers:** sampled HSV histogram changes provide approximate half-second scene boundaries. Selecting a marker sets a new timeline range.
- **Scoring:** configure duration/count and minimum engagement score in the UI. The API also supports six relative scoring weights: opening hook, emotional engagement, information value, narrative completeness, standalone context and audience relevance.

When a model selects a moment shorter than the minimum clip duration, highlight selection adds surrounding complete transcript segments to meet the requested duration bounds. The final range must still contain the exact quoted text and pass score and duplicate checks. Empty results now distinguish missing transcripts, short source videos, no model suggestions, and rejected suggestions with reason counts.

Transcription detects language, validates segment/word timestamps and persists structured JSON. Suitable downloaded English caption sidecars are reused only if they contain genuine word offsets; ordinary sentence-only captions fall back to Whisper. Other source languages are transcribed by Whisper. Sources are limited to four hours and 2 GiB by default; manual exports are limited to ten minutes.

## Optional models and live capture

Install `backend/requirements-advanced.txt` for the optional integrations:

- Set `CLIPPER_FACE_MODEL_PATH` to a locally provisioned MediaPipe face-detector model. Without it, OpenCV's bundled frontal-face detector is used. See the [official MediaPipe setup](https://developers.google.com/edge/mediapipe/solutions/vision/face_detector?tab=Python).
- Set `CLIPPER_DIARIZATION_MODEL=pyannote/speaker-diarization-community-1` and `HF_TOKEN` after obtaining access and accepting the model provider's terms. Speaker labels are assigned by maximum temporal overlap, including per-word labels. They identify anonymous speaker clusters, not real-world identities. See the [official pyannote instructions](https://github.com/pyannote/pyannote-audio). Keep this setting empty to skip diarization.

**Live capture** records 30–300 seconds near the current live edge, then transcribes and optionally runs automatic editing. **Finish capture now** completes the capture after the current segment and processes what has arrived. Only public, unencrypted, multiplexed MPEG-TS HLS formats are supported. Encrypted streams, fragmented-MP4 HLS and formats without a combined audio/video stream are rejected. Capture is bounded, not continuous unattended monitoring. An interrupted capture must be started again; a partially completed capture is never silently treated as a complete recording.

## Persistence and recovery

LangGraph checkpoints the sequence:

`Ingestion → Transcription → Highlight detection → Content evaluation → Caption generation → POV generation → Rendering → Quality validation`

SQLite stores job status, options and checkpoints. **Retry workflow** resumes the failed node with its original settings. Completed nodes are skipped; deterministic clip IDs prevent duplicate exports after a render retry. Up to two clips render in parallel. Local work is limited to two processing jobs and two render operations per process.

Transient `OSError`/`TimeoutError` failures inside graph nodes get at most two attempts. Provider errors are surfaced for an explicit retry rather than automatically repeating potentially billable requests. A process restart marks unfinished jobs as failed and recoverable. It does not automatically launch them. If a provider request succeeded immediately before a crash but its checkpoint was not committed, a retry can repeat that request; external calls are not exactly-once.

Sources, extracted audio, transcripts and completed clips remain under `CLIPPER_STORAGE_DIR`. Scratch render directories are removed after rendering and on startup. Downloads/audio/transcripts are promoted from staging files after successful completion. There is no automatic eviction of completed user media; storage grows until the owner removes old data while the server is stopped. Back up the whole storage directory with the server stopped.

## API

Interactive API schema: **http://127.0.0.1:8000/docs**.

| Operation | Endpoint |
| --- | --- |
| Service/configuration status | `GET /api/health` |
| Preview metadata | `POST /api/videos/metadata` |
| Import / list recordings | `POST /api/videos`, `GET /api/videos` |
| Batch import | `POST /api/batch` |
| Progress / source / transcript | `GET /api/videos/{id}`, `.../source`, `.../transcript` |
| Retry ingestion/transcription | `POST /api/videos/{id}/retry` |
| Start/resume or inspect automatic workflow | `POST /api/videos/{id}/workflow`, `GET /api/videos/{id}/workflow` |
| Generate / inspect highlights | `POST /api/videos/{id}/highlights`, `GET /api/videos/{id}/highlights` |
| Render / list clips | `POST /api/videos/{id}/clips`, `GET /api/videos/{id}/clips` |
| Download MP4 / SRT | `GET /api/clips/{id}/download`, `.../subtitles` |
| Detect scene changes | `POST /api/videos/{id}/scenes` |
| Save / list templates | `POST /api/templates`, `GET /api/templates` |
| Start / finish bounded live capture | `POST /api/streams`, `POST /api/streams/{id}/stop` |

Example import body:

```json
{"url":"https://www.youtube.com/watch?v=VIDEO_ID_HERE","authorized":true,"download_permitted":true,"automatic":true}
```

The ID in that example is a placeholder; use an actual eleven-character YouTube video ID. Missing provider configuration returns 503 before an automatic import starts. Invalid input returns 422, missing records 404, and conflicting/running jobs 409. A completed automatic workflow is not regenerated by the same POST; regenerate individual highlights or create new manual exports instead.

Example manual export body:

```json
{"start_time":30,"end_time":75,"aspect":"portrait","framing":"smart","subtitles":true,"active_word":true,"pov_text":"","font_size":54,"remove_silence":false}
```

## Tests and offline demo

```bash
source .venv/bin/activate
pip install -r backend/requirements-dev.txt
PYTHONPATH=backend pytest -q
PYTHONPATH=backend python scripts/demo.py
cd frontend
npm run build
PLAYWRIGHT_BROWSERS_PATH=../.playwright npx playwright install chromium
PLAYWRIGHT_BROWSERS_PATH=../.playwright npm run test:e2e
```

<<<<<<< HEAD
The demo generates a silent test-pattern video, fixture transcript and fixture LLM response. It exercises the actual API, checkpointed workflow, FFmpeg renderer and export validation to create two captioned portrait clips in `storage/demo`. View its gallery with:

```bash
PYTHONPATH=backend python scripts/demo.py --serve --port 8010
```

Open **http://127.0.0.1:8010** and choose **Synthetic studio demo**. The demo server uses fixture providers for every import and must not be mistaken for the real YouTube/provider integration.

The browser test starts its own fixture server on port 8011, checks import errors, selects highlights, renders/downloads a real MP4, saves templates, restores recording history and verifies a mobile layout. Screenshots are saved under `storage/browser-test`. Backend tests cover URL/network guards, restrictions, cache reuse, retries, validation, translation structure, anonymous speaker assignment, live playlist restrictions, checkpoint recovery and real media rendering.

## Deployment and validation limits

This is a single-user local application, without authentication or multi-tenant isolation. Bind to loopback. Redis/Celery, distributed workers, continuous stream monitoring and hosted production hardening are beyond this local implementation.

YouTube traffic is constrained to allowlisted HTTPS infrastructure with public-address DNS checks on requests and redirects; user URLs are reduced to canonical video IDs. Environment proxies are disabled for that traffic. FFmpeg uses argument arrays. Transcripts and model output are untrusted data; output validation is still required even with prompt separation. The downloader uses a guarded yt-dlp networking adapter, so test ingestion when changing its pinned version.

Automated validation uses synthetic media and injected transcription/LLM responses. A real authorized YouTube download, actual Whisper/LLM quality, MediaPipe model inference, pyannote diarization, and a real live stream still require acceptance testing with the user's media, credentials and model assets. They are not represented as tested by the offline demo.
=======
The integration test uses a generated three-second video and a fake transcriber to exercise the rest of the pipeline without downloading a model. A manual run with a spoken video validates the actual faster-whisper model.

## Known limits

- The local background task is tied to the API process. An interrupted job remains queued or processing until re-uploaded. Redis/Celery recovery belongs to a later phase.
- Transcription speed depends on CPU/GPU and model size. The default `tiny` model favors a quick local demonstration over accuracy.
- Caption rendering, reframing, and a timeline editor remain for later phases.
- Local storage has no user accounts or access controls. Run it only on a trusted machine/network.
>>>>>>> 7d8c75390da53e07746517b26bf3f0c50cdd34db
