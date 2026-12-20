# Raspberry Pi 3 B+ hardware test

This branch builds an experimental 64-bit Raspberry Pi OS Lite Bookworm card for one RTL-SDR. See [the community sharing guide](COMMUNITY.md) for the new setup choice. The Pi setup preselects sharing. Choose **Keep my data local** before saving to decline. No data is sent before setup. No relay runs on this card. Use a **spare** microSD card and a trusted network. The dashboard, map and setup use HTTP and show the exact antenna position to local clients. No port forwarding.

## Try the test image

1. Sign in to GitHub, open the successful [test workflow](https://github.com/Jordan-Becker/ADS-B_Platform/actions/workflows/pi3-test.yml), download the artifact and extract its ZIP. Artifacts expire after 14 days.
2. Check the compressed image against the included SHA-256 and the build log. On Windows run `certutil -hashfile ADS-B-Platform-Pi3-v0.1.0-beta.4.2-test01.img.xz SHA256` from the extracted folder.
3. Follow [First-boot.txt](card/First-boot.txt). Use Raspberry Pi Imager with the compressed file and keep your working card safely aside. Choose Ethernet for this first hardware test. Use your own OS login. No login or feeder credentials are provided.
4. Confirm live traffic, replay, events and export. Reboot and check that setup stays closed, history survives, and the decoder starts without intervention. Record the board model, RTL-SDR model, power supply and pass/fail results. Keep locations, setup codes and private logs out of public issues.

The card includes readsb, a local tar1090 map, the dashboard with local aircraft reports and a local recorder. It uses standard OS clock and cooling settings. Third-party feeder services, MLAT accounts, the aircraft registry and the optional board-specific fan scripts are excluded. See [receiver notes](receiver/README.md) for decoder settings and upstream sources. Runtime files under /etc/adsb-platform and /var/lib are private. Flash a spare card again to reset a test station.

## Receiver endurance test

On the Pi, run `sudo adsb-check`. Look for real reception, then let the Pi run continuously for a full day. The monitor checks local sample growth and requires direct ADS-B traffic at both ends. A gap in sampling restarts the timer. After the 24-hour milestone, reboot the Pi, wait for aircraft and run the check again. The reboot check requires reception on two different boots. These are separate milestones. Service checks alone do not confirm either. The monitor keeps a private boot marker and two flags on disk. It sends nothing.

## Optional feeder setup

After local reception is working, run `adsb-feeders` as a regular user to select providers and see setup instructions. Install and enroll clients with each provider separately. Use the receiver's existing Beast stream at `127.0.0.1:30005`. Check `adsb-feeders status` and the provider's own dashboard.

## Test bundle

Keep `Receiver-source-and-notices.tar.xz` with the image. It contains the original readsb and tar1090 sources, license texts and receiver build scripts. `OS-packages.tsv` lists the installed package names, versions and matching source package versions. `Build.txt` identifies the exact project commit and upstream OS image. Verify the bundle in an extracted directory on Linux with `sha256sum -c SHA256SUMS`. Review operating system and third-party source obligations before redistributing a complete card.

## Build on a disposable ARM64 Linux host

Use a fresh public repository checkout with at least 12 GB free, Git, curl, Python 3, util-linux, e2fsprogs, dosfstools, xz-utils, working loop devices and Internet access. The build uses root to mount an image file and run a chroot. Run this command at the repository root on a disposable builder only.

```sh
sudo unshare --mount --propagation private bash image/build-image.sh
```

The script checks the published [Raspberry Pi OS](https://www.raspberrypi.com/software/operating-systems/) checksum and the partition table before extending the root filesystem. The OS and receiver revisions are pinned. Apt package updates can vary over time. The build tests first-time provisioning, runs the decoder without radio hardware in a separate network namespace, checks local HTTP responses, removes test settings, checks filesystems and verifies the compressed output in `dist/`. These checks cannot establish that a specific board boots or receives traffic. No release or default branch update is performed.
