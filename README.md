# Axiom

[![Tests](https://img.shields.io/github/actions/workflow/status/sarawagh27/axiom-bot-python/tests.yml?branch=master&label=Tests)](https://github.com/sarawagh27/axiom-bot-python/actions/workflows/tests.yml)

Axiom helps event hosts, volunteer teams, and gaming communities find someone to cover a shift in Discord. Members answer with one tap. The organizer sees who can help and confirms the handoff on the original request.

## Try the coverage workflow

Suppose a volunteer drops out of a 7 p.m. event shift. An organizer with **Manage Server** permission can run `/alert send` in an allowed server text channel.

- Set `response` to `coverage` and `message` to `Can you cover event check-in from 7 to 8 p.m.?`
- Set `due_in_minutes` to `15` and choose up to five people.
- Axiom posts **Coverage requested**. Recipients click **Can cover** or **Can't cover** and can update their answer until the deadline.
- Check `/alert replies` to see who volunteered, who declined, and how much time remains. The private report shows whether a reminder is still available. Use **Open original alert** to jump to the request, or enter an alert ID to look up an older one.
- Use `/alert remind` with the alert ID in the original channel to remind pending recipients once before the deadline.
- Run `/alert close` in the original channel. Choose a member who replied **Can cover**, or leave the volunteer blank to close unfilled. The original message shows the outcome and stops accepting replies.

For example, if Sam is available, Jo declines, and Lee hasn’t replied, the reminder mentions only Lee. `/alert close alert_id:42 volunteer:@Sam` confirms Sam on the original post.

The default `acknowledge` mode asks recipients to confirm they saw a message. Axiom records explicit replies. Discord notification delivery and reads are unverified.

## How it works

- **Discord interactions** collect replies with buttons, keep the organizer’s report private, and publish the final assignment on the original request.
- **SQLite** stores replies, deadlines, and decisions. With persistent storage, Axiom can pick up a coverage request after a restart.
- **Health checks** expose bot readiness separately from HTTP availability, so operators can tell when the web service is reachable and the Discord connection is down.

## Pingbomb and ghost pings

- Start a single-recipient session with `/pingbomb start` and check it with `/pingbomb status`. Use the session buttons to pause, resume, or stop it.
- Use `/schedule add`, `/schedule list`, and `/schedule cancel` to manage scheduled sessions.
- Use `/ghostping single` or `/ghostping group` to send a temporary mention.

`/help` posts clickable commands. Use **Choose a topic** to browse privately, or add a `category` to share that topic.

## Bot Permissions

| Permission | Why Axiom needs it |
|---|---|
| Send Messages | Sends command responses, ping messages, and completion embeds |
| Manage Messages | Deletes ghost ping messages after notifications fire |
| Embed Links | Displays alert, status, and settings embeds |
| Use Slash Commands | Registers and handles Discord application commands |
| Read Message History | Supports message cleanup and command context |

## Setup

### Prerequisites

- Python 3.11 or newer
- A Discord application and bot token from the [Discord Developer Portal](https://discord.com/developers/applications)

### Install

```bash
git clone https://github.com/sarawagh27/axiom-bot-python.git
cd axiom-bot-python
pip install -r requirements.txt
cp .env.example .env
```

Fill in `.env`, then start the bot:

```bash
python main.py
```

## Environment Variables

| Variable | Required | Default | Description |
|---|---:|---:|---|
| `DISCORD_TOKEN` | Yes | - | Discord bot token |
| `AXIOM_DB_PATH` | No | `data/axiom.db` | SQLite file path. Set to a path on persistent storage for deployments that need to retain alerts. |
| `DEV_GUILD_ID` | No | empty | Optional guild ID for instant slash command sync during development |
| `CLEAR_GLOBAL_COMMANDS_ON_DEV_SYNC` | No | `false` | Optional one-time cleanup for stale global commands when using `DEV_GUILD_ID` |
| `PINGBOMB_MAX_COUNT` | No | `50` | Default maximum pings per session |
| `PINGBOMB_MIN_INTERVAL` | No | `1.0` | Minimum seconds between pings |
| `PINGBOMB_MAX_INTERVAL` | No | `60.0` | Maximum seconds between pings |
| `PINGBOMB_COOLDOWN_SECONDS` | No | `60` | Cooldown after a session ends |
| `RATE_LIMIT_TOKENS` | No | `10` | Token bucket capacity per user |
| `RATE_LIMIT_REFILL_RATE` | No | `1.0` | Tokens refilled per second |
| `LOG_LEVEL` | No | `INFO` | Python logging level |
| `LOG_MAX_BYTES` | No | `5242880` | Rotating log file size |
| `LOG_BACKUP_COUNT` | No | `3` | Number of rotated log files to keep |

## Hosting

Axiom runs as a Render web service so the Discord bot and its HTTP probes
share one process. For a Blueprint-managed service, `render.yaml` sets the
health check path. For a manually configured service, set the path in Render.

| Setting | Value |
|---|---|
| Build command | `pip install -r requirements.txt` |
| Start command | `python main.py` |
| Process type | Web Service |
| Health check path | `/health` |
| Python runtime | `3.13` (from `.python-version`) |

Keep `DISCORD_TOKEN` configured as a secret in Render. Monitor `/health` for
HTTP availability and use a separate monitor on `/ready` for Discord gateway
readiness. The readiness probe returns HTTP 503 while the bot is starting or
disconnected. Keep Render's restart probe on `/health` so the bot can reconnect
through temporary Discord outages. If `/health` fails, check the Render Events
and Logs tabs for the corresponding instance event.

Before relying on long-term alert history, configure persistent storage. For
example, with a Render disk mounted at `/var/data`, set `AXIOM_DB_PATH` to
`/var/data/axiom.db`. Changing the path opens a different database. Back up
and migrate any existing database before switching paths if its data matters.
Render requires paid compute to attach a disk. A Free instance's local SQLite
file is lost on redeploy, restart, or spin-down.
[Render storage requirements](https://render.com/docs/free#local-files-lost-on-redeploy)

Use the [pilot checklist](docs/vision.md#pilot) to test coverage in a private channel.

## Quality Checks

Run the local test suite before pushing changes:

```bash
python -m unittest discover -s tests
```

GitHub Actions runs the suite on Python 3.11 and the Render runtime, Python 3.13,
for pushes and pull requests targeting `master`.

## Troubleshooting

If Axiom’s commands appear twice, check its global and server-specific registrations. A production server should use the global commands. Remove stale server-specific registrations from the affected server.

For a separate development bot that uses `DEV_GUILD_ID`, `python scripts/clear_global_commands.py` removes that bot’s global registrations. Reload Discord if the picker still shows cached commands.

Built by [Sara Wagh](https://github.com/sarawagh27).

## License

Released under the [MIT License](LICENSE).
