import unittest
from datetime import datetime
from unittest.mock import patch

import outages


class MissingSnapshots(unittest.TestCase):
    def test_missing_hour(self):
        midnight = datetime(2026, 12, 20, tzinfo=outages.PACIFIC).timestamp()
        eight = midnight + 8 * 3600
        ring = [(0, 0), (1, 0), (1, 1), (0, 1)]
        for before, after, unknown_minutes, customer_hours in [
            (None, "08:00", 0, 100),
            (None, "08:40", 40, 100 / 3),
            ("07:30", None, 60, 0),
            (None, None, 60, 0),
            ("07:30", "07:30", 0, 100),
        ]:
            with self.subTest(before=before, after=after):
                frames = []
                for minute in range(0, 1441, 20):
                    if minute in (500, 520):
                        continue
                    start = {480: before, 540: after}.get(minute)
                    rows = [[0, "A", 100, f"12/20 {start} AM", "", "City", False]] if start else []
                    frames.append([midnight + minute * 60, "commit", rows])
                with patch.object(outages, "extract", return_value=(frames, [ring], [])):
                    timeline, events, polygons = outages.load(None, "2026-12-20", "2026-12-20")
                self.assertAlmostEqual(timeline.estimated_gap_customer_hours.sum(), customer_hours)
                regions, _ = outages.overlay(timeline, events, polygons)
                runs = regions[0][1] if regions else ()
                observed, corrected, _ = outages.reconstruct(runs, events.itertuples(), timeline)
                self.assertEqual(observed, corrected)
                self.assertEqual(len(corrected), int(bool(before or after)))
                if corrected:
                    self.assertEqual(corrected[-1][1], eight + (4200 if after else 0))
                unknown = list(outages.unknown_intervals(timeline.attrs["gaps"], corrected))
                self.assertEqual(unknown, [(eight, eight + unknown_minutes * 60)] if unknown_minutes else [])
