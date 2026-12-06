import discord
from discord.ext import commands
from vars import *
import asyncio
import sys

for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")

# =========================
# Discord Bot Setup
# =========================

intents = discord.Intents.default()
intents.message_content = True
intents.members = True  # falls du es später brauchst
bot = commands.Bot(command_prefix="!", intents=intents)

# Mapping: original_message_id → {zielkanal_id: webhook_message_id}
message_map = {}

# =========================
# Hilfsfunktionen
# =========================
async def get_or_create_webhook(channel: discord.TextChannel):
    webhooks = await channel.webhooks()
    for wh in webhooks:
        if wh.name == "Portal":
            return wh
    return await channel.create_webhook(name="Portal")


async def clone_attachments(message):
    files = []
    for attachment in message.attachments:
        try:
            fp = await attachment.to_file()
            files.append(fp)
        except:
            pass
    return files

# =========================
# Event: on_ready
# =========================
@bot.event
async def on_ready():
    print(f"✅ Discord Bot eingeloggt als {bot.user}")
    await bot.change_presence(status=discord.Status.invisible)

# =========================
# Event: on_message (Portal-Mirror + Status-Ping)
# =========================
@bot.event
async def on_message(message):

    # --- STATUS-PING ---
    if message.content == "__STATUS_PING__" and message.author.bot:
        await message.channel.send(f"__STATUS_PONG__ {bot.user.id}", delete_after=1)

    # --- IGNORE BOT MESSAGES für Portal-Mirror ---
    if message.author.bot:
        return

    # --- Portal-Mirror ---
    if message.channel.id not in PORTAL_CHANNELS:
        return

    ziel_kanaele = [
        bot.get_channel(ch_id)
        for ch_id in PORTAL_CHANNELS
        if ch_id != message.channel.id
    ]

    files = await clone_attachments(message)
    embeds = [e for e in message.embeds]

    message_map[message.id] = {}

    for kanal in ziel_kanaele:
        if kanal is None:
            continue

        webhook = await get_or_create_webhook(kanal)

        payload = {
            "content": message.content or None,
            "username": message.author.display_name,
            "avatar_url": message.author.display_avatar.url,
            "wait": True
        }

        if embeds:
            payload["embeds"] = embeds

        if files:
            payload["files"] = files

        webhook_message = await webhook.send(**payload)

        message_map[message.id][kanal.id] = webhook_message.id

# =========================
# Event: on_message_edit
# =========================
@bot.event
async def on_message_edit(before, after):

    if after.author.bot or after.channel.id not in PORTAL_CHANNELS:
        return

    if after.id not in message_map:
        return

    files = await clone_attachments(after)
    embeds = [e for e in after.embeds]

    for kanal_id, webhook_msg_id in message_map[after.id].items():

        kanal = bot.get_channel(kanal_id)
        if kanal is None:
            continue

        webhook = await get_or_create_webhook(kanal)

        payload = {"content": after.content or None}

        if embeds:
            payload["embeds"] = embeds

        if files:
            payload["files"] = files

        try:
            await webhook.edit_message(message_id=webhook_msg_id, **payload)
        except Exception:
            pass

# =========================
# Event: on_message_delete
# =========================
@bot.event
async def on_message_delete(message):

    if message.channel.id not in PORTAL_CHANNELS:
        return

    if message.id not in message_map:
        return

    for kanal_id, webhook_msg_id in message_map[message.id].items():

        kanal = bot.get_channel(kanal_id)
        if kanal is None:
            continue

        webhook = await get_or_create_webhook(kanal)

        try:
            await webhook.delete_message(webhook_msg_id)
        except Exception:
            pass

    del message_map[message.id]

# =========================
# BOT START
# =========================
bot.run(PORTALTOKEN)