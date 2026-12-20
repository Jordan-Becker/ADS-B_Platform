# ADS-B Platform · Beta 4 for Linux and WSL 2

Try an ADS-B receiver on Linux or Windows with WSL 2. The three-minute test feeds 500 simulated aircraft through readsb. Watch the traffic, open Playback and check the recorded radio messages. You can try it without an antenna or USB radio. Test traffic stays on your computer and sharing is off.

[Public beta and downloads](https://github.com/tashkb-pixel/ADS-B_Platform/releases/tag/v0.1.0-beta.4) · [Changes](CHANGELOG.md) · [Feeding multiple networks](https://github.com/tashkb-pixel/ADS-B_Platform/blob/main/docs/feeding.md) · [License](LICENSE)

## Choose your download

| Computer | File |
| --- | --- |
| Windows with WSL 2, Intel or AMD | [ADS-B-Beta4.cmd](https://github.com/tashkb-pixel/ADS-B_Platform/releases/download/v0.1.0-beta.4/ADS-B-Beta4.cmd) |
| Native Linux, Intel or AMD 64-bit | [ADS-B-Beta4.py](https://github.com/tashkb-pixel/ADS-B_Platform/releases/download/v0.1.0-beta.4/ADS-B-Beta4.py) |
| Windows with WSL 2, ARM64 | [ADS-B-Beta4-ARM64.cmd](https://github.com/tashkb-pixel/ADS-B_Platform/releases/download/v0.1.0-beta.4/ADS-B-Beta4-ARM64.cmd) |
| Linux, ARM64 | [ADS-B-Beta4-ARM64.zip](https://github.com/tashkb-pixel/ADS-B_Platform/releases/download/v0.1.0-beta.4/ADS-B-Beta4-ARM64.zip) · Extract before running |

[Checksums](https://github.com/tashkb-pixel/ADS-B_Platform/releases/download/v0.1.0-beta.4/SHA256SUMS) · [Setup, live receivers and removal](https://github.com/tashkb-pixel/ADS-B_Platform/blob/v0.1.0-beta.4/linux/README.md) · [Separate Raspberry Pi 3 B+ image](https://github.com/tashkb-pixel/ADS-B_Platform/releases/tag/v0.1.0-beta.2)

## Run a quick test

Stop any previous test. Use a regular Linux account with Python 3.10 or newer. Save the file to Downloads.

**Windows Command Prompt** with Ubuntu on WSL 2

```cmd
"%USERPROFILE%\Downloads\ADS-B-Beta4.cmd" quick Ubuntu
```

Use `Debian` in place of `Ubuntu` for Debian. Use the ARM64 filename on Windows on ARM. To check both installed distributions in sequence, replace `quick Ubuntu` with `compare Ubuntu Debian`.

**Linux** from the download or extracted folder

```sh
python3 ADS-B-Beta4.py quick
```

Open the dashboard address printed in the terminal. Wait for **PASS**, save your report and choose **Stop test**. The collector restarts once on purpose. Use `soak` instead of `quick` for a one-hour run.

## Where testing stands

The release candidate passed 30-minute trials in Ubuntu 26.04 and Debian 13 on WSL 2 with 500 simulated aircraft and zero reported drops in both passing trials. Debian passed on retry after an earlier event-monitor warning. The cause of that warning remains open.

**Hardware testing is still needed.** The bundled decoder supports simulated traffic. For live reception, the setup wizard can use an existing readsb installation or build a USB-capable decoder. USB reception and unattended startup after a real reboot still need testing on physical receivers.

I’m actively developing this project. Some code and documentation were generated with AI assistance. [Tell me what worked or report a problem](https://github.com/tashkb-pixel/ADS-B_Platform/issues) with your distribution, CPU architecture, test mode and any error message. Remove private station details before posting.
