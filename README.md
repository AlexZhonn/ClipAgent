# AI Video Clipper — Phases 1 and 2

> **New roadmap:** See [PROJECT_PLAN.md](PROJECT_PLAN.md). The current milestone under that plan is **Phase 1 — YouTube Video Ingestion (planned)**. The instructions below describe the existing implementation from the previous local-upload roadmap.

Upload a local video, extract its audio, transcribe speech with word timestamps, select AI highlights, and export selected segments as MP4. The source video remains intact. Upload only videos you own or are authorized to process.

## Requirements

- Python 3.12 or 3.13, FFmpeg and FFprobe on `PATH`
- Node.js 20+ for the React interface
- Internet access on first transcription run to download the configured faster-whisper model (unless already cached)

## Start

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
PYTHONPATH=backend uvicorn clipper.main:app --reload
```

In a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Open the Vite URL (normally `http://localhost:5173`). Choose a video, confirm that you can process it, and upload. After transcription finishes, set start and end times and export. `storage/sources` holds originals, `storage/audio` holds extracted WAV files, `storage/transcripts` holds JSON, and `storage/clips` holds exports. The status, metadata, and clip records live in `storage/clipper.sqlite3`.

For an API-only workflow, `POST /api/videos` accepts multipart fields `file` and `authorized=true`. Poll `GET /api/videos/{id}` until `ready`, read `GET /api/videos/{id}/transcript`, then `POST /api/videos/{id}/clips` with `{"start_time": 1.0, "end_time": 5.0}`. Download from the returned `download_url`.

## Configuration

Copy `.env.example` values into your shell or process environment. `CLIPPER_STORAGE_DIR` sets the local storage path. `CLIPPER_MAX_UPLOAD_BYTES` limits uploads. `CLIPPER_WHISPER_MODEL`, `CLIPPER_WHISPER_DEVICE`, and `CLIPPER_WHISPER_COMPUTE_TYPE` configure faster-whisper. No API key is required for Phase 1.

## Architecture

- FastAPI validates uploads and clip requests. Server-generated IDs determine all storage paths; uploaded filenames are display metadata only.
- FFprobe validates actual audio/video streams and extracts duration and dimensions. FFmpeg commands use argument arrays, with no shell interpolation.
- A local FastAPI background task extracts mono 16 kHz WAV and runs faster-whisper with word timestamps. SQLite tracks status. Transcript JSON is written atomically.
- Export re-encodes the selected range to H.264/AAC MP4 for accurate boundaries and broad playback support.
- The minimal React/TypeScript/Tailwind screen demonstrates upload, processing status, source preview, transcript, range selection, and export.

## Test

```bash
source .venv/bin/activate
pip install pytest httpx
PYTHONPATH=backend pytest -q
cd frontend && npm run build
```

The integration test uses a generated three-second video and a fake transcriber to exercise the rest of the pipeline without downloading a model. A manual run with a spoken video validates the actual faster-whisper model.

## Known limits

- The local background task is tied to the API process. An interrupted job remains queued or processing until re-uploaded. Redis/Celery recovery belongs to a later phase.
- Transcription speed depends on CPU/GPU and model size. The default `tiny` model favors a quick local demonstration over accuracy.
- Caption rendering, reframing, and a timeline editor remain for later phases.
- Local storage has no user accounts or access controls. Run it only on a trusted machine/network.

## Phase 2: AI highlight selection

Configure a Chat Completions compatible provider in the backend environment:

```bash
export CLIPPER_LLM_BASE_URL='https://your-provider.example/v1'
export CLIPPER_LLM_MODEL='your-model-name'
export CLIPPER_LLM_API_KEY='your-key'
PYTHONPATH=backend uvicorn clipper.main:app --reload
```

Use the actual provider URL and model name. A local compatible server can use an HTTP loopback URL and omit the API key. Remote endpoints require HTTPS. The endpoint must support `/chat/completions`, system/user messages, and `response_format: {"type":"json_object"}`. Settings are read from environment variables; `.env` is not loaded automatically. Secrets stay in the backend. No provider is selected by default, and Phase 1 remains usable without one.

After transcription, click **Find highlights**. The transcript is sent to the configured provider only when you request analysis. Defaults are up to five clips, each 30–90 seconds. You can adjust durations (5–180 seconds, minimum setting up to 90) and request up to 20 clips. Review each suggestion and click **Use this range for export**, then **Export segment**. POV text is returned as metadata; it is not yet burned into the video.

API usage:

```bash
curl -X POST "http://localhost:8000/api/videos/VIDEO_ID/highlights" \
  -H 'Content-Type: application/json' \
  -d '{"min_duration":30,"max_duration":90,"max_clips":5}'
curl "http://localhost:8000/api/videos/VIDEO_ID/highlights"
```

POST starts a background job and returns 202. GET reports `not_started`, `processing`, `ready`, or `failed`. Ready results contain `highlights`, `windows_analyzed`, and `rejected_candidates`. Each highlight contains `start_time`, `end_time`, `title`, `pov_text`, `summary`, `engagement_score` (0–100), and `selection_reason`. Regeneration replaces the prior result. Concurrent requests for the same video receive 409. Missing configuration returns 503; invalid options return 422. Provider failures become a failed job that can be retried.

The selection prompt evaluates opening hook, emotion, information value, narrative completeness, standalone context, and audience interest. Transcript content is JSON data in a separate user message, never part of the system instructions. No tools are exposed to the model. Structured model output is still untrusted: validation rejects malformed fields, nonfinite numbers, out-of-range times, invalid durations, and POV text that is not present verbatim in complete transcript segments inside the clip. Titles, summaries, and qualitative scores remain model judgments and should be reviewed against the source; prompt separation is not a guarantee against all prompt injection.

Long transcripts use overlapping windows of at least 300 seconds, overlapping by the maximum clip duration. Each window is limited to 40,000 characters, with at most 100 windows per analysis. Inputs exceeding these limits fail explicitly. Candidates are ranked by engagement, then reduced when temporal overlap exceeds 25% of the shorter clip or selected transcript text is over 90% similar. Returning fewer clips, including none, is valid. SQLite stores the job options, validated results, status, and errors in a new table, preserving existing Phase 1 records.

Analysis uses the existing local background task mechanism. Jobs interrupted by a server restart are not recovered automatically and can remain `processing`; re-upload to start a new job. Provider requests have a configurable timeout (`CLIPPER_LLM_TIMEOUT_SECONDS`, default 90). Calls are sequential with no automatic retries, avoiding unexpected repeated charges. Actual costs, latency, and selection quality depend on the provider and transcript length.

## Phase 2 demonstration and tests

```bash
pip install pytest httpx
PYTHONPATH=backend pytest -q
PYTHONPATH=backend python scripts/demo_phase2.py
cd frontend && npm run build
```

The demo generates a silent synthetic video, injects a fixture transcript and provider response, requests two highlights through the API, and exports one with real FFmpeg. It writes `storage/demo-phase2/demo-result.json` and the selected MP4. This verifies API integration and export without API credentials; it does not measure live model quality or speech recognition. For a live demonstration, configure your provider, upload an authorized spoken video, and use **Find highlights**.

Automated coverage includes malformed model JSON, timestamp/duration validation, quote grounding, prompt/data separation, overlapping windows, ranking/deduplication, persistent jobs, regeneration, duplicate job rejection, provider errors, and the Phase 1 upload/export regression tests.
