# Deploying FleetMind

## Photo storage

Delivery photos go to a private S3-compatible bucket (Cloudflare R2, Backblaze B2, Scaleway, AWS). Without one they stay on
the server's disk, and Render's free plan wipes that disk at every deploy, restart and sleep.

**Not tried with a real account yet.** The tests use a fake S3 store, so run the check below before real use.

1. Create a bucket in the EU and keep it private. On Cloudflare R2: *Create bucket* > *Specify jurisdiction* > EU.
2. Create an access key that can read, write, list and delete in this bucket only.
3. Set all five variables on the server. If only some are set, photos are refused, not saved to the disk.

| Variable | Value |
|---|---|
| `S3_ENDPOINT` | The provider's address without the bucket name. R2 in the EU: `https://<account id>.eu.r2.cloudflarestorage.com` |
| `S3_REGION` | `auto` for R2, otherwise the region in the address, such as `eu-north-1` |
| `S3_BUCKET` | The bucket's name |
| `S3_KEY_ID` | The access key's id |
| `S3_SECRET` | The access key's secret. Never put it in git |

**Check it.** This saves, reads, lists and deletes a small test file, opens it with a signed link, and makes sure a stranger
can't read it:

    python -m backend.storage check

**Move photos that are already on the disk.** Run this on the server that has them. The first command only counts; the second
one moves them, and deletes a local file only after its copy was read back:

    python -m backend.photos move
    python -m backend.photos move --yes

These commands use the variables of the terminal they run in. To use a `.env` file, put `python -m dotenv run --` in front:
`python -m dotenv run -- python -m backend.storage check`. Render's free plan has no shell, so run the check on your own
computer with the same five values.

**Who can open a photo.** The company's admin and dispatchers. FleetMind checks this, then gives the browser a link to that one
photo for 5 minutes. Anyone who gets the link can open the photo until then. The bucket needs no CORS settings.

Sources: [Render free plan](https://render.com/docs/free), [R2 data location](https://developers.cloudflare.com/r2/reference/data-location/)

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
