# Beta 4.5 Test 1 · Private cloud monitor

Keep an independent uptime record while the shop is offline. The server tracks the last check-in, round-trip latency, outages and time without monitoring. It runs separately from the 4.4 receiver. The development branch does not change your existing release, hostname or router.

**Scope.** One owner manages the VM over SSH. Select an individual receiver or all paired receivers. The server stores up to seven days of monitoring history. Raw messages, antenna coordinates, aircraft identifiers, flight recordings and feeder credentials stay off this monitor. The VM sees connection addresses. The public multi-owner dashboard and migration of the shop relay are future work.

## Set up from Windows

Use the supplied **ADS-B-Cloud-45.cmd** in Downloads. To build your own copy from this branch, run `python3 -I -B cloud/package.py dist` on Linux or `py -3 cloud\package.py dist` on Windows, then copy the CMD from dist to Downloads. Windows needs its built-in OpenSSH Client and PowerShell. WSL is optional.

### 1. Create the login key

In Windows Command Prompt run the following line.

```cmd
"%USERPROFILE%\Downloads\ADS-B-Cloud-45.cmd" key
```

Choose a passphrase and keep it somewhere safe. The command offers to copy your public key. Use only the public key ending in **.pub** in Oracle. Keep the private file at `%USERPROFILE%\.ssh\adsb-oracle` on your computer and back it up privately. Running the key command again reuses the same files.

### 2. Create a separate VM

