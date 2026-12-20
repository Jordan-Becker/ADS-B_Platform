# Changelog

## v0.1.0-beta.4 · Public Linux and WSL beta

- Packages pair the tested receiver with the corrected Windows launcher for named WSL distributions.
- The receiver, dashboard and downloaded reports identify this build as Beta 4.
- [Downloads and field testing](docs/beta4.md) include x86-64 and ARM64. Use the separate Beta 2 image for a Pi 3 B+.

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

See the [beta notes](docs/beta-1.md) for testing instructions and limitations.
