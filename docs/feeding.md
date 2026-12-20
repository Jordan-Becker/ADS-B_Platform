# Feed multiple networks from one receiver

One decoder reads the 1090 MHz radio. Each feeder client connects to the decoder over **Beast TCP at 127.0.0.1 on port 30005**. Keep the decoder and clients in the same Linux system. Leave the router alone.

The Beta 4.2 guide saves a local checklist and shows instructions for each provider. You install the clients and enroll with providers separately. The guide never requests a key, enrolls a station or starts an upload. Project sharing is independent.

## Choose networks

**Linux or WSL 2.** Use option 5 in the [receiver wizard](../linux/README.md) or run the installed program from a Linux terminal with the receiver stopped.

```sh
app="$HOME/.local/share/adsb-platform-beta4/current/linux/adsb-beta4"
"$app" feeders
```

**Beta 4.2 Pi test image.** After initial setup, run `adsb-feeders` as your regular user on the Pi. The image decoder already provides the local stream.

1. Select one or more networks by number. For example, enter `1,2,3` for FlightAware, Flightradar24 and ADS-B Exchange.
2. Review the guides. Press Enter to cancel or type `SAVE` to replace your plan.
3. On Linux, start `"$app" live` for USB or `"$app" existing` for a running local readsb. If you use automatic startup, restart that service instead. Confirm reception before adding clients.
4. With the receiver running, open another terminal. Run `~/.local/share/adsb-platform-beta4/current/linux/adsb-beta4 feeders status` on Linux or `adsb-feeders status` on the Pi.

Saving a plan on Linux gives the USB decoder a fixed local port the next time it starts. **Any local client can use this port**, including previously installed feeders that may upload automatically. The list records your choices. It cannot restrict access. Existing readsb settings stay unchanged. Practice and timed tests do not use your plan.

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
- To clear selections, stop live USB mode and run `"$app" feeders off` or use `adsb-feeders off` on the Pi. Confirm with `CLEAR`. Linux USB mode returns to a dynamic port on restart. The Pi image and existing readsb keep their configured ports. Disable any unwanted clients separately.

Only the selected network IDs and a format version are saved locally in `feeder-plan.json` under `~/.local/share/adsb-platform-beta4/` on Linux or `~/.local/share/adsb-platform-feeders/` on the Pi image.
