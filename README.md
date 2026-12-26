# FleetMind

FleetMind is a web app for road carriers in Latvia. It shows the trucks on a map, gives orders to trucks, watches driving
time, and asks a person when something is expensive or risky. The screens are in English, Latvian and Russian.

- **Dashboard** for the office: map, orders, approvals, fuel and service, reports, invoices, settings.
- **Driver page** (`driver.html`) for the phone: today's job, arrived, loaded, delivered, photos, problem, break.
- **Telegram bot** for drivers, and a daily summary for the company admin. Off until it is set up.

**It is not ready for real drivers yet.** See [What is not proven yet](#what-is-not-proven-yet).

Guides, one page each:

| | English | Latvian | Russian |
|---|---|---|---|
| Company admin | [admin](guides/admin.md) | [admin.lv](guides/admin.lv.md) | [admin.ru](guides/admin.ru.md) |
| Dispatcher | [dispatcher](guides/dispatcher.md) | [dispatcher.lv](guides/dispatcher.lv.md) | [dispatcher.ru](guides/dispatcher.ru.md) |
| Driver | [driver](guides/driver.md) | [driver.lv](guides/driver.lv.md) | [driver.ru](guides/driver.ru.md) |

Running it on a server: [DEPLOY.md](DEPLOY.md). Showing it to somebody: [DEMO.md](DEMO.md).

## Roles

One server can hold several companies. Each company sees only its own data. The server checks the role on every request.

| Role | Can do |
|---|---|
| Super admin (FleetMind staff) | Creates companies and their first admin, sees the server's status. Looks into a company read only, without prices or trip costs |
| Company admin | Everything in their company: approvals of any size, prices, invoices, settings, users |
| Dispatcher | Orders, messages to drivers, approvals up to the company's limit, Undo on their own trucks. No customer prices, no settings |
| Driver | Only the phone page of their own vehicle |
| Guest | Looks at the demo company, read only, without money |

## How decisions are made

1. **Rules find the possible options.** They check capacity, driving time (EU 561/2006) and electric range, then pick the best.
2. **Low risk is done at once**, for example giving a normal order to a free truck. It is listed under "AI activity". Many of
   these actions can be undone.
3. **High risk waits for a person** in "Needs you", for example moving an order from a broken truck to another one.
   Dispatchers decide up to the company's limit (€300 at first), the company admin decides the rest.
4. **"Ask me first"** makes a whole kind of action always wait for a person.

**Claude is only for exceptions:** a breakdown, an urgent order that conflicts with others, and order messages the rules can't
read completely. It can only choose from options the rules have checked. It can ask for an approval, but never remove one. Each
company has a daily limit in dollars. If Claude is off, slow, wrong or over the limit, the rules decide.

`AGENT_MODE` sets who answers:

| Value | Meaning |
|---|---|
| `rules` | Never asks Claude. Use this on a server, unless you pay for the API |
| `api` | Claude through the paid API (`ANTHROPIC_API_KEY`), for exceptions only |
| `auto` (default), `claude` | Claude Code on this computer with your own subscription. For a demo on your own PC. It also answers the chat |

## Live GPS or simulation

Each company is one of the two, and the top bar says which: **Live GPS** or **Simulation**.

- **Simulation:** 30 made-up vehicles drive by themselves. Orders, faults and prices are made up. The demo company is one.
- **Live:** the company's own vehicles, on the real clock. Positions come only from GPS: Mapon, Teltonika devices, or a driver's
  live location in Telegram. Without a signal the app says so and does not invent a position. People report what happened.

Routes come from TomTom or HERE if a key is set, otherwise from the public OSRM server, without truck limits or traffic. If
nothing answers, a route is a straight-line estimate and the app says so. Weather comes from Open-Meteo.

## Run it on a PC

You need Python 3.11 or newer.

1. Windows: double-click `run.bat`. Mac or Linux: `./run.sh`.
2. Open http://localhost:8000.
3. Pick a demo account on the sign-in page, or press **View as guest**.

The demo passwords are public, so they only work on your own PC. The data is in the file `backend/fleetmind.db`.

To use Claude with your subscription, install Claude Code and sign in with it once. The scripts clear `ANTHROPIC_API_KEY`, so
they never use a paid key. Keys such as `TOMTOM_API_KEY` go into a file named `.env` in the project folder. Never commit it. All
settings are in [DEPLOY.md](DEPLOY.md#all-settings).

`share.bat` opens your PC to others through a Cloudflare tunnel, for a demo. See [DEMO.md](DEMO.md).

## Tests

In PowerShell, in the project folder, after `run.bat` has run once:

```
.venv/Scripts/python.exe -m pip install -r requirements-dev.txt
.venv/Scripts/python.exe -m pytest tests -n auto
.venv/Scripts/python.exe scripts/scan_secrets.py
```

The tests use no paid service. The last command looks for keys and passwords in the files and the git history. It never opens
`.env` and never prints what it found.

## Project layout

```
backend/              FastAPI server (Python)
  app.py              The API; also serves the dashboard
  auth.py             Roles, permissions, sign-in
  tenants.py          One world, agent team and bot per company
  sim.py              The running day: vehicles, orders, driving time
  agents.py           Rules, risk policy, approvals
  ai.py, llm.py       Claude: checks, limits, and the connection
  tracking.py         Live GPS; trackers/ has Mapon and the Teltonika gateway
  telegram_bot.py     The Telegram bot
  db.py, migrations/  Database (PostgreSQL, or SQLite on a PC)
  backup.py, retention.py, privacy.py   Backups, deleting old data, exports
frontend/             Dashboard and driver page (React, TypeScript); texts in src/i18n
docs/                 The built frontend. Don't edit: run "npm run build" in frontend/
guides/               One-page guides for users
legal/                Drafts of the privacy documents
tests/, scripts/      Tests and tools
```

## What is not proven yet

- **GPS:** Mapon and Teltonika were built from their documentation. Never tried with a real account or device.
- **Telegram:** tested only against a fake Telegram, not with a real bot.
- **Photo bucket and backups:** not tried with a real bucket. Do the check and the restore drill in [DEPLOY.md](DEPLOY.md) first.
- **Latvian and Russian:** the app and the guides need a check by a native speaker. The chat's built-in answers are in English.
- **Legal texts** in [legal/](legal/README.md) and the periods for keeping data need a lawyer. Don't track real drivers before that.
- **Driving time** is counted by the app. It is not a tachograph and not a legal record.
- **Fuel stations and their prices** in the refuel suggestions are samples.
