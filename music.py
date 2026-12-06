import discord
from discord.ext import commands
import yt_dlp
import asyncio
from vars import *

intents = discord.Intents.default()
intents.message_content = True
intents.voice_states = True

bot = commands.Bot(command_prefix="!", intents=intents)

# speichert VoiceClients pro Guild
voice_clients = {}

@bot.event
async def on_ready():
    print(f"Eingeloggt als {bot.user}")
    try:
        synced = await bot.tree.sync()
        print(f"Slash-Commands synchronisiert: {len(synced)}")
    except Exception as e:
        print(f"Fehler beim Synchronisieren: {e}")
    await bot.change_presence(status=discord.Status.invisible)

# ========================================
# YT-DLP Funktion für Song
# ========================================
def get_audio_source(query: str):
    """Schnellerer Audio-Stream mit weniger Overhead"""
    ydl_opts = {
        "format": "bestaudio[ext=webm]/bestaudio/best",
        "noplaylist": True,
        "quiet": True,
        "default_search": "ytsearch1",  # nur 1 Ergebnis
        "source_address": "0.0.0.0",    # verhindert IPv6-Hänger
        "extract_flat": False,
    }

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(query, download=False)
        if "entries" in info:
            info = info["entries"][0]
        url = info["url"]

    # Hier direkt FFMPEG starten – weniger reconnects = schnellerer Start
    return discord.FFmpegPCMAudio(
        url,
        before_options="-nostdin -reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 2",
        options="-vn"
    )

# ========================================
# /music Command
# ========================================
@bot.tree.command(name="music", description="Spielt Musik in einem Voicechannel ab")
async def music(interaction: discord.Interaction, channel: discord.VoiceChannel, *, song: str):
    await interaction.response.defer()  # ack
    try:
        # Bot dem Channel joinen
        voice_client = voice_clients.get(interaction.guild.id)
        if voice_client and voice_client.is_connected():
            await voice_client.move_to(channel)
        else:
            voice_client = await channel.connect()
            voice_clients[interaction.guild.id] = voice_client

        # Audioquelle erstellen
        source = get_audio_source(song)

        # Falls schon am abspielen, stoppen
        if voice_client.is_playing():
            voice_client.stop()

        voice_client.play(source)
        await interaction.followup.send(f"🎵 Jetzt läuft: **{song}** in {channel.mention}")

        # Warten bis Song fertig ist, dann disconnect
        while voice_client.is_playing():
            await asyncio.sleep(1)
        await voice_client.disconnect()
        voice_clients.pop(interaction.guild.id, None)
    except Exception as e:
        await interaction.followup.send(f"❌ Fehler: {e}")

# ========================================
# /stopmusic Command
# ========================================
@bot.tree.command(name="stopmusic", description="Stoppt die aktuelle Musik")
async def stopmusic(interaction: discord.Interaction):
    voice_client = voice_clients.get(interaction.guild.id)
    if voice_client and voice_client.is_connected():
        if voice_client.is_playing():
            voice_client.stop()
            await voice_client.disconnect()
            voice_clients.pop(interaction.guild.id, None)
            await interaction.response.send_message("⏹ Musik gestoppt und Bot getrennt.")
        else:
            await interaction.response.send_message("⚠ Es läuft gerade keine Musik.")
    else:
        await interaction.response.send_message("⚠ Der Bot ist in keinem Voice-Channel verbunden.")

@bot.event
async def on_message(message):
    # nur auf PING vom Status-Bot reagieren
    if message.content == "__STATUS_PING__" and message.author.bot:
        # eigene PONG-Antwort, automatisch nach 1 Sekunde gelöscht
        await message.channel.send(f"__STATUS_PONG__ {bot.user.id}", delete_after=1)

# ========================================
# Bot starten
# ========================================
bot.run(MUSICTOKEN)
