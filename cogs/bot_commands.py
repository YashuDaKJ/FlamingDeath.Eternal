import io
import re
import asyncio
import urllib.parse
from bs4 import BeautifulSoup

import discord
from discord.ext import commands
from discord import app_commands
import faction_data

SPECIAL_CHANNEL_ID = 1521899264265945109
ADMIN_IDS = [1477528681709830297]

HELP_TRIGGERS = {"!help", "flamy help", "help flamy", "?help"}

DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}

MAX_COPY_FILES = 10
MESSAGE_LINK = re.compile(
    r"<?https?://(?:(?:ptb|canary)\.)?discord(?:app)?\.com/channels/\d+/(\d+)/(\d+)/?>?")


def parse_message_ref(value: str):
    """Message link, 'channelID-messageID' or bare ID -> (channel_id or None, message_id), else None."""
    value = value.strip()
    match = MESSAGE_LINK.fullmatch(value) or re.fullmatch(r"(\d{17,20})-(\d{17,20})", value)
    if match:
        return int(match.group(1)), int(match.group(2))
    return (None, int(value)) if re.fullmatch(r"\d{17,20}", value) else None


def build_help_embeds() -> list[discord.Embed]:
    """Two help embeds so all commands stay safely under Discord's 6000-char limit."""
    embed1 = discord.Embed(
        title="🔥 FlamingDeath Command Center (1/2) 🔥",
        description=(
            "Welcome Eternal member! Here is the full list of operational commands.\n"
            "💎 Our currency is **Vrelars** (1 Vrelar, 2 Vrelars...)."
        ),
        color=discord.Color.teal()
    )

    embed1.add_field(
        name="🐉 General & Utility Commands",
        value=(
            "`/ping` - Check latency matrix.\n"
            "`/ask <question>` - Ask FlamingDeath anything.\n"
            "`/copy` - Echo or send text anonymously (Admin).\n"
            "`/remember <topic> <info>` - Save faction info to DB.\n"
            "`/recall <topic>` - Recall saved faction info.\n"
            "`/readweb <url>` - Summarize web page content.\n"
            f"💬 **Chat Mode:** Talk directly in <#{SPECIAL_CHANNEL_ID}> without pings!"
        ),
        inline=False
    )

    embed1.add_field(
        name="🎭 Action Commands — 40 as Slash Commands!",
        value=(
            "`hug` `punch` `pat` `slap` `highfive` `yeet` `shoot` `bored` `poke` `smug` "
            "`wave` `sleep` `feed` `tickle` `stare` `bonk` `kick` `angry` `baka` `bite` "
            "`bleh` `blowkiss` `blush` `carry` `clap` `confused` `cry` `cuddle` `dance` "
            "`facepalm` `handhold` `handshake` `happy` `kabedon` `kiss` `lappillow` "
            "`laugh` `lurk` `nod` `chappal` `pillow` `cookie` `popcorn` `gg` `nom`\n\n"
            "🔥 **2 Ways to Use:**\n"
            "1️⃣ **Slash Command:** `/kick @user`, `/hug @user`, etc.\n"
            "2️⃣ **Direct Text:** `flamy kick @user` or `FLAMY KICK @user`"
        ),
        inline=False
    )

    embed1.add_field(
        name="✨ More Actions — Text/Prefix Only",
        value=(
            "`nope` `nya` `peck` `pout` `run` `salute` `shake` `shocked` `shrug` `sip` "
            "`smile` `spin` `tableflip` `teehee` `think` `thumbsup` `wag` `wink` `yawn`\n\n"
            "Use these with: `flamy <action> @user` or `!flamy <action> @user`"
        ),
        inline=False
    )

    embed1.add_field(
        name="🎨 AI & Vision Commands",
        value=(
            "`/imagine <prompt>` - Generate AI images via Pollinations.ai!\n"
            "`/analyze <prompt> <attachment>` - Analyze images, videos, or audio."
        ),
        inline=False
    )

    embed1.add_field(
        name="💎 Vrelars Economy & Social",
        value=(
            "`/flamy-oracle` - Interactive Faction Dashboard.\n"
            "`/profile [member]` & `/rank` - Member card, Vrelars, streak, level & XP.\n"
            "`/daily` & `/work` - Daily rations (7-day streak milestones) & shifts.\n"
            "`/give <member> <amount>` - Gift Vrelars safely.\n"
            "`/trade <member>` - Two-way Vrelars & consumable trade (both confirm).\n"
            "`/pool contribute <amount>` & `/pool status` - Faction pool & top donors.\n"
            "`/quest view`, `/quest claim`, `/quest reroll` - Daily missions & reroll.\n"
            "`/leaderboard [category]` - Net worth, vault, XP & activity boards."
        ),
        inline=False
    )

    embed2 = discord.Embed(
        title="🔥 FlamingDeath Command Center (2/2) 🔥",
        color=discord.Color.teal()
    )

    embed2.add_field(
        name="🎲 Lair Mini-Games & Events",
        value=(
            "`/slots` - Dragon Slot Machine (10 Vrelars/spin).\n"
            "`/roll <bet> <1-6>`, `/cards <bet>`, `/highlow <bet> <higher/lower>`.\n"
            "`/fish` & `/crime` - River fishing & risky raids.\n"
            "`/duel <member> <bet>` - 1v1 roll duel with escrow stakes.\n"
            "`/raid start` (Admin) + Attack button - Co-op boss raid (2x HP pool).\n"
            "`/drop`, `/trivia`, `/autodrop` (Admin) - Timed drops & trivia."
        ),
        inline=False
    )

    embed2.add_field(
        name="🐉 Dragon Pets",
        value=(
            "`/pet adopt <name>` - Adopt a dragon (1,000 Vrelars, max 1).\n"
            "`/pet view` - Check level (max 10), work bonus (+2%/lv) & raid bonus (+3%/lv).\n"
            "`/pet feed` - Feed every 4h (50 Vrelars) for +25 XP."
        ),
        inline=False
    )

    embed2.add_field(
        name="🏦 Vault, Shop & Consumables",
        value=(
            "`/vault balance|deposit|withdraw|bonus` - Savings & 2% daily interest (cap 500).\n"
            "`/shop`, `/buy <item_id> [qty]`, `/inventory` - Roles, `xpboost` & items.\n"
            "`/items [toggle]` - View/arm consumables: `crime_shield`, `luck_charm`, "
            "`streak_freeze`, `quest_reroll`."
        ),
        inline=False
    )

    embed2.add_field(
        name="📈 XP, Progression Board & Roles",
        value=(
            "`/rankroles list` & `/rankroles set <level> <role>` (Admin).\n"
            "`/xpsettings <min> <max> <cooldown>` (Admin).\n"
            "`/statspanel #stats-board` (Admin) - Pinned private-button board.\n"
            "`/wings`, `/roleselect`, `/addselfrole`, `/claimrole`, `/setclaimrole`."
        ),
        inline=False
    )

    embed2.add_field(
        name="🛠️ Admin Economy & Info",
        value=(
            "`/giveall <amount>`, `/adjustbalance`, `/setshoprole`, `/auditlog`.\n"
            "`/poll`, `/facstats`, `/avatar [member]`, `/roast`, `/match`, `/calc`."
        ),
        inline=False
    )

    embed2.set_footer(text="Guarding Eternal Faction | Type !help or flamy help anytime")
    return [embed1, embed2]


