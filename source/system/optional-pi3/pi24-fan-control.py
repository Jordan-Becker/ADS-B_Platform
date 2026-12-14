#!/usr/bin/python3
"""Optional fan service for the reference Pi 3 B+ installation."""
import argparse
from collections import deque
import fcntl
import json
import os
from contextlib import ExitStack, contextmanager
from pathlib import Path
import re
import select
import signal
import socket
import struct
import subprocess
import sys
import termios
import tempfile
import time

DRIVER = Path('/sys/bus/platform/drivers/gpio-fan')
DEVICES = Path('/sys/bus/platform/devices')
PIN = 26
SECOND_NS = 1_000_000_000
PERIOD_NS = 5_000_000  # 200 Hz
TEMP_HALF_LIFE_S = 15
FAN_ON_MILLI = 50_000  # Initial adaptive target on service start (clamped to 45–60 °C).
FAN_OFF_MILLI = 45_000  # Stop below this filtered temperature.
MIN_RUNNING_DUTY = 50
PI_BIAS_DUTY = 56.0
PI_KP = 9   # Duty percentage points per degree C.
PI_KI = 0.023  # Duty percentage points per degree C per second.
START_BOOST_NS = 2 * SECOND_NS
FULL_COOLING_MILLI = 62_000  # Raw CPU temperature for immediate full fan speed.
DEFAULT_TRIAL = ((25, 90),)
STEPPED_TRIAL = ((30, 90), (40, 30), (50, 30))
SERVICE = 'pi24-fan-control.service'
PROGRAM = Path('/usr/local/sbin/pi24-fan-control')
PRE_PI_BACKUP = Path('/var/backups/pi24-fan-control.before-45c-pi')
UNIT = Path('/etc/systemd/system') / SERVICE
RUNTIME = Path('/run/pi24-fan-control')
GPIO_LOCK = Path('/run/pi24-fan-gpio26.lock')
INSTALL_LOCK = Path('/run/pi24-fan-install.lock')
GPIO_OFF = bytes(64)
GPIO_ON = b'\x01' + bytes(63)
# linux/gpio.h, character-device ABI v1, on ARM Linux. Native fixed-width fields.
CHIP_INFO = struct.Struct('=32s32sI')
LINE_INFO = struct.Struct('=II32s32s')
LINE_REQUEST = struct.Struct('=64II64s32sIi')
GET_CHIP = 0x8044B401
GET_LINE_INFO = 0xC048B402
GET_LINE = 0xC16CB403
SET_VALUES = 0xC040B409


def only(items, description):
    values = list(items)
    if len(values) != 1:
        raise RuntimeError(f'Expected one {description}, found {len(values)}.')
    return values[0]


def find_fan():
    tree = Path('/proc/device-tree')
    if b'Raspberry Pi 3 Model B Plus' not in (tree / 'model').read_bytes():
        raise RuntimeError('This program is for the Raspberry Pi 3 Model B+.')
    symbol = tree / '__symbols__/gpio'
    if symbol.is_file():
        gpio_path = symbol.read_bytes().rstrip(b'\0').decode()
        controller = tree / gpio_path.lstrip('/')
    else:
        controller = only((c.parent for c in tree.rglob('compatible')
                           if b'brcm,bcm2835-gpio' in c.read_bytes().split(b'\0')),
                          'BCM2835 GPIO controller in the device tree')
    phandle = (controller / 'phandle').read_bytes()
    if len(phandle) != 4:
        raise RuntimeError('Unexpected GPIO controller phandle.')
    expected = phandle + struct.pack('>II', PIN, 0)  # active high
    fans = []
    for entry in DRIVER.iterdir():
        node = entry / 'of_node'
        if (node / 'gpios').is_file() and (node / 'gpios').read_bytes() == expected:
            if b'gpio-fan' in (node / 'compatible').read_bytes().split(b'\0'):
                fans.append(entry.name)
    name = only(fans, 'bound active-high GPIO 26 fan')
    if not re.fullmatch(r'[a-zA-Z0-9_.,:@+-]+', name):
        raise RuntimeError('Unexpected platform device name.')
    return name


