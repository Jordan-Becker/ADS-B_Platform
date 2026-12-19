# ADS-B Platform · Beta 4 Test 2

Watch nearby aircraft, replay recorded flights and inspect the original 1090 MHz radio messages. This Linux preview runs on Debian and Ubuntu. You can try all nine dashboard tabs in Ubuntu on WSL 2 without an SDR.

**This branch is under development.** The test uses simulated traffic. Physical USB reception and startup after a real reboot still need hardware testing. The [Raspberry Pi image](https://github.com/tashkb-pixel/ADS-B_Platform/tree/pi3-image-test) and [published releases](https://github.com/tashkb-pixel/ADS-B_Platform/releases) are separate downloads.

## Test the receiver

Sign in to GitHub and open a [successful Beta 4 run](https://github.com/tashkb-pixel/ADS-B_Platform/actions/workflows/beta4.yml?query=branch%3Abeta4-linux-test). Under **Artifacts**, download and extract **ADS-B-Beta4-Test2-x86-64** for Intel or AMD computers, or **ADS-B-Beta4-Test2-ARM64** for a 64-bit ARM computer. Test downloads expire after 14 days.

| System | One-hour test | Three-minute check |
| --- | --- | --- |
| Windows Command Prompt with Ubuntu WSL 2 | `ADS-B-Beta4-Test2.cmd` | `ADS-B-Beta4-Test2.cmd quick` |
| Native Linux | `python3 ADS-B-Beta4-Test2.py soak` | `python3 ADS-B-Beta4-Test2.py quick` |

Run the command from the extracted folder. Keep the computer awake and open the local dashboard URL printed in the terminal. The test sends 500 synthetic aircraft through readsb and checks the recorder, event monitor, playback files, memory use and recovery from a stopped collector. It also rehearses the setup wizard and checks user-service recovery where available. The test requires no administrator access. Test data stays local.

A report appears next to the Windows launcher when the run ends, or use **Download test report**. Select **Stop test** to close the session. Stopping early saves a partial report.

[Linux setup, privacy and troubleshooting](linux/README.md) · [Feeding multiple networks](https://github.com/tashkb-pixel/ADS-B_Platform/blob/main/docs/feeding.md) · [License](LICENSE)

## Feedback

I’m actively working on this project. Some code and documentation were generated with AI assistance. Try it out and [open an issue](https://github.com/tashkb-pixel/ADS-B_Platform/issues) if you find a bug or have a suggestion. Include what you tried and what happened. Review the test report before sharing it. Keep station settings, credentials and private logs out of public issues.
