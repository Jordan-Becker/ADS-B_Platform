# ADS-B Platform · Shared traffic preview

This test branch adds a first-boot sharing choice and a separate sender for the maintainer’s dashboard. **No active relay is configured in this preview.** Beta 2 stays unchanged.

[Sharing choices and privacy](image/COMMUNITY.md) · [Current project and downloads](https://github.com/tashkb-pixel/ADS-B_Platform) · [Feeding multiple networks](https://github.com/tashkb-pixel/ADS-B_Platform/blob/main/docs/feeding.md)

## What the preview tests

The setup screen preselects **Share aircraft messages**. Choose **Keep my data local** before saving if you prefer. You can turn sharing off at any time with `sudo adsb-sharing off`. Local recording and separately configured feeder networks work with either setting.

When enabled in a configured build, the sender uploads selected direct ADS-B frames and reception times every 15 seconds. It leaves out receiver coordinates and station IDs. Aircraft positions and traffic patterns can suggest a coverage area. The relay can see incoming IP addresses.

The maintainer’s private Shared tab keeps these reports separate from local traffic and marks them unverified. The public upload endpoint provides no remote map or aircraft list.