@contextmanager
def open_fan_chip(name):
    expected = (DEVICES / name / 'of_node/gpios').read_bytes()[:4]
    seen = set()
    candidates = []
    details = []
    # Keep the verified file descriptor open while the fan driver is released.
    with ExitStack() as handles:
        for path in sorted(Path('/dev').glob('gpiochip[0-9]*')):
            chip = handles.enter_context(path.open('rb', buffering=0))
            device_id = os.fstat(chip.fileno()).st_rdev
            if device_id in seen:
                continue  # Another name for the very same kernel device.
            seen.add(device_id)
            info = bytearray(CHIP_INFO.size)
            fcntl.ioctl(chip, GET_CHIP, info)
            _, label, count = CHIP_INFO.unpack(info)
            if label.rstrip(b'\0') != b'pinctrl-bcm2835' or count <= PIN:
                continue

            numbers = f'{os.major(device_id)}:{os.minor(device_id)}'
            sysdev = (Path('/sys/dev/char') / numbers).resolve()
            phandle = next((p.read_bytes() for p in
                            (sysdev / 'of_node/phandle', sysdev.parent / 'of_node/phandle')
                            if p.is_file()), None)
            line = bytearray(LINE_INFO.pack(PIN, 0, b'', b''))
            fcntl.ioctl(chip, GET_LINE_INFO, line)
            _, flags, _, raw_owner = LINE_INFO.unpack(line)
            owner = raw_owner.rstrip(b'\0').decode(errors='replace')
            details.append(f'{path} ({numbers}, DT={phandle.hex() if phandle else "unknown"}, '
                           f'GPIO {PIN} owner={owner or "unclaimed"})')
            if phandle is not None and phandle != expected:
                continue
            # Some drivers publish only the generic consumer name. Accept that
            # weaker evidence only if the device tree identifies the controller.
            owner_matches = owner == name
            if phandle == expected and owner in ('gpio-fan', '', '?'):
                owner_matches = True
            if flags & 1 and owner_matches:  # GPIOLINE_FLAG_KERNEL: line is used.
                candidates.append((chip, owner))

        if len(candidates) > 1:
            candidates = [(chip, owner) for chip, owner in candidates if owner == name]
        if len(candidates) != 1:
            raise RuntimeError(f'Cannot uniquely identify the fan controller for GPIO {PIN}. '
                               + '; '.join(details))
        chip, owner = candidates[0]
        print(f'Using {chip.name} for GPIO {PIN} (owner: {owner or "kernel"}).', flush=True)
        yield chip


def read_temp(path):
    value = int(path.read_text()) / 1000
    if not 0 < value < 60:
        raise RuntimeError(f'CPU sensor reads {value:.1f} °C. Ending the trial.')
    return value


def line_handle(chip, initial=GPIO_OFF, consumer=b'pi24-fan-trial'):
    request = bytearray(LINE_REQUEST.pack(PIN, *([0] * 63), 2, initial, consumer, 1, -1))
    fcntl.ioctl(chip, GET_LINE, request)
    return LINE_REQUEST.unpack(request)[-1]


def sleep_until(deadline_ns):
    remaining = deadline_ns - time.monotonic_ns()
    if remaining > 0:
        time.sleep(remaining / SECOND_NS)


def pulse_cycle(line, origin, deadline, high_ns):
    # Use absolute pulse times, skipping any part of the cycle lost to scheduling.
    now = time.monotonic_ns()
    if now >= deadline:
        return
    cycle_start = now - (now - origin) % PERIOD_NS
    high_end = cycle_start + high_ns
    if now < high_end:
        fcntl.ioctl(line, SET_VALUES, GPIO_ON)
        sleep_until(min(high_end, deadline))
    fcntl.ioctl(line, SET_VALUES, GPIO_OFF)
    sleep_until(min(cycle_start + PERIOD_NS, deadline))


