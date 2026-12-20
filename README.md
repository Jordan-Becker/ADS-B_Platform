# ADS-B Platform

Track aircraft, replay a flight and inspect the 1090 MHz radio messages behind it. One receiver can [feed multiple ADS-B aggregators at the same time](docs/feeding.md) while you record flights locally.

## Try Beta 4 on Linux or Windows

[**Download Beta 4 for Linux and WSL 2**](https://github.com/tashkb-pixel/ADS-B_Platform/releases/tag/v0.1.0-beta.4) · [Setup guide](https://github.com/tashkb-pixel/ADS-B_Platform/blob/v0.1.0-beta.4/linux/README.md) · [Report a problem](https://github.com/tashkb-pixel/ADS-B_Platform/issues)

Run a three-minute test with 500 simulated aircraft. No radio or antenna is needed. The test stays on your computer. Downloads are available for x86-64 and ARM64.

**Windows with Ubuntu on WSL 2** — Save the command file to Downloads and run this in Command Prompt. For ARM64, substitute `ADS-B-Beta4-ARM64.cmd`.

```cmd
"%USERPROFILE%\Downloads\ADS-B-Beta4.cmd" quick Ubuntu
```

**Linux** — Run `python3 ADS-B-Beta4.py quick` from the download folder. Extract the ZIP first on ARM64.

Open the dashboard address printed in the terminal and look for **PASS**. I’m looking for testers who can check live USB reception and automatic startup after a reboot.

## Raspberry Pi disk image

**[Download the Pi 3 B+ image](https://github.com/tashkb-pixel/ADS-B_Platform/releases/download/v0.1.0-beta.2/ADS-B-Platform-Pi3-test02.img.xz)** · [First boot](docs/first-boot.md) · [Try the demo](docs/demo.md) · [Screenshots](docs/screenshots/README.md) · [Give feedback](https://github.com/tashkb-pixel/ADS-B_Platform/issues/new?template=feedback.yml)

> [!IMPORTANT]
> **Experimental Pi image · Beta 2.** The image passed automated checks. I haven’t booted it on a physical Pi or tested it with a live radio yet. Use a **spare** microSD card and keep your working card safe.

[![Playback timeline, regional aircraft map and searchable aircraft list](docs/screenshots/playback.png)](docs/screenshots/README.md)

*Playback on my development receiver. It heard 151 aircraft in this frame. The circle marks flight GTI2567.* [See all six screenshots](docs/screenshots/README.md)

### Get started with the Pi

**With a receiver** — Start with a Pi 3 B+, a 1090 MHz antenna, an RTL-SDR, Ethernet and a spare card of 16 GB or more. Follow the [setup guide](docs/first-boot.md) to flash the image and enter your antenna location. Keep it on a trusted network. Anyone who can open the dashboard can see that location.

**Without a receiver** — [Run the sample flight](docs/demo.md) on Windows, macOS or Linux. The demo includes ten minutes of simulated traffic. All you need is Python 3.11 or newer and a browser.

## Dashboard features

- **Watch live traffic.** See nearby aircraft on a tar1090 map and check how many messages your receiver is decoding.
- **Review a flight.** Open an event in Playback and inspect samples from before and after the trigger.
- **Compare coverage.** See which directions reach farthest and how today compares with your station’s history.
- **Check the Pi.** Follow signal quality, message rate, CPU temperature and storage use over time.
- **Export a flight.** Save a track, recorded radio messages and a standalone HTML report.

## Feed multiple networks

You can send the same local reception to FlightAware, Flightradar24 and other networks at once. The dashboard has feeder diagnostics for those two plus ADS-B Exchange, AirNav RadarBox, Plane Finder and Airplanes.Live.

Beta 2 includes readsb and tar1090. **Sharing is optional and off by default.** Install and configure a separate feeder client for each network you choose. Each client reads the same local Beast TCP output. [See the connection settings and checks](docs/feeding.md).

## Help shape the next version

I’m actively working on this project. Some of the code and documentation were generated with AI. You’re welcome to try it, change it, submit a pull request or [tell me what worked and what didn’t](https://github.com/tashkb-pixel/ADS-B_Platform/issues/new?template=feedback.yml). A quick report that your board booted and picked up aircraft is useful too.

[Release notes and checksums](https://github.com/tashkb-pixel/ADS-B_Platform/releases/tag/v0.1.0-beta.2) · [Troubleshooting](docs/troubleshooting/README.md) · [Source and licenses](docs/sources.md)
