import discord
from discord import app_commands
from discord.ext import commands
import json
import logging
import os
import tempfile
from datetime import datetime, timedelta
import random

from vars import GAMBLINGTOKEN  # Dein Bot-Token

logger = logging.getLogger(__name__)

# ----------------------------------------------------------
#   Datenbank (JSON)
# ----------------------------------------------------------
DATA_FILE = "data.json"

def load_data():
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as file:
            content = file.read()
    except FileNotFoundError:
        return {}

    if not content.strip():
        logger.warning(
            "%s is empty; initializing gambling data to an empty object. "
            "The previous data could not be recovered.",
            DATA_FILE,
        )
        save_data({})
        return {}

    try:
        data = json.loads(content)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{DATA_FILE} contains invalid JSON.") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{DATA_FILE} must contain a JSON object.")
    return data

def save_data(data):
    data_path = os.path.abspath(DATA_FILE)
    data_dir = os.path.dirname(data_path)
    os.makedirs(data_dir, exist_ok=True)

    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=data_dir,
            prefix="data.",
            suffix=".tmp",
            delete=False,
        ) as file:
            temporary_path = file.name
            json.dump(data, file, indent=4)
        os.replace(temporary_path, data_path)
    finally:
        if temporary_path and os.path.exists(temporary_path):
            os.remove(temporary_path)

data = load_data()

# ----------------------------------------------------------
#   Helper-Funktionen
# ----------------------------------------------------------
def get_user(uid: str):
    if uid not in data:
        data[uid] = {
            "points": 0,
            "streak": 0,
            "last_daily": None,
            "total_wins": 0,
            "total_losses": 0
        }
    return data[uid]

def update_daily(uid: str):
    user = get_user(uid)
    now = datetime.utcnow()

    if user["last_daily"] is not None:
        last = datetime.fromisoformat(user["last_daily"])
        if now - last < timedelta(hours=23):
            return False, user  # schon abgeholt
        if now - last > timedelta(hours=48):
            user["streak"] = 0  # Streak reset

    user["streak"] += 1
    user["points"] += 10

    if user["streak"] % 7 == 0:
        user["points"] += 20  # Bonus

    user["last_daily"] = now.isoformat()
    save_data(data)
    return True, user

def gamble(uid: str):
    user = get_user(uid)
    if user.get("points", 0) < 50:  # sicherstellen, dass neue User 0 Punkte haben
        return "notenough", 0

    user["points"] -= 50
    result = random.random()

    if result < 0.30:  # 30% → +300 Punkte
        win = 300
        user["points"] += win
        user["total_wins"] += 1
        outcome = ("win", win)
    elif result < 0.30 + 0.15:  # 15% → +150 Punkte
        win = 150
        user["points"] += win
        user["total_wins"] += 1
        outcome = ("win", win)
    elif result < 0.30 + 0.15 + 0.25:  # 25% → -50 Punkte
        user["total_losses"] += 1
        outcome = ("lose", 50)
    elif result < 0.30 + 0.15 + 0.25 + 0.20:  # 20% → -100 Punkte
        lose = 100
        user["points"] = max(0, user["points"] - lose)
        user["total_losses"] += 1
        outcome = ("biglose", lose)
    else:  # letzte 10% → alles verlieren
        lost = user["points"]
        user["points"] = 0
        user["total_losses"] += 1
        outcome = ("wipe", lost)

    save_data(data)
    return outcome

# ----------------------------------------------------------
#   Discord Bot Setup
# ----------------------------------------------------------
intents = discord.Intents.default()
intents.message_content = True
bot = commands.Bot(command_prefix="!", intents=intents)

@bot.event
async def on_ready():
    try:
        await bot.tree.sync()
        print(f"Bot ist online als {bot.user}")
    except Exception as e:
        print("Fehler beim Sync:", e)
    await bot.change_presence(status=discord.Status.invisible)

# ----------------------------------------------------------
#   Slash Commands
# ----------------------------------------------------------
@bot.tree.command(name="daily", description="Hole dir deine täglichen Rodeo-Punkte!")
async def daily(interaction: discord.Interaction):
    success, user = update_daily(str(interaction.user.id))
    if not success:
        await interaction.response.send_message(
            "🔔 Du hast deine Daily-Belohnung heute schon abgeholt!",
            ephemeral=True
        )
        return

    bonus = " 🎁 **(Bonus!)**" if user["streak"] % 7 == 0 else ""
    await interaction.response.send_message(
        f"🐎 **Daily abgeholt!**\n"
        f"+10 Punkte{bonus}\n"
        f"🔥 Streak: `{user['streak']}` Tage\n"
        f"💰 Punkte: `{user['points']}`",
        ephemeral=True
    )

@bot.tree.command(name="gamble", description="Setze 50 Punkte und versuche dein Glück!")
async def gamble_cmd(interaction: discord.Interaction):
    uid = str(interaction.user.id)
    outcome, value = gamble(uid)

    if outcome == "notenough":
        await interaction.response.send_message(
            "❌ Du hast nicht genug Punkte (50 nötig)!",
            ephemeral=True
        )
        return

    if outcome == "win":
        await interaction.response.send_message(
            f"🎉 **Gewonnen!** Du erhältst **+{value} Punkte!**",
            ephemeral=True
        )
    elif outcome == "lose":
        await interaction.response.send_message(
            f"💥 Verloren! 50 Punkte futsch...",
            ephemeral=True
        )
    elif outcome == "biglose":
        await interaction.response.send_message(
            f"💀 Schlimmer Verlust! Du verlierst **{value} Punkte!**",
            ephemeral=True
        )
    else:  # wipe
        await interaction.response.send_message(
            f"💀 **Oh nein!** Rodeo-Absturz… du verlierst **alle Punkte ({value})!**",
            ephemeral=True
        )

@bot.tree.command(name="stats", description="Zeigt deine Rodeo-Statistiken an.")
async def stats(interaction: discord.Interaction):
    user = get_user(str(interaction.user.id))
    await interaction.response.send_message(
        f"📊 **Deine Rodeo-Stats:**\n"
        f"💰 Punkte: `{user['points']}`\n"
        f"🔥 Streak: `{user['streak']}`\n"
        f"🏆 Gewinne: `{user['total_wins']}`\n"
        f"💀 Verluste: `{user['total_losses']}`",
        ephemeral=True
    )

@bot.tree.command(name="leaderboard", description="Zeigt die Top-Spieler.")
async def leaderboard(interaction: discord.Interaction):
    board = sorted(data.items(), key=lambda x: x[1]["points"], reverse=True)
    text = "**🏅 Rodeo Leaderboard**\n\n"
    for idx, (uid, user) in enumerate(board[:10], 1):
        text += f"**#{idx}** <@{uid}> – {user['points']} Punkte\n"

    await interaction.response.send_message(text, ephemeral=True)

# ----------------------------------------------------------
#   Event: Status-Ping antworten
# ----------------------------------------------------------
@bot.event
async def on_message(message):
    # nur auf PING vom Status-Bot reagieren
    if message.content == "__STATUS_PING__" and message.author.bot:
        await message.channel.send(f"__STATUS_PONG__ {bot.user.id}", delete_after=1)

    # unbedingt andere commands weiter verarbeiten!
    await bot.process_commands(message)

# ----------------------------------------------------------
#   Start
# ----------------------------------------------------------
bot.run(GAMBLINGTOKEN)