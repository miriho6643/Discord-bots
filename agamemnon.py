import discord
from discord.ext import commands
import asyncio
import json
import logging
import os
import sys
import tempfile
from mcrcon import MCRcon
from vars import *
from aiohttp import web

for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")

logger = logging.getLogger(__name__)

# Intents setzen
intents = discord.Intents.default()
intents.message_content = True
intents.members = True
intents.presences = True

bot = commands.Bot(command_prefix="!", intents=intents)
invite_server_runner = None
discord_invite_url = None
invite_lock = asyncio.Lock()


async def discord_invite_response(request):
    global discord_invite_url

    if discord_invite_url is None:
        async with invite_lock:
            if discord_invite_url is None:
                try:
                    for guild in bot.guilds:
                        member = guild.me
                        if member is None:
                            continue
                        channel = discord.utils.find(
                            lambda candidate: candidate.permissions_for(member).create_instant_invite,
                            guild.text_channels,
                        )
                        if channel is not None:
                            invite = await channel.create_invite(max_age=0, max_uses=0)
                            discord_invite_url = invite.url
                            break
                except discord.HTTPException:
                    logger.exception("Failed to create a Discord invite for the HTTP endpoint.")
                    return web.Response(status=503, text="Unable to create a Discord invite.")

    if discord_invite_url is None:
        return web.Response(status=503, text="No channel is available to create a Discord invite.")
    return web.Response(text=f"{discord_invite_url}\n", content_type="text/plain")


async def start_invite_server():
    global invite_server_runner
    if invite_server_runner is not None:
        return

    app = web.Application()
    app.router.add_route("*", "/{path:.*}", discord_invite_response)
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        await web.TCPSite(runner, host="0.0.0.0", port=57).start()
    except Exception:
        await runner.cleanup()
        raise
    invite_server_runner = runner
    logger.info("Discord invite HTTP server listening on port 57.")

# =========================
# MEMBER VERIFICATION
# =========================
class MemberView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Akzeptieren", style=discord.ButtonStyle.blurple, custom_id="rules:accept")
    async def verify_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        role = discord.utils.get(interaction.guild.roles, name=MEMBER_ROLE_NAME)
        if role:
            await interaction.user.add_roles(role)
            await interaction.response.send_message("✅ Du hast die Regeln akzeptiert!", ephemeral=True)
        else:
            await interaction.response.send_message("❌ Rolle 'member' nicht gefunden.", ephemeral=True)

SUPPORT_PANEL_TEXT = (
    "Bei Fragen, Vorschlägen, Missbräuchen, Regelbrüchen und allem weiterem "
    "bitte auf den Knopf unter dieser Nachricht klicken um ein Ticket zu öffnen."
)


async def upsert_panel(channel_id: int, content: str, view: discord.ui.View):
    channel = bot.get_channel(channel_id)
    if channel is None:
        logger.error("Panel channel %s was not found.", channel_id)
        return

    async for message in channel.history(limit=100):
        if message.author.id == bot.user.id and message.content == content:
            await message.edit(content=content, view=view)
            return

    await channel.send(content, view=view, silent=True)


async def reset_channels():
    await upsert_panel(RULES_CHANNEL_ID, rules_text, MemberView())
    await upsert_panel(SUPPORT_CHANNEL_ID, SUPPORT_PANEL_TEXT, SupportView())
# =========================
# DATEN LADEN/SPEICHERN
# =========================
def load_data():
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as file:
            content = file.read()
    except FileNotFoundError:
        return {}

    if not content.strip():
        logger.warning(
            "%s is empty; initializing verification data to an empty object. "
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

def save_data(data: dict):
    data_path = os.path.abspath(DATA_FILE)
    data_dir = os.path.dirname(data_path)
    os.makedirs(data_dir, exist_ok=True)

    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=data_dir,
            prefix="verifications.",
            suffix=".tmp",
            delete=False,
        ) as file:
            temporary_path = file.name
            json.dump(data, file, ensure_ascii=False, indent=4)
        os.replace(temporary_path, data_path)
    finally:
        if temporary_path and os.path.exists(temporary_path):
            os.remove(temporary_path)

# =========================
# VOICE MOVE COMMANDS
# =========================
@bot.tree.command(name="move", description="Verschiebe einen Nutzer in einen anderen Voicechannel")
async def move(interaction: discord.Interaction, member: discord.Member, channel: discord.VoiceChannel):
    if member.voice:
        try:
            await member.move_to(channel)
            await interaction.response.send_message(
                f"🚚 {member.display_name} wurde in {channel.name} verschoben.", ephemeral=True
            )
        except discord.Forbidden:
            await interaction.response.send_message("⛔ Ich habe keine Berechtigung, das Mitglied zu verschieben.", ephemeral=True)
        except Exception as e:
            await interaction.response.send_message(f"❌ Fehler: {str(e)}", ephemeral=True)
    else:
        await interaction.response.send_message(f"❌ {member.display_name} ist nicht in einem Sprachkanal.", ephemeral=True)