def pulse_trial(line, sensor, stages):
    temp = start_temp = read_temp(sensor)
    termios.tcflush(sys.stdin.fileno(), termios.TCIFLUSH)
    print('Watch the blades. Within 6 seconds of startup, press Enter if they spin continuously. '
          'Press Ctrl+C to stop the trial at any time.', flush=True)
    if len(stages) > 1:
        print('If they only buzz at startup, type n and press Enter within those 6 seconds '
              'to try the next stage immediately.', flush=True)
    print(f'Starting at {stages[0][0]}% duty for {stages[0][1]} seconds, CPU {temp:.1f} °C.', flush=True)
    confirmed = False
    start = stage_start = time.monotonic_ns()
    next_check = start + SECOND_NS // 4
    next_report = start + 10 * SECOND_NS
    for index, (duty_percent, seconds) in enumerate(stages):
        stage_end = stage_start + seconds * SECOND_NS
        high_ns = PERIOD_NS * duty_percent // 100
        if index:
            print(f'{(stage_start - start) / SECOND_NS:.1f} s  Switching to {duty_percent}% duty '
                  f'for {seconds} seconds.', flush=True)
        while (now := time.monotonic_ns()) < stage_end:
            if now >= next_check:
                temp = read_temp(sensor)
                next_check = now + SECOND_NS // 4
            if not confirmed:
                if now - stage_start >= 6 * SECOND_NS:
                    raise RuntimeError(f'No confirmation of startup at {duty_percent}%.')
                if select.select([sys.stdin], [], [], 0)[0]:
                    reply = sys.stdin.readline()
                    if not reply:
                        raise RuntimeError('Terminal closed.')
                    if reply.strip().lower() == 'n':
                        if index + 1 == len(stages):
                            raise RuntimeError(f'Fan did not start at {duty_percent}%.')
                        stage_end = time.monotonic_ns()
                        break
                    if not reply.strip():
                        confirmed = True
                        print('Startup confirmed. Recording CPU temperature every 10 seconds.', flush=True)
            if now >= next_report:
                print(f'{(now - start) / SECOND_NS:.0f} s  CPU {temp:.1f} °C', flush=True)
                next_report += 10 * SECOND_NS
            pulse_cycle(line, stage_start, stage_end, high_ns)
        stage_start = stage_end
    elapsed = (time.monotonic_ns() - start) / SECOND_NS
    temp = read_temp(sensor)
    duty_info = f' at {stages[0][0]}% duty' if len(stages) == 1 else ''
    print(f'Trial finished after {elapsed:.0f} s{duty_info}. '
          f'CPU {start_temp:.1f} → {temp:.1f} °C (change {temp - start_temp:+.1f} °C).', flush=True)


def cpu_sensor():
    return only((z / 'temp' for z in Path('/sys/class/thermal').glob('thermal_zone*')
                 if (z / 'type').read_text().strip() == 'cpu-thermal'), 'CPU thermal zone')


def run_trial(name, stages=DEFAULT_TRIAL):
    if find_fan() != name:
        raise RuntimeError('The original fan driver or device changed.')
    sensor = cpu_sensor()
    read_temp(sensor)
    pwm = only((DEVICES / name).glob('hwmon/hwmon*/pwm1'), 'fan hwmon output')
    if int(pwm.read_text()) != 0:
        raise RuntimeError('Automatic cooling is currently ON. Wait for the blades to stop, then rerun.')
    with open_fan_chip(name) as chip:
        try:
            (DRIVER / 'unbind').write_text(name)
            line = line_handle(chip)
            try:
                pulse_trial(line, sensor, stages)
            finally:
                os.close(line)
        finally:
            linked = DEVICES / name / 'driver'
            if not linked.is_symlink():
                (DRIVER / 'bind').write_text(name)
            if not linked.samefile(DRIVER):
                raise RuntimeError('Could not verify restoration of the original fan driver.')
            print('Original automatic GPIO fan driver is bound again.', flush=True)


@contextmanager
def exclusive(path):
    with path.open('ab') as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError(f'Another fan operation is in progress ({path.name}).') from None
        yield


def sensor_milli(path):
    try:
        value = int(path.read_text())
        return value if 0 < value <= 125_000 else None
    except (OSError, ValueError):
        return None


# Pi24 thermal tuning 62C v1
# Pi24 adaptive full-duty timer v1
# Pi24 adaptive fan target v1
ADAPTIVE_FLOOR_MILLI = 50_000
ADAPTIVE_START_MILLI = 50_000
ADAPTIVE_MAX_MILLI = 60_000
ADAPTIVE_STEP_MILLI = 5_000
ADAPTIVE_HOT_MARGIN_MILLI = 500
ADAPTIVE_HOT_SECONDS = 900


