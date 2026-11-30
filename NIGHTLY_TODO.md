# FleetMind to-do

Ticks: [ ] to do, [x] done, [!] failed (see report), [?] question for owner.
The owner and Claude plan this list each evening.

## Tonight (NIGHT mode, in order)

Commit after each task. If one is blocked, note why in NIGHTLY_REPORT.md and move on. Write a "What to test in the browser" checklist for each task in NIGHTLY_REPORT.md.

- [x] **Guest view hides money.** The guest view no longer shows prices, costs, quotes, margins or "loses money" warnings. Only the company admin sees money. Add permission tests.
- [x] **End the tour cleans up.** "End the tour" removes the tour's sample orders.
- [x] **Security before any merge into main.** Demo passwords come from environment variables with the current values only as local defaults. Don't show passwords on the login page when a PUBLIC_DEMO setting is on. Add a login rate limit. Add a script that scans the repo and git history for secrets and reports without printing them. Add tests.
- [x] **Company setup from a file.** The company admin imports their own vehicles, drivers and depots from a CSV or Excel file, with a preview and error list before anything is saved. Add tests.
- [x] **Multi-day trips.** Orders longer than one driving day (about 450 km and up) are planned over two days with an 11 h night rest, following the driving-time rules. Show it on the orders board and in what-if. Add tests.
- [x] **Autonomy metrics.** Per action kind (assign, reroute, service trip, customer notice), count how many decisions the AI made on its own, how many needed approval, and how many were undone. Show the autonomy rate and the Undo rate in AI activity, per week. Add tests.
- [x] **Savings report.** A weekly report for the company admin: fuel saved, late deliveries avoided, decisions handled automatically, and planning time saved, each with how it was worked out. Tag anything from the simulation as "Sample data". Export as CSV and a printable page.
- [x] **Telegram bot skeleton.** Driver commands (today's job, arrived, delivered) and a daily summary for the admin, tested with fake messages. No real token, off by default.

## Daytime (DAY mode, 1-2 tasks only)

- Carry over any unfinished Tonight tasks.

- [x] **Label sample fuel and charger data.** The fuel stations, chargers and prices added for the Refuel/Charge button are made up. Show "Sample data" wherever they appear (button tooltip, popups) until real data is connected.
- [x] **Count refuel savings.** Include savings from choosing cheaper stations in the dashboard's fuel-cost and savings figures, not only in the log.

## Done
- 2026-11-30 night: guest view hides money, end the tour cleans up, security (env passwords, PUBLIC_DEMO, login limit, secret scan), company setup from a file, multi-day trips, autonomy metrics, savings report, Telegram bot skeleton.
- 2026-11-29 night: map fix, new driver page, driving-time co-pilot, profit-aware quotes, learning from Undo, what-if simulator, orders from pasted text, demo tour.
- 2026-11-27 night: driver hours reset fix, SQLite database, Claude API mode, TomTom/HERE/OSRM truck routing with traffic, logins and 4 roles, driver phone page.
- 2026-11-26 day: Refuel now / Charge now button, Needs your attention bar, agent log filter polish.
