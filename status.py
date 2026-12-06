import discord
from discord.ext import tasks
from discord import app_commands, ui
import logging
import sys

for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")

import requests
import asyncio
from vars import *  # alle Tokens und statischen Variablen hier

logger = logging.getLogger(__name__)
intents = discord.Intents.default()
intents.message_content = True
intents.members = True  # nötig für Server-Mitglieder
bot = discord.Client(intents=intents)
tree = app_commands.CommandTree(bot)

# =========================
#   Globale Variablen
# =========================
responses = set()
BOT_TIMEOUT = 30  # Sekunden warten auf Antworten

# =========================
#   API-Funktionen
# =========================
def twitch_stats(user_login):
    url = "https://api.twitch.tv/helix/users"
    headers = {"Client-ID": CLIENT_ID, "Authorization": f"Bearer {OAUTH_TOKEN}"}
    params = {"login": user_login.lower()}
    r = requests.get(url, headers=headers, params=params)
    data = r.json().get("data", [{}])[0]
    return {"name": data.get("display_name"), "profile_image": data.get("profile_image_url"), "view_count": data.get("view_count")}

def twitch_live_status(user_login):
    url = "https://api.twitch.tv/helix/streams"
    headers = {"Client-ID": CLIENT_ID, "Authorization": f"Bearer {OAUTH_TOKEN}"}
    params = {"user_login": user_login.lower()}
    r = requests.get(url, headers=headers, params=params)
    data = r.json().get("data", [])
    if len(data) > 0:
        stream = data[0]
        return {"online": True, "title": stream.get("title"), "viewer_count": stream.get("viewer_count"), "game_name": stream.get("game_name")}
    else:
        return {"online": False, "title": None, "viewer_count": 0, "game_name": None}

def youtube_stats(channel_id):
    url = f"https://www.googleapis.com/youtube/v3/channels?part=statistics&id={channel_id}&key={YOUTUBE_API_KEY}"
    r = requests.get(url).json()
    stats = r["items"][0]["statistics"]
    return {"subs": stats["subscriberCount"], "views": stats["viewCount"], "videos": stats["videoCount"]}

def minecraft_stats(server):
    api = f"https://api.mcsrvstat.us/2/{server}"
    data = requests.get(api).json()
    return {"online": data.get("online", False), "players": data.get("players", {}).get("online", 0), "motd": data.get("motd", {}).get("clean", [""])[0], "version": data.get("version", "Unknown")}

def website_status(url):
    try:
        r = requests.get(url, timeout=5)
        return {"online": True, "status_code": r.status_code}
    except:
        return {"online": False, "status_code": None}

# =========================
#   Status-Checker für Bots
# =========================
INCLUDE_BOTS = INCLUDE_BOT_IDS  # in vars.py als Liste definieren
CHECK_INTERVAL = 60  # alle 60 Sekunden prüfen

bots_status = {}

@tasks.loop(seconds=CHECK_INTERVAL)
async def check_server_bots(channel):

    responses.clear()
    # PING senden, nach 1 Sekunde automatisch löschen
    await channel.send("__STATUS_PING__", delete_after=1)

    # warten, bis Bots antworten
    await asyncio.sleep(BOT_TIMEOUT)

    guild = channel.guild
    error = []

    for member in guild.members:
        # nur, wenn der Bot noch nicht geantwortet hat
        if member.bot and member.id not in responses:
            # nur Bots aus INCLUDE_BOTS prüfen
            if member.id in INCLUDE_BOTS:
                print(f"{member.name} antwortet nicht")
                error.append(member.name)

    if error != []:
        await bot.change_presence(status=discord.Status.idle, activity=discord.Game(f"{', '.join(error)} {'antworten' if len(error) > 1 else 'antwortet'} nicht"))
    else:
        await bot.change_presence(status=discord.Status.online, activity=discord.Game("Alles Gut!"))

# =========================
#   Event: Bots antworten auf PING
# =========================
@bot.event
async def on_message(message):
    if message.content == "__STATUS_PING__" and message.author != bot.user:
        await message.channel.send(f"__STATUS_PONG__ {bot.user.id}", delete_after=1)
    elif message.content.startswith("__STATUS_PONG__"):
        bot_id = int(message.content.split(" ")[1])
        responses.add(bot_id)