class FanPI:
    def __init__(self):
        self.bias = PI_BIAS_DUTY
        self.target_milli = max(ADAPTIVE_FLOOR_MILLI, min(ADAPTIVE_MAX_MILLI, FAN_ON_MILLI))
        self.enabled = False
        self.was_hot = False
        self.hot_seconds = 0.0

    def command(self, raw_milli, filtered_milli, previous_duty, elapsed_s, boosting=False):
        valid = raw_milli is not None and filtered_milli is not None
        if valid:
            if filtered_milli < FAN_OFF_MILLI:
                self.enabled = False
            elif filtered_milli >= ADAPTIVE_START_MILLI:
                self.enabled = True

        duty = self._duty(raw_milli, filtered_milli, previous_duty, elapsed_s, boosting)
        # Compare the command actually sent during the previous interval to the
        # current request. Exclude startup kicks, stale intervals and sensor faults.
        continuous = valid and not boosting and 0 < elapsed_s <= 3
        # The command sent at the previous sample covers the elapsed interval.
        full = valid and not boosting and previous_duty > 0 and duty == 100
        if continuous and full and previous_duty == 100 and self.was_hot:
            self.hot_seconds += elapsed_s
        else:
            self.hot_seconds = 0.0
        self.was_hot = full
        target = self.target_milli
        if (full and self.hot_seconds >= ADAPTIVE_HOT_SECONDS
                and filtered_milli > target + ADAPTIVE_HOT_MARGIN_MILLI):
            target = min(ADAPTIVE_MAX_MILLI, target + ADAPTIVE_STEP_MILLI)
        elif (continuous and previous_duty == 50 and duty in (0, 50)
              and filtered_milli <= target - ADAPTIVE_STEP_MILLI):
            target = max(ADAPTIVE_FLOOR_MILLI, target - ADAPTIVE_STEP_MILLI)
        if target != self.target_milli:
            print(f'Fan target {self.target_milli/1000:g} -> {target/1000:g} °C', flush=True)
            self.target_milli = target
            self.hot_seconds = 0.0
            self.was_hot = False
            # Apply the new target now. The integral was already updated for this interval.
            duty = self._duty(raw_milli, filtered_milli, previous_duty, 0, boosting)
        return duty

    def _duty(self, raw_milli, filtered_milli, previous_duty, elapsed_s, boosting):
        if raw_milli is None or filtered_milli is None or raw_milli >= FULL_COOLING_MILLI:
            return 100
        if not self.enabled:
            self.bias = PI_BIAS_DUTY
            return 0
        if boosting or previous_duty == 0:
            return 100

        error_c = (filtered_milli - self.target_milli) / 1000
        proportional = PI_KP * error_c
        requested = self.bias + proportional
        # Only integrate in a direction that can affect the fan. Ignore long
        # sample gaps rather than treating the latest reading as the whole gap.
        if 0 < elapsed_s <= 3:
            change = PI_KI * error_c * elapsed_s
            if change > 0:
                change = min(change, max(0.0, 100 - requested))
            else:
                change = max(change, min(0.0, MIN_RUNNING_DUTY - requested))
            self.bias = max(MIN_RUNNING_DUTY, min(100.0, self.bias + change))
        return round(max(MIN_RUNNING_DUTY, min(100.0, self.bias + proportional)))


def publish_command(milli, control_milli, duty, notify, first, starts, active_target_milli):
    celsius = None if milli is None else milli / 1000
    control_c = None if control_milli is None else control_milli / 1000
    temperature = 'CPU sensor unavailable' if celsius is None else f'CPU {celsius:.1f} °C | Filtered {control_c:.2f} °C'
    payload = {'cpu_c': celsius, 'control_c': control_c, 'duty_pct': duty, 'monotonic': time.monotonic()}
    target_c = active_target_milli / 1000
    pwm_hz = 200
    payload.update(target_c=target_c, pwm_hz=pwm_hz, adaptive_target=True)
    payload.update(target_raise_full_s=ADAPTIVE_HOT_SECONDS, target_raise_margin_c=ADAPTIVE_HOT_MARGIN_MILLI / 1000)
    payload.update(full_cooling_c=FULL_COOLING_MILLI / 1000, pi_kp=PI_KP, pi_ki=PI_KI)
    if starts:
        payload['starts'] = list(starts)
    temporary = RUNTIME / '.status.tmp'
    temporary.write_text(json.dumps(payload) + '\n')
    temporary.replace(RUNTIME / 'status.json')
    status = f'{temperature} | Fan command {duty}% | PI target {target_c:g} °C | PWM {pwm_hz:g} Hz'
    message = ('READY=1\n' if first else '') + f'STATUS={status}\nWATCHDOG=1'
    notify.send(message.encode())


