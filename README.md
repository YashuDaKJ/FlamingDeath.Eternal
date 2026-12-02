<p align="center">
  <img src="https://cdn.discordapp.com/attachments/1492172037500698758/1565733127073046579/1793283836740-removebg-preview.png?ex=6ae5fa1b&is=6ae4a89b&hm=6a3d3747c63baa9322499b9dd2088b9ab5e7a646187fc5d2ed01b5ec69d1fbea&" alt="FlamingDeath Logo" width="200"/>
</p>

# 🔥 FlamingDeath — Faction Gamification & AI Intelligence Core

**FlamingDeath** serves as the dynamic interactive intelligence, RPG gamification engine, and co-guardian of the **Eternal** faction ecosystem. Built on asynchronous Python, `discord.py` and `motor`/MongoDB, it integrates **Gemini 2.5 Flash** to power conversational AI, multi-modal media analysis, shared faction memory, and a custom interactive economy built around the **Vrelars** currency.

---

## 🛠️ System Architecture & Core Features

* **Dragon AI Persona Matrix:** Powered by Gemini 2.5 Flash with custom system directives, enabling context-aware responses and continuous chat history retention.
* **Shared Faction Memory (Atlas Core):** Allows members to store (`/remember`) and retrieve (`/recall`) faction intelligence in real time.
* **Multi-Modal Vision & Web Reader Engine:** Direct analysis of uploaded images, audio, and video files, alongside web scraping (`/readweb`) with automated AI summaries.
* **Interactive Oracle Control Panel:** Drop-down menus and button routing (`/flamy-oracle`) for click-based command access, including a dedicated **Admin Tools** category.
* **Vrelars Economy:** A full RPG loop with daily rations and streak milestones, work shifts, crimes, mini-games, player-to-player gifting, a savings vault with daily interest, and a shop whose items have real effects.
* **Daily Missions:** Each member receives one random mission per UTC day (chat, play mini-games, or work) that pays bonus Vrelars.
* **Rank & XP System:** Message-based XP, level-up announcements, automatic rank roles, and a purchasable Double XP boost.
* **Admin Economy Controls:** Server-wide Vrelar grants, single-member balance adjustments, and shop-role linking, all permission-checked with safe handling when the database is unavailable.
* **Stealth Admin Command:** `/copy` lets high keepers send, reply to, or clone messages anonymously.

> 💎 **About the currency:** The currency is called **Vrelars** (singular **Vrelar**). For backward compatibility, the underlying MongoDB field is still named `crystals`, so existing profiles need no migration.

---

## ⚔️ Operational Command Matrix

### 🐉 General Utilities & Intelligence
| Command | Parameters | Auth / Limits | Description |
| :--- | :--- | :--- | :--- |
| `/ping` | None | Public | Evaluates network response speed and API latency. |
| `/help` | None | Public | Shows the full command directory. Also triggered by `!help`, `flamy help`, `help flamy`, `?help`. |
| `/ask` | `question` | 5s Cooldown | Queries the Dragon core model from any channel. |
| `/readweb` | `url` | 10s Cooldown | Scrapes and summarizes a web page with AI. |
| `/remember` | `topic`, `information` | Public | Stores faction data in the persistent MongoDB cluster. |
| `/recall` | `topic` | Public | Retrieves previously saved information. |
| `/copy` | `message_input`, `reply_text`, `target_channel` | Admin Only | Anonymously sends messages, replies, or clones content into channels. |

### 🎨 AI Multimedia & Vision
| Command | Parameters | Auth / Limits | Description |
| :--- | :--- | :--- | :--- |
| `/imagine` | `prompt` | 5s Cooldown | Generates AI images using Pollinations.ai. |
| `/analyze` | `prompt`, `attachment` | 10s Cooldown | Multi-modal visual and audio analysis of uploaded files. |

### 💎 Vrelars Economy
| Command | Parameters | Cooldown / Cost | Description |
| :--- | :--- | :--- | :--- |
| `/flamy-oracle` | None | None | Interactive dashboard with dynamic buttons and dropdowns. |
| `/profile` | `[member]` | None | Member card: Vrelars, vault, streak, level, XP, and active XP boost. |
| `/leaderboard` | None | None | Top Vrelar hoarders across the faction. |
| `/daily` | None | 24 Hours | Daily rations (100 + 15 per streak day, up to +300) plus a **+250 bonus every 7th streak day**. |
| `/work` | None | 10 Mins | Complete faction tasks to earn Vrelars. |
| `/give` | `member`, `amount` | Wallet balance | Gift Vrelars to another member (no self-gifts, bots, or overdrafts). |
| `/quest view` | None | None | Shows today's mission and your progress. |
| `/quest claim` | None | Once per mission | Collects the mission reward after completion. |

