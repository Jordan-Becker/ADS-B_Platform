# ADS-B Platform · Beta 4 RC1

Watch nearby aircraft, replay a flight and inspect the 1090 MHz messages behind each track. You can test the Linux receiver on Windows with WSL 2, using simulated traffic and the real readsb decoder. No antenna or USB radio is required for the test.

**Release candidate for Linux and WSL.** Testing is in progress. Physical USB reception and unattended startup after a real reboot still need verification. For the separate Raspberry Pi disk image, see [Raspberry Pi releases](https://github.com/tashkb-pixel/ADS-B_Platform/releases/tag/v0.1.0-beta.2).

## Try it

[Download Beta 4 RC1](https://github.com/tashkb-pixel/ADS-B_Platform/releases/tag/v0.1.0-beta.4-rc1). On Windows, use the updated WSL command file for your CPU. For native Linux, use the Python file on Intel or AMD, or extract the ARM64 ZIP on ARM64.

From the download or extracted folder, run one of these commands as a regular user. Stop any earlier Beta 4 session first.

| Test | Command |
| --- | --- |
| Windows Command Prompt, Ubuntu on WSL 2 | `ADS-B-Beta4-RC1-WSL.cmd quick Ubuntu` |
| Windows Command Prompt, two installed distributions | `ADS-B-Beta4-RC1-WSL.cmd compare Ubuntu Debian` |
| Native 64-bit Linux | `python3 ADS-B-Beta4-RC1.py quick` |

**Quick** takes three minutes. **Soak** takes one hour. Open the dashboard address printed in the terminal. Each test runs 500 simulated aircraft through the decoder and checks recording, playback, event detection and recovery after a planned collector restart. The receiver test stays local and sharing stays off.

**Compare** runs two quick tests in sequence and closes each test automatically. The launcher saves one JSON report per run beside the command file. A missing systemd user manager skips the service restart check. A failed or interrupted run cannot pass the comparison.

[WSL setup and Linux guide](linux/README.md) · [RC1 changes](CHANGELOG.md) · [Feeding multiple networks](https://github.com/tashkb-pixel/ADS-B_Platform/blob/main/docs/feeding.md) · [License](LICENSE)

## Feedback

I’m actively working on this project. Some code and documentation were generated with AI assistance. Try the candidate and [open an issue](https://github.com/tashkb-pixel/ADS-B_Platform/issues) with your distribution, test mode and what happened. Review any report before sharing it. Keep station settings, credentials and private logs out of public issues.
