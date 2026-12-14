"""Runtime configuration, read from environment variables."""
import os
import secrets
from dataclasses import dataclass
from pathlib import Path


def _bool(name: str, default: bool) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


def _secret_key() -> str:
    """Use SECRET_KEY if set; otherwise persist a generated one next to the data."""
    key = os.getenv("SECRET_KEY")
    if key:
        return key
    data_dir = Path(os.getenv("DATA_DIR", "./data"))
    data_dir.mkdir(parents=True, exist_ok=True)
    key_file = data_dir / ".secret_key"
    if key_file.exists():
        return key_file.read_text().strip()
    key = secrets.token_urlsafe(48)
    key_file.write_text(key)
    try:
        key_file.chmod(0o600)
    except OSError:
        pass
    return key


@dataclass(frozen=True)
class Settings:
    database_url: str
    open_registration: bool
    secret_key: str
    history_coalesce_seconds: int
    finished_threshold: float
    secure_cookies: bool


def load_settings() -> Settings:
    data_dir = os.getenv("DATA_DIR", "./data")
    Path(data_dir).mkdir(parents=True, exist_ok=True)
    return Settings(
        database_url=os.getenv("DATABASE_URL", f"sqlite:///{data_dir}/dogear.db"),
        open_registration=_bool("OPEN_REGISTRATION", True),
        secret_key=_secret_key(),
        # Updates from the same device for the same book inside this window
        # overwrite the previous history row instead of adding a new one.
        history_coalesce_seconds=int(os.getenv("HISTORY_COALESCE_SECONDS", "300")),
        # A book counts as finished at or above this percentage (0..1).
        finished_threshold=float(os.getenv("FINISHED_THRESHOLD", "0.99")),
        secure_cookies=_bool("SECURE_COOKIES", False),
    )


settings = load_settings()
