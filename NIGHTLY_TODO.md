# FleetMind to-do

Ticks: [ ] to do, [x] done, [!] failed (see report), [?] question for owner.
The owner and Claude plan this list each evening.

## Tonight (NIGHT mode, in order)

Commit after each task. If one is blocked, note why in NIGHTLY_REPORT.md and move on. Write a "What to test in the browser" checklist for each task in NIGHTLY_REPORT.md.

- [x] **Map and trucks missing on localhost.** Find the cause (check the tile proxy ALLOWED_ORIGINS check first, then the map style and the vehicle feed), fix it, add a test.
- [x] **New driver page.** Make the new app driver.html, keep the old one as driver-classic.html. Check the amber theme on a phone-sized screen.
- [x] **Driving-time co-pilot.** Per driver: drive time left today and this week, next required break and rest under the EU rules (561/2006), with a warning before a driver runs out. Show it in "My shift", the control centre alerts and the driver app. Add tests for the rules.
- [x] **Profit-aware quotes.** A quote calculator using fuel, driver time, tolls and the company's margin, stored as company settings. Show a "this order loses money" warning on the orders board. Only the company admin sees prices. Add the permission tests.
- [x] **Learning from Undo.** When someone undoes an AI action, ask for a reason and store it as company memory. Make "Ask me first next time" a real setting that makes that action type need approval.
- [x] **What-if simulator.** "What if truck X breaks down, or this order is added?" Show which deliveries become late and the cost, without changing any real data. Add tests.
- [ ] **Orders from pasted text.** Paste an email or message and get a draft order to approve. Use simple rules, no paid API. Never create the order without approval.
- [ ] **Demo tour.** A guided 5-minute scenario with sample data tagged "Sample data", for a professor or carrier meeting.

## Daytime (DAY mode, 1-2 tasks only)

- [x] **Label sample fuel and charger data.** The fuel stations, chargers and prices added for the Refuel/Charge button are made up. Show "Sample data" wherever they appear (button tooltip, popups) until real data is connected.
- [x] **Count refuel savings.** Include savings from choosing cheaper stations in the dashboard's fuel-cost and savings figures, not only in the log.

## Done
- 2026-11-27 night: driver hours reset fix, SQLite database, Claude API mode, TomTom/HERE/OSRM truck routing with traffic, logins and 4 roles, driver phone page.
- 2026-11-26 day: Refuel now / Charge now button, Needs your attention bar, agent log filter polish.
