# Feed multiple ADS-B networks from one receiver

[ADS-B Platform](../README.md) · [First boot](first-boot.md) · [Troubleshooting](troubleshooting/README.md)

One antenna and one RTL-SDR can supply several aggregators while you use the dashboard and record locally. For example, PiAware can send traffic to FlightAware while FR24feed sends the same local traffic to Flightradar24.

**Sharing is optional.** The beta 2 image runs the decoder and recorder locally. It includes no third-party feeder clients, registrations or keys. You choose which networks receive data. Installing a feeder sends your observations to that service and may require your station location.

## Connect a feeder

1. Finish [first boot](first-boot.md) and confirm that your local map shows traffic.
2. Follow your chosen network’s instructions for adding its feeder software to an **existing decoder** on the same Pi. Register the receiver if required. Keep readsb in control of the USB radio.
3. For clients that accept Beast TCP, use the settings below. Skip any option to install a second decoder or replace your card image.
4. Verify the new feed before adding the next one. Each client opens its own connection to the same output.

| Setting | Value on the Pi |
| --- | --- |
| Input | Beast TCP (network receiver) |
| Host | `127.0.0.1` |
| TCP port | `30005` |
| Combined address | `127.0.0.1:30005` |

The [beta 2 decoder](https://github.com/Jordan-Becker/ADS-B_Platform/blob/v0.1.0-beta.2/image/receiver/readsb.service) listens locally. No port forwarding is needed. Keep station keys, location settings and private logs out of GitHub issues.

## Check each feed

Open **System → Feeder diagnostics**. The dashboard looks for FlightAware, Flightradar24, ADS-B Exchange, AirNav RadarBox, Plane Finder and Airplanes.Live. The information available depends on the installed software and service names. A running service alone does not prove a network received your data.

Confirm recent reports on each network’s station page. Check that local Playback is still recording. The beta image still needs testing with physical radios and individual feeder combinations.

Sending observations to a network does not bring other receivers’ traffic into your dashboard. Keep feeds limited to data from your own receiver.
