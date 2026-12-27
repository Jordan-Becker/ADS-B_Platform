# Beta 4.5 · Cloudflare receiver monitor

Watch up to three receivers from a password-protected page on `workers.dev`. Each paired device checks in every five seconds over outbound HTTPS. The monitor stays reachable when the shop is offline. The existing aircraft dashboards, recordings and DNS stay where they are.

## Windows setup

Use Windows 11 x64 with an individual Windows account and a Cloudflare Free account. The wizard downloads a portable, checksum-verified Node.js distribution and the pinned Wrangler CLI to your local profile. No administrator privileges or WSL are needed.

1. Run `ADS-B-Cloudflare-45.cmd setup` in Command Prompt. Confirm with **Y**. Approve Cloudflare’s Wrangler login in your browser if requested. Choose an available workers.dev name if prompted. Keep the account on Workers Free.
2. Wait for **Worker verified**. Press **C** to copy the monitor password. Paste it into the new sign-in page and clear your clipboard. Keep a private copy in a password manager. Use `open` with the same launcher to retrieve it on the same Windows profile.
3. Select **Start browser test**. Look for **Browser-test** online and a round-trip time after a second check-in. Stop it and wait about 45 seconds for the offline state. Restart the test to see recovery. The separate demo never enters live history.
4. Optional, after testing, run `ADS-B-Cloudflare-45.cmd pair`. Choose an unused slot, decide whether to include decoder health and count, and enter the SSH destination and port for your own device. Confirm before installing. The Pi needs Python 3.9+, systemd with LoadCredential support, working DNS and HTTPS, and non-interactive sudo. Windows needs OpenSSH Client. Check the selected receiver on the page before closing the command window.

## What the numbers mean

- **Latency** measures the previous HTTPS request and response, including processing at the Worker. The first reading can be blank. This does not measure radio delay.
- **Offline** starts after 30 seconds without a check-in. Loss of power, internet or the sender service can all look alike. The receiver retries with backoff after errors.
- **Unknown** marks monitoring gaps. A scheduled job checks the monitor every minute. If both it and all senders go silent for over 150 seconds, availability is unknown during the gap. Allow up to 30 seconds for a receiver to reconnect after monitoring resumes.
- Choose one hour, one day or seven days. History rolls off after seven days. The latest 32 incident intervals are listed. Browser-test stays in history after you stop it, so choose the individual receiver to see its uptime.

## Privacy and limits

Only the owner password can open the history. Separate random keys allow sending for each slot. Windows protects the generated credentials using the current profile under `%LOCALAPPDATA%\ADSBPlatform\Monitor45`. Keep that directory private. Cloudflare sees client IP addresses as the HTTPS provider. The application stores receiver labels, times, availability and latency, with optional decoder health and aircraft count. It does not send or store aircraft identifiers, messages or antenna coordinates.

One continuously connected receiver sends 17,280 requests a day. Three and an active browser test together send 69,120. Add 1,440 scheduled checks, page views, login, sessions, retries and one refresh every 15 seconds per visible tab. The Free plan limits apply across the account. Check [Workers limits](https://developers.cloudflare.com/workers/platform/limits/) and [D1 usage](https://developers.cloudflare.com/d1/platform/pricing/) before adding more traffic. Exhausted limits can interrupt monitoring.

## Maintenance

- `verify` checks the saved Worker's identity and confirms anonymous history requests are blocked. Only a signed-in test confirms D1 writes.
- `setup` reuses the generated name and credentials in this Windows profile. Use the same Cloudflare account. It can replace edits made directly in the Cloudflare editor.
- `remove` stops and removes this launcher’s sender from a selected Pi. It does not delete cloud history or revoke the token. To retire the monitor, remove each sender and delete the matching Worker and D1 database in Cloudflare. Keep the local profile until finished.
- To build from source, run `python package.py` here with Node.js 24 and Python 3.11+. Run `node --test test-*.mjs`, `python -m unittest` on Linux and `python test-browser.py` with Playwright and Chromium. The launcher’s `check` performs an offline Windows self-test. The `trial` command also downloads tools and performs a Wrangler dry run. Neither deploys to a live account.
