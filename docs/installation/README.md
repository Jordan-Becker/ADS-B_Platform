# Build a local copy

To flash a card, follow the [Pi image guide](../../image/README.md). For an interactive preview, try the [sample flight](../demo.md). The commands below prepare files for development on Linux. Use Python 3.11 or newer, the system time zone database and Node.js 18 or newer for the JavaScript tests.

From the repository root, use a new destination directory.

```sh
python3 -B tools/build.py station.example.json ../adsb-stage
```

The build prints the output path and creates the following files under the destination.

| Relative path | Contents |
| --- | --- |
| `opt/adsb-platform/current/` | Dashboard, telemetry, event workers, station settings and web assets |
| `opt/adsb-platform-replay/` | Recorder and local radio input |
| `etc/systemd/system/` | Three example units for telemetry, events and recording |
| `runtime-links.json` | Paths the image connects to published data at first setup |

The command leaves system users, running services and OS files alone. The optional Pi controls and legacy recorder stay outside the output. Verify the result with the [test instructions](../../tests/README.md).

## Receiver integration

Live use requires readsb with local JSON under `/run/readsb` and Beast output on port 30005, tar1090, a web server, storage and separate service accounts. The dashboard expects its assets at `/dashboard/` and the map at `/tar1090/`. Serve only the web files and intended data paths. The example lighttpd rules cover request methods only. The operator must provide access controls, storage limits, service permissions and feeder registration.

The service definitions and paths are for development. The experimental image includes its own first-boot setup. There is no in-place migration procedure. Do not copy the staging folder over an existing receiver.
