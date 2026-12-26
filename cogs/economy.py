import ast
import asyncio
import logging
import math
import operator
import os
import random
import re
import time
import uuid
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands, tasks
from discord.ui import View, Select, Button, Modal, TextInput
from pymongo import ReturnDocument, UpdateOne

try:  # only needed for the optional helper service
    import aiohttp
except ImportError:  # pragma: no cover
    aiohttp = None

log = logging.getLogger(__name__)

# ==========================================
# 0. CONSTANTS & HELPERS
# ==========================================

# Display name of the currency. The MongoDB field stays "crystals" so every
# existing profile keeps working with zero migration.
CURRENCY_NAME = "Vrelars"
CURRENCY_SINGULAR = "Vrelar"
CURRENCY_EMOJI = "✨"
DB_FIELD = "crystals"

ADMIN_IDS = [1477528681709830297]

MAX_ADMIN_GRANT = 1_000_000        # per-member cap for /giveall
MAX_ADMIN_ADJUST = 1_000_000_000   # cap for /adjustbalance

XPBOOST_DURATION = 24 * 3600       # seconds of Double XP per purchase
VAULT_BONUS_COOLDOWN = 24 * 3600
VAULT_BONUS_RATE = 0.02            # 2% of vault
VAULT_BONUS_MIN_VAULT = 100
VAULT_BONUS_CAP = 500

STREAK_MILESTONE_EVERY = 7
STREAK_MILESTONE_BONUS = 250

SHOP_CATALOG = {
    "guard": {
        "name": "Dragon Guard Role", "price": 500, "emoji": "🛡️", "kind": "role",
        "role_name": "Dragon Guard", "color": 0xE74C3C,
        "desc": "Claim the honorable Dragon Guard rank in the server.",
    },
    "aura": {
        "name": "Flame Aura Role", "price": 1500, "emoji": "🔥", "kind": "role",
        "role_name": "Flame Aura", "color": 0xFF7A00,
        "desc": "Show off a glowing fiery title in member lists.",
    },
    "xpboost": {
        "name": "Double XP Boost", "price": 800, "emoji": "⚡", "kind": "xpboost",
        "desc": "Double XP from messages for 24 hours (stacks by extending the timer).",
    },
}

QUEST_POOL = [
    {"type": "messages", "title": "Chatterbox of the Lair",
     "desc": "Chat in the server until you've earned XP from **{goal}** messages.", "goal": 15, "reward": 150},
    {"type": "games", "title": "Lair Gambler",
     "desc": "Play **{goal}** mini-games (`/slots`, `/roll`, `/cards`, `/highlow`).", "goal": 3, "reward": 200},
    {"type": "work", "title": "Faithful Worker",
     "desc": "Complete **{goal}** shifts with `/work`.", "goal": 2, "reward": 120},
]

GIVE_LINES = [
    "Flamy's eyes sparkle — generosity like that makes the whole lair glow! 🔥",
    "A Vrelar shared is a Vrelar that returns tenfold... or so Flamy claims. 🐉",
    "Flamy tips his wing in approval. What a noble ally!",
    "The dragon statue weeps a single proud tear. 🥹",
]

BUTTON_ROUTES = {
    # Treasury
    "btn_gold": f"💡 Quick Tip: Use `/profile` to view your full card and {CURRENCY_NAME} balance!",
    "btn_profile": "💡 Quick Tip: Use `/profile` to view your full card!",
    "btn_daily": "🎁 Claim your daily rewards and keep your streak alive using `/daily`!",
    "btn_work": "💼 Start your shift using `/work`!",
    "btn_market": "🛒 Browse the market using `/shop`!",
    "btn_inv": "🎒 Check your bag using `/inventory`!",
    "btn_vault": "🏦 Manage your savings using `/vault balance`, `/vault deposit`, `/vault withdraw` or `/vault bonus`!",
    "btn_give": f"🤝 Gift {CURRENCY_NAME} to a friend using `/give <member> <amount>`!",
    "btn_quest": f"📜 See today's mission with `/quest view` and collect bonus {CURRENCY_NAME} with `/quest claim`!",
    "btn_vaultbonus": f"🏦 Earn interest on your vault savings once a day using `/vault bonus`!",
    # Games
    "btn_slots": "🎰 Play dragon slots using `/slots`!",
    "btn_crime": "🪓 Attempt a risky crime using `/crime`!",
    "btn_roll": "🪙 Try your luck using `/roll`!",
    "btn_cards": "🎴 Draw against Flamy using `/cards`!",
    "btn_fish": "🎣 Cast your line using `/fish`!",
    "btn_highlow": "🎯 Guess the number using `/highlow`!",
    # Rank / XP
    "btn_rank": "🎖️ Check your standing using `/rank`!",
    "btn_lb": f"🏆 View the top {CURRENCY_NAME} hoarders using `/leaderboard`!",
    "btn_rankroles": "🏅 View or configure rewards using `/rankroles list` (admins can use `/rankroles set`)!",
    "btn_xpsettings": "⚙️ Admins can tune XP gain using `/xpsettings`!",
    # Roles
    "btn_wings": "📜 View your roles using `/wings`!",
    "btn_roleselect": "🎖️ Open the role picker using `/roleselect`!",
    "btn_claimrole": "🎁 Claim an event role using `/claimrole <code>`!",
    # Utility
    "btn_facstats": "📊 View server stats using `/facstats`!",
    "btn_avatar": "🖼️ View avatars using `/avatar`!",
    "btn_ping": "📶 Check latency using `/ping`!",
    # Fun
    "btn_ai_ask": "🤖 Use `/ask <question>` or chat directly in the designated AI channel!",
    "btn_roast": "🔥 Roast a friend using `/roast <member>`!",
    "btn_match": "💕 Test your compatibility using `/match <member>`!",
    "btn_calc": "🧮 Crunch numbers using `/calc <expression>`!",
    # Admin tools
    "btn_giveall": f"🎉 **Admin only:** gift every member {CURRENCY_NAME} with `/giveall <amount>`!",
    "btn_adjust": f"🛠️ **Admin only:** add / remove / set a member's {CURRENCY_NAME} with `/adjustbalance`!",
    "btn_setshoprole": "🏷️ **Admin only:** link a shop item to a server role with `/setshoprole <item> <role>`!",
}


def vrelar_word(amount: int) -> str:
    return CURRENCY_SINGULAR if abs(int(amount)) == 1 else CURRENCY_NAME


def money(amount: int) -> str:
    """Formatted bold amount, e.g. ✨ **1,250 Vrelars**."""
    return f"{CURRENCY_EMOJI} **{int(amount):,} {vrelar_word(amount)}**"


def plain_money(amount: int) -> str:
    """Formatted code-style amount, e.g. ✨ `1,250` Vrelars."""
    return f"{CURRENCY_EMOJI} `{int(amount):,}` {vrelar_word(amount)}"


def is_admin(interaction: discord.Interaction) -> bool:
    if interaction.user.id in ADMIN_IDS:
        return True
    perms = getattr(interaction.user, "guild_permissions", None)
    return bool(perms and perms.administrator)


# (Suggested / Added Improvement) Economy balance. The original /slots, /cards and
# /highlow paid out more than they took on average, so spamming them minted
# unlimited Vrelars. Set to False to restore the original payout numbers.
REBALANCE_ODDS = True
SLOTS_COST = 10
SLOTS_TRIPLE = 100 if REBALANCE_ODDS else 150   # gross payout (stake already taken)
SLOTS_PAIR = 12 if REBALANCE_ODDS else 30
CARDS_PROFIT = 1.0 if REBALANCE_ODDS else 2.0   # profit as a multiple of the bet
HIGHLOW_PROFIT = 0.95 if REBALANCE_ODDS else 2.0
ROLL_PROFIT = 5.0                               # already fair, unchanged

MAX_BET = 50_000                   # (Suggested) per-play wager cap
MAX_MOVE = 1_000_000_000           # vault / give cap per action
WORK_COOLDOWN = 600
CRIME_COOLDOWN = 2700
FISH_COOLDOWN = 900
ACTIVITY_XP_COOLDOWN = 60          # XP from commands/games, per member
LUCK_PROC_CHANCE = 0.25
LUCK_MIN_LOSS = 100                # charm never wastes itself on tiny losses
LUCK_MAX_REFUND = 250              # keeps the charm bounded at any bet size
AUDIT_TTL_DAYS = 90

ADMIN_ONLY_MSG = "🔥 *Growls...* Only the high keepers can do that!"
DB_DOWN_MSG = f"❌ The {CURRENCY_NAME} vaults are sealed — the database is unavailable right now. Try again soon!"
GUILD_ONLY_MSG = "❌ This only works inside the server."


class TTLCache:
    """Tiny bounded TTL dict: keeps RAM flat on Render."""

    def __init__(self, maxsize: int, ttl: float):
        self.maxsize, self.ttl, self._data = maxsize, ttl, {}

    def get(self, key, default=None):
        item = self._data.get(key)
        if item is None:
            return default
        if item[0] < time.monotonic():
            del self._data[key]
            return default
        return item[1]

    def set(self, key, value, ttl: float = None):
        self._data.pop(key, None)
        if len(self._data) >= self.maxsize:
            self.prune()
            while len(self._data) >= self.maxsize:
                del self._data[next(iter(self._data))]
        self._data[key] = (time.monotonic() + (self.ttl if ttl is None else ttl), value)

    def pop(self, key):
        self._data.pop(key, None)

    def prune(self):
        now = time.monotonic()
        for key in [k for k, v in self._data.items() if v[0] < now]:
            del self._data[key]

    def __len__(self):
        return len(self._data)


