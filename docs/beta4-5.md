**[Download Beta 4.5 for Windows and Linux](https://github.com/Jordan-Becker/ADS-B_Platform/releases/download/v0.1.0-beta.4.5/ADS-B-Platform-Beta-4.5-Setup.zip)** · [Installation guide](https://github.com/Jordan-Becker/ADS-B_Platform/blob/v0.1.0-beta.4.5/linux/README.md) · [Checksums](https://github.com/Jordan-Becker/ADS-B_Platform/releases/download/v0.1.0-beta.4.5/SHA256SUMS)

Extract the entire setup ZIP. On Windows 11, double-click **Setup-Windows.cmd** and select a WSL 2 distribution. On 64-bit Linux, run `sh Setup-Linux.sh` as a regular user. To open the dashboard without a radio, choose **3** on Windows or **6** on Linux and skip the decoder.

### What changed since Beta 4.3

- Compare participating receivers and aircraft on the **Shared** map. The combined view counts overlapping aircraft once.
- See receiver uptime for one hour, 24 hours and seven days on **Overview**. Two missed check-ins start an outage. A gap in monitoring makes uptime unknown for that window.
- Select **Average round trip** on Overview to see how long the independent monitor took to respond. **Trends** keeps up to seven days of these readings locally.
- Check for updates from **System**. Review, install and roll back program updates from setup.

### Upgrading and sharing

Stop the receiver and use the new setup ZIP in the same Linux account and WSL distribution. Beta 4.3 predates the built-in updater. Station settings and recordings stay in place. [Upgrade and rollback instructions](https://github.com/Jordan-Becker/ADS-B_Platform/blob/v0.1.0-beta.4.5/docs/updater.md)

Your previous Beta 4.3 sharing choice does not list you on the community map. At the final live USB prompt, **1** keeps listing off and **2** lists your receiver and enables Cloudflare monitoring. Participants see your nickname, station status and aircraft summaries. The community client keeps raw messages, signal samples and precise reception timestamps local. [Review what is shared](https://github.com/Jordan-Becker/ADS-B_Platform/blob/v0.1.0-beta.4.5/linux/README.md#community-sharing)

### Hardware status

Live reception needs an RTL-SDR and antenna or an existing local readsb receiver. Physical reception and unattended startup tests are still in progress. The [Raspberry Pi 3 B+ test image remains at Beta 4.3 test01](https://github.com/Jordan-Becker/ADS-B_Platform/releases/tag/v0.1.0-beta.4.3). This update does not flash a card.

[Source and licenses](https://github.com/Jordan-Becker/ADS-B_Platform/blob/v0.1.0-beta.4.5/docs/component-licenses.md) · [Report feedback without private station data](https://github.com/Jordan-Becker/ADS-B_Platform/issues/new?template=feedback.yml)
