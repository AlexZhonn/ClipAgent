# YouTube AI Video Clipping Agent

> **CURRENT STATUS: Roadmap implementation complete for the local application; final integration acceptance remains environment-dependent.**
>
> The YouTube-only workflow, transcription, highlight detection, editing studio, checkpointed orchestration and bounded advanced features are implemented. Local uploads have been removed. Automated verification uses synthetic media and fixture model responses; real YouTube access and model quality have not been certified by those tests.
>
> See [README.md](README.md) for setup, API contracts, architecture, limits and optional model configuration. The completion record below distinguishes implemented behavior from live acceptance checks.

## 1. Project Objective

Build an AI-powered video clipping application that automatically transforms long-form YouTube interviews, podcasts, and livestream recordings into engaging short-form videos.

Users should only need to provide a YouTube URL. The system handles the entire processing pipeline automatically.

## 2. User Workflow

1. Paste a YouTube URL.
2. Retrieve video metadata and authorized source media.
3. Transcribe the video.
4. Identify engaging moments using an LLM.
5. Automatically generate multiple clips.
6. Generate synchronized subtitles and POV text.
7. Preview and customize generated clips.
8. Export as MP4.

**Do not implement local video uploads.**

## 3. Tech Stack

- Frontend: React + TypeScript + Tailwind CSS
- Backend: Python + FastAPI
- YouTube ingestion: yt-dlp
- Video processing: FFmpeg
- Transcription: faster-whisper
- AI orchestration: LangGraph
- LLM: configurable provider
- Face tracking: OpenCV + MediaPipe
- Database: SQLite
- Background processing: local worker initially, Redis + Celery later

## 4. Phase 1 — YouTube Video Ingestion

**Status: Implemented and tested with an injected YouTube source. Real authorized download acceptance remains pending.**

- Accept and validate YouTube URLs.
- Retrieve video metadata, duration, thumbnail, and title.
- Support regular videos, podcasts, and completed livestream recordings.
- Retrieve media only when authorized and permitted.
- Extract audio using FFmpeg.
- Track processing progress.
- Cache previously processed videos.
- Handle unavailable, private, restricted, and unsupported videos gracefully.
- Do not bypass access controls or download restrictions.

## 5. Phase 2 — Transcription

- Transcribe audio using faster-whisper.
- Generate word-level timestamps.
- Automatically detect spoken language.
- Store structured transcripts.
- Reuse authorized existing captions when suitable.
- Support long-form videos.

## 6. Phase 3 — AI Highlight Detection

Use an LLM to analyze transcripts and identify engaging segments.

Evaluate each segment based on:

- Opening hook
- Emotional engagement
- Information value
- Narrative completeness
- Standalone context
- Audience relevance

Return structured JSON containing:

- `start_time`
- `end_time`
- `title`
- `pov_text`
- `summary`
- `engagement_score`
- `selection_reason`

Generate clips between 30 and 90 seconds by default.

Validate timestamps and minimize overlapping clips.

Treat transcript content as untrusted data, not instructions.

## 7. Phase 4 — Automatic Video Editing

Implement:

- Automatic video trimming
- 16:9 landscape output
- 9:16 portrait output
- Face detection and smart cropping
- Multiple-speaker framing
- Dynamic subtitles
- Active-word highlighting
- Customizable POV text overlays
- Automatic text positioning
- 1080p MP4 export

POV text must accurately reflect the original content without fabricating statements.

## 8. Phase 5 — Frontend

Create the following views:

- YouTube URL input dashboard
- Video metadata preview
- Processing progress dashboard
- Generated clips gallery
- Video preview and timeline editor
- Subtitle and POV customization
- Export settings

## 9. Phase 6 — Workflow Orchestration

Introduce LangGraph to coordinate the following workflow:

YouTube Ingestion → Transcription → Highlight Detection → Content Evaluation → Caption Generation → POV Generation → Video Rendering → Quality Validation

Support persistent workflow state, retries, error recovery, and parallel clip rendering.

## 10. Phase 7 — Advanced Features

- Speaker diarization
- Scene detection
- Automatic silence removal
- Multilingual subtitles
- Custom editing templates
- Batch YouTube URL processing
- Authorized real-time livestream clipping
- Configurable highlight scoring

