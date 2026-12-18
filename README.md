# ADS-B Platform · Beta 3 test image

This experimental Raspberry Pi 3 B+ build adds optional aircraft sharing. **Use a spare card.** Physical receiver testing is still pending. [Beta 2 remains available](https://github.com/tashkb-pixel/ADS-B_Platform/releases).

[Download from the latest successful pi3-image-test run](https://github.com/tashkb-pixel/ADS-B_Platform/actions/workflows/pi3-test.yml?query=branch%3Api3-image-test) · [First boot](image/card/First-boot.txt) · [Sharing and privacy](image/COMMUNITY.md) · [Feeding multiple networks](https://github.com/tashkb-pixel/ADS-B_Platform/blob/main/docs/feeding.md)

Sign in to GitHub, open the run and download **ADS-B-Platform-Pi3-v0.1.0-beta.3-test01** under Artifacts. Extract the ZIP and follow the included instructions. Test artifacts expire after 14 days.

## Before saving setup

The setup screen preselects **Share aircraft messages**. Choose **Keep my data local** before saving if you prefer. You can turn sharing off at any time with `sudo adsb-sharing off`. Local recording and separately configured feeder networks work with either setting.

When enabled, the sender uploads selected direct ADS-B frames and reception times every 15 seconds to `adsbplatform.duckdns.org:48479` over HTTPS. It leaves out receiver coordinates and station IDs. Aircraft positions and traffic patterns can suggest a coverage area. The relay can see incoming IP addresses.

The maintainer’s private Shared tab keeps these reports separate from local traffic and marks them unverified. The public upload endpoint provides no remote map or aircraft list.
