# Try a recorded flight on your computer

The demo runs in a browser with two simulated aircraft and ten minutes of data. It needs Python 3.11 or newer. No receiver, account or extra Python packages are necessary.

1. Download the [beta 2 source ZIP](https://github.com/Jordan-Becker/ADS-B_Platform/archive/refs/tags/v0.1.0-beta.2.zip) and extract it.
2. Open a terminal in the folder containing `README.md` and `tools`.
3. Run the command for your system and open the local address it prints. Leave the terminal open while you explore.

**Windows Command Prompt**

```bat
py -3 -B tools\demo.py
```

**Linux or macOS**

```sh
python3 -B tools/demo.py
```

## Explore the sample

- **Playback** opens with TEST124 selected. Press **Play** and follow the trail.
- **Events** shows a simulated priority indication. Expand **Recorded samples** to see when it appeared and cleared. A priority indication alone cannot tell you why it was sent.
- **Export** has the flight and time window filled in. Choose **Download flight ZIP**, extract it and open `report.html` offline.

The demo runs only on your computer and uses a temporary directory. Overview has a placeholder for the live map. Feeder networks are disconnected. Press **Ctrl+C** in the terminal to stop.

[Help with the demo](troubleshooting/README.md) · [Back to the project](../README.md)
