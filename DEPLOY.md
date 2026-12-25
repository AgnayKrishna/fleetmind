# Deploying FleetMind

## Photo storage

Delivery photos go to a private S3-compatible bucket (Cloudflare R2, Backblaze B2, Scaleway, AWS). Without one they stay on
the server's disk, and Render's free plan wipes that disk at every deploy, restart and sleep.

**Not tried with a real account yet.** The tests use a fake S3 store, so run the check below before real use.

1. Create a bucket in the EU and keep it private. On Cloudflare R2: *Create bucket* > *Specify jurisdiction* > EU.
2. Create an access key that can read, write, list and delete in this bucket only.
3. Set all five variables on the server. If only some are set, photos are refused, not saved to the disk.

| Variable | Value |
|---|---|
| `S3_ENDPOINT` | The provider's address without the bucket name. R2 in the EU: `https://<account id>.eu.r2.cloudflarestorage.com` |
| `S3_REGION` | `auto` for R2, otherwise the region in the address, such as `eu-north-1` |
| `S3_BUCKET` | The bucket's name |
| `S3_KEY_ID` | The access key's id |
| `S3_SECRET` | The access key's secret. Never put it in git |

**Check it.** This saves, reads, lists and deletes a small test file, opens it with a signed link, and makes sure a stranger
can't read it:

    python -m backend.storage check

**Move photos that are already on the disk.** Run this on the server that has them. The first command only counts; the second
one moves them, and deletes a local file only after its copy was read back:

    python -m backend.photos move
    python -m backend.photos move --yes

These commands use the variables of the terminal they run in. To use a `.env` file, put `python -m dotenv run --` in front:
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
delete in FleetMind stays in the backups for about 8 weeks, and comes back with a restore (see Data retention).

### Turn it on

Set `BACKUP_ENABLED` to `1` on the server and restart it. Without a bucket the backups land on the app's own disk and are
lost together with it; FleetMind warns about that.

| Setting | Meaning |
|---|---|
| `BACKUP_ENABLED` | `1`: the app makes a backup every day |
| `BACKUP_HOUR` | From this hour on, UTC. Default 2. A missed one is made when the app runs again |
| `BACKUP_KEEP_DAILY`, `BACKUP_KEEP_WEEKLY` | Default 14 and 8 |
| `BACKUP_S3_ENDPOINT`, `BACKUP_S3_REGION`, `BACKUP_S3_BUCKET`, `BACKUP_S3_KEY_ID`, `BACKUP_S3_SECRET` | Better: a separate bucket, at another provider or with another key. Without them the photos' bucket (`S3_...`) is used, under `backups/` |

Use a bucket for one FleetMind only: a test server with the same bucket would mix its backups in.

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

## Errors, health check and status page

Nothing to set up.

**Health check.** `/api/health` asks the database and answers `{"ok": true}`, or `503` if there is no answer within 3 seconds.
Render and Railway already use it (`render.yaml`, `railway.json`). Only the database counts, so a map provider, Claude or
Telegram being down never makes the host restart the app. Render does restart it while the database is down for longer; the app
then starts again once the database is back.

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

## GPS trackers

Only live companies use GPS. A simulation company never takes GPS data, and a live company never shows a made-up position.
Everything here is off until it is set up.

**Not verified with a real account or device yet:** Mapon was built from its [API docs](https://mapon.com/api/) and tested
with made-up replies, Teltonika with the sample packets from its wiki. Try one vehicle first and compare the map with where
it really is. Check speed, mileage and ignition too: Mapon's docs don't give the units or the ignition format clearly.

### Settings on the web server

| Setting | Meaning |
|---|---|
| `TRACKER_KEY_SECRET` | Encrypts the companies' Mapon keys in the database. Without it, connecting Mapon is off. |
| `TRACKER_GATEWAY_SECRET` | Shared with the Teltonika gateway, at least 32 characters. Without it, the gateway's route answers 404. |

Make them with:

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

All its settings and how to set up a device: [backend/trackers/README.md](backend/trackers/README.md). Then the company admin
adds each device's IMEI in Settings, GPS trackers. Data from an unknown IMEI is refused, and the device sends it again later.

### When a vehicle shows "No signal since ..."

Counted from its last good position: 15 minutes; 1 hour if it stands still and the tracker doesn't report ignition; 25 hours if
the ignition is off, because parked devices report rarely; at once if its tracker is disconnected.

### Location history

Each company chooses how many days to keep (90 by default). Older positions are deleted every night, see Data retention.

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

## Telegram bot

Off until it is set up; FleetMind runs normally without it. One bot serves every company.

**Not tried with a real bot yet.** It was built from the [Bot API docs](https://core.telegram.org/bots/api) and tested with a
fake Telegram. Try it with one driver first. The Latvian and Russian texts still need a check by a native speaker.

1. Make a bot with [@BotFather](https://t.me/BotFather).
2. Set these on the server and restart it:

| Setting | Meaning |
|---|---|
| `TELEGRAM_ENABLED` | `1` |
| `TELEGRAM_BOT_TOKEN` | The token from BotFather. Never put it in git |
| `TELEGRAM_WEBHOOK_SECRET` | 32 to 256 letters, digits, `-` or `_`. Without it every message is refused |
| `TELEGRAM_BOT_USERNAME` | Optional: the bot's name, so the driver page can open it with the code filled in |

3. Tell Telegram where FleetMind is. Run this once, with the same settings in the environment:

```
python -m backend.telegram_bot connect https://<your FleetMind>
```

**Connecting.** A driver opens the driver page, Telegram, and gets a code. An admin can also make one in Settings, Users and
roles. A code works once, for 15 minutes; after 6 wrong codes a chat waits up to 15 minutes. Codes that weren't used are
forgotten at a restart; connected chats stay connected.

**Disconnecting.** Disabling a user, changing their role or vehicle, or Disconnect Telegram works at once.

**Live location** only counts for a live company, and only for a vehicle without a GPS tracker of its own.