### 🎲 Lair Mini-Games
| Command | Parameters | Cooldown / Cost | Description |
| :--- | :--- | :--- | :--- |
| `/slots` | None | 10 Vrelars | Dragon Slot Machine with randomized payouts. |
| `/roll` | `bet`, `guess` (1-6) | Your bet | Guess the die; a perfect guess pays 5x your bet. |
| `/cards` | `bet` | Your bet | Draw against Flamy; highest card wins 2x. |
| `/highlow` | `bet`, `guess` | Your bet | Higher or lower; a correct guess pays 2x. |
| `/fish` | None | 15 Mins | Cast into the River of Embers for common to legendary catches. |
| `/crime` | None | 45 Mins | High-risk raid; fines can't push your wallet below zero. |

### 🏦 Vault & Shop
| Command | Parameters | Cooldown / Cost | Description |
| :--- | :--- | :--- | :--- |
| `/vault balance` | None | None | Shows wallet and vault savings. |
| `/vault deposit` | `amount` | None | Moves Vrelars into the protected vault. |
| `/vault withdraw` | `amount` | None | Moves Vrelars back into your wallet. |
| `/vault bonus` | None | 24 Hours | Daily vault interest: 2%, capped at 500 Vrelars (requires 100+ in the vault). |
| `/shop` | None | None | Browses the Eternal Market. |
| `/buy` | `item_id` | Item price | Purchases an item with immediate effect (see below). |
| `/inventory` | None | None | Lists purchased items and active boosts. |

**Shop items**

| ID | Price | Effect |
| :--- | :--- | :--- |
| `guard` | 500 Vrelars | Grants the **Dragon Guard** role instantly. |
| `aura` | 1,500 Vrelars | Grants the **Flame Aura** role instantly. |
| `xpboost` | 800 Vrelars | Double XP from messages for 24 hours (buying again extends the timer). |

### 📈 XP, Ranks & Roles
| Command | Parameters | Auth | Description |
| :--- | :--- | :--- | :--- |
| `/rank` | None | Public | Your level, XP, and progress to the next level. |
| `/rankroles list` | None | Public | Shows configured rank role rewards. |
| `/rankroles set` | `level`, `role` | Manage Roles | Assigns a role reward for a level. |
| `/xpsettings` | `xp_min`, `xp_max`, `cooldown_seconds` | Manage Server | Tunes XP gain per message. |
| `/wings` | None | Public | Lists the roles you hold. |
| `/roleselect` | None | Public | Opens the self-assignable role picker. |
| `/addselfrole` | `role` | Manage Roles | Adds a role to the picker. |
| `/claimrole` | `code` | Public | Claims an event role by code word. |
| `/setclaimrole` | `code`, `role` | Manage Roles | Registers a claimable event role. |

### 🛠️ Admin Economy Tools
| Command | Parameters | Auth | Description |
| :--- | :--- | :--- | :--- |
| `/giveall` | `amount` | Admin | Grants Vrelars to every non-bot member (max 1,000,000 each). |
| `/adjustbalance` | `member`, `add`/`remove`/`set`, `amount` | Admin | Safely edits one member's wallet; `remove` never goes below zero. |
| `/setshoprole` | `item` (`guard`/`aura`), `role` | Manage Roles | Links a shop item to a specific server role. |

### 📊 Info & Fun
| Command | Parameters | Description |
| :--- | :--- | :--- |
| `/facstats` | None | Server statistics. |
| `/avatar` | `[member]` | Displays a member's avatar. |
| `/roast` | `[member]` | Get playfully roasted by Flamy. |
| `/match` | `member` | Compatibility test between two members. |
| `/calc` | `expression` | Safe quick-math calculator. |

---

## ⚙️ Setup Notes

* Enable the **Server Members** intent (needed by `/giveall`).
* Give the bot **Manage Roles**, with its top role above the `Dragon Guard` and `Flame Aura` roles.
* Sync slash commands after deploying (for example `await bot.tree.sync()`).
* The economy cog reads `bot.profiles` and `bot.guild_configs`; if either is `None`, commands respond gracefully instead of crashing.

---

*Co-guarding the **Eternal** faction network. Undefeated, massive, and structurally sound.* 🐉🔥
