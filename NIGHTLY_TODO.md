# FleetMind to-do

Ticks: [ ] to do, [x] done, [!] failed (see report), [?] question for owner.
The owner and Claude plan this list each evening.

## Tonight (NIGHT mode, in order)

Commit after each task. If one is blocked, note why in NIGHTLY_REPORT.md and move on. Write a "What to test in the browser" checklist for each task in NIGHTLY_REPORT.md.

- [x] **Savings report bug.** As admin it shows "Couldn't load the savings report: not allowed". Fix the permission, add a test, and add a list of past weeks' reports with a CSV download for each.
- [x] **Trucks follow the roads.** Use OSRM's free road geometry (no key) for the simulated trucks' movement, cached, with straight lines only as a fallback if OSRM fails. Add a test with a stored route.
- [x] **Breakdowns in Needs you.** A simulated breakdown, or a what-if with late deliveries, shows as a problem card with the affected deliveries and a suggested fix.
- [x] **Replace the sample fleet.** An option in Import from file to replace the 30 sample vehicles. Add PUBLIC_DEMO=1 and the FLEETMIND_PW_* variables to render.yaml, marked "set in the dashboard".
- [x] **Company settings page (admin only).** Company name, address, registration and VAT number, pricing rates, Ask-me-first toggles, Telegram on/off and daily summary time, and the list of users and roles. Add permission tests.
- [x] **Invoices (admin only).** From a delivered order, a printable and downloadable invoice with the company details from settings, Latvian VAT at 21%, and numbering per company. Never sent automatically. Add tests.
- [x] **Redo in AI activity.** After an Undo, Redo puts the action back if still possible, otherwise explains why not. Add tests.
- [x] **Delivery photos.** The driver page uploads the actual photos, stored on the server disk with a size limit and image-type check, and the admin and dispatcher can view them on the order. Note in the report that Render's disk is wiped on redeploy.
- [ ] **Invoice as PDF.** A "Download PDF" button on each invoice that gives a real PDF file, with the same content as the printed invoice. Use a Python library already installed or one that installs with pip. Add a test.

## Later

- [ ] **LV / RU / EN everywhere.** A language switch for the whole app, remembered per user, covering every screen. Mark the LV and RU text for a native-speaker check.
- [ ] **Phone, tablet and accessibility.** Check every admin, employee and driver screen at 390 px and 768 px in the headless browser, fix anything cut off or overlapping, and check dark-mode contrast, keyboard focus and screen-reader labels.
- [ ] **Final frontend walkthrough.** Go through every screen as admin, employee, guest and driver in the headless browser, fix small problems, and list anything bigger in the report as "frontend not finished".
- [ ] **Prices exclude VAT.** Order prices and quotes are without VAT. Label them "excl. VAT" everywhere money is shown, and invoices add 21% on top. Add a test.

## Daytime (DAY mode, 1-2 tasks only)

- Carry over any unfinished Tonight tasks.

- [x] **Label sample fuel and charger data.** The fuel stations, chargers and prices added for the Refuel/Charge button are made up. Show "Sample data" wherever they appear (button tooltip, popups) until real data is connected.
- [x] **Count refuel savings.** Include savings from choosing cheaper stations in the dashboard's fuel-cost and savings figures, not only in the log.

## Done
- 2026-11-30 night: guest view hides money, end the tour cleans up, security (env passwords, PUBLIC_DEMO, login limit, secret scan), company setup from a file, multi-day trips, autonomy metrics, savings report, Telegram bot skeleton.
- 2026-11-29 night: map fix, new driver page, driving-time co-pilot, profit-aware quotes, learning from Undo, what-if simulator, orders from pasted text, demo tour.
- 2026-11-27 night: driver hours reset fix, SQLite database, Claude API mode, TomTom/HERE/OSRM truck routing with traffic, logins and 4 roles, driver phone page.
- 2026-11-26 day: Refuel now / Charge now button, Needs your attention bar, agent log filter polish.
