import unittest
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app.utils.data_quality import (
    accuracy,
    completeness,
    consistency,
    timeliness,
    traceability,
    uniqueness,
)


class DataQualityTests(unittest.TestCase):
    def assert_counts(self, result, passed, failed, skipped):
        self.assertEqual((result.passed, result.failed, result.skipped), (passed, failed, skipped))

    def test_completeness_and_empty_input(self):
        result = completeness([{"a": 0, "b": " "}, {"a": False}], ["a", "b"])
        self.assert_counts(result, 2, 2, 0)
        self.assertEqual(result.score, 0.5)
        self.assertEqual([(f.row, f.fields) for f in result.findings], [(0, ("b",)), (1, ("b",))])
        self.assertIsNone(completeness([], ["a"]).score)

    def test_accuracy_skips_missing_and_propagates_rule_errors(self):
        result = accuracy([{"v": 2}, {"v": -1}, {}], {"v": lambda value, row: value > 0})
        self.assert_counts(result, 1, 1, 1)
        self.assertEqual(result.score, 0.5)
        with self.assertRaises(ValueError):
            accuracy([{"v": 1}], {"v": lambda value, row: "yes"})
        with self.assertRaises(ZeroDivisionError):
            accuracy([{"v": 1}], {"v": lambda value, row: 1 / 0})

    def test_consistency_conflicts_and_incomparable_values(self):
        rows = [
            {"id": 1, "name": "a"}, {"id": 1, "name": "a"},
            {"id": 1, "name": "b"}, {"id": 2, "name": "x"},
            {"id": 2}, {"name": "x"},
            {"id": 3, "name": "x"}, {"id": 3, "name": "x"},
        ]
        result = consistency(rows, ["id"], ["name"])
        self.assert_counts(result, 2, 3, 3)
        self.assertEqual({f.row for f in result.findings if f.status == "failed"}, {0, 1, 2})

    def test_timeliness_boundaries_and_timezone(self):
        event = datetime(2026, 1, 1, tzinfo=timezone.utc)
        rows = [
            {"event": event, "arrival": event + timedelta(minutes=5)},
            {"event": event, "arrival": event - timedelta(seconds=1)},
            {"event": event, "arrival": event + timedelta(minutes=5, seconds=1)},
            {"event": event.replace(tzinfo=None), "arrival": event},
            {"event": event},
        ]
        result = timeliness(rows, "event", "arrival", timedelta(minutes=5))
        self.assert_counts(result, 1, 3, 1)
        with self.assertRaises(ValueError):
            timeliness(rows, "event", "arrival", timedelta(seconds=-1))

    def test_uniqueness_flags_whole_group_and_missing_keys(self):
        rows = [{"id": 1}, {"id": 2}, {"id": 1}, {"id": None}, {}]
        result = uniqueness(rows, ["id"])
        self.assert_counts(result, 1, 2, 2)
        self.assertEqual({f.row for f in result.findings if f.status == "failed"}, {0, 2})
        with self.assertRaises(ValueError):
            uniqueness([{"id": []}], ["id"])

    def test_timeliness_across_daylight_saving_transition(self):
        zone = ZoneInfo("America/New_York")
        rows = [{
            "event": datetime(2026, 3, 8, 1, 30, tzinfo=zone),
            "arrival": datetime(2026, 3, 8, 3, 30, tzinfo=zone),
        }]
        self.assert_counts(timeliness(rows, "event", "arrival", timedelta(hours=1)), 1, 0, 0)

    def test_traceability_checks_history_structure(self):
        now = datetime.now(timezone.utc)
        change = {"actor": "user", "action": "create", "at": now}
        rows = [
            {"source": "database", "changes": [change]},
            {"source": " ", "changes": [change]},
            {"source": "database", "changes": []},
            {"source": "database", "changes": [{"actor": "x", "action": "edit", "at": now.replace(tzinfo=None)}]},
            {"source": "database", "changes": [change, {"actor": [], "action": "edit", "at": now}]},
        ]
        self.assert_counts(traceability(rows), 1, 4, 0)

    def test_invalid_configuration(self):
        with self.assertRaises(ValueError):
            completeness([], "id")
        with self.assertRaises(ValueError):
            completeness([], ["id", "id"])
        with self.assertRaises(ValueError):
            accuracy([], {})
        with self.assertRaises(ValueError):
            consistency([None], ["id"], ["name"])


if __name__ == "__main__":
    unittest.main()
