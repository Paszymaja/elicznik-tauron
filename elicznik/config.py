import os
from dataclasses import dataclass, field
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    load_dotenv = None

_PROJECT_ROOT = Path(__file__).resolve().parent.parent


@dataclass
class Config:
    project_root: Path = field(default_factory=lambda: _PROJECT_ROOT)

    username: str | None = None
    password: str | None = None
    site: str | None = None

    def __post_init__(self):
        if load_dotenv is not None:
            load_dotenv(self.project_root / ".env")
        self.username = self.username or os.environ.get("ELICZNIK_USERNAME")
        self.password = self.password or os.environ.get("ELICZNIK_PASSWORD")
        self.site = self.site or os.environ.get("ELICZNIK_SITE") or None

    @property
    def session_file(self) -> Path:
        env = os.environ.get("ELICZNIK_SESSION_FILE")
        if env:
            return Path(env).expanduser()
        return self.project_root / "elicznik_session.json"

    def require_credentials(self) -> None:
        if not self.username or not self.password:
            raise SystemExit(
                "Missing credentials. Set ELICZNIK_USERNAME and ELICZNIK_PASSWORD "
                "in a .env file (see .env.example) or in the environment."
            )
