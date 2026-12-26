# Showing FleetMind in 5 minutes

The demo company is a simulation: 30 made-up vehicles, made-up customers and prices. Say so at the start.

## Before the demo

1. On your own PC, run `share.bat`. It asks for a demo password and then shows a link like `https://something.trycloudflare.com`.
2. Add `/?key=` and the demo password to the link, and send it to yourself. Changes need this password; looking doesn't.
   The link is new each time you run `share.bat`.
3. Set the PC to never sleep. Keep both windows open.
4. Open the link on the other computer a few minutes early, so trucks are already on the road. Sign in as `admin`.
5. As a backup, have a screen recording ready, or a copy on a server ([DEPLOY.md](DEPLOY.md)).

To use Claude in the demo, install Claude Code on your PC and sign in with it once. Without it the rules decide, and everything
below still works.

## By hand

| Time | Show | Say |
|---|---|---|
| 0:00 | The map | "This is the fleet. Today it is simulated; a real company sees its own trucks here by GPS." |
| 0:40 | **AI activity** | "Normal orders are given to trucks by fixed rules. Everything done automatically is listed here, and most of it has an Undo." |
| 1:30 | The flask button at the top, **Traffic jam**. Then the activity on the map page | "The detour is cheap and low risk, so it is done at once." |
| 2:20 | The flask button, **Breakdown**. Then **Needs you**, **Review**, and approve an option | "Moving a load to another truck is high risk, so a person decides. The rules check every option first. Claude may choose between them, but it can't skip the approval." |
| 3:40 | Type "Which jobs are at risk?" in the search field at the top and choose **Ask the AI team** | "It answers from the live data." |
| 4:30 | **Reports** | "On-time deliveries, cost per km, and what was decided by itself or by people." |

## The built-in tour

The dashboard has its own guided 5-minute tour, for a simulation company. Start it from the account menu (**Demo tour (5 min)**) or
open the site with **`/?tour=1`** and sign in.

- A panel in the bottom-right corner gives each step: what is on screen, one line to say, and a timer against 5:00. **Next** moves the app by itself (page, vehicle, dialogs). Clicking Next also closes any dialog the step opened.
- The 8 steps:
  1. the live fleet
  2. Needs you
  3. the driving-time co-pilot
  4. orders that lose money
  5. an order from an email
  6. what if a truck breaks down
  7. Undo teaches the team
  8. what is real and what is sample
- **Sign in as the company admin (`admin`) for the full tour.** It then adds three sample orders tagged "Sample data" (sample customers; the Baltic Wood one loses money) and opens the email step with a sample email. Ending the tour takes these orders out again. With **View as guest** the tour still works, but read only: no sample orders and no email dialog.
- Everything made up is tagged "Sample data". The last step says what is real (routing, EU driving-time rules, decision rules) and what is sample (fleet, customers, prices, fuel stations).
