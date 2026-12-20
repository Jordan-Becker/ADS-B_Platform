# ADS-B Platform · Beta 4.2 test branch

Track aircraft, replay flights and inspect their original 1090 MHz radio messages. One RTL-SDR can supply several local feeder clients at once.

**Beta 4.2 is in testing.** The test builds below need confirmation on a real receiver. [Beta 4.1](https://github.com/Jordan-Becker/ADS-B_Platform/releases/tag/v0.1.0-beta.4.1) remains available as a separate prerelease.

## Choose a test

Sign in to GitHub and extract the matching ZIP. The first two rows use the same packages. The Windows launcher starts the Linux receiver inside WSL 2.

| System | Download | First step |
| --- | --- | --- |
| Windows with WSL 2 | [Intel or AMD](https://github.com/Jordan-Becker/ADS-B_Platform/actions/runs/50682962693/artifacts/17389395683) · [ARM64](https://github.com/Jordan-Becker/ADS-B_Platform/actions/runs/50682962693/artifacts/17388084674) | Choose x86-64 for Intel or AMD, ARM64 for Windows on ARM |
| 64-bit Debian or Ubuntu | [Intel or AMD](https://github.com/Jordan-Becker/ADS-B_Platform/actions/runs/50682962693/artifacts/17389395683) · [ARM64](https://github.com/Jordan-Becker/ADS-B_Platform/actions/runs/50682962693/artifacts/17388084674) | Choose the package for your CPU |
| Raspberry Pi 3 B+ | [Pi 3 B+ image](https://github.com/Jordan-Becker/ADS-B_Platform/actions/runs/50682743527/artifacts/17388129969) | Read [the card instructions](image/README.md) and use a spare microSD card |

These build links expire in January 2027. See [Linux and Windows checks](https://github.com/Jordan-Becker/ADS-B_Platform/actions/runs/50682962693) and [Pi build checks](https://github.com/Jordan-Becker/ADS-B_Platform/actions/runs/50682743527) for the exact revisions and logs.

### Try it without a radio

Save the extracted command file in Downloads. To run three minutes each on Ubuntu and Debian in Windows Command Prompt, use the following command.

```cmd
"%USERPROFILE%\Downloads\ADS-B-Beta4-2.cmd" compare Ubuntu Debian
```

With only Ubuntu installed, use `quick Ubuntu` instead of `compare Ubuntu Debian`. On native Linux, run `python3 ADS-B-Beta4-2.py quick` in the extracted folder. Open the printed dashboard address. Look for 500 simulated aircraft, recordings in Playback and a final **PASS**. Test traffic stays on your computer.

### Connect a real receiver

On Debian or Ubuntu, connect one supported RTL-SDR and an antenna. Run the following command from the extracted folder.

```sh
python3 ADS-B-Beta4-2.py wizard
```

Choose **4** to check USB access, **5** to plan optional feeders, then **1** for direct USB or **2** for existing readsb. Each choice is a separate visit to the wizard. Stop an earlier session before installing an upgrade. See [Linux setup](linux/README.md) and [six feeder guides](docs/feeding.md).

The Pi first-boot page preselects community sharing. Select **Keep my data local** before saving to decline. Review [what gets shared](image/COMMUNITY.md). Linux USB sharing requires an explicit choice. Sharing with this project is separate from third-party feeder accounts.

## What to check

- Open **Receiver checks** to distinguish direct reception from simulated traffic. Look for continuing local samples, a full day of operation and reception after restarting Linux.
- **Spotting** includes a watchlist and 42 aircraft cards. Real type matches need local aircraft metadata.
- **Playback and Records** show flight trails, original messages, daily reports and evidence for altitude and speed records.
- **Coverage, Trends and System** show reception by altitude, observed gain performance and feeder reliability.

I am still developing this project. Some code and documentation were generated with AI assistance. Please [report a problem or suggest a change](https://github.com/Jordan-Becker/ADS-B_Platform/issues). Include your OS, receiver model, test mode and what happened. Leave out coordinates, station codes, keys and raw messages.

[Component licenses](docs/component-licenses.md) · [Changes](CHANGELOG.md) · [MIT license](LICENSE)
