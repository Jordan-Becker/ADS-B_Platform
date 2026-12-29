# What comes with each download

The [MIT license](../LICENSE) covers original ADS-B Platform code. The programs and datasets below have separate terms. A URL such as `/tar1090/` can point to different software on different installations.

## Beta 4.5 for Linux and WSL 2

The live view is [the local aircraft scope](../linux/map.html). Playback draws [the project's own symbols](../source/playback/web/plane-icons.js). Both run without the tar1090 application. The Linux packages do not distribute tar1090 or a real aircraft registry. Demo aircraft types and registrations are synthetic.

The public setup ZIP builds a USB-capable decoder from source on request. The separate offline developer build includes **readsb** as a separate executable for simulated traffic. This version is GPL-3.0-or-later. Under `~/.local/share/adsb-platform-beta4/current/linux/offline/` the installer keeps the executable, `LICENSE`, `COPYING`, `BUILD.txt` and `source.tar.gz`. The archive contains the matching source and `rebuild.sh`. Keep these together if you redistribute the package. The [build script](https://github.com/Jordan-Becker/ADS-B_Platform/blob/v0.1.0-beta.4.5/linux/portable/build.sh) builds from that same archive.

## Raspberry Pi 3 B+ test image · Beta 4.3 test01

The [4.3 test card](https://github.com/Jordan-Becker/ADS-B_Platform/blob/v0.1.0-beta.4.3/image/README.md) also includes tar1090 and readsb. Keep its own matching `Receiver-source-and-notices.tar.xz`, `OS-packages.tsv`, `Build.txt`, and checksums from the same [release](https://github.com/Jordan-Becker/ADS-B_Platform/releases/tag/v0.1.0-beta.4.3). The ARM64 image uses a different readsb build from the desktop test. Audit any redistributable system package sources and third-party assets before publishing another image. This is a test build.

## Earlier Raspberry Pi image · Beta 2

The [Beta 2 Pi image](https://github.com/Jordan-Becker/ADS-B_Platform/releases/tag/v0.1.0-beta.2) bundles [tar1090 3.14.1825](https://github.com/wiedehopf/tar1090/tree/5d59b1ba2c5e30eb23f1161940367b7767f10ad5), developed by Matthias Wirth from FlightAware's dump1090 work. It is licensed under the [GNU GPL version 2 or later](https://github.com/wiedehopf/tar1090/blob/5d59b1ba2c5e30eb23f1161940367b7767f10ad5/LICENSE). The receiver build adds a version label and local map settings, installs empty database and history placeholders and supplies a local background from public-domain Natural Earth data.

Find the matching source, notices and deployment scripts in [Receiver-source-and-notices.tar.xz](https://github.com/Jordan-Becker/ADS-B_Platform/releases/download/v0.1.0-beta.2/Receiver-source-and-notices.tar.xz) beside the image and under `/usr/local/share/doc/adsb-platform-receiver/` on the card. See the [image source guide](https://github.com/Jordan-Becker/ADS-B_Platform/blob/v0.1.0-beta.2/docs/sources.md) for the OS packages and rebuild steps.

When publishing a modified Pi image, keep the upstream copyright, license and warranty notices, include dated change notices in modified files, and distribute the modified tar1090 work under its GPL terms. Offer the matching source and build and installation scripts alongside each image. Check separate notices and source requirements for bundled browser libraries, flags and operating system components on each build.

## Optional aircraft data

[tar1090-db](https://github.com/wiedehopf/tar1090-db) is a separate dataset. The application license alone does not grant rights to redistribute other people's aircraft data. Use data you have permission to use. Leave real registries, downloaded shards and station data out of public installers and repositories.

## Community map

The offline community map uses simplified boundaries from Natural Earth 4.1.0 Admin 1, public domain, distributed in the QGIS world_map.gpkg dataset. See [Natural Earth](https://www.naturalearthdata.com/) and the attribution in `source/dashboard/web/community-land.js`.
