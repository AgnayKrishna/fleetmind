<h1 align="center">
  <img src=".github/readme/logo.svg" width="72" height="72" alt="FleetMind logo"><br>
  FleetMind
</h1>

<p align="center">A web app that helps small road carriers in the Baltics plan orders, follow their trucks and watch driving time.</p>

<p align="center">
  <img src=".github/readme/badge-status.svg" alt="Status: not for real drivers yet">
  <img src=".github/readme/badge-languages.svg" alt="Screens in English, Latvian and Russian">
  <img src=".github/readme/badge-python.svg" alt="Python 3.11 or newer">
  <img src=".github/readme/badge-react.svg" alt="React 19">
</p>

<p align="center">
  <a href="#what-it-does">What it does</a> ·
  <a href="#who-uses-it">Who uses it</a> ·
  <a href="#run-it-on-a-pc">Run it</a> ·
  <a href="#how-it-is-built">How it is built</a> ·
  <a href="#guides">Guides</a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/readme/dashboard-dark.webp">
  <img src=".github/readme/dashboard-light.webp" alt="The dashboard: a map of Latvia with 30 trucks and vans, a list of what needs a person on the left, and the AI team on the right">
</picture>

FleetMind gives orders to trucks by fixed rules, and asks a person when something is expensive or risky. Claude, an AI model, can
help with exceptions. It is optional.