class FactionBotCommands(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.banned_words = ["nsfw", "nude", "blood", "gore", "explicit"]

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot:
            return

        # Triggers are kept narrow to avoid overlap with the ActionsCog command group
        if message.content.lower().strip() in HELP_TRIGGERS:
            await message.channel.send(embeds=build_help_embeds())

    async def _send_long(self, interaction, text: str):
        """Send long AI text without breaking code blocks or pinging anyone."""
        for chunk in self.bot.split_message(text):
            await interaction.followup.send(chunk, allowed_mentions=discord.AllowedMentions.none())

    async def _async_fetch_web_content(self, url: str) -> str:
        try:
            async with self.bot.session.get(url, headers=DEFAULT_HEADERS, timeout=10) as resp:
                if resp.status != 200:
                    return "Error: Website could not be reached."
                html_text = await resp.text()

            soup = BeautifulSoup(html_text, 'html.parser')
            for script in soup(["script", "style"]):
                script.extract()

            text = soup.get_text()
            lines = (line.strip() for line in text.splitlines())
            clean_text = '\n'.join(chunk for chunk in lines if chunk)
            return clean_text[:1500]
        except Exception as e:
            return f"Error: {str(e)}"

    @app_commands.command(name="help", description="Show all available features of FlamingDeath")
    async def help_command(self, interaction: discord.Interaction):
        await interaction.response.send_message(embeds=build_help_embeds(), ephemeral=False)

    @app_commands.command(name="imagine", description="Generate an AI image using Pollinations.ai")
    @app_commands.describe(prompt="Describe the image you want to create")
    @app_commands.checks.cooldown(1, 5.0, key=lambda i: i.user.id)
    async def imagine(self, interaction: discord.Interaction, prompt: str):
        prompt_lower = prompt.lower()
        if any(word in prompt_lower for word in self.banned_words):
            await interaction.response.send_message(
                "🚫 *This prompt contains restricted terms. Please keep it clean!*",
                ephemeral=True
            )
            return

        await interaction.response.defer()

        try:
            encoded_prompt = urllib.parse.quote(prompt)
            image_url = f"https://image.pollinations.ai/prompt/{encoded_prompt}?safe=true&width=1024&height=1024&nologo=true"

            async with self.bot.session.get(image_url, headers=DEFAULT_HEADERS, timeout=15) as resp:
                if resp.status != 200:
                    await interaction.followup.send("🔥 *Grrr...* Cloudflare or Image service blocked the request. Try again shortly!")
                    return
                image_bytes = await resp.read()

            file = discord.File(fp=io.BytesIO(image_bytes), filename="generated_art.png")

            embed = discord.Embed(
                title="✨ Generated AI Art",
                description=f"**Prompt:** {prompt}",
                color=discord.Color.blue()
            )
            embed.set_image(url="attachment://generated_art.png")
            embed.set_footer(
                text=f"Requested by {interaction.user.display_name}",
                icon_url=interaction.user.display_avatar.url
            )

            await interaction.followup.send(embed=embed, file=file)

        except Exception as e:
            await interaction.followup.send(f"🔥 *Grrr...* Image generation failed: {str(e)}")

    @app_commands.command(name="ask", description="Ask FlamingDeath anything, anywhere!")
    @app_commands.checks.cooldown(1, 5.0, key=lambda i: i.user.id)
    async def ask(self, interaction: discord.Interaction, question: str):
        await interaction.response.defer()
        try:
            answer = await self.bot.get_gemini_response(question, interaction.user.id)
            await self._send_long(interaction, f"**Your question:** {question}\n\n**Answer:** {answer}")
        except Exception as e:
            await interaction.followup.send(f"🔥 *Grrr...* Error: {str(e)}")

    @app_commands.command(name="remember", description="Make the Dragon remember a faction detail or rule")
    async def remember(self, interaction: discord.Interaction, topic: str, information: str):
        await interaction.response.defer()
        db = getattr(self.bot, "db", None)
        if db is not None:
            await db["faction_shared_memory"].update_one(
                {"_id": topic.lower().strip()},
                {"$set": {"info": information}},
                upsert=True
            )
            await interaction.followup.send(f"📥 **Memory Updated!** Saved detail for `{topic}`.")
        else:
            await interaction.followup.send("❌ Database connection error.")

    @app_commands.command(name="recall", description="Ask the Dragon to recall something it remembered")
    async def recall(self, interaction: discord.Interaction, topic: str):
        await interaction.response.defer()
        info = None
        db = getattr(self.bot, "db", None)
        if db is not None:
            doc = await db["faction_shared_memory"].find_one({"_id": topic.lower().strip()})
            if doc:
                info = doc.get("info")

        if info:
            await interaction.followup.send(f"🧠 **Memory Box:** Data regarding `{topic}`:\n> {info}")
        else:
            await interaction.followup.send(f"🔍 I do not have memory entries for `{topic}`.")

    @app_commands.command(name="readweb", description="Provide a URL to summarize it")
    @app_commands.checks.cooldown(1, 10.0, key=lambda i: i.user.id)
    async def readweb(self, interaction: discord.Interaction, url: str):
        await interaction.response.defer()

        web_raw_data = await self._async_fetch_web_content(url)

        if web_raw_data.startswith("Error:"):
            await interaction.followup.send(f"🔥 {web_raw_data}")
            return

        try:
            ai_prompt = f"Summarize the web page content concisely:\nWebsite URL: {url}\nWebsite Content:\n{web_raw_data}"
            summary = await self.bot.get_gemini_response(ai_prompt, interaction.user.id)
            await self._send_long(interaction, f"🌐 **Web Reader Report:** {url}\n\n{summary}")
        except Exception as e:
            await interaction.followup.send(f"🔥 Web read error: {str(e)}")

    # ---------- /copy ----------
    async def _find_message(self, interaction, ref, default_channel):
        """Resolve (channel_id, message_id) in this server. Returns (message, error)."""
        channel_id, message_id = ref
        channel = default_channel
        try:
            if channel_id:
                channel = (interaction.guild.get_channel_or_thread(channel_id)
                           or await interaction.guild.fetch_channel(channel_id))
            if not channel.permissions_for(interaction.user).view_channel:
                return None, "You can't view that channel."
            return await channel.fetch_message(message_id), None
        except discord.NotFound:
            return None, "Message not found. A bare ID only works in this channel; otherwise use the link."
        except discord.Forbidden:
            return None, "I need View Channel and Read Message History there."
        except (discord.HTTPException, discord.InvalidData, AttributeError):
            return None, "I couldn't open that message. Check that the link is from this server."

    def _remember_copy(self, destination, sent, replied, reason):
        """Store the sent message as the bot's own. The reason never reaches Discord or the database."""
        memory = getattr(self.bot, "memory", None)
        if memory is None:
            return
        key = str(destination.id)
        if replied and replied.id not in memory.index:
            memory.add(key, replied.id, replied.author.display_name,
                       self.bot.message_text(replied), in_window=False)
        memory.add_copy(key, sent.id, self.bot.user.display_name, self.bot.message_text(sent),
                        replied.id if replied else None, reason)

    @app_commands.command(name="copy", description="Send, reply or clone a message as the bot (Admin)")
    @app_commands.guild_only()
    @app_commands.describe(message_input="Text to send, or a message link/ID to clone",
                           reply_to="Message link or ID to reply to with your text",
                           target_channel="Where to send or clone (ignored for replies)",
                           reason="Private note for the bot's memory. Never posted.")
    async def copy(self, interaction: discord.Interaction, message_input: str,
                   reply_to: str = None, target_channel: discord.TextChannel = None,
                   reason: app_commands.Range[str, 1, 500] = None):
        user = interaction.user
        if not (user.id in ADMIN_IDS or user.id in getattr(self.bot, "ADMIN_IDS", ())
                or user.id == interaction.guild.owner_id or user.guild_permissions.administrator):
            return await interaction.response.send_message(
                "🔥 *Growls...* Only the high keepers can command me!", ephemeral=True)
        await interaction.response.defer(ephemeral=True)

        async def refuse(text):
            await interaction.followup.send(f"❌ {text}", ephemeral=True)

        destination = target_channel or interaction.channel
        source_ref = parse_message_ref(message_input)
        reply_ref = parse_message_ref(reply_to) if reply_to else None
        if reply_to and not reply_ref:
            return await refuse("`reply_to` must be a message link or message ID.")

        original = replied = None
        if source_ref:
            original, error = await self._find_message(interaction, source_ref, interaction.channel)
            if error:
                return await refuse(error)
        if reply_ref:
            replied, error = await self._find_message(interaction, reply_ref, destination)
            if error:
                return await refuse(error)
            destination = replied.channel

        text = original.content if original else message_input
        if len(text) > 2000:
            return await refuse("That text is over Discord's 2000 character limit.")
        files, used, skipped = [], 0, 0
        try:
            for att in (original.attachments if original else []):
                if len(files) >= MAX_COPY_FILES or used + att.size > interaction.guild.filesize_limit:
                    skipped += 1
                    continue
                files.append(await att.to_file(spoiler=att.is_spoiler()))
                used += att.size
            if not text and not files:
                return await refuse("Nothing to send: no text, and no attachment within the size limit.")
            send = replied.reply if replied else destination.send
            sent = await send(text or None, files=files, allowed_mentions=discord.AllowedMentions(
                everyone=False, roles=False, users=True))
        except discord.HTTPException as e:
            return await refuse(f"Send failed: {str(e)[:200]}")

        self._remember_copy(destination, sent, replied, reason)
        if original and not replied:            # clones keep their reactions, as before
            for reaction in original.reactions:
                try:
                    await sent.add_reaction(reaction.emoji)
                except discord.HTTPException:
                    pass
        note = f" Skipped {skipped} attachment(s) over the limit." if skipped else ""
        await interaction.followup.send(
            f"🤫 **Secret Output:** {'Replied' if replied else 'Sent'}: {sent.jump_url}{note}", ephemeral=True)

    @app_commands.command(name="analyze", description="Let FlamingDeath look at your photos, videos, or audio files")
    @app_commands.checks.cooldown(1, 10.0, key=lambda i: i.user.id)
    async def analyze(self, interaction: discord.Interaction, prompt: str, attachment: discord.Attachment):
        await interaction.response.defer()
        if not attachment.content_type:
            await interaction.followup.send("🔥 *Grrr...* I can't read this file format!")
            return
        if attachment.size > 10 * 1024 * 1024:
            await interaction.followup.send("📦 That file is too big for my claws (max 10 MB).")
            return
        try:
            attachment_data = None
            if hasattr(self.bot, 'session') and self.bot.session:
                async with self.bot.session.get(attachment.url, headers=DEFAULT_HEADERS, timeout=20) as resp:
                    if resp.status == 200:
                        file_bytes = await resp.read()
                        attachment_data = {'mime_type': attachment.content_type.split(';')[0], 'data': file_bytes}

            if attachment_data and hasattr(self.bot, 'get_gemini_response'):
                response_text = await self.bot.get_gemini_response(prompt, interaction.user.id, attachment_data)
                await self._send_long(interaction, f"🐉 **FlamingDeath Vision:** {response_text}")
            else:
                await interaction.followup.send("🔥 Could not download attachment or Gemini handler missing.")
        except asyncio.TimeoutError:
            await interaction.followup.send("🔥 The download took too long. Try again!")
        except Exception as e:
            await interaction.followup.send(f"🔥 Error: {str(e)}")

    @imagine.error
    @ask.error
    @readweb.error
    @analyze.error
    async def command_cooldown_error_handler(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        if isinstance(error, app_commands.CommandOnCooldown):
            msg = f"⏰ *Hold your horses! Command cooling down. Try again in {error.retry_after:.1f}s.*"
        else:
            msg = f"🔥 Execution error: {str(error)}"

        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)


async def setup(bot):
    await bot.add_cog(FactionBotCommands(bot))
