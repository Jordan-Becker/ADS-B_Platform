# Troubleshooting

## Raspberry Pi image

| Symptom | What to check |
| --- | --- |
| No setup page | Give the first boot several minutes. Check Ethernet, look up the Pi's IPv4 address in your router and open that address on port 8080. Finish any OS account prompt on the Pi screen. |
| Windows can't find the boot partition | Reinsert the verified card, cancel any format prompt and make sure only one ADS-B Platform card is connected. Alternatively, use the code on the Pi screen. |
| Missing setup code | Before saving station settings, run `sudo cat /var/lib/adsb-setup/code` locally on the Pi. Keep the result private. |
| Setup closed after saving | This is expected. Use `http://raspberrypi.local/dashboard/` without port 8080 or substitute the Pi's local address. |
| Empty map | Check the antenna, USB receiver and power supply, then run `sudo /usr/local/sbin/adsb-check` on the Pi. Fresh snapshots can contain zero aircraft. |
| No replay yet | Wait for position reports, allow a few minutes for the first recording and check available storage. |
| Feeder says “Not installed” | The image receives locally. Provider software and registration are separate. |

To return to your existing receiver, shut down the Pi safely and reinstall your original card with power disconnected.

## Desktop demo and development

| Symptom | Check |
| --- | --- |
| The command cannot find demo.py | Open a terminal in the extracted folder that contains README.md and the tools directory. |
| Python is missing or too old | Run `py -3 --version` on Windows or `python3 --version` on Linux and macOS. Use 3.11 or newer. If the Windows launcher is absent, try `python -B tools\demo.py` with a compatible Python on PATH. |
| The local page will not open | Leave the command running and open the exact address printed on that computer. Each run can have a different port. |
| The live map or feeder status is absent | The demo has sample traffic in Playback. It does not start tar1090 or connect to any feeder. |
| The sample export is empty | Start the demo again and leave the prefilled flight and dates in place. The sample uses TEST124 on December 10, 2026 from 02:30 to 02:41 UTC, with the end time excluded. |
| A build says the destination exists | Pick a new directory. The staging tool preserves existing output. |

For a reproducible issue, include the release version, OS, browser, Python version, steps and expected result. Use the synthetic demo when possible. Omit private station data and credentials.
