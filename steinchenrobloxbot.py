import discord
from discord.ext import commands
from discord import app_commands
import io
import asyncio
import os
import re
import logging
from datetime import datetime
import dotenv
    
dotenv.load_dotenv()

TOKEN = os.getenv("TOKEN")
if not TOKEN:
    raise RuntimeError("Set the TOKEN environment variable before starting the bot.")

TICKET_KATEGORIE_ID = 1577411018206748722
BEWERBUNG_LOG_CHANNEL_ID = 1577411179025014825
TICKET_LOG_CHANNEL_ID = 1577411364132093952
ADMIN_ROLLE_ID = 1576672450819653712

# HIER deine Rollen-IDs eintragen - Rechtsklick auf Rolle -> ID kopieren
ROLLEN_IDS = {
    "Admin": 1577410101869019266,
    "Moderator": 1577410133753856150,
    "Developer": 1577410188925730867,
    "Supporter": 1577410248661139667,
}

TICKET_ROLLEN_IDS = {
    "Admin": 1577410101869019266,
    "Moderator": 1577410133753856150,
    "Developer": 1577410188925730867,
}

intents = discord.Intents.default()
intents.message_content = True
intents.members = True
bot = commands.Bot(command_prefix="!", intents=intents)
logger = logging.getLogger(__name__)

# ============ TRANSCRIPT FUNKTION ============

async def erstelle_transcript(channel):
    nachrichten = []
    async for msg in channel.history(limit=500, oldest_first=True):
        zeit = msg.created_at.strftime("%d.%m.%Y %H:%M:%S")
        inhalt = msg.content if msg.content else "[Embed / Bild / Anhang]"
        # Anhänge auch mitschreiben
        if msg.attachments:
            for a in msg.attachments:
                inhalt += f" [Anhang: {a.url}]"
        nachrichten.append(f"[{zeit}] {msg.author}: {inhalt}")

    text = "\n".join(nachrichten)
    if not text:
        text = "Keine Nachrichten im Ticket."
    return text

# ============ TICKET SYSTEM ============

class TicketModal(discord.ui.Modal, title="Ticket erstellen"):
    grund = discord.ui.TextInput(label="Worum geht es?", placeholder="z.B. Ich wurde gebannt...", style=discord.TextStyle.paragraph, required=True, max_length=500)

    async def on_submit(self, interaction: discord.Interaction):
        guild = interaction.guild
        kategorie = guild.get_channel(TICKET_KATEGORIE_ID)
        ticket_rollen = [guild.get_role(rid) for rid in TICKET_ROLLEN_IDS.values() if guild.get_role(rid) is not None]
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(read_messages=False),
            interaction.user: discord.PermissionOverwrite(read_messages=True, send_messages=True),
            **{ticket_rolle: discord.PermissionOverwrite(read_messages=True, send_messages=True) for ticket_rolle in ticket_rollen},
            guild.me: discord.PermissionOverwrite(read_messages=True, send_messages=True)
        }
        channel = await guild.create_text_channel(name=f"ticket-{interaction.user.name}", category=kategorie, overwrites=overwrites)
        embed = discord.Embed(title="🎫 Neues Ticket", color=0x00ff00)
        embed.add_field(name="User", value=interaction.user.mention, inline=False)
        embed.add_field(name="Grund", value=self.grund.value, inline=False)
        embed.set_footer(text="Mit 🔒 wird das Ticket geschlossen + Transcript gespeichert")
        await channel.send(content=f"{interaction.user.mention} {', '.join([ticket_rolle.mention for ticket_rolle in ticket_rollen])}", embed=embed, view=CloseView())
        await interaction.response.send_message(f"Ticket erstellt: {channel.mention}", ephemeral=True)

