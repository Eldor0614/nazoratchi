<p align="center">
  <img src="docs/images/banner.png" alt="Nazoratchi: antivirus for Telegram" width="100%">
</p>

<p align="center">
  <a href="https://t.me/Nazoratchingiz_bot"><img alt="Telegram bot" src="https://img.shields.io/badge/Telegram-@Nazoratchingiz__bot-2AABEE?logo=telegram&logoColor=white"></a>
  <img alt="Python 3.12" src="https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white">
  <img alt="aiogram 3" src="https://img.shields.io/badge/aiogram-3.34-2AABEE">
  <img alt="PostgreSQL 16" src="https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white">
  <img alt="ClamAV" src="https://img.shields.io/badge/ClamAV-1.5-6E4C9F">
  <img alt="Docker Compose" src="https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white">
  <img alt="Tests" src="https://img.shields.io/badge/tests-323%20passing-34D399">
</p>

# Nazoratchi

**Nazoratchi** (Uzbek for "the watchman") is a Telegram bot that checks files and links for malware and scams,
and warns people in plain Uzbek or Russian before they open them. It runs in production as
[@Nazoratchingiz_bot](https://t.me/Nazoratchingiz_bot).

> [!NOTE]
> **This is a showcase repository.** It contains the documentation, the architecture, the test suite and the
> supporting code: start-up and routing, the database layer and migrations, Telegram Business and group
> integration, the connect-guide Mini App and the deployment scripts. The detection engine (scan rules,
> antivirus client, the check pipeline) and the payment integration are closed source, so the code here does not
> run on its own. See [what is not included](#repository-layout).

## The problem

In Uzbekistan, Telegram is the main messenger, which also makes it the main channel for fraud. Two scams spread
widely in 2025-2026:

- **"Bu sizning rasmingizmi?"** ("Is this your photo?"). A friend's hacked account sends `Rasmlar.apk`. Once
  installed, the app reads SMS codes, empties the victim's bank cards, and sends itself to all their contacts.
- **"Please vote for my niece."** The link leads to a look-alike Telegram login page (`telegrarn-login.top`). The
  victim types the code Telegram sent them and loses the account.

These messages come from people the victim trusts. Phone antivirus apps don't read Telegram chats, and the people
most at risk (parents and grandparents) rarely install one anyway.

## The solution

Nazoratchi works where the messages are: inside Telegram. There are three ways to use it.

| | How it works | Price |
|---|---|---|
| 🔎 **Check on demand** | Forward any file or link to the bot. It answers within seconds: harmful (what it is, why, and what to do if it was already opened) or nothing found. | 3 free checks a month |
| 🛡 **Automatic protection** | Connect the bot once in *Settings → My Account → Chat Automation*, which needs no Telegram Premium. From then on, every file and link that contacts send in private chats is checked, and warnings arrive in the chat with the bot. | Subscription |
| 👥 **Group protection** | Add the bot to a family or work group. It replies to a harmful message with a warning and asks the admins to delete it. It never deletes anything itself and needs no admin rights. | Paid by whoever adds it |

<p align="center">
  <img src="docs/images/demo-strip.png" alt="Frames from the promo video: the scam, checking a forwarded file, automatic protection, a warning in a group" width="100%">
</p>
<p align="center"><sub>
  From the promo video: the scam · checking a forwarded file · automatic protection · a warning in a group.
  Full video with voice-over (about 50 seconds): <a href="media/promo_uz.mp4">Uzbek</a> · <a href="media/promo_ru.mp4">Russian</a>
</sub></p>

## What it detects

| Threat | Examples |
|---|---|
| Malware | Anything ClamAV recognises, including inside zip, rar and 7z archives |
| Android apps | `Rasmlar.apk`, `.xapk`, also an `.apk` packed in a zip, even a password-protected one |
| Disguised files | `photo.jpg.apk`, long runs of spaces before `.exe`, right-to-left override characters (`rasm<RLO>gpj.apk` displays as `rasmkpa.jpg`) |
| Programs and scripts | `.exe`, `.msi`, `.bat`, `.vbs`, `.jar`, `.lnk`, disk images, macro documents (`.docm`, `.xlsm`) |
| Phishing pages | `.html` and `.svg` files that open a fake login page |
| Look-alike Telegram sites | typos (`telegrarn.com`), Cyrillic homoglyphs (`telegrаm.org` → `xn--telegrm-7fg.org`), `t.me.verify.com`, `telegram.org@evil.com` |
| Hidden links | the text shows one site, the link opens another |
| Vote scams | "ovoz bering" / "проголосуйте" with an outside link; the real Open Budget (`openbudget.uz`) and `gov.uz` are not flagged |
| Other risky links | direct links to apps, bare IP addresses, password-protected archives that nobody can look inside |

Every warning says what the threat is, why it is dangerous and what to do if it was already opened: uninstall
the app, block the card in the banking app, end unknown sessions in *Settings → Devices*, turn on two-step
verification, and never share the SMS code.

## Highlights

- **Privacy by design.** No message text is stored. A file is downloaded into memory, scanned and dropped; it
  never touches the disk. Only the verdict is cached, keyed by Telegram's content id of the file (one day if
  clean, 30 days if harmful), so a file that is forwarded around a whole city is downloaded and scanned once.
- **Antivirus plus scam rules.** ClamAV runs in its own container and is reached over the clamd `INSTREAM`
  protocol. Fast name, type and link rules run first, so an obviously harmful file is flagged without a download.
  Known-good domains (Telegram's own, government services) are excluded to keep false alarms rare.
- **Built for local users.** The bot speaks only Uzbek and Russian, chosen once. Setup steps use the menu names of
  the user's own Telegram language and are written for their device (Android, iPhone or desktop), with a screen
  recording for Android. A Telegram Mini App detects the device and app version and tells users on old versions
  to update first.
- **Telegram Business without Premium.** Automatic protection is built on Chat Automation (Bot API 10), which lets
  any user connect a bot to their own account.
- **Groups without admin rights.** With group privacy off the bot sees files without being an admin. It never
  deletes anything, and it sends at most one warning per chat, sender and threat type every two minutes (an
  album of five `.apk` files gets one warning).
- **Local payments.** Payme and Click merchant APIs in Uzbek so'm, plus card-to-card transfer with a receipt that
  an admin approves. With no payment method configured the bot runs in free mode.
- **Production operations.** Docker Compose (bot, PostgreSQL 16, ClamAV, Caddy for HTTPS), Alembic migrations on
  every start, a hardening script (SSH keys only, firewall, unattended security updates, nightly `pg_dump` kept
  14 days), and a database that listens on localhost only.
- **Tested.** 323 automated tests run on SQLite and PostgreSQL: whole Telegram updates sent through aiogram's
  dispatcher with a fake Bot API, detection cases, the Payme and Click protocols, and every user-facing text in
  both languages (same keys and placeholders, valid HTML, privacy claims that stay true).

## Architecture

```mermaid
flowchart LR
    subgraph VPS["VPS · Docker Compose"]
        BOT["Bot<br/>Python 3.12 · aiogram 3"]
        DB[("PostgreSQL 16")]
        AV["ClamAV daemon"]
        CADDY["Caddy · HTTPS"]
    end

    U["Telegram users"] -->|files and links| TG["Telegram Bot API"]
    TG -->|"long polling: private, business and group messages"| BOT
    BOT -->|warnings and answers| TG
    BOT -->|"SQLAlchemy async"| DB
    BOT -->|"clamd INSTREAM"| AV
    MA["Mini App<br/>connect guide"] --> CADDY
    PAY["Payme / Click"] -->|merchant callbacks| CADDY
    CADDY -->|"/app/* and /pay/*"| BOT
```

How a file is checked:

```mermaid
flowchart TD
    M["Message with a file or link"] --> R{"Name, type and link rules"}
    R -->|"harmful by name or link"| W["Warn at once, no download"]
    R -->|"document"| C{"Verdict cache<br/>(file content id)"}
    C -->|hit| W2["Answer from the cache"]
    C -->|miss| D["Download into memory, up to 20 MB"]
    D --> S["Archive check and ClamAV scan"]
    S --> V["Save the verdict only:<br/>1 day if clean, 30 days if harmful"]
    V --> W3["Warn, or answer 'nothing found'"]
```

More detail, including the data model, the three flows and the design decisions, is in
[docs/architecture.md](docs/architecture.md). The user journey is in [docs/how-it-works.md](docs/how-it-works.md).

## Tech stack

| Area | Choice |
|---|---|
| Language and framework | Python 3.12, [aiogram 3](https://github.com/aiogram/aiogram) (async, Bot API 10) |
| Database | PostgreSQL 16, SQLAlchemy 2 (async, asyncpg), Alembic migrations |
| Malware scanning | ClamAV 1.5 (`clamd` over TCP, signature database updated daily) |
| Web side | aiohttp behind Caddy (automatic HTTPS): Payme and Click callbacks, Telegram Mini App |
| Payments | Payme Merchant API, Click SHOP-API, card transfer with admin approval |
| Deployment | Docker Compose on a 2 vCPU / 4 GB VPS, ufw, unattended-upgrades, nightly backups |
| Tests | pytest, pytest-asyncio, SQLite and PostgreSQL back ends |

## Repository layout

🔒 marks modules that are closed source and not in this repository.

```
bot/
  __main__.py            start-up: database, bot, antivirus, web side, background jobs
  config.py              settings from the environment (.env)
  lang.py                which language to use for a user
  flow.py                what comes next: language, video, welcome, panel, plans, pin request
  panel.py               the home card and the status card
  guide.py               connect instructions per device, Mini App page
  keyboards.py           inline buttons, deep links (add to group, settings)
  texts.py            🔒 every message users see, in Uzbek and Russian
  web.py              🔒 HTTPS side: payment callbacks, Mini App API
  webapp/connect.html    the connect-guide Mini App
  db/models.py           tables: users, business_connections, groups, file_checks, orders, media_cache
  db/repo.py             database queries
  handlers/start.py      /start, language choice, one-time welcome, panel buttons, /help
  handlers/guide.py      device buttons of the connect guide
  handlers/business.py   automatic protection: connections, new and edited messages in private chats
  handlers/groups.py     groups: joining, admin changes, checking, warnings in reply
  handlers/check.py   🔒 files and links sent to the bot (free checks per month)
  handlers/pay.py     🔒 plans, orders, card transfers with receipts, /free, /support
  services/guard.py      sends warnings, one per chat, sender and threat type every two minutes
  services/connections.py  cache of business connections
  services/promo.py      the promo video, sent once
  services/threats.py 🔒 scan rules for file names, types and links
  services/inspector.py 🔒 the check pipeline: rules, verdict cache, download, antivirus
  services/antivirus.py 🔒 ClamAV client (INSTREAM)
  services/billing.py 🔒 plans, access, offers
  services/payme.py, click.py, subscriptions.py 🔒 payment providers and renewal reminders
migrations/              Alembic migrations, 0001 to 0012
deploy/                  Caddyfile, clamd.conf, harden.sh (server hardening), backup.sh
tests/                   the full test suite (it needs the closed modules to run)
docs/                    architecture, user journey, deployment guide, test report
media/                   promo videos (Uzbek and Russian)
```

## Tests

The suite has 323 tests (plus one that needs a live ClamAV) and runs in under 10 seconds on SQLite. Setting
`TEST_DATABASE_URL` runs the same tests on PostgreSQL. The tests are published here; running them needs the
closed modules. [docs/testing.md](docs/testing.md) lists what each file covers and the latest result.

```bash
pip install -r requirements-dev.txt
pytest                                                                   # SQLite
TEST_DATABASE_URL=postgresql+asyncpg://user:pass@localhost/db pytest    # PostgreSQL
```

## Deployment

The bot runs with one command on any Ubuntu VPS with Docker and at least 2 GB of RAM (ClamAV needs about
1.3 GB): `docker compose up -d --build`. The step-by-step guide, from creating the bot in @BotFather to
turning payments on and hardening the server, is in [docs/deployment.md](docs/deployment.md).

## Roadmap

- A local Bot API server, so files up to 2 GB can be scanned (bots can download only 20 MB today)
- Android app permission analysis (flag apps that ask for SMS and Accessibility access)
- Following short links and redirects to their final address
- Connect videos for iPhone and desktop
- Threat-intelligence lookups for new samples

## Author

Built by **Eldor Ravshanov** ([@Eldor0614](https://github.com/Eldor0614)).
Questions and feedback: [@nazoratchi_support](https://t.me/nazoratchi_support) on Telegram.

## License

Copyright © 2026 Eldor Ravshanov. All rights reserved. The code is published for viewing and evaluation only; see
[LICENSE](LICENSE).
