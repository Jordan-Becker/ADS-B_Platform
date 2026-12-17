# Shared traffic preview

This branch prepares a future card image. The current public beta 2 has no community sender. This preview contains no live hostname, certificate, shop address, dashboard access or private keys. Its sender cannot upload anything without a configured destination.

## What you choose at setup

**Share aircraft messages** is preselected and the save button names the action. **Keep my data local** disables the sender and leaves every local feature available. The choice takes effect only after a successful setup. A missing choice leaves the sender off. No existing receiver is enrolled by this change.

On a configured card, run any of these commands directly on the Pi.

| Action | Command |
| --- | --- |
| Check the setting and process | `sudo adsb-sharing status` |
| Stop sending and keep it off after reboot | `sudo adsb-sharing off` |
| Review the destination and enable sharing | `sudo adsb-sharing on` |

The community sender operates separately from optional third-party feeders. It reads the decoder’s existing local Beast stream and has no dashboard login or ability to read traffic from the project relay.

## What leaves your receiver

After each 15-second window, the sender selects up to two original messages for each aircraft. It keeps the latest identification and the latest other direct frame, up to 1,024 messages per batch. It skips marked MLAT, rebroadcast frames and messages that fail the parity check. Each sample has the UTC time when your computer read it, in microseconds, and the 14 original radio bytes. Missed windows are discarded.

Your antenna coordinates, station settings, hardware clock, signal level, usernames and feeder keys are excluded. Aircraft broadcasts may encode aircraft positions. The coverage area can be inferred from patterns and the relay sees the incoming network address. The service uses a temporary rate limit, keeps the latest 20 recent samples per aircraft in memory and removes tracks after 90 seconds without a report. The project maintainer’s dashboard groups the samples by aircraft address and labels them unverified. They stay separate from its local receiver, history and outgoing feeders.

## Preparing the next image

The maintainer runs `python3 image/prepare_relay.py HOSTNAME PUBLIC_CERTIFICATE.txt` from outside the receiving network. Use only the certificate exported by the shop installer. The command checks the live TLS identity and the health response on TCP 48479 before writing `image/relay-public.json`. No DNS account token or private key is needed. Check the hostname and certificate in the generated file before adding it to the next test build.

Each sender validates the project relay certificate at both steps. It requests a short-lived upload ticket for the batch digest, then submits the corresponding radio data. A ticket prevents replay of that request. It does not verify the origin of a radio broadcast. An expired or changed certificate stops uploads until the image or trust configuration is updated.

Before release, test both first-boot choices, withdrawal after a reboot, a real upload, the personal dashboard and the separate network feeders. Share the purpose, recipient, frequency and privacy information in the release notes.
