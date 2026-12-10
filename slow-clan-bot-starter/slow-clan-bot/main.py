import os
import sqlite3
from datetime import datetime, timezone
import discord
from discord import app_commands
from discord.ext import commands

TOKEN = os.environ["DISCORD_TOKEN"]
GUILD_ID = int(os.getenv("GUILD_ID", "0"))
DB_PATH = os.getenv("DB_PATH", "slow_clan.db")

REWARDS = {
    "conflict": 2,
    "defend": 2,
    "raid": 2,
    "sell_run": 1,
}
ACTIVITY_LABELS = {
    "conflict": "Clan event / conflict participation",
    "defend": "Help defend against a raid",
    "raid": "Help raid an enemy base",
    "sell_run": "Help with a sell run",
}

def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS members (
                user_id INTEGER PRIMARY KEY,
                points INTEGER NOT NULL DEFAULT 0,
                last_activity TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                activity TEXT NOT NULL,
                details TEXT NOT NULL,
                evidence TEXT,
                points INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                submitted_at TEXT NOT NULL,
                reviewed_by INTEGER,
                reviewed_at TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS point_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                delta INTEGER NOT NULL,
                reason TEXT NOT NULL,
                actor_id INTEGER,
                created_at TEXT NOT NULL
            )
        """)

def ensure_member(conn, user_id):
    conn.execute("INSERT OR IGNORE INTO members(user_id) VALUES (?)", (user_id,))

def is_officer(interaction: discord.Interaction) -> bool:
    return interaction.user.guild_permissions.manage_guild or interaction.user.guild_permissions.administrator

class SlowBot(commands.Bot):
    async def setup_hook(self):
        init_db()
        if GUILD_ID:
            guild = discord.Object(id=GUILD_ID)
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
        else:
            await self.tree.sync()

intents = discord.Intents.default()
bot = SlowBot(command_prefix="!", intents=intents)

@bot.event
async def on_ready():
    print(f"SLOW Clan Bot online as {bot.user}")

@bot.tree.command(name="points", description="View your SLOW lifetime points.")
async def points(interaction: discord.Interaction, member: discord.Member = None):
    target = member or interaction.user
    with db() as conn:
        ensure_member(conn, target.id)
        row = conn.execute("SELECT points FROM members WHERE user_id=?", (target.id,)).fetchone()
    await interaction.response.send_message(
        f"🏆 **{target.display_name}** has **{row['points']} lifetime points**.",
        ephemeral=True
    )

@bot.tree.command(name="leaderboard", description="Show the SLOW lifetime points leaderboard.")
async def leaderboard(interaction: discord.Interaction):
    with db() as conn:
        rows = conn.execute(
            "SELECT user_id, points FROM members ORDER BY points DESC, user_id ASC LIMIT 10"
        ).fetchall()
    if not rows:
        return await interaction.response.send_message("No points have been awarded yet.")
    lines = []
    for i, row in enumerate(rows, 1):
        user = interaction.guild.get_member(row["user_id"]) if interaction.guild else None
        name = user.display_name if user else f"User {row['user_id']}"
        lines.append(f"**{i}.** {name} — **{row['points']} pts**")
    await interaction.response.send_message("🏆 **SLOW CLAN LEADERBOARD**\n" + "\n".join(lines))

@bot.tree.command(name="report", description="Submit a SLOW activity report for officer approval.")
@app_commands.choices(activity=[
    app_commands.Choice(name="Clan event / conflict (+2)", value="conflict"),
    app_commands.Choice(name="Help defend against a raid (+2)", value="defend"),
    app_commands.Choice(name="Help raid an enemy base (+2)", value="raid"),
    app_commands.Choice(name="Help with a sell run (+1)", value="sell_run"),
])
async def report(interaction: discord.Interaction, activity: app_commands.Choice[str],
                 details: str, evidence: str = ""):
    if len(details) > 500 or len(evidence) > 500:
        return await interaction.response.send_message("Keep details and evidence links under 500 characters.", ephemeral=True)
    now = datetime.now(timezone.utc).isoformat()
    with db() as conn:
        ensure_member(conn, interaction.user.id)
        cur = conn.execute(
            """INSERT INTO reports(user_id, activity, details, evidence, points, submitted_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (interaction.user.id, activity.value, details, evidence, REWARDS[activity.value], now)
        )
        report_id = cur.lastrowid
    await interaction.response.send_message(
        f"📋 Report **#{report_id}** submitted: **{ACTIVITY_LABELS[activity.value]}** "
        f"({REWARDS[activity.value]} pts requested). An officer must approve it.",
        ephemeral=True
    )

