# ADS-B Platform · Beta 4.5

Track aircraft from your own 1090 MHz receiver, replay flights and inspect the radio messages behind each track. Recordings stay on your computer. You can explore the dashboard before you connect a radio.

**[Download Beta 4.5 for Windows and Linux](https://github.com/Jordan-Becker/ADS-B_Platform/releases/download/v0.1.0-beta.4.5/ADS-B-Platform-Beta-4.5-Setup.zip)** · [Setup guide](linux/README.md) · [Release notes and checksums](https://github.com/Jordan-Becker/ADS-B_Platform/releases/tag/v0.1.0-beta.4.5)

## Get started

Extract the whole ZIP to a local folder. Open the folder containing both setup files.

| System | Start setup | Explore without a radio |
| --- | --- | --- |
| Windows 11 with WSL 2 | Double-click **Setup-Windows.cmd**. Choose Ubuntu or Debian. The wizard can help install Ubuntu. | Choose **3** after selecting your Linux installation. |
| 64-bit Linux, including Raspberry Pi OS | Run `sh Setup-Linux.sh` in a terminal as your regular user. | Choose **6** in the main menu. |

Enter your station details, check the time zone and review the feeder choices. For a first look without a radio, skip the decoder, enter `0` for no feeders and confirm with **1**. Keep the window open. **Waiting for receiver** lets you browse all 12 tabs with no simulated traffic.

For live traffic, connect an RTL-SDR and a 1090 MHz antenna or use an existing local readsb receiver. [Check USB access](linux/README.md#windows-usb) and [choose when to start recording](linux/README.md#running-the-receiver). One receiver can [feed multiple networks](docs/feeding.md). External networks need separate clients and accounts.

**Upgrading from Beta 4.3?** Stop the receiver first. Use the new setup ZIP under the same Linux account and WSL distribution. [How to upgrade or roll back](docs/updater.md)

[![Flight playback showing GTI2567 selected on the map alongside the aircraft list](https://raw.githubusercontent.com/Jordan-Becker/ADS-B_Platform/v0.1.0-beta.4.5/docs/screenshots/playback.png)](https://github.com/Jordan-Becker/ADS-B_Platform/blob/v0.1.0-beta.4.5/docs/screenshots/README.md)

*My development receiver heard 151 aircraft in this recording. The circle marks GTI2567.* [See all six dashboard screenshots](https://github.com/Jordan-Becker/ADS-B_Platform/blob/v0.1.0-beta.4.5/docs/screenshots/README.md)

## What’s new in 4.5

- **Overview** shows your monitored receiver’s uptime over the last hour, day and week. Gaps in monitoring show as **Unknown**.
- **Trends** charts the round trip from your receiver to the monitor. Select **Average round trip** on Overview to open it.
- **Shared** compares participating receivers on a live map. The combined view counts an aircraft once, even when several stations hear it.
- **System** checks GitHub for updates on request. You decide when to install.

### Choose what you share

[Community Sharing](linux/README.md#community-sharing) is optional. New USB setups preselect network **7**. At the final live USB prompt, **1** keeps your receiver private or removes its listing. **2** lists it and enables independent uptime monitoring through Cloudflare.

Participants can see your nickname, aircraft summaries and receiver status. The 4.5 community client keeps raw messages, signal samples, precise reception times and antenna coordinates local. The relay and monitor can see connection IPs. Aircraft tracks can suggest your coverage area.

## Raspberry Pi 3 B+ experimental image · Beta 4.3

The separate [Beta 4.3 test01 card image](https://github.com/Jordan-Becker/ADS-B_Platform/releases/tag/v0.1.0-beta.4.3) uses [different sharing settings](https://github.com/Jordan-Becker/ADS-B_Platform/blob/v0.1.0-beta.4.3/image/COMMUNITY.md). Read the [first-boot guide](https://github.com/Jordan-Becker/ADS-B_Platform/blob/v0.1.0-beta.4.3/image/README.md) and use a spare card. Flashing erases the selected card.

Physical reception and unattended startup tests are still in progress. I’m actively developing this free beta with some AI assistance. [Tell me how it went](https://github.com/Jordan-Becker/ADS-B_Platform/issues/new?template=feedback.yml). Please keep credentials, coordinates and raw logs private.

[Guides](https://github.com/Jordan-Becker/ADS-B_Platform/blob/v0.1.0-beta.4.5/docs/README.md) · [Changelog](https://github.com/Jordan-Becker/ADS-B_Platform/blob/v0.1.0-beta.4.5/CHANGELOG.md) · [Source and licenses](docs/component-licenses.md) · [Previous releases](https://github.com/Jordan-Becker/ADS-B_Platform/releases)
