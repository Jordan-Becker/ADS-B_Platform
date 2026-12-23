"""Offline consistency checks for the simulator's fictional aircraft."""
import json
from pathlib import Path
import tempfile
import unittest

if __package__:
    from . import simulate
else:
    import simulate


class SampleRegistryTest(unittest.TestCase):
    def test_sample_registry_matches_snapshots_and_beast(self):
        for count in (8, 250, 500):
            with self.subTest(count=count), tempfile.TemporaryDirectory() as tmp:
                registry = simulate.write_registry(Path(tmp) / "samples", count)
                self.assertEqual({p.name for p in registry.iterdir()}, {"A.js", "B.js", "D.js"})
                entries = {}
                for shard in registry.iterdir():
                    for tail, record in json.loads(shard.read_bytes()).items():
                        entries[(shard.stem + tail).lower()] = record
                self.assertEqual(len(entries), count)
                self.assertEqual(entries["abc123"], {"t": "B748", "r": "SIM-001"})
                self.assertEqual(entries["bca987"], {"t": "B738", "r": "SIM-002"})
                for n, row in enumerate(simulate.aircraft(18, 18, count), 1):
                    self.assertEqual(row["r"], f"SIM-{n:03d}")
                    self.assertEqual(entries[row["hex"]], {"t": row["t"], "r": row["r"]})
                    ident = next(simulate.messages(row, 0))
                    self.assertEqual(ident[4] >> 3, 4)
                    self.assertEqual(f"A{ident[4] & 7}", row["category"])

    def test_existing_registry_is_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            existing = root / "A.js"
            existing.write_text("{}")
            with self.assertRaises(FileExistsError):
                simulate.write_registry(root)
            self.assertEqual(existing.read_text(), "{}")
            self.assertEqual(list(root.iterdir()), [existing])
            for count in (0, 501):
                with self.assertRaises(ValueError):
                    simulate.write_registry(root / "invalid", count)
                self.assertFalse((root / "invalid").exists())


if __name__ == "__main__":
    unittest.main()
