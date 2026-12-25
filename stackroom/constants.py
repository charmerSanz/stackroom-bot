from __future__ import annotations

from dataclasses import dataclass


EMBED_COLOR = 0x20242B
FOOTER_TEXT = "cps's pet"
PROJECTS_CATEGORY = "PROJECTS"
PROJECT_SUBMISSION_CHANNEL = "project-submission"
PROJECT_SHOWCASE_CHANNEL = "project-showcase"
PROJECT_REVIEWER_ROLE = "Project Reviewer"
PROJECT_CONTRIBUTOR_ROLE = "Project Contributor"

XP_MIN = 15
XP_MAX = 25
XP_COOLDOWN_SECONDS = 60
SUBMISSION_LIMIT_PER_HOUR = 3

XP_CHANNEL_CATEGORIES = frozenset({"COMMUNITY", "DEVELOPMENT", "SUPPORT"})
XP_EXCLUDED_CHANNELS = frozenset({
    "welcome",
    "rules",
    "announcements",
    "resources",
    "github-feeds",
    "levels",
    PROJECT_SUBMISSION_CHANNEL,
    PROJECT_SHOWCASE_CHANNEL,
})


@dataclass(frozen=True, slots=True)
class LevelTier:
    name: str
    minimum_level: int
    color: int
    setting_key: str


LEVEL_TIERS = (
    LevelTier("Newbie", 1, 0x9299A5, "newbie_role_id"),
    LevelTier("Intermediate", 5, 0x758BA4, "intermediate_role_id"),
    LevelTier("Advanced", 10, 0x567A9B, "advanced_role_id"),
    LevelTier("Full Stacker", 20, 0xC2CAD4, "full_stacker_role_id"),
)

SERVER_ROLE_COLORS = {
    "Server Admin": 0xC2CAD4,
    "Moderator": 0x758BA4,
    "Developer": 0x567A9B,
    "Member": 0x9299A5,
    "Muted": 0x555B64,
    PROJECT_REVIEWER_ROLE: 0x758BA4,
    PROJECT_CONTRIBUTOR_ROLE: 0xC2CAD4,
}

SERVER_LAYOUT = (
    ("START HERE", (
        ("welcome", "Welcome and server information.", "readonly"),
        ("rules", "Read the community rules before participating.", "readonly"),
        ("announcements", "Official server announcements.", "readonly"),
    )),
    ("DEVELOPMENT", (
        ("coding-help", "Ask questions and help others with code.", "chat"),
        ("project-chat", "Discuss projects, ideas, and collaboration.", "chat"),
        ("stack-projects", "Share and discuss community projects.", "chat"),
        ("github-feeds", "GitHub repository activity and updates.", "readonly"),
        ("resources", "Useful development resources and links.", "readonly"),
    )),
    ("COMMUNITY", (
        ("general", "General community discussion.", "chat"),
        ("introductions", "Introduce yourself to the community.", "chat"),
        ("media", "Share images, clips, and other media.", "chat"),
    )),
    ("SUPPORT", (
        ("get-help", "Ask questions about the community or server.", "chat"),
        ("suggestions", "Suggest improvements to Stackroom.", "chat"),
    )),
    ("VOICE", (
        ("General", "Community voice chat.", "voice"),
        ("Study Room", "Quiet voice room for focused work.", "voice"),
    )),
)

MANAGED_TEXT_CHANNEL_COUNT = sum(
    1 for _, channels in SERVER_LAYOUT for _, _, kind in channels if kind != "voice"
)
MANAGED_VOICE_CHANNEL_COUNT = sum(
    1 for _, channels in SERVER_LAYOUT for _, _, kind in channels if kind == "voice"
)
