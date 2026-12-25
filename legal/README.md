**DRAFT, NEEDS A LAWYER. Not legal advice. Do not use with real drivers or customers before a lawyer has checked it.**

# FleetMind privacy documents

Written on 22 December 2026 from the code on that day. **[planned]** means it is in the plan but not in the product.
When the code changes, these documents must change too.

## The drafts

| File | For whom | Who fills in the blanks |
|---|---|---|
| [privacy-notice.md](privacy-notice.md) | People who use FleetMind, website visitors, sales contacts | FleetMind |
| [driver-information-sheet.en.md](driver-information-sheet.en.md), [.lv](driver-information-sheet.lv.md), [.ru](driver-information-sheet.ru.md) | Drivers | The carrier (the employer). FleetMind supplies the template |
| [data-processing-agreement.md](data-processing-agreement.md) | Carrier and FleetMind | Both. FleetMind keeps the annexes up to date |
| [dpia-checklist.md](dpia-checklist.md) | The carrier, before tracking starts | The carrier, with FleetMind's help |

Blanks look like [COMPANY NAME]. LV and RU need a native-speaker check.

**Do not track real drivers until** a lawyer has checked these drafts, the carrier has done its impact assessment, the
drivers have the sheet, and the "before real drivers" problems below are fixed.

## Who is responsible (our assumption)

- The carrier decides why and how its drivers' data is used: **controller**. FleetMind works for it: **processor**.
- For sales contacts, website visitors, contracts with carriers and platform security, FleetMind is itself the **controller**.

## What data there is

"Database" is PostgreSQL when `DATABASE_URL` is set, otherwise a SQLite file on the server. "Memory" is lost at a restart.
"Running day" is the latest state of the fleet: in memory, and saved in the database every few seconds so a restart loses nothing.
Each save replaces the one before. A saved day that could not be read is kept as it was, until someone removes it by hand.
**Updated on 25 December 2026:** a daily job deletes old data, and a company or a driver can be exported and deleted. The
periods are in [DEPLOY.md](../DEPLOY.md), "Data retention"; where the table below says "No limit set" for photos, receiver names, the
decision log or the audit log, those periods apply. Deleted data stays in the backups for about 8 weeks.

