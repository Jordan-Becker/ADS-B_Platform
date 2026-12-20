# ADS-B Platform · Beta 4.2 test branch

Track aircraft, replay flights and inspect their original 1090 MHz radio messages. One RTL-SDR can supply several local feeder clients at once.

**Beta 4.2 is in testing.** The test builds below need confirmation on a real receiver. [Beta 4.1](https://github.com/Jordan-Becker/ADS-B_Platform/releases/tag/v0.1.0-beta.4.1) remains available as a separate prerelease.

## Install Beta 4.2

**[Download the Windows and Linux setup ZIP](https://github.com/Jordan-Becker/ADS-B_Platform/archive/refs/heads/beta4-linux-test.zip)** · [Setup help](linux/README.md) · [Build checks](https://github.com/Jordan-Becker/ADS-B_Platform/actions/workflows/beta4.yml)

Extract the **whole ZIP**. Inside the extracted folder, open **Setup-Windows.cmd** on Windows or run **Setup-Linux.sh** in a terminal on Linux. The setup wizard uses a real receiver. You can prepare a station before buying a radio.

### Windows

1. Double-click **Setup-Windows.cmd**. Choose your Ubuntu or Debian installation in WSL 2, or choose **N** for a separate Ubuntu 24.04 installation if offered.
2. Pick **Connect a USB RTL-SDR**, **Use readsb** in the selected Linux installation, or **Prepare a USB station** for later.
3. Follow the prompts. The wizard checks required packages and asks before making USB changes. Enter your antenna location. Check the suggested local time, or pick a [time zone by number](linux/README.md#station-time-zone). Approve a repair if Linux needs regional clock data.
4. Choose **Start now in this window** when the receiver is ready. The wizard opens the local dashboard or prints its address. Keep the window open.

For USB reception, plug in one supported RTL-SDR and a 1090 MHz antenna. The first setup needs internet and may ask for administrator approval and a Linux password. Windows USB attachment uses usbipd-win. Review the [USB sharing and network details](linux/README.md#windows-usb) before approving. Reopen setup after unplugging the stick or restarting WSL.

**No stick yet?** Preparing a station saves your settings and can build the decoder. No aircraft appear until a real source is connected. For an optional simulation, see [software tests](linux/README.md#test-on-windows).

### Linux or Raspberry Pi

On a 64-bit Ubuntu or Debian desktop, choose **Run in Terminal** for **Setup-Linux.sh**. For a headless installation, see [Linux setup](linux/README.md). A local readsb installation can keep feeding other services. See [six feeder guides](docs/feeding.md).

The [separate Pi 3 B+ test image](https://github.com/Jordan-Becker/ADS-B_Platform/actions/runs/50682743527/artifacts/17388129969) uses its own [first-boot setup](image/README.md). Use a spare card. This test artifact requires sign-in and expires in January 2027.

The Pi first-boot page preselects community sharing. Select **Keep my data local** before saving to decline. Review [what gets shared](image/COMMUNITY.md). Linux USB sharing requires an explicit choice. Sharing with this project is separate from third-party feeder accounts.

## What to check

- Open **Receiver checks** to distinguish direct reception from simulated traffic. Look for continuing local samples, a full day of operation and reception after restarting Linux.
- **Spotting** includes a watchlist and 42 aircraft cards. Real type matches need local aircraft metadata.
- **Playback and Records** show flight trails, original messages, daily reports and evidence for altitude and speed records.
- **Coverage, Trends and System** show reception by altitude, observed gain performance and feeder reliability.

I am still developing this project. Some code and documentation were generated with AI assistance. Please [report a problem or suggest a change](https://github.com/Jordan-Becker/ADS-B_Platform/issues). Include your OS, receiver model, test mode and what happened. Leave out coordinates, station codes, keys and raw messages.

[Component licenses](docs/component-licenses.md) · [Changes](CHANGELOG.md) · [MIT license](LICENSE)
