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

## Parallel work

One lead session does the planning, merging and reporting. Up to 3 subagents at once do the building, each in its own
worktree. This replaces "one task at a time" in NIGHTLY_RULES.md; everything else there still applies.
All worktree steps go through `.venv/Scripts/python.exe scripts/wt.py` (run it without arguments for the list).

**The lead**
- Starts with `wt.py list`. Worktrees left by an earlier run come first: give each to a subagent to check and finish.
- For each piece: `wt.py add NAME` (with `--standalone` for a standalone module), then one background subagent with a
  complete brief: the task text, the decisions that apply, the files it may change, and the subagent rules below.
- Starts the next piece as soon as a subagent is done. Pieces that run at the same time must not change the same files.
- Only one running piece at a time may change database models or add a migration (the "database lane").
- Reads the diff (`wt.py git NAME diff nightly...HEAD`) before merging. Then `wt.py merge NAME`, one branch at a time. It
  builds, runs the full tests, merges into `nightly` and pushes only if both pass. Then `wt.py remove NAME`.
- If a merge stops, sends the reason to a subagent to fix in that worktree. After 3 tries: mark the task `[!]` and go on.
- Alone edits this file and NIGHTLY_REPORT.md. Commits them before the next merge. Ticks a task only when all of it is in
  `nightly` and works in the app; a merged module that is not connected yet gets a note under the task instead.
- Does not end its turn while a subagent is running or a task is left that can be done.

**Every subagent**
- Works only in `.worktrees/NAME`, with full paths for Read, Edit and Write. Never edits the project folder itself.
- Uses `wt.py test NAME tests/test_x.py`, `wt.py build NAME`, `wt.py py NAME ...`, `wt.py npm NAME ...`,
  `wt.py git NAME status|diff|log|show` and `wt.py commit NAME "message"`. Runs its own test files while working and the
  full suite once at the end.
- Never merges, pushes, starts other subagents, or edits FINISH_PLAN.md, NIGHTLY_REPORT.md or NIGHTLY_RULES.md.
- New Python packages go in requirements.txt, then `wt.py pip NAME`.
- Commits small steps, so nothing is lost if the run stops. Ends with: what is done, what is not, what the lead must connect.

**Order**
1. Now. Companies and its separation tests are done, so Block 1 can continue at once next to the standalone modules:
   - Database lane, one agent: Sessions, then User management, then Restart. One branch per task.
   - Two agents, `--standalone` (no routes, database models or migrations): (a) `backend/trackers/`: tracker interface, Mapon,
     Teltonika; (b) TomTom/HERE limits and fallback in `backend/services.py`; (c) fuel card and mileage file import, module
     and tests only; (d) privacy drafts in `legal/`. Never in `docs/`, which is public.
2. When all of Block 1 is ticked: Blocks 2-4, three lanes side by side.
   - Database lane, in this order: live GPS or simulation per company (connects the trackers), fuel and mileage import with
     service reminders, AI call log with cost, audit log, retention with export and delete.
   - Files and running it: photo bucket, backup and restore, error logging with health check and status page.
   - AI and drivers: Claude for exceptions, hostile text, then the Telegram bot and its safety. What needs a new table goes
     through the database lane.
   - When those are merged: the security review by a new subagent that wrote none of the code. Then the load test, with
     nothing else running on this PC.
3. Block 5: first-run setup and "undo replace the sample fleet" side by side, then the languages, then the phone and
   accessibility check, then the full walkthrough, then the documents.
4. Block 6 is never started. The owner says when.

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
- [x] Sessions in the database, so a restart does not log people out. Log out everywhere.
- [x] User management: create, disable, change role, temporary password, forced change at first login.
- [ ] The app restarts mid-day without losing orders, trips, approvals or settings.

## Block 2: real operations

- [ ] Photo storage in the bucket, moved out of the server disk.
- [ ] Tracker interface: position, time, speed, and fuel, odometer or ignition when available. Handles gaps, late and repeated points, and jumps.
  Built in `backend/trackers/`, not connected yet: waits for "Each company uses live GPS or the simulation".
- [ ] Mapon adapter from its official API docs, with recorded or made-up test replies. Mark it "not verified with a real account".
  Built in `backend/trackers/`, not connected yet: waits for "Each company uses live GPS or the simulation".
- [ ] Teltonika adapter. If devices need a raw TCP connection that the web host cannot accept, support a gateway that forwards over HTTPS and describe it in DEPLOY.md.
  Built in `backend/trackers/`, not connected yet: waits for "Each company uses live GPS or the simulation".
- [ ] Each company uses live GPS or the simulation, never mixed, always labelled on screen. Show "No signal since ..." for silent trucks.
- [x] TomTom and HERE: timeouts, caching, a daily request limit, fallback to OSRM. Show which source made the route.
- [ ] Fuel card and mileage import from CSV or Excel, and service reminders by km or date.
  Built in `backend/fuel_import.py` and `backend/service_due.py`, not connected yet: needs tables, routes and screens.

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
- [x] Drafts of a privacy notice, driver information sheet and data processing agreement, marked "Draft, needs a lawyer".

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