class CloseView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Ticket schließen", style=discord.ButtonStyle.red, emoji="🔒", custom_id="ticket:close")
    async def close(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("Transcript wird erstellt, Ticket schließt sich gleich... 📄")
        await asyncio.sleep(2)

        # 1. Transcript erstellen
        transcript_text = await erstelle_transcript(interaction.channel)
        datei = discord.File(fp=io.BytesIO(transcript_text.encode("utf-8")), filename=f"transcript-{interaction.channel.name}.txt")

        # 2. Ins Log schicken
        log = interaction.guild.get_channel(TICKET_LOG_CHANNEL_ID)
        if log:
            embed = discord.Embed(title="🔒 Ticket geschlossen", color=0xff0000, timestamp=datetime.now())
            embed.add_field(name="Ticket", value=interaction.channel.name, inline=True)
            embed.add_field(name="Geschlossen von", value=interaction.user.mention, inline=True)
            await log.send(embed=embed, file=datei)

        # 3. User per DM das Transcript schicken (optional, schlägt fehl wenn DMs zu)
        try:
            # Ersteller finden über Channel-Overwrites geht nicht sauber, deswegen nur Log
            pass
        except:
            pass

        # 4. Löschen
        await interaction.channel.delete()

class TicketView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
    @discord.ui.button(label="Ticket erstellen", style=discord.ButtonStyle.blurple, emoji="🎫", custom_id="ticket:create")
    async def erstellen(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(TicketModal())

# ============ BEWERBUNG ============

class BewerbungModal(discord.ui.Modal):
    def __init__(self, rolle: str):
        super().__init__(title=f"Bewerbung als {rolle}")
        self.rolle = rolle
        self.alter = discord.ui.TextInput(label="Wie alt bist du?", placeholder="z.B. 18", required=True, max_length=3)
        self.erfahrung = discord.ui.TextInput(label="Erfahrung?", style=discord.TextStyle.paragraph, required=True)
        self.warum = discord.ui.TextInput(label="Warum du?", style=discord.TextStyle.paragraph, required=True)
        self.zeit = discord.ui.TextInput(label="Wie viel Zeit pro Woche?", placeholder="z.B. 10 Stunden", required=True)
        self.add_item(self.alter); self.add_item(self.erfahrung); self.add_item(self.warum); self.add_item(self.zeit)

    async def on_submit(self, interaction: discord.Interaction):
        guild = interaction.guild
        log = guild.get_channel(BEWERBUNG_LOG_CHANNEL_ID) if guild else None
        if log is None:
            await interaction.response.send_message(
                "Die Bewerbung konnte nicht zugestellt werden: Der Bewerbungs-Logkanal wurde nicht gefunden.",
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)
        embed = discord.Embed(title=f"📝 Neue Bewerbung: {self.rolle}", color=0x0099ff)
        embed.add_field(name="User", value=f"{interaction.user.mention} ({interaction.user})", inline=False)
        embed.add_field(name="Alter", value=self.alter.value, inline=True)
        embed.add_field(name="Zeit / Woche", value=self.zeit.value, inline=True)
        embed.add_field(name="Erfahrung", value=self.erfahrung.value, inline=False)
        embed.add_field(name="Warum du?", value=self.warum.value, inline=False)
        await log.send(embed=embed, view=BewerbungEntscheidungView(interaction.user.id, self.rolle))
        await interaction.followup.send("Deine Bewerbung wurde abgeschickt! ✅", ephemeral=True)


async def get_or_fetch_member(guild: discord.Guild, user_id: int):
    member = guild.get_member(user_id)
    if member is not None:
        return member
    try:
        return await guild.fetch_member(user_id)
    except discord.NotFound:
        return None


class BewerbungEntscheidungView(discord.ui.View):
    def __init__(self, user_id: int, rolle: str):
        super().__init__(timeout=None)
        self.user_id = user_id
        self.rolle = rolle

    @discord.ui.button(label="Annehmen", style=discord.ButtonStyle.green, emoji="✅", custom_id="application:accept")
    async def annehmen(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        user = await get_or_fetch_member(guild, self.user_id)
        rolle_id = ROLLEN_IDS.get(self.rolle)
        rolle_obj = guild.get_role(rolle_id) if rolle_id else None

        # NEU: Rolle automatisch geben
        if user and rolle_obj:
            try:
                await user.add_roles(rolle_obj, reason=f"Bewerbung als {self.rolle} angenommen")
                rollen_text = f"Rolle {rolle_obj.mention} wurde vergeben."
            except Exception as e:
                rollen_text = f"Fehler beim Rollen vergeben: {e} - Bot-Rolle muss HÖHER sein als {self.rolle}!"
        else:
            rollen_text = "Rolle nicht gefunden - ID in ROLLEN_IDS prüfen!"

        if user:
            try: await user.send(f"🎉 Deine Bewerbung als **{self.rolle}** wurde **angenommen**! Du hast jetzt die Rolle bekommen.")
            except: pass

        await interaction.response.send_message(f"✅ <@{self.user_id}> als {self.rolle} angenommen.\n{rollen_text}", ephemeral=True)
        # Buttons deaktivieren, damit nicht doppelt geklickt wird
        for child in self.children: child.disabled = True
        await interaction.message.edit(view=self)
        self.stop()

    @discord.ui.button(label="Ablehnen", style=discord.ButtonStyle.red, emoji="❌", custom_id="application:reject")
    async def ablehnen(self, interaction: discord.Interaction, button: discord.ui.Button):
        user = await get_or_fetch_member(interaction.guild, self.user_id)
        if user:
            try: await user.send(f"❌ Deine Bewerbung als **{self.rolle}** wurde leider **abgelehnt**.")
            except: pass
        await interaction.response.send_message(f"❌ Bewerbung von <@{self.user_id}> abgelehnt.", ephemeral=True)
        for child in self.children: child.disabled = True
        await interaction.message.edit(view=self)
        self.stop()

class BewerbungView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
    @discord.ui.select(placeholder="Wähle eine Rolle...", custom_id="application:select", options=[
        discord.SelectOption(label="Admin", emoji="👑"),
        discord.SelectOption(label="Moderator", emoji="🛡️"),
        discord.SelectOption(label="Developer", emoji="💻"),
        discord.SelectOption(label="Supporter", emoji="🎧"),
    ])
    async def select(self, interaction: discord.Interaction, select: discord.ui.Select):
        await interaction.response.send_modal(BewerbungModal(select.values[0]))


def view_for_message(message: discord.Message):
    if not message.embeds:
        return None

    title = message.embeds[0].title or ""
    if title == "🎫 Support Ticket":
        view = TicketView()
    elif title == "📝 Bewerbung":
        view = BewerbungView()
    elif title.startswith("🎫 Neues Ticket"):
        view = CloseView()
    elif title.startswith("📝 Neue Bewerbung:"):
        user_field = next(
            (field.value for field in message.embeds[0].fields if field.name == "User"),
            "",
        )
        user_match = re.search(r"<@!?(\d+)>", user_field)
        role = title.partition(":")[2].strip()
        if not user_match or role not in ROLLEN_IDS:
            logger.warning("Cannot restore application buttons for message %s: missing applicant or role.", message.id)
            return None
        view = BewerbungEntscheidungView(int(user_match.group(1)), role)
    else:
        return None

    old_view = discord.ui.View.from_message(message, timeout=None)
    old_custom_ids = [item.custom_id for item in old_view.children]
    if len(old_custom_ids) != len(view.children) or any(custom_id is None for custom_id in old_custom_ids):
        logger.warning("Cannot restore buttons for message %s: component IDs do not match the expected view.", message.id)
        return None

    for item, custom_id in zip(view.children, old_custom_ids):
        item.custom_id = custom_id
    return view


async def restore_persistent_views():
    restored = 0
    for guild in bot.guilds:
        for channel in guild.text_channels:
            try:
                async for message in channel.history(limit=None):
                    if message.author.id != bot.user.id or not message.components:
                        continue
                    view = view_for_message(message)
                    if view is not None:
                        bot.add_view(view, message_id=message.id)
                        restored += 1
            except discord.Forbidden:
                logger.warning(
                    "Cannot restore buttons in channel %s (%s): Read Message History permission is missing.",
                    channel.name,
                    channel.id,
                )
    logger.info("Restored persistent views for %s messages.", restored)


# ============ COMMANDS ============

@bot.tree.command(name="ticket-setup", description="Ticket-Panel senden")
@app_commands.default_permissions(administrator=True)
async def ticket_setup(interaction: discord.Interaction):
    embed = discord.Embed(title="🎫 Support Ticket", description="Klicke auf den Button, um ein Ticket zu erstellen.", color=0x0099ff)
    await interaction.channel.send(embed=embed, view=TicketView())
    await interaction.response.send_message("Ticket-Panel erstellt!", ephemeral=True)


@bot.tree.command(name="bewerbung-setup", description="Bewerbungs-Panel senden")
@app_commands.default_permissions(administrator=True)
async def bewerbung_setup(interaction: discord.Interaction):
    embed = discord.Embed(title="📝 Bewerbung", description="👑 Admin\n🛡️ Moderator\n💻 Developer\n🎧 Supporter", color=0x0099ff)
    await interaction.channel.send(embed=embed, view=BewerbungView())
    await interaction.response.send_message("Bewerbungs-Panel erstellt!", ephemeral=True)

views_restored = False


@bot.event
async def on_ready():
    global views_restored
    if not views_restored:
        bot.add_view(TicketView())
        bot.add_view(CloseView())
        bot.add_view(BewerbungView())
        await restore_persistent_views()
        views_restored = True
    await bot.tree.sync()
    print(f"Bot online als {bot.user}")

bot.run(TOKEN)