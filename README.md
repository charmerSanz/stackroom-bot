# Stackroom Discord Bot

A minimal project-submission bot for Stackroom. Dark embeds, concise messages, no emoji styling, and the footer `cps's pet`.

## Commands

- `/help` — show available commands.
- `/submit git_url:<repository URL>` — submit an HTTPS Git repository for review.
- `/setup` — create or repair the project channels and roles (server administrators only).

## Setup creates

**Category:** `PROJECTS`

**Channels**
- `#project-submission` — private review queue for reviewers.
- `#project-showcase` — public, read-only channel for accepted projects.

**Roles**
- `Project Reviewer` — can accept or reject submissions.
- `Project Contributor` — assigned when a project is accepted.

Run `/setup` again to reuse and repair these resources.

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

Run `/setup` as a server administrator, then assign the Project Reviewer role to staff.

The bot's highest role must be above Project Reviewer and Project Contributor. Move it higher in **Server Settings → Roles** if needed.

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
