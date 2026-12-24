# FleetMind: multi-agent fleet control for Latvia

FleetMind runs a live, mixed freight fleet (30 vehicles: diesel trucks, diesel vans, electric trucks and electric vans) around Riga and the rest of Latvia. A team of five AI agents watches it and reacts when something goes wrong.

| Agent | What it does | Model |
|---|---|---|
| **Orchestrator** | Takes in every event, decides which specialists to call, merges their advice, applies the risk policy, answers the manager's chat | Claude Sonnet |
| **Route Agent** | Routes on real OpenStreetMap roads, traffic incidents, live weather impact, ETAs | Claude Haiku |
| **Dispatch Agent** | Matches jobs to vehicles: capacity, driver hours (EU 561/2006), time windows, EV range | Claude Haiku |
| **Maintenance Agent** | Vehicle health, service intervals, breakdown diagnosis | Claude Haiku |
| **Fuel & Cost Agent** | Fuel and charging, cost per km, CO₂, spots fuel consumption anomalies | Claude Haiku |

## How a decision gets made

```
 Event (traffic / snowstorm / breakdown / urgent order)
        │
        ▼
 Orchestrator ──► picks the specialists it needs
        │
        ├─► Rules engine builds the list of FEASIBLE options
        │   (capacity, driver hours, EV range, vehicle health)
        │
        ├─► Lead specialist picks an option + reason
        ├─► Advisor specialists add notes (cost, maintenance...)
        │
        ▼
 Orchestrator merges everything ──► Risk policy
        │                              │
   low risk                        high risk
   (reroutes, customer notices)    (moving cargo between trucks, bumping
        │                           jobs, pausing work, costs over €300)
        ▼                              ▼
 Applied automatically          Manager approves on the dashboard
```

Two safety rules are built in. The LLM can only choose from options the rules engine has already checked, so it can't send a van that's too small or a driver who's out of hours. The LLM can also raise the risk level of a decision, but it can never lower it.

Routine work (assigning new orders, mandatory driver breaks, refuel stops, service scheduling) is handled by fast rules every tick. The LLM agents are only called for exceptions, which keeps the simulation smooth.

## Real data used

