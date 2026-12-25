from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import aiosqlite

from .constants import SUBMISSION_LIMIT_PER_HOUR
from .levels import level_from_xp


class Database:
    """One serialized async SQLite connection with backwards-compatible tables."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.connection: aiosqlite.Connection | None = None
        self.lock = asyncio.Lock()

    async def open(self) -> None:
        if self.connection is not None:
            return
        if str(self.path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)

        self.connection = await aiosqlite.connect(str(self.path), timeout=30)
        self.connection.row_factory = aiosqlite.Row
        await self.connection.execute("PRAGMA journal_mode=WAL")
        await self.connection.execute("PRAGMA foreign_keys=ON")
        await self.connection.execute("PRAGMA busy_timeout=30000")
        await self._initialize()

    async def close(self) -> None:
        async with self.lock:
            if self.connection is not None:
                await self.connection.close()
                self.connection = None

    def _db(self) -> aiosqlite.Connection:
        if self.connection is None:
            raise RuntimeError("Database is not open.")
        return self.connection

    async def _initialize(self) -> None:
        async with self.lock:
            db = self._db()
            await db.executescript("""
                CREATE TABLE IF NOT EXISTS settings (
                    guild_id INTEGER PRIMARY KEY,
                    submission_id INTEGER NOT NULL,
                    showcase_id INTEGER NOT NULL,
                    reviewer_id INTEGER NOT NULL,
                    contributor_id INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS project_submissions (
                    id TEXT PRIMARY KEY,
                    guild_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    url TEXT NOT NULL,
                    repo TEXT NOT NULL,
                    status TEXT NOT NULL,
                    review_channel_id INTEGER NOT NULL,
                    review_message_id INTEGER,
                    showcase_channel_id INTEGER NOT NULL,
                    reviewer_id INTEGER,
                    created_at TEXT NOT NULL
                );

                CREATE UNIQUE INDEX IF NOT EXISTS active_project_submission
                    ON project_submissions(guild_id, user_id, url)
                    WHERE status IN ('pending', 'processing', 'accepted');

                CREATE INDEX IF NOT EXISTS project_submission_queue
                    ON project_submissions(guild_id, status, created_at);

                CREATE TABLE IF NOT EXISTS leveling_settings (
                    guild_id INTEGER PRIMARY KEY,
                    channel_id INTEGER NOT NULL,
                    newbie_role_id INTEGER NOT NULL,
                    intermediate_role_id INTEGER NOT NULL,
                    advanced_role_id INTEGER NOT NULL,
                    full_stacker_role_id INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS member_levels (
                    guild_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    xp INTEGER NOT NULL DEFAULT 0,
                    level INTEGER NOT NULL DEFAULT 0,
                    last_xp_at REAL NOT NULL DEFAULT 0,
                    PRIMARY KEY(guild_id, user_id)
                );

                CREATE INDEX IF NOT EXISTS member_levels_leaderboard
                    ON member_levels(guild_id, xp DESC);
            """)

            cursor = await db.execute("PRAGMA table_info(project_submissions)")
            columns = {row["name"] for row in await cursor.fetchall()}
            if "showcase_message_id" not in columns:
                await db.execute(
                    "ALTER TABLE project_submissions ADD COLUMN showcase_message_id INTEGER"
                )
            if "reviewed_at" not in columns:
                await db.execute(
                    "ALTER TABLE project_submissions ADD COLUMN reviewed_at TEXT"
                )

            # A restart during review must not leave buttons permanently locked.
            await db.execute(
                "UPDATE project_submissions SET status='pending', reviewer_id=NULL "
                "WHERE status='processing'"
            )
            await db.commit()

    async def get_project_settings(self, guild_id: int) -> dict[str, Any] | None:
        async with self.lock:
            cursor = await self._db().execute(
                "SELECT * FROM settings WHERE guild_id=?", (guild_id,)
            )
            row = await cursor.fetchone()
            return dict(row) if row else None

    async def save_project_settings(
        self, guild_id: int, submission_id: int, showcase_id: int,
        reviewer_id: int, contributor_id: int,
    ) -> None:
        async with self.lock:
            await self._db().execute("""
                INSERT INTO settings VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(guild_id) DO UPDATE SET
                    submission_id=excluded.submission_id,
                    showcase_id=excluded.showcase_id,
                    reviewer_id=excluded.reviewer_id,
                    contributor_id=excluded.contributor_id
            """, (guild_id, submission_id, showcase_id, reviewer_id, contributor_id))
            await self._db().commit()

    async def create_submission(
        self, *, submission_id: str, guild_id: int, user_id: int,
        url: str, repo: str, review_channel_id: int, showcase_channel_id: int,
    ) -> tuple[dict[str, Any] | None, str | None]:
        now = datetime.now(timezone.utc)
        created_at = now.isoformat()
        cutoff = (now - timedelta(hours=1)).isoformat()

        async with self.lock:
            db = self._db()
            cursor = await db.execute("""
                SELECT 1 FROM project_submissions
                WHERE guild_id=? AND user_id=? AND url=?
                  AND status IN ('pending', 'processing', 'accepted')
                LIMIT 1
            """, (guild_id, user_id, url))
            if await cursor.fetchone():
                return None, "duplicate"

            cursor = await db.execute("""
                SELECT COUNT(*) AS total FROM project_submissions
                WHERE guild_id=? AND user_id=? AND created_at>=?
            """, (guild_id, user_id, cutoff))
            row = await cursor.fetchone()
            if row["total"] >= SUBMISSION_LIMIT_PER_HOUR:
                return None, "rate_limited"

            try:
                await db.execute("""
                    INSERT INTO project_submissions (
                        id, guild_id, user_id, url, repo, status,
                        review_channel_id, review_message_id,
                        showcase_channel_id, reviewer_id, created_at
                    ) VALUES (?, ?, ?, ?, ?, 'pending', ?, NULL, ?, NULL, ?)
                """, (
                    submission_id, guild_id, user_id, url, repo,
                    review_channel_id, showcase_channel_id, created_at,
                ))
            except aiosqlite.IntegrityError:
                await db.rollback()
                return None, "duplicate"
            await db.commit()
            return await self._get_submission_unlocked(submission_id), None

    async def repoint_pending_submissions(
        self, guild_id: int, review_channel_id: int, showcase_channel_id: int,
    ) -> None:
        """Keep queued submissions connected to channels repaired by /setup."""
        async with self.lock:
            await self._db().execute("""
                UPDATE project_submissions
                SET review_message_id=CASE
                        WHEN review_channel_id<>? THEN NULL
                        ELSE review_message_id
                    END,
                    review_channel_id=?,
                    showcase_channel_id=?
                WHERE guild_id=? AND status='pending'
            """, (review_channel_id, review_channel_id, showcase_channel_id, guild_id))
            await self._db().commit()

    async def _get_submission_unlocked(self, submission_id: str) -> dict[str, Any] | None:
        cursor = await self._db().execute(
            "SELECT * FROM project_submissions WHERE id=?", (submission_id,)
        )
        row = await cursor.fetchone()
        return dict(row) if row else None

    async def get_submission(self, submission_id: str) -> dict[str, Any] | None:
        async with self.lock:
            return await self._get_submission_unlocked(submission_id)

    async def set_review_message(self, submission_id: str, message_id: int) -> None:
        async with self.lock:
            await self._db().execute(
                "UPDATE project_submissions SET review_message_id=? WHERE id=?",
                (message_id, submission_id),
            )
            await self._db().commit()

    async def clear_review_message(self, submission_id: str) -> None:
        async with self.lock:
            await self._db().execute(
                "UPDATE project_submissions SET review_message_id=NULL WHERE id=?",
                (submission_id,),
            )
            await self._db().commit()

    async def pending_reviews(self) -> list[dict[str, Any]]:
        async with self.lock:
            cursor = await self._db().execute("""
                SELECT * FROM project_submissions
                WHERE status='pending'
                ORDER BY created_at ASC
            """)
            return [dict(row) for row in await cursor.fetchall()]

    async def claim_submission(self, submission_id: str, reviewer_id: int) -> dict[str, Any] | None:
        async with self.lock:
            db = self._db()
            cursor = await db.execute("""
                UPDATE project_submissions
                SET status='processing', reviewer_id=?
                WHERE id=? AND status='pending'
            """, (reviewer_id, submission_id))
            if cursor.rowcount != 1:
                await db.commit()
                return None
            row = await self._get_submission_unlocked(submission_id)
            await db.commit()
            return row

    async def complete_submission(
        self, submission_id: str, status: str, reviewer_id: int,
        showcase_message_id: int | None = None,
    ) -> bool:
        if status not in {"accepted", "rejected"}:
            raise ValueError("Invalid final submission status.")
        reviewed_at = datetime.now(timezone.utc).isoformat()
        async with self.lock:
            cursor = await self._db().execute("""
                UPDATE project_submissions
                SET status=?, reviewer_id=?, showcase_message_id=?, reviewed_at=?
                WHERE id=? AND status='processing'
            """, (status, reviewer_id, showcase_message_id, reviewed_at, submission_id))
            await self._db().commit()
            return cursor.rowcount == 1

    async def release_submission(self, submission_id: str) -> None:
        async with self.lock:
            await self._db().execute("""
                UPDATE project_submissions
                SET status='pending', reviewer_id=NULL
                WHERE id=? AND status='processing'
            """, (submission_id,))
            await self._db().commit()

    async def get_level_settings(self, guild_id: int) -> dict[str, Any] | None:
        async with self.lock:
            cursor = await self._db().execute(
                "SELECT * FROM leveling_settings WHERE guild_id=?", (guild_id,)
            )
            row = await cursor.fetchone()
            return dict(row) if row else None

    async def save_level_settings(self, guild_id: int, channel_id: int, role_ids: dict[str, int]) -> None:
        async with self.lock:
            await self._db().execute("""
                INSERT INTO leveling_settings VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(guild_id) DO UPDATE SET
                    channel_id=excluded.channel_id,
                    newbie_role_id=excluded.newbie_role_id,
                    intermediate_role_id=excluded.intermediate_role_id,
                    advanced_role_id=excluded.advanced_role_id,
                    full_stacker_role_id=excluded.full_stacker_role_id
            """, (
                guild_id, channel_id, role_ids["newbie_role_id"],
                role_ids["intermediate_role_id"], role_ids["advanced_role_id"],
                role_ids["full_stacker_role_id"],
            ))
            await self._db().commit()

    async def award_xp(
        self, guild_id: int, user_id: int, amount: int, now: float, cooldown: int,
    ) -> dict[str, int] | None:
        async with self.lock:
            db = self._db()
            cursor = await db.execute(
                "SELECT xp, level, last_xp_at FROM member_levels WHERE guild_id=? AND user_id=?",
                (guild_id, user_id),
            )
            row = await cursor.fetchone()
            old_xp, old_level, last_xp_at = (row["xp"], row["level"], row["last_xp_at"]) if row else (0, 0, 0.0)
            if row and now - last_xp_at < cooldown:
                return None

            new_xp = old_xp + amount
            new_level = level_from_xp(new_xp)
            await db.execute("""
                INSERT INTO member_levels (guild_id, user_id, xp, level, last_xp_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(guild_id, user_id) DO UPDATE SET
                    xp=excluded.xp, level=excluded.level, last_xp_at=excluded.last_xp_at
            """, (guild_id, user_id, new_xp, new_level, now))
            await db.commit()
            return {
                "old_xp": old_xp,
                "new_xp": new_xp,
                "old_level": old_level,
                "new_level": new_level,
                "gained": amount,
            }

    async def get_member_level(self, guild_id: int, user_id: int) -> dict[str, int]:
        async with self.lock:
            cursor = await self._db().execute(
                "SELECT xp, level FROM member_levels WHERE guild_id=? AND user_id=?",
                (guild_id, user_id),
            )
            row = await cursor.fetchone()
            return dict(row) if row else {"xp": 0, "level": 0}

    async def get_leaderboard(self, guild_id: int, limit: int = 10) -> list[dict[str, int]]:
        async with self.lock:
            cursor = await self._db().execute("""
                SELECT user_id, xp, level FROM member_levels
                WHERE guild_id=? ORDER BY xp DESC, user_id ASC LIMIT ?
            """, (guild_id, limit))
            return [dict(row) for row in await cursor.fetchall()]
