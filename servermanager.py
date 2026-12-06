import discord
from discord.ext import commands, tasks
import os
import json
import logging
import signal
import tempfile
from vars import *

# ================== CONFIG ==================
UPLOAD_FOLDER = "uploads"
JSON_FILE = "json/subscriptions.json"
TICK_INTERVAL = 10
PRICE_PER_TICK = 0.000075
logger = logging.getLogger(__name__)
# ============================================

intents = discord.Intents.default()
intents.message_content = True
bot = commands.Bot(command_prefix="!", intents=intents)

os.makedirs(UPLOAD_FOLDER, exist_ok=True)

def save_json(data=None):
    if data is None:
        data = subscriptions
    data_path = os.path.abspath(JSON_FILE)
    data_dir = os.path.dirname(data_path)
    os.makedirs(data_dir, exist_ok=True)

    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=data_dir,
            prefix="subscriptions.",
            suffix=".tmp",
            delete=False,
        ) as file:
            temporary_path = file.name
            json.dump(data, file, indent=2)
        os.replace(temporary_path, data_path)
    finally:
        if temporary_path and os.path.exists(temporary_path):
            os.remove(temporary_path)


def load_subscriptions():
    try:
        with open(JSON_FILE, "r", encoding="utf-8") as file:
            content = file.read()
    except FileNotFoundError:
        return {}

    if not content.strip():
        logger.warning(
            "%s is empty; initializing subscriptions to an empty object. "
            "The previous subscription data could not be recovered.",
            JSON_FILE,
        )
        save_json({})
        return {}

    try:
        data = json.loads(content)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{JSON_FILE} contains invalid JSON.") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{JSON_FILE} must contain a JSON object.")
    return data


# ================== SUBSCRIPTIONS ==================
subscriptions = load_subscriptions()

# ================== HELPER FUNCTIONS ==================