# Pi24 GPIO26 DMA output v1
def dma_output():
    import ctypes
    import select
    import signal
    import sys

    # Run only as the dedicated pipe-connected worker launched by the controller.
    if not os.environ.get('INVOCATION_ID') or not os.path.exists(RUNTIME / 'claimed-device'):
        raise RuntimeError('Start the fan through its installed systemd service.')
    lib = ctypes.CDLL('libpigpio.so.1')
    lib.gpioTerminate.restype = None
    def call(name, *args):
        rc = getattr(lib, name)(*args)
        if rc < 0:
            raise RuntimeError(f'{name} returned {rc}')
        return rc
    def stop(signum, frame):
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, stop)
    call('gpioCfgInterfaces', 3)  # PI_DISABLE_FIFO_IF | PI_DISABLE_SOCK_IF
    call('gpioCfgSetInternals', call('gpioCfgGetInternals') | (1 << 10))
    call('gpioCfgClock', 5, 1, 0)  # 5 us DMA samples, PCM clock.
    call('gpioInitialise')
    try:
        if call('gpioSetPWMfrequency', PIN, 200) != 200:
            raise RuntimeError('pigpio did not accept 200 Hz')
        call('gpioSetPWMrange', PIN, 100)
        if call('gpioGetPWMfrequency', PIN) != 200 or call('gpioGetPWMrange', PIN) != 100:
            raise RuntimeError('pigpio setting readback failed')
        print('READY 200', flush=True)
        while select.select([sys.stdin], [], [], 5)[0]:
            line = sys.stdin.readline()
            if not line:
                break
            duty = int(line)
            if not 0 <= duty <= 100:
                raise ValueError('Invalid duty')
            if duty in (0, 100):
                call('gpioWrite', PIN, int(duty == 100))
            else:
                call('gpioPWM', PIN, duty)
                if call('gpioGetPWMdutycycle', PIN) != duty:
                    raise RuntimeError('Duty command readback failed')
            print(duty, flush=True)
    finally:
        try:
            lib.gpioWrite(PIN, 0)
        finally:
            lib.gpioTerminate()


def stop_dma_worker():
    # Also fences the independent DMA process after a controller crash, before
    # the kernel driver retakes the pin. An already collected unit is normal.
    result = subprocess.run(['systemctl', 'stop', 'pi24-fan-dma-output.service'],
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    if result.returncode not in (0, 5) and 'not loaded' not in result.stderr:
        raise RuntimeError('Could not stop fan DMA worker: ' + result.stderr.strip())


@contextmanager
def dma_session():
    import select
    # The worker lives in a separate unit so a controller watchdog kill still
    # permits gpioTerminate() and orderly release of its DMA channel.
    args = ['systemd-run', '--pipe', '--quiet', '--wait', '--collect',
            '--unit=pi24-fan-dma-output.service', '--service-type=exec',
            '--property=TimeoutStopSec=4s', '/usr/bin/python3', '-I',
            str(PROGRAM), '--dma-output']
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True, bufsize=1) as child:
        def expect(reply, timeout):
            if not select.select([child.stdout], [], [], timeout)[0]:
                raise RuntimeError('DMA worker timed out')
            if child.stdout.readline().strip() != reply:
                raise RuntimeError('DMA worker did not acknowledge ' + reply)
        def set_duty(duty):
            child.stdin.write(f'{duty}\n')
            child.stdin.flush()
            expect(str(duty), 2)
        try:
            expect('READY 200', 7)
            yield set_duty
        finally:
            child.stdin.close()
            try:
                child.wait(timeout=2)
            except subprocess.TimeoutExpired:
                stop_dma_worker()
                child.terminate()


