# Stackroom Discord Bot

A minimal project-submission bot for Stackroom. Dark embeds, concise messages, no emoji styling, and the footer `cps's pet`.

## Commands

- `/help` — show available commands.
- `/submit git_url:<repository URL>` — submit an HTTPS Git repository for review.
- `/setup` — create or repair the bot project channels and roles (server administrators only).
- `/svst` — create or repair the main server layout, categories, community roles, and permissions (server administrators only).
- `/lvlsetup` — create the `#levels` channel and leveling roles, then enable chat XP (server administrators only).
- `/rank` — show your level, XP, and progress to the next level.
- `/leaderboard` — show the top ten members by XP.

## Setup creates

**Category:** `PROJECTS`

**Channels**
- `#project-submission` — private review queue for reviewers.
- `#project-showcase` — public, read-only channel for accepted projects.

**Roles**
- `Project Reviewer` — can accept or reject submissions.
- `Project Contributor` — assigned when a project is accepted.

Run `/setup` again to reuse and repair these resources. `/svst` is separate and does not edit the `PROJECTS` category, `Project Reviewer`, or `Project Contributor` roles.

## Main server layout (`/svst`)

Creates five categories and fourteen channels: `START HERE` (welcome, rules, announcements), `DEVELOPMENT` (coding-help, project-chat, stack-projects, github-feeds, resources), `COMMUNITY` (general, introductions, media), `SUPPORT` (get-help, suggestions), and `VOICE` (General, Study Room). It also creates `Server Admin`, `Moderator`, `Developer`, `Member`, and `Muted` roles. Information and GitHub feed channels are read-only, chat areas allow member messages, moderators can manage messages, and muted members cannot chat or join voice. Existing matching resources are reused.

## Member leveling

Run `/lvlsetup` once as a server administrator. It creates or repairs `#levels` under `COMMUNITY` and creates four Stackroom-themed roles:

| Role | Starting level |
|---|---:|
| Newbie | 1 |
| Intermediate | 5 |
| Advanced | 10 |
| Full Stacker | 20 |

Members earn a random 15–25 XP from a message, with a 60-second XP cooldown per member. XP and levels are stored in SQLite and survive bot restarts. Every level-up is announced in `#levels`; the bot automatically replaces the member's previous level role with their current tier. The leveling channel itself does not award XP.

The XP requirement increases each level: level 1 requires 100 XP, level 2 requires 300 total XP, level 3 requires 600 total XP, and so on. Use `/rank` for personal progress and `/leaderboard` for the top ten. The `#levels` channel is read-only for members and excludes its own messages from XP.

The bot listens to normal guild message events but does not need to read message contents for XP, so the Message Content privileged intent is not required.

## Submission flow

1. A member runs `/submit` with an HTTPS Git repository URL.
2. The bot posts a review card with Accept and Reject buttons.
3. A reviewer makes a decision.
4. Accepted projects are posted in `#project-showcase`.
5. The submitter receives the Project Contributor role.
6. The review card is updated and its buttons are removed.

Submissions and server configuration are stored in SQLite. Pending review buttons remain available after restarts.

## Requirements

- Python 3.10+
- A Discord application and bot token
- Server permissions to manage channels and roles

## Create and invite the bot

1. Create an application at https://discord.com/developers/applications.
2. Open **Bot** and create/reset its token. Keep it private.
3. Under **OAuth2 → URL Generator**, select `bot` and `applications.commands`.
4. Grant: Manage Channels, Manage Roles, View Channels, Send Messages, Embed Links, and Read Message History.
5. Use the generated URL to invite the bot.

Privileged intents are not required.

## Install

Windows:
```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

Linux/macOS:
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

## Configure

Add your token to `.env`:

```env
DISCORD_TOKEN=put_your_bot_token_here
GUILD_ID=0
DATABASE_PATH=stackroom.sqlite3
```

Set `GUILD_ID` to your server ID for faster slash-command sync. Leave it as `0` for global sync.

## Run

```bash
python bot.py
```

Run `/svst` as a server administrator to create the main server layout. Run `/setup` separately to create the bot project-review channels and roles, then assign the Project Reviewer role to staff. Run `/lvlsetup` to enable member leveling. The base `/svst` layout creates 14 channels; `/lvlsetup` adds `#levels` as the fifteenth.

The bot's highest role must be above every role it manages: Server Admin, Moderator, Developer, Member, Muted, Project Reviewer, Project Contributor, Newbie, Intermediate, Advanced, and Full Stacker. Move it higher in **Server Settings → Roles** if needed.

## Safeguards

- HTTPS repository links only.
- Duplicate pending and accepted submissions are blocked per member.
- Rejected repositories can be submitted again.
- Review buttons persist across restarts.
- Bot messages do not ping users or roles.
- Submitted repositories are never downloaded or executed.
- No generated project descriptions.

## Files

```text
stackroom-bot/
├── bot.py
├── requirements.txt
├── .env.example
├── .gitignore
└── README.md
```
