# Regression checks

Run these commands from the repository root on Linux with Python 3.11+, time zone data and Node.js 18+.

```sh
python3 -B -m unittest discover -s tests -v
node tests/test_plane_icons.js
node tests/test_metadata_families.js
```

The suite uses temporary directories, synthetic aircraft and local sockets. It includes damaged recordings and an interrupted radio stream. The corresponding warnings are expected. Look for the final test status.

## Interactive browser checks

```sh
python3 -B tests/browser.py --demo
```

Open the printed address on the same computer within two minutes. Keep the tab visible while the test navigates nine pages at 1280 and 390 pixels and checks the results of the export. The terminal reports the final ZIP checks.

To exercise a [staged build](../docs/installation/README.md) with mixed archive formats and a deliberately corrupt radio frame, run the command below and open its new address.

```sh
python3 -B tests/browser.py ../adsb-stage/opt/adsb-platform/current/web
```