def temperature_loop(set_duty, sensor, notify):
    controller = FanPI()
    duty = 0
    boost_until_ns = 0
    first = True
    average_milli = None
    last_sample_ns = time.monotonic_ns()
    # Retain starts between dashboard polls. The collector deduplicates by timestamp.
    starts = deque(maxlen=64)
    while True:
        milli = sensor_milli(sensor)
        sampled_ns = time.monotonic_ns()
        elapsed_s = (sampled_ns - last_sample_ns) / SECOND_NS
        if milli is None or average_milli is None:
            average_milli = milli
        else:
            old_weight = 0.5 ** (elapsed_s / TEMP_HALF_LIFE_S)
            average_milli = milli + (average_milli - milli) * old_weight
        last_sample_ns = sampled_ns
        control_milli = None if average_milli is None else round(average_milli)
        target = controller.command(milli, control_milli, duty, elapsed_s,
                                    boosting=sampled_ns < boost_until_ns)
        now = int(time.time())
        while starts and starts[0][0] < now - 120:
            starts.popleft()
        start = sampled_ns
        if duty == 0 and target > 0:
            boost_until_ns = start + START_BOOST_NS
            starts.append((now, 100))
        deadline = start + SECOND_NS
        if target == 0:
            boost_until_ns = 0
        if start < boost_until_ns:
            target = 100
            deadline = min(deadline, boost_until_ns)
        duty = target
        set_duty(duty)
        publish_command(milli, control_milli, duty, notify, first, starts, controller.target_milli)
        first = False
        sleep_until(deadline)


def restore_control():
    marker = RUNTIME / 'claimed-device'
    (RUNTIME / 'status.json').unlink(missing_ok=True)
    if not marker.is_file():
        return
    stop_dma_worker()
    name = marker.read_text()
    if not re.fullmatch(r'[a-zA-Z0-9_.,:@+-]+', name):
        raise RuntimeError('Invalid fan recovery record.')
    device = DEVICES / name
    linked = device / 'driver'
    if not linked.is_symlink():
        if b'gpio-fan' not in (device / 'of_node/compatible').read_bytes().split(b'\0'):
            raise RuntimeError('Fan device changed before recovery.')
        (DRIVER / 'bind').write_text(name)
    if not linked.samefile(DRIVER):
        raise RuntimeError('Could not restore the original gpio-fan driver.')
    marker.unlink()
    print('Original automatic GPIO fan driver is bound again.', flush=True)


def run_controller():
    address = os.environ.get('NOTIFY_SOCKET')
    if not address or not os.environ.get('INVOCATION_ID'):
        raise RuntimeError('Start the installed fan controller with systemctl.')
    if address.startswith('@'):
        address = '\0' + address[1:]
    def stop(signum, frame):
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, stop)
    with exclusive(GPIO_LOCK), socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as notify:
        notify.settimeout(1)
        notify.connect(address)
        restore_control()  # Finish any interrupted cleanup before another acquisition.
        name = find_fan()
        sensor = cpu_sensor()
        with open_fan_chip(name) as chip:
            raw_milli = sensor_milli(sensor)
            initial = GPIO_ON if raw_milli is None or raw_milli >= min(ADAPTIVE_START_MILLI, FULL_COOLING_MILLI) else GPIO_OFF
            # The recovery record must be complete before releasing the stock driver.
            atomic_write(RUNTIME / 'claimed-device', name.encode(), 0o600)
            try:
                (DRIVER / 'unbind').write_text(name)
                line = line_handle(chip, initial, b'pi24-fan-control')
                try:
                    with dma_session() as set_duty:
                        temperature_loop(set_duty, sensor, notify)
                finally:
                    os.close(line)
            finally:
                restore_control()


UNIT_TEXT = f"""# Managed by Pi24-Fan-Trial.py
[Unit]
Description=Receiver Pi temperature-controlled fan
After=systemd-modules-load.service

[Service]
Type=notify
NotifyAccess=main
ExecStart=/usr/bin/python3 -I {PROGRAM} --serve-control
ExecStopPost=/usr/bin/python3 -I {PROGRAM} --restore-control
RuntimeDirectory=pi24-fan-control
RuntimeDirectoryMode=0755
RuntimeDirectoryPreserve=restart
UMask=0022
WatchdogSec=10s
WatchdogSignal=SIGKILL
TimeoutStartSec=30s
TimeoutStopSec=8s
Restart=on-failure
RestartSec=15s
NoNewPrivileges=yes

[Install]
WantedBy=multi-user.target
"""


def atomic_write(path, data, mode):
    """Write a complete installed file on the same filesystem, then rename it."""
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.pi24-fan-', delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(data)
            file.flush()
            os.fchmod(file.fileno(), mode)
            os.fsync(file.fileno())
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def systemctl(*args, check=True):
    return subprocess.run(['systemctl', *args], check=check)


