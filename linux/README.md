# Linux Beta 4 test guide

The preview runs under one ordinary Linux user account. Target systems are 64-bit Debian 12 or newer and Ubuntu 22.04 or newer on x86-64 or ARM64, with Python 3.10+, SQLite, gzip and time zone data. Windows testers can use Ubuntu on WSL 2. Demo mode works without systemd, an SDR or a network connection.

## First run

From a downloaded and extracted [test artifact](https://github.com/tashkb-pixel/ADS-B_Platform/actions/workflows/beta4.yml?query=branch%3Abeta4-linux-test), put the Windows launcher in Downloads and run this in Command Prompt.

```bat
"%USERPROFILE%\Downloads\ADS-B-Beta4.cmd"
```

The launcher expects the WSL distribution named `Ubuntu`. For another distribution, use the native Python installer from its Linux shell. In the folder containing the Python download, run

```sh
python3 ADS-B-Beta4.py
```

From a source checkout, use `python3 -I -B linux/install.py` at the repository root instead. All three paths install the same files and start the demo. The program prints a local dashboard address, usually [127.0.0.1:8764/dashboard/](http://127.0.0.1:8764/dashboard/). If the port is busy, use the address printed in the window. Keep the terminal open.

* **Overview** shows eight synthetic aircraft on a local radar scope. The Linux preview includes a lightweight scope with tracks, pan and zoom. The Pi image still has tar1090.
* **Events** records a simulated medical indication from TEST124 about ten seconds after launch. The event closes about twenty seconds later.
* **Playback** shows the recorded track and radio data after the minute rolls over. Choose the latest recording and select a plane. The simulator produces 32 direct ADS-B frames per second. It also supplies synthetic decoder JSON to the live collector and event monitor.
* **Receiver checks** lists the eight checks. Allow about 75 seconds for all of them. Select **Download test report** for software versions, architecture, counts and results. The report omits raw messages, usernames, IPs and coordinates. Review it before sharing.
* Select **Stop test** or press Ctrl+C. Rerun the command to see the previous recordings. Test traffic always stays on your machine. Times in the simulation use UTC.

Append `status`, `stop`, `doctor`, `install` or `remove` to the Windows command for those actions. Use a second command window for status and stop. The package runs under `~/.local/share/adsb-platform-beta4`. It refuses to claim an existing unmarked folder and blocks a second instance for the same account. The dashboard binds to the loopback interface. Other users on the same host may be able to view it.

## Live receiver preview

Hardware support is experimental. First use the demo. On a Linux computer with one RTL-SDR, use the following commands from the extracted folder. The optional dependency step uses sudo to install build packages. The decoder is compiled from the readsb revision pinned in [pins.sh](../image/receiver/pins.sh) and installed under your user account.

```sh
python3 ADS-B-Beta4.py install
app="$HOME/.local/share/adsb-platform-beta4/current/linux/adsb-beta4"
"$app" doctor
"$app" setup
"$app" build-decoder --install-deps
"$app" live
```

The setup prompt asks for antenna position, elevations in feet and an IANA time zone. The first live location is retained to protect historical range data. Use `build-decoder` alone if the build packages are already installed. The live preview requires one recognized, accessible RTL-SDR. It leaves USB permissions, kernel modules, existing decoders, network configuration and system services alone. Check USB access separately if the diagnostic cannot see your device. Stop foreground reception with Ctrl+C.

If readsb already supplies `/run/readsb/aircraft.json` on the same machine, try `"$app" existing` after setup. This reads local data and listens for a Beast stream on 127.0.0.1 port 30005. Raw recording needs that stream. The preview does not install or manage aggregator clients. Existing [multi-network feeders](https://github.com/tashkb-pixel/ADS-B_Platform/blob/main/docs/feeding.md) can continue using their current decoder.

**Optional sharing** applies only to live USB mode. Press Enter to keep data local. If you type SHARE, selected frames and UTC reception times go to the maintainer’s relay using pinned HTTPS. The relay sees the connection IP, and aircraft messages can suggest the reception area. Station coordinates and receiver IDs are excluded. Use `"$app" sharing status` or `"$app" sharing off`. Enabling it later with `"$app" sharing on` requires confirmation and a restart. The demo and existing-receiver modes never run the sender.

**Optional startup** is for live USB mode after a successful manual test. Stop the foreground process first. Use `"$app" autostart on` with a working systemd user manager to start reception with your login session. Use `"$app" autostart off` to disable it. No system-wide unit is installed.

## Storage and removal

Demo, live USB and existing readsb each have their own data directory. The recorder targets a 128 MiB archive in demo mode and 4 GiB in each real mode, with 256 MiB and 1 GiB of free space reserved respectively. Event and telemetry databases are separate. Stop the test and disable any user service before installing a newer version. Running the downloaded file again selects the included build.

Use `python3 ADS-B-Beta4.py remove` or append `remove` to the Windows command to remove installed programs and disable live sharing. Recordings and station settings stay in the private directory listed above. Back these up before manually deleting any data.

## Verify a source build

Run the commands below from the repository root as a regular Linux user.

```sh
python3 -B -m unittest discover -s linux
python3 -I -B linux/package.py dist
python3 -I -B linux/verify.py dist
```

The integration test executes the embedded WSL Python command against the launcher's input bytes, tests real recording and replay files, and checks restart and removal in a temporary home. It does not test Windows itself. With build dependencies installed, `python3 -I -B linux/verify.py dist --native` also compiles readsb and sends eight aircraft to its loopback Beast input. This exercises decoding without USB hardware. CI runs these checks on x86-64 and ARM64 Ubuntu.
