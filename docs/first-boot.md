# Set up a Raspberry Pi receiver

**Experimental beta 2 · Pi 3 B+ · One RTL-SDR**

This is a first hardware test. The image passed automated ARM64 checks with simulated input. Physical boot, USB reception and the optional Windows helper still need testing. Keep your current card and any recordings safe. Writing an image erases the selected card.

## 1. Get the image

Download [ADS-B-Platform-Pi3-test02.img.xz](https://github.com/Jordan-Becker/ADS-B_Platform/releases/download/v0.1.0-beta.2/ADS-B-Platform-Pi3-test02.img.xz) and [Raspberry Pi Imager](https://www.raspberrypi.com/software/). The file is about 521 MiB. Leave it compressed. The source archives on the release page are for developers.

<details>
<summary>Check the download with SHA-256</summary>

In Windows Command Prompt, run

```bat
certutil -hashfile "%USERPROFILE%\Downloads\ADS-B-Platform-Pi3-test02.img.xz" SHA256
```

On Linux, run `sha256sum ADS-B-Platform-Pi3-test02.img.xz` from the download folder. On macOS, use `shasum -a 256 ADS-B-Platform-Pi3-test02.img.xz`.

The result should match the [published checksum](https://github.com/Jordan-Becker/ADS-B_Platform/releases/download/v0.1.0-beta.2/ADS-B-Platform-Pi3-test02.img.xz.sha256).

```text
b77dc86a8fc527a5597b8cd57da1b20b6f7e4057cb841d316aeaed68dd5bdf8a
```

If the value differs, stop and download the image again.

</details>

## 2. Write a spare microSD card

1. In Imager, select **Raspberry Pi 3**, then **Use custom** and the downloaded `.img.xz` file.
2. Select a **spare 16 GB or larger** microSD card. Double-check the drive before writing.
3. Create your own OS username and password if Imager offers customization. Otherwise, attach a keyboard and monitor for account setup at first boot. Enable SSH only if you need it.
4. Let Imager write and verify the card. Cancel any Windows prompt to format a partition.

## 3. Get the one-time setup code

**Windows option** — Reinsert the freshly written card in your PC before booting the Pi. Save [Prepare-Card.cmd](https://github.com/Jordan-Becker/ADS-B_Platform/releases/download/v0.1.0-beta.2/Prepare-Card.cmd) in Downloads and run this in Command Prompt.

```bat
"%USERPROFILE%\Downloads\Prepare-Card.cmd"
```

The helper looks for a single matching boot partition and creates `adsb-code.txt`. Save the 16-character code privately, then safely eject the card. If the file already exists, use the code inside it.

**Console option** — Skip the Windows helper. Get the code from the Pi screen after startup, or sign in locally and run `sudo cat /var/lib/adsb-setup/code` before completing web setup.

## 4. Start the receiver

With power disconnected, insert the card. Attach a 1090 MHz antenna to the RTL-SDR, plug the radio into USB and connect Ethernet. Power on the Pi. Allow a few minutes for startup and a possible restart.

On the same trusted network, open **[raspberrypi.local:8080](http://raspberrypi.local:8080/)**. If you changed the hostname, use that name. If the name doesn't resolve, use the Pi's local IPv4 address followed by `:8080`.

Enter the one-time code and antenna details.

| Field | What to enter |
| --- | --- |
| Latitude and longitude | Decimal degrees. Use negative values for south and west. |
| Antenna elevation | Ground elevation above sea level plus antenna height, in feet. |
| Antenna height | Distance above ground, in feet. |
| Time zone | The time zone at the antenna. Check the browser’s suggestion. |

Save once. The setup page closes when the station is configured. Setup and the dashboard use HTTP. Anyone who can reach the dashboard can see the station position. Keep it on a trusted local network and avoid port forwarding.

## 5. Check your first flight

Allow two minutes, then open the [dashboard](http://raspberrypi.local/dashboard/) or [live map](http://raspberrypi.local/tar1090/). Use the same hostname or address as before, without port 8080.

Look for fresh readings in Overview. Once the radio receives position reports, check for aircraft on the map. Give the recorder a few minutes, then open Playback. On the Pi, run this read-only check.

```sh
sudo /usr/local/sbin/adsb-check
```

Look for **ADS-B Platform checks passed**. A pass checks the services and data feeds. Actual reception still needs an aircraft signal. After a normal restart, check that the dashboard returns and recorded flights are still available.

[Get help](troubleshooting/README.md) · [Report your results](https://github.com/Jordan-Becker/ADS-B_Platform/issues/new?template=feedback.yml) · [Back to the project](../README.md)