def is_running(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False

def start_script(user_id):
    data = subscriptions[user_id]
    if data.get("pid"):
        return

    path = os.path.join(UPLOAD_FOLDER, f"{user_id}.py")
    if not os.path.exists(path):
        return

    pid = os.spawnlp(os.P_NOWAIT, "python3", "python3", path)
    data["pid"] = pid
    print(f"[RUN] Script {user_id} started (PID {pid})")
    save_json()

def stop_script(user_id):
    data = subscriptions.get(user_id)
    if not data:
        return
    pid = data.get("pid")
    if pid:
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    data["pid"] = None
    print(f"[STOP] Script {user_id} stopped")
    save_json()

def read_user_script(user_id):
    path = os.path.join(UPLOAD_FOLDER, f"{user_id}.py")
    if not os.path.exists(path):
        return None
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        return f.read()
    
async def build_approve_options():
    options = []

    for uid, data in subscriptions.items():
        if not data.get("approved"):
            try:
                user = await bot.fetch_user(int(uid))
                label = f"{user.name}"
            except:
                label = uid  # Fallback

            options.append(
                discord.SelectOption(
                    label=label,
                    value=uid
                )
            )

    if not options:
        options.append(
            discord.SelectOption(
                label="Keine offenen Anfragen",
                value="none",
                default=True
            )
        )

    return options


# ================== TICK TASK ==================
@tasks.loop(seconds=TICK_INTERVAL)
async def tick_task():
    for user_id, data in subscriptions.items():
        if not (data.get("active") and data.get("approved")):
            continue
        pid = data.get("pid")
        if pid and is_running(pid):
            data["ticks"] += 1
        else:
            data["pid"] = None
    save_json()

# ================== BOT EVENTS ==================
@bot.event
async def on_ready():
    print(f"Bot logged in as {bot.user}")
    if not tick_task.is_running():
        tick_task.start()
    for user_id, data in subscriptions.items():
        if data.get("approved") and data.get("active"):
            start_script(user_id)
    try:
        synced = await bot.tree.sync()
        print(f"Slash-Commands synchronisiert: {len(synced)}")
    except Exception as e:
        print(f"Fehler beim Synchronisieren: {e}")
    await bot.change_presence(status=discord.Status.online, activity=discord.Game("Managing subscriptions"))

@bot.event
async def on_message(message):
    if message.author == bot.user:
        return

    if message.attachments:
        attachment = message.attachments[0]
        if not attachment.filename.endswith(".py"):
            await message.add_reaction("❌")
            return

        uid = str(message.author.id)
        path = os.path.join(UPLOAD_FOLDER, f"{uid}.py")
        await attachment.save(path)

        if uid not in subscriptions:
            subscriptions[uid] = {"approved": False, "active": False, "ticks": 0, "pid": None}
        else:
            subscriptions[uid]["approved"] = False
            subscriptions[uid]["active"] = False
            subscriptions[uid]["pid"] = None

        save_json()
        await message.add_reaction("✅")
        await message.channel.send(
            "Manage subscription:", view=SubscriptionView(message.author.id), ephemeral=True, delete_after=600
        )

    await bot.process_commands(message)

# ================== BUTTONS ==================
class SubscriptionView(discord.ui.View):
    def __init__(self, user_id):
        super().__init__()
        self.user_id = str(user_id)
        label = "Activate subscription"
        style = discord.ButtonStyle.green
        if subscriptions.get(self.user_id, {}).get("active"):
            label = "End subscription"
            style = discord.ButtonStyle.red
        self.button = discord.ui.Button(label=label, style=style)
        self.button.callback = self.toggle_subscription
        self.add_item(self.button)

    async def toggle_subscription(self, interaction: discord.Interaction):
        data = subscriptions.get(self.user_id)
        if not data or not data.get("approved"):
            await interaction.response.send_message("❌ Not approved yet", ephemeral=True)
            return
        if data.get("active"):
            data["active"] = False
            stop_script(self.user_id)
            self.button.label = "Activate subscription"
            self.button.style = discord.ButtonStyle.green
            await interaction.response.edit_message(view=self)
            await interaction.followup.send(
                "🛑 Subscription ended. Total cost: " + str(float(round(subscriptions.get(self.user_id, {}).get("ticks")*PRICE_PER_TICK, 2))) + "€",
                ephemeral=True
            )
            os.remove(f"{UPLOAD_FOLDER}/{interaction.user.id}.py")
        else:
            data["active"] = True
            start_script(self.user_id)
            self.button.label = "End subscription"
            self.button.style = discord.ButtonStyle.red
            await interaction.response.edit_message(view=self)
            await interaction.followup.send("✅ Subscription activated", ephemeral=True)
        save_json()

# ================== APPROVE UI ==================
class ApproveSelect(discord.ui.Select):
    def __init__(self, options):
        super().__init__(
            placeholder="Wähle einen User zur Prüfung aus …",
            options=options,
            min_values=1,
            max_values=1
        )

    async def callback(self, interaction: discord.Interaction):
        uid = self.values[0]

        if uid == "none":
            await interaction.response.send_message(
                "Keine offenen Anfragen.",
                ephemeral=True
            )
            return

        script = read_user_script(uid)
        if not script:
            await interaction.response.send_message(
                "❌ Script nicht gefunden.",
                ephemeral=True
            )
            return

        preview = script[:1800]

        await interaction.response.send_message(
            f"```py\n{preview}\n```",
            view=ApproveActionView(uid),
            ephemeral=True
        )

class ApproveActionView(discord.ui.View):
    def __init__(self, user_id):
        super().__init__(timeout=300)
        self.user_id = str(user_id)

    @discord.ui.button(label="✅ Accept", style=discord.ButtonStyle.green)
    async def accept(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.user_id not in subscriptions:
            await interaction.response.send_message("❌ Eintrag existiert nicht mehr.", ephemeral=True)
            return
        subscriptions[self.user_id]["approved"] = True
        save_json()
        await interaction.response.send_message(f"✅ Script von `{self.user_id}` wurde freigegeben.", ephemeral=True)

    @discord.ui.button(label="❌ Reject", style=discord.ButtonStyle.red)
    async def reject(self, interaction: discord.Interaction, button: discord.ui.Button):
        path = os.path.join(UPLOAD_FOLDER, f"{self.user_id}.py")
        if os.path.exists(path):
            os.remove(path)
        subscriptions.pop(self.user_id, None)
        save_json()
        await interaction.response.send_message(f"❌ Script von `{self.user_id}` wurde abgelehnt und gelöscht.", ephemeral=True)

class ApproveSelectView(discord.ui.View):
    def __init__(self, options):
        super().__init__(timeout=300)
        self.add_item(ApproveSelect(options))

# ================== COMMANDS ==================
@bot.tree.command(name="sub", description="Manage subscription")
async def abo(interaction: discord.Interaction):
    if os.path.exists(f"{UPLOAD_FOLDER}/{interaction.user.id}.py"):
        await interaction.response.send_message(
            "Manage subscription:", view=SubscriptionView(interaction.user.id), ephemeral=True
        )
    else:
        await interaction.response.send_message("You can now upload your file.", ephemeral=True)

@bot.tree.command(name="approve", description="Approve uploaded scripts")
async def approve(interaction: discord.Interaction):
    if interaction.user.id not in ADMINS:
        await interaction.response.send_message(
            "❌ You are not an admin",
            ephemeral=True
        )
        return

    options = await build_approve_options()

    await interaction.response.send_message(
        "Wähle einen User zur Prüfung:",
        view=ApproveSelectView(options),
        ephemeral=True
    )

@bot.tree.command(name="payout", description="Show payout for a user")
async def payout(interaction: discord.Interaction, user: discord.User):
    uid = str(user.id)
    if uid not in subscriptions:
        await interaction.response.send_message("❌ Kein Eintrag gefunden.", ephemeral=True)
        return
    ticks = subscriptions[uid].get("ticks", 0)
    amount = round(ticks * PRICE_PER_TICK, 4)
    await interaction.response.send_message(
        f"💰 **Payout für {user.name}**\nTicks: `{ticks}`\nBetrag: **{amount} €**",
        ephemeral=True
    )

@bot.event
async def on_message(message):
    # nur auf PING vom Status-Bot reagieren
    if message.content == "__STATUS_PING__" and message.author.bot:
        # eigene PONG-Antwort, automatisch nach 1 Sekunde gelöscht
        await message.channel.send(f"__STATUS_PONG__ {bot.user.id}", delete_after=1)

# ================== START ==================
bot.run(MANAGERTOKEN)
