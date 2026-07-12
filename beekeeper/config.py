from dataclasses import dataclass
from pathlib import Path
import os


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    static_dir: Path
    max_body_bytes: int = 20 * 1024 * 1024
    max_photo_bytes: int = 15 * 1024 * 1024
    max_photos: int = 10
    max_restore_bytes: int = 2 * 1024 * 1024 * 1024
    max_restore_expanded_bytes: int = 5 * 1024 * 1024 * 1024
    https_only: bool = False

    @classmethod
    def from_env(cls) -> "Settings":
        root = Path(__file__).resolve().parent.parent
        return cls(
            data_dir=Path(os.getenv("BEEKEEPER_DATA_DIR", root / "data")).resolve(),
            static_dir=root / "frontend",
            https_only=os.getenv("BEEKEEPER_HTTPS_ONLY", "false").lower() == "true",
        )
