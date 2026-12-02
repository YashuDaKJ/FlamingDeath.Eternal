import ast
import logging
import operator
import random
import time
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands
from discord.ui import View, Select, Button
from pymongo import UpdateOne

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


# ==========================================
# 1. INTERACTIVE ORACLE DASHBOARD (UI VIEWS)
# ==========================================

class DynamicCategoryButtons(View):
    def __init__(self, category: str):
        super().__init__(timeout=180)
        self.category = category
        self._build_buttons()

    def _build_buttons(self):
        P, S, G, D = (discord.ButtonStyle.primary, discord.ButtonStyle.secondary,
                      discord.ButtonStyle.success, discord.ButtonStyle.danger)

        layouts = {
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
        for label, style, custom_id, emoji in layouts.get(self.category, []):
            self.add_item(Button(label=label, style=style, custom_id=custom_id, emoji=emoji))


class OracleSelect(Select):
    CATEGORY_TEXT = {
        "Treasury & Economy": f"Select an action below to manage your {CURRENCY_NAME} hoard, claim rewards, complete missions, or trade.",
        "Lair Mini-Games": f"Choose a mini-game to risk your {CURRENCY_NAME} and win big rewards!",
        "XP & Rank System": "Track your standing within the Eternal faction.",
        "Roles Management": "Manage your wings and specialized faction roles.",
        "Utility & Info": "Access essential server information and member stats.",
        "Flamy AI & Fun": "Interact with Flamy's AI engine for answers and entertainment.",
        "Admin Tools": f"Powerful {CURRENCY_NAME} controls for the high keepers. (Commands are permission-checked.)",
    }

    def __init__(self):
        options = [
            discord.SelectOption(label="Treasury & Economy", emoji="💰", description=f"{CURRENCY_NAME}, Vault, Market & Daily Loot"),
            discord.SelectOption(label="Lair Mini-Games", emoji="🎲", description="Slots, Cards, Roll & Trivia"),
            discord.SelectOption(label="XP & Rank System", emoji="📈", description="Rank, Leaderboards & XP Settings"),
            discord.SelectOption(label="Roles Management", emoji="🛡️", description="Assign & Claim Faction Roles"),
            discord.SelectOption(label="Utility & Info", emoji="⚙️", description="Server Stats, Ping & Profile"),
            discord.SelectOption(label="Flamy AI & Fun", emoji="🔥", description="Ask Gemini AI, Roasts & Fun Tools"),
            discord.SelectOption(label="Admin Tools", emoji="🛠️", description=f"Give-all, balance adjust & shop roles"),
        ]
        super().__init__(placeholder="Choose a category to open controls...", min_values=1, max_values=1, options=options)

    async def callback(self, interaction: discord.Interaction):
        category = self.values[0]
        embed = discord.Embed(
            title=f"🔥 Flamy Control Panel | {category}",
            description=self.CATEGORY_TEXT.get(category, ""),
            color=discord.Color.dark_theme(),
        )
        await interaction.response.edit_message(embed=embed, view=DynamicCategoryButtons(category))


class OracleDashboardView(View):
    def __init__(self):
        super().__init__(timeout=180)
        self.add_item(OracleSelect())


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


class SelfRoleView(View):
    def __init__(self, roles: list):
        super().__init__(timeout=180)
        self.add_item(SelfRoleSelect(roles))


# ==========================================
# 2. MAIN ECONOMY & ORACLE COG
# ==========================================

class EconomyCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.xp_cooldowns = {}

    # ---------- infrastructure ----------

    @property
    def profiles(self):
        return getattr(self.bot, "profiles", None)

    async def _db_ready(self, interaction: discord.Interaction) -> bool:
        if self.profiles is not None:
            return True
        msg = f"❌ The {CURRENCY_NAME} vaults are sealed — the database is unavailable right now. Try again soon!"
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)
        return False

    async def _get_or_create_profile(self, user_id: int) -> dict:
        default_profile = {
            "_id": str(user_id),
            DB_FIELD: 0,
            "vault": 0,
            "xp": 0,
            "inventory": [],
            "last_work": 0,
            "last_daily": 0,
            "last_crime": 0,
            "last_fish": 0,
            "last_vault_bonus": 0,
            "xpboost_until": 0,
            "daily_streak": 0,
        }
        if self.profiles is None:
            return default_profile
        profile = await self.profiles.find_one({"_id": str(user_id)})
        if profile:
            return profile
        try:
            await self.profiles.insert_one(dict(default_profile))
        except Exception:
            # Concurrent insert: another task created it first.
            profile = await self.profiles.find_one({"_id": str(user_id)})
            if profile:
                return profile
        return default_profile

    async def _get_guild_config(self, guild_id: int) -> dict:
        default_config = {
            "_id": str(guild_id),
            "xp_min": 5,
            "xp_max": 15,
            "xp_cooldown": 60,
            "rank_roles": {},
            "self_roles": [],
            "event_roles": {},
            "shop_roles": {},
        }
        configs = getattr(self.bot, "guild_configs", None)
        if configs is None:
            return default_config
        config = await configs.find_one({"_id": str(guild_id)})
        if not config:
            try:
                await configs.insert_one(dict(default_config))
            except Exception:
                pass
            return default_config
        return config

    async def _add_balance(self, user_id: int, amount: int, extra_set: dict = None):
        if self.profiles is None:
            return
        update = {"$inc": {DB_FIELD: amount}}
        if extra_set:
            update["$set"] = extra_set
        await self.profiles.update_one({"_id": str(user_id)}, update, upsert=True)

    async def _try_debit(self, user_id: int, amount: int) -> bool:
        """Atomically remove `amount` only if the wallet can cover it."""
        if self.profiles is None:
            return False
        res = await self.profiles.update_one(
            {"_id": str(user_id), DB_FIELD: {"$gte": amount}},
            {"$inc": {DB_FIELD: -amount}},
        )
        return res.modified_count == 1

    @staticmethod
    def _today() -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")

    @staticmethod
    def calculate_level(xp: int) -> int:
        return int(xp // 500)

    @staticmethod
    def xp_for_level(level: int) -> int:
        return (level + 1) * 500

    async def cog_app_command_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        if isinstance(error, app_commands.MissingPermissions):
            msg = "🔥 *Growls...* You lack the permissions to command me like that!"
        else:
            log.error("Unhandled economy command error", exc_info=error)
            msg = "🔥 *Grrr...* Something went wrong inside the lair. Please try again."
        try:
            if interaction.response.is_done():
                await interaction.followup.send(msg, ephemeral=True)
            else:
                await interaction.response.send_message(msg, ephemeral=True)
        except discord.HTTPException:
            pass

    # ---------- dashboard ----------

    @app_commands.command(name="flamy-oracle", description="Open the main interactive UI control dashboard")
    async def flamy_oracle(self, interaction: discord.Interaction):
        embed = discord.Embed(
            title="🐉 Eternal Faction Control Dashboard",
            description="Select a category from the drop-down menu below to access Flamy's features seamlessly.",
            color=discord.Color.blue(),
        )
        embed.set_footer(text=f"Currency: {CURRENCY_NAME}")
        await interaction.response.send_message(embed=embed, view=OracleDashboardView())

    @commands.Cog.listener()
    async def on_interaction(self, interaction: discord.Interaction):
        if interaction.type != discord.InteractionType.component:
            return
        message = BUTTON_ROUTES.get((interaction.data or {}).get("custom_id"))
        if message and not interaction.response.is_done():
            await interaction.response.send_message(message, ephemeral=True)

    # ---------- daily quest plumbing ----------

    async def _quest_progress(self, user_id: int, quest_type: str, amount: int = 1):
        """Bump today's quest progress if (and only if) it matches `quest_type`."""
        if self.profiles is None:
            return
        try:
            await self.profiles.update_one(
                {"_id": str(user_id), "quest.date": self._today(),
                 "quest.type": quest_type, "quest.claimed": False},
                {"$inc": {"quest.progress": amount}},
            )
        except Exception:
            log.exception("Quest progress update failed")

    async def _ensure_quest(self, user_id: int):
        profile = await self._get_or_create_profile(user_id)
        quest = profile.get("quest")
        if isinstance(quest, dict) and quest.get("date") == self._today():
            return quest
        template = random.choice(QUEST_POOL)
        quest = {
            "date": self._today(),
            "type": template["type"],
            "title": template["title"],
            "desc": template["desc"].format(goal=template["goal"]),
            "goal": template["goal"],
            "reward": template["reward"],
            "progress": 0,
            "claimed": False,
        }
        await self.profiles.update_one({"_id": str(user_id)}, {"$set": {"quest": quest}}, upsert=True)
        return quest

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
        await interaction.response.defer()
        if not await self._db_ready(interaction):
            return
        quest = await self._ensure_quest(interaction.user.id)
        await interaction.followup.send(embed=self._quest_embed(quest))

    @quest_group.command(name="claim", description="Claim the reward for a completed daily mission")
    async def quest_claim(self, interaction: discord.Interaction):
        await interaction.response.defer()
        if not await self._db_ready(interaction):
            return
        user_id = interaction.user.id
        quest = await self._ensure_quest(user_id)

        if quest.get("claimed"):
            await interaction.followup.send("✅ You've already claimed today's mission reward. A fresh one arrives at midnight UTC!")
            return
        if int(quest.get("progress", 0)) < int(quest.get("goal", 1)):
            await interaction.followup.send(embed=self._quest_embed(quest))
            return

        res = await self.profiles.update_one(
            {"_id": str(user_id), "quest.date": quest["date"], "quest.claimed": False,
             "quest.progress": {"$gte": quest["goal"]}},
            {"$set": {"quest.claimed": True}, "$inc": {DB_FIELD: quest["reward"]}},
        )
        if res.modified_count != 1:
            await interaction.followup.send("⚠️ That reward was already claimed.")
            return

        embed = discord.Embed(
            title="🎉 Mission Complete!",
            description=f"Flamy beams with pride! You earned {money(quest['reward'])} for **{quest['title']}**.",
            color=discord.Color.green(),
        )
        await interaction.followup.send(embed=embed)

    # ---------- profile / daily / work / crime ----------

    @app_commands.command(name="profile", description="Check your Eternal faction member card")
    @app_commands.describe(member="The member whose card you want to see (defaults to yourself)")
    async def profile(self, interaction: discord.Interaction, member: discord.Member = None):
        await interaction.response.defer()
        user = member or interaction.user
        joined_at = user.joined_at.strftime("%Y-%m-%d") if user.joined_at else "Unknown"
        profile = await self._get_or_create_profile(user.id)
        level = self.calculate_level(profile.get("xp", 0))

        embed = discord.Embed(title=f"⚔️ Eternal Member Profile: {user.name}", color=discord.Color.blue())
        embed.set_thumbnail(url=user.display_avatar.url)
        embed.add_field(name=f"Dragon {CURRENCY_NAME}", value=plain_money(profile.get(DB_FIELD, 0)), inline=True)
        embed.add_field(name="Vault Savings", value=f"🏦 {plain_money(profile.get('vault', 0))}", inline=True)
        embed.add_field(name="Daily Streak", value=f"🔥 `{profile.get('daily_streak', 0)}` Days", inline=True)
        embed.add_field(name="Faction Level", value=f"📈 Level `{level}`", inline=True)
        embed.add_field(name="Total XP", value=f"⭐ `{profile.get('xp', 0)}` XP", inline=True)

        boost_until = int(profile.get("xpboost_until", 0) or 0)
        if boost_until > time.time():
            embed.add_field(name="XP Boost", value=f"⚡ Active, ends <t:{boost_until}:R>", inline=True)
        embed.add_field(name="Arrival Date", value=f"📅 {joined_at}", inline=False)
        await interaction.followup.send(embed=embed)

    @app_commands.command(name="daily", description=f"Claim your daily faction rations and Vrelars!")
    async def daily(self, interaction: discord.Interaction):
        await interaction.response.defer()
        if not await self._db_ready(interaction):
            return
        user_id = interaction.user.id
        current_time = int(time.time())
        profile = await self._get_or_create_profile(user_id)

        last_daily = profile.get("last_daily", 0)
        time_since_last = current_time - last_daily

        if time_since_last < 86400 and last_daily != 0:
            remaining = int((86400 - time_since_last) // 3600)
            remaining_mins = int(((86400 - time_since_last) % 3600) // 60)
            await interaction.followup.send(f"⏳ You have already claimed your daily rations! Come back in `{remaining}h {remaining_mins}m`.")
            return

        streak = profile.get("daily_streak", 0) if time_since_last <= 172800 else 0
        streak += 1
        base = 100
        streak_bonus = min(streak * 15, 300)
        milestone_bonus = STREAK_MILESTONE_BONUS if streak % STREAK_MILESTONE_EVERY == 0 else 0
        total_reward = base + streak_bonus + milestone_bonus

        await self._add_balance(user_id, total_reward, {"last_daily": current_time, "daily_streak": streak})

        days_to_milestone = STREAK_MILESTONE_EVERY - (streak % STREAK_MILESTONE_EVERY)
        lines = [
            f"You received {money(total_reward)}!",
            f"• Base rations: `{base}`",
            f"• Streak bonus: `+{streak_bonus}`",
        ]
        if milestone_bonus:
            lines.append(f"• 🎊 **{STREAK_MILESTONE_EVERY}-day milestone bonus: `+{milestone_bonus}`**")
        lines.append(f"\nCurrent Streak: 🔥 `{streak}` Days")
        if not milestone_bonus:
            lines.append(f"Next milestone bonus in `{days_to_milestone}` day(s)!")

        embed = discord.Embed(title="🎁 Daily Faction Rations Claimed!", description="\n".join(lines), color=discord.Color.green())
        await interaction.followup.send(embed=embed)

    @app_commands.command(name="work", description=f"Complete a quick task for the Eternal faction to earn Vrelars.")
    async def work(self, interaction: discord.Interaction):
        await interaction.response.defer()
        if not await self._db_ready(interaction):
            return
        user_id = interaction.user.id
        current_time = int(time.time())
        profile = await self._get_or_create_profile(user_id)

        elapsed = current_time - profile.get("last_work", 0)
        if elapsed < 600:
            remaining_mins = max(1, int((600 - elapsed) // 60))
            await interaction.followup.send(f"🛡️ You are resting. Wait `{remaining_mins} minutes`.")
            return

        reward = random.randint(25, 65)
        await self._add_balance(user_id, reward, {"last_work": current_time})
        await self._quest_progress(user_id, "work")

        jobs = [
            f"🧱 You helped construct a massive new wing of the base. Earned {money(reward)}.",
            f"🐲 You polished the scales of the Dragon statue. Earned {money(reward)}.",
            f"⛏️ You spent the shift strip-mining in the caves. Earned {money(reward)}.",
        ]
        await interaction.followup.send(random.choice(jobs))

    @app_commands.command(name="crime", description=f"Commit a risky crime for a massive {CURRENCY_NAME} payout.")
    async def crime(self, interaction: discord.Interaction):
        await interaction.response.defer()
        if not await self._db_ready(interaction):
            return
        user_id = interaction.user.id
        current_time = int(time.time())
        profile = await self._get_or_create_profile(user_id)

        if current_time - profile.get("last_crime", 0) < 2700:
            await interaction.followup.send("🚓 The heat is too high. Try again later.")
            return

        if random.random() < 0.45:
            reward = random.randint(150, 400)
            await self._add_balance(user_id, reward, {"last_crime": current_time})
            await interaction.followup.send(f"💰 **Crime Pays!** Stole {money(reward)}!")
        else:
            fine = min(random.randint(100, 250), max(profile.get(DB_FIELD, 0), 0))
            await self._add_balance(user_id, -fine, {"last_crime": current_time})
            if fine == 0:
                await interaction.followup.send("🚨 **Caught!** But your pockets were empty, so Flamy let you off with a glare.")
            else:
                await interaction.followup.send(f"🚨 **Caught!** You were fined {money(fine)}.")

    # ---------- gifting & admin economy ----------

    @app_commands.command(name="give", description=f"Gift some of your Vrelars to another member")
    @app_commands.describe(member="Who receives the Vrelars", amount="How many Vrelars to send")
    async def give(self, interaction: discord.Interaction, member: discord.Member, amount: int):
        if member.bot:
            await interaction.response.send_message("🤖 Bots can't spend Vrelars — Flamy keeps those for himself anyway.", ephemeral=True)
            return
        if member.id == interaction.user.id:
            await interaction.response.send_message("🐉 You can't gift Vrelars to yourself, clever dragon!", ephemeral=True)
            return
        if amount <= 0:
            await interaction.response.send_message(f"❌ Send at least 1 {CURRENCY_SINGULAR}.", ephemeral=True)
            return
        if not await self._db_ready(interaction):
            return

        await interaction.response.defer()
        sender_id = interaction.user.id
        profile = await self._get_or_create_profile(sender_id)
        if profile.get(DB_FIELD, 0) < amount:
            await interaction.followup.send(
                f"❌ You only have {money(profile.get(DB_FIELD, 0))} in your wallet — not enough to send {money(amount)}.",
                ephemeral=True,
            )
            return

        await self._get_or_create_profile(member.id)
        if not await self._try_debit(sender_id, amount):
            await interaction.followup.send("❌ Your wallet changed while sending — please try again.", ephemeral=True)
            return
        try:
            await self._add_balance(member.id, amount)
        except Exception:
            await self._add_balance(sender_id, amount)  # refund
            log.exception("Give transfer failed; sender refunded")
            await interaction.followup.send("❌ The transfer failed and you were refunded. Try again shortly.", ephemeral=True)
            return

        embed = discord.Embed(
            title="🤝 Vrelars Gifted!",
            description=f"{interaction.user.mention} sent {money(amount)} to {member.mention}!\n\n*{random.choice(GIVE_LINES)}*",
            color=discord.Color.green(),
        )
        await interaction.followup.send(embed=embed)

    @app_commands.command(name="giveall", description="Grant Vrelars to every member of the server (Admin only)")
    @app_commands.describe(amount=f"Vrelars each member receives (max {MAX_ADMIN_GRANT:,})")
    async def giveall(self, interaction: discord.Interaction, amount: int):
        if not is_admin(interaction):
            await interaction.response.send_message("🔥 *Growls...* Only the high keepers can shower the faction with Vrelars!", ephemeral=True)
            return
        if interaction.guild is None:
            await interaction.response.send_message("❌ This command only works inside a server.", ephemeral=True)
            return
        if not 1 <= amount <= MAX_ADMIN_GRANT:
            await interaction.response.send_message(f"❌ Amount must be between 1 and {MAX_ADMIN_GRANT:,}.", ephemeral=True)
            return
        if not await self._db_ready(interaction):
            return

        await interaction.response.defer()
        guild = interaction.guild
        if not guild.chunked:
            try:
                await guild.chunk()
            except Exception:
                pass
        members = [m for m in guild.members if not m.bot]
        if not members:
            await interaction.followup.send("❌ I couldn't load the member list (is the Members intent enabled?).", ephemeral=True)
            return

        granted = 0
        try:
            for start in range(0, len(members), 500):
                chunk = members[start:start + 500]
                ops = [UpdateOne({"_id": str(m.id)}, {"$inc": {DB_FIELD: amount}}, upsert=True) for m in chunk]
                await self.profiles.bulk_write(ops, ordered=False)
                granted += len(chunk)
        except Exception:
            log.exception("giveall failed mid-way")
            await interaction.followup.send(
                f"⚠️ The database failed after granting **{granted:,}** of **{len(members):,}** members. "
                f"Do not re-run blindly — those first members already received {money(amount)}.",
                ephemeral=True,
            )
            return

        embed = discord.Embed(
            title="🎉 A Rain of Vrelars!",
            description=(f"Flamy beats his wings and showers **{granted:,}** members with {money(amount)} each!\n"
                         f"*Total distributed:* {money(amount * granted)}"),
            color=discord.Color.gold(),
        )
        embed.set_footer(text=f"Granted by {interaction.user.display_name}")
        await interaction.followup.send(embed=embed)

    @app_commands.command(name="adjustbalance", description="Add, remove or set a member's Vrelars wallet (Admin only)")
    @app_commands.describe(member="The member to adjust", action="What to do", amount="Amount of Vrelars")
    @app_commands.choices(action=[
        app_commands.Choice(name="Add", value="add"),
        app_commands.Choice(name="Remove", value="remove"),
        app_commands.Choice(name="Set", value="set"),
    ])
    async def adjustbalance(self, interaction: discord.Interaction, member: discord.Member,
                            action: app_commands.Choice[str], amount: int):
        if not is_admin(interaction):
            await interaction.response.send_message("🔥 *Growls...* Only the high keepers can touch the hoard!", ephemeral=True)
            return
        if member.bot:
            await interaction.response.send_message("🤖 Bots don't carry wallets.", ephemeral=True)
            return
        minimum = 0 if action.value == "set" else 1
        if not minimum <= amount <= MAX_ADMIN_ADJUST:
            await interaction.response.send_message(f"❌ Amount must be between {minimum} and {MAX_ADMIN_ADJUST:,}.", ephemeral=True)
            return
        if not await self._db_ready(interaction):
            return

        await interaction.response.defer(ephemeral=True)
        profile = await self._get_or_create_profile(member.id)
        before = int(profile.get(DB_FIELD, 0))

        try:
            if action.value == "add":
                await self._add_balance(member.id, amount)
            elif action.value == "remove":
                removed = min(amount, max(before, 0))  # never go below zero
                await self._add_balance(member.id, -removed)
            else:
                await self.profiles.update_one({"_id": str(member.id)}, {"$set": {DB_FIELD: amount}}, upsert=True)
        except Exception:
            log.exception("adjustbalance failed")
            await interaction.followup.send("❌ The database rejected that change.", ephemeral=True)
            return

        after_doc = await self._get_or_create_profile(member.id)
        after = int(after_doc.get(DB_FIELD, 0))
        await interaction.followup.send(
            f"🛠️ **{action.name}** applied to {member.mention}: {plain_money(before)} → {plain_money(after)}",
            ephemeral=True,
        )

    # ---------- slots / leaderboard ----------

    async def _validate_bet(self, interaction: discord.Interaction, bet: int):
        """Return the profile if the bet is valid, otherwise reply and return None."""
        if bet <= 0:
            await interaction.followup.send(f"❌ Your bet must be at least 1 {CURRENCY_SINGULAR}.")
            return None
        if not await self._db_ready(interaction):
            return None
        profile = await self._get_or_create_profile(interaction.user.id)
        if profile.get(DB_FIELD, 0) < bet:
            await interaction.followup.send(f"❌ You don't have enough {CURRENCY_NAME} for that bet.")
            return None
        return profile

    @app_commands.command(name="slots", description="Play the Dragon Slot Machine!")
    async def slots(self, interaction: discord.Interaction):
        await interaction.response.defer()
        if not await self._db_ready(interaction):
            return
        user_id = interaction.user.id
        profile = await self._get_or_create_profile(user_id)

        if profile.get(DB_FIELD, 0) < 10:
            await interaction.followup.send(f"🔥 You need at least 10 {CURRENCY_NAME} to play.")
            return

        await self._add_balance(user_id, -10)
        items = ["🐉", "💎", "⚔️", "🔥", "🍉"]
        s1, s2, s3 = random.choice(items), random.choice(items), random.choice(items)
        embed = discord.Embed(title="🎰 Eternal DRAGON SLOTS 🎰", description=f"\n> **[ {s1} | {s2} | {s3} ]**\n", color=discord.Color.blue())

        if s1 == s2 == s3:
            await self._add_balance(user_id, 150)
            embed.add_field(name="🎉 JACKPOT!", value=f"Won 150 {CURRENCY_NAME}!")
        elif s1 == s2 or s2 == s3 or s1 == s3:
            await self._add_balance(user_id, 30)
            embed.add_field(name="✨ Small Win!", value=f"Won 30 {CURRENCY_NAME}!")
        else:
            embed.add_field(name="💀 No Match!", value=f"Lost 10 {CURRENCY_NAME}.")
        await self._quest_progress(user_id, "games")
        await interaction.followup.send(embed=embed)

    @app_commands.command(name="leaderboard", description=f"View the top Vrelar hoarders in Eternal!")
    async def leaderboard(self, interaction: discord.Interaction):
        await interaction.response.defer()
        if self.profiles is None:
            await interaction.followup.send("❌ Database connection is currently unavailable.", ephemeral=True)
            return

        try:
            cursor = self.profiles.find().sort(DB_FIELD, -1).limit(10)
            top_users = await cursor.to_list(length=10)
            embed = discord.Embed(title="🏆 Eternal Faction Leaderboard", color=discord.Color.gold())

            leaderboard_text = ""
            for index, user_data in enumerate(top_users, start=1):
                amount = user_data.get(DB_FIELD, 0)
                rank_str = ["🥇", "🥈", "🥉"][index - 1] if index <= 3 else f"`#{index}`"
                leaderboard_text += f"{rank_str} <@{user_data.get('_id')}> — {CURRENCY_EMOJI} **{amount:,}** {vrelar_word(amount)}\n"

            embed.description = leaderboard_text or f"📜 *No {CURRENCY_NAME} hoarders found in the faction database yet!*"
            await interaction.followup.send(embed=embed)
        except Exception:
            log.exception("Leaderboard failed")
            await interaction.followup.send("❌ *An error occurred while loading the ranks.*", ephemeral=True)

    # ==========================================
    # MARKET / SHOP SYSTEM
    # ==========================================

    @app_commands.command(name="shop", description="Browse items and perks available in the Eternal Market")
    async def shop(self, interaction: discord.Interaction):
        await interaction.response.defer()
        embed = discord.Embed(
            title="🛒 Eternal Faction Market",
            description=f"Use `/buy <item_id>` to purchase items using your Dragon {CURRENCY_NAME}!",
            color=discord.Color.gold(),
        )
        for index, (key, item) in enumerate(SHOP_CATALOG.items(), start=1):
            embed.add_field(
                name=f"{index}. {item['emoji']} {item['name']} (`{key}`)",
                value=f"Price: {money(item['price'])}\n*{item['desc']}*",
                inline=False,
            )
        await interaction.followup.send(embed=embed)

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
            return await guild.create_role(
                name=item["role_name"], colour=discord.Colour(item["color"]),
                reason="Flamy shop role auto-created",
            )
        except discord.HTTPException:
            return None

    @app_commands.command(name="buy", description="Purchase an item from the Eternal shop")
    @app_commands.describe(item_id="The ID of the item you want to buy (e.g., guard, aura, xpboost)")
    async def buy(self, interaction: discord.Interaction, item_id: str):
        await interaction.response.defer()
        if interaction.guild is None:
            await interaction.followup.send("❌ The market only opens inside the server.")
            return
        if not await self._db_ready(interaction):
            return

        key = item_id.lower().strip()
        item = SHOP_CATALOG.get(key)
        if item is None:
            await interaction.followup.send("❌ Item not found! Use `/shop` to view valid item IDs.")
            return

        user_id = interaction.user.id
        profile = await self._get_or_create_profile(user_id)
        wallet = profile.get(DB_FIELD, 0)
        if wallet < item["price"]:
            await interaction.followup.send(
                f"❌ You need {money(item['price'])} to buy `{item['name']}`, but you only have {plain_money(wallet)}."
            )
            return

        effect_text = ""
        if item["kind"] == "role":
            role = await self._resolve_shop_role(interaction.guild, key, item)
            if role is None:
                await interaction.followup.send(
                    "❌ I couldn't find or create that role. Ask an admin to link one with `/setshoprole`. You were not charged."
                )
                return
            if role in interaction.user.roles:
                await interaction.followup.send(f"🔥 You already wear **{role.name}**! You were not charged.")
                return
            try:
                await interaction.user.add_roles(role, reason=f"Purchased '{item['name']}' from Flamy shop")
            except discord.HTTPException:
                await interaction.followup.send(
                    "❌ I can't assign that role (it may sit above my highest role). You were not charged."
                )
                return
            if not await self._try_debit(user_id, item["price"]):
                try:
                    await interaction.user.remove_roles(role, reason="Shop purchase reverted: insufficient funds")
                except discord.HTTPException:
                    pass
                await interaction.followup.send("❌ Your wallet changed during checkout — purchase cancelled.")
                return
            effect_text = f"\nYou now wear the {role.mention} role!"
        else:  # xpboost
            if not await self._try_debit(user_id, item["price"]):
                await interaction.followup.send("❌ Your wallet changed during checkout — purchase cancelled.")
                return
            now = int(time.time())
            until = max(now, int(profile.get("xpboost_until", 0) or 0)) + XPBOOST_DURATION
            await self.profiles.update_one({"_id": str(user_id)}, {"$set": {"xpboost_until": until}}, upsert=True)
            effect_text = f"\n⚡ Double XP is active until <t:{until}:f> (<t:{until}:R>)!"

        await self.profiles.update_one({"_id": str(user_id)}, {"$push": {"inventory": item["name"]}}, upsert=True)

        embed = discord.Embed(
            title="🎉 Purchase Successful!",
            description=(f"You bought **{item['name']}** for {money(item['price'])}!{effect_text}\n"
                         f"Check your collection anytime with `/inventory`."),
            color=discord.Color.green(),
        )
        await interaction.followup.send(embed=embed)

    @app_commands.command(name="setshoprole", description="Link a shop item to a specific server role (Admin only)")
    @app_commands.describe(item="Which shop item", role="The role buyers receive")
    @app_commands.choices(item=[
        app_commands.Choice(name="Dragon Guard (guard)", value="guard"),
        app_commands.Choice(name="Flame Aura (aura)", value="aura"),
    ])
    @app_commands.checks.has_permissions(manage_roles=True)
    async def setshoprole(self, interaction: discord.Interaction, item: app_commands.Choice[str], role: discord.Role):
        configs = getattr(self.bot, "guild_configs", None)
        if configs is None:
            await interaction.response.send_message("❌ Shop role storage is currently unavailable.", ephemeral=True)
            return
        await configs.update_one(
            {"_id": str(interaction.guild.id)},
            {"$set": {f"shop_roles.{item.value}": str(role.id)}},
            upsert=True,
        )
        await interaction.response.send_message(f"✅ Buying `{item.value}` will now grant **{role.name}**.", ephemeral=True)

    @app_commands.command(name="inventory", description="View the items you have purchased from the Eternal Market")
    async def inventory(self, interaction: discord.Interaction):
        await interaction.response.defer()
        profile = await self._get_or_create_profile(interaction.user.id)
        items = profile.get("inventory", [])

        embed = discord.Embed(title=f"🎒 {interaction.user.name}'s Inventory", color=discord.Color.dark_gold())
        if not items:
            embed.description = "📦 *Your bag is empty. Visit `/shop` to purchase items!*"
        else:
            counts = {}
            for entry in items:
                counts[entry] = counts.get(entry, 0) + 1
            embed.description = "\n".join(f"• **{name}** x{qty}" for name, qty in counts.items())

        boost_until = int(profile.get("xpboost_until", 0) or 0)
        if boost_until > time.time():
            embed.add_field(name="⚡ Active Effects", value=f"Double XP ends <t:{boost_until}:R>", inline=False)
        await interaction.followup.send(embed=embed)

    # ==========================================
    # VAULT / SAVINGS SYSTEM
    # ==========================================

    vault_group = app_commands.Group(name="vault", description="Manage your Vrelars savings vault")

    @vault_group.command(name="balance", description="Check how many Vrelars you have saved in your vault")
    async def vault_balance(self, interaction: discord.Interaction):
        await interaction.response.defer()
        profile = await self._get_or_create_profile(interaction.user.id)
        embed = discord.Embed(
            title="🏦 Eternal Vault",
            description=f"Wallet: {CURRENCY_EMOJI} **{profile.get(DB_FIELD, 0):,}**\nVault: 🏦 **{profile.get('vault', 0):,}**",
            color=discord.Color.teal(),
        )
        embed.set_footer(text=f"Currency: {CURRENCY_NAME} • Try /vault bonus for daily interest")
        await interaction.followup.send(embed=embed)

    @vault_group.command(name="deposit", description="Move Vrelars from your wallet into your protected vault")
    @app_commands.describe(amount="Amount of Vrelars to deposit")
    async def vault_deposit(self, interaction: discord.Interaction, amount: int):
        await interaction.response.defer()
        if amount <= 0:
            await interaction.followup.send("❌ Enter an amount greater than 0.")
            return
        if not await self._db_ready(interaction):
            return

        user_id = interaction.user.id
        res = await self.profiles.update_one(
            {"_id": str(user_id), DB_FIELD: {"$gte": amount}},
            {"$inc": {DB_FIELD: -amount, "vault": amount}},
        )
        if res.modified_count != 1:
            await interaction.followup.send(f"❌ You don't have that many {CURRENCY_NAME} in your wallet.")
            return
        await interaction.followup.send(f"🏦 Deposited {money(amount)} into your vault.")

    @vault_group.command(name="withdraw", description="Move Vrelars from your vault back into your wallet")
    @app_commands.describe(amount="Amount of Vrelars to withdraw")
    async def vault_withdraw(self, interaction: discord.Interaction, amount: int):
        await interaction.response.defer()
        if amount <= 0:
            await interaction.followup.send("❌ Enter an amount greater than 0.")
            return
        if not await self._db_ready(interaction):
            return

        user_id = interaction.user.id
        res = await self.profiles.update_one(
            {"_id": str(user_id), "vault": {"$gte": amount}},
            {"$inc": {DB_FIELD: amount, "vault": -amount}},
        )
        if res.modified_count != 1:
            await interaction.followup.send(f"❌ You don't have that many {CURRENCY_NAME} stored in your vault.")
            return
        await interaction.followup.send(f"💳 Withdrew {money(amount)} from your vault.")

    @vault_group.command(name="bonus", description="Collect daily interest on your vault savings")
    async def vault_bonus(self, interaction: discord.Interaction):
        await interaction.response.defer()
        if not await self._db_ready(interaction):
            return
        user_id = interaction.user.id
        profile = await self._get_or_create_profile(user_id)
        vault = int(profile.get("vault", 0))
        now = int(time.time())
        last = int(profile.get("last_vault_bonus", 0) or 0)

        if vault < VAULT_BONUS_MIN_VAULT:
            await interaction.followup.send(
                f"🏦 Flamy only pays interest on vaults holding at least {money(VAULT_BONUS_MIN_VAULT)}. "
                f"Yours holds {plain_money(vault)} — use `/vault deposit`!"
            )
            return
        if last and now - last < VAULT_BONUS_COOLDOWN:
            remaining = VAULT_BONUS_COOLDOWN - (now - last)
            await interaction.followup.send(f"⏳ Your vault is still ripening! Come back in `{remaining // 3600}h {(remaining % 3600) // 60}m`.")
            return

        bonus = max(1, min(int(vault * VAULT_BONUS_RATE), VAULT_BONUS_CAP))
        await self.profiles.update_one(
            {"_id": str(user_id)},
            {"$inc": {"vault": bonus}, "$set": {"last_vault_bonus": now}},
            upsert=True,
        )
        embed = discord.Embed(
            title="🏦 Vault Interest Collected!",
            description=(f"Flamy guarded your hoard well and it grew by {money(bonus)}!\n"
                         f"New vault total: {plain_money(vault + bonus)}\n"
                         f"*Rate: {int(VAULT_BONUS_RATE * 100)}% daily, capped at {VAULT_BONUS_CAP:,}.*"),
            color=discord.Color.teal(),
        )
        await interaction.followup.send(embed=embed)

    # ==========================================
    # ADDITIONAL LAIR MINI-GAMES
    # ==========================================

    @app_commands.command(name="roll", description="Bet Vrelars and guess the number the dragon die will land on (1-6)")
    @app_commands.describe(bet="Amount of Vrelars to wager", guess="Your guess, from 1 to 6")
    async def roll(self, interaction: discord.Interaction, bet: int, guess: app_commands.Range[int, 1, 6]):
        await interaction.response.defer()
        if await self._validate_bet(interaction, bet) is None:
            return
        user_id = interaction.user.id

        result = random.randint(1, 6)
        dice_faces = ["⚀", "⚁", "⚂", "⚃", "⚄", "⚅"]
        embed = discord.Embed(title="🪙 Flame Roll", description=f"The die tumbles... {dice_faces[result - 1]} **{result}**!", color=discord.Color.orange())

        if guess == result:
            winnings = bet * 5
            await self._add_balance(user_id, winnings)
            embed.add_field(name="🎉 Perfect Guess!", value=f"You won {money(winnings)}!")
        else:
            await self._add_balance(user_id, -bet)
            embed.add_field(name="💀 Missed It!", value=f"You lost {money(bet)}.")
        await self._quest_progress(user_id, "games")
        await interaction.followup.send(embed=embed)

    @app_commands.command(name="cards", description="Draw a card against Flamy the dragon, highest card wins!")
    @app_commands.describe(bet="Amount of Vrelars to wager")
    async def cards(self, interaction: discord.Interaction, bet: int):
        await interaction.response.defer()
        if await self._validate_bet(interaction, bet) is None:
            return
        user_id = interaction.user.id

        face_names = {1: "A", 11: "J", 12: "Q", 13: "K"}
        player_card = random.randint(1, 13)
        dragon_card = random.randint(1, 13)
        player_label = face_names.get(player_card, str(player_card))
        dragon_label = face_names.get(dragon_card, str(dragon_card))

        embed = discord.Embed(title="🎴 Flame Cards", description=f"Your card: **{player_label}**\nFlamy's card: **{dragon_label}**", color=discord.Color.purple())

        if player_card == dragon_card:
            embed.add_field(name="🤝 Push!", value="It's a tie. Your bet has been returned.")
        elif player_card > dragon_card:
            winnings = bet * 2
            await self._add_balance(user_id, winnings)
            embed.add_field(name="🎉 You Win!", value=f"You won {money(winnings)}!")
        else:
            await self._add_balance(user_id, -bet)
            embed.add_field(name="💀 Flamy Wins!", value=f"You lost {money(bet)}.")
        await self._quest_progress(user_id, "games")
        await interaction.followup.send(embed=embed)

    @app_commands.command(name="fish", description="Cast your line into the River of Embers for a chance at rare rewards")
    async def fish(self, interaction: discord.Interaction):
        await interaction.response.defer()
        if not await self._db_ready(interaction):
            return
        user_id = interaction.user.id
        current_time = int(time.time())
        profile = await self._get_or_create_profile(user_id)

        elapsed = current_time - profile.get("last_fish", 0)
        if elapsed < 900:
            remaining_mins = max(1, int((900 - elapsed) // 60))
            await interaction.followup.send(f"🎣 Your line is still cast. Wait `{remaining_mins} minutes`.")
            return

        roll_value = random.random()
        if roll_value < 0.05:
            catch, reward = "🐉 Baby Dragon Eel (LEGENDARY)", random.randint(400, 700)
        elif roll_value < 0.20:
            catch, reward = "🐡 Ember Pufferfish (RARE)", random.randint(150, 300)
        elif roll_value < 0.55:
            catch, reward = "🐟 River Trout", random.randint(40, 100)
        elif roll_value < 0.85:
            catch, reward = "🥾 Old Boot", random.randint(5, 20)
        else:
            catch, reward = None, 0

        await self._add_balance(user_id, reward, {"last_fish": current_time})
        if catch is None:
            await interaction.followup.send("🎣 The line stayed still... nothing bit this time.")
        else:
            await interaction.followup.send(f"🎣 You reeled in a **{catch}**! Sold for {money(reward)}.")

    @app_commands.command(name="highlow", description="Bet Vrelars and guess if the next number will be higher or lower")
    @app_commands.describe(bet="Amount of Vrelars to wager", guess="Will the next number be higher or lower?")
    @app_commands.choices(guess=[
        app_commands.Choice(name="Higher", value="higher"),
        app_commands.Choice(name="Lower", value="lower"),
    ])
    async def highlow(self, interaction: discord.Interaction, bet: int, guess: app_commands.Choice[str]):
        await interaction.response.defer()
        if await self._validate_bet(interaction, bet) is None:
            return
        user_id = interaction.user.id

        start_num = random.randint(10, 90)
        next_num = random.randint(1, 100)
        while next_num == start_num:
            next_num = random.randint(1, 100)

        correct = (guess.value == "higher" and next_num > start_num) or (guess.value == "lower" and next_num < start_num)
        embed = discord.Embed(title="🎯 High-Low", description=f"Starting number: **{start_num}**\nNext number: **{next_num}**", color=discord.Color.blue())

        if correct:
            winnings = bet * 2
            await self._add_balance(user_id, winnings)
            embed.add_field(name="🎉 Correct!", value=f"You won {money(winnings)}!")
        else:
            await self._add_balance(user_id, -bet)
            embed.add_field(name="💀 Wrong!", value=f"You lost {money(bet)}.")
        await self._quest_progress(user_id, "games")
        await interaction.followup.send(embed=embed)

    # ==========================================
    # XP & RANK SYSTEM
    # ==========================================

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return

        config = await self._get_guild_config(message.guild.id)
        cooldown = config.get("xp_cooldown", 60)
        key = (message.guild.id, message.author.id)
        current_time = time.time()
        if current_time - self.xp_cooldowns.get(key, 0) < cooldown:
            return
        self.xp_cooldowns[key] = current_time

        profile = await self._get_or_create_profile(message.author.id)
        gained = random.randint(config.get("xp_min", 5), config.get("xp_max", 15))
        if int(profile.get("xpboost_until", 0) or 0) > current_time:
            gained *= 2  # Double XP Boost from the shop

        old_xp = profile.get("xp", 0)
        old_level = self.calculate_level(old_xp)
        new_level = self.calculate_level(old_xp + gained)

        if self.profiles is not None:
            await self.profiles.update_one({"_id": str(message.author.id)}, {"$inc": {"xp": gained}}, upsert=True)
            await self._quest_progress(message.author.id, "messages")

        if new_level > old_level:
            try:
                await message.channel.send(f"📈 {message.author.mention} climbed to **Level {new_level}**!")
            except discord.HTTPException:
                pass

            role_id = config.get("rank_roles", {}).get(str(new_level))
            if role_id:
                role = message.guild.get_role(int(role_id))
                if role:
                    try:
                        await message.author.add_roles(role, reason="Rank role reward")
                    except discord.HTTPException:
                        pass

    @app_commands.command(name="rank", description="View your current XP and faction level")
    async def rank(self, interaction: discord.Interaction):
        await interaction.response.defer()
        profile = await self._get_or_create_profile(interaction.user.id)
        xp = profile.get("xp", 0)
        level = self.calculate_level(xp)
        next_level_xp = self.xp_for_level(level)
        progress = xp - (level * 500)

        embed = discord.Embed(title=f"🎖️ {interaction.user.name}'s Rank", color=discord.Color.blurple())
        embed.add_field(name="Level", value=f"📈 `{level}`", inline=True)
        embed.add_field(name="Total XP", value=f"⭐ `{xp}`", inline=True)
        embed.add_field(name="Progress", value=f"`{progress}/500` to Level `{level + 1}` (needs `{next_level_xp}` total XP)", inline=False)
        if int(profile.get("xpboost_until", 0) or 0) > time.time():
            embed.add_field(name="⚡ Double XP", value=f"Active, ends <t:{int(profile['xpboost_until'])}:R>", inline=False)
        await interaction.followup.send(embed=embed)

    rankroles_group = app_commands.Group(name="rankroles", description="Configure roles automatically awarded at certain levels")

    @rankroles_group.command(name="set", description="Assign a role reward for reaching a specific level (Admin only)")
    @app_commands.describe(level="The level required", role="The role to award")
    @app_commands.checks.has_permissions(manage_roles=True)
    async def rankroles_set(self, interaction: discord.Interaction, level: int, role: discord.Role):
        configs = getattr(self.bot, "guild_configs", None)
        if configs is None:
            await interaction.response.send_message("❌ Rank role storage is currently unavailable.", ephemeral=True)
            return
        await configs.update_one({"_id": str(interaction.guild.id)}, {"$set": {f"rank_roles.{level}": str(role.id)}}, upsert=True)
        await interaction.response.send_message(f"✅ Members will now receive **{role.name}** upon reaching Level `{level}`.", ephemeral=True)

    @rankroles_group.command(name="list", description="View all configured rank role rewards")
    async def rankroles_list(self, interaction: discord.Interaction):
        await interaction.response.defer()
        config = await self._get_guild_config(interaction.guild.id)
        rank_roles = config.get("rank_roles", {})

        embed = discord.Embed(title="🏅 Rank Role Rewards", color=discord.Color.dark_teal())
        if not rank_roles:
            embed.description = "📜 *No rank roles have been configured yet.*"
        else:
            lines = []
            for level, role_id in sorted(rank_roles.items(), key=lambda pair: int(pair[0])):
                role = interaction.guild.get_role(int(role_id))
                lines.append(f"Level `{level}` → **{role.name if role else '*(deleted role)*'}**")
            embed.description = "\n".join(lines)
        await interaction.followup.send(embed=embed)

    @app_commands.command(name="xpsettings", description="Configure how much XP members earn per message (Admin only)")
    @app_commands.describe(xp_min="Minimum XP per message", xp_max="Maximum XP per message", cooldown_seconds="Seconds between XP gains per member")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def xpsettings(self, interaction: discord.Interaction, xp_min: int, xp_max: int, cooldown_seconds: int):
        if xp_min <= 0 or xp_max <= 0 or xp_min > xp_max or cooldown_seconds < 0:
            await interaction.response.send_message("❌ Please provide valid values (xp_min ≤ xp_max, both positive).", ephemeral=True)
            return

        configs = getattr(self.bot, "guild_configs", None)
        if configs is None:
            await interaction.response.send_message("❌ Settings storage is currently unavailable.", ephemeral=True)
            return

        await configs.update_one(
            {"_id": str(interaction.guild.id)},
            {"$set": {"xp_min": xp_min, "xp_max": xp_max, "xp_cooldown": cooldown_seconds}},
            upsert=True,
        )
        await interaction.response.send_message(
            f"⚙️ XP settings updated: **{xp_min}-{xp_max} XP** per message, **{cooldown_seconds}s** cooldown.",
            ephemeral=True,
        )

    # ==========================================
    # ROLES MANAGEMENT
    # ==========================================

    @app_commands.command(name="wings", description="Check the roles (wings) you currently hold in the faction")
    async def wings(self, interaction: discord.Interaction):
        await interaction.response.defer()
        member = interaction.user
        roles = [role.mention for role in reversed(member.roles) if role.name != "@everyone"]

        embed = discord.Embed(title=f"📜 {member.name}'s Wings", color=discord.Color.dark_purple())
        embed.description = ", ".join(roles) if roles else "*You currently hold no faction roles.*"
        await interaction.followup.send(embed=embed)

    @app_commands.command(name="roleselect", description="Configure or open the self-assignable role picker")
    async def roleselect(self, interaction: discord.Interaction):
        await interaction.response.defer()
        config = await self._get_guild_config(interaction.guild.id)
        roles = [interaction.guild.get_role(int(rid)) for rid in config.get("self_roles", [])]
        roles = [r for r in roles if r is not None]

        if not roles:
            await interaction.followup.send("🎖️ No self-assignable roles have been configured yet. Ask an admin to use `/addselfrole`.")
            return

        embed = discord.Embed(title="🎖️ Faction Role Picker", description="Select a role below to add or remove it.", color=discord.Color.blue())
        await interaction.followup.send(embed=embed, view=SelfRoleView(roles))

    @app_commands.command(name="addselfrole", description="Add a role to the self-assignable role picker (Admin only)")
    @app_commands.describe(role="The role to make self-assignable")
    @app_commands.checks.has_permissions(manage_roles=True)
    async def addselfrole(self, interaction: discord.Interaction, role: discord.Role):
        configs = getattr(self.bot, "guild_configs", None)
        if configs is None:
            await interaction.response.send_message("❌ Role storage is currently unavailable.", ephemeral=True)
            return
        await configs.update_one({"_id": str(interaction.guild.id)}, {"$addToSet": {"self_roles": str(role.id)}}, upsert=True)
        await interaction.response.send_message(f"✅ **{role.name}** is now available in `/roleselect`.", ephemeral=True)

    @app_commands.command(name="setclaimrole", description="Register a claimable event role and its secret code (Admin only)")
    @app_commands.describe(code="The word members must type to claim the role", role="The role to grant")
    @app_commands.checks.has_permissions(manage_roles=True)
    async def setclaimrole(self, interaction: discord.Interaction, code: str, role: discord.Role):
        configs = getattr(self.bot, "guild_configs", None)
        if configs is None:
            await interaction.response.send_message("❌ Role storage is currently unavailable.", ephemeral=True)
            return
        await configs.update_one(
            {"_id": str(interaction.guild.id)},
            {"$set": {f"event_roles.{code.lower().strip()}": str(role.id)}},
            upsert=True,
        )
        await interaction.response.send_message(f"✅ Members can now claim **{role.name}** using `/claimrole {code}`.", ephemeral=True)

    @app_commands.command(name="claimrole", description="Claim a limited-time event role using its code word")
    @app_commands.describe(code="The event code word")
    async def claimrole(self, interaction: discord.Interaction, code: str):
        await interaction.response.defer(ephemeral=True)
        config = await self._get_guild_config(interaction.guild.id)
        role_id = config.get("event_roles", {}).get(code.lower().strip())

        if not role_id:
            await interaction.followup.send("❌ That code doesn't match any active event role.")
            return

        role = interaction.guild.get_role(int(role_id))
        if role is None:
            await interaction.followup.send("❌ That event role no longer exists.")
            return

        if role in interaction.user.roles:
            await interaction.followup.send(f"🔥 You already hold **{role.name}**!")
            return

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
            if isinstance(node.op, ast.Pow) and abs(right) > 100:
                raise ValueError("Exponent too large.")
            return cls._ALLOWED_OPERATORS[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp) and type(node.op) in cls._ALLOWED_OPERATORS:
            return cls._ALLOWED_OPERATORS[type(node.op)](cls._safe_eval(node.operand))
        raise ValueError("Only basic arithmetic (+ - * / % **) is allowed.")

    @app_commands.command(name="calc", description="Evaluate a quick math expression")
    @app_commands.describe(expression="A math expression, e.g. (12 + 8) * 3 / 2")
    async def calc(self, interaction: discord.Interaction, expression: str):
        try:
            tree = ast.parse(expression, mode="eval")
            result = self._safe_eval(tree.body)
            embed = discord.Embed(title="🧮 Quick Calc", description=f"`{expression}` = **{result}**", color=discord.Color.blue())
            await interaction.response.send_message(embed=embed)
        except (ValueError, ZeroDivisionError, SyntaxError, TypeError, OverflowError):
            await interaction.response.send_message("❌ That doesn't look like a valid math expression. Try something like `(12 + 8) * 3 / 2`.", ephemeral=True)


async def setup(bot):
    await bot.add_cog(EconomyCog(bot))