- **Roads and routes:** OpenStreetMap via the public OSRM server (falls back to straight-line estimates if it can't be reached)
- **Weather:** live Riga weather from Open-Meteo (free, no key). The snowstorm button fetches the real weather, then simulates an escalation on top
- **Fuel price:** diesel €2.08/L, petrol €1.85/L, the Latvian national average from the EU Weekly Oil Bulletin, 9 Nov 2026. Electricity €0.40/kWh is an estimate
- **Locations:** real Latvian freight sites (Freeport of Riga, Riga Airport cargo, ports of Liepāja and Ventspils, Jelgava, Valmiera and others)
- **Traffic:** Riga rush hours (07:30–09:30, 16:30–18:30) plus simulated incidents. There's no free live traffic feed for Latvia

## Running it on your PC (with Claude)

The agents use **your Claude subscription through Claude Code**, not a paid API key.

1. Install Python 3.10+ and Claude Code, then run `claude` once in a terminal and log in with your Claude account
2. Windows: double-click `run.bat`. Mac/Linux: `./run.sh`
3. Open http://localhost:8000

The badge at the top should say **🤖 Claude · sonnet + haiku**. If it says **⚙️ Rules engine**, the `claude` command wasn't found. Hover over the badge to see the last error.

> The scripts clear `ANTHROPIC_API_KEY` on purpose, so Claude Code always uses your subscription login and never bills an API key.

Settings (environment variables): `AGENT_MODE` = `auto` / `claude` / `rules`, `ORCHESTRATOR_MODEL` (default `sonnet`), `SPECIALIST_MODEL` (default `haiku`), `DATABASE_URL` (default: SQLite file `backend/fleetmind.db`).

**Logins and roles.** Everyone signs in. The demo accounts are listed on the login page, and their passwords are public (`backend/auth.py`). Passwords are stored as salted PBKDF2 hashes, and a session lasts 12 h (cookie, or a bearer token when the page is on another origin). Roles are checked on every API endpoint, and any endpoint not in `auth.PERMISSIONS` is refused.
- `superadmin` can do everything, including the GTM tab
- `logistics_admin` runs fleet operations: events, approvals, refuel stops, sim controls, chat and history
- `employee` gets a read-only dashboard plus chat
- `driver` (`driver` → LV-T01, `driver2` → LV-V01) gets the phone page `driver.html`: driving time left, the current job with Navigate and the one step that fits (**Arrived / Loaded / Hand over**), delivery proof (photos, receiver, signature, damage note), **Report a problem** (starts the breakdown pipeline), **Start break**, LV / RU / EN, and it works offline.

The approval log and database record who approved each decision.

**Claude API mode (paid key).** `AGENT_MODE=api` uses the official `anthropic` SDK with `ANTHROPIC_API_KEY` from the environment. Never commit the key. The Orchestrator, chat and GTM run on Sonnet (`API_ORCHESTRATOR_MODEL`, default `claude-sonnet-5-5`); the specialists run on Haiku (`API_SPECIALIST_MODEL`, default `claude-haiku-5-5`). If a call fails, that decision falls back to the rules engine. Every call is logged with its tokens and estimated cost, and the totals appear on the mode badge (hover for details) and in `/api/health`. Set the prices with `API_PRICE_ORCHESTRATOR_IN/OUT` and `API_PRICE_SPECIALIST_IN/OUT` (USD per million tokens). The defaults are estimates. `run.bat` / `run.sh` clear `ANTHROPIC_API_KEY`, so start API mode with `uvicorn backend.app:app` yourself.

**Truck routing and live traffic (powered by TomTom).** Put `TOMTOM_API_KEY` and, optionally, `HERE_API_KEY` in `.env`. Never commit them. Routes are planned as truck routes using each vehicle's height, width, length, weight (empty plus load), axle count and hazmat flag (fertiliser loads count as hazmat), with live traffic in the ETA. `ROUTING_PROVIDER` = `tomtom` / `here` / `osrm` picks the first provider. TomTom is the main one, HERE the automatic backup and OSRM the last fallback; with no keys everything runs on OSRM as before. With a TomTom key, the map uses TomTom tiles with a live traffic layer, proxied through `/api/map/tile/...` so the key stays on the server. Without one, it uses OpenFreeMap. The vehicle popup shows which service planned each route.

**Saved history.** Orders, approvals, agent decisions and GTM leads are copied to the database every 2 seconds, together with the running day: vehicles, trips, driver hours, traffic, KPIs, messages and what can be undone (`backend/snapshot.py`). After a restart the same day goes on and waiting approvals can still be decided. A clean stop saves one last time; a crash loses at most a few seconds. A simulation continues where it stopped. A live company runs on the real clock, so the time it was off has passed, but no driving is made up for it. If the saved day can't be read, it is kept in the database (`world_parts`, names starting with `unread`), the orders and approvals come back from their own tables, and an alert in the log says what to check. Only the newest server process saves: during a deploy the old one refuses changes. Read the history at `/api/history/orders`, `/api/history/approvals` or `/api/history/decisions` (`?limit=100&status=...`). On the first start the GTM leads, drafts and statuses are seeded from `docs/leads.json`, `backend/gtm_drafts.json` and `backend/gtm_state.json`.

## Presenting from another computer (e.g. the university PC)

Run FleetMind with Claude on your home PC and open it anywhere through a free Cloudflare tunnel:

1. On your home PC, double-click `share.bat`. The first time, it installs `cloudflared`. Pick a demo password when it asks
2. Wait for a link like `https://random-words.trycloudflare.com`
3. On the university PC, open `https://random-words.trycloudflare.com/?key=YOURPASSWORD`

Anyone can view the page, but pressing buttons, approving and chatting need the password, so strangers can't use up your Claude limits. Keep the home PC on and set it to never sleep. The link changes every time you run `share.bat`.

## Putting it online (GitHub Pages + Railway)

Your subscription can't be used on a server, so the hosted copy runs in **rules mode**. It's the same dashboard and agent pipeline, just without the LLM reasoning. Use it as the public link and run the Claude version live from your laptop.

**Backend on Railway**
1. Push this repo to GitHub
2. Railway → New Project → Deploy from GitHub repo → pick this repo (it reads `railway.json`)
3. Variables: `AGENT_MODE=rules`, `PUBLIC_DEMO=1` and the `FLEETMIND_PW_...` passwords (see *Before a public deploy*)
4. Settings → Networking → Generate Domain. Copy the URL

**Dashboard on GitHub Pages**
1. Put the Railway URL in `docs/config.js`: `window.FLEET_API_URL = "https://your-app.up.railway.app";`
2. GitHub repo → Settings → Pages → Source: *Deploy from a branch* → `main` / `/docs`
3. Open `https://<your-username>.github.io/<repo>/`

`?api=http://localhost:8000` in the address only works for a page and a backend on your own PC: otherwise a link could send
someone's password to another server.

**Telegram bot (skeleton, off by default)**
Drivers can use Telegram instead of the phone page (`/job`, `/arrived`, `/loaded`, `/delivered [receiver]`) and the company
admin gets a daily summary (`/summary`, and automatically at `TELEGRAM_SUMMARY_AT`, default 18:00 UTC). It only runs with
`TELEGRAM_ENABLED=1` and `TELEGRAM_BOT_TOKEN`; set `TELEGRAM_WEBHOOK_SECRET` and point the bot's webhook at
`/api/telegram/webhook`. People connect with a one-time code from `POST /api/telegram/link-code` (company admin), sent as
`/start 123456`. See `backend/telegram_bot.py`.

**Before a public deploy (security)**
- `PUBLIC_DEMO=1`: the login page shows no passwords (visitors use *View as guest*, which sees no money).
- `FLEETMIND_PW_ADMIN`, `FLEETMIND_PW_EMPLOYEE`, `FLEETMIND_PW_DRIVER`, `FLEETMIND_PW_DRIVER2`, `FLEETMIND_PW_SUPER`: the demo
  passwords. The values in `backend/auth.py` are only local defaults and are public on GitHub. A password set here is never
  shown on the login page and replaces the saved one on the next start. **On a public server (`PUBLIC_DEMO=1`, Render or
  Railway) the default passwords don't work**, and the start-up log names the variables to set. While `share.bat` runs, the
  default password of `super` doesn't work either: put `FLEETMIND_PW_SUPER` in `.env` to use it.
- Sign-in is limited: after 10 failed tries in 5 minutes from one IP or for one username, sign-in waits
  (`LOGIN_FAILS_PER_WINDOW`, `LOGIN_WINDOW_S`). On a host other than Render or Railway, set `CLIENT_IP_HEADER` to the header
  in which its proxy puts the visitor's address, if that isn't the end of `X-Forwarded-For`.
- `.venv/Scripts/python.exe scripts/scan_secrets.py` scans the files and the whole git history for keys, tokens and passwords.
  It says where and what kind, never the value, and never opens `.env`.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/state?since=<logId>` | Full fleet snapshot for the dashboard |
| POST | `/api/event` `{type, vehicle_id?}` | `traffic`, `weather`, `breakdown`, `urgent_order` |
| POST | `/api/approvals/{id}` `{option_id, approve}` | Manager decision |
| POST | `/api/chat` `{message}` | Ask the Orchestrator |
| POST | `/api/control` `{action, value?}` | `pause`, `resume`, `speed` |
| GET | `/api/health` | Agent mode and status |

## Project layout

```
backend/
  app.py       FastAPI server, also serves the dashboard locally
  sim.py       Live simulation: vehicles, jobs, driver hours, energy, costs
  agents.py    Orchestrator + 4 specialists, risk policy, approvals, chat
  snapshot.py  The running day as JSON, so a restart goes on where it stopped (saved by db.py)
  llm.py       Claude Code CLI wrapper (subscription login, no API key)
  services.py  OSRM routing and Open-Meteo weather, with offline fallbacks
  data.py      Latvian locations, vehicle types, prices
docs/          Dashboard (GitHub Pages serves this folder)
DEMO.md        5-minute presentation script
```
