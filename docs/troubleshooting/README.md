# Troubleshooting

| Symptom | Check |
| --- | --- |
| The command cannot find demo.py | Open a terminal in the extracted folder that contains README.md and the tools directory. |
| Python is missing or too old | Run `py -3 --version` on Windows or `python3 --version` on Linux and macOS. Use 3.11 or newer. If the Windows launcher is absent, try `python -B tools\demo.py` with a compatible Python on PATH. |
| The local page will not open | Leave the command running and open the exact address printed on that computer. Each run can have a different port. |
| The live map or feeder status is absent | The demo has sample traffic in Playback. It does not start tar1090 or connect to any feeder. |
| The sample export is empty | Start the demo again and leave the prefilled flight and dates in place. The sample uses TEST124 on December 10, 2026 from 02:30 to 02:41 UTC, with the end time excluded. |
| A build says the destination exists | Pick a new directory. The staging tool preserves existing output. |

For a reproducible issue, include the release version, OS, browser, Python version, steps and expected result. Use the synthetic demo when possible. Omit private station data and credentials.
