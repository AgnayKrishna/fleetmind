# Teltonika devices

**Not verified with a real device yet.** The decoder is tested with the sample packets from Teltonika's wiki. Try one
device first and compare the map with where the vehicle really is.

Teltonika devices send their data over plain TCP. Web hosts such as Render only accept HTTP. So a small program, the
gateway, runs on a server of its own: devices connect to it, and it sends their readings to FleetMind over HTTPS.
It stores nothing. A device gets "received" only after FleetMind accepted the data, otherwise it sends it again.

## 1. Run the gateway

You need a small Linux server with a fixed public address and Python 3.12.

1. Copy the project to the server. In its folder: `python3 -m venv .venv`, then `.venv/bin/pip install httpx`.
2. Make a secret: `python3 -c "import secrets; print(secrets.token_urlsafe(48))"`.
   Put the same secret in FleetMind's settings and in the gateway's. Never put it in git.
3. Set these environment variables for the gateway:

| Setting | Meaning |
|---|---|
| `FLEETMIND_URL` | full https address of FleetMind's tracker route: `https://<your FleetMind>/api/trackers/gateway` |
| `TRACKER_GATEWAY_SECRET` | the shared secret, at least 32 characters |
| `ALLOWED_IMEIS` | your devices, separated by commas; empty = every device. Set it. |
| `DEVICE_FAMILY` | `basic` (default), `fmb` or `fmx6`, see below |
| `GATEWAY_PORT` | default 5027 |
| `GATEWAY_HOST` | default 0.0.0.0 |
| `GATEWAY_MAX_CONNECTIONS`, `GATEWAY_MAX_PER_IP` | default 500 and 50. Devices on one mobile network can share an address: raise the second one for a big fleet. |
| `GATEWAY_IDLE_S` | close a silent connection after this many seconds, default 900 |

4. Start it: `.venv/bin/python -m backend.trackers.teltonika_gateway`. Use systemd or similar so it starts again after
   a restart of the server.
5. Open the TCP port (5027) in the server's firewall. Keep the server's clock right (NTP): FleetMind refuses
   messages that are more than 5 minutes off.

### Device family

The same number means different things on different models, so the gateway must know the kind of device:

- `basic`: position, speed, ignition, and the odometer (id 16). Safe for every model.
- `fmb`: FMB/FMC/FMM 9xx, 1xx, 0xx. Adds fuel and mileage from the vehicle.
- `fmx6`: FMB/FMC/FMM 640 and 650 (trucks). Adds fuel and mileage from FMS, CAN and the tachograph.

Mixed fleet: give it per device, `ALLOWED_IMEIS=356307042441013:fmb,356307042441014:fmx6`.

## 2. Set up a device

Use Teltonika Configurator (Windows):

1. GPRS: the APN of the SIM card. Server settings: the gateway's address as domain, port 5027, protocol TCP, TLS off.
2. System: data protocol Codec 8 or Codec 8 Extended. Ids above 255 only work with Codec 8 Extended.
3. I/O: turn on Ignition and Total Odometer, and the fuel level if the device can read it.
4. Server Response Timeout: 30 seconds or more, because the device waits until FleetMind answered.
5. Save to the device. The gateway's log shows `device ... connected`.

Or by SMS (two spaces first when the device has no SMS login):
`  setparam 2001:APN;2002:APN_user;2003:APN_password;2004:SERVER;2005:5027;2006:0`

## Good to know

- An IMEI is not a password, and the devices' TCP connection is not encrypted: someone who knows an IMEI can send wrong
  positions for it. A private APN from the SIM operator, with the port open only to it, prevents that.
- LLS fuel probes are not read, because their unit depends on how the probe is set up.
- `wrong checksum` or `unknown codec` in the log: check the data protocol setting.

Docs: [Codec](https://wiki.teltonika-gps.com/view/Codec),
[GPRS settings](https://wiki.teltonika-gps.com/view/FMB120_GPRS_settings),
[first start](https://wiki.teltonika-gps.com/view/FMB120_First_Start),
[ids FMB120](https://wiki.teltonika-gps.com/view/FMB120_Teltonika_Data_Sending_Parameters_ID),
[ids FMC650](https://wiki.teltonika-gps.com/view/FMC650_Teltonika_Data_Sending_Parameters_ID).