| What | Whose | Purpose | Where stored | How long | Who gets it |
|---|---|---|---|---|---|
| Account: name, username, role, vehicle, password hash | Users, drivers | Sign in, access rights | Database | No limit set | Admin and FleetMind support (never the hash) |
| Session: hashed token, username, company, times | Users, guests | Stay signed in | Database | Valid 12 hours; removed at the next sign-in by anyone after that | Nobody in the app |
| IP address | Visitors, users | Limit failed sign-ins and map requests | Memory. The host may also keep access logs | Counted for 5 minutes and 1 minute. Host logs: [CHECK WITH HOST] | Host |
| Driver's name, phone, licence class (file import) | Drivers | Show who drives what. Phone and licence are stored but not used anywhere yet | Database (settings) | No limit set | Name: admin, all dispatchers, support |
| Vehicle position now | Drivers, indirectly | Live map, choosing a vehicle, arrival times | Database (running day): the latest position and the current route | Until the next position | Admin, all dispatchers, support; map and route services (see the agreement, Annex 3) |
| Location history from trackers: position, time, speed, direction, ignition, fuel, odometer | Drivers, indirectly | [CARRIER'S PURPOSE] | Database [planned]. The tracker code exists but is not connected | 90 days by default, set per company [planned] | As above |
| Places where a load was handed over or a vehicle broke down | Drivers, indirectly | Send a replacement vehicle | Database, with the order | No limit set | Admin, dispatchers, support |
| Saved road routes: start and end coordinates | Drivers, indirectly | Fewer route requests | File on the server, `route_cache.json` | Until 3,000 routes push it out | Nobody in the app |
| Driving time, breaks, rests, warnings | Drivers | Plan within Regulation 561/2006. Not a tachograph and not a legal record | Counters: database (running day). Breaks and urgent warnings, with the driver's name: database (decision log) | Counters: only the current ones are kept. Decision log: no limit set | Admin, all dispatchers, support, the driver |
| Driver's reports: arrived, loaded, delivered, break, problem note | Drivers | Run the job | Database (decision log) | No limit set | Admin, dispatchers, support |
| Receiver's name, "signed" yes/no, damage note | Receivers at delivery, drivers | Proof of delivery. The drawn signature itself is **not** sent or stored | Database, with the order | No limit set | Admin, dispatchers, support |
| Delivery photos | Anyone in the picture, drivers | Proof of delivery | Server disk; private EU bucket [planned] | No limit set. A free host's disk may be wiped at a restart | Admin, dispatchers |
| Dispatcher's messages to a driver | Drivers, dispatchers | Run the job | Database (running day), the last 300 | Until 300 newer ones push it out | The driver; admin, dispatchers and support through the log |
| Photos, receiver names and actions waiting for signal | Drivers, receivers | Work without signal | The driver's own phone | Until sent. Not cleared at sign-out | Anyone using that phone |
| Telegram chat number linked to a username | Drivers, admins | Telegram bot (off by default) | Database (settings) | Until replaced; there is no unlink button | Telegram |
| Customer's name on orders and invoices | Customers | Orders, invoices | Database | Orders: no limit set. Invoices: the law sets a minimum, see question 9 | Orders: admin, dispatchers, support. Invoices: admin |
| Who approved, undid or changed something, and why | Admins, dispatchers | Traceability; reasons are shown to the AI next time | Database | No limit set | Admin, dispatchers, support; Anthropic if AI is on |
| Audit log | Users | Security | Database [planned] | [TO DECIDE], see question 10 | [TO DECIDE] |
| Sales contacts: company, city, website, email, draft email, status | Contacts at freight companies | Offer a pilot | Database and local files, not in the public code | No limit set | FleetMind; Anthropic if AI is on |

## Problems in the code that the documents had to admit

**Before real drivers**

1. **Deletion can miss a name in free text.** Names in log sentences are replaced when a driver is deleted, but not a nickname, a
   misspelling or another grammatical form (`backend/privacy.py`). The periods still need a lawyer (`backend/retention.py`).
2. **No private-use or off-duty switch.** The tracker format has no such field and nothing filters by working hours
   (`backend/trackers/base.py:11-23`, `track.py:38`). The Latvian authority says there is no basis to track private use.
   The plan does not mention this.
3. **Every dispatcher sees every driver's position and hours**, not only their own vehicles: the server marks them "mine" but
   sends all (`backend/app.py:441-442`).
4. **Driver names and remaining hours go to Claude when AI is on**, though a vehicle id would do (`backend/sim.py:713-717`,
   used in `backend/agents.py:486` and `:541`). Chat also sends the last 20 log lines, with names and drivers' free text
   (`backend/agents.py:657-663`).
5. **AI switches itself on** when the server has the `claude` command and `AGENT_MODE` is not set. It then uses a personal
   subscription login, not the commercial API (`backend/llm.py:74-94`). Set `rules` or `api` on every server with real data.
6. **Hosting has no EU region set** (`render.yaml:2-8`). Render's default is Oregon, USA.
7. **Support access leaves no trace.** FleetMind staff can open any company, read-only, without a log entry
   (`backend/app.py:341-347`).

**Also to fix**

8. Every visitor's browser contacts Google for fonts (`frontend/index.html:9-11`, `frontend/driver.html:9-11`), so Google gets
   the IP address. Hosting the font ourselves ends that. Map data comes from OpenFreeMap (`FleetMap.tsx:32-34`).
9. The phone's waiting list is not tied to a user and not cleared at sign-out (`frontend/src/driver/DriverApp.tsx:43-53`,
   `:361`). On a shared phone, the next driver's session can send it.
10. The receiver signs on the screen, but only "signed: yes" is kept (`DriverApp.tsx:533`). The screen does not say so.
11. Route start and end points stay on disk, with no company or date to delete by (`backend/services.py:407-409`, `:434-444`).
12. Phone and licence class are stored but never used (`backend/setup_import.py:357`): against data minimisation.
13. Free text can hold health data, for example "I feel ill". A problem note is saved in the log (`backend/app.py:313-315`) and
    can go to Telegram in the daily summary (`backend/telegram_bot.py:273`, `:281-282`).
14. No link to a privacy notice on the sign-in page or in the driver's app.
15. The sales list has no "do not contact" status (`backend/gtm.py:41`), although the emails promise it (`:206`).
16. The plan says real companies' sales data was taken out of the repository but stays in its git history, and that making
    the repository private is still to do (`FINISH_PLAN.md:85`, `:142`). Until then it may be public.
17. Teltonika devices send positions unencrypted to the gateway (`backend/trackers/README.md:60-61`). With an empty
    `ALLOWED_IMEIS` it accepts any device (`teltonika_gateway.py:106`).
18. Open-Meteo's free service is for non-commercial use only. The public OSRM server is a demo server; check its terms.

## Open questions for the lawyer

1. Are the controller and processor roles right? Is FleetMind ever a joint controller (Art. 26), for example if it uses the
   data to improve the product?
