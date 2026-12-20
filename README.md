# ADS-B Platform · Beta 4.2 test branch

Track aircraft, replay flights and inspect their original 1090 MHz radio messages. One RTL-SDR can supply several local feeder clients at once.

**Beta 4.2 is in testing.** The test builds below need confirmation on a real receiver. [Beta 4.1](https://github.com/Jordan-Becker/ADS-B_Platform/releases/tag/v0.1.0-beta.4.1) remains available as a separate prerelease.

## Install Beta 4.2

**[Download the Windows and Linux setup ZIP](https://github.com/Jordan-Becker/ADS-B_Platform/archive/refs/heads/beta4-linux-test.zip)** · [Setup help](linux/README.md) · [Build checks](https://github.com/Jordan-Becker/ADS-B_Platform/actions/workflows/beta4.yml)

Extract the **whole ZIP**. Inside the extracted folder, open **Setup-Windows.cmd** on Windows or run **Setup-Linux.sh** in a terminal on Linux. The setup wizard uses a real receiver. You can prepare a station before buying a radio.

### Windows

1. Double-click **Setup-Windows.cmd**. Choose your Ubuntu or Debian installation in WSL 2, or choose **N** for a separate Ubuntu 24.04 installation if offered.
2. Pick **Connect a USB RTL-SDR**, **Use readsb** in the selected Linux installation, or **Open the dashboard without a receiver**.
3. Follow the prompts. The wizard checks required packages and asks before making USB changes. Enter your antenna location. Check the suggested local time, or pick a [time zone by number](linux/README.md#station-time-zone). Approve a repair if Linux needs regional clock data.
4. At the receiver startup prompt, press Enter for **1 · Start now in this window** on WSL. Confirm the settings and keep the window open. The wizard opens the local dashboard or prints its address.

For USB reception, plug in one supported RTL-SDR and a 1090 MHz antenna. The first setup needs internet and may ask for administrator approval and a Linux password. Windows USB attachment uses usbipd-win. Review the [USB sharing and network details](linux/README.md#windows-usb) before approving. Reopen setup after unplugging the stick or restarting WSL.

**No stick yet?** Choose **3** on Windows or **6** on Linux. Press Enter to skip the decoder. After confirmation, explore the dashboard with **Waiting for receiver** and no sample aircraft. Click **Stop dashboard** and reopen setup when you connect your radio.

**Community sharing** defaults to **1 Yes** for new USB stations. Choose **2 No** to keep messages local. Sharing sends direct aircraft messages, UTC reception times and signal levels to the project relay during live USB reception. Receiver coordinates stay local. [See privacy and upload details](linux/README.md#community-sharing).

### Linux or Raspberry Pi

On a 64-bit Ubuntu or Debian desktop, choose **Run in Terminal** for **Setup-Linux.sh**. For a headless installation, see [Linux setup](linux/README.md). A local readsb installation can keep feeding other services. See [six feeder guides](docs/feeding.md).

At the receiver startup prompt, native Linux defaults to **4 · Start now and at Linux boot** when supported. This lets all services on your Linux account run before login and after logout. Review the [startup options](linux/README.md#running-the-receiver) and press **1** at the final confirmation to apply your choice. If boot startup is unavailable, Enter selects **1 · Start now in this window**.

The [separate Pi 3 B+ test image](https://github.com/Jordan-Becker/ADS-B_Platform/actions/runs/50682743527/artifacts/17388129969) uses its own [first-boot setup](image/README.md). Use a spare card. This test artifact requires sign-in and expires in January 2027.

The Pi first-boot page preselects community sharing. Select **Keep my data local** before saving to decline. Review [what gets shared](image/COMMUNITY.md). Sharing with this project is separate from third-party feeder accounts.

## What to check

- Open **Receiver checks** to distinguish direct reception from simulated traffic. Look for continuing local samples, a full day of operation and reception after restarting Linux.
- **Spotting** includes a watchlist and 42 aircraft cards. Real type matches need local aircraft metadata.
- **Playback and Records** show flight trails, original messages, daily reports and evidence for altitude and speed records.
- **Coverage, Trends and System** show reception by altitude, observed gain performance and feeder reliability.

I am still developing this project. Some code and documentation were generated with AI assistance. Please [report a problem or suggest a change](https://github.com/Jordan-Becker/ADS-B_Platform/issues). Include your OS, receiver model, test mode and what happened. Leave out coordinates, station codes, keys and raw messages.

[Component licenses](docs/component-licenses.md) · [Changes](CHANGELOG.md) · [MIT license](LICENSE)
