# ADS-B Platform

Track aircraft, replay flights and inspect the original 1090 MHz messages. One RTL-SDR can [feed multiple networks](docs/feeding.md) while the dashboard records flights locally.

## Install Beta 4.3

| Your setup | Download | First step |
| --- | --- | --- |
| Windows 11 with WSL 2 | [Windows and Linux setup ZIP](https://github.com/Jordan-Becker/ADS-B_Platform/releases/download/v0.1.0-beta.4.3/ADS-B-Platform-Beta-4.3-Setup.zip) | Extract all files and double-click **Setup-Windows.cmd**. |
| 64-bit Linux, including an existing Pi OS installation | [Windows and Linux setup ZIP](https://github.com/Jordan-Becker/ADS-B_Platform/releases/download/v0.1.0-beta.4.3/ADS-B-Platform-Beta-4.3-Setup.zip) | Extract all files and run **Setup-Linux.sh** in a terminal as a regular user. |
| Raspberry Pi 3 B+ with a spare card | [Experimental Pi image](https://github.com/Jordan-Becker/ADS-B_Platform/releases/download/v0.1.0-beta.4.3/ADS-B-Platform-Pi3-v0.1.0-beta.4.3-test01.img.xz) | Read the [first boot guide](image/README.md) before flashing. Writing the image erases the selected card. |

[Setup guide](linux/README.md) · [Release notes and checksums](https://github.com/Jordan-Becker/ADS-B_Platform/releases/tag/v0.1.0-beta.4.3) · [Screenshots](docs/screenshots/README.md) · [Give feedback](https://github.com/Jordan-Becker/ADS-B_Platform/issues/new?template=feedback.yml)

**Hardware testing is still in progress.** Use a spare card for the Pi image. For live traffic, connect an RTL-SDR and 1090 MHz antenna or use an existing local readsb receiver.

### Your first flight

1. On Windows, choose an Ubuntu or Debian installation in WSL 2. If needed, the wizard can help install Ubuntu. Review [USB access](linux/README.md#windows-usb) before approving changes.
2. Select your receiver. **No stick yet?** Choose **3** on Windows or **6** on Linux to explore the dashboard. Skip decoder setup when prompted. The dashboard shows **Waiting for receiver** with no simulated flights.
3. Enter your antenna details and confirm the [time zone](linux/README.md#station-time-zone). Review the feeder choices below.
4. On supported Linux boards, **4** starts the receiver now and at boot. This can run user services before login and after logout. WSL defaults to **1** and needs the window left open. [Startup options](linux/README.md#running-the-receiver)
5. Review and confirm. Open the dashboard address shown by setup. For a live USB receiver, look for **Direct ADS-B confirmed**. To switch from waiting to live, stop the dashboard and reopen setup.

### Choose feeder networks

Select FlightAware, Flightradar24, ADS-B Exchange, AirNav RadarBox, Plane Finder, Airplanes.Live or Community Sharing. You can feed several at once. The first six require separate accounts and clients. [Connect and check feeders](docs/feeding.md)

**Community Sharing is optional and preselected on new USB and Pi setups.** In the terminal, enter the full list you want, such as `1,2` for FlightAware and Flightradar24 or `0` for none. On the Pi first-boot page, clear the Community Sharing checkbox to decline.

If you keep **7**, choose a **Community username**. Use a nickname, such as `Skywatch_7`. The project maintainer sees it alongside your aircraft reports on a private dashboard. The name stays the same across restarts. A temporary session label separates receivers that use the same name.

- [Linux and WSL](linux/README.md#community-sharing) send direct USB aircraft messages, UTC reception times and signal levels. Waiting and practice modes send nothing.
- [Pi 3 B+ image](image/COMMUNITY.md) sends sampled messages with UTC reception times.

The sender leaves out your station coordinates and computer login. The relay sees the connection IP, and aircraft tracks can suggest the area your antenna covers. Keep the dashboard on a trusted network.

## Explore the dashboard

[![Flight playback on the development receiver](docs/screenshots/playback.png)](docs/screenshots/README.md)

*The development receiver heard 151 aircraft in this recording. The circle marks GTI2567.* [See six dashboard screenshots](docs/screenshots/README.md)

- **Spotting** includes a watchlist and 42 aircraft cards. Type identification depends on available aircraft metadata.
- **Records** lets you search and page through every indexed aircraft and airline, review daily traffic and inspect unusual readings.
- **Playback** shows flight trails, recorded messages and exports. **Shared** opens local radio recordings.
- **Coverage, Trends and System** show altitude coverage, gain comparisons and feeder reliability.

I’m actively developing ADS-B Platform. Some code and documentation were generated with AI assistance. Try it, modify it or [tell me how it went](https://github.com/Jordan-Becker/ADS-B_Platform/issues/new?template=feedback.yml). Boot results, board models and receiver details are especially helpful. Keep credentials, locations and raw logs private.

[Guides](docs/README.md) · [Changes](CHANGELOG.md) · [Source and licenses](docs/component-licenses.md) · [Previous releases](https://github.com/Jordan-Becker/ADS-B_Platform/releases)
