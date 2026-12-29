# Linux and WSL · Beta 4.5

## Guided installation

[Download the Beta 4.5 setup ZIP](https://github.com/Jordan-Becker/ADS-B_Platform/releases/download/v0.1.0-beta.4.5/ADS-B-Platform-Beta-4.5-Setup.zip) and extract it to a local drive. If you already have a receiver, [stop it and follow the upgrade instructions](../docs/updater.md) first. Keep the extracted files together. The installer stores the app, station settings and recordings in the selected Linux account. Starting setup does not start a simulator.

- **Windows 11** — Double-click **Setup-Windows.cmd** from the extracted folder. Select a WSL 2 installation by number. If needed, accept the Ubuntu 24.04 installation, restart if Windows requests it and create a regular Linux username and password. Reopen the installer after a restart.
- **Linux** — Choose **Run in Terminal** for **Setup-Linux.sh**. On a headless system run `sh Setup-Linux.sh` from the extracted directory as a regular user. The wizard offers USB, local readsb, diagnostics, feeder planning and optional practice.

**No receiver yet?** Choose **3** on Windows or **6** in the Linux menu. Enter your station details and check the [time zone](#station-time-zone). Press Enter to skip the decoder. For a new station, enter `0` at **Feeder networks** to skip all networks and the nickname prompt. Press **1** to confirm. The dashboard opens with **Waiting for receiver**. Explore all 12 tabs without simulated flights, recording or uploads.

Keep the window open while browsing. To switch to live traffic, select **Stop dashboard**, connect the radio and reopen setup.

### Connect a live receiver

Choose **1** for a USB RTL-SDR or **2** to use an existing local readsb receiver. Enter the antenna position. At the USB decoder prompt, choose **1** on Ubuntu or Debian to install build dependencies and compile the decoder. This step needs internet and a Linux password.

At **Feeder networks**, press Enter to keep the checked choices, type a complete list such as `1,2,7` for FlightAware, Flightradar24 and Community Sharing, or type `0` for none. On a new USB setup only **7** is checked. The six external networks need their own clients and accounts. [Read the setup steps](../docs/feeding.md).

If you keep **7**, choose a **Community username**. Use a nickname such as `Hill_7`. Other participants see your name and summaries only if you confirm listing. Use 3–24 English letters, digits, underscores or hyphens, starting with a letter or digit. Keep your location and personal details out of the name. No password or account is required.

At the [receiver startup prompt](#running-the-receiver), press **Enter** for the recommended option or type a different number. Native Linux defaults to **4** when boot startup is available. WSL defaults to **1**. Review the settings. Press **1** to save privately or **2**, when offered, to save and list your receiver with [Cloudflare monitoring](#community-sharing). Pressing Enter at this final confirmation cancels setup.

The browser should open automatically on a desktop. You can also use the printed local address. Reopen the installer to reuse your station or open a running dashboard.

### Station time zone

The wizard suggests your Windows time zone in WSL or the Linux computer's zone on a native installation. Detection stays local. If the antenna is in another time zone, choose that zone instead. Press **Enter** to accept the displayed default. Check the local clock before saving.

| Choice | Time zone |
| --- | --- |
| 1 | Eastern |
| 2 | Central |
| 3 | Mountain |
| 4 | Pacific |
| 5 | Alaska |
| 6 | Hawaii |
| 7 | Other |

Choose **7** for UTC, Arizona, Indianapolis or a worldwide list of cities. **1** keeps a detected Indianapolis clock.

You can also type a city such as `Kathmandu` or a full IANA name such as `Australia/Adelaide`. Shortcuts such as `EST` select US regional rules with daylight saving where applicable. In the world list use **N** or **P** to change pages, or Enter to go back.

Setup checks both UTC and the selected regional rules. If data is missing or unreadable, Ubuntu and Debian with sudo can refresh package lists and reinstall `tzdata` after you approve. This requires internet and may prompt for your Linux password. Setup checks the rules again before saving. If the region is still unavailable, select another working zone or quit. On other distributions, restore your system's time-zone data through its package manager. Practice never installs packages.

**Already prepared a station?** Open the new installer in the same Linux account. On Windows choose **3** to open the dashboard without a receiver. Enter keeps your saved zone. Choose **D** for a different detected zone or select a number. Confirming a new zone backs up the original station file in the private installation directory. A station with a live receiver profile keeps its zone to preserve historical day boundaries. This does not change the computer's time-zone setting.

### Windows USB

Connect one RTL-SDR with USB ID 0bda:2832 or 0bda:2838. Choose **1** in Windows. Setup can install [usbipd-win](https://learn.microsoft.com/windows/wsl/connect-usb) 5 or later through Windows Package Manager. It asks before installing or binding a device. Installation adds a Windows service, driver and firewall rule for local subnets. Binding persists and can make the device available to other computers allowed by the firewall. Use a trusted network. The prompt shows how to revoke sharing. This is separate from optional aircraft data sharing.

While attached, the stick is available to all WSL 2 distributions and unavailable to Windows apps. Choose the USB access fix if prompted. For one recognized, attached, unclaimed radio, Linux can grant your account temporary access with sudo. Detaching clears that temporary access. Reopen the installer to attach again after unplugging or restarting WSL. Automatic Linux startup does not reattach a Windows device.

## Dashboard and upgrades

**Coming from 4.3?** Stop the receiver and use the [4.5 setup ZIP](#guided-installation) under the same Linux account. [Follow the upgrade steps](../docs/updater.md#upgrade-from-beta-43) to check the installed version and restart.

In Beta 4.5, open **System → Software updates** to check published releases on request. Stop the receiver before switching programs. Choose **5** in Windows setup or **7** in the Linux wizard to [install or roll back](../docs/updater.md).

Each receiver mode indexes its own local archive. The first run can take longer while older segments are processed. The index keeps historical summaries even as old recordings expire. Full trails and evidence links need the original recordings. Gain comparisons summarize observations and never adjust the tuner. Feeder history uses local service evidence in receiver modes. Unavailable reports are unknown. It does not install feeder clients.

**Aircraft types.** The synthetic registry exists only during demo and timed tests. In live modes Spotting uses recorded details and an optional local tar1090-format database. Put authorized JSON shards such as `A.js` or `A.js.gz` in `~/.local/share/adsb-platform-beta4/registry/` before indexing, or use an existing local tar1090 installation. Missing metadata can leave a type unknown. No real registry is bundled. See [component licenses](../docs/component-licenses.md).

**Shared.** The local radio view shows recent direct messages and signal bytes on demand. For archived traffic choose **Open recording** and select a Playback `.radio.gz` file. The browser reads it locally. In live modes a trusted local producer can atomically replace `~/.local/share/adsb-platform-beta4/data/<mode>/shared/feed.json` where the mode is `rtl` or `existing`. Version 1 uses an integer Unix timestamp in seconds for `generated`. Each aircraft includes `hex`, `flight`, `first`, `last`, `count` and up to 20 `rows`. Row values are reception time in Unix microseconds, a signal byte or null, and a direct 28-character uppercase ADS-B message. First and last use the same microseconds. A minimal feed has `{"version":1,"generated":1800000000,"state":"listening","aircraft":[]}`. Use current timestamps and state `connected` for traffic. A feed older than 20 seconds appears delayed. Only a sanitized local view is served. The tab does not subscribe to the maintainer's private relay.

## Real receiver setup

Open **Setup-Windows.cmd** and choose **4 · More options** after selecting your distribution, or run `sh Setup-Linux.sh` in the extracted folder on Linux. The Linux menu offers these choices.

| Choice | What it does |
| --- | --- |
| 1 | Connect a USB RTL-SDR directly |
| 2 | Leave an existing local readsb in control of the stick |
| 3 | Practice setup with fictional hardware |
| 4 | Inspect a single RTL-SDR and review a fix for USB permissions or an attached DVB driver |
| 5 | Edit [feeder networks](../docs/feeding.md) without changing the station |
| 6 | Open the dashboard without a receiver |
| 7 | Check for updates, install a release or roll back |
| 8 | Review, join or leave the community listing |

**USB access.** Run option 4 first. Supported IDs are `0bda:2832` and `0bda:2838`. The wizard will not take over an existing decoder. On native Debian or Ubuntu with sudo and udev, type `USB` only after checking the proposed change. A rule assigns the matching stick on that port to your Linux account and releases the DVB television driver on reconnect. Reconnect in the same port and repeat the check. To undo, stop the receiver and run `~/.local/share/adsb-platform-beta4/current/linux/adsb-beta4 usb off`, confirm with `REMOVE`, then reconnect. Do this before uninstalling or moving ports. WSL requires separate [Windows USB attachment](https://learn.microsoft.com/windows/wsl/connect-usb) and Linux permissions. Use native Linux for an unattended hardware test.

**Station setup.** Enter the antenna coordinates and elevations in feet, then [check the local clock](#station-time-zone). Review each option and choose 1 to confirm. The wizard retains the first live location to protect range history. Practice mode writes no station settings.

For USB, BUILD downloads the pinned readsb source and compiles a separate USB-capable decoder under your account. APT also uses sudo to install the build dependencies. Building the decoder leaves USB settings and existing services unchanged. Only the separately confirmed USB fix writes a udev rule. For existing readsb, the dashboard reads `/run/readsb/aircraft.json`. Raw recording needs a Beast stream on loopback port 30005. Existing [network feeders](../docs/feeding.md) can continue using their decoder.

### Community sharing

On Linux or WSL choose **7** in the network list and a nickname. This preference alone leaves listing off. At the final USB prompt, **1** saves privately and removes any current listing. **2** lists your receiver and enables Cloudflare monitoring. In the feeder editor use `SAVE` to save privately or `JOIN` to list. Waiting, existing readsb, simulation and tests do not upload community data.

**Upgrading?** Beta 4.3 sharing preferences do not authorize a community listing. Receivers already paired during testing keep their pairing. An existing map listing without monitoring stays that way until you confirm. To opt in, stop live reception and choose Linux menu **8** → **1**. Review the data shared and type `JOIN`, or confirm **2** during live USB setup. No separate account, key or service address is needed.

The listed USB client sends the project relay at `adsbplatform.duckdns.org` a nickname, receiver health, round-trip time, count and summaries of up to 150 recent aircraft over pinned HTTPS. Summaries can include aircraft addresses, callsigns, positions, altitudes, speeds, tracks and approximate ages. Participants see this information and receiver availability. A random local credential identifies the listing. Usernames are unverified. The relay sees connection IPs and coverage can suggest an area. Receiver coordinates, raw messages, received signal samples, precise local timestamps and recordings stay on your device.

The relay registers your nickname with the operator’s Cloudflare service. Your receiver sends that service decoder health, aircraft count and heartbeat timing over HTTPS. This heartbeat contains no coordinates, aircraft identities or raw messages. Cloudflare can see the connection IP. The receiver saves a separate random credential and service address privately after pairing. Monitoring resumes on each live USB start while listed. Once paired, it continues through relay outages. The service adjusts the interval between heartbeats.

**Shared** can show a single participant or combined traffic. Matching aircraft addresses count once. Other receivers refresh in rotation, so combined totals can be incomplete. Stale traffic expires. The cloud round-trip time measures the receiver’s link to the monitoring service. A monitoring gap means that receiver availability could not be verified.

Stop live reception and choose **Community listing and privacy** to leave. If relay removal fails, local uploads stop and you can retry removal once online. Rolling back to an older Linux release may restore its previous upload behavior. Review [update and rollback](../docs/updater.md) before restarting.

### Your receiver history

After pairing, open **Overview → Receiver uptime**. The percentages cover the last hour, 24 hours and 7 days, starting at your first check-in. Cloudflare starts counting downtime at the second consecutive missed check. A power failure, lost internet connection or stopped sender can all cause downtime. **Time since boot** on System is separate.

If a monitoring gap falls in a window, that percentage reads **Unknown**. During a relay outage your paired receiver keeps checking in directly. Overview needs a recent report from the relay to show uptime again.

Select **Average round trip** on Overview or choose it under **Trends → Metric**. Each successful timed HTTPS reply counts once. A missing interval leaves a gap. The low and high values refer to interval averages. The chart groups checks into 10 seconds, 4 minutes or 30 minutes for the hour, day and week respectively. The first interval is skipped if it starts before the selected window.

The latency chart starts filling in as this device collects timed replies. It keeps up to seven days of local history. Leaving Community Sharing clears this local history. Switching the receiver in Shared changes only that view. The chart uses the same check-ins you already send.

### Running the receiver

These choices appear once the receiver is ready. They are separate from the main menu.

| Choice | When the receiver starts |
| --- | --- |
| **1 · Now** | Runs in this window. Keep it open and press Ctrl+C to stop. Default on WSL and wherever boot startup is unavailable. |
| **2 · Later** | Saves the settings without starting a new session. |
| **3 · Login** | Starts now and when your Linux user session starts. Requires a systemd user manager. |
| **4 · Boot** | Starts now and at Linux boot, even before you log in. Default on native Linux when the systemd user manager is available and loginctl can read your account settings. |

**Option 4 enables [lingering](https://www.freedesktop.org/software/systemd/man/latest/loginctl.html) for the entire Linux account.** All of its user services can run before login and after logout. The setting remains after removing this app. If no other service needs it, use `loginctl disable-linger` to reverse it.

Look for **Boot startup enabled for this Linux user**. If Linux denies the change, startup at login remains enabled. You may need an administrator to enable lingering. For a reboot test, restart the board and check for fresh traffic before logging in, for example on the receiving end of a feed you enabled. A separate readsb service must also start at boot if you chose an existing receiver.

WSL must be running for any of these modes. The wizard leaves Windows startup unchanged. Waiting and practice sessions never enable a service. The supervisor retries failed workers up to three times per five minutes. A failed service retries after 15 seconds.

From a Linux shell use the following commands as needed.

```sh
app="$HOME/.local/share/adsb-platform-beta4/current/linux/adsb-beta4"
"$app" doctor
"$app" live
```

Use `"$app" existing` for an existing decoder. Ctrl+C stops foreground reception. To enable startup later use the wizard, or `"$app" autostart on` for USB. Use `"$app" autostart off` to stop and disable an installed user service. Use `"$app" sharing off` to disable sharing.

## Verify a physical radio

Open **Receiver checks** and watch for **Direct ADS-B confirmed**. The verifier compares fresh local sample and message counters with direct aircraft observations. Quiet skies may delay confirmation. A running decoder, network-only input or demo cannot establish reception. An existing readsb installation reports external input.

For a full trial, leave live USB mode running for 24 hours. Fresh samples must continue and direct messages must be present at both ends. A lost decoder, stale data or a monitoring gap resets the current interval. After the 24-hour milestone, restart Linux and wait for direct traffic again. Confirm the dashboard came back without manually starting the receiver. Two boot markers prove reception across boots, while verifying automatic startup requires observing the machine after restart. The two milestone flags and an application-specific boot marker stay local. The downloadable report omits the marker.

## Storage and removal

The timed test requires 768 MiB free at launch and limits its archive to 384 MiB with 512 MiB reserved. Demo archives target 128 MiB. Live and existing receiver archives each target 4 GiB. Event and telemetry databases are separate. Each mode has its own data under `~/.local/share/adsb-platform-beta4/data`. Stop the test and disable any active user service before upgrading. Removing the program keeps recordings and station settings in that private folder tree.

## Optional software tests

These commands use the **separate offline developer build** with a test decoder. The public setup ZIP contains the guided installer. For a normal installation, use [guided setup](#guided-installation) above.

Sign in to GitHub, open a successful Beta 4.5 [Linux and WSL workflow run](https://github.com/Jordan-Becker/ADS-B_Platform/actions/workflows/beta4.yml) and extract its **ADS-B-Beta4-5** artifact for x86-64 or ARM64. These temporary builds expire. You can also [build from the full source](#build-and-verify-from-source).

Use a regular account on 64-bit Linux with Python 3.10 or newer, SQLite, time zone data, zlib and Zstandard. Debian 12 or newer and Ubuntu 22.04 or newer are the primary x86-64 targets. Other glibc distributions are candidates for testing. The ARM64 offline decoder is built on Ubuntu 24.04. Older ARM systems may need a local decoder build. The included readsb test executable has no USB driver.

## Temporary preview

From an extracted offline build, use `ADS-B-Beta4-5.cmd both` for two three-minute trials on Ubuntu and Debian. Use `preview Ubuntu` or `preview Debian` for one trial. With the native Linux offline build use `python3 ADS-B-Beta4-5.py preview`. This runs in a disposable home, skips the systemd test and removes its files on exit. Windows saves a report beside the launcher. On Linux download the report from Receiver checks during the preview.

Check **Overview** for simulated receiver uptime. Select **Average round trip** and try all three ranges. Check **Shared** for five simulated aircraft, two online receivers and one offline. Use the seven-day view to check time without monitoring. Under **System** select **View test results** for the [offline update rehearsal](../docs/updater.md). The preview does not install an update, contact the relay or check GitHub.

## Test on Windows

The `test`, `compare`, `quick` and `soak` commands below install the application in the selected Linux account. Use `both` or `preview` for an isolated trial.

Open Command Prompt in the extracted offline developer build folder. Stop any previous Beta 4 session with **Stop test** on the dashboard. Keep the computer awake.

**With both Ubuntu and Debian ready**, the following command runs both trials in sequence without using APT.

```cmd
ADS-B-Beta4-5.cmd compare Ubuntu Debian
```

1. Run `wsl --list --verbose` to see installed distributions. Use WSL 2. List available downloads with `wsl --list --online`.
2. To add Debian alongside Ubuntu, run `wsl --install -d Debian`. Finish setting up a regular Linux user, then enter `exit` to return to Command Prompt. If Debian is already installed, skip this step.
3. With the Windows launcher and distributions named Ubuntu and Debian, run `ADS-B-Beta4-5.cmd test`. It installs Python and supporting packages in Debian through APT only if the library check fails. To skip automatic setup or specify other installed names, use `compare Ubuntu Debian` or `compare Ubuntu-24.04 Debian` instead.
4. Look for **PASS** beside both distributions and review the two JSON files saved beside the launcher. Each includes the distribution, release, CPU, Python version, systemd details, test results and any skipped service check.

The comparison checks both distributions before starting. It runs two three-minute trials in sequence and closes their dashboards automatically. Each Linux account has its own installation and local history. The launcher leaves the default distribution unchanged. If Python or runtime packages are missing on Debian or Ubuntu, `ADS-B-Beta4-5.cmd deps Debian` explicitly updates APT indexes and installs Python 3, tzdata, zlib and Zstandard as root in the named distribution. That step needs Internet access. Repeat the comparison afterward.

For one interactive run, use `ADS-B-Beta4-5.cmd quick Debian`. Other installed distributions can be selected the same way. Use the name from `wsl --list --verbose`. The launcher accepts names starting with a letter or digit, followed by letters, digits, dots, underscores or hyphens. For a custom name with spaces, run the Python package from inside the distribution. Omitting the name selects Ubuntu. With no arguments the launcher opens guided installation. Timed tests require an explicit command. WSL tests exercise Linux software. USB reception and actual startup on receiver hardware require separate checks.

[Microsoft WSL commands](https://learn.microsoft.com/windows/wsl/basic-commands)

## Test on native Linux

Run this in the download or extracted folder as your normal account.

```sh
python3 ADS-B-Beta4-5.py quick
```

Replace `quick` with `soak` for one hour. Add `--batch` to a timed Python command to close automatically. Exit code zero means the run passed. A stopped, failed or interrupted batch run returns a nonzero result. Without arguments, the Python installer opens guided setup.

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

* **Simulated signal decoding** checks four expected messages in a short digital sample using the readsb file input. This exercises the demodulator without a radio.
* **USB setup practice** checks simulated absent, busy, blocked, multiple and ready devices. **Feeder setup practice** validates a local selection. **Two local Beast readers** compares timestamped messages received by two simultaneous clients. No service is enrolled and no test messages reach an aggregator. The report marks physical USB as untested.

* **Overview** shows 500 moving aircraft on a radar scope. Four synthetic messages per aircraft per second pass through a real network-only readsb process. The recorder takes its Beast output and the live dashboard reads decoder JSON. Everything stays on loopback.
* **Events** records a brief medical indication for TEST124 after about ten seconds. The indication repeats every five minutes.
* **Receiver checks** shows a planned collector restart about 40 seconds in. The supervisor waits for a fresh snapshot. A temporary systemd user service separately tests recovery after an unsuccessful exit. The report marks this check skipped when the user manager is unavailable. The test leaves no service enabled and never reboots the machine.
* **Playback** offers the first recorded minute once the minute rolls over. Pick an aircraft and inspect the original radio messages. The test reads compressed playback and radio files from the current session.
* **Setup practice** checks both receiver configurations in memory, including invalid inputs. It makes no changes to a real station, never installs drivers and never shares data.
* **Memory** is the summed resident memory of the supervisor and workers. Shared pages can appear more than once. The monitor samples about every five seconds and saves a minute-by-minute series. It flags sustained growth above 128 MiB over the warm baseline, data gaps, reported drops, storage errors, low throughput and unexpected worker exits. A passing run cannot rule out slower memory leaks.

Use **Download test report** for a JSON summary of the machine type, versions, counts and test results. It excludes raw messages, coordinates, IPs and usernames. At completion or an early stop, the report is also saved as `~/.local/share/adsb-platform-beta4/last-test.json`. The Windows launcher writes a second copy beside itself, such as `ADS-B-Beta4-5-debian-13-check.json`, and numbers duplicates. A full run stops the simulated processes after flushing the archive. Leave the page open for review, then click **Stop test** to close the dashboard. An early stop cannot count as a pass.

## Build and verify from source

Use the [full Beta 4.5 source tree](https://github.com/Jordan-Becker/ADS-B_Platform/tree/v0.1.0-beta.4.5) for these commands. Run as a regular user at the repository root with git, gcc, make, binutils, libc6-dev, zlib1g-dev and libzstd-dev installed.

```sh
python3 -B -m unittest discover -s linux
bash linux/portable/build.sh portable-out
python3 -I -B linux/package.py dist --offline portable-out
python3 -I -B linux/verify.py dist
python3 -I -B linux/verify_stress.py dist
```

Local builds produce `ADS-B-Beta4.cmd` and `ADS-B-Beta4.py` in `dist`. Substitute these filenames in the developer test commands above. The test package includes readsb as a separate executable with license notices, full corresponding source and a rebuild script under `current/linux/offline`. To customize the run, use `python3 dist/ADS-B-Beta4.py soak --duration 600 --count 250`. The arguments accept 90 to 86400 seconds and 8 to 500 aircraft. For longer runs the oldest recordings can roll off. The Linux integration tests execute the payload embedded in the Windows launcher. Windows CI exercises CMD routing with a stand-in for WSL. Real WSL and physical hardware require separate tests.
