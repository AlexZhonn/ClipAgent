from dataclasses import dataclass
from pathlib import Path
import os


@dataclass(frozen=True)
class Settings:
    storage_dir: Path
    max_source_bytes: int = 2 * 1024 * 1024 * 1024
    max_duration_seconds: int = 14400
    whisper_model: str = "tiny"
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""
    llm_timeout_seconds: float = 90
    diarization_model: str = ""
    hf_token: str = ""

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            storage_dir=Path(os.getenv("CLIPPER_STORAGE_DIR", "storage")).resolve(),
            max_source_bytes=int(os.getenv("CLIPPER_MAX_SOURCE_BYTES", str(2 * 1024**3))),
            max_duration_seconds=int(os.getenv("CLIPPER_MAX_DURATION_SECONDS", "14400")),
            whisper_model=os.getenv("CLIPPER_WHISPER_MODEL", "tiny"),
            whisper_device=os.getenv("CLIPPER_WHISPER_DEVICE", "cpu"),
            whisper_compute_type=os.getenv("CLIPPER_WHISPER_COMPUTE_TYPE", "int8"),
            llm_base_url=os.getenv("CLIPPER_LLM_BASE_URL", "").rstrip("/"),
            llm_api_key=os.getenv("CLIPPER_LLM_API_KEY", ""),
            llm_model=os.getenv("CLIPPER_LLM_MODEL", ""),
            diarization_model=os.getenv("CLIPPER_DIARIZATION_MODEL", ""),
            hf_token=os.getenv("HF_TOKEN", ""),
            llm_timeout_seconds=float(os.getenv("CLIPPER_LLM_TIMEOUT_SECONDS", "90")),
        )
