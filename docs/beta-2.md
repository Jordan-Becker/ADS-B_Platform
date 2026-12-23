**[Download the Pi 3 B+ image · 521 MiB](https://github.com/Jordan-Becker/ADS-B_Platform/releases/download/v0.1.0-beta.2/ADS-B-Platform-Pi3-test02.img.xz)** · [First-boot guide](https://github.com/Jordan-Becker/ADS-B_Platform/blob/v0.1.0-beta.2/docs/first-boot.md) · [SHA-256](https://github.com/Jordan-Becker/ADS-B_Platform/releases/download/v0.1.0-beta.2/ADS-B-Platform-Pi3-test02.img.xz.sha256)

> [!WARNING]
> This is an experimental image. I haven’t tested it on a physical Pi or with a live radio yet. Flash a **spare** 16 GB or larger microSD card. Keep your working receiver card safe.

This is the first image available through Releases. It includes 64-bit Raspberry Pi OS Lite, readsb, tar1090 and the nine-page dashboard. You can record aircraft, revisit an event in Playback, compare coverage and export a flight with its radio messages.

## Try it

1. Use **Raspberry Pi Imager → Use custom** and select the compressed `.img.xz` file. The other archives are for developers.
2. Use a Pi 3 B+, Ethernet, an RTL-SDR and a 1090 MHz antenna. Follow the guide for OS login and the one-time station code. Windows users can optionally download [Prepare-Card.cmd](https://github.com/Jordan-Becker/ADS-B_Platform/releases/download/v0.1.0-beta.2/Prepare-Card.cmd) to create that code before boot.
3. Set up the antenna at `http://raspberrypi.local:8080/`. Then open `http://raspberrypi.local/dashboard/` on the same network. Keep it private. The dashboard shows the precise station location over HTTP.

No feeder accounts or third-party feeder clients are bundled. The local map omits the aircraft registry. The [desktop demo](https://github.com/Jordan-Becker/ADS-B_Platform/blob/v0.1.0-beta.2/docs/demo.md) works without radio hardware.

## Help test the image

[Automated checks](https://github.com/Jordan-Becker/ADS-B_Platform/actions/runs/49941286112) covered first-time setup, the decoder with simulated input, eight live JSON endpoints, filesystems and image integrity. Hardware startup, reception, the Windows helper and persistence after a reboot still need real-world testing.

I’m actively developing this project. Some code and documentation were generated with AI. Feel free to experiment and [share your results or ideas](https://github.com/Jordan-Becker/ADS-B_Platform/issues/new?template=feedback.yml). Please leave out location data, login details and station identifiers.

[Source code and license information](https://github.com/Jordan-Becker/ADS-B_Platform/blob/v0.1.0-beta.2/docs/sources.md)
