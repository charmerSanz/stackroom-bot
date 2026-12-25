# Stackroom Discord Bot

A small, modular Discord bot for a developer community. It uses dark graphite embeds, concise messages, no emoji styling, and the footer `cps's pet`.

## Commands

| Command | Access | Purpose |
|---|---|---|
| /help | Everyone | Show the command list. |
| /ping | Everyone | Check gateway latency. |
| /submit git_url: | Members | Submit a public Git repository for review. |
| /rank [member] | Members | View a member's XP and level progress. |
| /leaderboard | Members | Show the top ten members by XP. |
| /svst | Administrators | Create or repair the main server layout. |
| /setup | Administrators | Create or repair project review channels and roles. |
| /lvlsetup | Administrators | Create or repair the leveling channel and rank roles. |

## Server layout

Run `/svst` to create or repair five categories and fifteen channels:

- **START HERE:** welcome, rules, announcements.
- **DEVELOPMENT:** coding-help, project-chat, stack-projects, github-feeds, resources.
- **COMMUNITY:** general, introductions, media.
- **SUPPORT:** get-help, suggestions.
- **VOICE:** General, Study Room.

It also manages the Server Admin, Moderator, Developer, Member, and Muted roles. Information channels and the GitHub feed channel are read-only; discussion channels permit member messages; muted members cannot chat or join voice.

The Server Admin role created by the bot does not grant Discord Administrator privileges. Use Discord's native Administrator permission for actual server administrators. Moderator permissions are limited to message moderation, member timeouts, thread management, and audit-log viewing.

The GitHub feed channel is a prepared read-only channel. GitHub webhooks or repository subscriptions are not configured by this bot.

## Project submissions

Run `/setup` to create the `PROJECTS` category:

- `#project-submission` is private to Project Reviewers and the bot.
- `#project-showcase` is public and read-only.

Members use `/submit git_url:` with a public HTTPS repository URL from GitHub, GitLab, Bitbucket, or Codeberg. Each member can submit up to three projects per hour and has a short command cooldown. Duplicate pending or accepted repositories are blocked.

Reviewers use the Accept and Reject buttons. Accepted repositories are posted to the showcase with a short plain-text excerpt extracted from the repository's actual `README.md`, plus the repository link and submitter details. README lookup is best-effort: a missing or unavailable README does not block acceptance. The submitter receives Project Contributor. Rejected repositories may be submitted again. Review controls survive restarts, and pending queue entries are restored when the bot reconnects.

Repositories are never cloned, downloaded, or executed.

## Member leveling

Run `/lvlsetup` to create `#levels` under COMMUNITY and these role tiers:

| Rank | Minimum level |
|---|---:|
| Newbie | 1 |
| Intermediate | 5 |
| Advanced | 10 |
| Full Stacker | 20 |

Members earn a random 15–25 XP in discussion channels, with one award per member every 60 seconds. The bot excludes announcements, information channels, GitHub feeds, project-review channels, and the levels log. Each level-up is announced in `#levels`, and the bot replaces the member's previous tier role with their current tier.

Total XP required to reach a level follows the same progression used by the original bot: level 1 is 100 XP, level 2 is 300 XP, level 3 is 600 XP, level 5 is 1,500 XP, and level 20 is 21,000 XP. XP and levels are stored in SQLite and survive restarts.

The bot uses Guilds and Guild Messages intents. It also requests the privileged Server Members intent so setup can safely transfer members from duplicate managed roles before deleting those duplicates. Enable **Server Members Intent** in the Discord Developer Portal under Bot → Privileged Gateway Intents. Message Content intent is not required.

## Installation

Requirements: Python 3.10 or newer.

### Windows

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

### Linux / macOS

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

## Configuration

Add the bot token to `.env`:

```env
DISCORD_TOKEN=your_bot_token
GUILD_ID=0
DATABASE_PATH=stackroom.sqlite3
LOG_LEVEL=INFO
```

Set `GUILD_ID` to your development server ID to sync commands to that server immediately. Keep it as `0` to sync globally.

The default database filename remains `stackroom.sqlite3` to preserve the previous bot's data. Do not delete or replace this file during an update. Existing submission settings and member XP are migrated when the new bot starts.

## Discord application setup

1. Create an application and bot in the Discord Developer Portal.
2. Enable the bot and copy its token into `.env`. Never commit the token.
3. Generate an invite URL with the `bot` and `applications.commands` scopes.
4. Under **Bot → Privileged Gateway Intents**, enable **Server Members Intent**. Message Content intent is not needed.
5. Grant Manage Channels, Manage Roles, View Channels, Send Messages, Embed Links, and Read Message History.
6. Move the bot's highest role above every role it manages: Server Admin, Moderator, Developer, Member, Muted, Project Reviewer, Project Contributor, Newbie, Intermediate, Advanced, and Full Stacker.

## Run

Either entry point works:

```bash
python main.py
```

or

```bash
python bot.py
```

Run the setup commands in this order: `/svst`, `/setup`, then `/lvlsetup`. Each command reuses existing resources, repairs their category, topic, colors, and permissions, and removes exact-name duplicates of managed channels and roles. Duplicate role assignments are transferred to the chosen canonical role before duplicate roles are deleted. Empty duplicate managed categories are removed; categories containing other channels are preserved to avoid deleting unrelated content. Existing database channel and role IDs are preferred so pending project reviews and level-role settings remain connected.

## Project structure

```text
stackroom-bot/
├── main.py
├── bot.py
├── stackroom/
│   ├── bot.py
│   ├── config.py
│   ├── constants.py
│   ├── database.py
│   ├── embeds.py
│   ├── levels.py
│   ├── readme_preview.py
│   ├── validation.py
│   └── cogs/
│       ├── general.py
│       ├── server.py
│       ├── projects.py
│       └── leveling.py
├── tests/
│   ├── test_logic.py
│   └── test_imports.py
├── .github/
│   └── workflows/
│       └── ci.yml
├── .env.example
├── requirements.txt
└── README.md
```

## Development checks

The GitHub Actions workflow compiles the project and runs the test suite on Python 3.10–3.13. Tests cover XP boundaries, tier selection, repository URL validation, README excerpt extraction, showcase embed content, XP cooldown persistence, submission review transitions, duplicate protection, and migration from the previous SQLite schema.

The bot has not been connected to a live Discord server as part of these checks. Discord permissions and role hierarchy still need to be verified in the target server.
