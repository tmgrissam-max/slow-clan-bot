# SLOW Clan Bot

A starter Discord bot for the SLOW / Rob Run clan.

## Features
- `/points`, `/leaderboard`
- `/report` with the agreed strict point values
- `/pending`, `/approve`, `/reject` for officers
- `/addpoints` for officers
- `/activity` daily self check-in (no points)

## Important limitations
- Game playtime cannot be verified by Discord alone. This starter does not pretend to measure Rob Run playtime or detect AFK. Add a trusted game data integration or officer-verified playtime process before using playtime in activity evaluations.
- Inactivity warnings and demotions are not enabled until the clan chooses exact thresholds and an appeals/leave policy.
- Reports are stored in SQLite. Use persistent storage on your host so the database survives redeploys.
- Officer commands require the Discord `Manage Server` permission.

## Run locally
1. Install Python 3.11+.
2. `pip install -r requirements.txt`
3. Set environment variables `DISCORD_TOKEN` and `GUILD_ID`.
4. `python main.py`

Never commit your bot token. Set it as a Railway environment variable named `DISCORD_TOKEN`.
