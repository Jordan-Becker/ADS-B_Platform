# Changelog

## v0.1.0-beta.4.5 · Linux and WSL 2

[Download and installation notes](docs/beta4-5.md) · [Upgrade and rollback](docs/updater.md)

- Compare participating receivers in Shared. The combined map counts matching aircraft addresses once.
- Choose whether to list a live USB receiver. Participants see aircraft summaries and station status. The community client keeps raw messages and signal readings local. Prior Beta 4.3 upload permission does not authorize a listing.
- Review uptime for the last hour, 24 hours and seven days on Overview. Independent monitoring counts downtime from the second missed check-in. Monitoring gaps leave the affected percentage unknown.
- Open Average round trip in Trends to review up to seven days of local response times.
- Check published releases on demand, validate the setup ZIP and roll back a program update while keeping station settings and recordings.
- The separate experimental Pi 3 B+ image remains at Beta 4.3 test01.

## v0.1.0-beta.4.5-test4 · Your receiver on Overview and Trends

- Show Cloudflare uptime for the last hour, 24 hours and 7 days on Overview. Display two decimal places and mark gaps as unknown.
- Open Average round trip in Trends from the 24-hour reading. Give each timed reply equal weight and leave missing intervals blank.
- Keep up to seven days of latency totals on the receiver. Reuse existing check-ins and identify the station by its listing ID, even when two participants use the same nickname.
- Try the readings in the offline preview without connecting a radio or joining the network.

## v0.1.0-beta.4.5-test3 · Adaptive Cloudflare monitoring

- Retire the standalone Ubuntu checker. Preserve existing Cloudflare history and receiver keys.
- Split one check per second across active senders. Count downtime from the second missed check and distinguish observer gaps.
- Add voluntary enrollment through the community relay and show Cloudflare history, latency and two-decimal uptime in Shared.

## v0.1.0-beta.4.5-test2 · Cloudflare monitor

- Add an independent Workers and D1 monitor, browser test, password sign-in and optional Pi sender.
- Record missing monitoring time separately from missing receiver check-ins.
- Keep the existing Ubuntu monitor and public release unchanged.

## v0.1.0-beta.4.5-test1 · Private cloud monitor

- Run a separate Ubuntu monitor over an SSH tunnel and compare receiver latency and availability over one hour, one day or one week.
- Test from a browser or use a dedicated receiver key. A separate demo never enters the live history.
- Leave existing releases, DuckDNS, the shop relay and receiver data in place.

## v0.1.0-beta.4.4-test1 · Linux and WSL

- Compare participating receivers, overlapping aircraft and live maps. Show separately when the relay could not monitor a receiver.
- Share aircraft summaries only after explicit listing consent. View raw messages and reception strength locally.
- Check GitHub releases on demand, verify the downloaded setup ZIP and roll back a program update. Keep settings and recordings in place.
- Use `preview` or `both` to rehearse receiver recovery and software updates without replacing the current installation.

## v0.1.0-beta.4.3

- Browse all indexed aircraft and airlines in Records. Filter, change page size or jump to a rank. Search aircraft cards by a recent callsign, registration or hex address.
- Choose a Community username during setup if sharing. It identifies reports on the maintainer’s dashboard. A temporary label distinguishes active sessions with the same name. Unreviewed legacy senders can continue without a username.

- Choose Community Sharing alongside six other networks during Linux, WSL or Pi first-boot setup. Community Sharing stays checked on new USB setups. Existing opt-outs stay off.
- Review the whole list before saving. The Linux receiver panel shows the selected networks, and the feeder guides explain how to set up and verify external clients.
- Selecting only Community Sharing leaves the fixed Beast port closed on the Linux USB decoder. Waiting and practice sessions never start the sender.

## Beta 4.2 · Test builds

- The receiver startup menu defaults to 4 (start at boot) on supported native Linux systems and 1 (run in this window) on WSL or when boot startup is unavailable. The wizard still asks for confirmation.
- Open the dashboard without a radio. Browse all 12 tabs with an empty map and a Waiting for receiver indicator.
- Choose one of six US time zones or Other for UTC, Arizona, Indianapolis and world cities.
- New Linux USB setups offer full direct ADS-B sharing with UTC timestamps and signal bytes. Choose No to stay local. Existing opt-outs and older sample permissions do not enable uploads. Requires a v2 relay.

- Windows and Linux setup now detects the local time zone, offers numbered world regions and cities, and checks the selected clock. Ubuntu and Debian can repair missing rules with approval.
- Added optional port-specific USB setup on Debian and Ubuntu with a removal command.
- Added [guided setup for six networks](docs/feeding.md) and a stable local input when selected.
- Added direct reception checks, 24-hour sampling and reception after a Linux reboot.
- Tested sample decoding, two simultaneous local consumers and a separate existing-receiver path using simulated signals.
- Added an experimental [Pi 3 B+ card](https://github.com/Jordan-Becker/ADS-B_Platform/blob/v0.1.0-beta.4.3/image/README.md) with source notices. Physical operation still needs testing.

## v0.1.0-beta.4.1 · Dashboard update

- Added light and dark themes, compact help, matching map markers and an airplane tab icon.
- Added aircraft discovery cards, watchlists, recorded trails, altitude coverage, gain comparisons, feeder history, daily reports and track checks for speed and altitude records.
- Added local Shared recording and feed viewing. Incoming samples and test data stay separate from live statistics.
- Included [component licenses and source locations](docs/component-licenses.md). [Download and test](https://github.com/Jordan-Becker/ADS-B_Platform/blob/v0.1.0-beta.4.5/docs/beta4-1.md).

## v0.1.0-beta.4 · Public Linux and WSL beta

- Packages pair the tested receiver with the corrected Windows launcher for named WSL distributions.
- The receiver, dashboard and downloaded reports identify this build as Beta 4.
- [Downloads and field testing](https://github.com/Jordan-Becker/ADS-B_Platform/blob/v0.1.0-beta.4.5/docs/beta4.md) include x86-64 and ARM64. Use the separate Beta 2 image for a Pi 3 B+.

## v0.1.0-beta.4-rc1 · Linux and WSL

- Choose a WSL distribution by name or compare two three-minute runs from one Windows command.
- Save separate reports by operating system and release. The comparison returns a failure if either run stops early, fails a required check or cannot save its Windows report.
- Check Python, SQLite, time zone data, decoder architecture and runtime libraries. Distinguish a systemd installation from an accessible user manager.
- Restrict automated APT setup to supported Debian and Ubuntu systems.
- Retain the Beta 4 receiver, local playback, radio archive, setup wizard and optional user service. Simulated tests keep sharing off.
- The candidate needs real hardware tests for the SDR and unattended boot. The Raspberry Pi image is a separate build.


## v0.1.0-beta.1

Initial source beta with a local demo. The receiver software targets Raspberry Pi. A bootable image and automated installation are still in development.

- View a ten-minute synthetic flight in the nine-page dashboard.
- Record readsb snapshots and local Beast radio messages. Read older snapshot archives and recover interrupted recordings.
- Review aircraft priority indications and range events alongside the associated samples.
- Filter flight exports by callsign or address and inspect the resulting HTML, JSON and CSV files offline.
- Set the example location and time zone at build time. Generate a coordinate grid or supply local geography.
- Run local regression tests for the application, archive, dashboard and demo.

See the [beta notes](https://github.com/Jordan-Becker/ADS-B_Platform/blob/v0.1.0-beta.4.5/docs/beta-1.md) for testing instructions and limitations.
