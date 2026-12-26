# Running FleetMind on a server

For the owner. The steps are in the order you need them.

1. [Before you start](#before-you-start)
2. [The database](#the-database)
3. [The host: Render or Railway](#the-host)
4. [The first sign-in](#the-first-sign-in)
5. [The first real company](#the-first-real-company)
6. [Photo storage](#photo-storage)
7. [Backup and restore](#backup-and-restore)
8. [GPS trackers](#gps-trackers)
9. [Telegram bot](#telegram-bot)
10. [Data retention](#data-retention)
11. [Errors, health check and status page](#errors-health-check-and-status-page)
12. [All settings](#all-settings)

## Before you start

**Don't track real drivers yet.** A lawyer must first check the texts in [legal/](legal/README.md) and the periods in
[Data retention](#data-retention).

You need:

- the code on GitHub, and an account at Render or Railway
- a PostgreSQL database in the EU
- a private file bucket in the EU for photos and backups
- a password manager for the keys and passwords. Never put them in git, in a chat or in an e-mail.

Run **one copy** of the app. Only the newest copy saves; an older one refuses changes.

A setting (environment variable) is a name and a value that you enter in the host's dashboard. On your own PC they can go into a
file named `.env` in the project folder. A setting that is already there wins over `.env`.

## The database

**Always set `DATABASE_URL` on a server.** Without it FleetMind uses a file on the server's disk, and hosts can wipe that disk at
every deploy. Then all companies, orders and invoices are gone.

1. Make a new, empty PostgreSQL database **in the EU**. At Render or Railway, use the same region as the app.
2. Put its address into `DATABASE_URL` on the app. Addresses that start with `postgres://` or `postgresql://` both work.
3. Start the app.

Render's free PostgreSQL stops 30 days after you make it, and has no backups. Use a paid one for real data.
([Render free plan](https://render.com/docs/free))

**Migrations** (changes to the tables) run by themselves each time the app starts. In PostgreSQL they happen completely or not at
all. By hand, with the same `DATABASE_URL`:

```
python -m backend.migrate
```

Make a [backup](#backup-and-restore) before you install a new version. There is no command that goes back to an older version of
the tables: you go back by restoring a backup.

## The host

Both hosts need the same settings. Enter these before the first start:

| Setting | Value |
|---|---|
| `DATABASE_URL` | The database's address |
| `AGENT_MODE` | `rules`. Or `api`, with `ANTHROPIC_API_KEY`, to use Claude for exceptions |
| `PUBLIC_DEMO` | `1` |
| `FLEETMIND_PW_SUPER` | A long password of your own for the account `super` |

The host sets `PORT` itself. The app also serves the dashboard and the driver page, so no second website is needed.

### Render

The file `render.yaml` can set up everything, but **not for real data**: it uses the free plan and names no region, and Render then
picks Oregon in the USA. A region can't be changed later ([Blueprint reference](https://render.com/docs/blueprint-spec)). It also
makes no database. So for real use, make a web service by hand:

1. Make the PostgreSQL database first, in the region Frankfurt.
2. Make a new web service from your GitHub repository. Language: Python. Region: **Frankfurt**. Choose a paid plan: a free one goes
   to sleep after 15 minutes without visitors, and then nothing runs, no GPS and no backup.
3. Build command: `pip install -r requirements.txt`
4. Start command: `uvicorn backend.app:app --host 0.0.0.0 --port $PORT`
5. Health check path: `/api/health`
6. Enter the settings above. For `DATABASE_URL` take the database's internal address.
7. Deploy, and open the address that Render gives you.

For a public demo with made-up data, `render.yaml` is enough: New > Blueprint, then connect the repository. Render asks for the
passwords and the bucket settings.

### Railway

The repository has a `railway.json` with the start command and the health check. **Don't rely on it:** Railway is ending support for
this kind of file, and its docs no longer list the builder named in it (`NIXPACKS`)
([config as code](https://docs.railway.com/config-as-code/reference)). Check these values in the service's settings:

1. Make a new project from your GitHub repository.
2. Add a PostgreSQL database to the project.
3. In the settings of **both** services, choose the region **EU West** (Amsterdam)
   ([regions](https://docs.railway.com/deployments/regions)).
4. Start command: `uvicorn backend.app:app --host 0.0.0.0 --port $PORT`. Health check path: `/api/health`.
5. Enter the settings above in the app's variables. `DATABASE_URL` can point to the database: `${{Postgres.DATABASE_URL}}`, where
   `Postgres` is the name of the database service.
6. Under Networking, generate a domain, and open it.

### Another host

`Procfile` has the start command for hosts that read it. You need Python 3.11 or newer. If the host is not Render or Railway,
**set `PUBLIC_DEMO` to `1` yourself**, or the public demo passwords work. If its proxy puts the visitor's address somewhere other
than the end of `X-Forwarded-For`, set `CLIENT_IP_HEADER`. Otherwise the limit on wrong sign-ins counts the wrong address.

## The first sign-in

At the first start FleetMind makes a demo company with 30 made-up vehicles, and five accounts:

| Username | Role | Setting for the password |
|---|---|---|
| `super` | Super admin (you) | `FLEETMIND_PW_SUPER` |
| `admin` | Admin of the demo company | `FLEETMIND_PW_ADMIN` |
| `employee` | Dispatcher in the demo company | `FLEETMIND_PW_EMPLOYEE` |
| `driver` | Driver in the demo company | `FLEETMIND_PW_DRIVER` |
| `driver2` | Driver in the demo company | `FLEETMIND_PW_DRIVER2` |

- Their standard passwords are public on GitHub. With `PUBLIC_DEMO`, and always on Render and Railway, those don't work. An
  account whose setting is empty can't sign in, and the log at the start names the missing settings.
- For a server with real companies, `FLEETMIND_PW_SUPER` is enough.
- **The setting wins.** At every start it replaces the saved password. To change the password of `super`, change the setting and
  restart. A change made in the app lasts only until the next start.
- **View as guest** on the sign-in page is always there. Guests see only the demo company, without money, and can't change
  anything.

After 10 wrong tries in 5 minutes, from one address or for one username, sign-in waits.

## The first real company

1. Sign in as `super`. Open **Companies** and press **New company**.
2. Type the name. Under **Fleet** choose **Its own vehicles (starts empty)**. That is a live company, with real GPS. **Sample fleet,
   to try things out** makes a simulation. This can't be changed later.
3. Press **Create company**. Then type the name and username of its first admin, and press **Create admin**.
4. The **temporary password is shown once**. Give it to that person yourself.
5. The admin signs in, chooses their own password, and goes through **Set up your company**. The steps are in the
   [admin guide](guides/admin.md).

If an admin is locked out: **Companies**, **Reset password**. You can't add other users or change anything else in a company; its
admin does that. **View** shows you a company read only, and the company sees that visit in its activity log.

## Photo storage

Delivery photos go to a private S3-compatible bucket (Cloudflare R2, Backblaze B2, Scaleway, AWS). Without one they stay on
the server's disk, and Render's free plan wipes that disk at every deploy, restart and sleep.

**Not tried with a real account yet.** The tests use a fake S3 store, so run the check below before real use.

1. Create a bucket in the EU and keep it private. On Cloudflare R2: *Create bucket* > *Specify jurisdiction* > EU.
2. Create an access key that can read, write, list and delete in this bucket only.
3. Set all five settings on the server: `S3_ENDPOINT`, `S3_REGION`, `S3_BUCKET`, `S3_KEY_ID`, `S3_SECRET`
   (see [All settings](#photos-and-backups)). If only some are set, photos are refused, not saved to the disk.

**Check it.** This saves, reads, lists and deletes a small test file, opens it with a signed link, and makes sure a stranger
can't read it:

    python -m backend.storage check

**Move photos that are already on the disk.** Run this on the server that has them. The first command only counts; the second
one moves them, and deletes a local file only after its copy was read back:

    python -m backend.photos move
    python -m backend.photos move --yes

These commands use the settings of the terminal they run in. To use a `.env` file, put `python -m dotenv run --` in front:
`python -m dotenv run -- python -m backend.storage check`. Render's free plan has no shell, so run the check on your own
computer with the same five values.

**Who can open a photo.** The company's admin and dispatchers. FleetMind checks this, then gives the browser a link to that one
photo for 5 minutes. Anyone who gets the link can open the photo until then. The bucket needs no CORS settings.

Sources: [Render free plan](https://render.com/docs/free), [R2 data location](https://developers.cloudflare.com/r2/reference/data-location/)

## Backup and restore

**Off until you set it up. Not tried with a real bucket or the live database yet:** it was tested with a fake bucket, SQLite and
a local PostgreSQL. Do the drill below once before real use.

| | |
|---|---|
| In a backup | Every table of the database, from one moment: companies, orders, invoices, settings, users (passwords only as hashes) |
| Not in it | **Photos** (only the list of them), who is signed in (everyone signs in again), the server's settings and keys |
| Kept | The newest of each of the last 14 days and of each of the last 8 weeks. Old ones go only after a new one was read back and checked |

A backup holds personal data and is not encrypted by FleetMind, so the bucket must be private and in the EU. Data that you
delete in FleetMind stays in the backups for about 8 weeks, and comes back with a restore (see [Data retention](#data-retention)).

### Turn it on

Set `BACKUP_ENABLED` to `1` on the server and restart it. Without a bucket the backups land on the app's own disk and are
lost together with it; FleetMind warns about that.

Better: a separate bucket for the backups, at another provider or with another key, in the five `BACKUP_S3_...` settings. Without
them the photos' bucket (`S3_...`) is used, under `backups/`. Use a bucket for one FleetMind only: a test server with the same
bucket would mix its backups in.

**Or as a cron job**, with `BACKUP_ENABLED` not set. The job needs the same `DATABASE_URL` and bucket settings as the app, and
ends with an error code if the backup failed:

```
15 2 * * * cd /srv/fleetmind && .venv/bin/python -m dotenv run -- .venv/bin/python -m backend.backup create
```

**By hand**, for example before a big change:

```
python -m backend.backup create
python -m backend.backup list
python -m backend.backup check
```

### Restore

You need the same `TRACKER_KEY_SECRET` as before. It is not in the backup; without it every company has to enter its Mapon key
again. Everything after the last backup is lost.

1. Stop the app.
2. Make a **new, empty** PostgreSQL database in the EU. A database with anything in it is refused. Keep the old one for now.
3. Restore. The bucket settings must be set in the same terminal. Use a name from `list`, or `latest`:

   ```
   export RESTORE_DATABASE_URL="postgresql://<the new database>"
   python -m backend.backup restore latest
   ```

   It must say `row counts and checksums are right`. If it says `FAILED`, make another empty database and try again.
4. Set `DATABASE_URL` on the server to the new database, and start the app. Don't start it before step 3 is done.
5. Sign in, and compare the newest orders and invoices with what you know. **Invoices made after the backup are gone and their
   numbers will be given out again**: before anyone makes a new invoice, look up which ones customers already have.

A backup file you downloaded yourself: `python -m backend.backup restore --file <path>`.

### Restore drill

Do this now, then every three months. It runs on your own computer and doesn't touch the live database. In PowerShell, in the
project folder, with the bucket settings in `.env`:

```
$env:RESTORE_DATABASE_URL = "sqlite:///drill.db"
python -m dotenv run -- python -m backend.backup restore latest
$env:FLEETMIND_NO_DOTENV = "1"; $env:AGENT_MODE = "rules"; $env:DATABASE_URL = "sqlite:///drill.db"
python -m uvicorn backend.app:app --port 8001
```

Open http://localhost:8001, sign in and look at the orders. `FLEETMIND_NO_DOTENV` keeps the copy from using your real keys,
so it sends no Telegram messages. Stop it with Ctrl+C, delete the copy (it holds real customer data) and close the window:

```
Remove-Item drill.db*
```

This tests the backup and the steps. Once, also restore into a new, empty PostgreSQL database at your host.

### Photos

**FleetMind does not back up photos.** They are only in the bucket (or on the disk). Turn on object versioning at your storage
provider if it has it, or copy the bucket regularly to another one, for example with `rclone sync`. Versioning helps against
deleted photos, not against losing the account or the provider; a copy elsewhere does. After a restore, photos show again as
long as the same photo bucket is set.

## GPS trackers

Only live companies use GPS. A simulation company never takes GPS data, and a live company never shows a made-up position.
Everything here is off until it is set up.

**Not verified with a real account or device yet:** Mapon was built from its [API docs](https://mapon.com/api/) and tested
with made-up replies, Teltonika with the sample packets from its wiki. Try one vehicle first and compare the map with where
it really is. Check speed, mileage and ignition too: Mapon's docs don't give the units or the ignition format clearly.

### Two secrets on the web server

`TRACKER_KEY_SECRET` is needed for Mapon, `TRACKER_GATEWAY_SECRET` for Teltonika. Make them with:

```
python -c "import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Keep a copy of `TRACKER_KEY_SECRET` somewhere safe, but not next to the database backups. If it is lost, every company has
to enter its Mapon key again. To change it, set `new,old`: new keys are encrypted with the first, both can be read. A key
stays encrypted with the old secret until the company enters it again, so keep the old one until then.

### Mapon

Nothing more to install. The company admin enters the API key in Settings, GPS trackers, and matches the vehicles. FleetMind
asks Mapon once a minute per company, and less often after errors.

### Teltonika

The devices send plain TCP, which a web host such as Render can't accept. Run the gateway on a small server of its own; it
passes the data on over HTTPS:

```
FLEETMIND_URL=https://<your FleetMind>/api/trackers/gateway
TRACKER_GATEWAY_SECRET=<the same secret as on the web server>
ALLOWED_IMEIS=<your devices>
python -m backend.trackers.teltonika_gateway
```

How to set up the gateway and a device: [backend/trackers/README.md](backend/trackers/README.md). Then the company admin
adds each device's IMEI in Settings, GPS trackers. Data from an unknown IMEI is refused, and the device sends it again later.

### When a vehicle shows "No signal since ..."

Counted from its last good position: 15 minutes; 1 hour if it stands still and the tracker doesn't report ignition; 25 hours if
the ignition is off, because parked devices report rarely; at once if its tracker is disconnected.

### Location history

Each company chooses how many days to keep (90 by default). Older positions are deleted every night, see
[Data retention](#data-retention).

## Telegram bot

Off until it is set up; FleetMind runs normally without it. One bot serves every company.

**Not tried with a real bot yet.** It was built from the [Bot API docs](https://core.telegram.org/bots/api) and tested with a
fake Telegram. Try it with one driver first. The Latvian and Russian texts still need a check by a native speaker.

1. Make a bot with [@BotFather](https://t.me/BotFather).
2. Set `TELEGRAM_ENABLED`, `TELEGRAM_BOT_TOKEN` and `TELEGRAM_WEBHOOK_SECRET` on the server, and `TELEGRAM_BOT_USERNAME` if you
   like (see [All settings](#telegram)). Restart it.
3. Tell Telegram where FleetMind is. Run this once, with the same settings in the environment:

```
python -m backend.telegram_bot connect https://<your FleetMind>
```

**Connecting.** A driver opens the driver page, Telegram, and gets a code. An admin can also make one in Settings, Users and
roles. A code works once, for 15 minutes; after 6 wrong codes a chat waits up to 15 minutes. Codes that weren't used are
forgotten at a restart; connected chats stay connected.

**Disconnecting.** Disabling a user, changing their role or vehicle, or Disconnect Telegram works at once.

**Live location** only counts for a live company, and only for a vehicle without a GPS tracker of its own.

**A dispatcher's message to a driver** shows on the driver page only. The bot doesn't pass it on.

## Data retention

FleetMind deletes old data by itself, once a day after 03:00 UTC, and again if it failed. Nothing to set up. Two running copies of
the app don't get in each other's way. `RETENTION_ENABLED=0` turns it off; then nothing old is deleted.

| Data | Kept |
|---|---|
| Location history | 90 days, or what the company chose (1 to 365) |
| Network addresses of sign-ins | 90 days |
| Delivery photos, with the receiver's name and the delivery note | 365 days after the delivery |
| Activity log, decision log, report figures, list of AI calls | 365 days |
| Orders, invoices, fuel card and mileage rows, user accounts | Not deleted automatically |

**These periods need a lawyer's check before real drivers are tracked.** They are in one place: `PERIODS` in `backend/retention.py`.

**On request.** The company admin downloads all data of the company or of one driver, and deletes a driver, in Settings, Data and
privacy. FleetMind staff disable and then delete a company on the Companies page; its admin should download the data first.
Deleting a driver keeps orders, invoices and delivery photos, without the driver's name. A nickname or a misspelled or declined
form of the name that somebody typed into a text is not found: search for those by hand. The driver's delivery photos may show
the driver.

**Backups keep deleted data for about 8 weeks more** (`BACKUP_KEEP_DAILY`, `BACKUP_KEEP_WEEKLY`). Backups you copied somewhere else,
and versions kept by the photo bucket, are yours to delete. **After a restore, deleted people and companies are back:** delete them
again. The newer activity log is lost with the old database, so keep your own list of deletion dates and usernames.

## Errors, health check and status page

Nothing to set up.

**Health check.** `/api/health` asks the database and answers `{"ok": true}`, or `503` if there is no answer within 3 seconds.
Only the database counts, so a map provider, Claude or Telegram being down never makes the host restart the app. Render does
restart it while the database is down for longer; the app then starts again once the database is back.

**Status page.** Sign in as the super admin and open Companies: database, schema version, photo storage, last backup, outside
services, every company, memory, and the last 50 errors. It asks outside services nothing; it shows how their last real requests
went. Errors and times start again with every restart. Memory is only shown on Linux.

**Logs.** One line per event on stdout, which the host collects. An error has its kind, the route's pattern, the place in the code
and a request number, never its own text, what people typed, or addresses of visitors:

```
2026-12-24T10:00:00Z ERROR backend.web_security: a request failed | OperationalError at backend/db.py:790 _sync | request 1a2b3c4d POST /api/orders
```

A user who meets such an error sees the same number, so search the log for it. Company ids are in the log, and they come from the
company's name. The Teltonika gateway also logs devices' IMEIs and network addresses.

**Secrets in git.** `python scripts/scan_secrets.py` looks through the files and the whole git history for keys and passwords. It
says where and what kind, never the value, and never opens `.env`.

## All settings

Every setting the code reads. "Needed" means needed on a server with real data. A setting takes effect at the next start.

### The basics

| Name | Needed? | Default | What it does |
|---|---|---|---|
| `DATABASE_URL` | Needed | A SQLite file, `backend/fleetmind.db` | The database's address |
| `AGENT_MODE` | Needed | `auto` | `rules`, `api`, `auto` or `claude`: who answers, see [README](README.md#how-decisions-are-made) |
| `PUBLIC_DEMO` | Needed, except on Render and Railway | Off | `1`: hides the demo passwords and makes the public ones useless |
| `FLEETMIND_PW_SUPER` | Needed | A public password, refused on a public server | Password of `super` |
| `FLEETMIND_PW_ADMIN`, `FLEETMIND_PW_EMPLOYEE`, `FLEETMIND_PW_DRIVER`, `FLEETMIND_PW_DRIVER2` | Optional | As above | Passwords of the accounts in the demo company |
| `PORT` | Set by the host | None | Used in the start command, not by the code |
| `DEMO_KEY` | Optional | Off | An extra password for every change, for a shared demo. `share.bat` sets it. Leave it empty for real use |
| `CLIENT_IP_HEADER` | Optional | Render: `cf-connecting-ip`. Railway: `x-real-ip`. Others: the end of `X-Forwarded-For` | The header with the visitor's address |
| `RENDER`, `RAILWAY_PROJECT_ID` | Set by the host | None | How FleetMind knows it is on Render or Railway. Don't set them |

### Sign-in and limits

| Name | Needed? | Default | What it does |
|---|---|---|---|
| `LOGIN_FAILS_PER_WINDOW` | Optional | 10 | Wrong sign-ins allowed per address and per username |
| `LOGIN_WINDOW_S` | Optional | 300 | In how many seconds they are counted |
| `GUEST_LOGINS_PER_MIN` | Optional | 60 | Guest visits per minute from one address |
| `TILE_RATE_PER_MIN` | Optional | 600 | TomTom map images per minute for one address |
| `ALLOWED_ORIGINS` | Optional | localhost and FleetMind's own demo sites | Other websites that may show the TomTom map through this server, with commas. The app's own pages always may |

### Claude

| Name | Needed? | Default | What it does |
|---|---|---|---|
| `ANTHROPIC_API_KEY` | For `api` | None | The key for the paid API. Without it the rules decide |
| `AI_DAILY_CAP_USD` | Optional | 1.00 | The most each company can spend a day, in dollars. A company can choose less |
| `AI_CALL_TIMEOUT_S` | Optional | 20 | Seconds to wait for one answer |
| `AI_TOTAL_TIMEOUT_S` | Optional | 30 | Seconds for one question with its second try |
| `AI_BREAKER_FAILS`, `AI_BREAKER_S` | Optional | 3 and 300 | After so many failures in a row, a company's questions stop for so many seconds |
| `API_ORCHESTRATOR_MODEL` | Optional | `claude-sonnet-5-5` | The API model for decisions |
| `API_SPECIALIST_MODEL` | Optional | `claude-haiku-5-5` | The API model for order messages |
| `API_MAX_TOKENS` | Optional | 2048 | The longest answer |
| `API_EFFORT` | Optional | `low` | How much the model thinks. Empty for a model without this choice |
| `API_PRICE_ORCHESTRATOR_IN`, `API_PRICE_ORCHESTRATOR_OUT`, `API_PRICE_SPECIALIST_IN`, `API_PRICE_SPECIALIST_OUT` | Optional | From the list in `backend/llm.py` | Dollars per million tokens. Only if that list is out of date |
| `ORCHESTRATOR_MODEL`, `SPECIALIST_MODEL` | Optional | `sonnet` and `haiku` | The models with Claude Code (`auto`, `claude`) |
| `CLAUDE_PATH` | Optional | Found by itself | Where the `claude` program is |
| `CLAUDE_TIMEOUT` | Optional | 60 | Seconds to wait for Claude Code |
| `LOCALAPPDATA` | Set by Windows | None | Helps to find Claude Code. Don't set it |

### Routes and map

| Name | Needed? | Default | What it does |
|---|---|---|---|
| `TOMTOM_API_KEY` | Optional | None | Truck routes, live traffic and the TomTom map. Without any key, routes have no truck limits |
| `HERE_API_KEY` | Optional | None | Truck routes, when TomTom doesn't answer |
| `ROUTING_PROVIDER` | Optional | The first one with a key | `tomtom`, `here` or `osrm`: which one is asked first |
| `TOMTOM_DAILY_LIMIT` | Optional | 600 | Routes per day. 0 = don't use |
| `TOMTOM_TILES_DAILY_LIMIT` | Optional | 6000 | Map images per day. 0 = don't use |
| `HERE_DAILY_LIMIT` | Optional | 150 | Routes per day. 0 = don't use |
| `ROUTE_CACHE` | Optional | `backend/route_cache.json` | The file with saved routes |

### Photos and backups

| Name | Needed? | Default | What it does |
|---|---|---|---|
| `S3_ENDPOINT` | Needed | None | The provider's address without the bucket name. R2 in the EU: `https://<account id>.eu.r2.cloudflarestorage.com` |
| `S3_REGION` | Needed | None | `auto` for R2, otherwise the region in the address, such as `eu-north-1` |
| `S3_BUCKET` | Needed | None | The bucket's name |
| `S3_KEY_ID`, `S3_SECRET` | Needed | None | The access key's id and its secret |
| `PHOTO_DIR` | Optional | `backend/photos` | The folder for photos when there is no bucket |
| `BACKUP_ENABLED` | Needed, or a cron job | Off | `1`: a backup every day |
| `BACKUP_HOUR` | Optional | 2 | From this hour on, UTC. A missed one is made when the app runs again |
| `BACKUP_KEEP_DAILY`, `BACKUP_KEEP_WEEKLY` | Optional | 14 and 8 | How many days and weeks of backups are kept |
| `BACKUP_S3_ENDPOINT`, `BACKUP_S3_REGION`, `BACKUP_S3_BUCKET`, `BACKUP_S3_KEY_ID`, `BACKUP_S3_SECRET` | Optional | The photos' bucket | A separate bucket for backups. All five or none |
| `BACKUP_DIR` | Optional | `backend/backups` | The folder for backups when there is no bucket |
| `RESTORE_DATABASE_URL` | Only for a restore | None | The new, empty database. Set it in the terminal, not on the server |
| `RETENTION_ENABLED` | Optional | On | `0`: nothing old is deleted |

### GPS on the web server

| Name | Needed? | Default | What it does |
|---|---|---|---|
| `TRACKER_KEY_SECRET` | For Mapon | None | Encrypts the companies' Mapon keys. Without it Mapon can't be connected |
| `TRACKER_GATEWAY_SECRET` | For Teltonika | None | Shared with the gateway, at least 32 characters. Without it the gateway's route answers 404 |

### GPS on the gateway's own server

| Name | Needed? | Default | What it does |
|---|---|---|---|
| `FLEETMIND_URL` | Needed | None | `https://<your FleetMind>/api/trackers/gateway` |
| `TRACKER_GATEWAY_SECRET` | Needed | None | The same as on the web server |
| `ALLOWED_IMEIS` | Set it | Every device | Your devices, with commas |
| `DEVICE_FAMILY` | Optional | `basic` | `basic`, `fmb` or `fmx6`: the kind of device |
| `GATEWAY_HOST`, `GATEWAY_PORT` | Optional | `0.0.0.0` and 5027 | Where the devices connect |
| `GATEWAY_MAX_CONNECTIONS`, `GATEWAY_MAX_PER_IP` | Optional | 500 and 50 | Most connections in all, and from one address |
| `GATEWAY_IDLE_S` | Optional | 900 | Closes a silent connection after so many seconds |

### Telegram

| Name | Needed? | Default | What it does |
|---|---|---|---|
| `TELEGRAM_ENABLED` | For the bot | Off | `1`: the bot is on |
| `TELEGRAM_BOT_TOKEN` | For the bot | None | The token from BotFather |
| `TELEGRAM_WEBHOOK_SECRET` | For the bot | None | 32 to 256 letters, digits, `-` or `_`. Without it every message is refused |
| `TELEGRAM_BOT_USERNAME` | Optional | None | The bot's name, so the driver page can open it with the code filled in |
| `TELEGRAM_SUMMARY_AT` | Optional | `18:00` | Time of the admin's daily summary, UTC, for companies that haven't chosen their own |

### Demo, sales list and tests

| Name | Needed? | Default | What it does |
|---|---|---|---|
| `SEED` | Optional | 7 | A number that decides how the made-up fleet looks |
| `GTM_LEADS`, `GTM_DRAFTS`, `GTM_STATE` | Optional | `gtm_leads.local.json`, `gtm_drafts.local.json` and `gtm_state.json` in `backend/` | Files of FleetMind's own sales list |
| `GTM_DEMO_URL` | Optional | FleetMind's demo page | The link in sales e-mail drafts |
| `FLEETMIND_NO_DOTENV` | Optional | Off | `1`: the app doesn't read `.env` |
