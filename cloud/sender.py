#!/usr/bin/env python3
"""Send status to a private ADS-B cloud monitor using one outbound SSH session.

Use a dedicated, restricted receiver key. Verify and save the server host key
in the receiver account's known_hosts before starting unattended operation.
Only the three values in packet() leave this script. readsb is optional.
"""
import argparse
import ipaddress
import json
import os
from pathlib import Path
import re
import select
import signal
import stat
import subprocess
import sys
import threading
import time

PERIOD = 5.0
MAX_BYTES = 8 * 1024 * 1024
MAX_RETRY = 60
REPLY = b'OK\n'


def command(server, identity):
    address = ipaddress.IPv4Address(server)
    if not address.is_global or address.is_multicast:
        raise ValueError('Use the public IPv4 address of your cloud VM.')
    key = Path(identity).expanduser().absolute()
    info = key.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
            or info.st_mode & 0o077 or not info.st_size):
        raise ValueError('Use a dedicated private key owned and readable only by this user (mode 600).')
    # Ignore inherited ssh_config, agents, existing multiplexers and forwardings.
    return ['ssh', '-F', '/dev/null', '-T', '-o', 'BatchMode=yes',
            '-o', 'StrictHostKeyChecking=yes', '-o', 'UpdateHostKeys=no',
            '-o', 'IdentityAgent=none', '-o', 'IdentitiesOnly=yes',
            '-o', 'PreferredAuthentications=publickey', '-o', 'ForwardAgent=no',
            '-o', 'ClearAllForwardings=yes', '-o', 'ForwardX11=no',
            '-o', 'ConnectTimeout=8', '-o', 'ConnectionAttempts=1',
            '-i', str(key), 'ubuntu@' + str(address), 'adsb-pulse']


def decoder(path, now):
    if path is None:
        return None, None
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as src:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return False, None
            data = src.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            return False, None
        doc = json.loads(data)
        if not isinstance(doc, dict) or not isinstance(doc.get('aircraft'), list):
            return False, None
        stamp = doc.get('now')
        if type(stamp) not in (float, int) or not now - 15 <= stamp <= now + 5:
            return False, None
        max_age = 60 - max(0, now - stamp)
        fresh = set()
        for row in doc['aircraft']:
            if not isinstance(row, dict):
                continue
            age, code = row.get('seen'), row.get('hex')
            if (type(age) in (float, int) and 0 <= age <= max_age
                    and isinstance(code, str) and re.fullmatch(r'~?[a-fA-F0-9]{6}', code)):
                fresh.add(code.lower())
                if len(fresh) == 10000:
                    break
        return True, len(fresh)
    except (OSError, ValueError, RecursionError):
        return False, None


def packet(path, rtt_ms):
    healthy, count = decoder(path, time.time())
    obj = dict(rtt_ms=rtt_ms, healthy=healthy, aircraft=count)
    return json.dumps(obj, separators=(',', ':'), allow_nan=False).encode('ascii') + b'\n'


def acknowledge(fd, stop, deadline):
    # A partial line cannot keep the receiver blocked indefinitely.
    data = b''
    while not stop.is_set():
        left = deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError('Heartbeat acknowledgment timed out.')
        if select.select([fd], [], [], min(.25, left))[0]:
            part = os.read(fd, 4)
            if not part or not REPLY.startswith(data + part):
                raise ConnectionError('No valid acknowledgment. Check SSH access and receiver pairing.')
            data += part
            if data == REPLY:
                return True
    return False


def session(argv, readsb, stop, once=False):
    ssh = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
    try:
        rtt = None
        warmup = True
        while not stop.is_set():
            line = packet(readsb, rtt)
            start = time.monotonic()
            if ssh.stdin.write(line) != len(line):
                raise ConnectionError('Incomplete SSH write.')
            deadline = start + (12 if warmup else PERIOD)
            if not acknowledge(ssh.stdout.fileno(), stop, deadline):
                break
            if warmup:
                # The opening exchange includes SSH connection and authentication.
                print('PASS - Cloud monitor acknowledged the heartbeat.', flush=True)
                if readsb is not None and not json.loads(line)['healthy']:
                    print('Decoder data unavailable or stale. Check the readsb file.', flush=True)
                if once:
                    return
                warmup = False
            else:
                rtt = round((time.monotonic() - start) * 1000)
            stop.wait(max(0, start + PERIOD - time.monotonic()))
    finally:
        ssh.stdin.close()
        ssh.stdout.close()
        if ssh.poll() is None:
            ssh.terminate()
        try:
            ssh.wait(timeout=2)
        except subprocess.TimeoutExpired:
            ssh.kill()
            ssh.wait()


def run(argv, readsb, stop, once=False):
    retry = 5
    while not stop.is_set():
        start = time.monotonic()
        try:
            session(argv, readsb, stop, once)
            return 0
        except OSError as exc:
            if stop.is_set():
                break
            print('Cloud check failed.', exc, file=sys.stderr, flush=True)
            if once or isinstance(exc, FileNotFoundError):
                return 1
            if time.monotonic() - start >= 30:
                retry = 5
            print(f'Retrying in {retry} seconds.', file=sys.stderr, flush=True)
            stop.wait(retry)
            retry = min(MAX_RETRY, 2 * retry)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--server', required=True, help='Public IPv4 address of your VM')
    parser.add_argument('--identity', required=True, help='Dedicated receiver private key')
    parser.add_argument('--readsb', type=Path, help='Optional local aircraft.json for health and count')
    parser.add_argument('--once', action='store_true', help='Send one heartbeat and exit')
    args = parser.parse_args()
    try:
        argv = command(args.server, args.identity)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    return run(argv, args.readsb, stop, args.once)


if __name__ == '__main__':
    sys.exit(main())