@bot.tree.command(name="pending", description="List pending SLOW activity reports (officers only).")
async def pending(interaction: discord.Interaction):
    if not is_officer(interaction):
        return await interaction.response.send_message("Officer permission required (Manage Server).", ephemeral=True)
    with db() as conn:
        rows = conn.execute(
            "SELECT * FROM reports WHERE status='pending' ORDER BY submitted_at ASC LIMIT 15"
        ).fetchall()
    if not rows:
        return await interaction.response.send_message("There are no pending reports.", ephemeral=True)
    lines = []
    for r in rows:
        label = ACTIVITY_LABELS.get(r["activity"], r["activity"])
        lines.append(f"**#{r['id']}** <@{r['user_id']}> — {label} (+{r['points']})\n"
                     f"Details: {r['details']}\nEvidence: {r['evidence'] or 'Not supplied'}")
    await interaction.response.send_message("\n\n".join(lines), ephemeral=True)

async def review_report(interaction: discord.Interaction, report_id: int, approve: bool):
    if not is_officer(interaction):
        return await interaction.response.send_message("Officer permission required (Manage Server).", ephemeral=True)
    now = datetime.now(timezone.utc).isoformat()
    with db() as conn:
        row = conn.execute("SELECT * FROM reports WHERE id=?", (report_id,)).fetchone()
        if not row:
            return await interaction.response.send_message("Report not found.", ephemeral=True)
        if row["status"] != "pending":
            return await interaction.response.send_message("That report has already been reviewed.", ephemeral=True)
        status = "approved" if approve else "rejected"
        conn.execute(
            "UPDATE reports SET status=?, reviewed_by=?, reviewed_at=? WHERE id=?",
            (status, interaction.user.id, now, report_id)
        )
        if approve:
            ensure_member(conn, row["user_id"])
            conn.execute("UPDATE members SET points=points+?, last_activity=? WHERE user_id=?",
                         (row["points"], now, row["user_id"]))
            conn.execute(
                "INSERT INTO point_log(user_id, delta, reason, actor_id, created_at) VALUES (?, ?, ?, ?, ?)",
                (row["user_id"], row["points"], f"Approved report #{report_id}: {ACTIVITY_LABELS[row['activity']]}", interaction.user.id, now)
            )
    result = "approved and points awarded" if approve else "rejected; no points awarded"
    await interaction.response.send_message(f"Report **#{report_id}** {result}.", ephemeral=True)

@bot.tree.command(name="approve", description="Approve a pending activity report (officers only).")
async def approve(interaction: discord.Interaction, report_id: int):
    await review_report(interaction, report_id, True)

@bot.tree.command(name="reject", description="Reject a pending activity report (officers only).")
async def reject(interaction: discord.Interaction, report_id: int):
    await review_report(interaction, report_id, False)

@bot.tree.command(name="addpoints", description="Manually award points (officers only).")
async def addpoints(interaction: discord.Interaction, member: discord.Member, amount: app_commands.Range[int, 1, 1000], reason: str):
    if not is_officer(interaction):
        return await interaction.response.send_message("Officer permission required (Manage Server).", ephemeral=True)
    now = datetime.now(timezone.utc).isoformat()
    with db() as conn:
        ensure_member(conn, member.id)
        conn.execute("UPDATE members SET points=points+?, last_activity=? WHERE user_id=?", (amount, now, member.id))
        conn.execute("INSERT INTO point_log(user_id, delta, reason, actor_id, created_at) VALUES (?, ?, ?, ?, ?)",
                     (member.id, amount, reason[:300], interaction.user.id, now))
    await interaction.response.send_message(f"Awarded **{amount}** points to {member.mention}.", ephemeral=True)

@bot.tree.command(name="activity", description="Record that you are active today (does not award points).")
async def activity(interaction: discord.Interaction):
    now = datetime.now(timezone.utc).isoformat()
    with db() as conn:
        ensure_member(conn, interaction.user.id)
        conn.execute("UPDATE members SET last_activity=? WHERE user_id=?", (now, interaction.user.id))
    await interaction.response.send_message("✅ Your activity check-in is recorded. This does not award points.", ephemeral=True)

bot.run(TOKEN)
