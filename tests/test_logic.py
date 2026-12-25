from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path

import pytest

from stackroom.database import Database
from stackroom.levels import (
    level_from_xp,
    progress_for_xp,
    tier_for_level,
    xp_required_for_level,
)
from stackroom.validation import parse_git_repository_url


@pytest.mark.parametrize(
    ("xp", "expected"),
    [
        (0, 0), (99, 0), (100, 1), (299, 1), (300, 2),
        (599, 2), (600, 3), (1499, 4), (1500, 5),
        (5499, 9), (5500, 10), (20999, 19), (21000, 20),
    ],
)
def test_level_boundaries(xp: int, expected: int) -> None:
    assert level_from_xp(xp) == expected


def test_xp_thresholds_are_monotonic() -> None:
    thresholds = [xp_required_for_level(level) for level in range(100)]
    assert thresholds[0] == 0
    assert thresholds == sorted(set(thresholds))


def test_negative_xp_is_rejected() -> None:
    with pytest.raises(ValueError):
        level_from_xp(-1)


def test_progress_and_rank_tiers() -> None:
    progress = progress_for_xp(300)
    assert progress["level"] == 2
    assert progress["earned"] == 0
    assert progress["remaining"] == 300
    assert tier_for_level(0) is None
    assert tier_for_level(1).name == "Newbie"
    assert tier_for_level(5).name == "Intermediate"
    assert tier_for_level(10).name == "Advanced"
    assert tier_for_level(20).name == "Full Stacker"


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://github.com/example/project", ("https://github.com/example/project", "project")),
        ("https://github.com/example/project.git", ("https://github.com/example/project", "project")),
        ("https://gitlab.com/team/subteam/project", ("https://gitlab.com/team/subteam/project", "project")),
        ("https://bitbucket.org/team/project", ("https://bitbucket.org/team/project", "project")),
        ("https://codeberg.org/team/project", ("https://codeberg.org/team/project", "project")),
    ],
)
def test_valid_repository_urls(url: str, expected: tuple[str, str]) -> None:
    assert parse_git_repository_url(url) == expected


@pytest.mark.parametrize(
    "url",
    [
        "",
        "http://github.com/team/project",
        "https://example.com/team/project",
        "https://github.com/team",
        "https://github.com/team/project/issues",
        "https://user:password@github.com/team/project",
        "https://github.com/team/project?tab=readme",
        "https://github.com/team/project#readme",
        "https://github.com/team/../project",
        "https://github.com/team/project extra",
    ],
)
def test_invalid_repository_urls(url: str) -> None:
    assert parse_git_repository_url(url) is None


def test_database_awards_xp_once_per_cooldown() -> None:
    async def run() -> None:
        database = Database(Path(":memory:"))
        await database.open()
        try:
            first = await database.award_xp(1, 2, 20, 1000.0, 60)
            blocked = await database.award_xp(1, 2, 25, 1010.0, 60)
            next_award = await database.award_xp(1, 2, 15, 1060.0, 60)

            assert first is not None and first["new_xp"] == 20
            assert blocked is None
            assert next_award is not None and next_award["new_xp"] == 35

            member = await database.get_member_level(1, 2)
            assert member == {"xp": 35, "level": 0}
            board = await database.get_leaderboard(1)
            assert board == [{"user_id": 2, "xp": 35, "level": 0}]
        finally:
            await database.close()

    asyncio.run(run())


