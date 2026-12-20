"""Track the Pi's readsb samples. Only the two milestones survive restarts."""
import json
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'linux'))
from reception import Monitor


def publish(monitor, directory):
    monitor.update()
    # Write only a local status summary in RAM. Never export the boot marker.
    status = {**monitor.status(), 'updated': int(time.time())}
    tmp = directory / 'status.tmp'
    tmp.write_text(json.dumps(status), encoding='ascii')
    os.replace(tmp, directory / 'status.json')


if __name__ == '__main__':
    if sys.argv[1:] not in ([], ['--once']):
        sys.exit('Use --once or run as a service.')
    monitor = Monitor(Path('/run/readsb'), Path('/var/lib/adsb-reception'), 'rtl')
    while True:
        publish(monitor, Path('/run/adsb-reception'))
        if sys.argv[1:]:
            break
        time.sleep(5)
