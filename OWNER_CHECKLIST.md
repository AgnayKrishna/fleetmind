# What you must do before release

For the owner, in this order. Keys and passwords go into a password manager and the host's settings, never into git, chat or
e-mail. The details of every step are in [DEPLOY.md](DEPLOY.md).

## 1. Protect the code

- [ ] Make the GitHub repository **private**. It was still public on 27 December 2026. The first version of the sales list, with real companies, is still in the old
      commits and on `main`. The standard demo passwords are in the code too.
- [ ] Check that the host can still read the repository afterwards: start one deploy by hand.

## 2. Look at the product

- [ ] Go through the screens as admin, dispatcher and driver. The [guides](guides/admin.md) tell you what to press.
      Use the driver page on your own phone. It was only checked in a computer's browser at phone size.
- [ ] Ask a native speaker to read the Latvian and Russian texts: the app, the Telegram bot, the [guides](guides) and the
      driver information sheets.
- [ ] Answer the [questions at the end](#questions-only-you-can-answer).

## 3. Start the lawyer now, it takes the longest

- [ ] Give a lawyer the [legal folder](legal/README.md). It holds the drafts, 18 open questions, and the known problems in the
      product. Fill in the blanks in the drafts.
- [ ] Ask about these first: how long data is kept, tracking in private time (there is no off-duty switch), and that every
      dispatcher sees every driver's position.
- [ ] Until the lawyer agrees: **no tracking of real drivers**. Showing the simulation with made-up data is fine.

## 4. Open the accounts

All data must stay in the EU. Turn on two-step sign-in everywhere.

- [ ] **Host**: Render (Frankfurt) or Railway (EU West), a paid plan. Free plans sleep and lose data.
- [ ] **PostgreSQL database**, in the same region, a paid plan.
- [ ] **Private file bucket** in the EU for photos, with versioning on. FleetMind doesn't back up photos.
- [ ] **A second bucket** for the backups, best at another provider.
- [ ] **TomTom**, and **HERE** as the reserve. Check the free amounts and that commercial use is allowed.
- [ ] **Claude API**, only if you want Claude for exceptions. Set a spending limit in the account.
- [ ] **Telegram bot**, only if you want it. You make it with BotFather.
- [ ] Check the terms of the free services: **Open-Meteo** (weather) is free for non-commercial use only, and the public **OSRM**
      server (routes when TomTom and HERE fail) is a demo server.

## 5. Enter the settings at the host

- [ ] `DATABASE_URL`, `AGENT_MODE` = `rules`, `PUBLIC_DEMO` = `1`, and `FLEETMIND_PW_SUPER` = a long password of your own.
- [ ] The five `S3_...` settings for photos. Then run the check from "Photo storage" in DEPLOY.md.
- [ ] `BACKUP_ENABLED` = `1` and the five `BACKUP_S3_...` settings.
- [ ] `TRACKER_KEY_SECRET`. Keep a copy somewhere safe, but not next to the backups. Without it the Mapon keys are lost.
- [ ] The TomTom and HERE keys. The Claude and Telegram settings, if you use them.

## 6. Say yes to the release

- [ ] Say when Block 6 of [FINISH_PLAN.md](FINISH_PLAN.md) may start. It tests against PostgreSQL, merges into `main`, deploys,
      and checks the live site. Nothing goes to `main` before that.

## 7. Right after the release, before the first customer

- [ ] Do the **restore drill** in DEPLOY.md once, and once into an empty PostgreSQL database. Backups were never tried with a
      real bucket or a hosted database.
- [ ] Sign in as `super`, open **Companies**, and check that database, photo storage and last backup are fine.
- [ ] Try Telegram with one driver, if you use it. It was never tried with a real bot.
- [ ] Compare one invoice with what your accountant expects.

## 8. The first carrier

- [ ] Sign the data processing agreement (after the lawyer). The carrier does its impact assessment and gives every driver the
      information sheet.
- [ ] Get access to the carrier's trackers: a Mapon API key, or the numbers (IMEI) of its Teltonika devices. Teltonika also needs a
      small server of its own for the gateway.
- [ ] Connect **one vehicle first**. Compare position, speed, mileage and ignition with the real vehicle. Live GPS is built, but not
      proven.
- [ ] Ask for one real fuel card export, without driver names, and try the import with it.

## Questions only you can answer

1. **Invoice settings.** The plan says the prefix `FM`, 14 days and 21% VAT can be changed in the company settings. They can't
   yet: they are fixed in the code. Should this be built before the first carrier?
2. Is an order's price always the price **before** VAT? The invoice assumes so.
3. The invoice PDF is always in English. Should it follow the company's language?
4. On a breakdown card, a dispatcher may pick "Wait for repair" (cost unknown) when the known costs are within their limit.
   Should only the admin be able to?
5. Photos, the activity log and the decision log are deleted after 365 days. That number was picked during the build, not by you.
   Is it right? Ask the lawyer too.
