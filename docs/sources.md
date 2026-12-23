# Beta 2 source and licenses

To set up the receiver, use the [Pi image and first-boot guide](first-boot.md). The following files are for reviewing the code, rebuilding the system or checking licenses.

For the separate Linux and WSL downloads, see [Beta 4.1 components and source](https://github.com/Jordan-Becker/ADS-B_Platform/blob/v0.1.0-beta.4.1/docs/component-licenses.md). That package uses its own map. The tar1090 notices below apply to the Pi image.

## What is in the image

The project’s own code is available under the [MIT license](../LICENSE). The operating system, firmware, radio decoder, map software and other third-party components retain their own licenses. The image is intended for use on Raspberry Pi hardware.

| Component | Source and notices |
| --- | --- |
| ADS-B Platform | [Exact image build commit](https://github.com/Jordan-Becker/ADS-B_Platform/tree/f1f76734e0befb0aa999d86dd52d18df1944c912) · [Build instructions](https://github.com/Jordan-Becker/ADS-B_Platform/tree/v0.1.0-beta.2/image) · [Automated test run](https://github.com/Jordan-Becker/ADS-B_Platform/actions/runs/49941286112) |
| Radio decoder | [readsb 3.16.21](https://github.com/wiedehopf/readsb/tree/321931802d89f1695a38f6dfb0a64ba5c1211be4) · GPL-3.0-or-later |
| Live map | [tar1090 3.14.1825](https://github.com/wiedehopf/tar1090/tree/5d59b1ba2c5e30eb23f1161940367b7767f10ad5) · GPL-2.0-or-later · [Local changes](https://github.com/Jordan-Becker/ADS-B_Platform/tree/v0.1.0-beta.2/image/receiver) |
| Map data | [Natural Earth](https://www.naturalearthdata.com/) land and boundaries · Public domain |
| Base system | Raspberry Pi OS Lite, 64-bit Bookworm · [Package list and versions](https://github.com/Jordan-Becker/ADS-B_Platform/releases/download/v0.1.0-beta.2/Packages.tsv) |

The installation uses the unmodified Pi firmware. Its Broadcom notice is in `/boot/firmware/LICENCE.broadcom`. See `/usr/share/doc/<package>/copyright` for package notices and `/usr/local/share/doc/adsb-platform-receiver/` for the readsb and tar1090 source archives and build instructions.

## Download the corresponding sources

- [Receiver code, firmware notices and package licenses](https://github.com/Jordan-Becker/ADS-B_Platform/releases/download/v0.1.0-beta.2/Receiver-source-and-notices.tar.xz)
- OS package sources in two parts · [Part 00](https://github.com/Jordan-Becker/ADS-B_Platform/releases/download/v0.1.0-beta.2/OS-sources.tar.part-00) · [Part 01](https://github.com/Jordan-Becker/ADS-B_Platform/releases/download/v0.1.0-beta.2/OS-sources.tar.part-01)
- [Checksums for these files and the package list](https://github.com/Jordan-Becker/ADS-B_Platform/releases/download/v0.1.0-beta.2/Source-SHA256SUMS.txt)

Download both parts to the same directory. On Linux, to verify the source downloads, save all four files and the checksum list there. Then run

```sh
sha256sum -c Source-SHA256SUMS.txt
```

After every file passes, extract the OS sources in order.

```sh
mkdir os-sources
cat OS-sources.tar.part-00 OS-sources.tar.part-01 | tar -xf - -C os-sources
```

The [packaging script](https://github.com/Jordan-Becker/ADS-B_Platform/blob/v0.1.0-beta.2/image/package-os.sh) reads the package database from a disposable copy of the image, downloads matching sources from the configured repositories and verifies the archive checksums. The published image itself is the original test02 build. Release documentation and packaging scripts were added afterward.
