# ADS-B Platform · Beta 4.5 Test 4

Track aircraft and replay flights from your own 1090 MHz receiver. This is a **Linux and WSL preview**. [Beta 4.3](https://github.com/Jordan-Becker/ADS-B_Platform/releases/tag/v0.1.0-beta.4.3) remains the published version.

## Check receiver uptime

[Install the receiver](linux/README.md) and choose **Save and list** during setup to join the community monitor. Existing listed users can confirm the updated sharing terms in menu 8, option 1. The upgraded relay registers your receiver automatically. No Cloudflare account or inbound port is needed on the receiver. Registration needs an available slot and a reachable relay.

- **Overview → Receiver uptime** shows your last hour, 24 hours and 7 days. Downtime starts at the second missed check-in. A gap in monitoring makes uptime unknown for that window.
- **Trends → Average round trip** charts the time your receiver takes to get a response from Cloudflare. Select the 24-hour average on Overview to open the chart.
- **Shared** compares participating receivers. Selecting another station leaves your Overview and Trends tied to your own receiver.

[Upgrading from Test 3?](linux/README.md#dashboard-and-upgrades) Keep your existing enrollment. Cloudflare keeps your uptime history. The new local latency chart starts filling in after the update.

[Monitor setup and usage](cloudflare/README.md) is for people running their own independent monitor. The private community enrollment service runs separately at the relay.

## Try it without a radio

From a successful [test run](https://github.com/Jordan-Becker/ADS-B_Platform/actions/workflows/beta4.yml?query=branch%3Abeta4-linux-test), download the **ADS-B-Beta4-5-Test4** artifact for your processor and extract it. On a typical Windows PC use **x86-64**. In Command Prompt, open the extracted folder and run the following line for Ubuntu and Debian on WSL 2.

```cmd
ADS-B-Beta4-5-Test4.cmd both
```

For one distribution, use `ADS-B-Beta4-5-Test4.cmd preview Ubuntu` or replace Ubuntu with Debian. Native Linux users can run `python3 ADS-B-Beta4-5-Test4.py preview`. Keep the computer awake for three minutes per trial. The temporary receiver uses simulated data and a bundled decoder. It sends no radio reports and leaves the installed app alone. Each Windows trial saves a numbered JSON report beside the launcher.

## What to check

- **Shared** opens a map with three simulated receivers. Two are online. Five distinct aircraft appear because both receivers hear LAB443. Switch to an individual receiver or view the local radio messages.
- **Overview** shows simulated uptime for your receiver. Check the seven-day window for a monitoring gap. Select **Average round trip** and try all three time ranges.
- **System → Software updates** shows the test results. The rehearsal installs a local test build, rejects a damaged copy, rolls back and checks that settings and a sample recording survived.
- **Local receiver** runs 500 simulated aircraft through readsb. One collector restart is intentional. The test checks recovery and saved recordings.

## Running a receiver

See the [Linux and WSL setup guide](linux/README.md) for a persistent installation. Bring your own RTL-SDR or connect to local readsb. [Feed multiple networks](docs/feeding.md) from one decoder. Only live USB reception can join the community map, after a separate confirmation. Raw messages, signal samples and precise reception timestamps stay local in this Linux client.

[Software updates and rollback](docs/updater.md) are optional. The installed app checks published GitHub releases on request. Test branches are excluded. This build does not update the Pi image or enable remote access. Physical receiver testing is still needed.

## Explore the dashboard

[![Flight playback on the development receiver](docs/screenshots/playback.png)](docs/screenshots/README.md)

*The development receiver heard 151 aircraft in this recording. The circle marks GTI2567.* [See six dashboard screenshots](docs/screenshots/README.md)

- **Spotting** includes a watchlist and 42 aircraft cards. Type identification depends on available aircraft metadata.
- **Records** lets you search and page through every indexed aircraft and airline, review daily traffic and inspect unusual readings.
- **Playback** shows flight trails, recorded messages and exports. **Shared** opens local radio recordings.
- **Coverage, Trends and System** show altitude coverage, gain comparisons and feeder reliability.

I’m actively developing ADS-B Platform. Some code and documentation were generated with AI assistance. Try it, modify it or [tell me how it went](https://github.com/Jordan-Becker/ADS-B_Platform/issues/new?template=feedback.yml). Boot results, board models and receiver details are especially helpful. Keep credentials, locations and raw logs private.

[Guides](docs/README.md) · [Changes](CHANGELOG.md) · [Source and licenses](docs/component-licenses.md) · [Previous releases](https://github.com/Jordan-Becker/ADS-B_Platform/releases)
