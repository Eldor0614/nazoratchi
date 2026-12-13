# Deployment guide

How to run Nazoratchi on a server, from creating the bot in @BotFather to turning payments on and protecting the
server. The bot needs the closed-source modules to run; this guide documents the production setup.

## 1. Create the bot

1. In Telegram, open [@BotFather](https://t.me/BotFather) and send `/newbot`. Pick a name and a username.
2. Copy the **token** it gives you.
3. In BotFather: `/mybots` → your bot → **Bot Settings** → **Business Mode** → **Turn on**.

## 2. Get a server

Any VPS with Ubuntu 22.04 or 24.04 and 2 GB of RAM or more (the antivirus needs about 1.3 GB). Production runs
on a 2 vCPU / 4 GB / 40 GB NVMe VPS for about €4 a month.

Install Docker on the server:

```bash
curl -fsSL https://get.docker.com | sh
```

## 3. Configure and start

Copy the project to the server (for example with `scp -r nazoratchi root@YOUR_SERVER_IP:~`), then:

```bash
cd ~/nazoratchi
cp .env.example .env
nano .env           # set BOT_TOKEN and POSTGRES_PASSWORD (also inside DATABASE_URL)
docker compose up -d --build
docker compose logs -f bot   # you should see "Start polling"
```

### Or test on a Windows computer (free, no server)

Good for trying the bot before paying for a server. It only works while the computer is on.

1. Install [Docker Desktop](https://www.docker.com/products/docker-desktop/) and start it (it may ask to enable WSL 2 and restart).
2. Open the project folder, then in the address bar type `powershell` and press Enter.
3. Create the settings file:
   ```powershell
   copy .env.example .env
   notepad .env
   ```
   In Notepad set `BOT_TOKEN`, change `POSTGRES_PASSWORD` (and the same password inside `DATABASE_URL`), then save.
4. Start it: `docker compose up -d --build`, and check the log with `docker compose logs -f bot`.
5. Stop it any time with `docker compose down` (stored data is kept).

## 4. Try it

1. Open your bot in Telegram, press **Start** and choose the language. Right after that, once, the bot says
   that messages are not kept (🔒) and asks the age range (one tap, can be skipped). Then the home card.
2. Send the bot any file or link: it checks it.
3. Tap **🛡 Avtomatik himoyani yoqish**: the plans (paid mode) or how to connect (free mode or after paying).
   Connect the bot in **Settings → My Account → Chat Automation**; the bot replies "Ulandi!", shows the status
   card and asks to pin its chat.
4. Test it from another account: send the account a file named `test.apk`; the warning comes at once.
5. For groups: in @BotFather → Bot Settings → **Allow Groups** must be on (the default), and **Group Privacy**
   must be turned off (`/setprivacy` → your bot → **Disable**), so the bot sees files in groups without admin
   rights. The change applies to groups the bot joins afterwards: remove and re-add it in older groups. The bot
   logs at start-up whether group privacy is on.

## Mini App domain (optional)

The connect-guide Mini App and the payment callbacks need HTTPS. A free domain takes 3 minutes with DuckDNS:
sign in at https://www.duckdns.org, add a subdomain, put the server's IP in "current ip" and press "update ip".
Then in `.env` set `PUBLIC_DOMAIN=your-name.duckdns.org` and `COMPOSE_PROFILES=https`, and run
`docker compose up -d --build`. Check: `https://your-name.duckdns.org/app/connect` opens a page in a browser.

## Turning payments on
Card transfer only (fastest start): in `~/nazoratchi/.env` set `CARD_NUMBER`, `CARD_HOLDER` and
`ADMIN_USER_IDS` (send /id to the bot to get yours), then `docker compose up -d --build`. No domain needed.

Payme / Click:
1. Register as YaTT or MChJ and sign merchant contracts: Payme Business (business.payme.uz) and/or Click
   (merchant.click.uz). Ask them for a "Merchant API" (Payme) / "SHOP-API" (Click) connection.
2. Buy a domain (or a subdomain of one you have) and add a DNS **A record → YOUR_SERVER_IP**.
3. In the cabinets set:
   - Payme: endpoint `https://YOUR_DOMAIN/pay/payme`, account field **`order_id`**.
   - Click: Prepare URL and Complete URL both `https://YOUR_DOMAIN/pay/click`.
4. On the server, edit `~/nazoratchi/.env` (never paste keys into a chat): `PUBLIC_DOMAIN`,
   `COMPOSE_PROFILES=https`, the Payme and/or Click keys, `FREE_USER_IDS`, `SUPPORT_USERNAME`
   (see `.env.example`). Test first with Payme's test key and `PAYME_TEST=true` (test.paycom.uz).
5. `docker compose up -d --build`. Caddy gets the HTTPS certificate by itself within a minute. Check:
   `curl https://YOUR_DOMAIN/pay/health` → `ok`. Ports 80/443 are opened by Docker itself (Docker's published
   ports are not filtered by ufw), so nothing to change in the firewall.

## Day-to-day operation

| Task | Command |
|---|---|
| See logs | `docker compose logs -f bot` |
| Restart | `docker compose restart bot` |
| Update after code changes | `git pull` (or upload the new files), then `docker compose up -d --build` |
| Back up the database | `docker compose exec db pg_dump -U nazoratchi nazoratchi > backup.sql` |

### What the database keeps

PostgreSQL runs in the `db` container; its files live in the Docker volume `nazoratchi_pgdata` on the
server, so they survive restarts and updates.

- `users`: Telegram id, username, first and last name, Telegram app language and chosen bot language
  (`lang`), Premium, birthday (only if the user shows it to everyone in Telegram), age range (if they
  answered), `source` (from links like `t.me/<bot>?start=instagram`), device, free checks used this month,
  how many files/links were checked and dangers found, subscription, first start and last activity.
- `business_connections`: which account is connected and whether it is on.
- `groups`: groups the bot is in, who added it (they pay), whether it is an admin there, counts.
- `file_checks`: antivirus verdicts by Telegram's file content id (no file, no name, no sender).
- `orders`: plans bought and their payments. `media_cache`: Telegram ids of uploaded videos.

No message text or file is kept.

See the newest users:

```bash
docker compose exec db psql -U nazoratchi nazoratchi -c "SELECT id, username, first_name, last_name, lang, age_range, is_premium, source, created_at, last_seen_at FROM users ORDER BY created_at DESC LIMIT 20;"
```

### Open the database from your computer (DBeaver)

The database port is open only on the server itself (`127.0.0.1:5432`), never to the internet, so
DBeaver reaches it through SSH:

1. Install [DBeaver Community](https://dbeaver.io/download/), then **Database → New Database
   Connection → PostgreSQL**. Let it download the driver when it asks.
2. **Main** tab: Host `localhost`, Port `5432`, Database `nazoratchi`, Username `nazoratchi`,
   Password: the `POSTGRES_PASSWORD` value from the server's `.env`
   (`grep POSTGRES_PASSWORD ~/nazoratchi/.env`).
3. **SSH** tab: tick **Use SSH Tunnel**. Host `YOUR_SERVER_IP`, Port `22`, User `root`,
   Authentication **Password**, and the root password.
4. **Test Connection**, then **Finish**. The tables are under `nazoratchi → Schemas → public → Tables`.

Without DBeaver, a tunnel from PowerShell works too: `ssh -L 5433:127.0.0.1:5432 root@YOUR_SERVER_IP`,
then connect any tool to `localhost:5433` while that window stays open.

Look, don't edit: changing rows by hand can confuse the bot. Back up first if you must.

Keep `.env` safe and back it up separately.

## Protecting the server

`deploy/harden.sh` does the usual protection in one go and is safe to run again:

1. adds your PC's SSH key (upload it first as `/root/pc_key.pub`),
2. turns the firewall on with only SSH open. The bot asks Telegram for updates itself, so it needs no
   open port, and the database listens only on the server itself. If the bot loses its network with the
   firewall on, the script turns the firewall off again and says so,
3. installs security updates automatically every day,
4. backs the database up every night into `/root/backups`, keeping 14 days (`deploy/backup.sh`).

Afterwards, once `ssh root@YOUR_SERVER_IP` logs in without asking for a password,
`bash deploy/harden.sh --keys-only` turns password login over SSH off. The hosting provider's web console still
accepts the password, and the top of the script shows how to undo each step.

From Windows PowerShell:

```powershell
ssh-keygen -t ed25519            # press Enter three times
scp "$env:USERPROFILE\.ssh\id_ed25519.pub" root@YOUR_SERVER_IP:/root/pc_key.pub
```

On the server: `bash /root/nazoratchi/deploy/harden.sh`. Then, from a new PowerShell window,
`ssh root@YOUR_SERVER_IP` must log in without a password; only then, on the server,
`bash /root/nazoratchi/deploy/harden.sh --keys-only`. In DBeaver's SSH tab switch Authentication to
**Public Key** with the private key `C:\Users\<you>\.ssh\id_ed25519`.

Copy a backup to your PC now and then, because a backup on the same server doesn't survive losing the
server: `scp root@YOUR_SERVER_IP:/root/backups/nazoratchi-DATE.sql.gz .`

## Development

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
pytest                      # runs on SQLite
TEST_DATABASE_URL=postgresql+asyncpg://user:pass@localhost/db pytest   # runs on PostgreSQL
```

After changing `bot/db/models.py`, create a migration:
`alembic revision --autogenerate -m "describe change"`.
