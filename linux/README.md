# Linux Beta 4 Test 2

The preview runs under one ordinary Linux account. Use Python 3.10 or newer with SQLite, zlib and time zone data. Intel and AMD test packages target 64-bit Ubuntu 22.04 or newer and Debian 12 or newer. The offline ARM64 decoder is built on Ubuntu 24.04. Use the source build on older ARM64 systems if the packaged decoder requires a newer C library. The included readsb test executable uses the standard Linux C, math, zlib and Zstandard libraries. It has no USB driver.

## Test without hardware

Get the [test package for your CPU](https://github.com/tashkb-pixel/ADS-B_Platform/actions/workflows/beta4.yml?query=branch%3Abeta4-linux-test) and extract it. Stop any previous demo first. On Windows with a WSL 2 distribution named Ubuntu, place the command file in Downloads. Run this in Command Prompt.

```bat
"%USERPROFILE%\Downloads\ADS-B-Beta4-Test2.cmd"
```

On native Linux or another WSL distribution, run this from the extracted folder as your normal user.

```sh
python3 ADS-B-Beta4-Test2.py soak
```

The full run takes one hour. Keep the terminal open and the machine awake. The Windows command defaults to `soak`. Running the Python installer without arguments starts the original eight-aircraft demo. Both use the same actions.

| Action | What happens |
| --- | --- |
| `quick` | Three minutes with 500 aircraft, including the restart check |
| `soak` | One hour of the same workload with memory and archive checks |
| `demo` | Eight simulated aircraft with direct JSON and radio output |
| `status` or `stop` | Check the current session from a second terminal or stop a simulated session |
| `wizard` | Walk through a real receiver installation, or choose 3 to practice interactively |
| `doctor` | Check CPU architecture, USB visibility and decoder conflicts |
| `install` or `remove` | Install without starting a receiver, or remove programs while retaining data |

The printed URL usually opens [the local dashboard](http://127.0.0.1:8764/dashboard/). If the port is busy use the printed fallback address. The dashboard listens on loopback. Other users on the same computer may be able to view it.

### What to look for

* **Overview** shows 500 moving aircraft on a radar scope. Four synthetic messages per aircraft per second pass through a real network-only readsb process. The recorder takes its Beast output and the live dashboard reads decoder JSON. Everything stays on loopback.
* **Events** records a brief medical indication for TEST124 after about ten seconds. The indication repeats every five minutes.
* **Receiver checks** shows a planned collector restart about 40 seconds in. The supervisor waits for a fresh snapshot. A temporary systemd user service separately tests recovery after an unsuccessful exit. The report marks this check skipped when the user manager is unavailable. The test leaves no service enabled and never reboots the machine.
* **Playback** offers the first recorded minute once the minute rolls over. Pick an aircraft and inspect the original radio messages. The test reads compressed playback and radio files from the current session.
* **Setup practice** checks both receiver configurations in memory, including invalid inputs. It makes no changes to a real station, never installs drivers and never shares data.
* **Memory** is the summed resident memory of the supervisor and workers. Shared pages can appear more than once. The monitor samples about every five seconds and saves a minute-by-minute series. It flags sustained growth above 128 MiB over the warm baseline, data gaps, reported drops, storage errors, low throughput and unexpected worker exits. A passing run cannot rule out slower memory leaks.

Use **Download test report** for a JSON summary of the machine type, versions, counts and test results. It excludes raw messages, coordinates, IPs and usernames. At completion or an early stop, the report is also saved as `~/.local/share/adsb-platform-beta4/last-test.json`. The Windows launcher requests a second copy beside itself and numbers duplicates. A full run stops the simulated processes after flushing the archive. Leave the page open for review, then click **Stop test** to close the dashboard. An early stop cannot count as a pass.

## Real receiver setup

Run `python3 ADS-B-Beta4-Test2.py wizard` on Linux or append `wizard` to the Windows launcher. Select one accessible RTL-SDR or a local readsb installation. Enter the antenna coordinates, elevations in feet and IANA time zone. Review each option before typing APPLY. The wizard retains the first live location to protect range history. Practice mode writes no station settings.

For USB, BUILD downloads the pinned readsb source and compiles a separate USB-capable decoder under your account. APT also uses sudo to install the build dependencies. The program leaves USB permissions, kernel modules, existing decoders and system services alone. For existing readsb, the dashboard reads `/run/readsb/aircraft.json`. Raw recording needs a Beast stream on loopback port 30005. Existing [network feeders](https://github.com/tashkb-pixel/ADS-B_Platform/blob/main/docs/feeding.md) can continue using their decoder.

**Sharing** is optional in live USB mode. Press Enter to keep data local. Typing SHARE enables selected direct messages and their UTC reception times to the maintainer's relay over pinned HTTPS. The relay sees the incoming IP. Aircraft positions can suggest the reception area. Station coordinates and receiver IDs are omitted. Demo, timed and existing-receiver modes never start a sender.

**Automatic startup** is optional. START installs and starts a systemd user service for the selected receiver. It starts when the Linux user manager starts, which normally happens at login. For an unattended Linux receiver, BOOT also enables [systemd user lingering](https://www.freedesktop.org/software/systemd/man/latest/loginctl.html). This account-wide setting allows all services for this user to run at Linux boot and after logout. It stays enabled when you remove the app. If no other services need it, use `loginctl disable-linger` to reverse it. Windows boot alone does not start WSL. The synthetic test never enables startup or lingering. The supervisor retries failed workers up to three times per five minutes. A failed service retries after 15 seconds. Try a foreground run before enabling startup. From a Linux shell use the following commands as needed.

```sh
app="$HOME/.local/share/adsb-platform-beta4/current/linux/adsb-beta4"
"$app" doctor
"$app" live
```

Use `"$app" existing` for an existing decoder. Ctrl+C stops foreground reception. To enable startup later use the wizard, or `"$app" autostart on` for USB. Use `"$app" autostart off` to stop and disable an installed user service. Use `"$app" sharing off` to disable sharing.

## Storage and removal

The timed test requires 768 MiB free at launch and limits its archive to 384 MiB with 512 MiB reserved. Demo archives target 128 MiB. Live and existing receiver archives each target 4 GiB. Event and telemetry databases are separate. Each mode has its own data under `~/.local/share/adsb-platform-beta4/data`. Stop the test and disable any active user service before upgrading. Removing the program keeps recordings and station settings in that private folder tree.

## Build and verify from source

Run as a regular user at the repository root with git, gcc, make, binutils, libc6-dev, zlib1g-dev and libzstd-dev installed.

```sh
python3 -B -m unittest discover -s linux
bash linux/portable/build.sh portable-out
python3 -I -B linux/package.py dist --offline portable-out
python3 -I -B linux/verify.py dist
python3 -I -B linux/verify_stress.py dist
```

The test package includes readsb as a separate executable with license notices, full corresponding source and a rebuild script under `current/linux/offline`. To customize the run, use `python3 dist/ADS-B-Beta4-Test2.py soak --duration 600 --count 250`. The arguments accept 90 to 86400 seconds and 8 to 500 aircraft. For longer runs the oldest recordings can roll off. The integration tests execute the Linux payload from the Windows launcher. Windows and physical hardware require separate testing.