# =========================
#   UI-Klasse
# =========================
class StatusView(ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @ui.button(label="📺", style=discord.ButtonStyle.blurple, custom_id="btn_twitch_info")
    async def twitch_button(self, interaction: discord.Interaction, button: ui.Button):
        stats = twitch_stats(TWITCH_USERNAME)
        await interaction.response.send_message(f"**Twitch:** {stats['name']} | Views: {stats['view_count']}", ephemeral=True)

    @ui.button(label="🔴", style=discord.ButtonStyle.red, custom_id="btn_youtube_info")
    async def youtube_button(self, interaction: discord.Interaction, button: ui.Button):
        stats = youtube_stats(YOUTUBE_CHANNEL_ID)
        await interaction.response.send_message(f"**YouTube:** Subs: {stats['subs']} | Views: {stats['views']}", ephemeral=True)

    @ui.button(label="🟩", style=discord.ButtonStyle.green, custom_id="btn_mc_info")
    async def mc_button(self, interaction: discord.Interaction, button: ui.Button):
        stats = minecraft_stats(MINECRAFT_SERVER)
        await interaction.response.send_message(f"**Minecraft:** Online: {stats['online']} | Players: {stats['players']}", ephemeral=True)

    @ui.button(label="⚪", style=discord.ButtonStyle.gray, custom_id="btn_web_info")
    async def web_button(self, interaction: discord.Interaction, button: ui.Button):
        stats = website_status(WEBSITE_URL)
        await interaction.response.send_message(f"**Website:** Online: {stats['online']} | Status: {stats['status_code']}", ephemeral=True)

# =========================
#   Commands
# =========================
@tree.command(name="twitch", description="Zeigt den Twitch-Benutzernamen")
async def twitch(interaction: discord.Interaction):
    await interaction.response.send_message(f"Twitch Username: {TWITCH_USERNAME}", ephemeral=True)

@tree.command(name="youtube", description="Zeigt die YouTube Channel ID")
async def youtube(interaction: discord.Interaction):
    await interaction.response.send_message(f"YouTube Channel ID: {YOUTUBE_CHANNEL_ID}", ephemeral=True)

# =========================
#   On Ready
# =========================
status_view_registered = False


@bot.event
async def on_ready():
    global status_view_registered
    print(f"{bot.user} ist online!")

    await tree.sync()
    print("✅ Alle Slash-Commands synchronisiert!")
    if not status_view_registered:
        bot.add_view(StatusView())
        status_view_registered = True

    # Channel holen und Status-Checker starten
    pingpong_channel = bot.get_channel(PINGPONG_CHANNEL_ID)
    if pingpong_channel:
        check_server_bots.start(channel=pingpong_channel)
    else:
        logger.error("Status ping channel %s was not found.", PINGPONG_CHANNEL_ID)

    channel = bot.get_channel(STATUS_CHANNEL_ID)
    if not isinstance(channel, discord.TextChannel):
        logger.error("Status panel channel %s was not found or is not a text channel.", STATUS_CHANNEL_ID)
        return

    embed = discord.Embed(
        title="Statusbot Übersicht",
        description="📺 Twitch | 🔴 YouTube | 🟩 Minecraft | ⚪ Website",
        color=0x00ff00
    )
    embed.set_footer(text="Benutze die Emote-Buttons unten, um die Stats abzurufen!")
    panel = None
    try:
        async for message in channel.history(limit=100):
            if (
                message.author.id == bot.user.id
                and any(existing_embed.title == embed.title for existing_embed in message.embeds)
            ):
                panel = message
                break
    except discord.Forbidden:
        logger.warning(
            "Cannot search channel %s for the existing status panel; Read Message History is missing.",
            channel.id,
        )

    if panel:
        await panel.edit(embed=embed, view=StatusView())
    else:
        await channel.send(embed=embed, view=StatusView(), silent=True)

    await bot.change_presence(status=discord.Status.idle)

# =========================
#   Run Bot
# =========================
bot.run(STATUSTOKEN)