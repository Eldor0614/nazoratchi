# Architecture

This page explains how Nazoratchi is built: the containers, how Telegram updates are routed, the three ways a
message gets checked, the data model, and the reasons behind the main design decisions.

Modules marked 🔒 are closed source and not in this repository; they are described here so the rest of the code
makes sense.

## Containers

All services run with Docker Compose on one small VPS (2 vCPU, 4 GB RAM).

| Service | Image | Role | Network exposure |
|---|---|---|---|
| `bot` | `python:3.12-slim` (non-root user) | The bot itself. Runs `alembic upgrade head`, then long-polls Telegram | none (outbound only) |
| `db` | `postgres:16-alpine` | Users, connections, groups, verdict cache, orders | `127.0.0.1:5432` only, reached over an SSH tunnel |
| `clamav` | `clamav/clamav:1.5` | Malware scanning; updates its signature database daily | internal network only |
| `caddy` | `caddy:2` (optional profile `https`) | Automatic HTTPS for the Mini App and the payment callbacks | ports 80/443; only `/app/*` and `/pay/*` reach the bot |

The bot uses **long polling**, not a webhook. It needs no open port, so with payments off the firewall allows
SSH only.

## Start-up

`bot/__main__.py`:

1. Read settings from the environment (`bot/config.py`, pydantic-settings).
2. Create the async SQLAlchemy engine and session factory.
3. Create the 🔒 inspector (rules + verdict cache + ClamAV client) and start its hourly cache purge.
4. Start the 🔒 web side if payments or the Mini App are configured, and the 🔒 subscription reminders if
   payments are on.
5. Set the command menu and the bot description in Uzbek (default) and Russian. A description that the owner
   wrote in @BotFather is never overwritten.
