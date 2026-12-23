"""Check system and legacy service names without connecting to any feeder."""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "source/receiver"))
from types import SimpleNamespace
with patch.dict(sys.modules, station_settings=SimpleNamespace(MLAT_NAME="")):
    import feeders


class TestFeederUnits(unittest.TestCase):
    def test_alternate_names(self):
        for prefix in ("pi24-", ""):
            meta = {name: {"display": "Missing"} for name in feeders.UNITS}
            active = prefix + "airplanes-feed"
            meta[active] = {"display": "Running"}
            meta[prefix + "airplanes-mlat"] = {"display": "Running"}
            with self.subTest(prefix=prefix), patch.dict(os.environ, ADSB_PLATFORM_FEEDER_PROBES="local"), \
                    patch.object(feeders, "systemd_units", return_value=meta), \
                    patch.object(feeders, "run", return_value=""), \
                    patch.object(feeders, "tcp_uplinks", return_value={active}):
                states, rows = feeders.build()
                row, = [item for item in rows if item["id"] == "airplaneslive"]
                self.assertEqual((row["service"], row["link"]), ("Running", "Connected"))
                self.assertEqual(feeders.airplanes_unit(meta, "mlat"), prefix + "airplanes-mlat")