@bot.tree.command(name="mvall", description="Verschiebt alle mit einer Rolle in einen Voicechannel")
async def mvall(interaction: discord.Interaction, role: discord.Role, channel: discord.VoiceChannel):
    moved = 0
    for member in role.members:
        if member.voice:
            try:
                await member.move_to(channel)
                moved += 1
            except Exception:
                pass
    await interaction.response.send_message(f"🚚 {moved} Mitglieder mit der Rolle {role.name} verschoben.", ephemeral=True)

# =========================
# VERIFIZIERUNG
# =========================
class VerificationModal(discord.ui.Modal, title="Verifizierung"):
    minecraft_name = discord.ui.TextInput(label="Minecraft-Name", placeholder="z. B. Miriho6643", required=False)

    async def on_submit(self, interaction: discord.Interaction):
        mc_name = self.minecraft_name.value or "-"
        discord_name = str(interaction.user)
        data = load_data()
        data[discord_name] = {"discord": str(interaction.user.id), "minecraft": mc_name}
        save_data(data)
        try:
            with MCRcon(RCON_HOST, RCON_PASSWORD) as mcr:
                mcr.command(f"whitelist add {mc_name}")
                mcr.command(f"whitelist reload")
        except:
            pass
        await interaction.response.send_message(
            f"✅ Verifiziert! Deine Daten wurden gespeichert und du wurdest gewhitelistet.." + (f"\nMinecraft: `{mc_name}`" if mc_name != "-" else ""),
            ephemeral=True
        )
        verified_role = discord.utils.get(interaction.guild.roles, name=VERIFIED_ROLE_NAME)
        if verified_role:
            try:
                await interaction.user.add_roles(verified_role)
            except:
                pass

class VerificationView(discord.ui.View):
    @discord.ui.button(label="Verifizieren", style=discord.ButtonStyle.blurple)
    async def verify_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        modal = VerificationModal()
        await interaction.response.send_modal(modal)

@bot.tree.command(name="verifizierung", description="Öffnet das Verifizierungs-Menü")
async def verifizierung(interaction: discord.Interaction):
    view = VerificationView()
    await interaction.response.send_message("👋 Klick unten auf den Button, um dich zu verifizieren:", view=view, ephemeral=True)

@bot.tree.command(name="verify", description="Öffnet das Verifizierungs-Menü")
async def verify(interaction: discord.Interaction):
    view = VerificationView()
    await interaction.response.send_message("👋 Klick unten auf den Button, um dich zu verifizieren:", view=view, ephemeral=True)

# =========================
# CHAT CODEWORD CHECK
# =========================

@bot.event
async def on_message(message):
    if message.author.bot:
        if message.content == "__STATUS_PING__":
            await message.channel.send(f"__STATUS_PONG__ {bot.user.id}", delete_after=1)
        return
    if message.guild and CODEWORD.lower() in message.content.lower():
        try:
            await message.delete()
        except discord.Forbidden:
            print(f"Fehler: Keine Berechtigung, Nachricht von {message.author} zu löschen.")
        vip_role = discord.utils.get(message.guild.roles, name=VIP_ROLE_NAME)
        if vip_role:
            try:
                await message.author.add_roles(vip_role)
                await message.channel.send(
                    f"✅ {message.author.mention} hat das Codewort und die Rolle **{VIP_ROLE_NAME}** erhalten!",
                    delete_after=10
                )
            except discord.Forbidden:
                print(f"Fehler: Keine Berechtigung, Rolle an {message.author} zu vergeben.")
        else:
            print(f"Fehler: Rolle '{VIP_ROLE_NAME}' existiert nicht.")
    await bot.process_commands(message)

# =========================
# SUPPORT TICKETS
# =========================
def load_ticket_counter():
    try:
        with open(TICKET_COUNTER_FILE, "r", encoding="utf-8") as file:
            content = file.read()
    except FileNotFoundError:
        return 0

    if not content.strip():
        logger.warning(
            "%s is empty; initializing the ticket counter to 0. "
            "The previous counter value could not be recovered.",
            TICKET_COUNTER_FILE,
        )
        save_ticket_counter(0)
        return 0

    try:
        data = json.loads(content)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{TICKET_COUNTER_FILE} contains invalid JSON.") from exc

    if not isinstance(data, dict):
        raise ValueError(f"{TICKET_COUNTER_FILE} must contain a JSON object.")

    counter = data.get("counter", 0)
    if isinstance(counter, bool) or not isinstance(counter, int) or counter < 0:
        raise ValueError(f"The counter in {TICKET_COUNTER_FILE} must be a non-negative integer.")
    return counter

def save_ticket_counter(value):
    counter_path = os.path.abspath(TICKET_COUNTER_FILE)
    counter_dir = os.path.dirname(counter_path)
    os.makedirs(counter_dir, exist_ok=True)

    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=counter_dir,
            prefix="ticket_counter.",
            suffix=".tmp",
            delete=False,
        ) as file:
            temporary_path = file.name
            json.dump({"counter": value}, file)
        os.replace(temporary_path, counter_path)
    finally:
        if temporary_path and os.path.exists(temporary_path):
            os.remove(temporary_path)

