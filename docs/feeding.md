# Feed multiple networks from one receiver

Beta 4.5 for Linux and WSL 2 puts all seven choices on one screen. Community Sharing is built in. The other six services need their own clients and accounts. Enter each key in its provider’s software.

## Choose networks

**Linux and WSL.** The [setup wizard](../linux/README.md) asks which networks to use. On a new USB setup, only **7** is checked. Press Enter to keep the checked choices, or type the full list you want. Review your selection. Choose **1** to keep your receiver private or **2** to list a live USB receiver with other participants.

| Input | Selection |
| --- | --- |
| `1,2,7` | FlightAware, Flightradar24 and Community Sharing |
| `1,2` | FlightAware and Flightradar24 |
| `3,4,5,6` | ADS-B Exchange, AirNav RadarBox, Plane Finder and Airplanes.Live |
| `7` | Community Sharing alone |
| `0` | No feeders selected |

**Community username.** If you select **7**, choose a nickname with 3–24 letters A–Z or a–z, digits, underscores or hyphens. Start with a letter or digit. Choose a nickname you are comfortable showing other participants. Names are unverified. Your nickname can link observations across restarts.

**Listing is optional.** See [what other receivers see](../linux/README.md#community-sharing). The check mark for 7 alone leaves listing off. The Linux client only shares live USB summaries after you confirm listing. Waiting saves a preference for future USB setup. Existing readsb, practice and timed tests do not upload. Review consent after upgrading from Beta 4.3.

**Pi 3 B+ test image (Beta 4.3 test01).** Check the same networks on the [first-boot page](https://github.com/Jordan-Becker/ADS-B_Platform/blob/v0.1.0-beta.4.3/image/README.md). This image uses [sampled Community Sharing](https://github.com/Jordan-Becker/ADS-B_Platform/blob/v0.1.0-beta.4.3/image/COMMUNITY.md). Uncheck its box before saving to decline. Later, run `adsb-feeders` as your regular user for client guides. Use `sudo adsb-sharing off` or `sudo adsb-sharing on` to change the Pi system sender.

## Connect and verify

One decoder reads the 1090 MHz radio. Keep external clients in the same Linux system. Use **Beast TCP at 127.0.0.1 on port 30005**. Leave the router alone.

Selecting any external client opens that local port at the next Linux USB start. **Any installed local client can use it**, including clients that already upload automatically. Community Sharing alone uses a dynamic USB port. Existing readsb and the Pi image keep their configured ports.

To edit the list later, stop the Linux receiver. Use **5** in the Linux setup menu (on Windows open **4 · More options** first), or run these commands in Linux.

```sh
app="$HOME/.local/share/adsb-platform-beta4/current/linux/adsb-beta4"
"$app" feeders
```

In the Linux editor, confirm the complete list with `SAVE` for private use or `JOIN` to list a selected Community receiver. Press Enter to cancel. Start the receiver and open **Receiver checks** to see the selected networks. Use `"$app" feeders status` in the same Linux shell, or `adsb-feeders status` on the Pi image. Confirm receipt with each network separately.

## Add one client at a time

Use the official guides below. Check package support for your CPU and operating system. Keep the existing decoder and select a network input. Skip any second decoder, SD card imaging or direct USB setup. If a client cannot find the local decoder, check its input settings before proceeding.

| Network | Client setup | Verify delivery |
| --- | --- | --- |
| [FlightAware](https://www.flightaware.com/adsb/piaware/install) | Install PiAware. Select [receiver type other](https://github.com/flightaware/piaware/blob/master/package/piaware.tcl), host `127.0.0.1`, port `30005`. | Check `piaware-status` and your station page. |
| [Flightradar24](https://www.flightradar24.com/share-your-data) | Use `beast-tcp` and `127.0.0.1:30005`. When sharing with other networks, set both `mlat` and `mlat-without-gps` to `no` in FR24. | Check `fr24feed-status` and your account. |
| [ADS-B Exchange](https://adsbexchange.com/already-feeding/) | Choose the existing receiver guide. Check that it detects readsb on port 30005. | Open [My IP](https://www.adsbexchange.com/myip/) from your receiver network. |
| [AirNav RadarBox](https://www.airnavradar.com/sharing-data/guide) | Use RBFeeder network mode, Beast input, host `127.0.0.1`, port `30005`. | Check Stations in your AirNav account. |
| [Plane Finder](https://planefinder.net/coverage/client) | Select Beast, Network, IP `127.0.0.1`, port `30005`. | Check the Plane Finder dashboard. |
| [Airplanes.Live](https://airplanes.live/how-to-feed/) | Choose existing hardware. Confirm Beast input on `127.0.0.1:30005`. | Check MyFeed. |

Providers may ask for precise antenna coordinates or send station health information. Review their terms, privacy and multilateration settings. Enter credentials only in the provider's own tools. Keep keys and local configuration files private.

## Check or remove a plan

- **Beast ADS-B frame observed** means the local port delivered a complete DF17 or DF18 frame during a short sample. If quiet, try again with aircraft in range.
- **Unavailable** means the guide could not read that port. Check the decoder, the saved selection and the last startup message. A port conflict stops a new live USB session to protect your existing decoder.
- **Active** means systemd reports a local client running. **Missing** means a particular service name was absent. Alternative names appear separately. **Unknown** means the check was inconclusive. Verify delivery on each network's site.
- To clear selections, stop live USB mode and run `"$app" feeders off` or use `adsb-feeders off` on the Pi. Confirm with `CLEAR`. Linux USB mode returns to a dynamic port on restart. On Linux this also turns off Community Sharing. On the Pi image use `sudo adsb-sharing off` separately. Disable any unwanted external clients in their own software.

External network IDs are stored locally in `feeder-plan.json`. The app keeps Community Sharing permission separately so copying a feeder list cannot start an upload.
