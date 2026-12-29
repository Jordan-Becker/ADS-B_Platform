# Update or roll back a Linux or WSL installation

Updates run when you ask for them. **System → Software updates → Check for updates** checks GitHub while the dashboard is running. To install or restore a version, stop the receiver first. Recording pauses while it is stopped.

## Upgrade from Beta 4.3

Beta 4.3 predates the built-in updater. [Download the Beta 4.5 setup ZIP](https://github.com/Jordan-Becker/ADS-B_Platform/releases/download/v0.1.0-beta.4.5/ADS-B-Platform-Beta-4.5-Setup.zip) and extract the entire folder. Use the same Linux account and, on Windows, the same WSL distribution. Each distribution has its own program and recordings.

1. Select **Stop dashboard** in the waiting view or press **Ctrl+C** in the terminal running the receiver. For the automatic user service, run `systemctl --user stop adsb-platform-beta4.service` in Linux.
2. On Windows, open **Setup-Windows.cmd** and choose **4 · More options** after selecting the distribution. On Linux, run `sh Setup-Linux.sh` as your regular user. Setup installs the program before the Linux menu appears. To install from a Linux terminal without opening the wizard, run `python3 -I -B linux/install.py install` from the extracted folder.
3. Choose **7** in the Linux menu. Look for **Installed ADS-B Platform 0.1.0-beta.4.5**. Press Enter to exit. You can also run `~/.local/share/adsb-platform-beta4/current/linux/adsb-beta4 update` in Linux to see the installed version.
4. Restart your usual receiver mode. To resume the user service, run `systemctl --user start adsb-platform-beta4.service`. Confirm that the dashboard shows Beta 4.5 and check for a fresh receiver reading.

Your station and recordings stay in place. A Beta 4.3 upload preference does not authorize a community listing. [Review the new sharing choices](../linux/README.md#community-sharing) before opting in.

## Check for and install a newer release

Use **5 · Installed app updates and rollback** in the Windows setup menu. On Linux, open the installed updater directly.

```sh
~/.local/share/adsb-platform-beta4/current/linux/adsb-beta4 update
```

| Choice | What happens |
| --- | --- |
| **1 · Check** | Show any newer published Beta 4 release. This works while the receiver is running. |
| **2 · Review and install** | Stop the receiver first. Review the version and release link. Type `UPDATE` to download, verify and install. Enter cancels. |
| **3 · Roll back** | Stop the receiver first. Review the saved version and type `ROLLBACK` to restore it offline. |

Restart the receiver after either change. The updater leaves your decoder, recordings, station settings, feeder clients and service configuration in place. It does not replace your Windows launcher, flash a Pi image or update the operating system.

## Restoring the previous program

Setup saves a rollback record when it replaces an existing managed installation. Rollback requires the previous program folder to be present and unchanged. A fresh installation has no older version to restore.

**Before resuming live reception on Beta 4.3, review its sharing settings.** The earlier program may resume uploads you previously enabled. Rolling back the program does not restore old settings or reverse changes to the archive.

To stay on the restored version, start the existing service or run `~/.local/share/adsb-platform-beta4/current/linux/adsb-beta4 wizard` from that Linux account. Running the newer setup wizard again installs the newer program.

## What the updater checks

The updater reads [published GitHub releases](https://github.com/Jordan-Becker/ADS-B_Platform/releases) over HTTPS. GitHub can see the connection address. The request includes no station settings, credentials or radio reports.

- It accepts public beta tags such as `v0.1.0-beta.4.5` with an asset named `ADS-B-Platform-Beta-4.5-Setup.zip`. It ignores drafts, test builds and older versions.
- It compares the downloaded size and SHA-256 digest with the GitHub release metadata. This relies on GitHub and the publishing account. There is no separate publisher signature.
- It checks archive paths, reads the explicit file list, verifies the program version and prepares the dashboard in a temporary folder. A previously installed offline test decoder stays together with its source and notices during a built-in update.
- It switches the current program only after these checks. It verifies the previous program’s fingerprint before rollback.

The separate [offline developer preview](../linux/README.md#temporary-preview) rehearses an update in a disposable folder. It rejects a damaged download, restores the original program and checks example settings and recordings without contacting GitHub.
