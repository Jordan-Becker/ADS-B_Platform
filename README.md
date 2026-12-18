# ADS-B Platform · Linux Beta 4 preview

Watch nearby aircraft, replay a recorded flight and inspect the individual radio messages behind it. This branch adds a per-user installer for 64-bit Debian and Ubuntu on x86-64 and ARM64. You can try the dashboard in Ubuntu on WSL 2 without a radio.

**Under development.** This is a test build. Physical RTL-SDR reception on these Linux targets still needs testing. Use the [Pi image branch](https://github.com/tashkb-pixel/ADS-B_Platform/tree/pi3-image-test) for the separate Raspberry Pi preview, or see [published releases](https://github.com/tashkb-pixel/ADS-B_Platform/releases).

## Try it with eight simulated aircraft

1. Sign in to GitHub, open a [successful Beta 4 run](https://github.com/tashkb-pixel/ADS-B_Platform/actions/workflows/beta4.yml?query=branch%3Abeta4-linux-test) and extract **ADS-B-Platform-Beta4-Linux-WSL** under Artifacts. Test downloads expire after 14 days.
2. On Windows, start `ADS-B-Beta4.cmd` from the extracted folder with an existing Ubuntu WSL 2 distribution. On Linux, run `python3 ADS-B-Beta4.py` as your regular user. Both need Python 3.10+ in Linux.
3. Open the URL printed in the terminal. In **Events**, look for TEST124. After the next minute starts, open **Playback** and select an aircraft to see recorded radio messages.

The demo keeps its data local. It requires no administrator access. Select **Stop test** to finish. See the [Linux guide](linux/README.md) for real receivers, optional sharing, uninstall instructions and source builds.

## Feedback

I’m actively working on this project. Some of the code and documentation were generated with AI assistance. Try it out and [open an issue](https://github.com/tashkb-pixel/ADS-B_Platform/issues) if you encounter a bug or have a suggestion. Include what you tried and what happened. The **Download test report** link produces a small JSON file you can review before posting. Keep station settings, credentials and private logs out of public issues.

[Feeding multiple networks](https://github.com/tashkb-pixel/ADS-B_Platform/blob/main/docs/feeding.md) · [License](LICENSE)
