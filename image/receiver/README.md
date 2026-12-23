# Receiver and local map

This part of the image builds [readsb 3.16.21](https://github.com/wiedehopf/readsb/tree/321931802d89f1695a38f6dfb0a64ba5c1211be4) for an RTL-SDR and serves [tar1090 3.14.1825](https://github.com/wiedehopf/tar1090/tree/5d59b1ba2c5e30eb23f1161940367b7767f10ad5) at `/tar1090/`. It installs no feeders and performs no boot-time downloads.

Run `bash receiver/fetch.sh /tmp/receiver-src` on a Linux build host with Git, curl and CA certificates. Copy the result, including both bare Git repositories, and this directory to the arm64 Raspberry Pi OS Bookworm staging filesystem. After `apt-get update`, run `bash receiver/install.sh /tmp/receiver-src` as root in the fresh image chroot with service starts blocked. Omitting the input path fetches from GitHub in the chroot. The parent image build handles temporary files and build package removal. Keep the runtime libraries marked as manual installs. Lighttpd needs the standard Debian alias, redirect and setenv modules.

## First boot

Setup writes `/etc/adsb-platform/readsb.env` with decimal `LAT` and `LON` assignments, creates `/etc/adsb-platform/configured`, then starts readsb or reboots. The dedicated user can access USB IDs 0bda:2838 and 0bda:2832. The DVB-T driver for those sticks is blacklisted. The receiver uses automatic gain, a 450 NM limit, a persistent range outline and hourly saves in `/var/lib/readsb`. Only the loopback interface accepts Beast connections on TCP 30005.

The map and dashboard expose the precise receiver location on the local network. Use a trusted LAN and keep the web server off the public Internet. The live map defaults to local land and boundary outlines. Switching to online tiles or external services in the browser may contact other sites. This build omits the third-party aircraft registry and the separate tar1090 history daemon. The dashboard provides replay.

## On-board verification

After setup with an attached RTL-SDR, wait for the receiver to initialize and run these on the Pi.

```sh
systemctl is-active readsb lighttpd
/usr/local/bin/readsb --version
ss -ltn 'sport = :30005'
python3 - <<'PY'
import json, pathlib, time, urllib.request
for name in ('aircraft', 'stats', 'receiver'):
    path = pathlib.Path('/run/readsb') / (name + '.json')
    data = json.loads(path.read_bytes())
    assert isinstance(data, dict)
    if name == 'aircraft':
        assert time.time() - path.stat().st_mtime < 30
    if name == 'receiver':
        assert all(field in data for field in ('lat', 'lon'))
    print(name, 'OK')
for path in ('', 'data/aircraft.json', 'natural-earth.geojson'):
    with urllib.request.urlopen('http://127.0.0.1/tar1090/' + path, timeout=5) as response:
        assert response.status == 200
        print(response.url, response.status)
PY
```

Both services should be active. Check for a single listener at 127.0.0.1:30005. Open the map in a fresh browser window, check the site marker, and confirm airborne traffic when signals are available. For USB or permission errors, inspect `journalctl -u readsb -b`. The journal can include the site's coordinates.

## Sources

The card carries the original readsb and tar1090 archives, their licensing files and these build scripts under `/usr/local/share/doc/adsb-platform-receiver/`. readsb is GPL-3.0-or-later and tar1090 is GPL-2.0-or-later. Individual files and bundled libraries may include additional notices. The readsb source compiles unchanged. The map deployment adds a version label, appends local defaults to config.js, provides empty optional metadata and history indexes, and combines three [Natural Earth](https://github.com/nvkelso/natural-earth-vector/tree/ca96624a56bd078437bca8184e78163e5039ad19/geojson) public domain datasets at 1:50 million scale. See `pins.sh` for exact source identifiers and blob checks. Operating system packages carry their own notices under `/usr/share/doc/`. Review source distribution requirements for the complete OS image before public release.
