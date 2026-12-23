# Community Sharing in the Beta 4.3 Pi image

This test image connects to `adsbplatform.duckdns.org:48479` over HTTPS if you save the sharing option. The card includes the relay’s public certificate. The current public Beta 2 has no community sender.

## What you choose at setup

**Community Sharing** is option 7 in the **Feeder networks** list. It is the only box checked on a fresh form. Clear it to leave the built-in sender off. You can choose other networks independently or clear all boxes and keep every local feature. Sharing starts only after you save with Community Sharing checked. A missing checkbox leaves the sender off. No existing receiver is enrolled by this change.

If you keep option 7 checked, choose a nickname such as `Skywatch_7`. Use 3–24 letters (A–Z, a–z), digits, underscores or hyphens, starting with a letter or digit. Avoid your login, password, address and location. The maintainer sees this name in the private dashboard’s receiver list. Reusing a name can link your uploads across restarts. Names are unverified and can be reused by others.

On a configured card, run any of these commands directly on the Pi.

| Action | Command |
| --- | --- |
| Check the setting and process | `sudo adsb-sharing status` |
| Stop sending and keep it off after reboot | `sudo adsb-sharing off` |
| Choose or change your username and confirm sharing | `sudo adsb-sharing on` |

The community sender operates separately from optional third-party feeders. It reads the decoder’s existing local Beast stream and has no dashboard login or ability to read traffic from the project relay.

## What leaves your receiver

After each 15-second window, the sender selects up to two original messages for each aircraft. It keeps the latest identification and the latest other direct frame, up to 1,024 messages per batch. It skips marked MLAT, rebroadcast frames and messages that fail the parity check. Each sample has the UTC time when your computer read it, in microseconds, and the 14 original radio bytes. Missed windows are discarded.

Both the ticket and the upload carry your chosen username and a random sender label. The sender creates a new label on every restart so simultaneous receivers using the same name can appear separately. Previously approved cards with no chosen name keep sending unlabeled until you choose a username. Turning sharing off removes the saved name.

Your antenna coordinates, station settings, hardware clock, signal level, operating system login and feeder keys are excluded. Aircraft broadcasts may encode aircraft positions. The coverage area can be inferred from patterns and the relay sees the incoming network address. The service uses a temporary rate limit, keeps the latest 20 recent samples per aircraft per feed in memory and removes tracks after 90 seconds without a report. The maintainer can view individual feeds or combined aircraft. Shared reports remain separate from the maintainer's local records and outgoing feeders.

## Preparing the next image

The maintainer runs `python3 image/prepare_relay.py HOSTNAME PUBLIC_CERTIFICATE.txt` from outside the receiving network. Use only the certificate exported by the shop installer. The command checks the live TLS identity and the health response on TCP 48479 before writing `image/relay-public.json`. No DNS account token or private key is needed. Check the hostname and certificate in the generated file before adding it to the next test build.

Each sender validates the project relay certificate at both steps. It requests a short-lived upload ticket for the batch digest, then submits the corresponding radio data. A ticket prevents replay of that request. It does not verify the origin of a radio broadcast. An expired or changed certificate stops uploads until the image or trust configuration is updated.

Before release, test first boot with none, one and multiple networks selected, including combinations with and without Community Sharing. Check withdrawal after a reboot, a real upload, the personal dashboard and the separate network feeders. Share the purpose, recipient, frequency and privacy information in the release notes.
