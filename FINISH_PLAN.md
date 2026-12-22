# FleetMind finish plan

Goal: a live, pilot-ready product. A new carrier can be created, log in, import its fleet, connect a tracker,
and run its day, with its data separate, backed up and safe.

Current state (22 Dec 2026): `nightly` at 584577c, 341 tests pass. Nothing has been built since 9 December.

## Rules for every block

- Work on `nightly`. Never touch `main`. Never print or commit keys. NIGHTLY_RULES.md still applies.
- Commit and push after each task, only with the full test suite and the frontend build passing.
- Tick the task here when it is done. If one is blocked, write why under it and go to the next.
- If a key is missing: build against a fake, keep the feature off by default, and continue. Do not wait.
- Do not ask about details. Use the decisions below, or pick the simplest safe option and note it in NIGHTLY_REPORT.md.
- Never send a real email, invoice or Telegram message to a real company or person.
- Before using an outside API, read its current official docs. Do not write endpoints from memory. Record the docs link in the code.
- When a block is finished, start the next one if there is usage left.
- If the usage limit stops the work, continue from the first unticked task.

## Decisions already made

- Database: PostgreSQL in the EU through `DATABASE_URL`. SQLite only for local use and tests.
- Files: S3-compatible bucket, private, opened through short-lived links. Local disk is the fallback.
- New carriers are created by the super admin. No public sign-up yet.
- Password reset: the company admin sets a temporary password, which must be changed at first login. No email service yet.
- Invoices: prefix `FM`, 14 days payment term, 21% VAT, all editable in company settings.
- Language is saved on the user account. EN is the default; LV and RU are marked for a native-speaker check.
- Location history: kept 90 days by default, set per company.
- Money: only the company admin sees it. The super admin is read-only for support.
- AI: rules by default. Claude only for exceptions, with a daily cost cap per company. Rules take over if it fails or the cap is reached.
- No AI voice or calls.

## Block 0: preparation

- [x] Update Claude Code. Confirm the model is Opus 5.6.
- [x] Disable both scheduled tasks, "FleetMind Day Task" and "FleetMind Night Build", so they cannot clash with this work. Leave them disabled until the owner asks.
- [x] Confirm the branch is `nightly`, the tree is clean and it matches origin. Commit this file.
- [x] Run the full suite 3 times. Fix the two known flaky tests properly.
- [x] Untrack the real companies' sales data (`docs/leads.json`, `backend/gtm_drafts.json`). Load it from an ignored local file, with a made-up sample in the repo. Do not rewrite git history.

## Block 1: foundation

- [x] PostgreSQL support with versioned migrations. A fresh database and an upgrade from the current one both work.
- [x] Companies: every table, route, live feed, file, report, setting and simulation belongs to one company.
- [x] Separation tests: for every route, a user of company A cannot read or change anything of company B, also by guessing ids.
- [ ] Sessions in the database, so a restart does not log people out. Log out everywhere.
- [ ] User management: create, disable, change role, temporary password, forced change at first login.
- [ ] The app restarts mid-day without losing orders, trips, approvals or settings.

## Block 2: real operations

- [ ] Photo storage in the bucket, moved out of the server disk.
- [ ] Tracker interface: position, time, speed, and fuel, odometer or ignition when available. Handles gaps, late and repeated points, and jumps.
- [ ] Mapon adapter from its official API docs, with recorded or made-up test replies. Mark it "not verified with a real account".
- [ ] Teltonika adapter. If devices need a raw TCP connection that the web host cannot accept, support a gateway that forwards over HTTPS and describe it in DEPLOY.md.
- [ ] Each company uses live GPS or the simulation, never mixed, always labelled on screen. Show "No signal since ..." for silent trucks.
- [ ] TomTom and HERE: timeouts, caching, a daily request limit, fallback to OSRM. Show which source made the route.
- [ ] Fuel card and mileage import from CSV or Excel, and service reminders by km or date.

## Block 3: AI and drivers

- [ ] Claude API for exceptions: breakdowns, conflicts, messy orders. Checked output, a timeout, a cost cap, and rules as fallback. The model can only raise risk, never lower it.
- [ ] Treat text from customers, drivers and files as data, never as instructions. Add tests with hostile text.
- [ ] Log each AI call with company, model, tokens, cost and reason. Show the cost to the super admin.
- [ ] Telegram bot: link by one-time code, today's job, arrived, loaded, delivered, photo, problem, break, live location. LV, RU, EN.
- [ ] Bot safety: only linked drivers, only their own jobs, repeated taps do nothing twice.

## Block 4: safety and running it

- [ ] Audit log of who did what, for logins, users, settings, money, approvals, AI actions and exports.
- [ ] Daily backup, and a tested restore into an empty database with the steps written down.
- [ ] Data retention job, plus export and delete for one company and for one driver.
- [ ] Security review by a fresh session that did not write the code: logins, roles, separation, uploads, CSRF, headers, outdated packages, secrets. Fix what it finds and add tests.
- [ ] Error logging without personal data, a health check that tests the database, and an admin status page.
- [ ] Load test: 5 companies with 100 vehicles each for 10 minutes. Record speed and memory, fix the worst problem.
- [ ] Drafts of a privacy notice, driver information sheet and data processing agreement, marked "Draft, needs a lawyer".

## Block 5: finish the product

- [ ] First-run setup for a new company: details, depots, vehicles, drivers, users, tracker, done.
- [ ] LV / RU / EN on every screen.
- [ ] Phone, tablet and accessibility check at 390 px and 768 px for every role.
- [ ] Undo for "Replace the sample fleet".
- [ ] Full walkthrough in the headless browser as super admin, admin, dispatcher, driver and guest, for a brand new company from setup to PDF invoice. Fix what breaks.
- [ ] README, DEPLOY.md and a one-page guide each for admin, dispatcher and driver.

## Block 6: release (only after the owner has checked the screens and says yes)

- [ ] Dry-run merge of `nightly` into a throwaway branch, with all tests against PostgreSQL.
- [ ] List every environment variable the live site needs, and which are missing.
- [ ] Merge into `main` and deploy.
- [ ] Check the live site: login for each role, map, order to invoice, photo upload, restart without data loss.

## What only the owner can do

- Make the GitHub repo private, and check that the host can still read it.
- Create the accounts: database and bucket in the EU, TomTom, HERE, Telegram bot, Claude API with a spending limit.
- Check the screens, and have a native speaker read the LV and RU text.
- Get tracker access from a real carrier. Until then, live GPS is built but not proven.
- Have a lawyer check the privacy documents before real drivers are tracked.
