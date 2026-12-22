# Deploying FleetMind

## GPS trackers

Only live companies use GPS. A simulation company never takes GPS data, and a live company never shows a made-up position.
Everything here is off until it is set up.

**Not verified with a real account or device yet:** Mapon was built from its [API docs](https://mapon.com/api/) and tested
with made-up replies, Teltonika with the sample packets from its wiki. Try one vehicle first and compare the map with where
it really is. Check speed, mileage and ignition too: Mapon's docs don't give the units or the ignition format clearly.

### Settings on the web server

| Setting | Meaning |
|---|---|
| `TRACKER_KEY_SECRET` | Encrypts the companies' Mapon keys in the database. Without it, connecting Mapon is off. |
| `TRACKER_GATEWAY_SECRET` | Shared with the Teltonika gateway, at least 32 characters. Without it, the gateway's route answers 404. |

Make them with:

```
python -c "import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Keep a copy of `TRACKER_KEY_SECRET` somewhere safe, but not next to the database backups. If it is lost, every company has
to enter its Mapon key again. To change it, set `new,old`: new keys are encrypted with the first, both can be read. A key
stays encrypted with the old secret until the company enters it again, so keep the old one until then.

### Mapon

Nothing more to install. The company admin enters the API key in Settings, GPS trackers, and matches the vehicles. FleetMind
asks Mapon once a minute per company, and less often after errors.

### Teltonika

The devices send plain TCP, which a web host such as Render can't accept. Run the gateway on a small server of its own; it
passes the data on over HTTPS:

```
FLEETMIND_URL=https://<your FleetMind>/api/trackers/gateway
TRACKER_GATEWAY_SECRET=<the same secret as on the web server>
ALLOWED_IMEIS=<your devices>
python -m backend.trackers.teltonika_gateway
```

All its settings and how to set up a device: [backend/trackers/README.md](backend/trackers/README.md). Then the company admin
adds each device's IMEI in Settings, GPS trackers. Data from an unknown IMEI is refused, and the device sends it again later.

### When a vehicle shows "No signal since ..."

Counted from its last good position: 15 minutes; 1 hour if it stands still and the tracker doesn't report ignition; 25 hours if
the ignition is off, because parked devices report rarely; at once if its tracker is disconnected.

### Location history

Each company chooses how many days to keep (90 by default). **Old positions are not deleted automatically yet.**