def test_database_migrates_previous_schema(tmp_path: Path) -> None:
    database_path = tmp_path / "legacy.sqlite3"
    connection = sqlite3.connect(database_path)
    connection.executescript("""
        CREATE TABLE settings (
            guild_id INTEGER PRIMARY KEY, submission_id INTEGER NOT NULL,
            showcase_id INTEGER NOT NULL, reviewer_id INTEGER NOT NULL,
            contributor_id INTEGER NOT NULL
        );
        CREATE TABLE project_submissions (
            id TEXT PRIMARY KEY, guild_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
            url TEXT NOT NULL, repo TEXT NOT NULL, status TEXT NOT NULL,
            review_channel_id INTEGER NOT NULL, review_message_id INTEGER,
            showcase_channel_id INTEGER NOT NULL, reviewer_id INTEGER,
            created_at TEXT NOT NULL
        );
        CREATE TABLE leveling_settings (
            guild_id INTEGER PRIMARY KEY, channel_id INTEGER NOT NULL,
            newbie_role_id INTEGER NOT NULL, intermediate_role_id INTEGER NOT NULL,
            advanced_role_id INTEGER NOT NULL, full_stacker_role_id INTEGER NOT NULL
        );
        CREATE TABLE member_levels (
            guild_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
            xp INTEGER NOT NULL DEFAULT 0, level INTEGER NOT NULL DEFAULT 0,
            last_xp_at REAL NOT NULL DEFAULT 0,
            PRIMARY KEY(guild_id, user_id)
        );
        INSERT INTO member_levels VALUES (1, 2, 300, 2, 1000.0);
    """)
    connection.commit()
    connection.close()

    async def run() -> None:
        database = Database(database_path)
        await database.open()
        try:
            member = await database.get_member_level(1, 2)
            assert member == {"xp": 300, "level": 2}
            async with database.lock:
                cursor = await database._db().execute("PRAGMA table_info(project_submissions)")
                columns = {row["name"] for row in await cursor.fetchall()}
            assert "showcase_message_id" in columns
            assert "reviewed_at" in columns
        finally:
            await database.close()

    asyncio.run(run())



def test_submission_review_state_and_rate_limit() -> None:
    async def run() -> None:
        database = Database(Path(":memory:"))
        await database.open()
        try:
            kwargs = {
                "guild_id": 10,
                "user_id": 20,
                "url": "https://github.com/example/project",
                "repo": "project",
                "review_channel_id": 30,
                "showcase_channel_id": 40,
            }
            first, error = await database.create_submission(
                submission_id="submission-one", **kwargs
            )
            assert error is None
            assert first is not None
            assert first["status"] == "pending"

            duplicate, duplicate_error = await database.create_submission(
                submission_id="submission-duplicate", **kwargs
            )
            assert duplicate is None
            assert duplicate_error == "duplicate"

            await database.set_review_message("submission-one", 300)
            claimed = await database.claim_submission("submission-one", 99)
            assert claimed is not None
            assert claimed["status"] == "processing"

            second_claim = await database.claim_submission("submission-one", 100)
            assert second_claim is None

            completed = await database.complete_submission(
                "submission-one", "accepted", 99, showcase_message_id=400
            )
            assert completed is True
            saved = await database.get_submission("submission-one")
            assert saved is not None
            assert saved["status"] == "accepted"
            assert saved["showcase_message_id"] == 400

            # A completed project still counts against the duplicate guard.
            repeated, repeated_error = await database.create_submission(
                submission_id="submission-repeat", **kwargs
            )
            assert repeated is None
            assert repeated_error == "duplicate"

            # Repointing an in-flight queue clears the old message reference.
            pending, pending_error = await database.create_submission(
                submission_id="submission-two",
                **{
                    **kwargs,
                    "url": "https://github.com/example/another-project",
                },
            )
            assert pending_error is None and pending is not None
            await database.set_review_message("submission-two", 301)
            await database.repoint_pending_submissions(10, 31, 41)
            repaired = await database.get_submission("submission-two")
            assert repaired is not None
            assert repaired["review_channel_id"] == 31
            assert repaired["showcase_channel_id"] == 41
            assert repaired["review_message_id"] is None
        finally:
            await database.close()

    asyncio.run(run())


def test_submission_hourly_limit() -> None:
    async def run() -> None:
        database = Database(Path(":memory:"))
        await database.open()
        try:
            for index in range(3):
                row, error = await database.create_submission(
                    submission_id=f"submission-{index}",
                    guild_id=10,
                    user_id=20,
                    url=f"https://github.com/example/project-{index}",
                    repo=f"project-{index}",
                    review_channel_id=30,
                    showcase_channel_id=40,
                )
                assert error is None
                assert row is not None

            limited, error = await database.create_submission(
                submission_id="submission-four",
                guild_id=10,
                user_id=20,
                url="https://github.com/example/project-four",
                repo="project-four",
                review_channel_id=30,
                showcase_channel_id=40,
            )
            assert limited is None
            assert error == "rate_limited"
        finally:
            await database.close()

    asyncio.run(run())