1. Open [Oracle Cloud Free Tier](https://www.oracle.com/cloud/free/). Choose the home region carefully. It is permanent. Stay on the free account. Account verification may require a temporary card authorization.
2. Review [Always Free resources](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm) and any usage already in the account. Use only eligible resources in the home region. Trial credits expire and free capacity varies. Oracle may reclaim idle instances.
3. In **Networking → Virtual cloud networks**, create a dedicated VCN with internet connectivity using the wizard. Use its public subnet. For that subnet, edit the SSH ingress rule in the associated security list. Set the source to your current home public IPv4 address with `/32` appended, TCP destination port **22**, any source port. Remove broader SSH permissions on this new network. Avoid changing any shared network. If your public address changes, edit this rule in the Oracle console.
4. In **Compute → Instances → Create instance**, name it `adsb-monitor`. Choose the regular Canonical Ubuntu 24.04 LTS platform image matching the processor. Use **VM.Standard.A1.Flex** with **1 OCPU and 6 GB**. If capacity is unavailable, try another availability domain or an eligible **VM.Standard.E2.1.Micro** with the AMD Ubuntu image for a small test.
5. Choose the new VCN, public subnet and automatically assigned public IPv4. Leave IPv6 off for this test. Under SSH keys choose **Paste public keys** or **Upload public key files** and supply the .pub key from step 1. Keep the default boot disk, no extra volumes or optional paid resources. Review [instance settings](https://docs.oracle.com/en-us/iaas/Content/Compute/Tasks/launchinginstance.htm) and stop before creating if you see an unexpected charge or cannot confirm free eligibility.
6. When the instance says **Running**, note the public IPv4 address. Allow first boot to finish. Under **OS Management** or **Resources**, [view the console history](https://docs.oracle.com/en-us/iaas/Content/Compute/Tasks/displayingconsole-capturing.htm). Look for the SSH host key fingerprints in the boot output. You may need to create a console connection first. Compare the ED25519 SHA256 host fingerprint with the Windows SSH prompt. If missing or different, stop and verify it independently. This fingerprint belongs to the VM, separate from the key you created on your laptop.

### 3. Install and check

```cmd
"%USERPROFILE%\Downloads\ADS-B-Cloud-45.cmd" install
```

Enter the VM's public IPv4, type **INSTALL** and verify the SSH host key. Enter the key passphrase if asked. Installation uses Python 3 and systemd already on the VM. It enables lingering for the ubuntu account so its user services can continue after logout and start at boot. The program and database live in `~/.local/share/adsb-cloud-45`. No firewall edits, DNS edits, APT installs or Raspberry Pi changes occur. The launcher checks the embedded package hash before running it. Only use a trusted copy.

Look for **PASS - Beta 4.5 cloud monitor installed** and **Dashboard-ready**. Keep Command Prompt open while viewing [the private dashboard](http://127.0.0.1:8745/). Port 8745 stays on loopback. Do not publish it on the internet.

- **Try demo** shows three example receivers with a monitoring gap. Return to live to exit. Demo data never enters the database.
- **Start browser test** adds a real station named **Browser-test**. Keep this tab awake. Wait 15 seconds for round-trip samples. Stop the test and wait 35 seconds to see the station go offline. Start again to see recovery. Closing the browser also stops browser check-ins.
- Closing the SSH window closes the viewer. The VM service keeps running. To reconnect run the same CMD with **open** instead of **install**. Use **status** to check the running service. Each connection prompts for the VM address.

### Understanding the charts

Each enrolled sender checks in every five seconds on a healthy link. Round trip measures the elapsed application exchange through SSH. A station becomes offline after 30 seconds without a check-in. A fresh connection with stale decoder data is a separate receiver fault. Power loss and lost internet can both interrupt check-ins.

The VM records its own clock every five seconds. A monitoring gap over 15 seconds leaves unknown time. After a gap, allow up to 30 seconds for check-ins. The dashboard withholds the overall percentage for incomplete windows. History begins at first enrollment. Hour, day and week views group average latency and link availability in 10-second, four-minute and 30-minute buckets. Recent incident lists keep the latest 32 entries. A station ages out after a week without a check-in.

## Optional Linux sender for your own receiver

Set this up separately after the browser test. Never give another receiver your VM login key. Use a dedicated key per receiver, even if the machines belong to the same person. This preview is for machines you administer.

1. Allow the receiver's public IPv4 /32 as an additional SSH source on the VM. Copy `cloud/sender.py` to the Linux account that will run it. It needs Python 3.10 or later and OpenSSH.
2. Create a dedicated key on the receiver with `ssh-keygen -t ed25519 -f ~/.ssh/adsb-cloud-receiver`. For unattended mode this dedicated key needs an empty passphrase and mode 600. Keep the private file on that machine. Use only the matching public line in the next step.
3. In the VM's ubuntu account, append **one restricted line** to `~/.ssh/authorized_keys`. Preserve all existing lines. Replace the sample name and the public key placeholder. Never install the receiver key as an unrestricted login. Choose a unique name starting with a letter or digit, up to 32 letters, digits, hyphens or underscores. Browser-test is reserved.

```text
restrict,command="/usr/bin/python3 -I -B /home/ubuntu/.local/share/adsb-cloud-45/app.pyz stream MyReceiver" ssh-ed25519 REPLACE_WITH_PUBLIC_KEY_DATA
```

4. On the receiver, verify the VM's ED25519 host key against the previously verified console fingerprint. Use the command below with the real IP to save the verified host identity. This interactive check sends no measurements. The restricted session can end immediately when stdin closes.

```sh
ssh -F /dev/null -T -o IdentitiesOnly=yes -o HostKeyAlgorithms=ssh-ed25519 -i ~/.ssh/adsb-cloud-receiver ubuntu@VM_IP adsb-pulse </dev/null
```

5. From the sender directory, substitute the VM's public IPv4 below. Leave the terminal open. Add `--readsb /run/readsb/aircraft.json` to include decoder freshness and a count of aircraft seen in the last minute. Add `--once` for a single check. A background service for the receiver is separate from VM installation.

```sh
python3 -I -B sender.py --server VM_IP --identity ~/.ssh/adsb-cloud-receiver
```

To stop reporting, stop the sender and remove only its restricted key entry from the VM. Key removal blocks new sessions. Close existing sessions too. To stop the cloud monitor run `systemctl --user disable --now adsb-cloud-45.service` on the VM. Keep the history file private. If lingering was previously off and no other user services need it, restore that setting with `sudo loginctl disable-linger ubuntu`. Stopping the monitor does not remove Oracle resources.

## Development checks

Run as a non-root Linux user in the project root.

```sh
python3 -B -m unittest discover -s cloud
node cloud/test_ui.js
python3 -I -B cloud/package.py dist
python3 -I -B dist/app.pyz self-test
```