2. Is legitimate interest (Art. 6(1)(f)) the right basis for vehicle location? Can the carrier rely on a legal obligation for
   any driving-time data, given that FleetMind is not the tachograph?
3. Private use of vehicles, and rest periods spent in the cab: must tracking stop, and is a driver-operated switch enough?
4. Is 90 days of location history justified? For which purpose? Would less do?
5. The rules engine gives jobs to drivers without a person confirming each one. Can that be a decision with a "similarly
   significant" effect (Art. 22)? What if a carrier links it to pay or discipline?
6. Which Latvian rules apply under Art. 88, and must employee representatives be consulted first (Labour Law, Section 11)?
7. Is the information duty under Art. 13 or Art. 14 when data comes from a device in the vehicle? The sheet covers both.
8. Does an impact assessment have to exist before a pilot with one small carrier? (We assume yes, see the checklist.)
9. Retention: proof of delivery, photos and orders. The Accounting Law, Section 28, sets at least 5 years for other supporting
   documents. Do photos and receiver names count as such documents?
10. Audit log: does the one-year limit for audit trails in Section 37 of the Personal Data Processing Law apply?
11. Transfers: which tool covers each US provider? The EU-US Data Privacy Framework was under appeal (C-703/25 P) when last
    seen. Is Telegram usable for work messages at all, as it is its own controller?
12. TomTom, HERE and the route servers get coordinates without a name or vehicle id. Is that personal data in their hands, and
    are they processors or controllers?
13. Receivers and people in photos: how are they informed, and by whom?
14. Sales emails: what do Latvian rules on commercial messages allow for a general company address and for a named person?
15. Does either party need a data protection officer (Art. 37)?
16. Use this agreement, or the Commission's ready-made controller-processor clauses (Decision 2021/915)?
17. Drivers who work in several countries, or are not employees: does anything change?
18. Does the EU AI Act class software that gives work to people as high-risk, and what follows? Not researched here.

## Sources, all read on 22 December 2026

EUR-Lex returned empty pages to our tool. The articles were read in the copy of the **original** EU texts on legislation.gov.uk.
**Check the current EUR-Lex versions**, above all for the two transport regulations, which have been amended.

| Source | Used for |
|---|---|
| GDPR: [EUR-Lex](https://eur-lex.europa.eu/eli/reg/2016/679/oj/eng), read [here](https://www.legislation.gov.uk/eur/2016/679/adopted) | Art. 6, 12-18, 20-22, 26, 28, 30, 32-36, 44-46, 49, 88 |
| Latvian authority (DVI), 5 May 2022: [May I track my employee's trips?](https://www.dvi.gov.lv/lv/jaunums/dviskaidro-vai-drikstu-izsekot-sava-darbinieka-braucieniem) | Purpose, basis, private use, information, access |
| DVI, 18 December 2018: [processing that needs an impact assessment](https://dvi.gov.lv/lv/media/92/download) | DPIA checklist |
| [Regulation 561/2006](https://eur-lex.europa.eu/eli/reg/2006/561/oj), [Art. 10 as read](https://www.legislation.gov.uk/eur/2006/561/article/10/adopted) | Tachograph data kept at least 12 months; no risky pay by distance |
| [Regulation 165/2014](https://eur-lex.europa.eu/eli/reg/2014/165/oj), [Art. 7 as read](https://www.legislation.gov.uk/eur/2014/165/article/7/adopted) | Tachograph data only for checking the rules |
| [Personal Data Processing Law](https://likumi.lv/ta/en/en/id/300099-personal-data-processing-law) | Section 37, audit trails |
| [Accounting Law](https://likumi.lv/doc.php?id=324249) | Section 28, retention |
| [Labour Law](https://likumi.lv/ta/en/en/id/26019-labour-law) | Section 11, employee representatives (rest not read) |
| Working Party [Opinion 2/2017 on data processing at work](https://ec.europa.eu/newsroom/article29/items/610169) | **Full text not read**, only summaries. The lawyer should read the part on vehicles |
| EDPB [Guidelines 1/2024 on legitimate interest](https://www.edpb.europa.eu/documents/guidelines/guidelines-12024-on-processing-of-personal-data-based-on-article-61f-gdpr_en) | **Existence checked, text not read** |
| [Decision 2021/915](https://eur-lex.europa.eu/eli/dec_impl/2021/915/oj) | Ready-made processor clauses; search summary only |
| [Case C-703/25 P](https://eur-lex.europa.eu/eli/C/2025/6610/oj/eng) | Appeal on the Data Privacy Framework; search summary only |

Provider sources are in Annex 3 of the agreement. Art. 37 GDPR and the AI Act were not read: they appear only as questions.