> [!IMPORTANT]
> **It is not ready for real drivers yet.** See [What is not proven yet](#what-is-not-proven-yet).

## What it does

- **Map:** where every vehicle is, its route, its load, and whether it will arrive on time.
- **Orders:** type one in, or paste an e-mail or chat message and check what FleetMind read from it.
- **Needs you:** one list of what waits for a person, such as a breakdown or a late delivery.
- **Driving time:** hours left today and this week, counted by the EU rules (561/2006).
- **AI activity:** what was done automatically and why. Many of these actions can be undone.
- **Fuel and service:** import fuel card files, and get reminders for service and inspections.
- **Quotes, invoices and reports:** a price for a customer, an invoice with 21% Latvian VAT as a PDF, a weekly report as CSV.
- **Driver page** for the phone, and a **Telegram bot** for drivers. The bot is off until it is set up.

**One truck on the map, with its route, arrival time and deadline**

<img src=".github/readme/map.webp" alt="The map around Riga with truck LV-T07 selected. Its route to Ogre is drawn in amber, and a panel shows the driver, arrival at 08:05 and the deadline 10:49">

**The driver's phone page, and an invoice**

<p align="center">
  <img src=".github/readme/driver.webp" width="30%" alt="The driver page on a phone: driving time left, the current delivery with the buttons Navigate and I've arrived, and a message from the office">
  <img src=".github/readme/invoice.webp" width="66%" alt="An invoice from Example Transport SIA to Example Timber SIA: 140.00 EUR, 21% VAT of 29.40 EUR, 169.40 EUR to pay">
</p>

<sub>All companies, people, vehicles and prices in the pictures are made up. Map: OpenFreeMap © OpenStreetMap. Route: OSRM.</sub>

## Who uses it

One server can hold several companies.

| Role | What they do in FleetMind |
|---|---|
| **Company admin** | Sets up the company, users and prices. Decides approvals of any size. Makes invoices |
| **Dispatcher** | Starts on "My shift". Makes orders, writes to drivers, decides up to the company's limit, and can use Undo for their own trucks. Sees no customer prices |
| **Driver** | Opens the phone page of their own vehicle: I've arrived, loaded, photos, delivered, problem, break. Steps wait on the phone when there is no signal |
| **Super admin** (FleetMind staff) | Creates, disables and deletes companies, makes their first admin, and sees the server's status. Can look into a company, read only, without prices or trip costs |
| **Guest** | Looks at the demo company, read only, without money |

**A normal day**

1. The dispatcher makes an order. The rules normally give it to the best free truck.
2. The driver sees the job on the phone and presses a button at each step.
3. If a truck breaks down, the driver reports it. "Needs you" shows who could take the load and what that costs, if it is known.
4. The dispatcher or the admin approves an option.
5. After the delivery, the admin makes the invoice. FleetMind never sends it by itself.

### Guides

One page for each role:

| | English | Latvian | Russian |
|---|---|---|---|
| Company admin | [admin](guides/admin.md) | [admin.lv](guides/admin.lv.md) | [admin.ru](guides/admin.ru.md) |
| Dispatcher | [dispatcher](guides/dispatcher.md) | [dispatcher.lv](guides/dispatcher.lv.md) | [dispatcher.ru](guides/dispatcher.ru.md) |
| Driver | [driver](guides/driver.md) | [driver.lv](guides/driver.lv.md) | [driver.ru](guides/driver.ru.md) |

- Run it on a server: [DEPLOY.md](DEPLOY.md)
- Show it to somebody in 5 minutes: [DEMO.md](DEMO.md)

## Run it on a PC

You need Python 3.11 or newer, and a copy of this repository.

1. Windows: double-click `run.bat`. Mac or Linux: `./run.sh`.
2. Open http://localhost:8000.
3. Pick a demo account on the sign-in page, or press **View as guest**.

You see the demo company: 30 made-up vehicles that drive by themselves. The demo passwords are public, so they only work on your own
PC. The data is in the file `backend/fleetmind.db`.

- **Claude:** to use it with your own subscription, install Claude Code and sign in with it once. The scripts clear
  `ANTHROPIC_API_KEY`, so they never use a paid key.
- **Keys**, such as `TOMTOM_API_KEY`, go into a file named `.env` in the project folder. Never commit it. All settings are in
  [DEPLOY.md](DEPLOY.md#all-settings).
- **A demo for others:** `share.bat` opens your PC through a Cloudflare tunnel. See [DEMO.md](DEMO.md).

## How it is built

```mermaid
flowchart TB
    office["Dashboard<br>React, MapLibre"]
    phone["Driver page<br>React, on the phone"]
    telegram["Telegram bot<br>optional"]
    gps["GPS<br>Mapon, Teltonika"]

    subgraph server["One FastAPI server"]
        access["Sign-in, role and company check"]
        world["Fleet of each company<br>vehicles, orders, driving time"]
        rules["Rules and approvals"]
        ai["Checks and daily limit for Claude"]
    end

    db[("PostgreSQL<br>or SQLite on a PC")]
    files[("Photos and backups<br>S3 bucket or disk")]
    routes["Routes and weather<br>TomTom, HERE, OSRM, Open-Meteo"]
    claude["Claude<br>optional"]

    office --> access
    phone --> access
    access --> world
    telegram --> world
    gps --> world
    world <--> rules
    rules <--> ai
    ai <--> claude
    world <--> routes
    world --> db
    world --> files
```

| Part | Built with |
|---|---|
| Server | Python, FastAPI, SQLAlchemy, Alembic |
| Database | PostgreSQL, or SQLite on a PC |
| Dashboard and driver page | React 19, TypeScript, Vite, Tailwind CSS, MapLibre |
| Claude | Anthropic's API, or Claude Code on your own PC |
| Invoices | fpdf2 |
| Tests | pytest, and Playwright for the checks in a real browser |

### How decisions are made

```mermaid
flowchart TB
    event["An order or a breakdown"] --> options["Rules find the possible options<br>capacity, driving time, electric range"]
    options --> best["Rules pick the best one"]
    best --> exception{"An exception,<br>and Claude is on?"}
    exception -- no --> risk{"High risk, or<br>Ask me first?"}
    exception -- yes --> claude["Claude may pick another checked option<br>or ask for an approval"]
    claude --> risk
    risk -- no --> done["Done at once<br>listed in AI activity"]
    risk -- yes --> person["A person decides<br>in Needs you"]
```

1. **Rules find the possible options.** They check capacity, driving time and electric range, then pick the best.
2. **Low risk is done at once**, for example giving a normal order to a free truck. It is listed under "AI activity".
3. **High risk waits for a person**, for example moving an order from a broken truck to another one. Dispatchers decide up to the
   company's limit (€300 at first). The company admin decides the rest, and everything with an unknown cost.
4. **"Ask me first"** makes a whole kind of action always wait for a person.

**Claude is only for exceptions:** a breakdown, an order message that the rules can't read completely, and, in the simulation, an
urgent order that conflicts with others. It can only choose from options the rules have checked. It can ask for an approval, but never
remove one. What it reads from a message is a suggestion that a person must accept. Each company has a daily limit in dollars. If Claude
is off, slow, wrong or over the limit, the rules decide.

`AGENT_MODE` sets who answers:

| Value | Meaning |
|---|---|
| `rules` | Never asks Claude. Use this on a server, unless you pay for the API |
| `api` | Claude through the paid API (`ANTHROPIC_API_KEY`), for exceptions only |
| `auto` (default), `claude` | Claude Code on this computer with your own subscription. For a demo on your own PC. It also answers the chat |

### Live GPS or simulation

Each company is one of the two, and the top bar says which.

- **Simulation:** the vehicles drive by themselves. Orders, faults and prices are made up. The demo company is one.
- **Live GPS:** the company's own vehicles, on the real clock. Positions come only from Mapon, Teltonika devices, or a driver's live
  location in Telegram. Without a signal the app says so and does not invent a position.

Routes come from TomTom or HERE if a key is set, otherwise from the public OSRM server, without truck limits or traffic. If nothing
answers, a route is a straight-line estimate and the app says so.

### Security and separate companies

- **Roles are checked on the server** for every request. An API route that isn't in the list of permissions is refused.
- **Each company has its own fleet in memory and its own view of the database.** A request can only reach the company of the person
  who is signed in. The one exception is the super admin's read only view, and the company sees that visit in its activity log. A test
  calls every API route as one company and looks for data of another.
- **Passwords and sessions** are stored only as hashes. A session ends after 12 hours. Wrong sign-ins are limited.
- **Text from outside**, such as order messages, goes to Claude marked as data. Claude's answer is checked before it is used, and
  Claude has no tools in these calls.
- **Delivery photos** are only for the company's admin and dispatchers. In a bucket, a link to a photo works for 5 minutes.
- **An activity log** shows the admin who did what.
- **Data and privacy:** old data is deleted on a schedule. An admin can download the company's data and delete a driver.

### How big it is

| What | Count |
|---|---|
| Automatic tests | 1295 |
| Screens | 12 in the dashboard, and the driver page |
| Pages, dialogs and menus that the browser check opens | 86 |
| Languages | 3: English, Latvian, Russian |

**Load test:** 5 companies with 100 vehicles each, for 10 minutes, on one PC with SQLite. The server answered 36,137 requests without an
error. 95% of the dashboard updates took less than 0.2 seconds, and memory stayed below 230 MB. It was not tried on a rented server
or with PostgreSQL. To repeat it: `.venv/Scripts/python.exe scripts/load_test.py --minutes 10`.

<details>
<summary>How this was counted</summary>

On 27 December 2026, in PowerShell in the project folder:

- **Tests:** the last line of `.venv/Scripts/python.exe -m pytest tests --collect-only -q`. A test that runs with several inputs counts
  once for each.
- **Screens:** the names in the line that `Select-String "const PAGES" frontend/src/App.tsx` finds. The sign-in page is not counted.
- **Browser check:** `.venv/Scripts/python.exe -c "import sys; sys.path.insert(0, 'scripts'); import browser_check; print(len(browser_check.STATES))"`
- **Languages:** the line that `Select-String "const LANGS" frontend/src/i18n/lang.ts` finds.

</details>

## Tests

In PowerShell, in the project folder, after `run.bat` has run once:

```
.venv/Scripts/python.exe -m pip install -r requirements-dev.txt
.venv/Scripts/python.exe -m pytest tests -n auto
.venv/Scripts/python.exe scripts/scan_secrets.py
```

The tests use no paid service. The last command looks for keys and passwords in the files and the git history. It never opens
`.env` and never prints what it found.

`scripts/browser_check.py` opens the screens in a real browser on phone, tablet and desktop sizes. `scripts/walkthrough.py` clicks
through the story of a new company, from its first minute to a PDF invoice. `scripts/readme_shots.py` makes the pictures on this page.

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
design/               The look of the app: colours, type, layout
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