## 11. Engineering Requirements

- Modular architecture
- Typed interfaces
- Structured logging
- Automated tests
- Secure subprocess execution
- URL validation and SSRF protection
- Environment-based API credentials
- Temporary file cleanup
- Processing progress tracking
- Clear documentation

## 12. Implementation Instructions

Inspect the existing repository before making changes. Initialize the project if necessary.

Start with Phase 1 and establish a working end-to-end YouTube ingestion pipeline.

Do not implement every feature simultaneously. Complete and test each phase before proceeding.

Explain architectural decisions, trade-offs, and known limitations.

Only process content that the user owns or is authorized to use, in accordance with applicable platform terms.


## 13. Completion Record

| Phase | Implemented result | Verification and boundary |
| --- | --- | --- |
| 1 — Ingestion | YouTube-only canonical URLs; metadata; guarded yt-dlp download; limits; progress; cache; retry; no upload route | URL, restriction, network and fixture ingestion tests pass. No real YouTube recording was fetched for acceptance. |
| 2 — Transcription | faster-whisper; detected language; word timestamps; structured/atomic storage; suitable caption reuse | Timestamp validation, caption parsing and fixture pipeline verified. Actual speech-recognition quality requires spoken media. |
| 3 — Highlights | Provider adapter; bounded windows; grounding; overlap reduction; configurable scoring | Malformed output, timestamp, prompt separation, grounding, threshold and persistence tests pass. |
| 4 — Editing | 1080p landscape/portrait; face-aware framing; group-preserving fallback; subtitles; active words; POV; MP4/SRT | Real FFmpeg renders verified for duration/resolution and inspected visually. Framing samples faces rather than tracking an active speaker continuously. |
| 5 — Studio | URL/batch/live forms; metadata; progress; history; gallery; timeline; customization; templates; downloads | Chromium import-to-export test passes; desktop/mobile screenshots inspected. |
| 6 — Orchestration | Eight LangGraph stages; SQLite checkpoints; bounded local work; node retries; explicit recovery; parallel rendering | Failure/resume test verifies completed nodes are not repeated. Synthetic end-to-end workflow produced two real MP4 clips. |
| 7 — Advanced | Optional pyannote diarization and MediaPipe detection; scene detection; speech-gap removal; translation; templates; batch; bounded live capture; scoring | Algorithms/adapters and fixture live-capture flow tested. Optional model inference and real HLS capture require external assets/access. |

### Local completion criteria

- [x] Replace the previous local-upload workflow.
- [x] Implement the sequential ingestion-to-export pipeline.
- [x] Preserve user media and use staging/scratch cleanup for derived work.
- [x] Validate model output and ground POV overlays in the source transcript.
- [x] Add persistent workflow state and recoverable failures.
- [x] Build and exercise the frontend at desktop and mobile sizes.
- [x] Provide reproducible tests, a synthetic demo, setup instructions and API documentation.
- [x] Document deployment scope and model/format limitations.

### External acceptance checklist

These are validation prerequisites, not claims of completed live testing:

- [ ] Process a user-owned or otherwise authorized YouTube recording with permitted download access.
- [ ] Review actual faster-whisper word alignment and the configured LLM's highlight quality.
- [ ] Provision optional MediaPipe/pyannote model assets and evaluate representative multi-speaker media.
- [ ] Capture a permitted real livestream using a supported public HLS format.

The local implementation intentionally uses one API process and explicit retry after interruption. Redis/Celery and multi-process deployment remain the later scaling option named in the original stack. Live capture is limited to 30–300 second sessions, with processing after capture; it is not continuous unattended monitoring.


### Final verification — 2026-12-27

- Backend: **60 tests passed**.
- Browser: **1 Chromium end-to-end test passed**, covering import validation, highlight selection, editing, MP4 download, template saving, history restoration and mobile overflow checks.
- Frontend: production TypeScript/Vite build passed.
- Python: compilation and dependency consistency checks passed.
- Fresh synthetic demo: two real 1080p portrait MP4s rendered through the complete checkpointed workflow; results in `storage/verification-final/demo-result.json`.
- Vite upgraded to a compatible patched release; npm reported zero vulnerabilities after installation.

The checklist above remains explicit about live integrations that were not exercised.
