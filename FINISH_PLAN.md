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

**Use the whole window**
- Runs happen only from 27 December 03:00 to 12:00 Riga time. The loop ends everything at 12:00; commit small steps.
- Keep all 3 subagents busy. When one finishes, give it the next task straight away, also while you review or merge.
- Merge and commit each task as soon as the build and tests pass. Do not collect several tasks for one merge.
- Spend tokens on the tasks. Report entries: a few lines per task. Do not read or review finished work again.

**Order** (set by the owner on 26 December for the last window)
1. Half-done work first: whatever `wt.py list` shows with commits or files that are not in `nightly`. Finish and merge it.
2. Load test. The 10-minute run of 26 December finished, but nobody has written it up or acted on it:
   `.tmp/load/load-20261226-134538.json`. Start from it. No errors; memory went from 147 to 321 MB and climbed steadily in
   the last 4 minutes. Find out whether that levels off or is a leak (a longer run if needed), look at the slowest answers,
   decide what is worst and fix it with a test. Then run `scripts/load_test.py --minutes 10` again with no subagent, test
   or build running on this PC. Record speed and memory before and after in NIGHTLY_REPORT.md. Then tick it.
3. README redesign (Block 5), after the load test's numbers and fixes are in `nightly`, so its counts and text are current.
4. The owner's list (the last task in Block 5). Then tick it.
- Tick a task only when its work is merged: the loop ends by itself when nothing is unticked in Blocks 0-5. Then stop.
  Do not look for more work and do not fill the rest of the window.
- Every screen made or changed includes EN, LV and RU.
- Still only one running piece at a time may change database models or add a migration.
- Block 6 is never started. The owner says when.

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
- [x] The app restarts mid-day without losing orders, trips, approvals or settings.

## Block 2: real operations

- [x] Photo storage in the bucket, moved out of the server disk.
- [x] Tracker interface: position, time, speed, and fuel, odometer or ignition when available. Handles gaps, late and repeated points, and jumps.
- [x] Mapon adapter from its official API docs, with recorded or made-up test replies. Mark it "not verified with a real account".
- [x] Teltonika adapter. If devices need a raw TCP connection that the web host cannot accept, support a gateway that forwards over HTTPS and describe it in DEPLOY.md.
- [x] Each company uses live GPS or the simulation, never mixed, always labelled on screen. Show "No signal since ..." for silent trucks.
- [x] TomTom and HERE: timeouts, caching, a daily request limit, fallback to OSRM. Show which source made the route.
- [x] Fuel card and mileage import from CSV or Excel, and service reminders by km or date.

## Block 3: AI and drivers

- [x] Claude API for exceptions: breakdowns, conflicts, messy orders. Checked output, a timeout, a cost cap, and rules as fallback. The model can only raise risk, never lower it.
- [x] Treat text from customers, drivers and files as data, never as instructions. Add tests with hostile text.
- [x] Log each AI call with company, model, tokens, cost and reason. Show the cost to the super admin.
- [x] Telegram bot: link by one-time code, today's job, arrived, loaded, delivered, photo, problem, break, live location. LV, RU, EN.
- [x] Bot safety: only linked drivers, only their own jobs, repeated taps do nothing twice.

## Block 4: safety and running it

- [x] Audit log of who did what, for logins, users, settings, money, approvals, AI actions and exports.
- [x] Daily backup, and a tested restore into an empty database with the steps written down.
- [x] Data retention job, plus export and delete for one company and for one driver.
- [x] Security review by a fresh session that did not write the code: logins, roles, separation, uploads, CSRF, headers, outdated packages, secrets. Fix what it finds and add tests.
  First review done and fixed (24 Dec). Python package audit done (24 Dec, against osv.dev): nothing the app
  can reach. Second look done and fixed (25 Dec). Short look at what was merged after it done (26 Dec): one finding, fixed.
- [x] Error logging without personal data, a health check that tests the database, and an admin status page.
- [x] Load test: 5 companies with 100 vehicles each for 10 minutes. Record speed and memory, fix the worst problem.
- [x] Drafts of a privacy notice, driver information sheet and data processing agreement, marked "Draft, needs a lawyer".

## Block 5: finish the product

- [x] First-run setup for a new company: details, depots, vehicles, drivers, users, tracker, done.
- [x] LV / RU / EN on every screen.
- [x] Phone, tablet and accessibility check at 390 px and 768 px for every role.
- [x] Undo for "Replace the sample fleet".
- [x] Full walkthrough in the headless browser as super admin, admin, dispatcher, driver and guest, for a brand new company from setup to PDF invoice. Fix what breaks.
- [x] README, DEPLOY.md and a one-page guide each for admin, dispatcher and driver.
- [ ] Redesign README.md so it looks professional on GitHub. Plain, natural writing. No claim the code doesn't support.
  - Top: the FleetMind logo (if there is no logo file, make an SVG in the Baltic Amber style, `design/DESIGN.md`, readable on
    GitHub's light and dark pages), one line saying what it does, and a few badges. Badges only for things that are true and
    checked; no "build passing" badge without a real build on GitHub.
  - Fresh screenshots of the dashboard, the map, the driver phone page and an invoice, from a throwaway database with made-up
    data. No real company names, people, keys or passwords in them; look at every picture before committing it. Keep the files
    small, give each an alt text, and put them in `.github/readme/`, not in `docs/` (that is the built app).
  - What it does and how to use it, for each role.
  - How complex it is: an architecture diagram (Mermaid), how a decision is made (rules, approvals, Claude), tech stack,
    security and company separation, and real counts of tests, screens and languages. Count them from the code and say how.
  - Keep the "What is not proven yet" section, the setup steps and the links to all the guides, DEPLOY.md and DEMO.md.
  - After the push, check the page as GitHub shows it on the `nightly` branch, light and dark, desktop and phone width: every
    image loads, the diagrams draw, every link works. If GitHub can't be opened, say so in NIGHTLY_REPORT.md.
- [ ] `OWNER_CHECKLIST.md`, last of all: a short list, in plain words and in order, of what the owner must do before release.
  From "What only the owner can do" below, DEPLOY.md and the open "For the owner" questions in NIGHTLY_REPORT.md. No keys.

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
