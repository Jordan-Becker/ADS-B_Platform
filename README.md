# ADS-B Platform · Beta 4.1 for Linux and WSL 2

Use 500 simulated aircraft to try the new dashboard on Linux or Windows with WSL 2. You can run the test without an antenna, a USB radio or an account. The test stays on your computer.

[Beta 4.1 release](https://github.com/Jordan-Becker/ADS-B_Platform/releases/tag/v0.1.0-beta.4.1) · [Feeding multiple networks](https://github.com/Jordan-Becker/ADS-B_Platform/blob/main/docs/feeding.md) · [Changes](CHANGELOG.md) · [License](LICENSE)

## Download

| Computer | File |
| --- | --- |
| Windows with WSL 2, Intel or AMD | [ADS-B-Beta4-1.cmd](https://github.com/Jordan-Becker/ADS-B_Platform/releases/download/v0.1.0-beta.4.1/ADS-B-Beta4-1.cmd) |
| Linux, Intel or AMD 64-bit | [ADS-B-Beta4-1.py](https://github.com/Jordan-Becker/ADS-B_Platform/releases/download/v0.1.0-beta.4.1/ADS-B-Beta4-1.py) |
| Windows with WSL 2, ARM64 | [ADS-B-Beta4-1-ARM64.cmd](https://github.com/Jordan-Becker/ADS-B_Platform/releases/download/v0.1.0-beta.4.1/ADS-B-Beta4-1-ARM64.cmd) |
| Linux, ARM64 | [ADS-B-Beta4-1-ARM64.zip](https://github.com/Jordan-Becker/ADS-B_Platform/releases/download/v0.1.0-beta.4.1/ADS-B-Beta4-1-ARM64.zip) · Extract first |

[Checksums](https://github.com/Jordan-Becker/ADS-B_Platform/releases/download/v0.1.0-beta.4.1/SHA256SUMS) · [Setup and upgrades](https://github.com/Jordan-Becker/ADS-B_Platform/blob/v0.1.0-beta.4.1/linux/README.md) · [Licenses and source](https://github.com/Jordan-Becker/ADS-B_Platform/blob/v0.1.0-beta.4.1/docs/component-licenses.md)

Stop an earlier test before starting this one. Existing Beta 4 users can keep their settings and recordings. Live receivers with automatic startup have an extra step in the setup guide.

**Windows Command Prompt** with Ubuntu on WSL 2

```cmd
"%USERPROFILE%\Downloads\ADS-B-Beta4-1.cmd" quick Ubuntu
```

Use `Debian` instead of `Ubuntu` for Debian. Use the ARM64 command file on Windows on ARM.

**Linux** from the download or extracted folder

```sh
python3 ADS-B-Beta4-1.py quick
```

Open the dashboard URL printed in the terminal. Allow about a minute for the first recordings. The collector restarts once on purpose. Wait for **PASS** after three minutes, then select **Stop test** when finished.

## What to try

- **Spotting** has 42 aircraft cards and a watchlist. Simulated aircraft use fictional metadata. Real aircraft need type information to unlock a card.
- **Playback** uses violet aircraft and trails. Select an aircraft to inspect its recorded track. Gray icons show estimated positions.
- **Coverage** shows reception by altitude and date. Compare observed tuner gains in **Trends** and check feeder reliability in **System**.
- **Records** includes the busiest minute, hour and day, frequent aircraft and operator prefixes, a traffic calendar and daily reports. Inspect the evidence behind speed and altitude records or hide an outlier in your browser.
- **Shared** opens another receiver's radio recording locally or reads a local feed. Samples stay separate from your station records. Test sessions never upload traffic.

Switch between light and dark with the button beside the station name. Watchlists and dismissed results are saved in that browser for the same dashboard address. Simulated and live selections are separate.

I’m still developing this project. Some code and documentation were generated with AI assistance. Please [tell me what worked or report a problem](https://github.com/Jordan-Becker/ADS-B_Platform/issues). Include the test mode, operating system and hardware. Remove private details from reports and screenshots before posting.

Physical USB reception and automatic startup after a real reboot still need testing. The [Pi 3 B+ image](https://github.com/Jordan-Becker/ADS-B_Platform/releases/tag/v0.1.0-beta.2) remains a separate Beta 2 download.