def parse_amount(text, available: int, cap: int = MAX_MOVE):
    """'250', '1,000', '2k', 'all', 'half' -> positive int, or None if invalid."""
    raw = str(text).strip().lower().replace(",", "").replace("_", "")
    available = max(int(available), 0)
    if raw in ("all", "max"):
        value = min(available, cap)
    elif raw == "half":
        value = min(available // 2, cap)
    else:
        match = re.fullmatch(r"([0-9]{1,12})([km]?)", raw)
        if not match:
            return None
        value = int(match.group(1)) * {"": 1, "k": 1_000, "m": 1_000_000}[match.group(2)]
        if value > cap:
            return None
    return value if value > 0 else None


def progress_bar(current: int, total: int, width: int = 12) -> str:
    total = max(int(total), 1)
    filled = max(0, min(width, int(width * current / total)))
    return "█" * filled + "░" * (width - filled)


def simple_embed(title: str, description: str, color=None) -> discord.Embed:
    return discord.Embed(title=title, description=description, color=color or discord.Color.blue())


async def send_private(interaction: discord.Interaction, message: str):
    """Ephemeral reply that works before or after a `thinking` defer."""
    try:
        if not interaction.response.is_done():
            await interaction.response.send_message(message, ephemeral=True)
            return
        if interaction.response.type == discord.InteractionResponseType.deferred_channel_message:
            try:  # remove the public "thinking..." placeholder first
                await interaction.delete_original_response()
            except discord.HTTPException:
                pass
        await interaction.followup.send(message, ephemeral=True)
    except discord.HTTPException:
        log.warning("Could not deliver a private reply", exc_info=True)


# ==========================================
# 1. SHARED UI BASES
# ==========================================

class SafeView(View):
    """Guild guard, optional owner lock, clean timeout and error handling."""

    def __init__(self, *, owner_id: int = None, timeout: float = 180):
        super().__init__(timeout=timeout)
        self.owner_id = owner_id
        self.message = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.guild is None:
            await send_private(interaction, GUILD_ONLY_MSG)
            return False
        if self.owner_id is not None and interaction.user.id != self.owner_id:
            await send_private(interaction, "🐉 These buttons belong to someone else. Run the command yourself!")
            return False
        return True

    def disable_all(self):
        for child in self.children:
            child.disabled = True

    async def on_timeout(self):
        self.disable_all()
        if self.message is not None:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass

    async def on_error(self, interaction, error, item):
        log.error("View error", exc_info=error)
        await send_private(interaction, "🔥 Something went wrong inside the lair. Please try again.")


class ActionButton(Button):
    """Button that forwards to `handler(interaction)`."""

    def __init__(self, handler, **kwargs):
        super().__init__(**kwargs)
        self.handler = handler

    async def callback(self, interaction: discord.Interaction):
        await self.handler(interaction)


class FieldModal(Modal):
    """Small generic modal: fields = [(label, placeholder), ...]."""

    def __init__(self, title: str, fields: list, on_done):
        super().__init__(title=title, timeout=300)
        self.on_done = on_done
        self.inputs = []
        for label, placeholder in fields:
            box = TextInput(label=label, placeholder=placeholder, max_length=100, required=True)
            self.inputs.append(box)
            self.add_item(box)

    async def on_submit(self, interaction: discord.Interaction):
        if interaction.guild is None:
            await send_private(interaction, GUILD_ONLY_MSG)
            return
        await self.on_done(interaction, *[str(box.value).strip() for box in self.inputs])

    async def on_error(self, interaction, error):
        log.error("Modal error", exc_info=error)
        await send_private(interaction, "🔥 Something went wrong. Please try again.")


# ==========================================
# 1a. ORACLE DASHBOARD (restart-safe)
# ==========================================

P, S, G, D = (discord.ButtonStyle.primary, discord.ButtonStyle.secondary,
              discord.ButtonStyle.success, discord.ButtonStyle.danger)

ORACLE_LAYOUTS = {
    "Treasury & Economy": [
        ("Check Vrelars", P, "btn_gold", "💳"),
        ("Daily Loot", G, "btn_daily", "🎁"),
        ("Work Quest", S, "btn_work", "💼"),
        ("Daily Mission", G, "btn_quest", "📜"),
        ("Give Vrelars", P, "btn_give", "🤝"),
        ("Flamy Market", S, "btn_market", "🛒"),
        ("Inventory", S, "btn_inv", "🎒"),
        ("Vault Deposit", S, "btn_vault", "🏦"),
        ("Vault Bonus", G, "btn_vaultbonus", "💰"),
    ],
    "Lair Mini-Games": [
        ("Flame Roll", P, "btn_roll", "🪙"),
        ("Slot Blaze", D, "btn_slots", "🎰"),
        ("Flame Cards", P, "btn_cards", "🎴"),
        ("River Fish", G, "btn_fish", "🎣"),
        ("High-Low", S, "btn_highlow", "🎯"),
        ("Crime Risk", D, "btn_crime", "🪓"),
    ],
    "XP & Rank System": [
        ("View Rank", P, "btn_rank", "🎖️"),
        ("Leaderboard", G, "btn_lb", "🏆"),
        ("Rank Roles", S, "btn_rankroles", "🏅"),
        ("XP Settings", S, "btn_xpsettings", "⚙️"),
    ],
    "Roles Management": [
        ("Check Wings", S, "btn_wings", "📜"),
        ("Select Role", P, "btn_roleselect", "🎖️"),
        ("Claim Event Role", G, "btn_claimrole", "🎁"),
    ],
    "Utility & Info": [
        ("Profile & Stats", P, "btn_profile", "👤"),
        ("Faction Stats", S, "btn_facstats", "📊"),
        ("Avatar", S, "btn_avatar", "🖼️"),
        ("Flamy Ping", P, "btn_ping", "📶"),
    ],
    "Flamy AI & Fun": [
        ("Ask Flamy AI", P, "btn_ai_ask", "🤖"),
        ("Flame Roast", D, "btn_roast", "🔥"),
        ("Flamy Match", G, "btn_match", "💕"),
        ("Quick Calc", S, "btn_calc", "🧮"),
    ],
    "Admin Tools": [
        ("Give To Everyone", D, "btn_giveall", "🎉"),
        ("Adjust Balance", P, "btn_adjust", "🛠️"),
        ("Set Shop Role", S, "btn_setshoprole", "🏷️"),
        ("XP Settings", S, "btn_xpsettings", "⚙️"),
    ],
}

CATEGORY_TEXT = {
    "Treasury & Economy": f"Select an action below to manage your {CURRENCY_NAME} hoard, claim rewards, complete missions, or trade.",
    "Lair Mini-Games": f"Choose a mini-game to risk your {CURRENCY_NAME} and win big rewards!",
    "XP & Rank System": "Track your standing within the Eternal faction.",
    "Roles Management": "Manage your wings and specialized faction roles.",
    "Utility & Info": "Access essential server information and member stats.",
    "Flamy AI & Fun": "Interact with Flamy's AI engine for answers and entertainment.",
    "Admin Tools": f"Powerful {CURRENCY_NAME} controls for the high keepers. (Commands are permission-checked.)",
}


class DynamicCategoryButtons(SafeView):
    """Persistent: the original btn_* ids are kept, so old panels work again too."""

    def __init__(self, cog, category: str):
        super().__init__(timeout=None)
        for label, style, custom_id, emoji in ORACLE_LAYOUTS.get(category, []):
            self.add_item(ActionButton(cog._oracle_button, label=label, style=style,
                                       custom_id=custom_id, emoji=emoji))


class OracleSelect(Select):
    def __init__(self, cog):
        self.cog = cog
        options = [
            discord.SelectOption(label="Treasury & Economy", emoji="💰", description=f"{CURRENCY_NAME}, Vault, Market & Daily Loot"),
            discord.SelectOption(label="Lair Mini-Games", emoji="🎲", description="Slots, Cards, Roll & Trivia"),
            discord.SelectOption(label="XP & Rank System", emoji="📈", description="Rank, Leaderboards & XP Settings"),
            discord.SelectOption(label="Roles Management", emoji="🛡️", description="Assign & Claim Faction Roles"),
            discord.SelectOption(label="Utility & Info", emoji="⚙️", description="Server Stats, Ping & Profile"),
            discord.SelectOption(label="Flamy AI & Fun", emoji="🔥", description="Ask Gemini AI, Roasts & Fun Tools"),
            discord.SelectOption(label="Admin Tools", emoji="🛠️", description=f"Give-all, balance adjust & shop roles"),
        ]
        super().__init__(placeholder="Choose a category to open controls...", min_values=1,
                         max_values=1, options=options, custom_id="fd_oracle_select")

    async def callback(self, interaction: discord.Interaction):
        category = self.values[0]
        embed = discord.Embed(
            title=f"🔥 Flamy Control Panel | {category}",
            description=CATEGORY_TEXT.get(category, ""),
            color=discord.Color.dark_theme(),
        )
        # Private sub-view: the public dashboard stays clean for everyone else.
        await interaction.response.send_message(
            embed=embed, view=DynamicCategoryButtons(self.cog, category), ephemeral=True)


class OracleDashboardView(SafeView):
    def __init__(self, cog):
        super().__init__(timeout=None)
        self.add_item(OracleSelect(cog))


class VaultMenuView(SafeView):
    def __init__(self, cog, owner_id: int):
        super().__init__(owner_id=owner_id, timeout=180)

        def opener(direction, title):
            async def handler(interaction):
                async def done(i, amount):
                    await cog._run(i, lambda: cog._vault_move(i, direction, amount), ephemeral=True)
                await interaction.response.send_modal(
                    FieldModal(title, [("Amount (number, half, or all)", "e.g. 500, 2k, half, all")], done))
            return handler

        self.add_item(ActionButton(opener("deposit", "Vault Deposit"), label="Deposit", emoji="🏦", style=G))
        self.add_item(ActionButton(opener("withdraw", "Vault Withdraw"), label="Withdraw", emoji="💳", style=S))


# ==========================================
# 1b. SELF-ASSIGNABLE ROLE SELECT VIEW
# ==========================================

class SelfRoleSelect(Select):
    def __init__(self, roles: list):
        options = [
            discord.SelectOption(label=role.name[:100], value=str(role.id), emoji="🏷️")
            for role in roles[:25]
        ]
        super().__init__(placeholder="Choose a role to toggle...", min_values=1, max_values=1, options=options)

    async def callback(self, interaction: discord.Interaction):
        role = interaction.guild.get_role(int(self.values[0]))
        if role is None:
            await interaction.response.send_message("❌ That role no longer exists.", ephemeral=True)
            return
        if role.permissions.administrator or role.permissions.manage_guild or role.permissions.manage_roles:
            await interaction.response.send_message("❌ Staff roles can't be self-assigned.", ephemeral=True)
            return

        member = interaction.user
        try:
            if role in member.roles:
                await member.remove_roles(role, reason="Self-role toggle via Flamy Oracle")
                await interaction.response.send_message(f"➖ Removed **{role.name}** from your wings.", ephemeral=True)
            else:
                await member.add_roles(role, reason="Self-role toggle via Flamy Oracle")
                await interaction.response.send_message(f"➕ Added **{role.name}** to your wings.", ephemeral=True)
        except discord.HTTPException:
            await interaction.response.send_message("❌ I couldn't change that role. Please contact a moderator.", ephemeral=True)


class SelfRoleView(SafeView):
    def __init__(self, roles: list):
        super().__init__(timeout=180)
        self.add_item(SelfRoleSelect(roles))


# ==========================================
# 1c. LEADERBOARDS + STATS PANEL UI
# ==========================================

LB_PAGE_SIZE = 10
LB_MAX_PAGES = 10
LB_CATEGORIES = {
    "net": ("Net Worth", "💎"),
    "vault": ("Vault", "🏦"),
    "xp": ("XP", "⭐"),
    "activity": ("Activity / Work", "⚒️"),
}


class LeaderboardSelect(Select):
    def __init__(self, category: str):
        super().__init__(options=[
            discord.SelectOption(label=name, value=key, emoji=emoji, default=key == category)
            for key, (name, emoji) in LB_CATEGORIES.items()], row=0)

    async def callback(self, interaction: discord.Interaction):
        await self.view.show(interaction, self.values[0], 0)


class LeaderboardView(SafeView):
    def __init__(self, cog, owner_id: int, category: str, page: int, has_next: bool):
        super().__init__(owner_id=owner_id, timeout=180)
        self.cog, self.category, self.page = cog, category, page
        self.add_item(LeaderboardSelect(category))
        self.add_item(ActionButton(self._prev, label="◀ Prev", disabled=page <= 0, row=1))
        self.add_item(ActionButton(self._next, label="Next ▶", disabled=not has_next, row=1))

    async def _prev(self, interaction):
        await self.show(interaction, self.category, max(0, self.page - 1))

    async def _next(self, interaction):
        await self.show(interaction, self.category, self.page + 1)

    async def show(self, interaction, category: str, page: int):
        if not await self.cog._db_ready(interaction):
            return
        await interaction.response.defer()
        embed, has_next = await self.cog._leaderboard_page(category, page)
        view = LeaderboardView(self.cog, self.owner_id, category, page, has_next)
        view.message = self.message
        self.stop()
        await interaction.edit_original_response(embed=embed, view=view)


class StatsPanelView(SafeView):
    """Persistent buttons for the single #stats-board channel. Replies are private."""

    def __init__(self, cog):
        super().__init__(timeout=None)
        self.cog = cog
        for label, emoji, style, custom_id, handler, row in (
            ("Mera EXP & Stats", "📊", discord.ButtonStyle.primary, "fd_panel_stats", self._stats, 0),
            ("Claim Daily", "🎁", discord.ButtonStyle.success, "fd_panel_daily", self._daily, 0),
            ("Top Leaderboard", "🏆", discord.ButtonStyle.secondary, "fd_panel_lb", self._board, 0),
            ("Daily Mission", "📜", discord.ButtonStyle.secondary, "fd_panel_quest", self._quest, 1),
            ("Vault", "🏦", discord.ButtonStyle.secondary, "fd_panel_vault", self._vault, 1),
        ):
            self.add_item(ActionButton(handler, label=label, emoji=emoji, style=style,
                                       custom_id=custom_id, row=row))

    async def _stats(self, interaction):
        await self.cog._run(interaction, lambda: self.cog._stats_embed(interaction.user), ephemeral=True)

    async def _daily(self, interaction):
        await self.cog._run(interaction, lambda: self.cog._claim_daily(interaction), ephemeral=True)

    async def _board(self, interaction):
        await self.cog._open_leaderboard(interaction, ephemeral=True)

    async def _quest(self, interaction):
        async def action():
            return self.cog._quest_embed(await self.cog._ensure_quest(interaction.user.id))
        await self.cog._run(interaction, action, ephemeral=True)

    async def _vault(self, interaction):
        await interaction.response.send_message(
            "🏦 What would you like to do?", ephemeral=True,
            view=VaultMenuView(self.cog, interaction.user.id))


# ==========================================
# 1d. CONSUMABLES + TRADE UI
# ==========================================

CONSUMABLES = {
    "crime_shield": {"name": "Crime Shield", "price": 200, "emoji": "🚔", "kind": "consumable",
                     "desc": "Blocks the fine on one failed /crime."},
    "luck_charm": {"name": "Luck Charm", "price": 200, "emoji": "🍀", "kind": "consumable",
                   "desc": (f"{int(LUCK_PROC_CHANCE * 100)}% chance to save part of a loss of {LUCK_MIN_LOSS}+ "
                            f"(max {LUCK_MAX_REFUND}), or boost a rare fish. Spent only when it triggers.")},
    "streak_freeze": {"name": "Streak Freeze", "price": 400, "emoji": "🧊", "kind": "consumable",
                      "desc": "Protects your daily streak for one missed day."},
    "quest_reroll": {"name": "Quest Reroll", "price": 100, "emoji": "🔄", "kind": "consumable",
                     "desc": "Swap today's mission with /quest reroll."},
}
SHOP_CATALOG.update(CONSUMABLES)
ITEM_CHOICES = [app_commands.Choice(name=v["name"], value=k) for k, v in CONSUMABLES.items()]


def describe_bundle(bundle: dict) -> str:
    parts = [money(bundle["v"])] if bundle.get("v") else []
    parts += [f"{qty}× {CONSUMABLES[k]['emoji']} {CONSUMABLES[k]['name']}" for k, qty in bundle.get("items", {}).items()]
    return "\n".join(parts) or "*Nothing*"


class TradeView(SafeView):
    """Both sides confirm; assets are locked and swapped only after the 2nd click."""

    def __init__(self, cog, a: discord.Member, b: discord.Member, give: dict, want: dict):
        super().__init__(timeout=180)
        self.cog, self.a, self.b, self.give, self.want = cog, a, b, give, want
        self.confirmed, self.closed = set(), False
        self.add_item(ActionButton(self._confirm, label="Confirm", style=discord.ButtonStyle.success))
        self.add_item(ActionButton(self._cancel, label="Cancel", style=discord.ButtonStyle.danger))

    async def interaction_check(self, interaction):
        if interaction.guild is None or interaction.user.id not in (self.a.id, self.b.id):
            await send_private(interaction, "❌ This trade isn't yours.")
            return False
        return True

    def embed(self, status: str) -> discord.Embed:
        embed = simple_embed("🤝 Trade Offer", status)
        embed.add_field(name=f"{self.a.display_name} gives", value=describe_bundle(self.give))
        embed.add_field(name=f"{self.b.display_name} gives", value=describe_bundle(self.want))
        return embed

    async def _finish(self, interaction, status: str):
        self.disable_all()
        self.stop()
        await interaction.edit_original_response(embed=self.embed(status), view=self)

    async def _confirm(self, interaction):
        if self.closed:
            return await send_private(interaction, "❌ This trade is already closed.")
        if not await self.cog._db_ready(interaction):
            return
        self.confirmed.add(interaction.user.id)
        if len(self.confirmed) < 2:
            return await interaction.response.edit_message(
                embed=self.embed(f"✅ {interaction.user.mention} confirmed. Waiting for the other side."), view=self)
        self.closed = True  # set before any await: settles once
        await interaction.response.defer()
        ok = await self.cog._settle_trade(interaction.guild.id, self.a.id, self.b.id, self.give, self.want)
        await self._finish(interaction, "✅ Trade complete!" if ok else
                           "❌ Trade failed: someone no longer has the offered assets. Nothing was exchanged.")

    async def _cancel(self, interaction):
        if self.closed:
            return await send_private(interaction, "❌ This trade is already closed.")
        self.closed = True
        await interaction.response.defer()
        await self._finish(interaction, f"🚫 Cancelled by {interaction.user.mention}.")

    async def on_timeout(self):
        self.closed = True
        await super().on_timeout()


# ==========================================
# 1e. EVENTS: RAIDS, DUELS, DROPS, TRIVIA, PETS
# ==========================================

RAID_HIT_COOLDOWN = 30
RAID_DURATION = 3600
DUEL_TIMEOUT = 90
DROP_DURATION = 600
PET_PRICE = 1000
PET_FEED_PRICE = 50
PET_FEED_COOLDOWN = 4 * 3600
PET_FEED_XP = 25

TRIVIA = [  # (question, choices, correct index)
    ("Which planet is known as the Red Planet?", ["Venus", "Mars", "Jupiter", "Mercury"], 1),
    ("What is 12 × 12?", ["124", "132", "144", "154"], 2),
    ("Which gas do plants absorb?", ["Oxygen", "Nitrogen", "Helium", "Carbon dioxide"], 3),
    ("How many sides does a hexagon have?", ["5", "6", "7", "8"], 1),
    ("Which is the largest ocean?", ["Pacific", "Atlantic", "Indian", "Arctic"], 0),
    ("What is the chemical symbol for gold?", ["Ag", "Gd", "Au", "Go"], 2),
    ("Which metal is liquid at room temperature?", ["Mercury", "Iron", "Copper", "Zinc"], 0),
    ("How many minutes are in one day?", ["1240", "1340", "1400", "1440"], 3),
    ("Which animal is the fastest on land?", ["Lion", "Cheetah", "Horse", "Wolf"], 1),
    ("What is the capital of Japan?", ["Kyoto", "Osaka", "Tokyo", "Nagoya"], 2),
]


class RaidView(SafeView):
    def __init__(self, cog):
        super().__init__(timeout=None)
        self.add_item(ActionButton(cog._raid_attack, label="Attack", emoji="⚔️",
                                   style=discord.ButtonStyle.danger, custom_id="fd_raid_attack"))


class DropView(SafeView):
    def __init__(self, cog):
        super().__init__(timeout=None)
        self.add_item(ActionButton(cog._drop_claim, label="Claim", emoji="🎁",
                                   style=discord.ButtonStyle.success, custom_id="fd_drop_claim"))


class TriviaView(SafeView):
    def __init__(self, cog, choices: list = None):
        super().__init__(timeout=None)
        for index, label in enumerate(choices or ["A", "B", "C", "D"]):
            async def handler(interaction, index=index):
                await cog._trivia_answer(interaction, index)
            self.add_item(ActionButton(handler, label=label, style=discord.ButtonStyle.primary,
                                       custom_id=f"fd_trivia_{index}"))


class DuelView(SafeView):
    """The challenger's stake is already locked when this view appears."""

    def __init__(self, cog, eid: str, challenger, opponent, bet: int):
        super().__init__(timeout=DUEL_TIMEOUT)
        self.cog, self.eid, self.challenger, self.opponent, self.bet = cog, eid, challenger, opponent, bet
        self.closed = False
        self.add_item(ActionButton(self._accept, label="Accept", emoji="⚔️", style=discord.ButtonStyle.success))
        self.add_item(ActionButton(self._decline, label="Decline", style=discord.ButtonStyle.danger))

    async def interaction_check(self, interaction):
        if interaction.guild is None or interaction.user.id not in (self.challenger.id, self.opponent.id):
            await send_private(interaction, "❌ This duel isn't yours.")
            return False
        return True

    async def _accept(self, interaction):
        if interaction.user.id != self.opponent.id:
            return await send_private(interaction, "⏳ Waiting for your opponent to accept.")
        if self.closed:
            return await send_private(interaction, "❌ This duel is closed.")
        if not await self.cog._db_ready(interaction):
            return
        self.closed = True
        await interaction.response.defer()
        status, text = await self.cog._resolve_duel(interaction, self)
        if status == "poor":
            self.closed = False
            return await interaction.followup.send(text, ephemeral=True)
        self.disable_all()
        self.stop()
        await interaction.edit_original_response(embed=simple_embed("⚔️ Duel", text), view=self)

    async def _decline(self, interaction):
        if self.closed:
            return await send_private(interaction, "❌ This duel is closed.")
        if not await self.cog._db_ready(interaction):
            return
        self.closed = True
        await interaction.response.defer()
        await self.cog._escrow_close(self.eid)
        self.disable_all()
        self.stop()
        await interaction.edit_original_response(
            embed=simple_embed("⚔️ Duel", "Duel declined. The stake was refunded."), view=self)

    async def on_timeout(self):
        if not self.closed:
            self.closed = True
            try:
                await self.cog._escrow_close(self.eid)
            except Exception:
                log.exception("Duel refund failed; the maintenance loop will retry")
        await super().on_timeout()


# ==========================================
# 2. MAIN ECONOMY & ORACLE COG
# ==========================================

class EconomyCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.xp_cooldowns = TTLCache(5000, 3600)
        self.activity_cooldowns = TTLCache(5000, ACTIVITY_XP_COOLDOWN)
        self.config_cache = TTLCache(50, 60)
        self.recent_moves = TTLCache(1000, 3)   # double-submit protection
        self.last_chat = TTLCache(50, 1800)     # guild -> recent chat (for auto drops)
        self._busy = set()                      # users with a command in flight
        self._background = set()
        self.lb_cache = TTLCache(40, 45)        # (category, page) -> rows

    # ---------- lifecycle ----------

    async def cog_load(self):
        for name in ("_views_core", "_views_panel", "_views_events"):
            factory = getattr(self, name, None)
            if factory:
                for view in factory():
                    self.bot.add_view(view)
        open_helper = getattr(self, "_open_helper", None)
        if open_helper:
            await open_helper()
        self.maintenance.start()

    async def cog_unload(self):
        self.maintenance.cancel()
        for task in list(self._background):
            task.cancel()
        close_helper = getattr(self, "_close_helper", None)
        if close_helper:
            await close_helper()

    def _views_core(self):
        views = [OracleDashboardView(self)]
        views += [DynamicCategoryButtons(self, category) for category in ORACLE_LAYOUTS]
        return views

    def _spawn(self, coro):
        """Fire-and-forget with a hard ceiling so RAM can't pile up."""
        if len(self._background) >= 200:
            coro.close()
            return
        task = asyncio.create_task(coro)
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    @tasks.loop(minutes=2)
    async def maintenance(self):
        for cache in (self.xp_cooldowns, self.activity_cooldowns, self.config_cache,
                      self.recent_moves, self.last_chat, self.lb_cache):
            cache.prune()
        if self.profiles is None:
            return
        for name in ("_sweep_escrow", "_sweep_raids", "_sweep_autodrops"):
            sweep = getattr(self, name, None)
            if sweep:
                try:
                    await sweep()
                except Exception:
                    log.exception("Maintenance step %s failed", name)

    @maintenance.before_loop
    async def _before_maintenance(self):
        await self.bot.wait_until_ready()
        if self.profiles is not None:
            await self._ensure_indexes()

    async def _ensure_indexes(self):
        wanted = [
            (self.profiles, DB_FIELD, {}), (self.profiles, "vault", {}),
            (self.profiles, "xp", {}), (self.profiles, "activity_count", {}),
            (self._coll("audit_log"), "ts", {"expireAfterSeconds": AUDIT_TTL_DAYS * 86400}),
            (self._coll("escrow"), "done_at", {"expireAfterSeconds": 7 * 86400}),
            (self._coll("escrow"), "status", {}),
            (self._coll("drops"), "created", {"expireAfterSeconds": 2 * 86400}),
        ]
        for collection, key, options in wanted:
            try:
                await collection.create_index(key, **options)
            except Exception:
                log.warning("Index on %s not created", key, exc_info=True)

    # ---------- infrastructure ----------

    @property
    def profiles(self):
        return getattr(self.bot, "profiles", None)

    def _coll(self, name: str):
        """Sibling collection in the same database as `profiles`."""
        return self.profiles.database[name]

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.guild is None:
            await send_private(interaction, GUILD_ONLY_MSG)
            return False
        return True

    async def cog_app_command_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        if isinstance(error, app_commands.MissingPermissions):
            msg = "🔥 *Growls...* You lack the permissions to command me like that!"
        elif isinstance(error, app_commands.CheckFailure):
            return  # the check already explained itself
        else:
            log.error("Unhandled economy command error", exc_info=error)
            msg = "🔥 *Grrr...* Something went wrong inside the lair. Please try again."
        await send_private(interaction, msg)

    async def _db_ready(self, interaction: discord.Interaction) -> bool:
        if self.profiles is not None:
            return True
        await send_private(interaction, DB_DOWN_MSG)
        return False

    async def _run(self, interaction, action, *, ephemeral: bool = False):
        """One pipeline for commands, buttons and modals.

        `action()` returns a str (private error), an Embed, or (Embed, View).
        """
        if interaction.guild is None:
            return await send_private(interaction, GUILD_ONLY_MSG)
        if not await self._db_ready(interaction):
            return
        user_id = interaction.user.id
        if user_id in self._busy:
            return await send_private(interaction, "⏳ Your previous action is still processing.")
        self._busy.add(user_id)
        try:
            await interaction.response.defer(ephemeral=ephemeral, thinking=True)
            result = await action()
            if isinstance(result, str):
                await send_private(interaction, result)
            elif isinstance(result, tuple):
                embed, view = result
                view.message = await interaction.followup.send(
                    embed=embed, view=view, ephemeral=ephemeral, wait=True)
            else:
                await interaction.followup.send(embed=result, ephemeral=ephemeral)
        except Exception:
            log.exception("Economy action failed")
            await send_private(interaction, "🔥 Something went wrong. Check your balance before retrying.")
        finally:
            self._busy.discard(user_id)

    @staticmethod
    def _default_profile() -> dict:
        return {
            DB_FIELD: 0, "vault": 0, "xp": 0, "inventory": [], "last_work": 0,
            "last_daily": 0, "last_crime": 0, "last_fish": 0, "last_vault_bonus": 0,
            "xpboost_until": 0, "daily_streak": 0, "consumables": {},
            "activity_count": 0, "work_count": 0,
        }

    async def _get_or_create_profile(self, user_id: int) -> dict:
        uid = str(user_id)
        if self.profiles is None:
            return {"_id": uid, **self._default_profile()}
        profile = await self.profiles.find_one({"_id": uid})
        if profile:
            return profile
        await self.profiles.update_one({"_id": uid}, {"$setOnInsert": self._default_profile()}, upsert=True)
        return await self.profiles.find_one({"_id": uid})

    async def _get_guild_config(self, guild_id: int) -> dict:
        default_config = {
            "_id": str(guild_id), "xp_min": 5, "xp_max": 15, "xp_cooldown": 60,
            "rank_roles": {}, "self_roles": [], "event_roles": {}, "shop_roles": {},
        }
        configs = getattr(self.bot, "guild_configs", None)
        if configs is None:
            return default_config
        cached = self.config_cache.get(guild_id)
        if cached is not None:
            return cached
        stored = await configs.find_one({"_id": str(guild_id)})
        config = {**default_config, **(stored or {})}
        self.config_cache.set(guild_id, config)
        return config

    async def _set_config(self, guild_id: int, update: dict) -> bool:
        configs = getattr(self.bot, "guild_configs", None)
        if configs is None:
            return False
        await configs.update_one({"_id": str(guild_id)}, update, upsert=True)
        self.config_cache.pop(guild_id)
        return True

    # ---------- atomic money helpers ----------

    async def _debit(self, user_id: int, amount: int, extra_inc: dict = None) -> bool:
        """Remove `amount` only if the wallet covers it (never goes negative)."""
        if self.profiles is None or amount <= 0:
            return False
        inc = {DB_FIELD: -amount, **(extra_inc or {})}
        res = await self.profiles.update_one(
            {"_id": str(user_id), DB_FIELD: {"$gte": amount}}, {"$inc": inc})
        return res.modified_count == 1

    async def _credit(self, user_id: int, amount: int, extra_set: dict = None):
        if self.profiles is None or amount < 0:
            return
        update = {"$inc": {DB_FIELD: amount}}
        if extra_set:
            update["$set"] = extra_set
        await self.profiles.update_one({"_id": str(user_id)}, update, upsert=True)

    async def _move_vault(self, user_id: int, source: str, target: str, amount: int) -> bool:
        """Single-document wallet <-> vault move: atomic by construction."""
        res = await self.profiles.update_one(
            {"_id": str(user_id), source: {"$gte": amount}},
            {"$inc": {source: -amount, target: amount}})
        return res.modified_count == 1

    # ---------- escrow: crash-safe multi-player settlement ----------
    # A "bundle" is {"v": vrelars, "items": {consumable: qty}}. Taking a stake and
    # writing the marker holds.<id> happen in ONE document update; paying out
    # requires and removes that marker, so every payout happens at most once.

    @staticmethod
    def _bundle(v: int = 0, items: dict = None) -> dict:
        return {"v": int(v), "items": dict(items or {})}

    async def _escrow_open(self, kind: str, guild_id: int, stakes: dict, ttl: int = 300) -> str:
        eid = uuid.uuid4().hex
        now = int(time.time())
        await self._coll("escrow").insert_one({
            "_id": eid, "kind": kind, "guild_id": str(guild_id), "status": "open",
            "stakes": {str(u): b for u, b in stakes.items()},
            "created": now, "expires": now + ttl,
        })
        return eid

    async def _lock(self, user_id: int, eid: str, bundle: dict) -> bool:
        await self._get_or_create_profile(user_id)
        query = {"_id": str(user_id), f"holds.{eid}": {"$exists": False}}
        inc = {}
        if bundle["v"]:
            query[DB_FIELD] = {"$gte": bundle["v"]}
            inc[DB_FIELD] = -bundle["v"]
        for key, qty in bundle["items"].items():
            query[f"consumables.{key}"] = {"$gte": qty}
            inc[f"consumables.{key}"] = -qty
        update = {"$set": {f"holds.{eid}": 1}}
        if inc:
            update["$inc"] = inc
        res = await self.profiles.update_one(query, update)
        return res.modified_count == 1

    async def _release(self, user_id, eid: str, bundle: dict) -> bool:
        inc = {}
        if bundle.get("v"):
            inc[DB_FIELD] = bundle["v"]
        for key, qty in bundle.get("items", {}).items():
            inc[f"consumables.{key}"] = qty
        update = {"$unset": {f"holds.{eid}": ""}}
        if inc:
            update["$inc"] = inc
        res = await self.profiles.update_one(
            {"_id": str(user_id), f"holds.{eid}": {"$exists": True}}, update)
        return res.modified_count == 1

    async def _escrow_close(self, eid: str, payouts: dict = None) -> bool:
        """Move open -> settling exactly once, then pay. payouts=None refunds."""
        escrow = self._coll("escrow")
        doc = await escrow.find_one({"_id": eid})
        if not doc or doc["status"] != "open":
            return False
        final = doc["stakes"] if payouts is None else {str(u): b for u, b in payouts.items()}
        res = await escrow.update_one(
            {"_id": eid, "status": "open"}, {"$set": {"status": "settling", "payouts": final}})
        if res.modified_count != 1:
            return False
        await self._escrow_pay(eid, final)
        return True

    async def _escrow_pay(self, eid: str, payouts: dict):
        for user_id, bundle in payouts.items():
            await self._release(user_id, eid, bundle)
        await self._coll("escrow").update_one(
            {"_id": eid}, {"$set": {"status": "done", "done_at": datetime.now(timezone.utc)}})

    async def _sweep_escrow(self):
        """Refund abandoned stakes and finish interrupted payouts (restart-safe)."""
        escrow = self._coll("escrow")
        stuck = await escrow.find({"status": "settling"}).limit(25).to_list(length=25)
        for doc in stuck:
            await self._escrow_pay(doc["_id"], doc["payouts"])
        expired = await escrow.find(
            {"status": "open", "expires": {"$lt": int(time.time())}}).limit(25).to_list(length=25)
        for doc in expired:
            await self._escrow_close(doc["_id"])

    async def _transfer(self, sender_id: int, receiver_id: int, amount: int, guild_id: int) -> bool:
        """Player -> player transfer that survives a crash half-way."""
        if amount <= 0 or sender_id == receiver_id:
            return False
        stake, empty = self._bundle(amount), self._bundle()
        eid = await self._escrow_open("transfer", guild_id, {sender_id: stake, receiver_id: empty}, ttl=60)
        if await self._lock(sender_id, eid, stake) and await self._lock(receiver_id, eid, empty):
            return await self._escrow_close(eid, {sender_id: empty, receiver_id: stake})
        await self._escrow_close(eid)
        return False

    # ---------- audit, consumables, XP ----------

    def _audit(self, kind: str, user_id: int, amount: int = 0, guild_id: int = None, **meta):
        if self.profiles is None:
            return
        entry = {
            "ts": datetime.now(timezone.utc), "type": kind, "user_id": str(user_id),
            "amount": int(amount), "guild_id": str(guild_id) if guild_id else None, "meta": meta,
        }
        self._spawn(self._write_audit(entry))

    async def _write_audit(self, entry: dict):
        try:
            await self._coll("audit_log").insert_one(dict(entry))
        except Exception:
            log.warning("Audit write failed", exc_info=True)
        mirror = getattr(self, "_mirror_audit", None)
        if mirror:
            await mirror(entry)

    async def _use_item(self, user_id: int, key: str, extra: dict = None, query: dict = None):
        """Consume one armed consumable (optionally inside a larger atomic update)."""
        update = {"$inc": {f"consumables.{key}": -1}}
        for op, fields in (extra or {}).items():
            update.setdefault(op, {}).update(fields)
        res = await self.profiles.update_one(
            {"_id": str(user_id), f"consumables.{key}": {"$gte": 1},
             "consumables_off": {"$ne": key}, **(query or {})}, update)
        return res.modified_count == 1

    @staticmethod
    def pet_level(profile: dict) -> int:
        pet = profile.get("pet")
        return min(10, 1 + int(pet.get("xp", 0)) // 100) if pet else 0

    @staticmethod
    def calculate_level(xp: int) -> int:
        return int(xp // 500)

    @staticmethod
    def xp_for_level(level: int) -> int:
        return (level + 1) * 500

    @staticmethod
    def _today() -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")

    async def _grant_xp(self, member, channel, gained: int, activity: bool = True):
        inc = {"xp": gained}
        if activity:
            inc["activity_count"] = 1
        before = await self.profiles.find_one_and_update(
            {"_id": str(member.id)}, {"$inc": inc}, upsert=True,
            return_document=ReturnDocument.BEFORE)
        old_xp = (before or {}).get("xp", 0)
        old_level, new_level = self.calculate_level(old_xp), self.calculate_level(old_xp + gained)
        if new_level <= old_level:
            return
        try:
            await channel.send(f"📈 {member.mention} climbed to **Level {new_level}**!")
        except (discord.HTTPException, AttributeError):
            pass
        config = await self._get_guild_config(member.guild.id)
        for level in range(old_level + 1, new_level + 1):
            role_id = config.get("rank_roles", {}).get(str(level))
            role = member.guild.get_role(int(role_id)) if role_id else None
            if role:
                try:
                    await member.add_roles(role, reason="Rank role reward")
                except discord.HTTPException:
                    pass

    async def _after_action(self, interaction, quest_type: str = None):
        """Quest progress + cooldown-gated XP/activity after a game or job."""
        user = interaction.user
        if quest_type:
            await self._quest_progress(user.id, quest_type)
        key = (interaction.guild.id, user.id)
        if self.activity_cooldowns.get(key):
            return
        self.activity_cooldowns.set(key, True)
        await self._grant_xp(user, interaction.channel, random.randint(5, 10))

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild or self.profiles is None:
            return
        self.last_chat.set(message.guild.id, True)
        config = await self._get_guild_config(message.guild.id)
        cooldown = config.get("xp_cooldown", 60)
        key = (message.guild.id, message.author.id)
        now = time.time()
        if now - self.xp_cooldowns.get(key, 0) < cooldown:
            return
        self.xp_cooldowns.set(key, now, ttl=max(cooldown, 1))

        profile = await self._get_or_create_profile(message.author.id)
        gained = random.randint(config.get("xp_min", 5), config.get("xp_max", 15))
        if int(profile.get("xpboost_until", 0) or 0) > now:
            gained *= 2  # Double XP Boost from the shop
        await self._grant_xp(message.author, message.channel, gained)
        await self._quest_progress(message.author.id, "messages")

    # ---------- oracle ----------

    @app_commands.command(name="flamy-oracle", description="Open the main interactive UI control dashboard")
    async def flamy_oracle(self, interaction: discord.Interaction):
        embed = discord.Embed(
            title="🐉 Eternal Faction Control Dashboard",
            description="Select a category from the drop-down menu below to access Flamy's features seamlessly.",
            color=discord.Color.blue(),
        )
        embed.set_footer(text=f"Currency: {CURRENCY_NAME}")
        await interaction.response.send_message(embed=embed, view=OracleDashboardView(self))

    async def _oracle_button(self, interaction: discord.Interaction):
        custom_id = (interaction.data or {}).get("custom_id")
        direct = {
            "btn_gold": lambda: self._stats_embed(interaction.user),
            "btn_profile": lambda: self._stats_embed(interaction.user),
            "btn_rank": lambda: self._stats_embed(interaction.user),
            "btn_daily": lambda: self._claim_daily(interaction),
            "btn_work": lambda: self._do_work(interaction),
        }
        if custom_id in direct:
            return await self._run(interaction, direct[custom_id], ephemeral=True)
        if custom_id == "btn_vault":
            return await interaction.response.send_message(
                "🏦 What would you like to do?", ephemeral=True, view=VaultMenuView(self, interaction.user.id))
        if custom_id == "btn_lb":
            return await self._open_leaderboard(interaction, ephemeral=True)

        bet_games = {"btn_roll": ("Flame Roll", ("Your guess (1-6)", "4")),
                     "btn_cards": ("Flame Cards", None),
                     "btn_highlow": ("High-Low", ("Guess: higher or lower", "higher"))}
        if custom_id in bet_games:
            title, extra = bet_games[custom_id]
            fields = [("Bet (number, half, or all)", "e.g. 100")] + ([extra] if extra else [])

            async def done(i, bet, guess=None):
                await self._run(i, lambda: self._modal_game(i, custom_id, bet, guess), ephemeral=True)

            return await interaction.response.send_modal(FieldModal(title, fields, done))
        if custom_id == "btn_calc":
            async def calc_done(i, expression):
                await self._reply_calc(i, expression, ephemeral=True)
            return await interaction.response.send_modal(
                FieldModal("Quick Calc", [("Expression", "(12 + 8) * 3 / 2")], calc_done))

        await send_private(interaction, BUTTON_ROUTES.get(custom_id, "💡 Try the matching slash command!"))

    async def _modal_game(self, interaction, custom_id, bet_text, guess):
        profile = await self._get_or_create_profile(interaction.user.id)
        bet = parse_amount(bet_text, min(profile.get(DB_FIELD, 0), MAX_BET), MAX_BET)
        if bet is None:
            return f"❌ Enter a bet from 1 to {MAX_BET:,}, `half`, or `all`."
        if custom_id == "btn_cards":
            return await self._play_cards(interaction, bet)
        guess = (guess or "").lower()
        if custom_id == "btn_roll":
            if guess not in {"1", "2", "3", "4", "5", "6"}:
                return "❌ Guess a number from 1 to 6."
            return await self._play_roll(interaction, bet, int(guess))
        if guess not in ("higher", "lower"):
            return "❌ Type `higher` or `lower`."
        return await self._play_highlow(interaction, bet, guess)

    async def _stats_embed(self, user) -> discord.Embed:
        profile = await self._get_or_create_profile(user.id)
        xp = profile.get("xp", 0)
        level = self.calculate_level(xp)
        into = xp - level * 500
        wallet, vault = profile.get(DB_FIELD, 0), profile.get("vault", 0)
        xp_rank = 1 + await self.profiles.count_documents({"xp": {"$gt": xp}})
        net_rank = 1 + await self.profiles.count_documents({"$expr": {"$gt": [
            {"$add": [{"$ifNull": [f"${DB_FIELD}", 0]}, {"$ifNull": ["$vault", 0]}]}, wallet + vault]}})

        embed = discord.Embed(title=f"📊 {user.display_name}'s EXP & Stats", color=discord.Color.blurple())
        embed.add_field(name=f"Level {level}",
                        value=f"`{progress_bar(into, 500)}` {into}/500 XP\n⭐ Total: `{xp:,}`", inline=False)
        embed.add_field(name="Wallet", value=plain_money(wallet))
        embed.add_field(name="Vault", value=plain_money(vault))
        embed.add_field(name="Net Worth", value=plain_money(wallet + vault))
        embed.add_field(name="Daily Streak", value=f"🔥 `{profile.get('daily_streak', 0)}`")
        embed.add_field(name="XP Rank", value=f"`#{xp_rank}`")
        embed.add_field(name="Wealth Rank", value=f"`#{net_rank}`")
        boost = int(profile.get("xpboost_until", 0) or 0)
        if boost > time.time():
            embed.add_field(name="⚡ Double XP", value=f"Ends <t:{boost}:R>", inline=False)
        return embed

    # ---------- daily missions ----------

    async def _quest_progress(self, user_id: int, quest_type: str, amount: int = 1):
        """Bump today's quest progress if (and only if) it matches `quest_type`."""
        if self.profiles is None:
            return
        try:
            await self.profiles.update_one(
                {"_id": str(user_id), "quest.date": self._today(),
                 "quest.type": quest_type, "quest.claimed": False},
                {"$inc": {"quest.progress": amount}})
        except Exception:
            log.exception("Quest progress update failed")

    def _new_quest(self, exclude_type: str = None) -> dict:
        template = random.choice([q for q in QUEST_POOL if q["type"] != exclude_type])
        return {
            "date": self._today(), "type": template["type"], "title": template["title"],
            "desc": template["desc"].format(goal=template["goal"]), "goal": template["goal"],
            "reward": template["reward"], "progress": 0, "claimed": False,
        }

    async def _ensure_quest(self, user_id: int):
        profile = await self._get_or_create_profile(user_id)
        quest = profile.get("quest")
        if isinstance(quest, dict) and quest.get("date") == self._today():
            return quest
        await self.profiles.update_one(  # only replace a stale quest, never today's
            {"_id": str(user_id), "quest.date": {"$ne": self._today()}},
            {"$set": {"quest": self._new_quest()}})
        return (await self._get_or_create_profile(user_id))["quest"]

    @staticmethod
    def _quest_embed(quest: dict) -> discord.Embed:
        goal = max(int(quest.get("goal", 1)), 1)
        progress = min(int(quest.get("progress", 0)), goal)
        filled = int(progress / goal * 10)
        bar = "🟧" * filled + "⬛" * (10 - filled)

        if quest.get("claimed"):
            status = "✅ Reward claimed. Come back tomorrow for a new mission!"
        elif progress >= goal:
            status = "🎉 Mission complete! Use `/quest claim` to collect your reward."
        else:
            status = "🔥 In progress... keep going!"

        tomorrow = (datetime.now(timezone.utc) + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        embed = discord.Embed(title=f"📜 Daily Mission: {quest.get('title', 'Mystery Mission')}",
                              description=quest.get("desc", ""), color=discord.Color.orange())
        embed.add_field(name="Progress", value=f"{bar}\n`{progress}/{goal}`", inline=False)
        embed.add_field(name="Reward", value=money(quest.get("reward", 0)), inline=True)
        embed.add_field(name="Resets", value=f"<t:{int(tomorrow.timestamp())}:R>", inline=True)
        embed.add_field(name="Status", value=status, inline=False)
        return embed

    quest_group = app_commands.Group(name="quest", description="Daily missions that pay bonus Vrelars")

    @quest_group.command(name="view", description="View today's mission and your progress")
    async def quest_view(self, interaction: discord.Interaction):
        async def action():
            return self._quest_embed(await self._ensure_quest(interaction.user.id))
        await self._run(interaction, action)

    @quest_group.command(name="claim", description="Claim the reward for a completed daily mission")
    async def quest_claim(self, interaction: discord.Interaction):
        async def action():
            user_id = interaction.user.id
            quest = await self._ensure_quest(user_id)
            if quest.get("claimed"):
                return "✅ You've already claimed today's mission. A fresh one arrives at midnight UTC!"
            if int(quest.get("progress", 0)) < int(quest.get("goal", 1)):
                return self._quest_embed(quest)
            res = await self.profiles.update_one(
                {"_id": str(user_id), "quest.date": quest["date"], "quest.claimed": False,
                 "quest.progress": {"$gte": quest["goal"]}},
                {"$set": {"quest.claimed": True}, "$inc": {DB_FIELD: quest["reward"]}})
            if res.modified_count != 1:
                return "⚠️ That reward was already claimed."
            self._audit("quest", user_id, quest["reward"], interaction.guild.id)
            return simple_embed(
                "🎉 Mission Complete!",
                f"Flamy beams with pride! You earned {money(quest['reward'])} for **{quest['title']}**.",
                discord.Color.green())
        await self._run(interaction, action)

    # ---------- profile / daily / work / crime ----------

    @app_commands.command(name="profile", description="Check your Eternal faction member card")
    @app_commands.describe(member="The member whose card you want to see (defaults to yourself)")
    async def profile(self, interaction: discord.Interaction, member: discord.Member = None):
        async def action():
            user = member or interaction.user
            joined = user.joined_at.strftime("%Y-%m-%d") if user.joined_at else "Unknown"
            data = await self._get_or_create_profile(user.id)
            embed = discord.Embed(title=f"⚔️ Eternal Member Profile: {user.name}", color=discord.Color.blue())
            embed.set_thumbnail(url=user.display_avatar.url)
            embed.add_field(name=f"Dragon {CURRENCY_NAME}", value=plain_money(data.get(DB_FIELD, 0)))
            embed.add_field(name="Vault Savings", value=f"🏦 {plain_money(data.get('vault', 0))}")
            embed.add_field(name="Daily Streak", value=f"🔥 `{data.get('daily_streak', 0)}` Days")
            embed.add_field(name="Faction Level", value=f"📈 Level `{self.calculate_level(data.get('xp', 0))}`")
            embed.add_field(name="Total XP", value=f"⭐ `{data.get('xp', 0)}` XP")
            boost = int(data.get("xpboost_until", 0) or 0)
            if boost > time.time():
                embed.add_field(name="XP Boost", value=f"⚡ Active, ends <t:{boost}:R>")
            embed.add_field(name="Arrival Date", value=f"📅 {joined}", inline=False)
            return embed
        await self._run(interaction, action)

    async def _claim_daily(self, interaction):
        user_id, now = interaction.user.id, int(time.time())
        data = await self._get_or_create_profile(user_id)
        last = data.get("last_daily", 0) or 0
        gap = now - last
        if last and gap < 86400:
            left = 86400 - gap
            return f"⏳ You have already claimed your daily rations! Come back in `{left // 3600}h {(left % 3600) // 60}m`."

        old_streak = data.get("daily_streak", 0)
        broken = bool(last) and gap > 172800 and old_streak > 0
        # One Streak Freeze per missed day; only spent if it can save the whole gap.
        needed = (gap - 172800 - 1) // 86400 + 1 if broken else 0
        owned = (data.get("consumables") or {}).get("streak_freeze", 0)
        armed = "streak_freeze" not in data.get("consumables_off", [])
        frozen = broken and armed and owned >= needed
        streak = 1 if (broken and not frozen) else old_streak + 1
        base, bonus = 100, min(streak * 15, 300)
        milestone = STREAK_MILESTONE_BONUS if streak % STREAK_MILESTONE_EVERY == 0 else 0
        total = base + bonus + milestone

        # Compare-and-set on last_daily: two simultaneous claims can't both win.
        query = {"_id": str(user_id), "last_daily": data["last_daily"] if "last_daily" in data else {"$exists": False}}
        inc = {DB_FIELD: total}
        if frozen:
            query["consumables.streak_freeze"] = {"$gte": needed}
            inc["consumables.streak_freeze"] = -needed
        res = await self.profiles.update_one(
            query, {"$inc": inc, "$set": {"last_daily": now, "daily_streak": streak}})
        if res.modified_count != 1:
            return "⏳ That claim was already processed. Check `/profile`."
        self._audit("daily", user_id, total, interaction.guild.id, streak=streak)
        await self._after_action(interaction)

        lines = [f"You received {money(total)}!", f"• Base rations: `{base}`", f"• Streak bonus: `+{bonus}`"]
        if milestone:
            lines.append(f"• 🎊 **{STREAK_MILESTONE_EVERY}-day milestone bonus: `+{milestone}`**")
        if frozen:
            lines.append(f"• 🧊 **{needed} Streak Freeze(s) saved your streak!**")
        lines.append(f"\nCurrent Streak: 🔥 `{streak}` Days")
        if not milestone:
            lines.append(f"Next milestone bonus in `{STREAK_MILESTONE_EVERY - streak % STREAK_MILESTONE_EVERY}` day(s)!")
        return simple_embed("🎁 Daily Faction Rations Claimed!", "\n".join(lines), discord.Color.green())

    @app_commands.command(name="daily", description="Claim your daily faction rations and Vrelars!")
    async def daily(self, interaction: discord.Interaction):
        await self._run(interaction, lambda: self._claim_daily(interaction))

    @staticmethod
    def _cooldown_query(user_id: int, field: str, now: int, seconds: int) -> dict:
        return {"_id": str(user_id),
                "$or": [{field: {"$lte": now - seconds}}, {field: {"$exists": False}}]}

    async def _do_work(self, interaction):
        user_id, now = interaction.user.id, int(time.time())
        data = await self._get_or_create_profile(user_id)
        reward = random.randint(25, 65)
        reward += reward * 2 * self.pet_level(data) // 100  # pet helper: +2% per level
        res = await self.profiles.update_one(
            self._cooldown_query(user_id, "last_work", now, WORK_COOLDOWN),
            {"$inc": {DB_FIELD: reward, "work_count": 1}, "$set": {"last_work": now}})
        if res.modified_count != 1:
            left = max(1, (WORK_COOLDOWN - (now - data.get("last_work", 0))) // 60)
            return f"🛡️ You are resting. Wait `{left} minutes`."
        self._audit("work", user_id, reward, interaction.guild.id)
        await self._after_action(interaction, "work")
        job = random.choice([
            "🧱 You helped construct a massive new wing of the base.",
            "🐲 You polished the scales of the Dragon statue.",
            "⛏️ You spent the shift strip-mining in the caves.",
        ])
        return simple_embed("💼 Shift Complete", f"{job} Earned {money(reward)}.", discord.Color.green())

    @app_commands.command(name="work", description="Complete a quick task for the Eternal faction to earn Vrelars.")
    async def work(self, interaction: discord.Interaction):
        await self._run(interaction, lambda: self._do_work(interaction))

    async def _do_crime(self, interaction):
        user_id, now = interaction.user.id, int(time.time())
        await self._get_or_create_profile(user_id)
        query = self._cooldown_query(user_id, "last_crime", now, CRIME_COOLDOWN)
        stamp = {"last_crime": now}
        heat = "🚓 The heat is too high. Try again later."

        if random.random() < 0.45:
            reward = random.randint(150, 400)
            res = await self.profiles.update_one(query, {"$inc": {DB_FIELD: reward}, "$set": stamp})
            if res.modified_count != 1:
                return heat
            self._audit("crime_win", user_id, reward, interaction.guild.id)
            await self._after_action(interaction)
            return simple_embed("💰 Crime Pays!", f"Stole {money(reward)}!", discord.Color.green())

        fine = random.randint(100, 250)
        if await self._use_item(user_id, "crime_shield", {"$set": stamp}, {k: v for k, v in query.items() if k != "_id"}):
            self._audit("crime_blocked", user_id, 0, interaction.guild.id, fine=fine)
            await self._after_action(interaction)
            return simple_embed("🛡️ Shielded!", f"Caught, but your **Crime Shield** absorbed the {money(fine)} fine.")
        # Pipeline update: fine can never push the wallet below zero.
        before = await self.profiles.find_one_and_update(
            query,
            [{"$set": {DB_FIELD: {"$max": [0, {"$subtract": [{"$ifNull": [f"${DB_FIELD}", 0]}, fine]}]},
                       "last_crime": now}}],
            return_document=ReturnDocument.BEFORE)
        if before is None:
            return heat
        paid = min(fine, max(before.get(DB_FIELD, 0), 0))
        refund = 0
        if paid >= LUCK_MIN_LOSS and random.random() < LUCK_PROC_CHANCE:
            refund = min(paid, LUCK_MAX_REFUND)
            if not await self._use_item(user_id, "luck_charm", {"$inc": {DB_FIELD: refund}}):
                refund = 0
        self._audit("crime_fine", user_id, -(paid - refund), interaction.guild.id)
        await self._after_action(interaction)
        if paid == 0:
            text = "Your pockets were empty, so Flamy let you off with a glare."
        else:
            text = f"You were fined {money(paid)}."
            if refund:
                text += f"\n🍀 Your **Luck Charm** shattered and refunded {money(refund)}!"
        return simple_embed("🚨 Caught!", text, discord.Color.red())

    @app_commands.command(name="crime", description=f"Commit a risky crime for a massive {CURRENCY_NAME} payout.")
    async def crime(self, interaction: discord.Interaction):
        await self._run(interaction, lambda: self._do_crime(interaction))

    # ---------- gifting & admin economy ----------

    @app_commands.command(name="give", description="Gift some of your Vrelars to another member")
    @app_commands.describe(member="Who receives the Vrelars", amount="How many Vrelars to send")
    async def give(self, interaction: discord.Interaction, member: discord.Member, amount: int):
        async def action():
            if member.bot:
                return "🤖 Bots can't spend Vrelars — Flamy keeps those for himself anyway."
            if member.id == interaction.user.id:
                return "🐉 You can't gift Vrelars to yourself, clever dragon!"
            if not 1 <= amount <= MAX_MOVE:
                return f"❌ Send between 1 and {MAX_MOVE:,} {CURRENCY_NAME}."
            if not await self._transfer(interaction.user.id, member.id, amount, interaction.guild.id):
                return "❌ Transfer not completed — check that your wallet covers it."
            self._audit("give", interaction.user.id, -amount, interaction.guild.id, to=str(member.id))
            return simple_embed(
                "🤝 Vrelars Gifted!",
                f"{interaction.user.mention} sent {money(amount)} to {member.mention}!\n\n*{random.choice(GIVE_LINES)}*",
                discord.Color.green())
        await self._run(interaction, action)

    @app_commands.command(name="giveall", description="Grant Vrelars to every member of the server (Admin only)")
    @app_commands.describe(amount=f"Vrelars each member receives (max {MAX_ADMIN_GRANT:,})")
    async def giveall(self, interaction: discord.Interaction, amount: int):
        async def action():
            if not is_admin(interaction):
                return ADMIN_ONLY_MSG
            if not 1 <= amount <= MAX_ADMIN_GRANT:
                return f"❌ Amount must be between 1 and {MAX_ADMIN_GRANT:,}."
            guild = interaction.guild
            if not guild.chunked:
                try:
                    await guild.chunk()
                except Exception:
                    log.warning("Member chunking failed", exc_info=True)
            members = [m.id for m in guild.members if not m.bot]
            if not members:
                return "❌ I couldn't load the member list (is the Members intent enabled?)."
            if self.recent_moves.get(("giveall", guild.id)):
                return "⏳ A `/giveall` just ran. Wait a moment so nobody is paid twice by accident."
            self.recent_moves.set(("giveall", guild.id), True, ttl=60)
            granted = 0
            try:
                for start in range(0, len(members), 500):
                    chunk = members[start:start + 500]
                    await self.profiles.bulk_write(
                        [UpdateOne({"_id": str(i)}, {"$inc": {DB_FIELD: amount}}, upsert=True) for i in chunk],
                        ordered=False)
                    granted += len(chunk)
            except Exception:
                log.exception("giveall failed mid-way")
                return (f"⚠️ The database failed after granting **{granted:,}** of **{len(members):,}** members. "
                        "Do not re-run blindly.")
            self._audit("giveall", interaction.user.id, amount * granted, guild.id, each=amount)
            return simple_embed(
                "🎉 A Rain of Vrelars!",
                f"Flamy showers **{granted:,}** members with {money(amount)} each!\n"
                f"*Total distributed:* {money(amount * granted)}", discord.Color.gold())
        await self._run(interaction, action)

    @app_commands.command(name="adjustbalance", description="Add, remove or set a member's Vrelars wallet (Admin only)")
    @app_commands.describe(member="The member to adjust", action="What to do", amount="Amount of Vrelars")
    @app_commands.choices(action=[
        app_commands.Choice(name="Add", value="add"),
        app_commands.Choice(name="Remove", value="remove"),
        app_commands.Choice(name="Set", value="set"),
    ])
    async def adjustbalance(self, interaction: discord.Interaction, member: discord.Member,
                            action: app_commands.Choice[str], amount: int):
        async def work():
            if not is_admin(interaction):
                return ADMIN_ONLY_MSG
            if member.bot:
                return "🤖 Bots don't carry wallets."
            minimum = 0 if action.value == "set" else 1
            if not minimum <= amount <= MAX_ADMIN_ADJUST:
                return f"❌ Amount must be between {minimum} and {MAX_ADMIN_ADJUST:,}."
            await self._get_or_create_profile(member.id)
            current = {"$ifNull": [f"${DB_FIELD}", 0]}
            value = {"add": {"$add": [current, amount]},
                     "remove": {"$max": [0, {"$subtract": [current, amount]}]},
                     "set": amount}[action.value]
            before_doc = await self.profiles.find_one_and_update(
                {"_id": str(member.id)}, [{"$set": {DB_FIELD: value}}],
                return_document=ReturnDocument.BEFORE)
            before = before_doc.get(DB_FIELD, 0)
            after = (await self._get_or_create_profile(member.id)).get(DB_FIELD, 0)
            self._audit("admin_adjust", member.id, after - before, interaction.guild.id,
                        by=str(interaction.user.id), action=action.value)
            return simple_embed("🛠️ Balance Adjusted",
                                f"**{action.name}** → {member.mention}: {plain_money(before)} → {plain_money(after)}")
        await self._run(interaction, work, ephemeral=True)

    # ---------- games ----------

    async def _settle_bet(self, interaction, game: str, bet: int, profit: int):
        """Apply a finished bet in ONE update. profit > 0 win, 0 push, < 0 loss.

        Returns (error, refund). The wallet filter guarantees the stake was covered.
        """
        user_id = interaction.user.id
        if not 1 <= bet <= MAX_BET:
            return f"❌ Bets must be between 1 and {MAX_BET:,} {CURRENCY_NAME}.", 0
        await self._get_or_create_profile(user_id)
        res = await self.profiles.update_one(
            {"_id": str(user_id), DB_FIELD: {"$gte": bet}},
            {"$inc": {DB_FIELD: profit, "games_played": 1}})
        if res.matched_count != 1:
            return f"❌ You don't have enough {CURRENCY_NAME} for that bet.", 0
        refund = 0
        if profit <= -LUCK_MIN_LOSS and random.random() < LUCK_PROC_CHANCE:
            refund = min(-profit, LUCK_MAX_REFUND)
            if not await self._use_item(user_id, "luck_charm", {"$inc": {DB_FIELD: refund}}):
                refund = 0
        self._audit(game, user_id, profit + refund, interaction.guild.id, bet=bet)
        await self._after_action(interaction, "games")
        return None, refund

    @staticmethod
    def _outcome_field(embed, profit: int, refund: int, win_title: str, lose_title: str):
        if profit > 0:
            embed.add_field(name=win_title, value=f"You won {money(profit)}!")
        else:
            text = f"You lost {money(-profit)}."
            if refund:
                text += f"\n🍀 Your **Luck Charm** refunded {money(refund)}!"
            embed.add_field(name=lose_title, value=text)

    async def _play_slots(self, interaction):
        items = ["🐉", "💎", "⚔️", "🔥", "🍉"]
        reels = [random.choice(items) for _ in range(3)]
        matches = 3 - len(set(reels))  # 2 = triple, 1 = pair
        payout = SLOTS_TRIPLE if matches == 2 else SLOTS_PAIR if matches == 1 else 0
        error, _ = await self._settle_bet(interaction, "slots", SLOTS_COST, payout - SLOTS_COST)
        if error:
            return error
        embed = simple_embed("🎰 Eternal DRAGON SLOTS 🎰", f"\n> **[ {' | '.join(reels)} ]**\n")
        if payout:
            embed.add_field(name="🎉 JACKPOT!" if matches == 2 else "✨ Small Win!", value=f"Paid out {money(payout)}!")
        else:
            embed.add_field(name="💀 No Match!", value=f"Lost {money(SLOTS_COST)}.")
        return embed

    async def _play_roll(self, interaction, bet: int, guess: int):
        result = random.randint(1, 6)
        profit = int(bet * ROLL_PROFIT) if guess == result else -bet
        error, refund = await self._settle_bet(interaction, "roll", bet, profit)
        if error:
            return error
        face = "⚀⚁⚂⚃⚄⚅"[result - 1]
        embed = simple_embed("🪙 Flame Roll", f"The die tumbles... {face} **{result}**!", discord.Color.orange())
        self._outcome_field(embed, profit, refund, "🎉 Perfect Guess!", "💀 Missed It!")
        return embed

    async def _play_cards(self, interaction, bet: int):
        names = {1: "A", 11: "J", 12: "Q", 13: "K"}
        mine, dragon = random.randint(1, 13), random.randint(1, 13)
        profit = 0 if mine == dragon else int(bet * CARDS_PROFIT) if mine > dragon else -bet
        error, refund = await self._settle_bet(interaction, "cards", bet, profit)
        if error:
            return error
        embed = simple_embed("🎴 Flame Cards",
                             f"Your card: **{names.get(mine, mine)}**\nFlamy's card: **{names.get(dragon, dragon)}**",
                             discord.Color.purple())
        if profit == 0:
            embed.add_field(name="🤝 Push!", value="It's a tie. Your bet has been returned.")
        else:
            self._outcome_field(embed, profit, refund, "🎉 You Win!", "💀 Flamy Wins!")
        return embed

    async def _play_highlow(self, interaction, bet: int, guess: str):
        start = random.randint(10, 90)
        nxt = random.choice([n for n in range(1, 101) if n != start])
        correct = (guess == "higher") == (nxt > start)
        profit = max(1, int(bet * HIGHLOW_PROFIT)) if correct else -bet
        error, refund = await self._settle_bet(interaction, "highlow", bet, profit)
        if error:
            return error
        embed = simple_embed("🎯 High-Low", f"Starting number: **{start}**\nNext number: **{nxt}**")
        self._outcome_field(embed, profit, refund, "🎉 Correct!", "💀 Wrong!")
        return embed

    async def _do_fish(self, interaction):
        user_id, now = interaction.user.id, int(time.time())
        data = await self._get_or_create_profile(user_id)
        roll = random.random()
        if roll < 0.05:
            catch, reward = "🐉 Baby Dragon Eel (LEGENDARY)", random.randint(400, 700)
        elif roll < 0.20:
            catch, reward = "🐡 Ember Pufferfish (RARE)", random.randint(150, 300)
        elif roll < 0.55:
            catch, reward = "🐟 River Trout", random.randint(40, 100)
        elif roll < 0.85:
            catch, reward = "🥾 Old Boot", random.randint(5, 20)
        else:
            catch, reward = None, 0
        res = await self.profiles.update_one(
            self._cooldown_query(user_id, "last_fish", now, FISH_COOLDOWN),
            {"$inc": {DB_FIELD: reward}, "$set": {"last_fish": now}})
        if res.modified_count != 1:
            left = max(1, (FISH_COOLDOWN - (now - data.get("last_fish", 0))) // 60)
            return f"🎣 Your line is still cast. Wait `{left} minutes`."
        bonus = 0
        if reward >= 150 and random.random() < LUCK_PROC_CHANCE:
            bonus = min(reward // 2, LUCK_MAX_REFUND)
            if not await self._use_item(user_id, "luck_charm", {"$inc": {DB_FIELD: bonus}}):
                bonus = 0
        self._audit("fish", user_id, reward + bonus, interaction.guild.id)
        await self._after_action(interaction)
        text = f"You reeled in a **{catch}**! Sold for {money(reward)}." if catch else "The line stayed still... nothing bit."
        if bonus:
            text += f"\n🍀 Your **Luck Charm** added {money(bonus)}!"
        return simple_embed("🎣 River of Embers", text, discord.Color.teal())

    @app_commands.command(name="slots", description="Play the Dragon Slot Machine!")
    async def slots(self, interaction: discord.Interaction):
        await self._run(interaction, lambda: self._play_slots(interaction))

    @app_commands.command(name="roll", description="Bet Vrelars and guess the number the dragon die will land on (1-6)")
    @app_commands.describe(bet="Amount of Vrelars to wager", guess="Your guess, from 1 to 6")
    async def roll(self, interaction: discord.Interaction, bet: int, guess: app_commands.Range[int, 1, 6]):
        await self._run(interaction, lambda: self._play_roll(interaction, bet, guess))

    @app_commands.command(name="cards", description="Draw a card against Flamy the dragon, highest card wins!")
    @app_commands.describe(bet="Amount of Vrelars to wager")
    async def cards(self, interaction: discord.Interaction, bet: int):
        await self._run(interaction, lambda: self._play_cards(interaction, bet))

    @app_commands.command(name="fish", description="Cast your line into the River of Embers for a chance at rare rewards")
    async def fish(self, interaction: discord.Interaction):
        await self._run(interaction, lambda: self._do_fish(interaction))

    @app_commands.command(name="highlow", description="Bet Vrelars and guess if the next number will be higher or lower")
    @app_commands.describe(bet="Amount of Vrelars to wager", guess="Will the next number be higher or lower?")
    @app_commands.choices(guess=[
        app_commands.Choice(name="Higher", value="higher"),
        app_commands.Choice(name="Lower", value="lower"),
    ])
    async def highlow(self, interaction: discord.Interaction, bet: int, guess: app_commands.Choice[str]):
        await self._run(interaction, lambda: self._play_highlow(interaction, bet, guess.value))

    # ==========================================
    # MARKET / SHOP SYSTEM
    # ==========================================

    @app_commands.command(name="shop", description="Browse items and perks available in the Eternal Market")
    async def shop(self, interaction: discord.Interaction):
        async def action():
            embed = discord.Embed(
                title="🛒 Eternal Faction Market",
                description=f"Use `/buy <item_id>` to purchase items using your Dragon {CURRENCY_NAME}!",
                color=discord.Color.gold())
            for index, (key, item) in enumerate(SHOP_CATALOG.items(), start=1):
                embed.add_field(name=f"{index}. {item['emoji']} {item['name']} (`{key}`)",
                                value=f"Price: {money(item['price'])}\n*{item['desc']}*", inline=False)
            return embed
        await self._run(interaction, action)

    async def _resolve_shop_role(self, guild: discord.Guild, key: str, item: dict):
        """Find (or create) the Discord role that backs a role-type shop item."""
        config = await self._get_guild_config(guild.id)
        role_id = (config.get("shop_roles") or {}).get(key)
        if role_id:
            role = guild.get_role(int(role_id))
            if role:
                return role
        role = discord.utils.get(guild.roles, name=item["role_name"])
        if role:
            return role
        try:
            return await guild.create_role(name=item["role_name"], colour=discord.Colour(item["color"]),
                                           reason="Flamy shop role auto-created")
        except discord.HTTPException:
            return None

    async def _do_buy(self, interaction, item_id: str, quantity: int):
        key = item_id.lower().strip()
        item = SHOP_CATALOG.get(key)
        if item is None:
            return "❌ Item not found! Use `/shop` to view valid item IDs."
        if item["kind"] != "consumable":
            quantity = 1
        price = item["price"] * quantity
        user_id = interaction.user.id
        wallet = (await self._get_or_create_profile(user_id)).get(DB_FIELD, 0)
        short = f"❌ You need {money(price)}, but you only have {plain_money(wallet)}."
        if wallet < price:
            return short
        effect = ""
        if item["kind"] == "consumable":
            owned = item.get("charges", 1) * quantity
            if not await self._debit(user_id, price, {f"consumables.{key}": owned}):
                return short
            effect = f"\nAdded **{owned}** to your `/items`."
        elif item["kind"] == "role":
            role = await self._resolve_shop_role(interaction.guild, key, item)
            if role is None:
                return "❌ I couldn't find or create that role. Ask an admin to use `/setshoprole`. You were not charged."
            if role in interaction.user.roles:
                return f"🔥 You already wear **{role.name}**! You were not charged."
            if not await self._debit(user_id, price):  # pay first, refund if the role fails
                return short
            try:
                await interaction.user.add_roles(role, reason=f"Purchased '{item['name']}' from Flamy shop")
            except discord.HTTPException:
                await self._credit(user_id, price)
                return "❌ I can't assign that role (it may sit above my highest role). You were refunded."
            effect = f"\nYou now wear the {role.mention} role!"
        else:  # xpboost: debit and extend the timer in one update
            now = int(time.time())
            res = await self.profiles.update_one(
                {"_id": str(user_id), DB_FIELD: {"$gte": price}},
                [{"$set": {
                    DB_FIELD: {"$subtract": [f"${DB_FIELD}", price]},
                    "xpboost_until": {"$add": [
                        {"$max": [{"$ifNull": ["$xpboost_until", 0]}, now]}, XPBOOST_DURATION]}}}])
            if res.modified_count != 1:
                return short
            until = (await self._get_or_create_profile(user_id))["xpboost_until"]
            effect = f"\n⚡ Double XP is active until <t:{int(until)}:f>!"
        if item["kind"] != "consumable":
            await self.profiles.update_one({"_id": str(user_id)}, {"$push": {"inventory": item["name"]}})
        self._audit("purchase", user_id, -price, interaction.guild.id, item=key, quantity=quantity)
        return simple_embed("🎉 Purchase Successful!",
                            f"You bought **{item['name']}** ×{quantity} for {money(price)}!{effect}",
                            discord.Color.green())

    @app_commands.command(name="buy", description="Purchase an item from the Eternal shop")
    @app_commands.describe(item_id="Item ID from /shop", quantity="How many (consumables only)")
    async def buy(self, interaction: discord.Interaction, item_id: str,
                  quantity: app_commands.Range[int, 1, 20] = 1):
        await self._run(interaction, lambda: self._do_buy(interaction, item_id, quantity))

    @buy.autocomplete("item_id")
    async def _buy_autocomplete(self, interaction: discord.Interaction, current: str):
        return [app_commands.Choice(name=f"{v['name']} — {v['price']:,}", value=k)
                for k, v in SHOP_CATALOG.items() if current.lower() in f"{k} {v['name']}".lower()][:25]

    @app_commands.command(name="setshoprole", description="Link a shop item to a specific server role (Admin only)")
    @app_commands.describe(item="Which shop item", role="The role buyers receive")
    @app_commands.choices(item=[
        app_commands.Choice(name="Dragon Guard (guard)", value="guard"),
        app_commands.Choice(name="Flame Aura (aura)", value="aura"),
    ])
    @app_commands.checks.has_permissions(manage_roles=True)
    async def setshoprole(self, interaction: discord.Interaction, item: app_commands.Choice[str], role: discord.Role):
        if not await self._set_config(interaction.guild.id, {"$set": {f"shop_roles.{item.value}": str(role.id)}}):
            return await send_private(interaction, "❌ Shop role storage is currently unavailable.")
        await send_private(interaction, f"✅ Buying `{item.value}` will now grant **{role.name}**.")

    @app_commands.command(name="inventory", description="View the items you have purchased from the Eternal Market")
    async def inventory(self, interaction: discord.Interaction):
        async def action():
            data = await self._get_or_create_profile(interaction.user.id)
            counts = {}
            for entry in data.get("inventory", []):
                counts[entry] = counts.get(entry, 0) + 1
            for key, qty in (data.get("consumables") or {}).items():
                if qty > 0:
                    counts[SHOP_CATALOG.get(key, {}).get("name", key)] = qty
            embed = discord.Embed(title=f"🎒 {interaction.user.name}'s Inventory", color=discord.Color.dark_gold())
            embed.description = "\n".join(f"• **{n}** x{q}" for n, q in counts.items())[:4000] \
                or "📦 *Your bag is empty. Visit `/shop` to purchase items!*"
            boost = int(data.get("xpboost_until", 0) or 0)
            if boost > time.time():
                embed.add_field(name="⚡ Active Effects", value=f"Double XP ends <t:{boost}:R>", inline=False)
            return embed
        await self._run(interaction, action)

    # ==========================================
    # VAULT / SAVINGS SYSTEM
    # ==========================================

    vault_group = app_commands.Group(name="vault", description="Manage your Vrelars savings vault")

    async def _vault_move(self, interaction, direction: str, raw: str):
        user_id = interaction.user.id
        source, target = (DB_FIELD, "vault") if direction == "deposit" else ("vault", DB_FIELD)
        key = ("vault", user_id, direction, str(raw).strip().lower())
        if self.recent_moves.get(key):
            return "⏳ Identical request just went through — wait a few seconds if you meant to repeat it."
        available = (await self._get_or_create_profile(user_id)).get(source, 0)
        amount = parse_amount(raw, available)
        if amount is None:
            if str(raw).strip().lower() in ("all", "max", "half"):
                return f"❌ There's nothing to move from your {'wallet' if source == DB_FIELD else 'vault'}."
            return f"❌ Enter a whole number (up to {MAX_MOVE:,}), `half`, or `all`."
        if not await self._move_vault(user_id, source, target, amount):
            return f"❌ You don't have that many {CURRENCY_NAME} there."
        self.recent_moves.set(key, True)
        self._audit(f"vault_{direction}", user_id, amount, interaction.guild.id)
        data = await self._get_or_create_profile(user_id)
        verb = "🏦 Deposited" if direction == "deposit" else "💳 Withdrew"
        return simple_embed("Vault Updated",
                            f"{verb} {money(amount)}.\nWallet: {plain_money(data.get(DB_FIELD, 0))}\n"
                            f"Vault: {plain_money(data.get('vault', 0))}", discord.Color.teal())

    @vault_group.command(name="balance", description="Check how many Vrelars you have saved in your vault")
    async def vault_balance(self, interaction: discord.Interaction):
        async def action():
            data = await self._get_or_create_profile(interaction.user.id)
            return simple_embed("🏦 Eternal Vault",
                                f"Wallet: {plain_money(data.get(DB_FIELD, 0))}\nVault: {plain_money(data.get('vault', 0))}",
                                discord.Color.teal())
        await self._run(interaction, action, ephemeral=True)

    @vault_group.command(name="deposit", description="Move Vrelars from your wallet into your protected vault")
    @app_commands.describe(amount="A number (500, 2k), 'half', or 'all'")
    async def vault_deposit(self, interaction: discord.Interaction, amount: str):
        await self._run(interaction, lambda: self._vault_move(interaction, "deposit", amount), ephemeral=True)

    @vault_group.command(name="withdraw", description="Move Vrelars from your vault back into your wallet")
    @app_commands.describe(amount="A number (500, 2k), 'half', or 'all'")
    async def vault_withdraw(self, interaction: discord.Interaction, amount: str):
        await self._run(interaction, lambda: self._vault_move(interaction, "withdraw", amount), ephemeral=True)

    @vault_group.command(name="bonus", description="Collect daily interest on your vault savings")
    async def vault_bonus(self, interaction: discord.Interaction):
        async def action():
            user_id, now = interaction.user.id, int(time.time())
            data = await self._get_or_create_profile(user_id)
            vault = int(data.get("vault", 0))
            last = int(data.get("last_vault_bonus", 0) or 0)
            if vault < VAULT_BONUS_MIN_VAULT:
                return (f"🏦 Flamy only pays interest on vaults holding at least {money(VAULT_BONUS_MIN_VAULT)}. "
                        f"Yours holds {plain_money(vault)}.")
            if last and now - last < VAULT_BONUS_COOLDOWN:
                left = VAULT_BONUS_COOLDOWN - (now - last)
                return f"⏳ Your vault is still ripening! Come back in `{left // 3600}h {(left % 3600) // 60}m`."
            bonus = max(1, min(int(vault * VAULT_BONUS_RATE), VAULT_BONUS_CAP))
            query = self._cooldown_query(user_id, "last_vault_bonus", now, VAULT_BONUS_COOLDOWN)
            query["vault"] = {"$gte": vault}  # can't withdraw mid-claim and keep interest
            res = await self.profiles.update_one(query, {"$inc": {"vault": bonus}, "$set": {"last_vault_bonus": now}})
            if res.modified_count != 1:
                return "⚠️ Your vault changed — please try again."
            self._audit("vault_bonus", user_id, bonus, interaction.guild.id)
            return simple_embed("🏦 Vault Interest Collected!",
                                f"Your hoard grew by {money(bonus)}!\nNew vault total: {plain_money(vault + bonus)}",
                                discord.Color.teal())
        await self._run(interaction, action)

    # ==========================================
    # XP & RANK SYSTEM
    # ==========================================

    @app_commands.command(name="rank", description="View your current XP and faction level")
    async def rank(self, interaction: discord.Interaction):
        await self._run(interaction, lambda: self._stats_embed(interaction.user))

    rankroles_group = app_commands.Group(name="rankroles", description="Configure roles automatically awarded at certain levels")

    @rankroles_group.command(name="set", description="Assign a role reward for reaching a specific level (Admin only)")
    @app_commands.describe(level="The level required", role="The role to award")
    @app_commands.checks.has_permissions(manage_roles=True)
    async def rankroles_set(self, interaction: discord.Interaction, level: app_commands.Range[int, 1, 1000],
                            role: discord.Role):
        if not await self._set_config(interaction.guild.id, {"$set": {f"rank_roles.{level}": str(role.id)}}):
            return await send_private(interaction, "❌ Rank role storage is currently unavailable.")
        await send_private(interaction, f"✅ Members will now receive **{role.name}** upon reaching Level `{level}`.")

    @rankroles_group.command(name="list", description="View all configured rank role rewards")
    async def rankroles_list(self, interaction: discord.Interaction):
        await interaction.response.defer()
        config = await self._get_guild_config(interaction.guild.id)
        lines = []
        for level, role_id in sorted(config.get("rank_roles", {}).items(), key=lambda p: int(p[0])):
            role = interaction.guild.get_role(int(role_id))
            lines.append(f"Level `{level}` → **{role.name if role else '*(deleted role)*'}**")
        await interaction.followup.send(embed=simple_embed(
            "🏅 Rank Role Rewards", "\n".join(lines)[:4000] or "📜 *No rank roles have been configured yet.*",
            discord.Color.dark_teal()))

    @app_commands.command(name="xpsettings", description="Configure how much XP members earn per message (Admin only)")
    @app_commands.describe(xp_min="Minimum XP per message", xp_max="Maximum XP per message", cooldown_seconds="Seconds between XP gains per member")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def xpsettings(self, interaction: discord.Interaction, xp_min: int, xp_max: int, cooldown_seconds: int):
        if not (0 < xp_min <= xp_max <= 1000 and 0 <= cooldown_seconds <= 86400):
            return await send_private(interaction, "❌ Use 0 < xp_min ≤ xp_max ≤ 1000 and a cooldown of 0-86400s.")
        update = {"$set": {"xp_min": xp_min, "xp_max": xp_max, "xp_cooldown": cooldown_seconds}}
        if not await self._set_config(interaction.guild.id, update):
            return await send_private(interaction, "❌ Settings storage is currently unavailable.")
        await send_private(interaction, f"⚙️ XP settings updated: **{xp_min}-{xp_max} XP**, **{cooldown_seconds}s** cooldown.")

    # ==========================================
    # ROLES MANAGEMENT
    # ==========================================

    @app_commands.command(name="wings", description="Check the roles (wings) you currently hold in the faction")
    async def wings(self, interaction: discord.Interaction):
        member = interaction.user
        roles = [r.mention for r in reversed(member.roles) if r.name != "@everyone"]
        await interaction.response.send_message(embed=simple_embed(
            f"📜 {member.name}'s Wings", ", ".join(roles)[:4000] or "*You currently hold no faction roles.*",
            discord.Color.dark_purple()))

    @app_commands.command(name="roleselect", description="Configure or open the self-assignable role picker")
    async def roleselect(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        config = await self._get_guild_config(interaction.guild.id)
        roles = [interaction.guild.get_role(int(r)) for r in config.get("self_roles", [])]
        roles = [r for r in roles if r is not None]
        if not roles:
            return await interaction.followup.send("🎖️ No self-assignable roles yet. Ask an admin to use `/addselfrole`.")
        await interaction.followup.send(
            embed=simple_embed("🎖️ Faction Role Picker", "Select a role below to add or remove it."),
            view=SelfRoleView(roles))

    @app_commands.command(name="addselfrole", description="Add a role to the self-assignable role picker (Admin only)")
    @app_commands.describe(role="The role to make self-assignable")
    @app_commands.checks.has_permissions(manage_roles=True)
    async def addselfrole(self, interaction: discord.Interaction, role: discord.Role):
        perms = role.permissions
        if perms.administrator or perms.manage_guild or perms.manage_roles:
            return await send_private(interaction, "❌ Staff roles can't be made self-assignable.")
        if not await self._set_config(interaction.guild.id, {"$addToSet": {"self_roles": str(role.id)}}):
            return await send_private(interaction, "❌ Role storage is currently unavailable.")
        await send_private(interaction, f"✅ **{role.name}** is now available in `/roleselect`.")

    @app_commands.command(name="setclaimrole", description="Register a claimable event role and its secret code (Admin only)")
    @app_commands.describe(code="The word members must type to claim the role", role="The role to grant")
    @app_commands.checks.has_permissions(manage_roles=True)
    async def setclaimrole(self, interaction: discord.Interaction, code: str, role: discord.Role):
        key = code.lower().strip()
        if not re.fullmatch(r"[a-z0-9_\- ]{1,40}", key):
            return await send_private(interaction, "❌ Codes: 1-40 letters, numbers, spaces, `_` or `-`.")
        if not await self._set_config(interaction.guild.id, {"$set": {f"event_roles.{key}": str(role.id)}}):
            return await send_private(interaction, "❌ Role storage is currently unavailable.")
        await send_private(interaction, f"✅ Members can now claim **{role.name}** using `/claimrole {key}`.")

    @app_commands.command(name="claimrole", description="Claim a limited-time event role using its code word")
    @app_commands.describe(code="The event code word")
    async def claimrole(self, interaction: discord.Interaction, code: str):
        await interaction.response.defer(ephemeral=True)
        config = await self._get_guild_config(interaction.guild.id)
        role_id = config.get("event_roles", {}).get(code.lower().strip())
        if not role_id:
            return await interaction.followup.send("❌ That code doesn't match any active event role.")
        role = interaction.guild.get_role(int(role_id))
        if role is None:
            return await interaction.followup.send("❌ That event role no longer exists.")
        if role in interaction.user.roles:
            return await interaction.followup.send(f"🔥 You already hold **{role.name}**!")
        try:
            await interaction.user.add_roles(role, reason="Event role claimed")
            await interaction.followup.send(f"🎁 You claimed the **{role.name}** role!")
        except discord.HTTPException:
            await interaction.followup.send("❌ I couldn't assign that role. Please contact a moderator.")

    # ==========================================
    # UTILITY & INFO
    # ==========================================

    @app_commands.command(name="facstats", description="View general statistics about the Eternal faction server")
    async def facstats(self, interaction: discord.Interaction):
        await interaction.response.defer()
        guild = interaction.guild
        bots = sum(1 for member in guild.members if member.bot)
        humans = guild.member_count - bots

        embed = discord.Embed(title=f"📊 {guild.name} Faction Stats", color=discord.Color.dark_blue())
        if guild.icon:
            embed.set_thumbnail(url=guild.icon.url)
        embed.add_field(name="👤 Members", value=f"`{humans}`", inline=True)
        embed.add_field(name="🤖 Bots", value=f"`{bots}`", inline=True)
        embed.add_field(name="📁 Channels", value=f"`{len(guild.channels)}`", inline=True)
        embed.add_field(name="🏷️ Roles", value=f"`{len(guild.roles)}`", inline=True)
        embed.add_field(name="💎 Boosts", value=f"`{guild.premium_subscription_count}`", inline=True)
        embed.add_field(name="📅 Created", value=f"{guild.created_at.strftime('%Y-%m-%d')}", inline=True)
        await interaction.followup.send(embed=embed)

    @app_commands.command(name="avatar", description="View a member's avatar")
    @app_commands.describe(member="The member whose avatar you want to see (defaults to yourself)")
    async def avatar(self, interaction: discord.Interaction, member: discord.Member = None):
        await interaction.response.defer()
        target = member or interaction.user
        embed = discord.Embed(title=f"🖼️ {target.name}'s Avatar", color=discord.Color.blue())
        embed.set_image(url=target.display_avatar.url)
        await interaction.followup.send(embed=embed)

    @app_commands.command(name="ping", description="Check Flamy's response latency")
    async def ping(self, interaction: discord.Interaction):
        latency_ms = round(self.bot.latency * 1000)
        embed = discord.Embed(title="📶 Flamy Ping", description=f"Pong! Latency: `{latency_ms}ms`", color=discord.Color.green())
        await interaction.response.send_message(embed=embed)

    # ==========================================
    # FLAMY AI & FUN
    # ==========================================

    ROAST_LINES = [
        "you bring everyone so much joy... when you leave the call.",
        "you're like a cloud — when you disappear, it's a beautiful day.",
        "you're the reason the Dragon statue has trust issues.",
        "even the slot machine feels bad taking your Vrelars.",
        "you have the confidence of a jackpot and the luck of a fine.",
        "somewhere, a coin is flipping just to avoid landing on your side.",
    ]

    @app_commands.command(name="roast", description="Get playfully roasted by Flamy (all in good fun!)")
    @app_commands.describe(member="The member to roast (defaults to yourself)")
    async def roast(self, interaction: discord.Interaction, member: discord.Member = None):
        target = member or interaction.user
        await interaction.response.send_message(f"🔥 {target.mention}, {random.choice(self.ROAST_LINES)}")

    @app_commands.command(name="match", description="Test your compatibility with another faction member")
    @app_commands.describe(member="The member to test compatibility with")
    async def match(self, interaction: discord.Interaction, member: discord.Member):
        ids = sorted([interaction.user.id, member.id])
        rng = random.Random(ids[0] * 31 + ids[1])
        percent = rng.randint(1, 100)

        if percent >= 85:
            verdict = "🔥 A legendary bond! You two are basically faction royalty."
        elif percent >= 60:
            verdict = "💖 A strong connection! Great teamwork potential."
        elif percent >= 35:
            verdict = "🤝 Decent compatibility — could go either way."
        else:
            verdict = "🧊 Rocky start... but even rivals can become allies!"

        embed = discord.Embed(
            title="💕 Flamy Match",
            description=f"{interaction.user.mention} ❤️ {member.mention}\n\n**Compatibility: {percent}%**\n{verdict}",
            color=discord.Color.magenta(),
        )
        await interaction.response.send_message(embed=embed)

    _ALLOWED_OPERATORS = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.Pow: operator.pow,
        ast.Mod: operator.mod,
        ast.USub: operator.neg,
        ast.UAdd: operator.pos,
    }

    @classmethod
    def _safe_eval(cls, node):
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
                return node.value
            raise ValueError("Only numbers are allowed.")
        if isinstance(node, ast.BinOp) and type(node.op) in cls._ALLOWED_OPERATORS:
            left, right = cls._safe_eval(node.left), cls._safe_eval(node.right)
            if isinstance(node.op, ast.Pow) and (abs(right) > 100 or abs(left) > 10**6):
                raise ValueError("Exponent too large.")
            value = cls._ALLOWED_OPERATORS[type(node.op)](left, right)
            if isinstance(value, complex) or abs(value) > 10**100 or (
                    isinstance(value, float) and not math.isfinite(value)):
                raise ValueError("Result out of range.")
            return value
        if isinstance(node, ast.UnaryOp) and type(node.op) in cls._ALLOWED_OPERATORS:
            return cls._ALLOWED_OPERATORS[type(node.op)](cls._safe_eval(node.operand))
        raise ValueError("Only basic arithmetic (+ - * / % **) is allowed.")

    async def _reply_calc(self, interaction: discord.Interaction, expression: str, ephemeral: bool = False):
        try:
            if len(expression) > 100:
                raise ValueError("Too long.")
            result = self._safe_eval(ast.parse(expression, mode="eval").body)
            embed = simple_embed("🧮 Quick Calc", f"`{expression}` = **{result}**")
            await interaction.response.send_message(embed=embed, ephemeral=ephemeral)
        except (ValueError, ZeroDivisionError, SyntaxError, TypeError, OverflowError, RecursionError, MemoryError):
            await send_private(interaction, "❌ That isn't a valid (reasonably sized) expression. Try `(12 + 8) * 3 / 2`.")

    @app_commands.command(name="calc", description="Evaluate a quick math expression")
    @app_commands.describe(expression="A math expression, e.g. (12 + 8) * 3 / 2")
    async def calc(self, interaction: discord.Interaction, expression: str):
        await self._reply_calc(interaction, expression)


    # ==========================================
    # LEADERBOARDS (helper cache -> MongoDB)
    # ==========================================

    def _views_panel(self):
        return [StatsPanelView(self)]

    async def _leaderboard_rows(self, category: str, page: int):
        key = (category, page)
        cached = self.lb_cache.get(key)
        if cached is not None:
            return cached
        helper = getattr(self, "_helper_leaderboard", None)
        result = await helper(category, page) if helper else None
        if result is None:
            net = {"$add": [{"$ifNull": [f"${DB_FIELD}", 0]}, {"$ifNull": ["$vault", 0]}]}
            value = {"net": net, "vault": {"$ifNull": ["$vault", 0]}, "xp": {"$ifNull": ["$xp", 0]},
                     "activity": {"$ifNull": ["$activity_count", 0]}}[category]
            pipeline = [
                {"$project": {DB_FIELD: 1, "vault": 1, "xp": 1, "activity_count": 1,
                              "work_count": 1, "value": value}},
                {"$match": {"value": {"$gt": 0}}},
                {"$sort": {"value": -1, "_id": 1}},
                {"$skip": page * LB_PAGE_SIZE},
                {"$limit": LB_PAGE_SIZE + 1},
            ]
            rows = await self.profiles.aggregate(pipeline).to_list(length=LB_PAGE_SIZE + 1)
            result = (rows[:LB_PAGE_SIZE], len(rows) > LB_PAGE_SIZE)
        self.lb_cache.set(key, result)
        return result

    async def _leaderboard_page(self, category: str, page: int):
        rows, has_next = await self._leaderboard_rows(category, page)
        name, emoji = LB_CATEGORIES[category]
        lines = []
        for rank, row in enumerate(rows, start=page * LB_PAGE_SIZE + 1):
            badge = ["🥇", "🥈", "🥉"][rank - 1] if rank <= 3 else f"`#{rank}`"
            wallet, vault, xp = row.get(DB_FIELD, 0), row.get("vault", 0), row.get("xp", 0)
            if category == "net":
                detail = f"**{wallet + vault:,}** ✨ (👛 {wallet:,} · 🏦 {vault:,})"
            elif category == "vault":
                detail = f"**{vault:,}** ✨ (👛 {wallet:,})"
            elif category == "xp":
                detail = f"**{xp:,}** XP (Lv {self.calculate_level(xp)})"
            else:
                detail = f"**{row.get('activity_count', 0):,}** actions ({row.get('work_count', 0):,} work shifts)"
            lines.append(f"{badge} <@{row['_id']}> — {detail}")
        embed = simple_embed(f"🏆 {emoji} {name} Leaderboard", "\n".join(lines) or "📜 *Nobody here yet!*",
                             discord.Color.gold())
        embed.set_footer(text=f"Page {page + 1} • refreshes about every minute")
        return embed, has_next and page + 1 < LB_MAX_PAGES

    async def _open_leaderboard(self, interaction, ephemeral: bool = False, category: str = "net"):
        async def action():
            embed, has_next = await self._leaderboard_page(category, 0)
            return embed, LeaderboardView(self, interaction.user.id, category, 0, has_next)
        await self._run(interaction, action, ephemeral=ephemeral)

    @app_commands.command(name="leaderboard", description="Net worth, vault, XP and activity rankings")
    @app_commands.choices(category=[app_commands.Choice(name=n, value=k) for k, (n, _) in LB_CATEGORIES.items()])
    async def leaderboard(self, interaction: discord.Interaction, category: app_commands.Choice[str] = None):
        await self._open_leaderboard(interaction, category=category.value if category else "net")

    # ==========================================
    # PROGRESSION PANEL + POLLS
    # ==========================================

    @app_commands.command(name="statspanel", description="Post or refresh the EXP & Stats panel (Admin only)")
    @app_commands.describe(channel="Your #stats-board / #progression channel")
    async def statspanel(self, interaction: discord.Interaction, channel: discord.TextChannel):
        if not is_admin(interaction):
            return await send_private(interaction, ADMIN_ONLY_MSG)
        await interaction.response.defer(ephemeral=True)
        embed = simple_embed(
            "📊 FlamingDeath Progression Board",
            "**Tap a button. Only you can see the reply.**\n\n"
            "⭐ Chat and play to earn EXP (every 500 EXP = 1 level)\n"
            "🎁 Claim daily to build your streak\n"
            f"{CURRENCY_EMOJI} Earn {CURRENCY_NAME} and keep savings in your vault\n"
            "🏆 Climb the net worth, vault, XP and activity boards",
            discord.Color.blurple())
        config = await self._get_guild_config(interaction.guild.id)
        old = config.get("stats_panel") or {}
        message = None
        if old.get("channel_id") == str(channel.id):
            try:
                message = await channel.fetch_message(int(old["message_id"]))
                await message.edit(embed=embed, view=StatsPanelView(self))
            except discord.HTTPException:
                message = None
        note = ""
        if message is None:
            try:
                message = await channel.send(embed=embed, view=StatsPanelView(self))
            except discord.HTTPException:
                return await interaction.followup.send("❌ I can't post there. Check my channel permissions.")
            try:
                await message.pin()
            except discord.HTTPException:
                note = " I couldn't pin it, so please pin it manually."
        await self._set_config(interaction.guild.id, {"$set": {"stats_panel": {
            "channel_id": str(channel.id), "message_id": str(message.id)}}})
        await interaction.followup.send(f"✅ Panel is live in {channel.mention}.{note}")

    @app_commands.command(name="poll", description="Start a quick community poll (Admin only)")
    @app_commands.describe(question="What to ask", options="2-5 choices separated by |", hours="Duration in hours")
    async def poll(self, interaction: discord.Interaction, question: app_commands.Range[str, 1, 250],
                   options: str, hours: app_commands.Range[int, 1, 168] = 24):
        if not is_admin(interaction):
            return await send_private(interaction, ADMIN_ONLY_MSG)
        choices = [c.strip()[:55] for c in options.split("|") if c.strip()]
        if not 2 <= len(choices) <= 5:
            return await send_private(interaction, "❌ Give 2-5 choices, like `Raid | Trivia | Drops`.")
        if hasattr(discord, "Poll"):  # native polls, discord.py 2.4+
            native = discord.Poll(question=question, duration=timedelta(hours=hours))
            for choice in choices:
                native.add_answer(text=choice)
            return await interaction.response.send_message(poll=native)
        marks = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣"]
        body = "\n".join(f"{marks[i]} {c}" for i, c in enumerate(choices))
        await interaction.response.send_message(embed=simple_embed(f"🗳️ {question}", body))
        message = await interaction.original_response()
        for mark in marks[:len(choices)]:
            await message.add_reaction(mark)

    # ==========================================
    # CONSUMABLES
    # ==========================================

    @app_commands.command(name="items", description="View your consumables, or switch one on/off")
    @app_commands.describe(toggle="Turn a consumable's automatic use on or off")
    @app_commands.choices(toggle=ITEM_CHOICES)
    async def items(self, interaction: discord.Interaction, toggle: app_commands.Choice[str] = None):
        async def action():
            user_id = interaction.user.id
            data = await self._get_or_create_profile(user_id)
            off = set(data.get("consumables_off", []))
            if toggle:
                op = "$pull" if toggle.value in off else "$addToSet"
                await self.profiles.update_one({"_id": str(user_id)}, {op: {"consumables_off": toggle.value}})
                off ^= {toggle.value}
            owned = data.get("consumables") or {}
            lines = [f"{v['emoji']} **{v['name']}** ×{owned.get(k, 0)} — {'⏸️ off' if k in off else '✅ armed'}"
                     for k, v in CONSUMABLES.items()]
            return simple_embed("🧪 Your Consumables", "\n".join(lines) + "\n\nBuy more with `/buy`.")
        await self._run(interaction, action, ephemeral=True)

    @quest_group.command(name="reroll", description="Spend a Quest Reroll to swap today's mission")
    async def quest_reroll(self, interaction: discord.Interaction):
        async def action():
            user_id = interaction.user.id
            quest = await self._ensure_quest(user_id)
            if quest.get("claimed"):
                return "✅ Today's mission is already claimed; there's nothing to reroll."
            fresh = self._new_quest(exclude_type=quest.get("type"))
            res = await self.profiles.update_one(
                {"_id": str(user_id), "consumables.quest_reroll": {"$gte": 1},
                 "quest.date": quest["date"], "quest.type": quest["type"], "quest.claimed": False},
                {"$inc": {"consumables.quest_reroll": -1}, "$set": {"quest": fresh}})
            if res.modified_count != 1:
                return "❌ You need a **Quest Reroll** (`/buy quest_reroll`)."
            self._audit("quest_reroll", user_id, 0, interaction.guild.id)
            return self._quest_embed(fresh)
        await self._run(interaction, action)

    # ==========================================
    # P2P TRADE
    # ==========================================

    async def _settle_trade(self, guild_id: int, a: int, b: int, give: dict, want: dict) -> bool:
        eid = await self._escrow_open("trade", guild_id, {a: give, b: want}, ttl=60)
        if await self._lock(a, eid, give) and await self._lock(b, eid, want):
            if await self._escrow_close(eid, {a: want, b: give}):
                self._audit("trade", a, want["v"] - give["v"], guild_id, partner=str(b), gave=give, got=want)
                self._audit("trade", b, give["v"] - want["v"], guild_id, partner=str(a), gave=want, got=give)
                return True
        await self._escrow_close(eid)  # refunds whatever was locked
        return False

    @app_commands.command(name="trade", description="Offer a safe two-way trade to another member")
    @app_commands.describe(member="Trade partner", offer_vrelars="Vrelars you give", offer_item="Item you give",
                           offer_qty="How many of it", want_vrelars="Vrelars you want",
                           want_item="Item you want", want_qty="How many of it")
    @app_commands.choices(offer_item=ITEM_CHOICES, want_item=ITEM_CHOICES)
    async def trade(self, interaction: discord.Interaction, member: discord.Member,
                    offer_vrelars: app_commands.Range[int, 0, 1_000_000_000] = 0,
                    offer_item: app_commands.Choice[str] = None,
                    offer_qty: app_commands.Range[int, 1, 100] = 1,
                    want_vrelars: app_commands.Range[int, 0, 1_000_000_000] = 0,
                    want_item: app_commands.Choice[str] = None,
                    want_qty: app_commands.Range[int, 1, 100] = 1):
        if member.bot or member.id == interaction.user.id:
            return await send_private(interaction, "❌ Pick another human member.")
        give = self._bundle(offer_vrelars, {offer_item.value: offer_qty} if offer_item else None)
        want = self._bundle(want_vrelars, {want_item.value: want_qty} if want_item else None)
        if not (give["v"] or give["items"] or want["v"] or want["items"]):
            return await send_private(interaction, "❌ The trade is empty.")
        if not await self._db_ready(interaction):
            return
        view = TradeView(self, interaction.user, member, give, want)
        await interaction.response.send_message(
            content=member.mention, view=view,
            embed=view.embed("Both traders must press **Confirm** within 3 minutes."))
        view.message = await interaction.original_response()

    # ==========================================
    # FACTION POOL + AUDIT
    # ==========================================

    pool_group = app_commands.Group(name="pool", description="The community faction pool")

    @pool_group.command(name="contribute", description="Donate Vrelars to the faction pool")
    @app_commands.describe(amount="A number (500, 2k), 'half', or 'all'")
    async def pool_contribute(self, interaction: discord.Interaction, amount: str):
        async def action():
            user_id, guild_id = interaction.user.id, interaction.guild.id
            wallet = (await self._get_or_create_profile(user_id)).get(DB_FIELD, 0)
            value = parse_amount(amount, wallet)
            if value is None or not await self._debit(user_id, value):
                return "❌ Enter a valid amount that your wallet can cover."
            try:
                await self._coll("faction_pool").update_one(
                    {"_id": str(guild_id)},
                    {"$inc": {"total": value, f"contributors.{user_id}": value}}, upsert=True)
            except Exception:
                await self._credit(user_id, value)
                log.exception("Pool contribution failed; refunded")
                return "❌ The pool is unavailable. You were refunded."
            self._audit("pool", user_id, -value, guild_id)
            return simple_embed("🏰 Faction Pool", f"{interaction.user.mention} contributed {money(value)}!",
                                discord.Color.green())
        await self._run(interaction, action)

    @pool_group.command(name="status", description="See the pool total and top contributors")
    async def pool_status(self, interaction: discord.Interaction):
        async def action():
            doc = await self._coll("faction_pool").find_one({"_id": str(interaction.guild.id)}) or {}
            top = sorted((doc.get("contributors") or {}).items(), key=lambda p: p[1], reverse=True)[:10]
            lines = [f"`#{i}` <@{uid}> — {money(v)}" for i, (uid, v) in enumerate(top, start=1)]
            return simple_embed("🏰 Faction Pool",
                                f"Total: {money(doc.get('total', 0))}\n\n" + "\n".join(lines))
        await self._run(interaction, action)

    @app_commands.command(name="auditlog", description="Recent economy transactions (Admin only)")
    async def auditlog(self, interaction: discord.Interaction, member: discord.Member = None):
        async def action():
            if not is_admin(interaction):
                return ADMIN_ONLY_MSG
            query = {"guild_id": str(interaction.guild.id)}
            if member:
                query["user_id"] = str(member.id)
            docs = await self._coll("audit_log").find(query).sort("ts", -1).limit(15).to_list(length=15)
            lines = []
            for d in docs:
                ts = d["ts"].replace(tzinfo=d["ts"].tzinfo or timezone.utc)
                lines.append(f"<t:{int(ts.timestamp())}:R> `{d['type']}` <@{d['user_id']}> `{d['amount']:+,}`")
            return simple_embed("🧾 Audit Log", "\n".join(lines) or "No entries yet.")
        await self._run(interaction, action, ephemeral=True)

    # ==========================================
    # HELPER SERVICE (optional, never required)
    # ==========================================

    async def _open_helper(self):
        self._helper_url = os.getenv("HELPER_SERVICE_URL", "").rstrip("/")
        key = os.getenv("HELPER_API_KEY", "")
        self._session, self._helper_down_until = None, 0.0
        if self._helper_url and key and aiohttp:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=4), headers={"X-API-Key": key})

    async def _close_helper(self):
        session = getattr(self, "_session", None)
        if session and not session.closed:
            await session.close()

    async def _helper_request(self, method: str, path: str, **kwargs):
        """JSON on success, None otherwise. Skips the helper for 60s after a failure."""
        session = getattr(self, "_session", None)
        if session is None or time.monotonic() < self._helper_down_until:
            return None
        try:
            async with session.request(method, self._helper_url + path, **kwargs) as response:
                if response.status >= 400:
                    raise RuntimeError(f"HTTP {response.status}")
                if response.status == 204 or method == "POST":
                    return {}
                return await response.json()
        except Exception as error:
            self._helper_down_until = time.monotonic() + 60
            log.info("Helper service unavailable: %s", error)
            return None

    async def _helper_leaderboard(self, category: str, page: int):
        data = await self._helper_request("GET", "/leaderboard", params={"category": category, "page": page})
        if not data:
            return None
        try:  # validate everything before trusting it
            numbers = (DB_FIELD, "vault", "xp", "activity_count", "work_count")
            rows = [{"_id": str(int(r["_id"])), **{k: max(0, int(r.get(k, 0))) for k in numbers}}
                    for r in data["rows"][:LB_PAGE_SIZE]]
            return (rows, bool(data.get("has_next"))) if rows else None
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
            return None

    async def _mirror_audit(self, entry: dict):
        await self._helper_request("POST", "/audit", json={**entry, "ts": entry["ts"].isoformat()})

    # ==========================================
    # CO-OP BOSS RAIDS
    # ==========================================

    def _views_events(self):
        return [RaidView(self), DropView(self), TriviaView(self)]

    @staticmethod
    def _raid_embed(raid: dict, note: str = "") -> discord.Embed:
        hp, top = max(raid["hp"], 0), raid["max_hp"]
        embed = simple_embed(f"🐲 Raid Boss: {raid['name']}",
                             f"`{progress_bar(hp, top, 20)}`\n**{hp:,}/{top:,} HP**\n{note}", discord.Color.dark_red())
        best = sorted(raid.get("damage", {}).items(), key=lambda p: p[1], reverse=True)[:5]
        if best:
            embed.add_field(name="Top damage", value="\n".join(f"<@{u}> — {d:,}" for u, d in best), inline=False)
        embed.add_field(name="Reward pool", value=money(raid["reward"]))
        if raid["status"] == "active":
            embed.add_field(name="Escapes", value=f"<t:{raid['expires']}:R>")
        return embed

    raid_group = app_commands.Group(name="raid", description="Co-op boss raids")

    @raid_group.command(name="start", description="Summon a raid boss (Admin only)")
    @app_commands.describe(name="Boss name", hp="Boss HP (reward pool is 2x HP)")
    async def raid_start(self, interaction: discord.Interaction, name: app_commands.Range[str, 1, 60] = "Ember Wyrm",
                         hp: app_commands.Range[int, 100, 50_000] = 1000):
        if not is_admin(interaction):
            return await send_private(interaction, ADMIN_ONLY_MSG)
        if not await self._db_ready(interaction):
            return
        await interaction.response.defer()
        raids, gid = self._coll("raids"), str(interaction.guild.id)
        old = await raids.find_one({"_id": gid})
        if old and old["status"] != "done":
            return await send_private(interaction, "❌ A raid is already running or paying out.")
        raid = {"_id": gid, "raid_id": uuid.uuid4().hex, "name": name, "hp": hp, "max_hp": hp,
                "reward": hp * 2, "damage": {}, "last_hit": {}, "status": "active",
                "expires": int(time.time()) + RAID_DURATION}
        try:  # the status filter + unique _id stop two admins starting at once
            await raids.replace_one({"_id": gid, "status": "done"}, raid, upsert=True)
        except Exception:
            return await send_private(interaction, "❌ A raid is already running.")
        await interaction.followup.send(embed=self._raid_embed(raid), view=RaidView(self))

    async def _raid_attack(self, interaction: discord.Interaction):
        if not await self._db_ready(interaction):
            return
        raids, gid = self._coll("raids"), str(interaction.guild.id)
        uid, now = str(interaction.user.id), int(time.time())
        raid = await raids.find_one({"_id": gid})
        if not raid or raid["status"] != "active" or raid["expires"] <= now:
            return await send_private(interaction, "🏳️ This raid is over.")
        data = await self._get_or_create_profile(interaction.user.id)
        damage = random.randint(20, 60)
        damage += damage * 3 * self.pet_level(data) // 100
        # Marker first: it is what allows this player to be paid at the end.
        await self.profiles.update_one({"_id": uid}, {"$set": {f"holds.{raid['raid_id']}": 1}})
        before = await raids.find_one_and_update(
            {"_id": gid, "raid_id": raid["raid_id"], "status": "active", "hp": {"$gt": 0},
             "expires": {"$gt": now},
             "$or": [{f"last_hit.{uid}": {"$lte": now - RAID_HIT_COOLDOWN}},
                     {f"last_hit.{uid}": {"$exists": False}}]},
            {"$inc": {"hp": -damage, f"damage.{uid}": damage}, "$set": {f"last_hit.{uid}": now}},
            return_document=ReturnDocument.BEFORE)
        if before is None:
            return await send_private(interaction, f"⏳ One hit every {RAID_HIT_COOLDOWN}s.")
        damage = min(damage, before["hp"])
        await interaction.response.defer()
        await self._after_action(interaction)
        note = f"{interaction.user.mention} dealt **{damage}** damage!"
        current = await raids.find_one({"_id": gid})
        if current["hp"] <= 0:
            await self._finish_raid(current, won=True)
            current = await raids.find_one({"_id": gid})
            await interaction.edit_original_response(
                embed=self._raid_embed(current, "🎉 **Defeated!** Rewards were paid by damage share."), view=None)
        else:
            await interaction.edit_original_response(embed=self._raid_embed(current, note))

    async def _finish_raid(self, raid: dict, won: bool):
        raids = self._coll("raids")
        res = await raids.update_one(
            {"_id": raid["_id"], "raid_id": raid["raid_id"], "status": "active"},
            {"$set": {"status": "paying", "won": won}})
        if res.modified_count == 1:
            await self._pay_raid(await raids.find_one({"_id": raid["_id"]}))

    async def _pay_raid(self, raid: dict):
        """Idempotent: safe to repeat after a crash."""
        damage = raid.get("damage", {})
        total = sum(damage.values())
        pool = raid["reward"]
        if not raid.get("won"):  # escaped: half rate, scaled by HP actually removed
            pool = int(pool * min(total, raid["max_hp"]) / raid["max_hp"] * 0.5)
        payouts = {u: self._bundle(pool * d // total) for u, d in damage.items()} if total else {}
        escrow, eid = self._coll("escrow"), raid["raid_id"]
        await escrow.update_one({"_id": eid}, {"$setOnInsert": {
            "kind": "raid", "guild_id": raid["_id"], "status": "settling", "payouts": payouts,
            "stakes": {}, "created": int(time.time()), "expires": int(time.time())}}, upsert=True)
        doc = await escrow.find_one({"_id": eid})
        if doc["status"] == "settling":
            await self._escrow_pay(eid, doc["payouts"])
            for uid, bundle in doc["payouts"].items():
                self._audit("raid_reward", uid, bundle["v"], int(raid["_id"]), raid=raid["name"])
        await self._coll("raids").update_one(
            {"_id": raid["_id"], "raid_id": eid}, {"$set": {"status": "done"}})

    async def _sweep_raids(self):
        raids = self._coll("raids")
        for raid in await raids.find({"status": "paying"}).limit(10).to_list(length=10):
            await self._pay_raid(raid)
        query = {"status": "active", "$or": [{"expires": {"$lte": int(time.time())}}, {"hp": {"$lte": 0}}]}
        for raid in await raids.find(query).limit(10).to_list(length=10):
            await self._finish_raid(raid, won=raid["hp"] <= 0)

    # ==========================================
    # PVP DUELS
    # ==========================================

    @app_commands.command(name="duel", description="Challenge a member for a Vrelar stake")
    async def duel(self, interaction: discord.Interaction, member: discord.Member,
                   bet: app_commands.Range[int, 1, MAX_BET]):
        if member.bot or member.id == interaction.user.id:
            return await send_private(interaction, "❌ Challenge another human member.")
        if not await self._db_ready(interaction):
            return
        await interaction.response.defer()
        stake, uid = self._bundle(bet), interaction.user.id
        eid = await self._escrow_open("duel", interaction.guild.id, {uid: stake, member.id: stake}, ttl=300)
        if not await self._lock(uid, eid, stake):
            await self._escrow_close(eid)
            return await send_private(interaction, f"❌ You don't have enough {CURRENCY_NAME}.")
        view = DuelView(self, eid, interaction.user, member, bet)
        view.message = await interaction.followup.send(
            content=member.mention, view=view, wait=True,
            embed=simple_embed("⚔️ Duel Challenge",
                               f"{interaction.user.mention} challenges {member.mention} for {money(bet)} each.\n"
                               f"Accept within {DUEL_TIMEOUT}s. Highest roll takes the pot."))

    async def _resolve_duel(self, interaction, view):
        stake = self._bundle(view.bet)
        a, b = view.challenger.id, view.opponent.id
        if not await self._lock(b, view.eid, stake):
            return "poor", f"❌ You need {money(view.bet)} to accept."
        roll_a, roll_b = random.randint(1, 100), random.randint(1, 100)
        winner = None if roll_a == roll_b else (a if roll_a > roll_b else b)
        payouts = None
        if winner:
            payouts = {a: self._bundle(), b: self._bundle()}
            payouts[winner] = self._bundle(view.bet * 2)
        if not await self._escrow_close(view.eid, payouts):
            await self._release(b, view.eid, stake)  # duel was already closed
            return "closed", "This duel already expired. Stakes were refunded."
        await self._after_action(interaction)
        line = f"{view.challenger.mention} rolled **{roll_a}**, {view.opponent.mention} rolled **{roll_b}**.\n"
        if not winner:
            return "done", line + "🤝 Draw! Both stakes refunded."
        loser = b if winner == a else a
        self._audit("duel_win", winner, view.bet, interaction.guild.id, against=str(loser))
        self._audit("duel_loss", loser, -view.bet, interaction.guild.id, against=str(winner))
        return "done", line + f"🏆 <@{winner}> wins {money(view.bet * 2)}!"

    # ==========================================
    # TIMED DROPS + TRIVIA
    # ==========================================

    async def _spawn_drop(self, channel, reward: int = None, trivia: bool = False):
        reward = reward or random.randint(100, 300)
        expires = int(time.time()) + DROP_DURATION
        doc = {"reward": reward, "expires": expires, "claimed_by": None,
               "created": datetime.now(timezone.utc), "tried": []}
        if trivia:
            question, choices, answer = random.choice(TRIVIA)
            doc["answer"] = answer
            view = TriviaView(self, choices)
            text = f"**{question}**\n\nFirst correct answer wins {money(reward)}. One try each. Ends <t:{expires}:R>."
            title = "🧠 Dragon Trivia"
        else:
            view = DropView(self)
            text = f"First to claim gets {money(reward)}! Ends <t:{expires}:R>."
            title = "🎁 A Treasure Drop!"
        message = await channel.send(embed=simple_embed(title, text, discord.Color.gold()), view=view)
        await self._coll("drops").insert_one({"_id": str(message.id), **doc})

    async def _claim(self, interaction, extra_query: dict):
        """Exactly one caller can flip claimed_by from None."""
        doc = await self._coll("drops").find_one_and_update(
            {"_id": str(interaction.message.id), "claimed_by": None,
             "expires": {"$gt": int(time.time())}, **extra_query},
            {"$set": {"claimed_by": str(interaction.user.id)}},
            return_document=ReturnDocument.AFTER)
        if doc is None:
            return False
        await self._get_or_create_profile(interaction.user.id)
        await self._credit(interaction.user.id, doc["reward"])
        self._audit("drop", interaction.user.id, doc["reward"], interaction.guild.id)
        await interaction.response.edit_message(
            embed=simple_embed("🎉 Claimed!", f"{interaction.user.mention} won {money(doc['reward'])}!",
                               discord.Color.green()), view=None)
        await self._after_action(interaction)
        return True

    async def _drop_claim(self, interaction):
        if await self._db_ready(interaction) and not await self._claim(interaction, {}):
            await send_private(interaction, "💨 Already claimed or expired.")

    async def _trivia_answer(self, interaction, index: int):
        if not await self._db_ready(interaction):
            return
        uid = str(interaction.user.id)
        if await self._claim(interaction, {"answer": index, "tried": {"$ne": uid}}):
            return
        res = await self._coll("drops").update_one(
            {"_id": str(interaction.message.id), "claimed_by": None,
             "expires": {"$gt": int(time.time())}, "tried": {"$ne": uid}},
            {"$addToSet": {"tried": uid}})
        await send_private(interaction, "❌ Wrong answer!" if res.modified_count else
                           "⏳ You already tried, or this round is over.")

    async def _start_event(self, interaction, reward: int, trivia: bool):
        if not is_admin(interaction):
            return await send_private(interaction, ADMIN_ONLY_MSG)
        if not await self._db_ready(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        try:
            await self._spawn_drop(interaction.channel, reward, trivia)
        except discord.HTTPException:
            return await interaction.followup.send("❌ I can't post in this channel.")
        await interaction.followup.send("✅ Event started.")

    @app_commands.command(name="drop", description="Start a first-click treasure drop (Admin only)")
    async def drop(self, interaction: discord.Interaction, reward: app_commands.Range[int, 1, 10_000] = 200):
        await self._start_event(interaction, reward, False)

    @app_commands.command(name="trivia", description="Start a trivia round (Admin only)")
    async def trivia(self, interaction: discord.Interaction, reward: app_commands.Range[int, 1, 10_000] = 150):
        await self._start_event(interaction, reward, True)

    @app_commands.command(name="autodrop", description="Schedule automatic drops; 0 hours turns it off (Admin only)")
    async def autodrop(self, interaction: discord.Interaction, channel: discord.TextChannel,
                       every_hours: app_commands.Range[int, 0, 168]):
        if not is_admin(interaction):
            return await send_private(interaction, ADMIN_ONLY_MSG)
        setting = {"channel_id": str(channel.id), "every": every_hours * 3600,
                   "next": int(time.time()) + every_hours * 3600}
        if not await self._set_config(interaction.guild.id, {"$set": {"autodrop": setting}}):
            return await send_private(interaction, "❌ Settings storage is unavailable.")
        await send_private(interaction, "✅ Auto drops disabled." if not every_hours else
                           f"✅ A drop or trivia round will appear in {channel.mention} every {every_hours}h "
                           "(only while people are chatting).")

    async def _sweep_autodrops(self):
        configs = getattr(self.bot, "guild_configs", None)
        if configs is None:
            return
        now = int(time.time())
        for guild in self.bot.guilds:
            setting = (await self._get_guild_config(guild.id)).get("autodrop") or {}
            if not setting.get("every") or setting.get("next", 0) > now or not self.last_chat.get(guild.id):
                continue
            channel = guild.get_channel(int(setting["channel_id"]))
            if channel is None:
                continue
            res = await configs.update_one(
                {"_id": str(guild.id), "autodrop.next": setting["next"]},
                {"$set": {"autodrop.next": now + setting["every"]}})
            self.config_cache.pop(guild.id)
            if res.modified_count == 1:
                try:
                    await self._spawn_drop(channel, trivia=random.random() < 0.5)
                except discord.HTTPException:
                    log.warning("Auto drop could not be posted", exc_info=True)

    # ==========================================
    # DRAGON PETS
    # ==========================================

    pet_group = app_commands.Group(name="pet", description="Raise your own dragon")

    def _pet_embed(self, data: dict) -> discord.Embed:
        pet, level = data["pet"], self.pet_level(data)
        into = pet.get("xp", 0) % 100 if level < 10 else 100
        ready = (pet.get("last_fed", 0) or 0) + PET_FEED_COOLDOWN
        food = f"<t:{ready}:R>" if ready > time.time() else "Now"
        return simple_embed(
            f"🐉 {pet['name']} — Level {level}",
            f"`{progress_bar(into, 100)}` {into}/100 XP\n"
            f"💼 Work bonus: **+{level * 2}%**\n⚔️ Raid damage: **+{level * 3}%**\n🍖 Next feed: {food}",
            discord.Color.purple())

    @pet_group.command(name="adopt", description=f"Adopt a dragon for {PET_PRICE} Vrelars")
    async def pet_adopt(self, interaction: discord.Interaction, name: app_commands.Range[str, 1, 24]):
        async def action():
            uid = str(interaction.user.id)
            await self._get_or_create_profile(interaction.user.id)
            clean = discord.utils.escape_mentions(discord.utils.escape_markdown(name.strip())) or "Ember"
            res = await self.profiles.update_one(
                {"_id": uid, "pet": {"$exists": False}, DB_FIELD: {"$gte": PET_PRICE}},
                {"$inc": {DB_FIELD: -PET_PRICE}, "$set": {"pet": {"name": clean, "xp": 0, "last_fed": 0}}})
            if res.modified_count != 1:
                return f"❌ You need {money(PET_PRICE)} and can only own one dragon."
            self._audit("pet_adopt", uid, -PET_PRICE, interaction.guild.id)
            return self._pet_embed(await self._get_or_create_profile(interaction.user.id))
        await self._run(interaction, action)

    @pet_group.command(name="view", description="Check on your dragon")
    async def pet_view(self, interaction: discord.Interaction):
        async def action():
            data = await self._get_or_create_profile(interaction.user.id)
            return self._pet_embed(data) if data.get("pet") else "🥚 No dragon yet. Try `/pet adopt`."
        await self._run(interaction, action)

    @pet_group.command(name="feed", description=f"Feed your dragon ({PET_FEED_PRICE} Vrelars, every 4h)")
    async def pet_feed(self, interaction: discord.Interaction):
        async def action():
            uid, now = str(interaction.user.id), int(time.time())
            await self._get_or_create_profile(interaction.user.id)
            res = await self.profiles.update_one(
                {"_id": uid, "pet.last_fed": {"$lte": now - PET_FEED_COOLDOWN},
                 DB_FIELD: {"$gte": PET_FEED_PRICE}},
                {"$inc": {DB_FIELD: -PET_FEED_PRICE, "pet.xp": PET_FEED_XP}, "$set": {"pet.last_fed": now}})
            if res.modified_count != 1:
                return f"❌ You need a dragon, {money(PET_FEED_PRICE)}, and 4 hours since its last meal."
            self._audit("pet_feed", uid, -PET_FEED_PRICE, interaction.guild.id)
            await self._after_action(interaction)
            return self._pet_embed(await self._get_or_create_profile(interaction.user.id))
        await self._run(interaction, action)


async def setup(bot):
    await bot.add_cog(EconomyCog(bot))
