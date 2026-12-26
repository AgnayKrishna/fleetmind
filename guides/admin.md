# FleetMind guide: company admin

**First sign-in.** Use the username and temporary password from FleetMind. Choose your own password (at least 10 characters).

**Set up your company.** The setup opens by itself. Everything is saved at once.

1. **Company details**: printed on invoices.
2. **Depots**, then **Vehicles**: at least one of each. Type them in, or use **Import from a file** (CSV or Excel).
3. **Drivers**, **Users**, **GPS trackers**: you can press **Skip for now**.
4. **Finish and open the map**.

Later: **Settings**, **Company setup**, **Open the setup**.

**Users** (Settings, Users and roles)

- Press **Add a user**. Choose Dispatcher, Driver or Company admin. A driver needs a vehicle.
- The temporary password is shown only once. Give it to the person yourself. They choose their own.
- **Dispatcher's trucks:** press **Edit** and tick them under **Assigned trucks**. Without trucks a dispatcher can't use Undo.
- Forgotten password: **Reset password**. Somebody leaves: **Disable**.

**GPS trackers** (Settings). Only for a live company, and not yet tested with a real account.

- Mapon: enter the **API key**, press **Connect**, choose your vehicle for each one, press **Save matches**.
- Teltonika: type the **IMEI**, choose the vehicle, press **Add device**.

Before you track anyone, tell the drivers and ask a lawyer.

**Decisions.** "Needs you" on the map shows what waits for a person. Press **Review**, choose an option, then **Approve** or
**Reject**. In **Pricing and approvals** you set the **Dispatcher approval limit**. Bigger decisions, and those
with an unknown cost, come only to you.

**Undo.** Open **AI activity** and press **Undo**. Say why. **Redo** puts it back, if that is still possible. To be asked every time,
turn on **Ask me first**.

**Money**

- Set your rates in **Pricing and approvals** and press **Save pricing**. A new order gets its price from them.
- **Orders**, **Quote** works out a price for a customer.
- **Reports**, **Invoices**: press **Make invoice** for a delivered order, then **Print** or **Download PDF**. FleetMind never sends it.
- The customer's name is on the invoice only if it was on the order. Both order forms have a field for it.

**AI limit** (Settings, Claude for exceptions). Set **Daily limit, $** and press **Save limit**. 0 turns Claude off. The rules then
decide everything.

**Data and privacy** (Settings)

- **Download** gives a ZIP with all company data. Keep it safe: it has prices and personal data. It is a copy for you; FleetMind
  can't load it again.
- **One driver**: download their data, or **Delete this driver**. That can't be undone.
- FleetMind makes the backups. **System** at the bottom shows **Last backup**. If it says "none yet", ask FleetMind.
- **Activity log** shows who did what.
