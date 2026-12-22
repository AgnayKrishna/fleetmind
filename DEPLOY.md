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