6. Log whether group privacy is off (see [Groups](#3-groups)).
7. Start polling with `allowed_updates` worked out from the registered handlers.

## Routing

`bot/handlers/__init__.py` puts the routers in this order, and the order matters:

| Order | Router | Why it is here |
|---|---|---|
| 1 | 🔒 `pay` | A photo of a payment receipt must not be treated as a file to check |
| 2 | `guide` | Device buttons of the connect guide |
| 3 | 🔒 `check` | Files and links sent to the bot itself |
| 4 | `start` | `/start`, the panel, and catch-all handlers for any other text |
| 5 | `groups` | Only group and supergroup chats |
| 6 | `business` | `business_connection`, `business_message`, `edited_business_message` |

## The three flows

### 1. Check on demand

```mermaid
sequenceDiagram
    actor U as User
    participant B as Bot
    participant DB as PostgreSQL
    participant AV as ClamAV
    U->>B: forwards Rasmlar.apk
    B->>DB: take one free check (single UPDATE)
    B-->>U: "🔎 Checking…"
    B->>B: rules on name, type and links
    alt harmful by name
        B-->>U: edit the message into a warning
    else document
        B->>DB: verdict cache by file_unique_id
        B->>AV: INSTREAM (bytes from memory)
        B->>DB: save the verdict only
        B-->>U: edit the message into the result
    end
```

- Free checks are counted per calendar month. `repo.take_free_check` does it in **one `UPDATE … WHERE`**, so two
  files sent at the same moment cannot both take the last free check.
- Photos without links are answered for free: Telegram re-compresses photos, so they can't carry a program.
- If a harmful file is found and the user hasn't connected automatic protection, the answer suggests it.

### 2. Automatic protection (Telegram Business / Chat Automation)

```mermaid
sequenceDiagram
    actor C as Contact
    actor O as Owner
    participant TG as Telegram
    participant B as Bot
    O->>TG: Settings → My Account → Chat Automation → adds the bot
    TG->>B: business_connection
    B->>B: save it, show the status card, ask once to pin the bot chat
    C->>TG: sends a file to Owner
    TG->>B: business_message (or edited_business_message)
    B->>B: owner's own message? skip. Access? (subscription)
    B->>B: inspect, waiting up to ~7 min if ClamAV is busy
    B-->>O: warning in the bot chat (once per chat, sender and type every 2 min)
```

- The bot never deletes or replies inside the owner's private chats. Warnings go only to the owner's chat with
  the bot.
- Edited messages are checked too, because a scammer can edit a harmless message into a link.
- `services/connections.py` caches business connections in memory and falls back to the database and then to
  Telegram (`getBusinessConnection`), so a restart doesn't lose them.
- Without a subscription, the bot reminds the owner at most once a day instead of checking.

### 3. Groups

```mermaid
sequenceDiagram
    actor A as Adder
    actor M as Group member
    participant B as Bot
    A->>B: 👥 button opens t.me/BOT?startgroup=protect
    B->>B: my_chat_member: save group, adder = payer
    alt group privacy on and not an admin
        B-->>A: "make me an admin, no rights needed"
    end
    M->>B: Taklifnoma.apk in the group
    B->>B: inspect
    B-->>M: reply: ⚠️ warning (+ "👮 admins, please delete this")
```

- **Warn only, never delete.** The bot asks for no rights. For the most dangerous types (malware, apps, disguised
  files, programs, phishing pages, look-alike Telegram sites) the warning asks the group's admins to delete the
  message.
- Telegram's privacy mode hides group messages from bots. With privacy turned off in @BotFather
  (`getMe.can_read_all_group_messages`), the bot sees files without admin rights; otherwise it asks to be made an
  admin with no rights at all. Start-up logs which case applies.
- When a group becomes a supergroup, Telegram gives it a new id; `migrate_to_chat_id` moves the group row.
- The person who added the bot pays. Without access, the group gets at most one short note a day.

## The check pipeline 🔒

The inspector (`services/inspector.py`) runs the same steps for all three flows:

1. **Rules** (`services/threats.py`) look at the file name, MIME type, the text, links and link entities. They
   catch apps, disguised names, programs, phishing pages, look-alike domains, hidden links, vote scams and links
   to bare IP addresses. A file that the rules already flag is not downloaded.
2. **Size**: bots can download only 20 MB, so bigger files are judged by name only.
3. **Verdict cache**: `file_checks` keyed by `file_unique_id`, which Telegram gives to identical content across
   users and chats. A clean verdict is kept for a day (so new signatures get a chance), a harmful one for 30 days.
4. **Download into memory** (`io.BytesIO`), never to disk.
5. **Archives**: names inside zip files are checked (an `.apk` inside a zip, even a password-protected one).
6. **ClamAV** over `INSTREAM`. If clamd is not ready, the inspector retries: quickly (2 s, 5 s) when a user is
   waiting for the answer, patiently (up to about 7 minutes) for automatic protection and groups.
7. Only the verdict (`kind`, a short note) is saved. Never the file, its name or the sender.

## Data model

```mermaid
erDiagram
    users ||--o{ business_connections : connects
    users ||--o{ groups : "adds (pays for)"
    users ||--o{ orders : buys
    users {
        bigint id PK "Telegram user id"
        string lang "uz or ru, chosen once"
        string language_code "Telegram app language"
        string platform "android, ios or desktop"
        string age_range "optional, one tap"
        timestamptz paid_until
        bool free "family and testers"
        string checks_month "free checks: month"
        int checks_used "free checks: used"
        int checked_count
        int warned_count
        timestamptz pin_asked_at
    }
    business_connections {
        string id PK
        bigint user_id FK
        bigint user_chat_id
        bool is_enabled
    }
    groups {
        bigint chat_id PK
        bigint added_by FK
        bool is_admin
        bool active
        int checked
        int warned
    }
    orders {
        int id PK
        bigint user_id FK
        string plan "3 or 6 months"
        int amount "UZS"
        string status
        string provider "payme, click, card"
    }
    file_checks {
        string file_unique_id PK
        string kind "null if clean"
        timestamptz checked_at
    }
    media_cache {
        string key PK "file name + size"
        string file_id "Telegram file id"
    }
```

Migrations live in `migrations/versions` (0001 to 0012). Migration 0011 removed an earlier feature (copies of
deleted messages kept in private channels) when the product was refocused on antivirus; 0012 made groups
warn-only.

## Design decisions

| Decision | Why |
|---|---|
| Keep no message text or files | Users trust the bot with their chats. Checking needs the bytes only for a moment; the verdict is enough to remember. |
| Cache verdicts by `file_unique_id` | Scam files are forwarded thousands of times. One download and scan per unique file keeps the bot fast and cheap on a 4 GB server. |
| Rules before the antivirus | Most real scams are recognisable by name or link. Rules answer instantly and avoid downloads. |
| Never delete, only warn | Deleting needs admin rights that people don't like to give, and a wrong deletion costs more trust than a wrong warning. |
| Long polling | No inbound port and no domain needed to run the core bot. |
| Uzbek and Russian only | They are the target users' languages. The language is chosen once; Telegram menu names follow the user's app language. |
| Payme and Click instead of Telegram Stars | Local cards (Uzcard, Humo) and prices in so'm. Telegram invoices have a minimum amount above the cheapest plan. |
| Upload videos once | `media_cache` stores Telegram's `file_id`, keyed by file name and size, so a replaced video is uploaded again automatically. |
| Texts tested like code | Every text exists in both languages with the same placeholders and valid Telegram HTML, and a test keeps the privacy promise true. |

## Security

- Secrets (bot token, database password, merchant keys) live only in the server's `.env`, never in the repository.
- PostgreSQL listens on `127.0.0.1` only. The bot container runs as a non-root user.
- Caddy forwards only `/app/*` and `/pay/*`; everything else gets a 404.
- 🔒 Payme callbacks are checked with HTTP Basic auth (constant-time compare); Click callbacks with their MD5
  signature; Mini App requests with Telegram's signed `initData` (HMAC with the bot token).
- `deploy/harden.sh`: SSH keys only (after a key login is proven to work), ufw, unattended security updates,
  nightly `pg_dump` kept for 14 days.
