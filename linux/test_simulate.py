"""Offline tests using the production Beast reader, recorder and event monitor."""
import importlib.util
import json
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


sim = module("simulate", "linux/simulate.py")
radio = module("radio", "source/recording/radio.py")
recorder = module("recorder", "source/recording/recorder.py")
with patch.dict(sys.modules, station_settings=SimpleNamespace(SITE=sim.RECEIVER)):
    events = module("event_core", "source/events/event_core.py")


class SimulatorTest(unittest.TestCase):
    def test_high_traffic(self):
        for count in (250, 500):
            with self.subTest(count=count):
                rows = sim.aircraft(10, 10, count)
                self.assertEqual(rows[:8], sim.aircraft(10, 10))
                self.assertEqual(len({r["hex"] for r in rows}), count)
                self.assertEqual(len({r["flight"] for r in rows}), count)
                self.assertEqual(len({(r["lat"], r["lon"]) for r in rows}), count)
                self.assertEqual([r["flight"] for r in rows if r["emergency"] != "none"], ["TEST124"])
                other = sim.aircraft(11, 11, count)
                for old, new in zip(rows, other):
                    self.assertEqual(old["hex"], new["hex"])
                    self.assertNotEqual((old["lat"], old["lon"]), (new["lat"], new["lon"]))
                frames = list(radio.BeastFrames().feed(sim.beast(rows, 10)))
                self.assertEqual(len(frames), count * 4)
                self.assertEqual([x[8:11].hex() for x in frames[::4]], [r["hex"] for r in rows])
                self.assertLess(int.from_bytes(frames[-1][:6], "big"), 11 * 12_000_000)
                now = time.time()
                _, snapshot, details = recorder.normalize(dict(aircraft=rows, now=now), now)
                self.assertEqual(len(snapshot), count)
                self.assertEqual(len(details), count)

    def test_repeated_event_does_not_reset_tracks(self):
        for tick in (10, 19, 20, 39, 50, 60, 36010):
            rows = sim.aircraft(tick, tick, 250, repeat_event=40)
            expected = "lifeguard" if 10 <= tick % 40 < 20 else "none"
            self.assertEqual(rows[0]["emergency"], expected)
            self.assertEqual(rows[0]["messages"], (tick + 1) * 4)
            original = sim.aircraft(tick, tick, 250)
            original[0]["emergency"] = expected
            self.assertEqual(rows, original)
        for count in (7, 501):
            with self.assertRaises(ValueError):
                sim.aircraft(0, 0, count)
        with self.assertRaises(ValueError):
            sim.aircraft(0, 0, repeat_event=20)

    def test_feeding_and_reconnecting(self):
        def receive(sock):
            sock.settimeout(5)
            stream, frames = radio.BeastFrames(), []
            while len(frames) < 2000:
                chunk = sock.recv(65536)
                self.assertTrue(chunk)
                frames.extend(stream.feed(chunk))
            self.assertEqual(len({frame[8:11].hex() for frame in frames}), 500)
            return int.from_bytes(frames[0][:6], "big")

        with tempfile.TemporaryDirectory() as temp, socket.socket() as decoder:
            decoder.bind(("127.0.0.1", 0))
            decoder.listen()
            decoder.settimeout(7)
            cmd = [sys.executable, "-I", "-B", sim.__file__, "--output", temp, "--count", "500",
                   "--feed-port", str(decoder.getsockname()[1]), "--repeat-event", "60"]
            with subprocess.Popen(cmd) as child:
                try:
                    with decoder.accept()[0] as sock:
                        first = receive(sock)
                    root = Path(temp)
                    with socket.create_connection(("127.0.0.1", int((root / "beast.port").read_text())), 3) as client:
                        self.assertGreater(receive(client), first)
                    with decoder.accept()[0] as sock:
                        self.assertGreater(receive(sock), first)
                    document = json.loads((root / "aircraft.json").read_bytes())
                    self.assertEqual(len(document["aircraft"]), 500)
                    self.assertEqual(document["messages"], document["aircraft"][0]["messages"] * 500)
                    child.terminate()
                    self.assertEqual(child.wait(timeout=4), 0)
                finally:
                    if child.poll() is None:
                        child.kill()

    def test_motion_and_emergency(self):
        log = events.EventLog(":memory:")
        self.addCleanup(log.close)
        start = int(time.time())
        for i in range(33):
            now = start + i
            rows = sim.aircraft(i, i)
            doc = dict(now=now, aircraft=rows)
            _, snapshot, details = recorder.normalize(doc, now)
            self.assertEqual(len(snapshot), 8)
            self.assertEqual(details["bca987"]["flight"], "OTHER78")
            log.observe(doc, wall=now, receiver=sim.RECEIVER)
            if i == 0:
                self.assertEqual(log.summary()["total"], 0)
                initial = rows[0]["lat"]
            if i == 10:
                self.assertNotEqual(initial, rows[0]["lat"])
                self.assertEqual(log.latest()[0]["emergency"], "lifeguard")
            if i == 20:
                self.assertEqual(rows[0]["emergency"], "none")
        alert = next(row for row in log.latest() if row["kind"] == "emergency")
        self.assertEqual((alert["flight"], alert["end_reason"]), ("TEST124", "cleared"))
        self.assertEqual((alert["ts"], alert["ended_ts"]), (start + 10, start + 30))

    def test_position_and_parity(self):
        # Standard even airborne CPR example at 38,000 ft.
        sample = dict(hex="40621d", flight="SAMPLE", lat=52.2572021484375, lon=3.91937255859375,
                      alt_baro=38000, gs=400, track=180, emergency="none")
        self.assertEqual(list(sim.messages(sample, 0))[-1].hex(), "8d40621d58c382d690c8ac2863a7")
        for tick in (0, 1, 10):
            rows = sim.aircraft(tick, tick)
            raw = sim.beast(rows, tick)
            parser = radio.BeastFrames()
            frames = [frame[7:] for b in raw for frame in parser.feed([b])]
            self.assertEqual(len(frames), len(rows)*4)
            self.assertEqual([frame[4] >> 3 for frame in frames[:4]], [4, 19, 28, 11])
            self.assertEqual(frames[2][5] >> 5, 2 if tick == 10 else 0)
            for frame in frames:
                self.assertEqual(frame[0] >> 3, 17)
                remainder = 0
                for byte in frame:
                    remainder ^= byte << 16
                    for _ in range(8):
                        remainder = ((remainder << 1) ^ (0xfff409 if remainder & 0x800000 else 0)) & 0xffffff
                self.assertEqual(remainder, 0)

    def test_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ready = root / "beast.port"
            cmd = [sys.executable, "-I", "-B", sim.__file__, "--output", temp, "--port", "0"]
            with subprocess.Popen(cmd) as child:
                try:
                    end = time.monotonic() + 6
                    while not ready.exists() and child.poll() is None and time.monotonic() < end:
                        time.sleep(.02)
                    self.assertTrue(ready.is_file())
                    for name in ("receiver", "aircraft", "stats"):
                        self.assertTrue(json.loads((root / (name+".json")).read_bytes())["simulated"])
                    with socket.create_connection(("127.0.0.1", int(ready.read_text())), 3) as sock:
                        stream = radio.BeastFrames()
                        while True:
                            data = sock.recv(4096)
                            self.assertTrue(data)
                            frame = next(stream.feed(data), None)
                            if frame:
                                self.assertEqual(frame[8:11].hex(), "abc123")
                                break
                    child.send_signal(signal.SIGTERM)
                    self.assertEqual(child.wait(timeout=4), 0)
                    self.assertFalse(ready.exists())
                finally:
                    if child.poll() is None:
                        child.kill()
            real = root / "aircraft.json"
            real.write_text('{"aircraft":[]}')
            self.assertNotEqual(subprocess.run(cmd, timeout=4, capture_output=True).returncode, 0)
            self.assertEqual(real.read_text(), '{"aircraft":[]}')


if __name__ == "__main__":
    unittest.main()
