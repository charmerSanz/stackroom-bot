from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class Settings:
    token: str
    guild_id: int | None
    database_path: Path
    log_level: str

    @classmethod
    def from_environment(cls) -> "Settings":
        token = os.getenv("DISCORD_TOKEN", "").strip()
        if not token:
            raise RuntimeError("DISCORD_TOKEN is missing. Add it to your .env file.")

        raw_guild_id = os.getenv("GUILD_ID", "0").strip()
        try:
            guild_id_value = int(raw_guild_id)
        except ValueError as exc:
            raise RuntimeError("GUILD_ID must be a number or 0.") from exc

        database_path = Path(os.getenv("DATABASE_PATH", "data/stackroom.sqlite3")).expanduser()
        log_level = os.getenv("LOG_LEVEL", "INFO").upper()
        if log_level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            log_level = "INFO"

        return cls(
            token=token,
            guild_id=guild_id_value or None,
            database_path=database_path,
            log_level=log_level,
        )
