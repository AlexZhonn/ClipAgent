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
