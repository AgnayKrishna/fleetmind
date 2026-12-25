**DRAFT, NEEDS A LAWYER. Not legal advice. Do not use with real drivers or customers before a lawyer has checked it.**

# Impact assessment (DPIA): is it needed, and what goes in it

## Is it needed? Very likely yes

A data protection impact assessment is needed when processing is likely to bring a high risk for people (GDPR, Article 35(1)).
The Latvian Data State Inspectorate has published a
[list of cases](https://dvi.gov.lv/lv/media/92/download) (18 December 2018, read 22 December 2026) for controllers whose main or
only establishment is in Latvia. Several fit a carrier that tracks its drivers:

| On the list | Fits FleetMind? |
|---|---|
| 5(b) and (c): monitoring people at work, or people who need special protection, with the workplace as an example | Yes |
| 7: monitoring employees | Yes |
| 8: large-scale tracking, "including lifestyle apps or logistics companies" | Yes, if the scale is large |
| 9: location data together with at least one of the list's criteria | Yes: employees are named as people who need special protection, and the monitoring is systematic |
| 6: innovative technology together with at least one criterion | Possibly, when AI is on |

Check with the Inspectorate whether the list is still current.

**Who does it:** the carrier, as controller, **before** tracking starts. FleetMind helps with facts (Article 28(3)(f)). We suggest
that FleetMind prepares one filled-in template for all carriers. Do it for a pilot too, unless the lawyer says otherwise.

## What it must cover (Article 35(7))

**1. Description**
- [ ] What is recorded, how often, for which vehicles and drivers (start from the table in [README.md](README.md))
- [ ] Each purpose separately, and the legitimate interest behind it
- [ ] Who sees what, all recipients and countries (Annex 3 of the agreement)
- [ ] How long each kind of data is kept

**2. Is it necessary and proportionate?**
- [ ] Would less do? Only mileage, a position every few minutes, fewer days than 90
- [ ] Balance of the employer's interest against the drivers' interests, in writing, before the start
- [ ] No use for a new purpose. Data collected against theft may not be used to judge a driver's efficiency (DVI's example)
- [ ] Private use and rest are not tracked, and how. **FleetMind has no switch for this today**
- [ ] Drivers get the information sheet before the start, and know how to object

**3. Risks for drivers and others**
- [ ] Constant pressure, or tracking in private time
- [ ] Data used for discipline, ranking or pay. Regulation 561/2006, Article 10, bans pay by distance or load that endangers
      road safety
- [ ] Wrong conclusions: GPS gaps and jumps, wrong driver on a vehicle, driving-time figures that differ from the tachograph
- [ ] The program gives jobs unfairly, or nobody really checks it (Article 22)
- [ ] Colleagues see more than they need. **Every dispatcher sees every driver today**
- [ ] Leaks, a stolen or shared phone, false positions sent with a known device number
- [ ] Health data in notes; strangers in photos
- [ ] Data in the US or with Telegram

**4. Measures**
- [ ] Security that really exists (Annex 2; do not count planned measures)
- [ ] Automatic deletion, export and deletion per driver. Built; check the periods (DEPLOY.md, "Data retention")
- [ ] A person can overrule the program, drivers know whom to call, and overrides are looked at
- [ ] Written internal rules: who may look, for what, and what happens on misuse (DVI asks for these)
- [ ] AI and Telegram stay off until each is assessed

**5. People to involve**
- [ ] The data protection officer, if there is one (Article 35(2))
- [ ] Drivers or their representatives, where appropriate (Article 35(9)), and any duty to consult under the Labour Law
- [ ] The Inspectorate, before the start, if the risk stays high despite the measures (Article 36)

**6. Decision**
- [ ] Remaining risk, decision, name, date
- [ ] Next review: [DATE], and whenever something changes (Article 35(11)): new tracker, AI on, new purpose, longer storage

## The state today

With the code of 25 December 2026, points 2 (private use) and 3 (dispatcher access) cannot be answered well.
Fix these first, or the assessment will probably end with a high remaining risk.
