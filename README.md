# ADS-B Platform

Track aircraft, replay a flight and inspect the 1090 MHz radio messages behind it. One receiver can [feed multiple ADS-B aggregators at the same time](docs/feeding.md) while you record flights locally.

## Install Beta 4.2 for Windows or Linux

**[Download Beta 4.2 setup ZIP](https://github.com/Jordan-Becker/ADS-B_Platform/archive/b66f3983b6b7168802e8276edd83e1ad6d408686.zip)** · [Setup guide](https://github.com/Jordan-Becker/ADS-B_Platform/blob/b66f3983b6b7168802e8276edd83e1ad6d408686/linux/README.md) · [Build checks](https://github.com/Jordan-Becker/ADS-B_Platform/actions/runs/50693795580)

**Preview** · Physical RTL-SDR testing is still pending. For live aircraft, use one supported USB RTL-SDR and a 1090 MHz antenna or an existing local readsb receiver.

1. Extract the whole ZIP and open the folder inside. On Windows, double-click **Setup-Windows.cmd** and choose a WSL 2 installation. On Linux, choose **Run in Terminal** for **Setup-Linux.sh**.
2. **No radio yet?** Choose **3** on Windows or **6** on Linux. Press Enter to skip the decoder. For live reception, choose **USB RTL-SDR** or **local readsb**. Review [Windows USB access](https://github.com/Jordan-Becker/ADS-B_Platform/blob/b66f3983b6b7168802e8276edd83e1ad6d408686/linux/README.md#windows-usb) before approving usbipd-win.
3. Enter your antenna details and confirm the suggested [station time zone](https://github.com/Jordan-Becker/ADS-B_Platform/blob/b66f3983b6b7168802e8276edd83e1ad6d408686/linux/README.md#station-time-zone). Pick **1–6** for Eastern, Central, Mountain, Pacific, Alaska or Hawaii. Choose **7 Other** for more locations. Ubuntu and Debian can repair missing time-zone data with your approval.
4. Review sharing. For a live receiver, press **Enter** at the [startup prompt](https://github.com/Jordan-Becker/ADS-B_Platform/blob/b66f3983b6b7168802e8276edd83e1ad6d408686/linux/README.md#running-the-receiver) to accept the default or type another choice.
   - **Linux boards** default to **4 · Start now and at Linux boot** when supported. This allows all services on the account to run before login and after logout.
   - **Windows with WSL** and systems without boot support default to **1 · Start now in this window**. Keep the window open.
5. Press **1** at the final review to apply your settings. For live USB, look for **Direct ADS-B confirmed**. Without a radio, keep setup open to browse **Waiting for receiver** with no simulated aircraft. Choose **Stop dashboard** before reopening setup to connect a radio.

**Community sharing** defaults to **1 Yes** on new USB stations. Choose **2 No** to keep messages local. During live USB reception, sharing sends valid direct aircraft messages, UTC times and signal levels to the project relay. Receiver coordinates stay on your computer. The relay can see your IP address. If the new relay is unavailable, local reception continues. [Privacy and upload volume](https://github.com/Jordan-Becker/ADS-B_Platform/blob/b66f3983b6b7168802e8276edd83e1ad6d408686/linux/README.md#community-sharing)

<details>
<summary>Earlier Beta 4.1 downloads and optional simulated test</summary>

[**Download Beta 4.1**](https://github.com/Jordan-Becker/ADS-B_Platform/releases/tag/v0.1.0-beta.4.1) · [Setup and upgrades](https://github.com/Jordan-Becker/ADS-B_Platform/blob/v0.1.0-beta.4.1/linux/README.md) · [Dashboard source](https://github.com/Jordan-Becker/ADS-B_Platform/tree/v0.1.0-beta.4.1) · [Licenses](https://github.com/Jordan-Becker/ADS-B_Platform/blob/v0.1.0-beta.4.1/docs/component-licenses.md)

Run a three-minute test with 500 simulated aircraft. You can use a regular Linux account or WSL 2 without a radio or antenna. The test runs locally with sharing off.

**Windows Command Prompt** — Save [ADS-B-Beta4-1.cmd](https://github.com/Jordan-Becker/ADS-B_Platform/releases/download/v0.1.0-beta.4.1/ADS-B-Beta4-1.cmd) to Downloads. For Windows on ARM, use [ADS-B-Beta4-1-ARM64.cmd](https://github.com/Jordan-Becker/ADS-B_Platform/releases/download/v0.1.0-beta.4.1/ADS-B-Beta4-1-ARM64.cmd) and change the filename below.

```cmd
"%USERPROFILE%\Downloads\ADS-B-Beta4-1.cmd" quick Ubuntu
```

**Linux** — Run `python3 ADS-B-Beta4-1.py quick` from the download folder. Extract the ZIP first on ARM64.

Open the dashboard address printed in the terminal. After about a minute, look for the first recorded flights in Playback. Wait for **PASS** before stopping the test.

</details>

### Explore the dashboard

- **Spotting** tracks a watchlist and 42 aircraft types. Try the collection with fictional test aircraft.
- **Playback** shows the full recorded trail and highlights your selection in violet. **Shared** opens radio recordings from another receiver on your computer.
- **Coverage** maps reception by altitude. **Trends** compares tuner gains, and **System** tracks feeder reliability.
- **Records** shows traffic peaks, daily reports and a calendar. Review speed and altitude records against nearby observations.

Switch between light and dark at the top of the page. Test aircraft types are fictional. Shared traffic stays separate from local records. I’m looking for testers who can check live USB reception and automatic startup after a reboot.

## Raspberry Pi disk image

**[Download the Pi 3 B+ image](https://github.com/Jordan-Becker/ADS-B_Platform/releases/download/v0.1.0-beta.2/ADS-B-Platform-Pi3-test02.img.xz)** · [First boot](docs/first-boot.md) · [Try the demo](docs/demo.md) · [Screenshots](docs/screenshots/README.md) · [Give feedback](https://github.com/Jordan-Becker/ADS-B_Platform/issues/new?template=feedback.yml)

> [!IMPORTANT]
> **Experimental Pi image · Beta 2.** The image passed automated checks. I haven’t booted it on a physical Pi or tested it with a live radio yet. Use a **spare** microSD card and keep your working card safe.

[![Playback timeline, regional aircraft map and searchable aircraft list](docs/screenshots/playback.png)](docs/screenshots/README.md)

*The earlier dashboard on my development receiver. It heard 151 aircraft in this frame. The circle marks flight GTI2567.* [See all six screenshots](docs/screenshots/README.md)

### Get started with the Pi

**With a receiver** — Start with a Pi 3 B+, a 1090 MHz antenna, an RTL-SDR, Ethernet and a spare card of 16 GB or more. Follow the [setup guide](docs/first-boot.md) to flash the image and enter your antenna location. Keep it on a trusted network. Anyone who can open the dashboard can see that location.

**Without a receiver** — [Run the sample flight](docs/demo.md) on Windows, macOS or Linux. The demo includes ten minutes of simulated traffic. All you need is Python 3.11 or newer and a browser.

### Pi dashboard features

- **Watch live traffic.** See nearby aircraft on a tar1090 map and check how many messages your receiver is decoding.
- **Review a flight.** Open an event in Playback and inspect samples from before and after the trigger.
- **Compare coverage.** See which directions reach farthest and how today compares with your station’s history.
- **Check the Pi.** Follow signal quality, message rate, CPU temperature and storage use over time.
- **Export a flight.** Save a track, recorded radio messages and a standalone HTML report.

## Feed multiple networks

You can send the same local reception to FlightAware, Flightradar24 and other networks at once. The dashboard has feeder diagnostics for those two plus ADS-B Exchange, AirNav RadarBox, Plane Finder and Airplanes.Live.

Beta 2 includes readsb and tar1090. **Sharing is optional and off by default.** Install and configure a separate feeder client for each network you choose. Each client reads the same local Beast TCP output. [See the connection settings and checks](docs/feeding.md).

## Help shape the next version

I’m actively working on this project. Some of the code and documentation were generated with AI. You’re welcome to try it, change it, submit a pull request or [tell me what worked and what didn’t](https://github.com/Jordan-Becker/ADS-B_Platform/issues/new?template=feedback.yml). A quick report that your board booted and picked up aircraft is useful too.

[Release notes and checksums](https://github.com/Jordan-Becker/ADS-B_Platform/releases/tag/v0.1.0-beta.2) · [Troubleshooting](docs/troubleshooting/README.md) · [Source and licenses](docs/sources.md)
