import os
import sqlite3
import discord
from discord import app_commands
from discord.ext import commands

TOKEN = os.getenv("DISCORD_TOKEN")
GUILD_ID = os.getenv("GUILD_ID")

DB_PATH = "slow_clan_bot.db"

ACTIVITIES = {
    "Clan Conflict": 2,
    "Help Defend a Base": 2,
    "Help Raid a Base": 2,
    "Sell Run": 1,
    "Other Activity": None,
}

def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                username TEXT NOT NULL,
                activity TEXT NOT NULL,
                event_name TEXT NOT NULL DEFAULT '',
                details TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                points INTEGER NOT NULL DEFAULT 0,
                officer_id INTEGER,
                officer_reason TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS point_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                username TEXT NOT NULL,
                points INTEGER NOT NULL,
                reason TEXT NOT NULL,
                officer_id INTEGER,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS activity_log (
                user_id INTEGER PRIMARY KEY,
                username TEXT NOT NULL,
                last_activity TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        # Migrate older databases without deleting existing reports or points.
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(reports)")}
        if "event_name" not in columns:
            conn.execute("ALTER TABLE reports ADD COLUMN event_name TEXT NOT NULL DEFAULT ''")
        if "officer_reason" not in columns:
            conn.execute("ALTER TABLE reports ADD COLUMN officer_reason TEXT")

def is_officer(interaction: discord.Interaction) -> bool:
    perms = interaction.user.guild_permissions
    return perms.manage_guild or perms.administrator

def total_points(user_id: int) -> int:
    with db() as conn:
        row = conn.execute(
            "SELECT COALESCE(SUM(points), 0) AS total FROM point_log WHERE user_id=?",
            (user_id,)
        ).fetchone()
        return int(row["total"])

intents = discord.Intents.default()
bot = commands.Bot(command_prefix="!", intents=intents)

@bot.event
async def on_ready():
    try:
        if GUILD_ID:
            guild = discord.Object(id=int(GUILD_ID))
            bot.tree.copy_global_to(guild=guild)
            synced = await bot.tree.sync(guild=guild)
            print(f"Synced {len(synced)} commands to guild {GUILD_ID}")
        else:
            synced = await bot.tree.sync()
            print(f"Synced {len(synced)} global commands")
    except Exception as exc:
        print(f"Command sync failed: {exc}")
    print(f"SLOW Clan Bot online as {bot.user}")

@bot.tree.command(name="report", description="Submit a clan activity report for officer review")
@app_commands.choices(activity=[
    app_commands.Choice(name="Clan Conflict (+2)", value="Clan Conflict"),
    app_commands.Choice(name="Help Defend a Base (+2)", value="Help Defend a Base"),
    app_commands.Choice(name="Help Raid a Base (+2)", value="Help Raid a Base"),
    app_commands.Choice(name="Sell Run (+1)", value="Sell Run"),
    app_commands.Choice(name="Other Activity (officer decides)", value="Other Activity"),
])
@app_commands.describe(
    activity="Choose the activity you took part in",
    event_name="Name of the event or activity",
    details="Describe what you did"
)
async def report(
    interaction: discord.Interaction,
    activity: app_commands.Choice[str],
    event_name: str,
    details: str
):
    if not interaction.guild:
        return await interaction.response.send_message("Use this command in the SLOW Discord server.", ephemeral=True)
    with db() as conn:
        cur = conn.execute(
            """INSERT INTO reports (user_id, username, activity, event_name, details)
               VALUES (?, ?, ?, ?, ?)""",
            (interaction.user.id, str(interaction.user), activity.value,
             event_name[:100], details[:1000])
        )
        report_id = cur.lastrowid
    await interaction.response.send_message(
        f"Your report **#{report_id}** has been submitted for officer review. No points are added until an officer approves it.",
        ephemeral=True
    )

@bot.tree.command(name="pending", description="View reports waiting for officer review")
async def pending(interaction: discord.Interaction):
    if not is_officer(interaction):
        return await interaction.response.send_message("Officers only.", ephemeral=True)
    with db() as conn:
        rows = conn.execute(
            "SELECT * FROM reports WHERE status='pending' ORDER BY id ASC LIMIT 15"
        ).fetchall()
    if not rows:
        return await interaction.response.send_message("There are no pending reports.", ephemeral=True)
    lines = []
    for r in rows:
        lines.append(
            f"**#{r['id']} — {discord.utils.escape_markdown(r['username'])}**\n"
            f"Activity: {r['activity']} | Event: {r['event_name'] or 'Not provided'}\n"
            f"What they did: {r['details']}"
        )
    await interaction.response.send_message("\n\n".join(lines), ephemeral=True)

@bot.tree.command(name="approve", description="Approve a report and award points")
@app_commands.describe(
    report_id="The report number shown by /pending",
    custom_points="Required only for Other Activity; choose how many points to award",
    reason="Required only for Other Activity; explain the custom award"
)
async def approve(
    interaction: discord.Interaction,
    report_id: int,
    custom_points: int = None,
    reason: str = None
):
    if not is_officer(interaction):
        return await interaction.response.send_message("Officers only.", ephemeral=True)
    with db() as conn:
        r = conn.execute("SELECT * FROM reports WHERE id=?", (report_id,)).fetchone()
        if not r:
            return await interaction.response.send_message("Report not found.", ephemeral=True)
        if r["status"] != "pending":
            return await interaction.response.send_message("That report has already been reviewed.", ephemeral=True)

        if r["activity"] == "Other Activity":
            if custom_points is None or not reason or not reason.strip():
                return await interaction.response.send_message(
                    "For Other Activity, provide both `custom_points` and `reason`.",
                    ephemeral=True
                )
            if custom_points < 0 or custom_points > 1000:
                return await interaction.response.send_message("Custom points must be between 0 and 1000.", ephemeral=True)
            points = custom_points
            award_reason = f"Other Activity — {reason.strip()}"
        else:
            points = ACTIVITIES.get(r["activity"])
            if points is None:
                return await interaction.response.send_message("This activity needs officer point review.", ephemeral=True)
            if custom_points is not None or reason:
                return await interaction.response.send_message(
                    "This activity has a fixed point value. Do not enter custom points or a reason.",
                    ephemeral=True
                )
            award_reason = f"{r['activity']} — {r['event_name']}"

        conn.execute(
            """UPDATE reports SET status='approved', points=?, officer_id=?, officer_reason=?
               WHERE id=?""",
            (points, interaction.user.id, award_reason, report_id)
        )
        if points > 0:
            conn.execute(
                "INSERT INTO point_log (user_id, username, points, reason, officer_id) VALUES (?, ?, ?, ?, ?)",
                (r["user_id"], r["username"], points, award_reason, interaction.user.id)
            )
    await interaction.response.send_message(
        f"Approved report **#{report_id}** for **{points} point(s)**."
    )

@bot.tree.command(name="reject", description="Reject a submitted activity report")
@app_commands.describe(report_id="The report number shown by /pending", reason="Why the report was rejected")
async def reject(interaction: discord.Interaction, report_id: int, reason: str = "No reason provided"):
    if not is_officer(interaction):
        return await interaction.response.send_message("Officers only.", ephemeral=True)
    with db() as conn:
        r = conn.execute("SELECT * FROM reports WHERE id=?", (report_id,)).fetchone()
        if not r:
            return await interaction.response.send_message("Report not found.", ephemeral=True)
        if r["status"] != "pending":
            return await interaction.response.send_message("That report has already been reviewed.", ephemeral=True)
        conn.execute(
            "UPDATE reports SET status='rejected', officer_id=?, officer_reason=? WHERE id=?",
            (interaction.user.id, reason[:500], report_id)
        )
    await interaction.response.send_message(f"Rejected report **#{report_id}**.")


@bot.tree.command(name="clearpending", description="Clear all reports waiting for officer review")
async def clearpending(interaction: discord.Interaction):
    if not is_officer(interaction):
        return await interaction.response.send_message("Officers only.", ephemeral=True)
    with db() as conn:
        cur = conn.execute(
            "UPDATE reports SET status='cleared', officer_id=?, officer_reason='Cleared by officer' WHERE status='pending'",
            (interaction.user.id,)
        )
        cleared_count = cur.rowcount
    await interaction.response.send_message(
        f"Cleared **{cleared_count}** pending report(s). Approved reports and player points were not changed."
    )

@bot.tree.command(name="addpoints", description="Manually award points to a member")
@app_commands.describe(member="Member receiving points", points="Number of points to award", reason="Reason for the award")
async def addpoints(interaction: discord.Interaction, member: discord.Member, points: app_commands.Range[int, 1, 1000], reason: str):
    if not is_officer(interaction):
        return await interaction.response.send_message("Officers only.", ephemeral=True)
    with db() as conn:
        conn.execute(
            "INSERT INTO point_log (user_id, username, points, reason, officer_id) VALUES (?, ?, ?, ?, ?)",
            (member.id, str(member), points, reason[:500], interaction.user.id)
        )
    await interaction.response.send_message(f"Awarded **{points} point(s)** to {member.mention}.")

@bot.tree.command(name="removepoints", description="Remove Player Points from a member")
@app_commands.describe(member="Member", points="Number of points to remove", reason="Required reason")
async def removepoints(interaction: discord.Interaction, member: discord.Member, points: app_commands.Range[int, 1, 100000], reason: str):
    if not is_officer(interaction):
        return await interaction.response.send_message("Officers only.", ephemeral=True)
    reason = reason.strip()
    if not reason:
        return await interaction.response.send_message("A reason is required.", ephemeral=True)
    with db() as conn:
        conn.execute(
            "INSERT INTO point_log (user_id, username, points, reason, officer_id) VALUES (?, ?, ?, ?, ?)",
            (member.id, str(member), -int(points), f"POINTS REMOVED: {reason[:500]}", interaction.user.id)
        )
    balance = total_points(member.id)
    await interaction.response.send_message(
        f"Removed **{points} Player Points** from {member.mention}. Reason: {discord.utils.escape_markdown(reason)}. New balance: **{balance} Player Points**."
    )

@bot.tree.command(name="points", description="Check your Player Points")
@app_commands.describe(member="Optional member to check")
async def points_cmd(interaction: discord.Interaction, member: discord.Member = None):
    target = member or interaction.user
    total = total_points(target.id)
    await interaction.response.send_message(f"**{target.display_name}** has **{total} Player Point(s)**.")

@bot.tree.command(name="leaderboard", description="Show the Show the SLOW Player Points leaderboard")
async def leaderboard(interaction: discord.Interaction):
    with db() as conn:
        rows = conn.execute(
            """SELECT user_id, username, SUM(points) AS total
               FROM point_log GROUP BY user_id, username
               ORDER BY total DESC LIMIT 10"""
        ).fetchall()
    if not rows:
        return await interaction.response.send_message("No points have been awarded yet.")
    lines = [
        f"**{i}.** {discord.utils.escape_markdown(r['username'])} — **{r['total']}**"
        for i, r in enumerate(rows, start=1)
    ]
    await interaction.response.send_message("🏆 **SLOW Player Points Leaderboard**\n" + "\n".join(lines))

@bot.tree.command(name="postleaderboard", description="Post the Player Points leaderboard for everyone to see")
async def postleaderboard(interaction: discord.Interaction):
    if not is_officer(interaction):
        return await interaction.response.send_message("Officers only.", ephemeral=True)
    with db() as conn:
        rows = conn.execute(
            "SELECT user_id, SUM(points) AS total FROM point_log GROUP BY user_id ORDER BY total DESC, user_id ASC"
        ).fetchall()
    lines = ["🏆 **SLOW Player Points Leaderboard**"]
    if not rows:
        lines.append("No player points have been recorded yet.")
    else:
        for rank, row in enumerate(rows, start=1):
            lines.append(f"**{rank}.** <@{row['user_id']}> — **{int(row['total'])} Player Points**")
    message = "\\n".join(lines)
    if len(message) > 1900:
        message = message[:1850] + "\\n… leaderboard shortened to fit Discord's message limit."
    await interaction.channel.send(message)
    await interaction.response.send_message("Leaderboard posted for everyone to see.", ephemeral=True)

@bot.tree.command(name="say", description="Send a message as the SLOW bot")
@app_commands.describe(message="The message the bot should send in this channel")
async def say(interaction: discord.Interaction, message: str):
    if not is_officer(interaction):
        return await interaction.response.send_message(
            "Officers only. You need Manage Server or Administrator permission.",
            ephemeral=True
        )
    if not interaction.channel or not hasattr(interaction.channel, "send"):
        return await interaction.response.send_message(
            "I can't send messages in this channel type.",
            ephemeral=True
        )
    if not message.strip():
        return await interaction.response.send_message(
            "Please enter a message to send.",
            ephemeral=True
        )
    if len(message) > 2000:
        return await interaction.response.send_message(
            "Your message is too long. Discord messages must be 2,000 characters or fewer.",
            ephemeral=True
        )

    # Acknowledge the slash command immediately so Discord does not time it out.
    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        safe_message = discord.utils.escape_mentions(message)
        await interaction.channel.send(safe_message)
        await interaction.edit_original_response(content="Your message has been posted.")
    except discord.Forbidden:
        await interaction.edit_original_response(
            content="I couldn't post that message. Give SLOW Clan Bot the View Channel and Send Messages permissions in this channel."
        )
    except discord.HTTPException as error:
        await interaction.edit_original_response(
            content=f"Discord couldn't send the message (HTTP error {error.status}). Check the bot's channel permissions and try again."
        )
    except Exception:
        await interaction.edit_original_response(
            content="Something went wrong while sending the message. Check Railway → Deployments → View Logs for the error."
        )

@bot.tree.command(name="activity", description="Record that you were active in the clan")
async def activity(interaction: discord.Interaction):
    with db() as conn:
        conn.execute(
            """INSERT INTO activity_log (user_id, username, last_activity)
               VALUES (?, ?, CURRENT_TIMESTAMP)
               ON CONFLICT(user_id) DO UPDATE SET
               username=excluded.username, last_activity=CURRENT_TIMESTAMP""",
            (interaction.user.id, str(interaction.user))
        )
    await interaction.response.send_message("Your activity has been recorded.", ephemeral=True)

if __name__ == "__main__":
    if not TOKEN:
        raise RuntimeError("DISCORD_TOKEN is missing. Add it in Railway Variables.")
    init_db()
    bot.run(TOKEN)
