# Raspberry Pi 3 B+ hardware test

This branch builds an experimental 64-bit Raspberry Pi OS Lite Bookworm card for one RTL-SDR. See [the community sharing guide](COMMUNITY.md) for the new setup choice. This Beta 3 test card includes the project relay and a choice during setup. Use a **spare** microSD card and a trusted network. The dashboard, map and setup use HTTP and show the exact antenna position to local clients. No port forwarding.

## Try the test image

1. Sign in to GitHub, open the successful [test workflow](https://github.com/Jordan-Becker/ADS-B_Platform/actions/workflows/pi3-test.yml), download the artifact and extract its ZIP. Artifacts expire after 14 days.
2. Check the compressed image against the included SHA-256 and the build log. On Windows run `certutil -hashfile ADS-B-Platform-Pi3-v0.1.0-beta.3-test01.img.xz SHA256` from the extracted folder.
3. Follow [First-boot.txt](card/First-boot.txt). Use Raspberry Pi Imager with the compressed file and keep your working card safely aside. Choose Ethernet for this first hardware test. Use your own OS login. No login or feeder credentials are provided.
4. Confirm live traffic, replay, events and export. Reboot and check that setup stays closed, history survives, and the decoder starts without intervention. Record the board model, RTL-SDR model, power supply and pass/fail results. Keep locations, setup codes and private logs out of public issues.

The card includes readsb, a local tar1090 map, the dashboard with local aircraft reports and a local recorder. It uses standard OS clock and cooling settings. Third-party feeder services, MLAT accounts, the aircraft registry and the optional board-specific fan scripts are excluded. See [receiver notes](receiver/README.md) for decoder settings and upstream sources. Runtime files under /etc/adsb-platform and /var/lib are private. Flash a spare card again to reset a test station.

## Build on a disposable ARM64 Linux host

Use a fresh public repository checkout with at least 12 GB free, Git, curl, Python 3, util-linux, e2fsprogs, dosfstools, xz-utils, working loop devices and Internet access. The build uses root to mount an image file and run a chroot. Run this command at the repository root on a disposable builder only.

```sh
sudo unshare --mount --propagation private bash image/build-image.sh
```

The script checks the published [Raspberry Pi OS](https://www.raspberrypi.com/software/operating-systems/) checksum and the partition table before extending the root filesystem. The OS and receiver revisions are pinned. Apt package updates can vary over time. The build tests first-time provisioning, runs the decoder without radio hardware in a separate network namespace, checks local HTTP responses, removes test settings, checks filesystems and verifies the compressed output in `dist/`. These checks cannot establish that a specific board boots or receives traffic. No release or default branch update is performed.
