**Initial source beta with a local dashboard demo.** Download the attached **ADS-B-Platform-v0.1.0-beta.1-source.zip** and extract it. This is application source for testing. The bootable Raspberry Pi image is still in development.

### Try it without a receiver

With Python 3.11 or newer, open a terminal in the extracted folder containing README.md.

- On Windows, run `py -3 -B tools\demo.py`.
- On Linux or macOS, run `python3 -B tools/demo.py`.

Open the address printed by the command. Press **Play** to follow TEST124, inspect **Events → Recorded samples**, then try **Export → Download flight ZIP** with the prefilled values. The ZIP contains an offline report, track CSV, radio CSV and JSON observations. Press **Ctrl+C** in the terminal to stop the demo.

### What to test

Try the nine dashboard pages, zoom and pan in Playback, and check that the exported report shows the selected flight. The demo uses synthetic traffic, a coordinate grid and a placeholder for the live tar1090 map. It runs on the local computer and leaves receiver services alone.

Python and JavaScript checks cover recording, recovery, station settings, event handling, aircraft symbols and the local demo. Browser checks used simulated data at phone and desktop widths. Hardware, live feeder connections and a fresh Raspberry Pi installation still need testing. Keep existing stations on their current installations.

[Report a problem](https://github.com/Jordan-Becker/ADS-B_Platform/issues) with your operating system, browser, Python version and steps to reproduce. Please omit station identifiers, position, logs with account details and real recordings.
