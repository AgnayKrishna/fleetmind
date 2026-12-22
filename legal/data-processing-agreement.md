**DRAFT, NEEDS A LAWYER. Not legal advice. Do not use with real drivers or customers before a lawyer has checked it.**

# Data processing agreement

Between **[CARRIER NAME]**, registration number [NUMBER], [ADDRESS] ("the carrier", controller)
and **[COMPANY NAME]**, registration number [NUMBER], [ADDRESS] ("FleetMind", processor).

It is part of the service contract of [DATE] and follows Article 28 of the GDPR (Regulation (EU) 2016/679). For data protection,
this agreement wins over the service contract.

[LAWYER: compare with the Commission's ready-made clauses, Decision (EU) 2021/915. Using those unchanged may be simpler.]

## 1. Subject and duration

FleetMind runs a fleet management service for the carrier. Annex 1 describes the processing. The agreement lasts as long as
FleetMind holds the carrier's personal data.

## 2. The carrier

The carrier decides the purposes and the legal basis. It informs drivers and other people, does any impact assessment, consults
employee representatives where required, and gives accounts only to people who need them. It does not use FleetMind to track
private use of vehicles.

## 3. FleetMind's duties (Article 28(3))

**(a) Instructions.** FleetMind uses the data only on the carrier's documented instructions, also for transfers outside the EU. The
instructions are this agreement, the service contract, the settings the carrier chooses and written requests. If the law requires
other processing, FleetMind tells the carrier first, unless the law forbids that. If FleetMind thinks an instruction breaks data
protection law, it says so at once.

**(b) Confidentiality.** Everyone at FleetMind with access is bound to confidentiality.

**(c) Security.** FleetMind takes the measures Article 32 requires. Annex 2 lists them. FleetMind may improve them, not weaken them.

**(d) Sub-processors.** See section 4.

**(e) People's rights.** FleetMind helps the carrier answer requests for access, correction, deletion, restriction, portability and
objection. It passes on requests it receives within [5] working days and does not answer them itself. Export and deletion for one
driver are [planned]. Until then FleetMind does this by hand, on request, within [PERIOD].

**(f) Help with Articles 32 to 36.** FleetMind helps with security, breaches, impact assessments and prior consultation of the
authority, with the information it has.

**(g) End of the service.** The carrier chooses: return or deletion. FleetMind then deletes all copies within [30] days, and
backups within [PERIOD] [planned], unless EU or Latvian law requires it to keep them.

**(h) Proof and audits.** FleetMind gives the carrier the information needed to show that Article 28 is met. It allows and helps
with audits and inspections by the carrier or its auditor. Practical rules: [NOTICE, FREQUENCY, COSTS].

FleetMind does not use the data for its own purposes, does not sell it, and does not train AI models with it.
[FLEETMIND TO CONFIRM. Any use of statistics needs its own clause.]

## 4. Sub-processors

The carrier gives general written permission for those in Annex 3 that are marked as used. FleetMind announces a new or replaced
one at least [30] days before. The carrier can object on data protection grounds within [14] days. If there is no solution, it can
end the affected service.

FleetMind binds each sub-processor in writing to the same data protection duties and stays fully liable for it (Article 28(4)).

## 5. Transfers outside the EU and EEA

Only with a basis in Articles 44 to 49: an adequacy decision, or safeguards such as the Commission's standard contractual clauses.
Annex 3 names the basis for each sub-processor. **A provider without one stays switched off.**

## 6. Personal data breaches

FleetMind tells the carrier without undue delay after it learns of a breach, and at the latest within [24] hours. It says what
happened, which people and data, how many, the likely effects, what has been done, and whom to call. Missing facts follow later.
The carrier decides whether to tell the authority (as a rule within 72 hours of learning of it, Article 33) and the people
concerned (Article 34).

## 7. Records, liability, law

FleetMind keeps the processor's record under Article 30(2). Liability: [LAWYER]. Law and court: Latvia [LAWYER].
Contacts for data protection: carrier [NAME, EMAIL]; FleetMind [NAME, EMAIL, PHONE].

Signed: [CARRIER, NAME, DATE] and [FLEETMIND, NAME, DATE]

---

## Annex 1: the processing

| | |
|---|---|
| **Purpose** | Plan and carry out transport: live map, orders, choice of vehicle, driving-time planning, messages, proof of delivery, invoices, reports. Other purposes: [CARRIER] |
| **What is done** | Collecting, storing, showing, calculating, sending to the sub-processors in Annex 3, deleting |
| **People** | Drivers, dispatchers, admins, receivers at delivery, people visible in photos, customers who are natural persons |
| **Data** | Accounts and sessions; driver's name, phone, licence class, vehicle; vehicle position; tracker history with speed, direction, ignition, fuel, odometer [planned]; driving time and rests; driver's reports and notes; receiver's name and "signed" mark; photos; messages; Telegram chat number; who decided what, and why |
| **Special categories** | None intended. Free text and photos can contain them by accident. Users are told not to enter them |
| **Frequency** | Continuous while the service is used |
| **Retention** | Location history: [90] days, set by the carrier [planned]. Sessions: 12 hours. Everything else: **no automatic deletion today**. Periods to agree before use: orders and proof of delivery [PERIOD], photos [PERIOD], decision log [PERIOD], accounts [PERIOD] after the person leaves |
| **Place** | [HOST, COUNTRY]. Database and file store in the EU [planned] |

FleetMind's driving-time figures are a planning aid. The carrier keeps its tachograph data itself, for the periods the law sets.

## Annex 2: security measures

**In place in the code on 22 December 2026**

- Each company's data is separated on the server, for every route. Automated tests check it.
- Roles: admin, dispatcher, driver, support. A route that is not on the list is refused.
- A driver sees only their own vehicle. **A dispatcher sees all vehicles of the company.**
- FleetMind support is read-only and does not see customer prices or photos.
- Passwords stored as salted PBKDF2-SHA256 hashes. Session tokens stored only as SHA-256 hashes, valid for 12 hours.
- "Log out on all devices". A new password ends all sessions.
- After 10 failed sign-ins in 5 minutes, further ones from that address or for that name are refused for a while.
- Photos: size and type checked, opened only by the company's admin and dispatchers. The driver page re-saves each photo, which
  removes hidden data such as GPS position.
- Provider keys stay on the server. Telegram messages are accepted only with a secret.
- Tracker gateway: messages to FleetMind are signed and sent over HTTPS. Not connected yet. The link from a Teltonika device to
  the gateway is **not** encrypted.

**[planned], do not promise yet**

- Database and private file store in the EU, short-lived links to files
- Daily backups and a tested restore
- Automatic deletion, export and deletion per company and per driver
- Audit log, including support access
- Switching accounts off, temporary passwords that must be changed
- Independent security review; error logs without personal data; health check of the database

**Not there and not planned: decide whether needed**

- Two-step sign-in
- A switch for private use or off-duty time
- Dispatchers limited to their own drivers
- Encryption of stored data by FleetMind itself. Ask the host whether it encrypts disks: [ANSWER]

## Annex 3: sub-processors and other recipients

What each one receives **according to the code**. Legal names, addresses and contracts must be filled in from the signed terms.

| Provider | For what | What it receives | Status | Place and transfer |
|---|---|---|---|---|
| **Hosting** [Render or other] | Runs the app and database | Everything in Annex 1, and IP addresses | Used | No region is set, so Render's default applies: [Oregon, USA](https://render.com/docs/blueprint-spec). Frankfurt can be chosen. Render states it is [certified under the Data Privacy Framework](https://render.com/security). Must be settled before real data |
| **Database host** | PostgreSQL | Everything in Annex 1 except photos | [planned] | EU. [PROVIDER] |
| **File store (bucket)** | Delivery photos | Photos; order and photo numbers in the file name | [planned] | EU. [PROVIDER] |
| **TomTom** | Truck routes, traffic, map images | Start and end coordinates (the start is often the vehicle's position now), size, weight, axles, dangerous goods yes/no. Map area. Requests come from our server: no driver name, vehicle id or user's IP | Only with a key | [COMPANY, COUNTRY, TERMS]. Processor or own controller? |
| **HERE** | Backup for routes | The same route data, no map images | Only with a key | [COMPANY, COUNTRY, TERMS]. Same question |
| **OSRM** public server | Last backup for routes; the first choice without keys | Start and end coordinates only | Used | Volunteer demo server with [server logs](https://routing.openstreetmap.de/about.html) [CONFIRM operator]. No processing contract. Run our own or switch it off for real fleets |
| **Open-Meteo** | Weather | Fixed coordinates of Riga. **No personal data** | Used | Swiss company. The [free service is non-commercial](https://open-meteo.com/en/terms): a paid plan is needed |
| **Telegram** | Driver bot, admin's daily summary | Chat number, commands, receiver's name; replies with vehicle, order, cargo, places, deadline and driving time left; the summary can quote alerts with drivers' names and notes | Off by default | It calls itself [controller](https://telegram.org/privacy), with EEA users' data in the Netherlands. So probably not a sub-processor. Bot chats are not described as end-to-end encrypted. Voluntary only |
| **Anthropic** (Claude) | AI suggestions and chat | For a breakdown, traffic, weather or urgent order: vehicles, order, cargo, places, costs, **candidate drivers' names and hours left**, earlier undo reasons. For chat: the question, the fleet's state and the last 20 log lines, **which can contain names and notes** | Off in the hosted setup (`rules`) | US. Its [DPA](https://www.anthropic.com/legal/data-processing-addendum) includes standard contractual clauses. API inputs and outputs [deleted within 30 days](https://privacy.claude.com/en/articles/7996866-how-long-do-you-store-my-organization-s-data), with exceptions. Only through the commercial API |
| **Mapon** | GPS tracker service | From us: the carrier's key, vehicle ids, time periods. It sends us positions, speed, direction, mileage, fuel, ignition, plates | Built, not connected | The carrier's own supplier: its [terms](https://www.mapon.com/en/policies/data-processing) make the client controller and Mapon processor. Probably not our sub-processor |
| **Server for the Teltonika gateway** | Passes on device data | Device number (IMEI), positions, speed, ignition, fuel, odometer. Stores no positions; its log has device numbers and IP addresses | Built, not connected | [PROVIDER, EU] |

**Contacted by the user's own browser**

| Provider | What it receives | Note |
|---|---|---|
| **Google Fonts** | IP address, browser details, page address | On every page. Host the font ourselves instead |
| **OpenFreeMap** | Requests for the map area being viewed | Hungarian operator, servers in Germany and Finland, delivery through Cloudflare. Its [notice](https://openfreemap.org/privacy/) says normal logs have no IP addresses |
| **Google Maps** | The destination, when a driver presses Navigate | The driver's own choice and account |
| **GitHub Pages** | IP address, browser details | Only if the pages are opened there |

Provider pages were read on 22 December 2026. The Render security page, the OSRM page and the Mapon and Google Fonts terms were seen
only as search summaries. Read the originals and sign or save the contracts before use.
