# Changelog

## v0.1.0-beta.4.1

[Linux and WSL dashboard update](https://github.com/Jordan-Becker/ADS-B_Platform/releases/tag/v0.1.0-beta.4.1). Adds 42 aircraft cards, a watchlist, recorded trails, altitude coverage, gain and feeder comparisons, local shared recordings, daily reports and reviewed speed and altitude records. Includes light and dark themes, an offline test and a [guide to bundled software](https://github.com/Jordan-Becker/ADS-B_Platform/blob/v0.1.0-beta.4.1/docs/component-licenses.md). The Pi image remains at Beta 2.

## v0.1.0-beta.4

[Linux and WSL 2 beta](https://github.com/Jordan-Becker/ADS-B_Platform/releases/tag/v0.1.0-beta.4). Added x86-64 and ARM64 packages with a local aircraft scope, station setup and a simulated receiver test.

## v0.1.0-beta.2

First [experimental Raspberry Pi 3 B+ image](docs/first-boot.md). The image passed automated ARM64 checks and awaits its first physical hardware test.

- Set up the antenna location and time zone with a one-time code.
- Receive locally with readsb and display aircraft on a tar1090 map with offline geographic outlines.
- Record flights, events and radio messages. Optional feeder software is separate.
- [Run the sample flight](docs/demo.md) without radio hardware.

## v0.1.0-beta.1

Initial source beta with a local demo. The receiver software targets Raspberry Pi. This version preceded the Pi image.

- View a ten-minute synthetic flight in the nine-page dashboard.
- Record readsb snapshots and local Beast radio messages. Read older snapshot archives and recover interrupted recordings.
- Review aircraft priority indications and range events alongside the associated samples.
- Filter flight exports by callsign or address and inspect the resulting HTML, JSON and CSV files offline.
- Set the example location and time zone at build time. Generate a coordinate grid or supply local geography.
- Run local regression tests for the application, archive, dashboard and demo.

See the [beta notes](docs/beta-1.md) for testing instructions and limitations.
