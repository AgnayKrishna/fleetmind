# Nightly reports

Newest at the bottom.

## 2026-11-26 · DAY

**Setup:** working tree was clean. The `nightly` branch did not exist, so I created it from `main`.

**Done**
- [x] **"Needs your attention" list.** A new 44 px strip under the header (`docs/index.html`, `docs/style.css`, `drawAttention` in `docs/app.js`). It is built in the browser from `/api/state` and needs no backend change. Each item has one button:
  - Pending approval → **Review** switches to Operations, scrolls to the approval card and makes it flash.
  - Late job (vehicle ETA after the deadline) → **Show** selects the vehicle on the map and opens its popup.
  - Broken vehicle → **Show** (left out when a pending approval already names that vehicle, so it isn't listed twice).
  - Low energy (below 20%, not already refuelling, broken or in service) → **Show**.
  - Overdue pending job (not picked up, past its deadline) → **Show** zooms to the pickup marker and opens its tooltip.
  - When nothing is listed it shows "All clear". The count badge matches the approvals one.
- [x] **Agent log filter polish.** Most of this was already in the code: the clicked tag stays highlighted (`.active`), the others fade, and an "All" tag comes first. The one change was renaming that tag to **"All agents"**.
- Added `tests/test_attention.py`. It checks that `/api/state` has every field the bar reads, that a breakdown event produces an approval or a broken vehicle, and that the page contains the bar.

**Not verified: tests and syntax check did not run.** In this run, every Python and Node command (`python`, `.venv\Scripts\python.exe`, `pytest`, `node --check`) needed approval and was blocked. I only read the changes; nothing was executed. Please run:
`set AGENT_MODE=rules && .venv\Scripts\python.exe -m pytest tests -q` (or `python tests\test_attention.py`) and `node --check docs\app.js`.

**Owner should check**
- Open the dashboard. Trigger a Breakdown and check that the bar shows an Approval item and that Review scrolls to the card and flashes it. Let a vehicle drop below 20% and check its Show button.
- At 1100 px and wider, the bar takes 44 px from the map/aside height (`main` height calc was updated).

**Questions**
- "Low energy" items only have a **Show** button because no API can send a vehicle to refuel early. Do you want a "Refuel now" action (new backend event)?
- **Push failed:** `git push -u origin nightly` needed approval and was blocked, so the `nightly` branch exists only on this machine. Please push it yourself.
- Should the scheduled DAY run be allowed to run `.venv\Scripts\python.exe` and `node` without approval? Otherwise the tests can never run unattended.

## 2026-11-26 · DAY (second run)

**Setup:** working tree was clean. Switched to `nightly` and merged `main` (it was already up to date).

**Done**
- [x] **"Refuel now" / "Charge now" button** on low-energy items in the Needs your attention bar.
  - New demo data in `backend/data.py`: 24 diesel stations (Circle K, Neste, Virsi, Viada) and 16 chargers along the main Latvian freight roads. **The locations are approximate and the prices are my estimates**, spread around the 2.08 EUR/L national average.
  - The Fuel & Cost Agent (Leo) logic is in `World.energy_stop_options` in `backend/sim.py`. It only offers stations within 15 km of the road the vehicle still has to drive, and only ones the vehicle can still reach on its current range. If no station is that close, it falls back to the nearest reachable ones.
    - **Diesel:** picks the cheapest total cost (litres to fill × station price + detour fuel). The button shows the price, e.g. `Refuel now · €1.99/L`. Hovering shows the station, detour, litres, cost and the saving against the national average.
    - **Electric:** picks the charger with the least total time lost (detour + charge time to 90%). The button shows the charge time, e.g. `Charge now · 38 min`.
  - One tap calls the new `POST /api/vehicles/{id}/energy_stop`. The station becomes the vehicle's next stop (new status `to_fuel`). After refuelling or charging, the vehicle goes back to its pickup, drop-off or depot, or stays idle if it had no trip. The policy treats this as low risk, so it applies straight away with no approval. The automatic 12 % refuel rule is unchanged; it just doesn't fire while a vehicle is already driving to a station it was sent to.
  - Cases handled:
    - A vehicle can't get a second stop while it already has one (the API returns 409).
    - A vehicle on its way to a station can't be bumped for an urgent job.
    - If it breaks down, the planned stop is dropped.
    - A traffic reroute keeps the station as the destination.
    - The button only appears when the vehicle is idle, planning a route or driving. During loading, unloading or a break the item keeps its **Show** button.
  - `agents._target_of` now uses the new shared `World.target_of`.
- Added `tests/test_energy_stop.py` (4 tests). It covers: the diesel truck gets the cheapest station, refuels and resumes its job; the EV gets a charger with a charge time, charges to 90 % and goes back to idle; no button when energy is fine; the endpoint works (200, then 409 for a second tap or an unknown vehicle). Routing is swapped for straight lines, so no test calls OSRM.

**Tests:** `AGENT_MODE=rules .venv/Scripts/python.exe -m pytest tests -q` → **7 passed**. `node --check docs/app.js` → OK.

**Skipped:** nothing. This was the only unchecked Daytime task.

**Owner should check**
- On the dashboard, wait for a vehicle to drop below 20 % (or speed up the sim). Check the button text and tooltip, tap it, and watch the vehicle drive to the station, stop (status "refuel/charge"), then carry on with its trip. Leo's line should appear in the agent log.
- The fuel savings are only logged. The fuel-cost KPI still uses the national average price. Tell me if you want the savings counted in the KPIs.

**Questions**
- For EVs the task said "nearest charger". I rank chargers by detour + charge time instead. Otherwise a 50 kW charger 1 km away beats a 150 kW one 3 km away, and an electric truck could wait for hours. Is that OK?
- Do you have real station locations or prices you want in place of my estimates?

## 2026-11-27 · NIGHT

**Setup:** working tree was clean, on `nightly`, `git merge main` → already up to date.

**Tests:** `AGENT_MODE=rules .venv/Scripts/python.exe -m pytest tests -q` → **40 passed** after the last task. Each task was tested before its commit. `node --check` passes for `docs/app.js`, `docs/auth.js` and `docs/driver.js`. No test calls Claude, TomTom, HERE or OSRM.

**Installed into `.venv`** (also added to `requirements.txt`): `sqlalchemy>=2.0` and `anthropic>=0.40`.

**Done**
- [x] **Fix: vehicles stop driving.**
  - `World._reset_driver_hours` (`backend/sim.py`) resets `drive_today` and `drive_since_break` when a new sim day starts, and after an 11 h rest (`DAILY_REST_MIN`, measured from the vehicle's `last_drive`).
  - New `tests/test_driver_hours.py`. It runs 2 full sim days at 4 sim-min per tick and checks there are ≥ 15 assignments in the last 6 sim hours. With the reset turned off, the same test gets only 4, so it does catch the bug.
  - Before the fix, assignments per day went 79 → 19 → 9 → 3. After it they stay at 61–106 per day.
- [x] **Database.**
  - New `backend/db.py` (SQLAlchemy + SQLite, file `backend/fleetmind.db`, gitignored, `DATABASE_URL` overrides it). Tables: orders, approvals, decisions (agent log lines of kind decision/llm/approval/alert/gtm), gtm_leads and users.
  - The sim is unchanged: a background thread copies changed rows every 2 s.
  - After a restart:
    - Order and approval numbers continue from the database.
    - Approvals still pending are marked `expired`, because their actions belonged to the old run.
    - GTM statuses, opens and drafts now live in the DB. On the first start they are seeded from `docs/leads.json`, `gtm_drafts.json` and `gtm_state.json`.
  - New read-only `/api/history/{orders,approvals,decisions}`.
  - `tests/test_db.py` covers the restart cases.
- [x] **Claude API mode.**
  - `AGENT_MODE=api` in `backend/llm.py` uses the official `anthropic` SDK. The key comes from `ANTHROPIC_API_KEY` in the environment.
  - Sonnet (`claude-sonnet-5-5`) handles the Orchestrator, chat and GTM. Haiku (`claude-haiku-5-5`) handles the specialists.
  - A failed call returns `None`, so the existing rules answer is used.
  - Each call logs its tokens and estimated cost. The totals are on the mode badge tooltip and in `/api/health` → `agents.usage` / `recent_calls`.
  - `claude` and `rules` modes are unchanged; a test checks that Claude Code mode still strips `ANTHROPIC_API_KEY`.
  - `tests/test_llm_api.py` uses a fake client.
- [x] **Powered by TomTom.**
  - `ROUTING_PROVIDER` picks the first provider: tomtom, here or osrm. The order is always TomTom → HERE → OSRM → straight line, and providers without a key are skipped. Each provider has its own circuit breaker.
  - **TomTom:** `travelMode=truck` with height, width, length, weight (empty + load on board), axles, axle weight, and `vehicleLoadType` for hazmat. `traffic=true`; `trafficDelayInSeconds` is shown.
  - **HERE v8:** `transportMode=truck` with the same dimensions and a flexible-polyline decoder. I checked the decoder against HERE's published sample string.
  - Every vehicle has dimensions per type in `VEHICLE_DIMENSIONS` (`backend/data.py`). Fertiliser loads are flagged as hazmat.
  - **Map:** with a TomTom key, the map uses TomTom tiles plus the live traffic flow layer, proxied through `/api/map/tile/...` so the key never reaches the browser. Without one, it uses OpenFreeMap.
  - The map attribution shows "Routing and traffic: TomTom", and the vehicle popup shows the routing source, the traffic delay and the dimensions.
  - Keys are read from `.env` by a small loader in `app.py`, which never overrides real env vars and is off in tests. I did not open `.env`.
  - `tests/test_routing.py` mocks every HTTP call.
- [x] **Logins and 4 roles.**
  - `backend/auth.py`: PBKDF2-SHA256 hashes (stdlib), in-memory 12 h sessions (HttpOnly cookie plus a bearer token for the GitHub Pages → backend case), and a deny-by-default `PERMISSIONS` table. A test fails if any `/api` route is missing from it.
  - Demo accounts are seeded into the DB and listed on the login page:
    - `super` / `fleetmind-super`
    - `admin` / `fleetmind-admin`
    - `employee` / `fleetmind-employee`
    - `driver` / `fleetmind-driver` (LV-T01)
    - `driver2` / `fleetmind-driver` (LV-V01)
  - Roles:
    - superadmin can do everything, including GTM.
    - logistics_admin can trigger events, approve, add refuel stops, use the sim controls, chat and read history.
    - employee gets a read-only dashboard plus chat. Their state has no GTM data or GTM log lines.
    - driver can only use `/api/driver/*`.
  - Drivers are sent to `docs/driver.html`, a phone layout with:
    - their vehicle, job and next stop (with an "Open in maps" link)
    - **Arrived / Loaded / Delivered**, each enabled only in the matching state and checked again by the server
    - **Report a problem**, which logs the driver's note and runs the normal breakdown pipeline (`source="driver"`)
  - Approvals record and log `decided_by` (name, username and role). The DB has a new `decided_by` column with a small migration.

**Skipped / failed**
- [!] **Frontend rebuild in Baltic Amber: not started.** Every `npm` command needed approval and was blocked in this unattended run, and React, Vite, Tailwind and shadcn/ui all need npm to install and build. The shadcn MCP server was also not available. I did not try to work around the permission block. All screens are still to do: control centre, lite mode, fleet table, AI activity with Undo, orders board, and empty/offline/error states. The login screen and driver view I added tonight are in the current vanilla dashboard, so the rebuild will need to carry them over. To let the next night do it, allow `npm`/`npx` (install, create vite, build) for the unattended run, or run `npm create vite` and the installs once yourself.
- I could not use the `claude-api` reference skill (it needed approval). I took the model IDs from this session's environment info.

**Not verified**
- No browser was available, so the dashboard changes (login overlay, role-based buttons, TomTom tiles, popup lines, driver page) are syntax-checked only. Nothing was clicked.
- TomTom and HERE were never called for real. The request parameters follow their documented truck APIs, but please test once with real keys.

**Owner should check**
1. `pip install -r requirements.txt`, then start the app and sign in with each demo account:
   - `employee`: no event buttons, approve buttons, speed controls or GTM tab.
   - `admin`: no GTM tab.
   - `super`: everything.
2. Sign in as `driver` on a phone (or with narrow DevTools). Wait for LV-T01 to get a job, then step through Arrived → Loaded → Arrived → Delivered. Then try Report a problem and check that a breakdown approval appears for the admin.
3. Approve something and check that the log says "Approved by Alex Logistics (admin, logistics_admin)".
4. Put `TOMTOM_API_KEY` in `.env`. Check that the map switches to TomTom tiles with traffic, that the attribution says TomTom, and that the popups say "TomTom truck routing + live traffic".
5. API mode: `AGENT_MODE=api` with a real `ANTHROPIC_API_KEY`, started with `uvicorn backend.app:app` (`run.bat` clears the key). The first start redrafts every rules-mode GTM draft with Sonnet, which is a one-off API cost.
6. Restart the app and check that `/api/history/orders` keeps the earlier orders and that new order numbers continue.

**Questions**
1. **The public demo now needs a login.** The demo passwords are on the login page, so anyone can sign in as `super`, including prospects who open the demo from an outreach email (`?ref=` still counts the open before sign-in). Do you want:
   - a "view as guest" read-only button,
   - `super` hidden from the public list, or
   - `DEMO_KEY` kept as an extra lock on writes? It still works on top of logins.
2. Is the role split right? GTM is superadmin-only, and employees are read-only plus chat.
3. Are the API prices right? The defaults are an estimate: Sonnet $3 / $15 and Haiku $1 / $5 per million tokens (in / out). Please set the `API_PRICE_*` env vars to the current list prices.
4. **Map tile proxy:** `/api/map/tile/...` is open, because map images can't send a login token. Anyone who finds it could use your TomTom tile quota. Is that acceptable, or should it be restricted (e.g. by checking the Referer)?
5. **SQLite on Railway/Render:** the file is lost on each redeploy unless you attach a disk or set `DATABASE_URL` to a hosted database. Which do you want?
6. **Hazmat:** only "fertiliser bags" count as hazmat, as an ADR class 5.1 stand-in. Should any other cargo count?

**Push:** `git push origin nightly` succeeded (`a4acfcd..fd34506`, plus this line). `main` was not touched.

## 2026-11-27 · DAY

**Setup:** working tree was clean, on `nightly`, `git merge main` → already up to date.

**Tests:** `AGENT_MODE=rules .venv/Scripts/python.exe -m pytest tests -q` → **42 passed** (2 new tests). `node --check docs/app.js` → OK. Each task was tested before its commit.

**Done**
- [x] **Label sample fuel and charger data.**
  - New `SAMPLE_ENERGY_DATA = True` in `backend/data.py`. While it is True, every station suggestion has `"sample": true`, and each vehicle in `/api/state` has `fuel_stop_sample`. Set it to False once real data is connected and all the labels go away.
  - The dashboard now shows "Sample data":
    - as a small dashed tag on the Low energy item in Needs your attention
    - in the Refuel/Charge button tooltip
    - on a new "Fuel stop / Charging stop: <station>" line in the vehicle popup, shown while a stop is planned
  - The Fuel & Cost Agent log lines (stop added, refuelled/charged) end with "[Sample data]".
- [x] **Count refuel savings.**
  - When a diesel vehicle finishes a Refuel now stop, `fuel_cost` is corrected from the national average to the station's price for the litres actually bought. The net saving (price difference minus the detour fuel) goes into a new `kpi.fuel_savings`.
  - The fuel + charging KPI, cost per km and the cost chart now include it. A new KPI tile shows "€X saved at cheaper stations". The rules-mode chat answer about cost mentions it too.
  - A station dearer than average (when it's the only one on the way) counts as a negative saving, so the figure stays honest.

**Not done / limits**
- EV charging savings are not counted. Chargers are picked for speed, not price, and electricity cost still uses the €0.40/kWh average. Tell me if you want EV charging costs corrected to the charger's own price too.
- Auto-refuels at 12 % (without the button) still use the average price, because no station is chosen for them.
- No browser was available. The dashboard changes are syntax-checked only; nothing was clicked.

**Owner should check**
- Let a diesel vehicle drop below 20 %. Check the "Sample data" tag and tooltip, tap Refuel now, open the vehicle popup (it should show the stop with the tag), and once it has refuelled check that the "saved at cheaper stations" tile goes up.

**Questions**
- Is a dashed "Sample data" tag enough, or do you want it more visible (e.g. amber)?

## 2026-11-28 · NIGHT

**Setup:** working tree was clean, on `nightly`, `git merge main` → already up to date. Tasks 1-3 (roles, guest view, tile proxy) were already ticked by the earlier run, which hit the usage limit at 06:30 and left no report section. The unfinished frontend from that run (commit `25426e4`) was a good base, so I kept it and finished it.

**Tests:** `AGENT_MODE=rules .venv/Scripts/python.exe -m pytest tests -q` → **94 passed** (up from 77; 17 new). `npm --prefix frontend run build` passes; `lint` shows warnings only, no errors. I ran the tests and the build before every commit. No paid API was called.

**Done**
- [x] **Frontend rebuild in Baltic Amber.** One commit per screen, in the order asked:
  1. **Control centre.** Fixed the 3 type errors that stopped the build. The build now writes `docs/index.html` + `docs/assets/`. The old dashboard moved to `docs/classic.html`, and `driver.html`, `config.js`, `auth.js` and `vendor/` are untouched. The three tests that read the old markup at `/` now read `classic.html`. The new `tests/test_frontend.py` checks the built app.
  2. **Lite mode.** It switches on by itself when:
     - the screen is 1440 x 800 or smaller
     - the computer has 4 or fewer cores, or 4 GB or less memory
     - the map runs below 30 fps for 3 s
     - the system asks for reduced motion or transparency
     
     The "Lite mode" switch in the top bar overrides it and is remembered. The account menu has "let FleetMind decide" to undo the override. In lite mode: a flat 56 px bar with status pills, solid panels, the AI team as a 56 px rail, Needs you showing 2 items + "Show N more", a small centred sheet, and no trails or gliding.
  3. **Fleet table.** Status pills with counts, `/` to search, sortable columns, Export CSV, and only the visible rows are drawn, so 100+ vehicles stay fast. Each row has the latest AI note from the log, and clicking a row opens that vehicle on the map.
  4. **AI activity with real Undo.** Undo calls `POST /api/actions/{id}/undo`. Undone rows are crossed out and say what happens instead. Rows that can't be reversed have no Undo. Undo is only enabled where the backend allows it. A new end-to-end test undoes a real automatic assignment.
  5. **Orders board.** Five columns.
     - New cards show the suggested vehicle with an amber Assign button.
     - Problem cards have a red border and the proposed fix.
     - The amber "New order" button opens a form.
     
     The board needed one new read-only endpoint, `GET /api/orders/board` (staff roles). It returns the places list, the suggestions and today's delivered orders. Prices are removed for everyone but the company admin, and trip costs for the super admin. It is in the permission table and the role matrix tests.
  6. **Empty, offline and error states.**
     - Empty fleet: "Connect your first truck" with three ways to connect.
     - Offline: a dark banner with the time positions are from, and a greyed map. Changes you make wait in a queue ("N changes waiting to send") and send by themselves on reconnect. "Try to reconnect" retries now.
     - A service fails: a banner says what fell back, based on live data (straight-line routes, OSRM instead of TomTom/HERE, AI not answering, live weather down).
     - The first load fails: "Can't reach FleetMind" with "Try again".
- [x] **Role screens.**
  - **Dispatcher "My shift"** is now the employee's home screen. It shows their trucks (click one to see it on the map, or the speech bubble to message the driver), Needs you with their approval limit (bigger ones say they went to the admin), and driver messages.
  - **Super admin overview** is the super admin's home screen. It has a dark platform bar with the amber chip, six totals, a companies table with filters, integrations and Needs your attention. Real data is used for this company, its vehicles, AI decisions and undos, AI cost, and the health of routing, weather and Claude. Company settings and dispatchers are shown read only. Everything made up is tagged "Sample data": the other 5 companies, monthly revenue, uptime and the trial reminder.
  - **Driver Today + Delivery** is a new page at **`docs/driver-app.html`**.
    - Today: driving time left with a break warning, the current job in an amber outline with Navigate and the one button that fits the job state, later stops, messages from dispatch, Report a problem and Start break, and LV / RU / EN.
    - Delivery: photos, receiver name, a signature pad, "damaged or missing" with a note, and Delivered. Delivered needs a name and a signature.
    - It works offline: actions are saved on the phone and sent when there is signal.
    
    Backend changes for it:
    - a `break` driver action (45 min, only while driving or free)
    - a delivery proof on `delivered` (receiver, signed, photo count, damage note), kept on the order and shown on the orders board
    - damage raises an alert
    - new tests in `tests/test_driver_app.py`

**Not done / limits**
- **`docs/driver.html` is not replaced yet.** Drivers are still sent to the old page. The new one hasn't been opened on a phone, and drivers depend on it, so I didn't swap it blind. To swap after testing: delete `docs/driver.html` and `docs/driver.js`/`driver.css`, rename `frontend/driver-app.html` to `driver.html` (and its input in `vite.config.ts`), then rebuild. The `test_auth` check for the old driver markup will need updating at the same time.
- **Not shown because the backend has no data for them:**
  - AI activity: "Redo", "Ask me first next time", and the "options compared" and "safety checks" sections. The "Why" section shows the team's log lines from just before the decision.
  - Orders: "Send invoice" and customer names.
  - Delivery: the photos stay on the phone. Only the number of photos is sent, because there is no file storage yet.
- **Telegram is not connected.** "Driver messages" shows messages sent from the dashboard and problems reported on the driver page, and it says so.
- "Connect a truck" shows a "not built yet" note. Real tracker onboarding doesn't exist.
- The super admin's other nav sections (Companies, Users, Billing, AI usage, Integrations, Support) aren't separate screens. The overview covers them on one page.
- I made two process slips, both fixed straight away: one `cd frontend` that changed directory, and one build that overwrote `docs/index.html` before the old page was saved. I restored it from git as `classic.html`.

**Not verified**
- **No browser was available, so nothing was clicked.** The checks were the TypeScript build, lint, and tests that read the built files and call the API the screens use. Layout, motion, dark mode and the signature pad have not been seen on a screen.

**Owner should check**
1. Start the app and open `/`. Sign in as each demo account and check which screen opens first:
   - admin opens the map
   - employee opens My shift
   - super opens Overview
   - guest opens the map, read only
   
   Then check light/dark, and the Lite mode switch.
2. On the map: click a truck to open its sheet, Refuel/Charge from Needs you, approve something, ask the AI team with Ctrl K, and simulate an event from the flask menu.
3. Fleet: filter, search with `/`, sort, Export CSV. AI activity: Undo an "Assigned J…" line and check the order goes back to New on the Orders board.
4. Orders: New order → Assign the suggestion. Stop the backend to see the offline banner and the queued change, then start it again and check the change sends.
5. **Driver page on a phone:** sign in as `driver` at `/driver-app.html`, then go through I've arrived → Loaded → Hand over → photos, name, signature → Delivered. Try it once in airplane mode. If it's good, tell me to swap it in for `driver.html`.
6. `/classic.html` is the old dashboard, kept as a fallback. Delete it when you're happy with the new one.

**Questions**
1. May I replace `docs/driver.html` with the new driver page once you've tried it on a phone?
2. Delivery photos: should they be uploaded and stored, and if so where? For example a disk on Render, or S3 / Cloudflare R2.
3. Should "Ask me first next time" become a real setting? For example: turn this kind of AI decision (reroute, assign, service booking) into an approval for this company.
4. Lite mode turns on for screens of 1440 px wide or less, which covers most laptops, exactly as DESIGN.md says. Is that what you want, or should the limit be lower (e.g. 1280)?
5. Can I delete `docs/classic.html` and the old `docs/app.js`/`style.css` once the new dashboard is approved?

**Push:** `git push origin nightly` succeeded (`cb1d29f..dc6420f`, plus this line). `main` was not touched.

## 2026-11-29 · NIGHT

**Setup:** working tree was clean, on `nightly`, `git merge main` → already up to date.

**New tool: a headless browser.** I installed `playwright` and its Chromium into `.venv` (not added to `requirements.txt`, it's only for checking). `nightly_logs/browser_check.py` (gitignored) starts the app in-process for a few seconds on port 8765 with test settings (rules mode, no `.env`, throwaway database), signs in, and takes a screenshot. So tonight's screens were actually looked at, not just built.

**Done**
- [x] **Map and trucks missing on localhost.** I reproduced it in headless Chromium: blank grey map, and a 1600 × 300 canvas on a 1600 × 900 screen. There were two causes, and the tile proxy was neither:
  1. MapLibre 6 loads its worker from `assets/maplibre-gl-worker.mjs`, and the Vite build never copied that file (404, "Worker failed to load"), so no tiles were drawn. Fix: `FleetMap.tsx` imports the worker with `?url` and calls `setWorkerUrl`, so the build now ships `docs/assets/maplibre-gl-worker-*.mjs`. `app.py` also registers `.mjs` as JavaScript, because browsers refuse a module worker served with the wrong type.
  2. MapLibre's own CSS (`.maplibregl-map { position: relative }`) has no cascade layer, so it beats Tailwind's layered `absolute inset-0`, and the map shrank to its content height. Fix: an outer div does the positioning, and MapLibre gets a full-size inner div. `.fm-veh` markers are now `position: absolute` (they were `relative`, which fought MapLibre's marker positioning).
  - Tile proxy: the `ALLOWED_ORIGINS` check was fine for localhost (same host, `localhost:5173` and `127.0.0.1` all pass). I added one thing: a browser or privacy extension that strips the Referer now still gets tiles on our own page, through `Sec-Fetch-Site: same-origin`, which pages can't fake. The vehicle feed was fine (`/api/state` returned 30 vehicles).
  - Tests: the worker is shipped and referenced, the map element isn't fighting MapLibre's CSS, and new tile-origin cases (Vite dev, localhost proxied to 127.0.0.1, no Referer, cross-site refused).
  - After the fix: full-size map with the OpenFreeMap basemap and the trucks around Riga.
- [x] **New driver page.** The React phone page is now `driver.html`, built from `frontend/driver.html`. Both dashboards already send drivers to `driver.html`, so drivers now land on it. The old page is `docs/driver-classic.html` (still uses `driver.js` / `driver.css`) and has a link to the new one. `/driver-app.html` is now a small page that forwards to `driver.html`.
  - Phone check at 390 × 844 in light and dark: amber outline on the current job, amber/ink buttons, big touch targets, nothing cut off. One fix: in dark mode the cards were the same colour as the page (`#1E1F22` vs about `#1D1E20`), so they disappeared. The page now uses plain `--fm-bg` in dark mode.
  - I couldn't delete or `git mv` files (both need approval in this run), so `frontend/driver-app.html` and `docs/driver-app.html` are both the forwarding page rather than deleted. Delete them whenever you like.
- [x] **Driving-time co-pilot (EU 561/2006).** The rules are in a new `backend/hours.py`, pure functions with 21 tests:
  - break after 4 h 30 of driving: 45 min, or 15 + 30
  - 9 h a day, 10 h at most twice a week
  - 56 h a week, 90 h in any two weeks
  - daily rest of 11 h (or 9 h, three times between weekly rests), finished within 24 h
  - weekly rest within 6 × 24 h

  `status()` returns the time left today and this week, the next break and rests, and the worst warning first (soon / now / over). It warns at: break due within 30 min, under 1 h left today, under 4 h left this week, daily rest due within 1 h, weekly rest due within 24 h. At 9 h it says a 10 h day is still allowed (if one is left) rather than "stop".
  - **Sim:** drivers start mid-week with seeded weekly hours. They use their own random generator, so the rest of the sim is unchanged for a given seed. LV-T03 and LV-V02 start near the 56 h limit so there is something to see. Weekly driving is counted. A new day stands for the daily rest, and after 5 days a new day stands for the weekly rest (the sim doesn't show rests as idle time). Dispatch now only plans trips that fit the 9 h day and the weekly and 2-week limits.
  - **Alerts:** the Dispatch Agent logs once when a working driver gets close to a limit, as an alert at "now" or "over".
  - **Screens:**
    - My shift: one line per truck with time left today and this week, the next break or rest, and warnings in colour.
    - Needs you (control centre, and My shift for the employee's trucks): drivers on a job close to a limit. A break that's just coming up is left out, because drivers take those on their own.
    - The vehicle sheet and fleet table use the real time left.
    - Driver phone: today, this week, weekly rest by, and a warning banner in LV / RU / EN.
- [x] **Profit-aware quotes.** The calculator is in a new `backend/quotes.py`:
  - cost = fuel or electricity + driver time (km ÷ 62 km/h + 40 min handling) + tolls
  - quote = cost ÷ (1 − margin), plus 20 % for urgent orders

  The rates are company settings (`pricing_*`): diesel, electricity, driver per hour, truck and van tolls per km, and target margin.
  - The defaults are my estimates: €2.08/L, €0.40/kWh, €16/h, €0.06/km for trucks, €0 for vans, 15 % margin.
  - Only the company admin can change them. They're hidden from the super admin's support view, like trip costs.
  - **Orders board** (company admin only): each order's price is compared with its cost, using the assigned vehicle and the empty drive recorded at assignment (or the suggested vehicle). Cards show a red "This order loses money: €X below its cost of €Y" or an amber "Low margin". The header shows "N orders lose money". Hovering the price shows the breakdown.
  - A **Quote** button opens the calculator and the pricing settings (read only for the guest view).
  - New orders typed in by hand are now priced by the quote. Only the company admin may type a price.
  - `GET /api/quote` is in the permission table for the company admin and the guest view.
  - New permission tests: employee, super and driver are refused, and the board, settings and new-order responses carry no prices or costs for them.
- [x] **Learning from Undo.**
  - **Reasons:** Undo now opens a dialog that asks why. It has quick reasons for each kind of action, or you can type one. The reason goes into the log and into a new database table, `company_memory`, so it survives restarts. AI activity lists it under "What the team learned". In API mode, the agents get the last 5 reasons for the same kind of decision in their prompt.
  - **Kinds:** every AI action now has a kind: `assign`, `reroute`, `service_trip` or `customer_notice`.
  - **Ask me first** is a real company setting (`ask_first`). The company admin turns it on with a tick box in the Undo dialog, or with the toggles at the top of AI activity. For those kinds, the AI team opens an approval instead of acting:
    - for the shared decisions (traffic, weather, urgent orders)
    - for routine dispatch: at most 3 open proposals at once, and "Not now" asks again in 30 min
    - for service trips: "Not now" snoozes 3 sim hours

    Employees can give a reason but can't change the setting (the API returns 403, and the dialog tells them who can).
- [x] **What-if simulator.** New `backend/whatif.py`. It copies the live world (holding the lock only for the copy) and runs two copies forward from the same moment, one as it is and one with the change. Both run to the same end time, up to 16 h.
  - The copies use straight-line routes (no API calls), no new random orders and no agents. Routine dispatch keeps going in both.
  - **Breakdown:** an order that isn't loaded yet goes back to the queue for another vehicle; a load already on board waits for the repair (default 150 min, adjustable).
  - **Added order:** shows which vehicle takes it and whether it arrives on time.
  - **Answer:** the deliveries that become late or get later, and the extra cost (fuel, repair + tow, €150 per late delivery). For an added order, the company admin also sees what the customer would pay and the profit.
  - `GET /api/whatif`: staff roles; costs are hidden from the super admin. It runs in about 0.2 s.
  - **Where:**
    - "What if…" in the flask menu (admin)
    - "What if it breaks down?" on the vehicle sheet (everyone who can see the map)
    - "Check the impact first" in New order
  - 9 tests, including one that checks nothing real changes (orders, vehicles, KPIs, log and counters).
- [x] **Orders from pasted text.** New `backend/parse_order.py`. Plain rules for English, Latvian (with case endings such as "no Jelgavas uz Liepāju") and Russian ("из Даугавпилса в Ригу"):
  - **Places:** the app's known places, pickup and drop-off from cue words or the order they're mentioned. "Riga" on its own becomes the Riga depot and is marked to check.
  - **Weight:** in kg or tonnes, with European number formats. Without a weight, pallets × 400 kg, marked as an estimate.
  - **Also read:** cargo keywords (mapped to the app's cargo types), urgency, a "by 14:00" / "līdz 14:00" / "до 14:00" deadline, and the customer (SIA …, a From: line, or the name under "Regards").
  - **Never creates an order by itself:** `POST /api/orders/parse` only returns the draft. A person checks and edits it in the "From a message" dialog on Orders, then presses Create order.
  - Create order now also takes a deadline and a customer; the cards show the customer.
  - 13 tests.
- [x] **Demo tour.**
  - **Start:** the account menu → "Demo tour (5 min)", or `/?tour=1` and sign in.
  - **Panel:** bottom right, 8 steps, a line to say for each, and a timer against 5:00. Each step moves the app itself (page, vehicle, the email and what-if dialogs).
  - **Sample data:** for the company admin, the start adds three sample orders (`POST /api/demo/sample`) with sample customers, tagged "Sample data" on their cards. The Baltic Wood order is priced below its cost, so the money step has something to point at. The guest view runs the tour read only.
  - The last step says what is real and what is sample. `DEMO.md` has a new section on it.
  - I walked through the tour in headless Chromium as admin and as guest: every step, dialogs open and close, no page errors.

**Tests:** `AGENT_MODE=rules .venv/Scripts/python.exe -m pytest tests -q` → **178 passed** (94 at the start of the night, so 84 new). `npm --prefix frontend run build` passes, and `lint` shows only the 4 warnings in `FleetMap.tsx` that were already there. I ran the tests and the build before every commit. No paid API was called. The headless Chromium checks used test settings (no `.env`, throwaway database).

**Not done / limits**
- **Graphify was not updated.** Running `graphify.exe` needs approval in this unattended run (blocked every time, even `--help`), so `graphify-out/` is from 28 Nov. Please run a code-only update, or allow the exe for night runs.
- I couldn't delete files (`git rm`, `git mv` and `rm` need approval). The only effect is the two `driver-app.html` forwarding pages mentioned above.
- I made one process slip: a `cd frontend` while looking at a package file. I went straight back to the repo root and nothing was run from there.
- **Driving-time co-pilot:** a planning aid, not a legal record. It has no tachograph data and doesn't cover two-driver crews, ferry or train breaks, compensation for reduced weekly rests, or the emergency exception. The sim treats a new day as the daily rest and, after 5 days, as the weekly rest.
- **Long orders:** dispatch can't take an order that needs more than one driving day (for example Liepāja → Rēzekne, about 500 km). The sim has no multi-day trips, so such orders wait in the queue. What-if shows "no vehicle could take it". This was already true before tonight, but the co-pilot makes it visible.
- **Translations:** the LV and RU strings for the driver-hours warnings are mine. Please have a native speaker check them.
- Quote rates (driver €16/h, tolls €0.06/km for trucks) are my estimates for a Latvian carrier.
- The tour's sample orders stay in the queue like real ones until they're delivered (they're tagged). They aren't added again while the earlier ones are still open.

**What to test in the browser** (sign in at `/`; demo passwords are on the login page)
1. **Map on localhost:** run the app and open `http://localhost:8000/`. The map should fill the screen with streets and the trucks around Riga, and DevTools → Network should show no 404 for `maplibre-gl-worker`. Then try `npm --prefix frontend run dev` (port 5173) the same way. With a TomTom key, the traffic layer should show.
2. **Driver page on a real phone:** sign in as `driver` at `/driver.html`. Check the amber outline on the job, the buttons, light and dark mode, and the LV / RU / EN switch. Then go through Arrived → Loaded → Hand over → Delivered. `/driver-classic.html` is the old page; `/driver-app.html` should forward to the new one.
3. **Co-pilot:**
   - As `employee`, My shift: each truck has a time line, and LV-T03 shows "3 h 30 of driving left this week" in colour.
   - As `admin`: Needs you lists LV-T03 while it's on a job; clicking LV-T03 shows the warning in the vehicle sheet.
   - As `driver` (LV-T01): the card shows "This week … left" and "Weekly rest by …".
4. **Quotes:**
   - As `admin`, Orders: check the "N orders lose money" badge and the red "This order loses money" cards. Hover a price to see the breakdown.
   - Open Quote, change the margin to 25 %, Save, and check the quote changes.
   - As `employee`: no prices, no Quote button, no money warnings.
5. **Undo:**
   - As `admin`, AI activity: press Undo on an assignment, pick "Wrong vehicle for this load", tick "Ask me first next time", and Undo.
   - "What the team learned" should list the reason, and the "Assigning orders" toggle should be on.
   - Within a minute, Needs you should get "Assign J… to LV-…?" cards instead of automatic assignments. Approve one, then turn the toggle off again.
   - As `employee`: the Undo dialog asks for a reason, but has no tick box.
6. **What if:**
   - Click a truck that has a load, then "What if it breaks down?". Try 480 min and check which deliveries become late and the cost.
   - Orders → New order → fill it in → "Check the impact first".
7. **From a message:** Orders → "From a message". Paste a real customer email (EN, LV or RU) and check what it read and what it missed. Fix anything wrong, then Create order.
8. **Demo tour:** as `admin`, open `/?tour=1` and go through all 8 steps with Next. Time it. The sample orders should show the "Sample data" tag. Try it once as guest too.

**Questions**
1. **Money warning for dispatchers:** should they see "this order loses money" without the amounts? Tonight only the company admin (and the guest view, which mirrors the admin) sees it.
2. **Guest view:** it sees prices and the Quote dialog (read only) because it mirrors the admin. For a professor that's fine; for a carrier meeting, do you want prices hidden from guests?
3. **Multi-day trips:** should orders longer than one driving day (about 450 km and up) be planned over two days with a night's rest, or offered to a two-driver crew?
4. **Ask me first:** routine dispatch shows at most 3 proposals at a time. Is that a good number, or should it be a setting?
5. **Sample orders:** should "End the tour" remove the sample orders, or should they stay until they're delivered (as now)?

**Push:** see below.

## 2026-11-29, DAY run

**Tasks done:** none. Both Daytime tasks in NIGHTLY_TODO.md were already ticked [x] (sample fuel/charger labels, refuel savings in the dashboard), so there was nothing left to do.

**Checks:** working tree clean, on `nightly`, `git merge main` was already up to date. No code changed, so no tests or graph update were needed.

**Skipped:** nothing.

**For the owner:** please add new Daytime tasks to NIGHTLY_TODO.md for the next DAY run.

**Questions:** none new. The 5 questions from last night's report are still open.

**Push:** failed. `git push origin nightly` needed approval that this unattended run could not give. The report commits are only local on `nightly`, so please push them.

## 2026-11-30 · NIGHT

**Setup:** the working tree was clean, I was on `nightly`, and `git merge main` said "Already up to date".

**Done: all 8 Tonight tasks, one commit each**
- [x] **Guest view hides money.**
  - The guest view no longer gets prices, costs, quotes, margins, savings, revenue or "loses money" warnings. Only the company admin sees money (`ADMIN_VIEW` is now the admin only).
  - The filtering is on the server, not just hidden in the UI. Every JSON answer to a guest goes through `auth.hide_money`: money fields become `null` (the UI already hides a figure that is null), and amounts written in text, like "about EUR 42" in the log or on approval cards, show as "EUR ··". This also covers any endpoint added later.
  - The Quote calculator (`GET /api/quote`) is now for the company admin only. The tour's money step tells guests that the money is for the admin.
  - Tests: `money_left()` walks every answer a guest can read (state, orders board, actions, memory, settings, what-if, history) and fails on any money it finds. A second test checks that the admin still sees all of it.
- [x] **End the tour cleans up.**
  - End the tour (the button, or Shift+Esc) calls the new `POST /api/demo/sample/remove` (company admin only). The sample orders leave the board, the live fleet and the saved history.
  - A vehicle on a sample order stops and waits. If it is on a break, refuel or repair, it finishes that first, then waits.
  - Pending approvals about the sample orders are dropped.
  - Delivered sample orders come off today's totals (deliveries, revenue, late penalties). The fuel they used stays counted, because it really was driven.
- [x] **Security before any merge into main.**
  - **Passwords:** each demo password now comes from an environment variable: `FLEETMIND_PW_ADMIN`, `FLEETMIND_PW_EMPLOYEE`, `FLEETMIND_PW_DRIVER`, `FLEETMIND_PW_DRIVER2` and `FLEETMIND_PW_SUPER`. The current values are only local defaults. A password set in the environment is never shown on the login page, and it replaces the saved password on the next start.
  - **PUBLIC_DEMO=1:** the login page lists the demo accounts without passwords. Tapping one fills in the username only. Both the React page and the classic page handle this.
  - **Login rate limit:** after 10 failed sign-ins in 5 minutes from one IP, or for one username, sign-in returns 429 with Retry-After, even with the right password. Successful sign-ins don't count. You can change the limits with `LOGIN_FAILS_PER_WINDOW` and `LOGIN_WINDOW_S`.
  - **Secret scanner:** `scripts/scan_secrets.py` scans every tracked file and every file version in the git history. It reports where something looks like a secret and what kind it is, plus a short fingerprint, but never the value. It never opens `.env` files; if one is tracked or was ever committed, it reports only that. **Result tonight: "No secrets found"** (1,939 tracked files, about 2,100 file versions in the history). A test runs it on this repo every time.
  - The README has a new "Before a public deploy" section.
- [x] **Company setup from a file.**
  - Fleet → "Import from file" (company admin only). You pick Depots, Vehicles or Drivers and choose a CSV file (comma, semicolon or tab separated) or an Excel `.xlsx` file. Excel files are read with the Python standard library, so no new package was needed.
  - **Preview:** the server reads and checks the file and saves nothing. The dialog shows the rows, every error with its row and column, and warnings, such as latitude and longitude that look swapped or a vehicle that already exists and will be updated. A file with any error can't be saved.
  - **Columns** match common names in English and Latvian (plate, depot, capacity kg, …). Decimal commas work.
  - **What gets saved:**
    - Depots become places you can pick in orders.
    - New vehicles start at their home depot with a full tank and a rested driver.
    - A vehicle with the same id is updated. If it is on a job, it keeps its type and depot until it is free.
    - Each driver's name goes onto their vehicle, with phone and licence.
  - Saved rows are applied again after a restart. Imported depots don't change the sample simulation's random orders.
- [x] **Multi-day trips.**
  - One driving day is 9 h. At a long-haul average of 50 km/h that is 450 km, so orders of 450 km and more are "2-day trips", with a deadline that allows for the night rest.
  - `hours.plan_trip` plans the trip for each candidate driver's actual hours: a 45 min break after 4 h 30 of driving, at most 9 h of driving a day (no 10 h extension is planned in), an 11 h rest that starts within 13 h of the start of the driving day, and the 56 h / 90 h limits.
  - Dispatch refuses a driver if the trip would need more than one night's rest, or if there isn't enough weekly driving time left.
  - In the sim, the truck really stops for the 11 h rest: at the planned point, or earlier if the driver's daily hours run out first. For these trucks the "new day counts as rest" shortcut is switched off.
  - **Orders board:** a "2-day trip" badge, plus "night rest 11 h from Day 1 19:40, about 120 km after …; arrives Day 2 …". **What-if:** the plan, and when the rest started in that run. The vehicle status shows "Night rest (11 h)".
- [x] **Autonomy metrics.**
  - For each action kind (assign, reroute, service trip, customer notice) the app counts three things: decisions the AI made on its own, decisions that needed approval, and automatic decisions a person undid.
  - An action applied after a person approved it is marked "approved" and is not counted as automatic. Decisions inside what-if copies are not counted.
  - The counts are saved by calendar week (ISO week, UTC). `GET /api/autonomy` returns them, together with how each rate is defined.
  - **AI activity:** a line with this week's Autonomy rate and Undo rate. It opens into a table per kind with a week picker. Each decision in the details panel says "Decided on its own" or "Approved by a person".
- [x] **Savings report.**
  - Reports → Savings report (company admin only). It shows four figures, each with what it is based on and how it was worked out:
    - **Fuel saved:** litres × (Latvian average price − the station's price), minus the fuel used for the detour.
    - **Late deliveries avoided:** reroutes where, by the Route Agent's estimate at the time, the order would have been late waiting in the jam but was on time with the detour.
    - **Decisions handled automatically:** from the autonomy counts.
    - **Planning time saved:** each automatic decision × the minutes a dispatcher would spend on it by hand. I picked the minutes as estimates (assign 4, reroute 6, service 5, customer notice 3), and the report says they are estimates.
  - Everything from the simulation is tagged "Sample data".
  - You can pick any of the last 12 weeks. **Export CSV** gives `/api/report/savings.csv`, which opens in Excel (UTF-8). **Print** prints only the report.
- [x] **Telegram bot skeleton.**
  - `backend/telegram_bot.py`.
  - **Driver commands:** `/job`, `/arrived`, `/loaded`, `/delivered [receiver]`. They go through the same `driver_action` as the phone page, so the same rules apply. I added `/loaded`, because a trip can't move from pickup to delivery without it.
  - **Company admin:** `/summary`, plus a daily summary at `TELEGRAM_SUMMARY_AT` (default 18:00 UTC). It covers operations only; no money is sent to Telegram.
  - **Connecting:** the admin gets a one-time code from `POST /api/telegram/link-code`, and the person sends `/start CODE` to the bot. No passwords go over Telegram.
  - **Webhook:** `POST /api/telegram/webhook` checks Telegram's secret header, and answers 404 while the bot is off.
  - **Off by default:** the bot runs only with `TELEGRAM_ENABLED=1` and `TELEGRAM_BOT_TOKEN`. There is no real token anywhere. The tests use fake messages and a fake transport, and nothing was sent.

**Tests:** `AGENT_MODE=rules .venv/Scripts/python.exe -m pytest tests -q` → **259 passed** (178 at the end of last night, so 81 new). The full suite passed twice in a row after the last fix. `npm --prefix frontend run build` passes. `lint` shows warnings only, all of them in code that was already there. I ran the tests and the build before every commit. No paid API, Telegram or other outside service was called.

**Changes to existing tests (please look)**
- `test_quotes`: the guest now gets 403 from the Quote calculator. This is task 1.
- `test_whatif`: "an order too long for one driving day is not taken" is now "… becomes a two-day trip". This is task 5.
- `test_energy_stop` and `test_roles` (undo): these needed an idle truck in the shared, live test world. Two-day orders now keep trucks busy longer, so they sometimes found none. A small helper (`tests/helpers.py`) now frees one truck for them. The app itself is unchanged by this.

**Not done / limits**
- **Graphify was not updated:** `graphify.exe update .` needs approval in this run (I tried from Bash and from PowerShell), so `graphify-out/` is from the start of the night. Please run it once.
- **Rate limit:** the client IP comes from `X-Forwarded-For` (Render puts the real IP first). Someone who fakes that header can dodge the per-IP limit, but the per-username limit still holds.
- **Passwords:** until you set `FLEETMIND_PW_*` on Render, the hidden passwords are still the public defaults in `auth.py`. Hiding them with PUBLIC_DEMO doesn't make them secret.
- **Company setup** adds and updates; it never removes the 30 sample vehicles. See question 1.
- **Two-day trips:** the plan uses 50 km/h. The simulated trucks drive faster, so they usually arrive earlier than planned, but still with the night rest. Two-driver crews aren't modelled.
- **Savings report:** "late deliveries avoided" only counts reroutes (not weather notices, which move the deadline instead of avoiding lateness). Weeks are real calendar weeks, so a demo shows only "This week".
- **Telegram:** this is a skeleton. Link codes are kept in memory (a restart forgets codes not yet used; connected chats are saved). The bot sends no photos or signatures. The daily summary is sent at most once a day per running server.

**What to test in the browser** (sign in at `/`)
1. **Guest view hides money:**
   - Sign in with "View as guest". Check the top bar, Orders, Reports, AI activity, approval cards and the log. There should be no € amounts, no Quote button and no "loses money" cards. Amounts in log text show as "EUR ··".
   - Then sign in as `admin` and check that all the money is back.
2. **End the tour:**
   - As `admin`, open `/?tour=1`. The three "Sample data" orders appear on Orders.
   - Press X (or End the tour on the last step). A toast says they were removed, and they are gone from Orders and from Reports → History → Orders.
   - A truck that had one should now say "Free".
3. **Security:**
   - Run with `PUBLIC_DEMO=1`. The login page lists accounts without passwords, and tapping one fills in only the username.
   - Set `FLEETMIND_PW_ADMIN=<something>` and restart. The old admin password stops working and the new one works.
   - Type a wrong password 10 times. The 11th try says "too many failed sign-ins: try again in … s".
   - Run `.venv/Scripts/python.exe scripts/scan_secrets.py`.
4. **Company setup:**
   - As `admin`, Fleet → Import from file. Import Depots first, then Vehicles, then Drivers.
   - Try a file with mistakes (an unknown depot, a bad plate). The error list names the row and column, and Save stays disabled.
   - A good file saves, and the new vehicles appear in the Fleet table and on the map. Try an `.xlsx` saved from real Excel, and a CSV with semicolons from Latvian Excel.
5. **Two-day trips:**
   - Orders → New order, Port of Liepāja → Rēzekne, 8,000 kg. The card shows "2-day trip" and the night-rest plan. The deadline shows "Day 2 …".
   - Press "Check the impact first" to see the plan in what-if.
   - Speed the sim up and watch the truck's status change to "Night rest (11 h)" and then continue.
6. **Autonomy:** AI activity → the "This week … Autonomy rate … Undo rate" line. Open it and check the per-kind table. Undo something, and within about 20 s the Undo rate goes up. With "Ask me first" on for assignments, "Needed approval" goes up.
7. **Savings report:**
   - As `admin`, Reports. Check the four figures, the "How it was worked out" texts and the Sample data tags.
   - Export CSV and open it in Excel; check that "ā" and "€" show correctly.
   - Press Print: only the report should print, without buttons.
   - As `employee` or guest, there is no Savings report.
8. **Telegram (optional, needs your own test bot):**
   - Create a bot with @BotFather. Set `TELEGRAM_ENABLED=1`, `TELEGRAM_BOT_TOKEN` and `TELEGRAM_WEBHOOK_SECRET` in `.env`.
   - Point the webhook at `https://<host>/api/telegram/webhook` with that secret.
   - Get a code with `POST /api/telegram/link-code {"username":"driver"}`, then send `/start CODE`, `/job`, `/arrived`, and so on.

**Questions**
1. **Company setup:** should importing your own vehicles remove (or hide) the 30 sample vehicles? Or should there be a "replace the sample fleet" option?
2. **Two-day trips:** is 50 km/h the right planning speed for Latvian long-haul (it sets the 450 km line)? And should a two-driver crew option come next?
3. **Planning time saved:** are 4 / 6 / 5 / 3 minutes per assignment / reroute / service trip / customer notice realistic for your dispatchers? Tell me better numbers if you have them.
4. **Telegram:** should drivers also be able to send photos and report a problem from the bot? Should the daily summary time be a company setting rather than an environment variable?
5. **Render:** shall I add `PUBLIC_DEMO=1` and the `FLEETMIND_PW_*` variables (as "set in the dashboard") to `render.yaml`? I didn't change deploy settings myself.

**Push:** `git push origin nightly` worked (49e2afc..3939d68), and this line was pushed after it. `main` was not touched.

## 2026-12-01, NIGHT mode

**Start checks:** the working tree was clean and I was on `nightly`. `git merge main` said "Already up to date".

**Tasks done:** none. There were no open tasks. Every Tonight task in NIGHTLY_TODO.md is ticked `[x]` (finished on the night of 2026-11-30), and so are both Daytime tasks.

**Skipped:** nothing. I did not run Graphify because I changed no code.

**What to check:** nothing new. The browser checklist and the 5 questions from the 2026-11-30 report are still open.

**Next:** add tasks for tomorrow night to NIGHTLY_TODO.md under "Tonight".

## 2026-12-02 · NIGHT

**Setup:** the working tree was clean, I was on `nightly`, and `git merge main` said "Already up to date". At the start: 259 tests passed.

**Done: tasks 1–8 of the Tonight list, one commit each. Not done: tasks 9–11** (see "Not done tonight" below)

- [x] **Savings report bug** (`e8785a2`).
  - **Cause:** the code is correct. `GET /api/report/savings` and `.csv` have an admin rule, and an admin gets 200 in the tests. "not allowed" is the answer for a route **the server has no rule for at all**, so the server you were talking to was older than the dashboard. Likely: a local server started before the 2026-11-30 night and not restarted, or GitHub Pages talking to the Render backend, which deploys `main` (`main` is far behind `nightly` and has no savings report).
  - **Fix:** that answer now says "this server doesn't know GET /api/…; if the dashboard was just updated, restart the server or deploy the same version". New test: every `/api/...` path the dashboard calls must have a server rule, and the admin must get through on every report route.
  - **Past weeks:** under the report there is a "Past weeks' reports" table (12 weeks: fuel saved, late avoided, automatic decisions, planning time) with **Open** and **CSV** on each row. New endpoint `GET /api/report/savings/weeks` (admin only).
- [x] **Trucks follow the roads** (`f12f982`).
  - The trucks already used OSRM when there was no TomTom or HERE key, but with `overview=simplified`, which cuts corners. Now: `overview=full`, thinned on the server (Douglas-Peucker, 10 m), so a truck never drifts more than about 10 m off the road and `/api/state` stays small.
  - **Cached:** OSRM routes are kept in memory and in `backend/route_cache.json` (in `.gitignore`; `ROUTE_CACHE` changes the path), so a restart doesn't ask the public OSRM server again. One entry serves every vehicle on the same trip, because OSRM ignores truck size.
  - **Fallback:** straight lines only when every provider fails, and those are never saved, so the next trip tries the roads again. What-if copies now use a saved road route when there is one (still no network call in a what-if).
  - **Test with a stored route:** `tests/data/osrm_riga_jelgava.json`. **It is hand-made, not a real OSRM answer:** fetching a real one needed approval in this run. It is in OSRM's format and bent like a road; `tests/data/make_osrm_fixture.py` makes it. The test drives a truck along it and checks that it stays within 15 m of the road and really leaves the straight line.
- [x] **Breakdowns in Needs you** (`45cfb20`).
  - `/api/state` has a new `problems` list: one card per broken-down vehicle, with **the deliveries it affects** (load on board, needs a vehicle, "late if it waits (N min)") and **a suggested fix**:
    - the AI team's breakdown approval is waiting → "Approve the AI team's plan: Send LV-T05" with **Review** (the separate approval card is folded into this one);
    - otherwise the best free vehicle → "Send LV-T07 for J12: 8 km away, ETA 14:20, on time" with a one-click **Send LV-T07** (dispatchers and the admin);
    - otherwise "No free vehicle can take over…" or "Wait for the repair (ready about 15:10); the deliveries are still on time".
  - **What-if:** a run with late deliveries now has a **suggested fix**. For a breakdown with the load on board, a replacement takes the load over at the breakdown site, and that is **run on a third copy**, so it says "With this fix: N late instead of M". A card marked **"What-if, not real"** appears in Needs you until you dismiss it or run the next what-if.
  - Also fixed: assigning by hand an order whose load is at a breakdown site now plans from that site, not from the original pickup.
  - My shift (dispatchers) shows the same problem cards for their trucks.
- [x] **Replace the sample fleet** (`533f365`).
  - Fleet → Import from file → Vehicles: a new checkbox **"Replace the 30 sample vehicles with the vehicles in this file"**. The preview says "replaces the 30 sample vehicles", and the Save button says how many go.
  - On save: the sample vehicles leave the map and the fleet list. An order not yet loaded goes back to the queue; a load on board is handed over where the vehicle is (like after a breakdown); pending approvals about them are dropped. **This stays after a restart.** A sample id that is in your file (e.g. LV-T01) is kept as your own vehicle.
  - `render.yaml`: `PUBLIC_DEMO: "1"` and `FLEETMIND_PW_SUPER/ADMIN/EMPLOYEE/DRIVER/DRIVER2` with `sync: false` and the comment "set in the dashboard". No values are in the file.
- [x] **Company settings page** (`9247513`).
  - New **Settings** page in the top bar, for the company admin only (the guest view doesn't get it).
  - Sections: **Company details** (name, address, registration number, VAT number; a Latvian VAT number must be LV + 11 digits), **Pricing and approvals** (the 6 rates and the dispatcher approval limit), **Ask me first** (a switch per kind), **Telegram** (on/off for the company, daily summary time in UTC; the bot follows both, and the page says when the bot isn't running on the server), **Users and roles** (who can sign in and what each role can do).
  - A save with any bad value now saves nothing (before, a bad approval limit could come after other fields were already saved).
  - Permission tests: only the admin can change anything; employee and driver can't read settings; support and the guest read them without pricing; only admin and support read the users list.
- [x] **Invoices** (`33f3f35`).
  - Reports → **Invoices** (company admin only): "Delivered, no invoice yet" with **Make invoice**, and the invoices made, with **Print** and **Download**.
  - Seller details come from Settings. An invoice is **refused until the name, address, registration number and VAT number are set** (a Latvian invoice must show them); the panel links to Settings.
  - **VAT (PVN) 21%.** I took the order's price as the price **before** VAT (see question 2). Payment is due in 14 days.
  - **Numbers:** `FM-<year>-0001`, `FM-<year>-0002`, … per company, with no gaps (taken under the database write lock). Asking again for the same order gives the same invoice and number.
  - **Never sent:** it is only made when you press the button, and only shown, printed or downloaded. A test fails if making an invoice touches the network.
  - The printable page is HTML (A4 print styles). Download saves that HTML; **there is no PDF file** (that would need a new package), but the browser's Print → "Save as PDF" makes one.
- [x] **Redo in AI activity** (`59362c6`).
  - After an Undo, the row and the details panel have a **Redo** button. It follows the same rule as Undo: the admin, or a dispatcher on their own trucks. The endpoint is `POST /api/actions/{id}/redo`.
  - **Assignment:** the order goes back to the same vehicle if the order is still waiting and the vehicle is free and still able to take it (driver hours, range, health, size). Otherwise it says why, e.g. "Can't redo: J12 has been given to LV-T07 meanwhile" or "LV-V03 is busy now (to pickup, J15)".
  - **Reroute:** the vehicles go back around the incident while it lasts and they are still driving to that stop. Otherwise it says "the incident is over…".
  - **Service trip:** the vehicle is sent again if it is free. Otherwise it says "busy now… the Maintenance Agent asks again when it is free".
  - Customer notices can't be undone, so they have no Redo.
  - A redone action shows "Redone by …" and can be undone again. When Redo isn't possible, the reason stays on the row ("Can't redo: …").
  - A Redo does not take the undo back out of the autonomy metrics (see question 4).
- [x] **Delivery photos** (`6655aab`).
  - **Driver page:**
    - The phone shrinks each photo to about 1600 px JPEG (this also turns iPhone HEIC into JPEG) and **sends it straight away**. Each thumbnail says "Photo sent", "Photo waits for signal" or "Photo not sent".
    - Without signal, the photos wait on the phone. They go before the Delivered action, also from the offline queue.
    - If the phone's storage is full, the waiting actions are kept and the photos are dropped.
  - **Server:** `POST /api/driver/photo` (drivers only) checks:
    - **at most 5 MB** per photo, and at most 10 photos per order;
    - that the bytes are **really a JPEG, PNG or WebP**: it reads the file's own signature, not the name or the browser's type.
    - Files go to `PHOTO_DIR` (default `backend/photos/`, in `.gitignore`) as `<order>/<random id>.<jpg|png|webp>`. Ids are checked, so a path can't leave that folder.
  - **Office:** a delivered order on the Orders board has a **Photos (N)** button. It shows the photos to the **company admin and dispatchers** (`GET /api/orders/{id}/photos/{photo}`). The guest, support and drivers get 403.
  - **⚠ Render:** the free plan's disk is **wiped on every redeploy or restart**, so photos don't last there. The viewer then says "no longer on the server". Real use needs a paid persistent disk mounted at `PHOTO_DIR`, or object storage (question 5).

**Not done tonight** (still open in NIGHTLY_TODO.md, in order)
- [ ] **LV / RU / EN everywhere:** not started.
  - It means moving every string on every screen (about 20 components) into translations, plus a language setting per user. I couldn't finish that properly in what was left of this run, and a half-translated app would be worse than none. Tasks 10 and 11 come after it in the list, so I stopped here.
  - Only the driver page has LV/RU/EN already. I added 3 new driver strings there. **Please have a native speaker check them:**
    - LV: "Foto nosūtīts / Foto gaida signālu / Foto nav nosūtīts"
    - RU: "Фото отправлено / Фото ждёт сигнала / Фото не отправлено"
- [ ] **Phone, tablet and accessibility:** not started (it comes after task 9).
- [ ] **Final frontend walkthrough:** not started (it comes after task 9).

**Tests:** `AGENT_MODE=rules .venv/Scripts/python.exe -m pytest tests -q` → **335 passed** after the last task (259 at the start, so 76 new). Before every commit I ran the tests and the build (`npm --prefix frontend run build`, which includes the TypeScript check). `lint` shows only the 4 warnings in `FleetMap.tsx` that were already there. No test called a paid API, Telegram, OSRM or any other outside service.
- `test_service_trips_ask_first` failed once in the full run after task 1 and passed when run on its own. This is the known flaky test from the rules.
- **Another flaky test, also there before tonight:** `test_setup_import::test_depots_then_vehicles_then_drivers_from_csv_and_excel` failed once in a full run after task 7. It passed in the next two full runs and on its own.
  - Cause: it checks that a newly imported vehicle is still "idle", but the app's live simulation keeps running during the tests and can give that vehicle an order first.
  - Pausing the live world during that test would fix it.
- **Graphify:** `graphify.exe update .` ran from Bash after every task and worked each time.

**Changes to existing tests (please look)**
- `test_routing`: the fixture now uses a throwaway route cache, and the "straight line" test clears the saved file too (otherwise the saved road route is used, which is the new, wanted behaviour). Its fixture also stops the app's own running simulation from routing through the fake HTTP. Before, `test_routing.py` failed when run on its own.
- `test_telegram::test_api_while_off`: `/api/telegram` has two new fields (`company_on`, `summary_at`).

**Limits**
- **Savings report:** if the "not allowed" came from GitHub Pages talking to Render, it will stay until `main` gets these changes. Only you merge into `main`.
- **Stored route:** it is hand-made (task 2). The test proves that trucks follow the geometry they get. With a real OSRM answer, that geometry is the real roads.
- **Problem cards:** "late if it waits" is a rough estimate: straight line × 1.25 at 62 km/h, starting after the repair.
- **Replacing the sample fleet:** the demo dispatcher's 12 assigned trucks and the demo driver accounts (LV-T01, LV-V01) still point at sample vehicles.
  - After a replacement, the dispatcher has no trucks of their own, and the driver page says "no vehicle is linked".
  - You can reassign the dispatcher's trucks (`POST /api/users/{username}/trucks`). The demo driver accounts can't be linked to your own vehicles yet.
- **Telegram summary time** is in UTC, as before. Riga is UTC+2 in winter and UTC+3 in summer.
- **Invoices:** HTML, not PDF. One invoice per order (no credit notes or corrections yet). The price is taken as before VAT.

**What to test in the browser** (restart the server first, see task 1; sign in at `/` as `admin` unless a step says otherwise)
1. **Savings report:**
   - Open Reports. The report loads, with no "not allowed".
   - Below it, "Past weeks' reports" lists 12 weeks. **Open** switches the report to that week. **CSV** downloads `fleetmind-savings-<week>.csv`.
2. **Trucks follow the roads** (no TomTom/HERE key, or `ROUTING_PROVIDER=osrm`):
   - Zoom in on a moving truck. It follows the road bends instead of cutting corners.
   - After a restart, `backend/route_cache.json` exists and repeated trips get their route at once.
   - Without internet, new trips become straight lines. Roads come back when the connection does.
3. **Breakdowns in Needs you:**
   - Simulate a breakdown with a loaded truck selected. The card lists the order ("load on board", deadline) and "Suggested fix: Approve the AI team's plan: …" with **Review**.
   - Reject that approval. The card now suggests "Send LV-… for J…", and its button assigns the order.
   - Sign in as `employee` and check the same card in My shift.
   - What if… → a loaded truck breaks down, repair 600 min. The result shows "Suggested fix … With this fix: N late instead of M". Needs you gets a "What-if, not real" card with Dismiss.
4. **Replace the sample fleet:** use a copy of the database (`DATABASE_URL`), because there is no "bring the sample fleet back" yet.
   - Fleet → Import from file → Vehicles. Tick "Replace the 30 sample vehicles…" and choose a 2-row CSV (`id,type,home depot`). The preview and the button say that 30 sample vehicles will be removed.
   - Save. Only your vehicles remain on the map and in Fleet, and the orders they were on are back on the board.
   - Restart. It stays like that.
   - Check `render.yaml` before applying it on Render. Render will ask for each password value.
5. **Settings:**
   - Fill in the company details, with VAT number `LV40003012345`. `LV123` is refused, and then nothing is saved.
   - Change a pricing rate and the approval limit.
   - Flip an Ask me first switch. AI activity shows the same.
   - Turn Telegram off and set a summary time.
   - The users table lists the demo accounts.
   - As `employee` or the guest there is no Settings tab, and `/#settings` goes to the home screen.
6. **Invoices:**
   - Without the step 5 details, Reports → Invoices asks for them first.
   - With them, press Make invoice on a delivered order. Check the number (FM-2026-000N), the 21% VAT and the totals.
   - **Print** opens the print dialog (allow pop-ups). **Download** saves `invoice-….html`.
   - The next invoice's number is one higher. Making the same order's invoice again keeps its number.
7. **Redo:**
   - In AI activity, Undo an assignment, then Redo it. The order goes back to the same truck.
   - Undo another one, assign that order to a different truck on Orders, then Redo. It says "Can't redo: … has been given to … meanwhile".
8. **Delivery photos** (on a phone, as `driver`; speed up the sim so the truck gets a job):
   - At delivery, add 2 camera photos. Each says "Photo sent". Finish the delivery.
   - As `admin` or `employee`: Orders → Delivered → that order → **Photos (2)** shows them.
   - In airplane mode a photo says "Photo waits for signal". Both the photo and the delivery are sent when the signal comes back.
   - The guest has no Photos button.

**Questions**
1. **Savings report:** where did you see "not allowed": on your PC (`run.bat`), or on GitHub Pages with Render? If it was Render, the fix needs `nightly` merged into `main`.
2. **Invoices:**
   - Is the order price before VAT, as I assumed, or does it include VAT?
   - Should the number prefix be something other than "FM", e.g. your company's initials?
   - Is 14 days the right payment term?
3. **Sample fleet:** should there be a "bring the sample fleet back" button in Settings, or is replacing it one-way?
4. **Redo and metrics:** should a Redo take the undo back out of the Undo rate? Right now it stays counted.
5. **Photos on Render:** a persistent disk costs money, so I didn't add one. Should photos go to a paid disk or object storage later, or is losing them on redeploy fine for the demo?
6. **Languages (task 9):**
   - Should the dashboard's language be saved per user in the database, or kept in the browser like the driver page?
   - Should company data (place names, cargo) stay exactly as typed?
7. **Earlier questions (2026-11-30):** tonight's work answers Q1 (replace the sample fleet), Q5 (`render.yaml`) and the second half of Q4 (summary time is now a company setting). Q2, Q3 and the first half of Q4 are still open.

**Push:** `git push origin nightly` worked (8dda13c..a8760d4), and this line was pushed after it. `main` was not touched.

---

## Night run 2026-12-03 (mode: NIGHT): blocked, no tasks done

**Tasks done:** none. **Tasks 9 to 13 are still on the list for tomorrow.**

**Why I stopped:** this run could not run Python.
- `python` is only the Windows Store shortcut and fails with "Python was not found" (exit 49).
- `py` and the Graphify path need an approval prompt. Nobody can answer one in an unattended run.
- The rules say to run the tests before every commit. I did not want to commit code I could not test, especially a PDF library and the VAT changes to prices and invoices.
- The start-up checks passed: the working tree was clean, I was on `nightly`, and `git merge main` said "Already up to date".

**What the owner should check**
- Run `python --version` in the same terminal that `night.bat` uses. If it fails, turn off the Store alias (Settings > Apps > Advanced app settings > App execution aliases), or point `night.bat` at the full path of the real Python.
- Check that the unattended run is allowed to run Python and `graphify.exe` without a prompt. The permission settings for night runs probably need those commands allowed. The 2026-12-02 night did run them. The last commit, "Night runs use sonnet instead of opus", may have changed how this run starts.

**Notes for tomorrow's run**
- Task 9 (languages) is the biggest. The UI is about 4,700 lines, and `frontend/src/driver/i18n.ts` already has a working LV/RU/EN pattern to build on.
- Tasks 12 and 13 are small and can be done first if task 9 is too big for one run. Task 12 needs a PDF library. None of reportlab, fpdf or weasyprint is confirmed installed. I couldn't check.
- Task 13: `backend/invoices.py` already treats `price_eur` as before VAT and adds 21% on top. The work is to add "excl. VAT" labels wherever money shows in the UI (Orders, quotes, Overview and others), plus a test.

**Questions:** the open questions from the 2026-12-02 report are unchanged (per-user language storage, price including or excluding VAT, invoice prefix, payment term).

---

## Night run 2026-12-04 (mode: NIGHT)

**Start-up:** the working tree was clean and I was on `nightly`. `git merge main` said "Already up to date". Python ran fine from `.venv/Scripts/python.exe`, so last night's block is solved.

**Tasks done**
- **Invoice as PDF** (commit 7b86b65).
  - Each invoice under Reports → Invoices → Made now has a **Download PDF** button. It downloads `invoice-FM-YYYY-NNNN.pdf`.
  - The PDF has the same content and layout as the printed invoice: the sample banner, number, dates, seller details, Bill to, the line, the totals with VAT (PVN) 21%, and the order note.
  - New route: `GET /api/invoices/{number}.pdf`. Like the other invoice routes it is admin only, and it gives 404 for an unknown number.
  - The old HTML download button is now labelled **HTML**. Print hasn't changed.
  - **New library: `fpdf2`.** It is pure Python and doesn't need any system packages. I added it to `requirements.txt` and installed it in `.venv`. Render's build command runs `pip install -r requirements.txt`, so the deploy will install it too.
  - **Latvian letters:** the PDF uses DejaVu Sans (Linux) or Arial (Windows) when the server has the font, so ā, č, ķ, ļ, š, ž and the rest print correctly. I checked a sample PDF on this PC and Rīga and Ķekava were correct. If the server has neither font, the PDF uses the built-in Helvetica and those letters lose their accents ("Rīga" becomes "Riga"). I couldn't check which fonts Render has.
  - Tests: 3 new tests plus PDF checks added to the API, refusal and permission tests. The full suite passed: **337 passed**. The two flaky tests named in the rules didn't fail.
  - Graphify code-only update ran OK.

**Tasks skipped:** none. Invoice as PDF was the only Tonight task. "Prices exclude VAT" and the others under Later were left for the owner to plan.

**What to test in the browser**
1. **Invoice as PDF** (as `admin`; the company name, address, registration number and VAT number must be filled in on the Settings page):
   - Reports → Invoices. Make an invoice for a delivered order (or use one you already have).
   - Under "Made", click **Download PDF**. A file called `invoice-FM-….pdf` downloads. Open it: it should match what **Print** shows.
   - Put a Latvian letter in the company address (for example "Rīga") and download the PDF again. Check the letter prints correctly. **Please check this on Render too**, because its fonts may differ from your PC's (see the note above).
   - Download the PDF of a sample order: it has the amber "Sample order" box at the top.
   - As `employee` or `guest`, the Invoices section isn't shown and the PDF URL answers 403.
   - Narrow the window: the Made table scrolls sideways and the three buttons fit.

**Notes**
- I left a sample PDF at `nightly_logs/sample-invoice.pdf` (that folder is git-ignored). You can delete it.
- The rebuilt frontend is in `docs/` and committed as usual.

**Questions:** the open questions from 2026-12-02 still stand (whether order prices include VAT, the invoice prefix, the payment term, and where to save each user's language). Before "Prices exclude VAT" is done, please confirm that the order price is the price before VAT, as `backend/invoices.py` assumes.

**Push:** `git push origin nightly` **did not run**. The command needed an approval prompt and nobody could answer it in this unattended run. Both commits (the PDF task and this report) are on the local `nightly` branch only. Please run `git push origin nightly`, and allow that exact command in the night-run permissions. `main` was not touched.

---

## Night run 2026-12-10 (mode: NIGHT)

**Start-up:** the working tree was clean and I was on `nightly`. `git merge main` said "Already up to date".

**Tasks done:** none. Every task in the Tonight list was already ticked `[x]` when the run started, so there was no work for tonight. I didn't start anything from Later or Daytime, because the rules say NIGHT mode works only through the Tonight list.

**Tasks skipped:** none. No code changed, so I didn't run a Graphify update.

**Test health (please read)**
- I ran the full suite twice with `AGENT_MODE=rules`. It failed both times, but different tests failed each time:
  - Run 1: **339 passed, 2 failed**: `test_problems.py::test_state_has_problems_for_every_dashboard_role` and `test_quotes.py::test_assignment_records_the_empty_drive`. Both stopped with `StopIteration` when looking for an idle vehicle.
  - Run 2: **340 passed, 1 failed**: `test_setup_import.py::test_depots_then_vehicles_then_drivers_from_csv_and_excel` (AssertionError).
- Every failing test **passed when run alone** or with only its own file (`test_problems.py` + `test_quotes.py`: 23 passed; `test_setup_import.py`: 14 passed).
- So these look flaky: they depend on test order or timing, not on a real bug. The likely cause is that the shared simulated world (`app_world`) is changed by earlier tests or by the background simulation while the suite runs, so sometimes there is no idle vehicle with enough capacity. On 2026-12-04 the suite passed fully (337), so this probably came from the tests added since then (for example the fleet-replace or VAT work).
- After the run, a `RuntimeError: cannot schedule new futures after interpreter shutdown` traceback was printed. It comes from a background thread still sending work as Python exits. It doesn't change the result, but it fits the idea that background work is still running during the tests.
- **Suggestion for the list:** add a task "Make the test suite stable": reset `app_world` (vehicles back to idle) before each test, or pause the simulation loop in tests, and add these three tests to the flaky list in the rules, or fix them.

**What to test in the browser:** nothing new tonight.

**Questions**
- The Tonight list is empty. Shall the next night run take the Later tasks (LV/RU/EN, phone/tablet/accessibility, frontend walkthrough), or the test-stability fix above first?
- The open questions from earlier reports still stand: the invoice prefix, the payment term, and where to save each user's language.

---

## Night run 2026-12-11 (mode: NIGHT)

**Start-up:** the working tree was clean and I was on `nightly`. `git merge main` said "Already up to date".

**Tasks done:** none. Every task in the Tonight list was already ticked `[x]` (the same as on 2026-12-10). I didn't start anything from Later or Daytime, because NIGHT mode works only through the Tonight list.

**Tasks skipped:** none. No code changed, so I didn't run a Graphify update.

**Test health:** I ran the full suite once with `AGENT_MODE=rules`: **341 passed, 0 failed** (1 min 47 s). None of the three flaky tests from 2026-12-10 failed this time. This doesn't prove they're fixed. It fits the idea that they depend on test order or timing, so the "Make the test suite stable" suggestion from last night still stands.

**What to test in the browser:** nothing new tonight.

**Questions**
- The Tonight list has been empty for two nights. Please add tasks for the next night run. For example, move a Later task (LV/RU/EN, phone/tablet/accessibility, frontend walkthrough) or the test-stability fix into Tonight.
- The open questions from earlier reports still stand: the invoice prefix, the payment term, and where to save each user's language.

---

## Day run 2026-12-11 (mode: DAY)

**Start-up:** the working tree was clean and I was on `nightly`. `git merge main` said "Already up to date".

**Tasks done:** none. Both Daytime tasks ("Label sample fuel and charger data" and "Count refuel savings") were already ticked `[x]`, and no Tonight task was left to carry over. DAY mode takes only the first 1 or 2 unchecked Daytime tasks, so I didn't start anything from Later.

**Tasks skipped:** none. No code changed, so I didn't run the tests or a Graphify update.

**What to test in the browser:** nothing new.

**Push:** `git push origin nightly` was blocked because it needs approval. The report commits are only on the local `nightly` branch. Please push them yourself.

**Questions**
- The Tonight and Daytime lists are both empty. Please add tasks. For example, move a Later task (LV/RU/EN, phone/tablet/accessibility, frontend walkthrough) or the test-stability fix from 2026-12-10 into a list.
- The open questions from earlier reports still stand: the invoice prefix, the payment term, and where to save each user's language.

---

## Night run 2026-12-12 (mode: NIGHT)

**Start-up:** the working tree was clean and I was on `nightly`. `git merge main` said "Already up to date". Local `nightly` was 2 commits ahead of `origin/nightly`, because the 2026-12-11 day-run push was blocked.

**Tasks done:** none. Every task in the Tonight list was already ticked `[x]`, as on 2026-12-10 and 2026-12-11. I didn't start anything from Later or Daytime, because NIGHT mode works only through the Tonight list.

**Tasks skipped:** none. No code changed, so I didn't run a Graphify update.

**Test health:** I ran the full suite once with `AGENT_MODE=rules`: **341 passed, 0 failed** (1 min 50 s). None of the flaky tests failed.

**What to test in the browser:** nothing new tonight.

**Questions**
- The Tonight list has now been empty for three nights. Please add tasks, for example a Later task (LV/RU/EN, phone/tablet/accessibility, frontend walkthrough) or the test-stability fix from 2026-12-10.
- The open questions from earlier reports still stand: the invoice prefix, the payment term, and where to save each user's language.

---

## Day run 2026-12-12 (mode: DAY)

**Start-up:** the working tree was clean and I was on `nightly`, level with `origin/nightly`. `git merge main` said "Already up to date".

**Tasks done:** none. Both Daytime tasks ("Label sample fuel and charger data" and "Count refuel savings") were already ticked `[x]`, and no Tonight task was left to carry over. DAY mode takes only the first 1 or 2 unchecked Daytime tasks, so I didn't start anything from Later.

**Tasks skipped:** none. No code changed, so I didn't run the tests or a Graphify update. The full suite passed last night: 341 passed.

**What to test in the browser:** nothing new.

**Questions**
- The Tonight and Daytime lists are both empty again. Please add tasks, for example a Later task (LV/RU/EN, phone/tablet/accessibility, frontend walkthrough) or the test-stability fix from 2026-12-10.
- The open questions from earlier reports still stand: the invoice prefix, the payment term, and where to save each user's language.

---

## Night run 2026-12-13 (mode: NIGHT)

**Start-up:** the working tree was clean and I was on `nightly`, level with `origin/nightly`. `git merge main` said "Already up to date".

**Tasks done:** none. Every task in the Tonight list was already ticked `[x]`. NIGHT mode works only through the Tonight list, so I didn't start anything from Later or Daytime.

**Tasks skipped:** none. No code changed, so I didn't run a Graphify update.

**Test health:** I ran the full suite once with `AGENT_MODE=rules`: **341 passed, 0 failed** (1 min 53 s). None of the flaky tests failed.

**What to test in the browser:** nothing new tonight.

**Questions**
- The Tonight list has been empty for four nights in a row. Please add tasks, for example a Later task (LV/RU/EN, phone/tablet/accessibility, frontend walkthrough) or the test-stability fix from 2026-12-10.
- The open questions from earlier reports still stand: the invoice prefix, the payment term, and where to save each user's language.

---

## Day run 2026-12-13 (mode: DAY)

**Start-up:** the working tree was clean and I was on `nightly`. `git merge main` said "Already up to date".

**Tasks done:** none. Both Daytime tasks were already ticked `[x]`, and no Tonight task was left to carry over. DAY mode takes only the first 1 or 2 unchecked Daytime tasks, so I didn't start anything from Later.

**Tasks skipped:** none. No code changed, so I didn't run the tests or a Graphify update. Last night's full suite passed: 341 passed.

**What to test in the browser:** nothing new.

**Questions**
- The Tonight and Daytime lists are both still empty. Please add tasks, for example a Later task (LV/RU/EN, phone/tablet/accessibility, frontend walkthrough) or the test-stability fix from 2026-12-10.
- The open questions from earlier reports still stand: the invoice prefix, the payment term, and where to save each user's language.

**Push:** `git push origin nightly` was blocked because it needs approval in this session, so the commits are only local. Please push `nightly` by hand.

---

## Night run 2026-12-14 (mode: NIGHT)

**Start-up:** the working tree was clean and I was on `nightly`. `git merge main` said "Already up to date". `nightly` was 2 commits ahead of `origin/nightly`, because yesterday's day run couldn't push.

**Tasks done:** none. Every task in the Tonight list was already ticked `[x]`. NIGHT mode works only through the Tonight list, so I didn't start anything from Later or Daytime.

**Tasks skipped:** none. No code changed, so I didn't run a Graphify update.

**Test health:** I ran the full suite with `AGENT_MODE=rules`.
- First run: **339 passed, 2 failed**. The failures were `tests/test_problems.py::test_state_has_problems_for_every_dashboard_role` and `tests/test_quotes.py::test_assignment_records_the_empty_drive` (StopIteration at `tests/test_quotes.py:153`).
- The same two tests passed when I ran them on their own (2 passed).
- Second full run: **341 passed, 0 failed**.
- No code had changed, so these two tests are flaky. They seem to depend on test order or on simulation state from earlier tests. They aren't on the known-flaky list in the rules. Please add the test-stability fix to a list; it would cover these two as well.

**What to test in the browser:** nothing new tonight.

**Questions**
- The Tonight list has been empty for five nights in a row. Please add tasks, for example a Later task (LV/RU/EN, phone/tablet/accessibility, frontend walkthrough) or the test-stability fix, which now also covers the two flaky tests above.
- The open questions from earlier reports still stand: the invoice prefix, the payment term, and where to save each user's language.

---

## Day run 2026-12-14 (mode: DAY)

**Start-up:** the working tree was clean and I was on `nightly`, up to date with `origin/nightly`. `git merge main` said "Already up to date".

**Tasks done:** none. Both Daytime tasks were already ticked `[x]`, and there are no unfinished Tonight tasks to carry over. DAY mode covers only the Daytime list, so I didn't start anything from Later.

**Tasks skipped:** none. No code changed, so I didn't run the tests or a Graphify update.

**What to test in the browser:** nothing new.

**Questions**
- The Daytime and Tonight lists are both empty. Please add tasks, for example a Later task (LV/RU/EN, phone/tablet/accessibility, frontend walkthrough) or the test-stability fix for the flaky tests reported last night.
- The open questions from earlier reports still stand: the invoice prefix, the payment term, and where to save each user's language.

---

## Night run 2026-12-15 (mode: NIGHT)

**Start-up:** the working tree was clean and I was on `nightly`, up to date with `origin/nightly`. `git merge main` said "Already up to date".

**Tasks done:** none. All nine Tonight tasks were already ticked `[x]`. I didn't start anything from Later, because NIGHT mode covers only the Tonight list.

**Tasks skipped:** none. No code changed, so I didn't run a Graphify update.

**Test health:** one full run with `AGENT_MODE=rules`: **341 passed, 0 failed**. The two flaky tests from last night passed this time, but that doesn't mean they are fixed.

**What to test in the browser:** nothing new tonight.

**Questions**
- The Tonight list has now been empty for six nights in a row. Please add tasks, for example a Later task (LV/RU/EN, phone/tablet/accessibility, frontend walkthrough) or the test-stability fix for the flaky tests.
- The open questions from earlier reports still stand: the invoice prefix, the payment term, and where to save each user's language.

---

## Night run 2026-12-16 (mode: NIGHT)

**Start-up:** the working tree was clean and I was on `nightly`, up to date with `origin/nightly`. `git merge main` said "Already up to date".

**Tasks done:** none. All nine Tonight tasks were already ticked `[x]`. I didn't start anything from Later, because NIGHT mode covers only the Tonight list.

**Tasks skipped:** none. No code changed, so I didn't run a Graphify update.

**Test health:** one full run with `AGENT_MODE=rules`: **341 passed, 0 failed** (2 min 7 s).

**What to test in the browser:** nothing new tonight.

**Questions**
- The Tonight list has now been empty for seven nights in a row. Please add tasks, for example a Later task (LV/RU/EN, phone/tablet/accessibility, frontend walkthrough) or the test-stability fix for the flaky tests.
- The open questions from earlier reports still stand: the invoice prefix, the payment term, and where to save each user's language.

---

## Day run 2026-12-16 (mode: DAY)

**Start-up:** the working tree was clean and I was on `nightly`. `git merge main` said "Already up to date".

**Tasks done:** none. Both Daytime tasks (sample fuel/charger labels, refuel savings) were already ticked `[x]`, and there are no unfinished Tonight tasks to carry over. I didn't start anything from Later, because DAY mode covers only the Daytime list.

**Tasks skipped:** none. No code changed, so I didn't run the tests or a Graphify update.

**What to test in the browser:** nothing new.

**Questions**
- The Daytime and Tonight lists are both empty. Please add tasks for the next runs.
- The open questions from earlier reports still stand: the invoice prefix, the payment term, and where to save each user's language.

---

## Day run 2026-12-19 (mode: DAY)

**Start-up:** the working tree was clean and I was on `nightly`. `git merge main` said "Already up to date".

**Tasks done:** none. Both Daytime tasks (sample fuel/charger labels, refuel savings) were already ticked `[x]`, and there are no unfinished Tonight tasks to carry over. I didn't start anything from Later, because DAY mode covers only the Daytime list.

**Tasks skipped:** none. No code changed, so I didn't run the tests or a Graphify update.

**What to test in the browser:** nothing new.

**Questions**
- The Daytime and Tonight lists are still empty, and nothing has been added since 2026-12-14. Please add tasks, or move one from Later (LV/RU/EN, phone/tablet/accessibility, frontend walkthrough) into Tonight or Daytime.
- The open questions from earlier reports still stand: the invoice prefix, the payment term, and where to save each user's language.

---

## Night run 2026-12-20 (mode: NIGHT)

**Start-up:** the working tree was clean and I was on `nightly`. `git merge main` said "Already up to date".

**Tasks done:** none. All nine Tonight tasks were already ticked `[x]`. I didn't start anything from Later, because NIGHT mode covers only the Tonight list.

**Tasks skipped:** none. No code changed, so I didn't do a Graphify update.

**Tests:** I ran the full suite as a health check (`AGENT_MODE=rules`): 341 passed, with no flaky tests to re-run.

**What to test in the browser:** nothing new.

**Questions**
- The Tonight and Daytime lists have been empty since 2026-12-14. Please add tasks, or move one from Later (LV/RU/EN, phone/tablet/accessibility, frontend walkthrough) into Tonight.
- The open questions from earlier reports still stand: the invoice prefix, the payment term, and where to save each user's language.

---

## Day run 2026-12-20 (mode: DAY)

**Start-up:** the working tree was clean and I was on `nightly`. `git merge main` said "Already up to date".

**Tasks done:** none. Both Daytime tasks (label the sample fuel data, count refuel savings) were already ticked `[x]`, and no Tonight tasks were left to carry over.

**Tasks skipped:** none. No code changed, so I didn't run the tests or a Graphify update. The night run earlier today passed all 341 tests.

**What to test in the browser:** nothing new.

**Questions**
- The Tonight and Daytime lists have been empty since 2026-12-14. Please add tasks, or move one from Later (LV/RU/EN, phone/tablet/accessibility, frontend walkthrough) into Tonight or Daytime.
- The open questions from earlier reports still stand: the invoice prefix, the payment term, and where to save each user's language.

## 2026-12-22, finish plan: Block 0 and finish.bat

**Done**
- Claude Code updated to 2.1.355. `night.bat` and `day.bat` name `claude-opus-5-6`. Both old scheduled tasks are disabled.
- Flaky tests: they raced with the app's background simulation, which could dispatch a freed order again between two
  checks. Tests now run with it paused, and Pause in the app takes effect under the world lock.
- The real companies' sales data is out of git. It loads from `backend/gtm_leads.local.json` and
  `backend/gtm_drafts.local.json` (ignored), or from `GTM_LEADS` / `GTM_DRAFTS`. The repo has five made-up companies.
- `finish.bat` works through FINISH_PLAN.md (rules in `scripts/finish_loop.py`). The task "FleetMind Finish Plan" starts
  it at login until 24 December 18:00 Riga time. To stop it, create a file named `STOP_FINISH` in the project folder.

**For the owner**
- The Claude Code sign-in can end any time until 25 December. Run `claude auth login`, otherwise the runs will fail.
- The real sales data is still in older commits and on `main`, so also on the live site, until Block 6.
- After Block 6 a host without `GTM_LEADS` shows the made-up companies in the GTM tab.

## 2026-12-22, finish plan: Block 1 so far, and parallel work

**Done**
- PostgreSQL with versioned migrations, companies, and the separation tests. The upgrade was tried on a copy of the real
  local database: no rows lost.
- The plan now runs with one lead and up to 3 subagents, each in its own worktree and branch (see "Parallel work" in
  FINISH_PLAN.md). `scripts/wt.py` makes the worktrees and merges into `nightly` only when the build and all tests pass.
- Tested with two subagents at once, and with one real change merged and pushed through it.

**For the owner**
- The worktrees share the installed Python and npm packages, and only one full test suite runs at a time: this PC has
  8 GB of memory and little free disk space.

## 2026-12-22, finish plan: second run, parallel work

**Done and in `nightly`**
- Sessions are in the database (only a hash of each token). A restart logs nobody out. "Log out on all devices" is in the
  dashboard's account menu and in the driver app.
- TomTom and HERE: timeouts, a daily limit per provider, pauses after errors, and OSRM as the fallback. The vehicle
  details show which source made the route.
- Trackers (Mapon, Teltonika with a gateway): built and tested with made-up and documented sample data, not connected yet.
- The merge tool runs the build beside the tests that don't need it. Every test still runs on every merge.

**New settings (all optional):** `TOMTOM_DAILY_LIMIT` (600), `TOMTOM_TILES_DAILY_LIMIT` (6000), `HERE_DAILY_LIMIT` (150).

**For the owner**
- HERE's free monthly amount (5,000) comes from third-party pages. Check it in the HERE account.
- Mapon and Teltonika are not verified with a real account or device. Some Mapon units (km, km/h) are assumed.
- A native speaker should check the new LV and RU texts in the driver app.

## 2026-12-22, finish plan: third run

**Done and in `nightly`**
- User management: the company admin adds, edits, disables and enables users and resets passwords (Settings). Temporary
  passwords are shown once and must be changed at the first sign-in. FleetMind staff create a company and its first admin
  on the new Companies page.
- Privacy drafts in `legal/`, all marked "needs a lawyer".
- Fuel card and mileage import, and service reminders: modules with tests, not connected to the app yet.
- A setup test failed when the tests ran in another order: it relied on a truck another test had left on a job. Fixed.

**For the owner**
- The fuel import was only tested with made-up files. Please send one real export of your card company (without driver
  names) before relying on it. Two-digit years and fuel sold in kg are refused with a clear message.

**Also done in this run: the app can restart mid-day (Block 1 is complete)**
- Orders, trips, vehicles, driving hours, waiting approvals, Undo and Redo go on after a restart, also after a hard kill.
  A live company's clock moves on, and nothing is made up for the time the app was off. A changed order is saved before
  the app says "ok".
- During a deploy the old process can't overwrite the new one. For a few seconds it answers "FleetMind is being updated".
- A saved day that can't be read never stops the app: it is kept in the database, and the orders table is used instead.
- One test hung and blocked the full run for 15 minutes. A test that hangs now fails after 3 minutes and shows where.
- The secret scan allows two made-up test passwords by exact value, because an old commit on `nightly` holds them.

## 2026-12-24, finish plan: fourth run

**Done and in `nightly`**
- Photos: private bucket when `S3_*` is set, opened through 5-minute links; otherwise the disk, as before.
- Claude for exceptions is connected: a daily limit per company in Settings (0 = off), the rules decide everything else.
- Typed text and text from files is cleaned on every route and given to the model only as data.
- Fixed: a restart test failed now and then, because the Windows clock moves in steps of 16 ms.
- Fuel card and mileage files: preview, confirm, undo; the same file twice adds nothing. Only the admin imports and sees money.
- Service reminders by km or date (new page, vehicle details, "Needs you"). On live GPS a person presses "Back in use"
  after a repair; repair times and costs are no longer made up there.
- Telegram bot with its safety rules: one-time codes, the whole job, photos, problems, breaks, live location, LV/RU/EN.
  Only tested against a fake, never with the real Telegram. It is off until `TELEGRAM_ENABLED`, `TELEGRAM_BOT_TOKEN` and
  `TELEGRAM_WEBHOOK_SECRET` are set (steps in DEPLOY.md). It answers drivers; it doesn't push new jobs to them.
- Security review by a subagent that wrote none of the code; every finding it could fix is fixed with tests. The worst two:
  a link with `?api=` could send a typed password to another server, and the published demo passwords worked on public servers.
  Also: size limits, security headers, forged addresses, locking others out, one driver's queue sent as another's.
  **Before deploying:** set every `FLEETMIND_PW_*` on the host, or those demo accounts can't sign in there.
  Not checked: outdated Python packages (`pip-audit` could not be installed). npm: 0 known holes.

## 2026-12-24, finish plan: fifth run

**Done**
- Python packages checked against the public OSV database (58 installed). One finding, in Pillow 13.0.0 (its ImageMath
  division); there is no fixed version yet, and FleetMind never uses that function. The other findings are in the
  installer `pip` 25.0.1 on this PC, not in the app: update it when convenient.
- Daily backup and a restore into an empty database (steps and a restore drill in DEPLOY.md). Tested with SQLite, a local
  PostgreSQL and a fake bucket, not with a hosted database or a real bucket. It is off until `BACKUP_ENABLED=1`.
  **For the owner:** photos are not in it (turn on bucket versioning), the files are not encrypted by FleetMind, and
  `TRACKER_KEY_SECRET` must be kept somewhere else. Do the drill once before real use.
- Every call to Claude is logged with company, model, tokens, cost and reason. FleetMind staff see the costs on Companies.
- Audit log of who did what, in Settings for the company admin and on Companies for staff, with filters and CSV. A change
  and its entry are saved together. A company sees that FleetMind support looked at it, but not which person. Not logged:
  "Export CSV" on the Fleet page (the browser makes that file). The two new screens were not yet looked at in a browser.

## 2026-12-25, finish plan: sixth run

**Done and in `nightly`**
- Errors are logged without personal data. The health check asks the database. FleetMind staff have a status page on
  Companies; the company admin has a "System" line in Settings.
- Data retention: a daily job, on by default (`RETENTION_ENABLED=0` stops it). Location history 90 days or the company's own
  number. The company admin exports all company data or one driver's, and deletes a driver. Staff disable and delete a company.
  **For the owner:** delivery photos, the audit log, AI calls and the decision log are deleted after 365 days. That number was
  picked here, not by you: check it with the lawyer (one table in `backend/retention.py`). Deleting a driver keeps the
  delivery photos. Deleted data stays in backups for about 8 weeks. A nickname or misspelled name in free text isn't found.
- The empty-drive test that failed now and then makes its own vehicle now.
- LV / RU / EN on every screen, also for the server's messages. The switch saves the language on the account, shared with
  Telegram. A test finds English left in a screen. **For the owner:** a native speaker must read the LV and RU texts
  (`frontend/src/i18n/lv` and `ru`). The activity log's CSV stays in English.

## 2026-12-25, finish plan: seventh run

**Done and in `nightly`**
- First-run setup for a new live company: details, depots, vehicles, drivers, users, tracker. It can be left and continued.
  Only depots and vehicles can't be skipped. Without `TRACKER_KEY_SECRET` on the server, Mapon can't be connected there.
- Undo for "Replace the sample fleet": for 7 days, until the first real order. Refused while a driver account is on a
  vehicle that would leave.
- Second security look at everything merged after the first review: nothing critical, six findings (one medium, five low), all
  fixed with tests. The main one: deleting a driver could change ids, statuses or other people's audit entries when the
  driver's name was the same as a plate or a colleague. Exports: one at a time per company, three on the server.
  The secret scan allows one more made-up value, `browser-check-1`, by exact match: a password for throwaway test accounts.

## 2026-12-26, finish plan: eighth run

**Done and in `nightly`**
- Customer addresses, trucks assigned to a dispatcher, customer and deadline on a new order, quotes from the company's own
  depot. A live breakdown's cost is estimated from the company's own rates or marked unknown. A problem report waits on
  the driver's phone without signal and counts once.
- README, DEPLOY.md and the one-page guides for admin, dispatcher and driver, in EN, LV and RU.
- SQLite: saving no longer makes reading wait. "Last seen" is written in the background.
- Security look at what was merged after the second review, by reading the code. One finding fixed with a test: FleetMind
  support could still read amounts in the activity log, the AI actions and the decision history.
  Left as they are: if the server dies in the second after a driver reports a problem, the truck isn't marked broken (the
  log may still show the report).
- Phone and tablet check (`scripts/browser_check.py`): 390 and 768 px, every role, light and dark, EN/LV/RU. The full run's
  30 findings came from the check itself; the affected screens were run again without a problem. Not covered: real phones,
  contrast on the real map, and keyboard focus beyond 390 px in English.
- Walkthrough (`scripts/walkthrough.py`): a new live company from setup to the PDF invoice, all roles, EN/LV/RU. It found and
  fixed: Undo offered when it was too late, English text on LV and RU screens, browser time instead of Riga time, plurals.
  Dates are DD.MM.YYYY. The guides matched the app; DEPLOY.md's hosting steps were read, not tried.

**For the owner**
- The invoice PDF is in English, also for LV and RU companies. Should it follow the company's language?
- On a breakdown card, a dispatcher may pick "Wait for repair" (cost unknown) when the known costs are within their limit.
  Say so if only the admin should.

## 2026-12-27, finish plan: ninth run

**Load test: done and in `nightly`.** 5 companies with 100 vehicles each, 10 minutes, SQLite, with nothing else running on this PC:

| | 26 December | 27 December, after the fixes |
|---|---|---|
| Requests, errors | 36,203, none | 36,137, none |
| Memory at the start, end, most | 147, 321, 321 MB, climbing | 150, 226, 228 MB, level |
| GPS message, p50 / p95 / p99 | 32 / 261 / 545 ms | 25 / 141 / 323 ms |
| Dashboard update (`/api/state`), p50 / p95 / p99 | 40 / 212 / 392 ms | 39 / 195 / 315 ms |
| Driver page, p50 / p95 / p99 | 10 / 70 / 199 ms | 10 / 50 / 163 ms |
| Server CPU, of one core | 54% | 51% |

- The worst problem was memory. Routes with live traffic are good for 5 minutes, but stayed until 5,000 newer ones came: up to about
  0.5 GB. Now they go when they run out. In a 22-minute run without the fix memory reached 451 MB and was still climbing.
- Second fix: each GPS message read every device of the company from the database; now only the ones that sent.
- In that same 22-minute run, with other work on the PC, the GPS p95 was 5 s. The cause wasn't found; it didn't come back.
- Left as it is: delivered orders and decided approvals stay in memory until a restart. That grows slowly, but has no limit.
- Not tested under load: PostgreSQL, and a rented server, which is often slower than this PC.

**README: done and in `nightly`.** Logo, pictures from a throwaway database with made-up data, roles, two diagrams and counted
numbers. `scripts/readme_shots.py` makes the pictures again. Checked on GitHub on the `nightly` branch, signed out, light and dark, at
1280 and 390 px: all pictures load, both diagrams draw, all 35 links work. `scripts/walkthrough.py` no longer needs Python 3.12.

**`OWNER_CHECKLIST.md`: done.** What the owner must do before release, in order, with the open questions. Blocks 0 to 5 are
finished. Block 6 waits for the owner's yes.

**For the owner**
- **The GitHub repository is still public**, with the real companies' sales data in old commits and on `main`.
- The plan says the invoice prefix, payment term and VAT can be changed in the company settings. That was never built: they are
  fixed in `backend/invoices.py`. It wasn't a task in the list, so it was missed. Should it be built before the first carrier?
- Small things seen and not changed: the search field's text in the top bar is cut off on some wide screens, and
  `legal/README.md` still names some problems that have been fixed since, such as support access without a trace.