ticket_counter = load_ticket_counter()

class SupportModal(discord.ui.Modal, title="Support Ticket erstellen"):
    problem = discord.ui.TextInput(label="Problem", placeholder="Kurze Beschreibung...", required=True, max_length=100)
    beschreibung = discord.ui.TextInput(label="Beschreibung", style=discord.TextStyle.paragraph, placeholder="Details...", required=True, max_length=1000)
    startdatum = discord.ui.TextInput(label="Anfangsdatum", placeholder="z. B. 14.10.2025", required=True)

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        global ticket_counter
        ticket_counter += 1
        save_ticket_counter(ticket_counter)
        guild = interaction.guild
        support_channel = guild.get_channel(SUPPORT_CHANNEL_ID)
        if not support_channel:
            await interaction.response.send_message(f"❌ Der Support-Kanal `{SUPPORT_CHANNEL_ID}` wurde nicht gefunden.", ephemeral=True)
            return
        thread_name = f"ticket-{ticket_counter}"
        thread = await support_channel.create_thread(name=thread_name, type=discord.ChannelType.private_thread, reason=f"Support-Ticket von {interaction.user}")
        await thread.join()  # ⭐ DAS IST DER ENTSCHEIDENDE FIX
        embed = discord.Embed(title=f"🎫 Neues Support-Ticket #{ticket_counter}", color=discord.Color.blurple())
        embed.add_field(name="👤 Nutzer", value=interaction.user.mention, inline=False)
        embed.add_field(name="❓ Problem", value=self.problem.value, inline=False)
        embed.add_field(name="📝 Beschreibung", value=self.beschreibung.value, inline=False)
        embed.add_field(name="📅 Anfangsdatum", value=self.startdatum.value, inline=False)
        embed.set_footer(text="Das Support-Team wird sich bald melden ✅")
        await thread.send(embed=embed)
        support_role = discord.utils.get(guild.roles, name="Mods")

        # Ticket-Ersteller hinzufügen
        try:
            await thread.add_user(interaction.user)
        except:
            pass

        # Mods hinzufügen
        if support_role:
            for member in support_role.members:
                try:
                    await thread.add_user(member)
                except:
                    pass
        await interaction.followup.send(f"✅ Dein Ticket wurde erstellt: {thread.mention}", ephemeral=True)

class SupportView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Ticket erstellen", style=discord.ButtonStyle.primary, custom_id="support:create")
    async def create_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(SupportModal())

@bot.tree.command(name="support", description="Support-Ticket erstellen")
async def support_command(interaction: discord.Interaction):
    view = SupportView()
    await interaction.response.send_message("Klicke unten, um ein neues Support-Ticket zu erstellen:", view=view, ephemeral=True)

@bot.tree.command(name="closeticket", description="Schließt das aktuelle Ticket")
async def closeticket(interaction: discord.Interaction):

    if not interaction.channel:
        return

    # prüfen ob es ein Ticket Thread ist
    if not interaction.channel.name.startswith("ticket-"):
        await interaction.response.send_message(
            "❌ Dieser Befehl funktioniert nur in Ticket-Threads.",
            ephemeral=True
        )
        return

    await interaction.response.send_message("🔒 Ticket wird geschlossen...", ephemeral=True)

    await interaction.channel.send("🔒 Dieses Ticket wurde geschlossen.")

    try:
        await interaction.channel.edit(archived=True, locked=True)
    except Exception as e:
        print(e)

@bot.tree.command(name="resettickets", description="Setzt den Ticketcounter zurück")
async def resettickets(interaction: discord.Interaction):
    if any(role.name in ["Admins", "Mods"] for role in interaction.user.roles):
        global ticket_counter
        ticket_counter = 0
        save_ticket_counter(ticket_counter)
    await interaction.response.defer(ephemeral=True)

@bot.tree.command(name="resetchannels", description="Schreibt die Rules neu")
async def resetchannels(interaction: discord.Interaction):
    if any(role.name in ["Admins", "Mods"] for role in interaction.user.roles):
        await reset_channels()
    await interaction.response.defer(ephemeral=True)

# =========================
# BOT START
# =========================
views_registered = False


@bot.event
async def on_ready():
    global views_registered
    await start_invite_server()
    if not views_registered:
        bot.add_view(MemberView())
        bot.add_view(SupportView())
        views_registered = True
    print(f"Eingeloggt als {bot.user}")
    try:
        synced = await bot.tree.sync()
        print(f"Slash-Commands synchronisiert: {len(synced)}")
    except Exception as e:
        print(f"Fehler beim Synchronisieren: {e}")
    await reset_channels()
    await bot.change_presence(status=discord.Status.invisible)

bot.run(AGAMEMNONTOKEN)
