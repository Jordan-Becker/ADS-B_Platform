# Beta 4.5 · Cloudflare receiver monitor

Receivers send outbound HTTPS check-ins to a Worker with D1 storage. The password-protected monitor stays available when the station loses power. The dashboard, recordings and DNS stay where they are.

**Community participants** only need the [Linux or WSL receiver](../linux/README.md). Confirm the listing option to enroll through the upgraded community relay. It forwards a receiver ID, display name and key digest. The receiver sends timings, decoder health and aircraft count directly to the Worker. Listed users see a summary for other listed receivers. Choosing to leave stops checks and queues removal through the relay.

**Monitor operators** can pair three manual receiver slots, run a browser test and use up to 16 automatic slots with a separately configured trusted enrollment bridge. The Windows wizard sets up the Worker and supports manual pairing. Keep the bridge credential private.

## Windows setup

Use Windows 11 x64 with an individual Windows account and a Cloudflare Free account. The wizard downloads a portable, checksum-verified Node.js distribution and the pinned Wrangler CLI to your local profile. No administrator privileges or WSL are needed.

1. Run `ADS-B-Cloudflare-45.cmd setup` in Command Prompt. Confirm with **Y**. Approve Cloudflare’s Wrangler login in your browser if requested. Choose an available workers.dev name if prompted. Keep the account on Workers Free.
2. Wait for **Worker verified**. Press **C** to copy the monitor password. Paste it into the new sign-in page and clear your clipboard. Keep a private copy in a password manager. Use `open` with the same launcher to retrieve it on the same Windows profile.
3. Select **Start browser test**. Look for **Browser-test** online and a round-trip time after a second check-in. Stop it and wait for two scheduled check-ins to be missed and refresh. Restart the test to see recovery. The separate demo never enters live history.
4. Optional, after testing, run `ADS-B-Cloudflare-45.cmd pair`. Choose an unused slot, decide whether to include decoder health and count, and enter the SSH destination and port for your own device. Confirm before installing. The Pi needs Python 3.9+, systemd with LoadCredential support, working DNS and HTTPS, and non-interactive sudo. Windows needs OpenSSH Client. Check the selected receiver on the page before closing the command window.

## What the numbers mean

- **Latency** measures the previous HTTPS request and response, including processing at the Worker. The first reading can be blank. This does not measure radio delay.
- **Offline** starts at the second consecutive missed check-in, counting from that deadline. Loss of power, internet or the sender service can all look alike. The receiver retries with backoff after errors.
- **Unknown** marks monitoring gaps. A scheduled job checks the monitor every minute. If both it and all senders go silent for over 150 seconds, availability is unknown during the gap. Two scheduled intervals after monitoring resumes are reserved for recovery.
- Choose one hour, one day or seven days. History rolls off after seven days. The latest 32 incident intervals are listed. Browser-test stays in history after you stop it, so choose the individual receiver to see its uptime.

## Privacy and limits

The web page requires owner sign-in. A separate bridge key authorizes roster changes and summary access. Separate random keys allow sending for each slot. Windows protects the generated credentials using the current profile under `%LOCALAPPDATA%\ADSBPlatform\Monitor45`. Keep that directory private. Cloudflare sees client IP addresses as the HTTPS provider. The application stores receiver labels, times, availability and latency, with optional decoder health and aircraft count. It does not send or store aircraft identifiers, messages or antenna coordinates.

One upgraded receiver checks in every second. Two check in every two seconds each, three every three seconds, and so on. The browser test takes a share while active. Offline senders release their share. Older five-second senders keep their fixed allocation until upgraded. The last promised interval determines the outage deadline.

The target is 86,400 check-ins per UTC day across the fleet. A bridge syncing twice a minute uses another 2,880 requests. Each visible monitor tab refreshing twice a minute uses about 2,880 more. Allow room for 1,440 daily observer ticks, retries and logins. The Free plan limits for Workers requests and D1 writes are daily and shared across the account. This is an operating target, not a hard account quota. Check [Workers limits](https://developers.cloudflare.com/workers/platform/limits/) and [D1 usage](https://developers.cloudflare.com/d1/platform/pricing/). Exhausted limits can interrupt monitoring.

## Maintenance

- `upgrade` updates an existing Test 2 or Test 3 Worker using the same Windows profile and Cloudflare account. It checks the existing credentials and D1 identifier and saves a local copy before deployment. Pair manual slots again to upgrade their senders.
- `verify` checks the saved Worker's identity and confirms anonymous history requests are blocked. Only a signed-in test confirms D1 writes.
- `setup` reuses the generated name and credentials in this Windows profile. Use the same Cloudflare account. It can replace edits made directly in the Cloudflare editor.
- `remove` stops and removes this launcher’s sender from a selected Pi. It does not delete cloud history or revoke the token. To retire the monitor, remove each sender and delete the matching Worker and D1 database in Cloudflare. Keep the local profile until finished.
- To build from source, run `python package.py` here with Node.js 24 and Python 3.11+. Run `node --test test-*.mjs`, `python -m unittest` on Linux and `python test-browser.py` with Playwright and Chromium. The launcher’s `check` performs an offline Windows self-test. The `trial` command also downloads tools and performs a Wrangler dry run. Neither deploys to a live account.