def unit_is(action, unit=SERVICE):
    return subprocess.run(['systemctl', action, '--quiet', unit],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


CPUFREQ = Path('/sys/devices/system/cpu/cpufreq')
CPU_STATE = Path('/run/pi24-ondemand-state.json')
CLOCK_SERVICE = 'pi24-ondemand.service'
CLOCK_UNIT = Path('/etc/systemd/system') / CLOCK_SERVICE
CLOCK_TUNABLES = {'sampling_down_factor': 1, 'up_threshold': 75}

CLOCK_UNIT_TEXT = f"""# Managed by Pi24-Fan-Trial.py
[Unit]
Description=Receiver Pi ondemand CPU clock tuning
After=systemd-tmpfiles-setup.service systemd-modules-load.service raspi-config.service cpufrequtils.service ondemand.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/bin/python3 -I {PROGRAM} --apply-clock
ExecStopPost=/usr/bin/python3 -I {PROGRAM} --restore-clock

[Install]
WantedBy=multi-user.target
"""


def clock_tunables():
    directories = set()
    for policy in CPUFREQ.glob('policy[0-9]*'):
        if (policy / 'scaling_governor').read_text().strip() == 'ondemand':
            local = policy / 'ondemand'
            directories.add(local.resolve() if local.is_dir() else CPUFREQ / 'ondemand')
    if not directories:
        raise RuntimeError('No active ondemand CPU policy; the clock settings could not be applied.')
    return {path / key: value for path in sorted(directories) for key, value in CLOCK_TUNABLES.items()}


def write_clock_value(path, value):
    old = int(path.read_text())
    path.write_text(f'{value}\n')
    if int(path.read_text()) != value:
        # Unwind a driver-clamped write along with the other changed settings.
        path.write_text(f'{old}\n')
        if int(path.read_text()) != old:
            raise RuntimeError(f'Kernel did not accept {path.name}={value} or restore {old}.')
        raise RuntimeError(f'Kernel did not accept {path.name}={value}.')


def restore_clock():
    if not CPU_STATE.is_file():
        return
    saved = json.loads(CPU_STATE.read_text())
    errors = []
    for name, (old, applied) in saved.items():
        # State names are relative to CPUFREQ and may refer only to owned tunables.
        if not re.fullmatch(r'(?:policy[0-9]+/)?ondemand/(up_threshold|sampling_down_factor)', name):
            raise RuntimeError(f'Unexpected CPU tuning state entry: {name}')
        path = CPUFREQ / name
        try:
            if int(path.read_text()) == applied:
                write_clock_value(path, old)
        except FileNotFoundError:
            pass  # A removed policy or governor no longer has this setting.
        except (OSError, ValueError, RuntimeError) as error:
            errors.append(str(error))
    if errors:
        raise RuntimeError('Could not restore CPU governor settings: ' + ', '.join(errors))
    CPU_STATE.unlink()


def tune_clock():
    targets = clock_tunables()
    if CPU_STATE.exists():
        if all(int(path.read_text()) == target for path, target in targets.items()):
            return
        restore_clock()  # Recover an interrupted apply before recording a new baseline.
    saved = {}
    for path, target in targets.items():
        old = int(path.read_text())
        if old != target:
            saved[str(path.relative_to(CPUFREQ))] = (old, target)
    if saved:
        atomic_write(CPU_STATE, json.dumps(saved).encode(), 0o600)
        try:
            for name, (_, target) in saved.items():
                write_clock_value(CPUFREQ / name, target)
        except (Exception, KeyboardInterrupt):
            restore_clock()
            raise
    print('ondemand sampling_down_factor=1, up_threshold=75')



def main():
    actions = {'--apply-clock': tune_clock, '--restore-clock': restore_clock,
               '--serve-control': run_controller, '--dma-output': dma_output}
    if len(sys.argv) != 2 or not os.environ.get('INVOCATION_ID'):
        sys.exit('Optional hardware service. No action taken.')
    if sys.argv[1] == '--restore-control':
        if (RUNTIME / 'claimed-device').exists():
            with exclusive(GPIO_LOCK):
                restore_control()
    elif sys.argv[1] in actions:
        actions[sys.argv[1]]()
    else:
        sys.exit('Unknown service mode.')


if __name__ == '__main__':
    main()
