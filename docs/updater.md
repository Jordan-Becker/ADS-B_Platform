# Updating a Linux or WSL installation

Beta 4.4 adds an on-demand updater for a per-user installation. A preview test runs in a temporary home and leaves your installed version alone. To use the updater outside a preview you need an installed copy of Beta 4.4 or later. Install that first upgrade from a setup package under the same Linux account as your existing receiver.

## Check, install or roll back

1. Open the update menu. On Linux use `~/.local/share/adsb-platform-beta4/current/linux/adsb-beta4 update`. In Windows Command Prompt use your Beta 4.4 launcher with `update Ubuntu`, substituting the name of your installed distribution. Each distribution has its own program and recordings.
2. Choose **1** to check for published Beta 4 versions. You can check while the receiver is running. This step reads release metadata from GitHub over HTTPS. It sends no station settings, credentials or radio reports. GitHub can see your connection address.
3. For installation or rollback, first stop the receiver. Use **Stop dashboard** for the waiting view or **Ctrl+C** in a foreground session. For an automatic Linux installation, use `systemctl --user stop adsb-platform-beta4.service`. This pauses recording. The updater refuses to switch programs while the receiver holds its lock.
4. Choose **2** to review an available update. Type `UPDATE` to download and install it. Enter alone cancels. Choose **3** and type `ROLLBACK` to restore the previous program offline. The rollback option requires a saved, unchanged copy.
5. Restart in the usual mode. For the user service, run `systemctl --user start adsb-platform-beta4.service`. Confirm the version and check for a fresh receiver reading.

The updater changes the Linux program under your account. Your station, recordings, radio preferences, decoder installation and service configuration stay in place. A rollback restores the earlier program only. **Before restarting an older version, review its sharing settings.** Beta 4.3 can resume previously enabled private uploads. The old version needs a newer installer to upgrade again.

The updater does not flash a Raspberry Pi image, upgrade the OS, manage third-party feeder clients or replace the launcher saved on Windows. Keep older release directories intact if you want to roll back.

## What gets checked

- The updater checks published releases of [Jordan-Becker/ADS-B_Platform](https://github.com/Jordan-Becker/ADS-B_Platform/releases), including public betas. It accepts exact tags such as `v0.1.0-beta.4.4`, with an asset named `ADS-B-Platform-Beta-4.4-Setup.zip`. It ignores drafts, test branches, unrelated versions and older releases.
- It verifies the size and SHA-256 digest from the GitHub release API before unpacking. This relies on GitHub and the publishing account. There is no separate publisher signature.
- It reads the explicit program list from the setup archive, checks archive paths, validates the version and prepares a dashboard under a temporary home. If a copy of the offline test decoder is installed, the updater preserves it together with its source and notices.
- After the checks, a single replacement switches the current program. The previous version stays on disk, with a fingerprint checked before rollback. The receiver still needs a restart and a live check.

## Offline rehearsal

The timed test creates a disposable copy, simulates a newer build, rejects a corrupted download, stages the test update, restores the original copy and verifies example settings and recordings. A passing result covers the local update process. No public release is fetched or published by the rehearsal.
