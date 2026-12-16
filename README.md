# ADS-B Platform

Record ADS-B traffic on a Raspberry Pi, replay a flight, and inspect the radio messages behind its track. The dashboard brings together aircraft events, range history, signal quality, cooling and feeder status.

**v0.1.0-beta.1 · Source beta**  
The local demo runs with Python 3.11 or newer and a modern browser. It generates two aircraft and ten minutes of traffic on your computer. No radio, Raspberry Pi, account or Python packages are required for the demo.

## Try the sample flight

1. Download the [source ZIP from the beta release](https://github.com/tashkb-pixel/ADS-B_Platform/releases/tag/v0.1.0-beta.1) and extract it.
2. Open a terminal in the folder containing this README. Run the command for your system.
3. Open the local address printed in the terminal. Keep the terminal open while you explore.

**Windows Command Prompt**

```bat
py -3 -B tools\demo.py
```

**Linux or macOS**

```sh
python3 -B tools/demo.py
```

Playback opens with **TEST124** selected. Press **Play** to follow the flight. In **Events**, expand **Recorded samples** to see the priority indication change. In **Export**, leave the prefilled times in place and choose **Download flight ZIP**. Open `report.html` from the extracted ZIP to see the offline report.

Stop the demo with **Ctrl+C**. It uses a temporary folder and listens on this computer only. The Overview map is a placeholder for tar1090. Receiver links and external provider pages point to separate services.

## What is included

| Pages | What you can do |
| --- | --- |
| Overview, Trends, Cooling | Inspect message rates, signal quality, CPU load, temperature and fan readings. |
| Playback, Events | Follow archived tracks, inspect available radio frames and open an event in Playback. |
| Coverage, System, Links | Compare directional range and check receiver and feeder status. |
| Export | Save flight tracks, radio frames, observations, an offline report or dashboard history. |

## Raspberry Pi status

This release contains application source, a staging tool and example service definitions. **There is no flashable SD card image or live installer yet.** Keep existing receivers on their current installations. A clean Pi build, first-boot configuration, live radio and feeder tests, hardware controls and upgrades still need verification.

Real station builds display the configured position. Keep settings, recordings and generated output out of public repositories and issue reports.

[Build and test](docs/installation/README.md) · [Station settings](docs/configuration/README.md) · [Troubleshooting](docs/troubleshooting/README.md) · [Code guide](source/README.md) · [MIT license](LICENSE)
