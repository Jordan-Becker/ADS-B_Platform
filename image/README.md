# Raspberry Pi 3 B+ hardware test

Beta 4.3 includes an experimental 64-bit Raspberry Pi OS Lite Bookworm image for one RTL-SDR. Hardware testing is still pending. Use a **spare** microSD card and a trusted network. The dashboard, map and setup use HTTP and show the exact antenna position to local clients. Avoid port forwarding.

In **Feeder networks**, choose any combination or clear all boxes for local use. Only [Community Sharing](COMMUNITY.md) is preselected on first boot. Pick a nickname for the maintainer’s private dashboard or clear the box to decline. No aircraft data is sent before you save. No relay runs on this card.

## Try the test image

1. Open the [Beta 4.3 release](https://github.com/Jordan-Becker/ADS-B_Platform/releases/tag/v0.1.0-beta.4.3). Download the Pi 3 `.img.xz` image, `SHA256SUMS`, `First-boot.txt` and, if using Windows, `Prepare-Card.cmd`. Keep the image compressed.
2. On Windows run `certutil -hashfile ADS-B-Platform-Pi3-v0.1.0-beta.4.3-test01.img.xz SHA256` in the download folder. On Linux run `sha256sum -c --ignore-missing SHA256SUMS`. Check that the image digest matches the corresponding line in `SHA256SUMS` before flashing.
3. Follow [First-boot.txt](card/First-boot.txt). Use Raspberry Pi Imager with the compressed file and keep your working card safely aside. Choose Ethernet for this first hardware test. Use your own OS login. No login or feeder credentials are provided.
4. Confirm live traffic, replay, events and export. Reboot and check that setup stays closed, history survives, and the decoder starts without intervention. Record the board model, RTL-SDR model, power supply and pass/fail results. Keep locations, setup codes and private logs out of public issues.

The card includes readsb, a local tar1090 map, the dashboard with local aircraft reports and a local recorder. It uses standard OS clock and cooling settings. Third-party feeder services, MLAT accounts, the aircraft registry and the optional board-specific fan scripts are excluded. See [receiver notes](receiver/README.md) for decoder settings and upstream sources. Keep station files under `/etc/adsb-platform` and `/var/lib` private. Flash a spare card again to reset a test station.

## Receiver endurance test

On the Pi, run `sudo adsb-check`. Look for real reception, then let the Pi run continuously for a full day. The monitor checks local sample growth and requires direct ADS-B traffic at both ends. A gap in sampling restarts the timer. After the 24-hour milestone, reboot the Pi, wait for aircraft and run the check again. The reboot check requires reception on two different boots. These are separate milestones. Service checks alone do not confirm either. The monitor keeps a private boot marker and two flags on disk. It sends nothing.

## Optional feeder setup

First boot offers FlightAware, Flightradar24, ADS-B Exchange, AirNav RadarBox, Plane Finder, Airplanes.Live and Community Sharing in one list.

- **Networks 1–6** give you instructions and links after you save. Install and enroll each client separately, using the existing Beast stream at `127.0.0.1:30005`. Enter keys only in the provider's client. Verify uploads on the provider's dashboard.
- **Community Sharing (7)** sends your chosen username, a random label for each sender session and up to two raw messages per aircraft every 15 seconds with UTC reception times to the maintainer's private dashboard. Run `sudo adsb-sharing status` to check your choice, `sudo adsb-sharing off` to stop or `sudo adsb-sharing on` to set or change your nickname.

Run `adsb-feeders status` as a regular user to review your plan and instructions. The initial list of external provider IDs is readable by local accounts at `/etc/adsb-platform/feeder-plan.json`. It contains no keys, location or sharing permission. Run `adsb-feeders` to save a personal checklist. Editing it leaves the built-in sender and any installed clients running as configured.

## Test bundle

Keep `Receiver-source-and-notices.tar.xz` with the image. It contains the original readsb and tar1090 sources, license texts and receiver build scripts. `OS-packages.tsv` lists the installed package names, versions and matching source package versions. `Build.txt` identifies the exact project commit and upstream OS image. Review operating system and third-party source obligations before redistributing a complete card.

## Build on a disposable ARM64 Linux host

Use a fresh public repository checkout with at least 12 GB free, Git, curl, Python 3, util-linux, e2fsprogs, dosfstools, xz-utils, working loop devices and Internet access. The build uses root to mount an image file and run a chroot. Run this command at the repository root on a disposable builder only.

```sh
sudo unshare --mount --propagation private bash image/build-image.sh
```

The script checks the published [Raspberry Pi OS](https://www.raspberrypi.com/software/operating-systems/) checksum and the partition table before extending the root filesystem. The OS and receiver revisions are pinned. Apt package updates can vary over time. The build tests first-time provisioning, runs the decoder without radio hardware in a separate network namespace, checks local HTTP responses, removes test settings, checks filesystems and verifies the compressed output in `dist/`. These checks cannot establish that a specific board boots or receives traffic. No release or default branch update is performed.
