# Beta 4 RC1 · Linux and WSL 2

Try the receiver with 500 simulated aircraft. The real readsb decoder runs locally, and the test checks flight recording, playback, events and recovery after a planned restart. No radio or antenna is needed for this test.

**Which file should I download?**

| Computer | Download |
| --- | --- |
| Windows with WSL 2 on Intel or AMD | [ADS-B-Beta4-RC1-WSL.cmd](https://github.com/Jordan-Becker/ADS-B_Platform/releases/download/v0.1.0-beta.4-rc1/ADS-B-Beta4-RC1-WSL.cmd) |
| 64-bit Linux on Intel or AMD | [ADS-B-Beta4-RC1.py](https://github.com/Jordan-Becker/ADS-B_Platform/releases/download/v0.1.0-beta.4-rc1/ADS-B-Beta4-RC1.py) |
| Windows with WSL 2 on ARM64 | [ADS-B-Beta4-RC1-WSL-ARM64.cmd](https://github.com/Jordan-Becker/ADS-B_Platform/releases/download/v0.1.0-beta.4-rc1/ADS-B-Beta4-RC1-WSL-ARM64.cmd) |
| ARM64 Linux | [ADS-B-Beta4-RC1-ARM64.zip](https://github.com/Jordan-Becker/ADS-B_Platform/releases/download/v0.1.0-beta.4-rc1/ADS-B-Beta4-RC1-ARM64.zip) · Extract first |

**Windows launcher update** · Use the WSL downloads above if the original command file cannot find an installed distribution. The new launchers keep the same Linux code. Verify them with `SHA256SUMS-WSL`. The original files and their checksums remain available.

The ARM64 package runs inside an installed operating system. For a flashable SD card, see the [separate experimental Raspberry Pi image](https://github.com/Jordan-Becker/ADS-B_Platform/releases/tag/v0.1.0-beta.2).

## Start a three-minute test

Stop any older test first. Use a regular Linux account with Python 3.10 or newer. Windows users with Ubuntu on WSL 2 can save the command file in Downloads and run this from Command Prompt.

```bat
"%USERPROFILE%\Downloads\ADS-B-Beta4-RC1-WSL.cmd" quick Ubuntu
```

On ARM64 Windows, substitute the ARM64 command filename. On Linux, run this from the download folder.

```sh
python3 ADS-B-Beta4-RC1.py quick
```

Open the dashboard address shown in the terminal. Look for **PASS** after three minutes, then select **Stop test**. Replace `quick` with `soak` for one hour. To compare two installed WSL distributions, use `compare Ubuntu Debian` in place of `quick Ubuntu`. The comparison saves a separate JSON report for each run and closes automatically. If the systemd user manager is unavailable, the report identifies the skipped service check.

### Ubuntu and Debian together

If both distributions are installed and you’ve created a regular user in each, run the following from Command Prompt.

```bat
"%USERPROFILE%\Downloads\ADS-B-Beta4-RC1-WSL.cmd" test
```

This checks Ubuntu first and installs any missing Debian test packages with APT as root if the Python library check fails. A setup failure stops the comparison. Allow about six minutes for testing. Use `compare Ubuntu Debian` to run without installing packages.

## What still needs testing

This is a release candidate. The offline test uses simulated radio traffic with sharing off. Physical USB reception and startup after a real reboot still need testing on receiver hardware. The included test decoder is network-only. The live setup wizard can build a USB-capable decoder separately.

I’m actively developing this project. Some code and documentation were generated with AI assistance. I’d appreciate [feedback](https://github.com/Jordan-Becker/ADS-B_Platform/issues) on your distribution, setup experience and any failures. Review reports before posting and keep private station details out of public issues.

[Setup guide and removal instructions](https://github.com/Jordan-Becker/ADS-B_Platform/blob/beta4-linux-test/linux/README.md) · [Source and build instructions](https://github.com/Jordan-Becker/ADS-B_Platform/tree/v0.1.0-beta.4-rc1/linux)
