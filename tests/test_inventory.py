import json
import tempfile
import unittest
from pathlib import Path

from failover.inventory import InventoryError, Runbook, Step, load_runbook

HERE = Path(__file__).resolve().parent.parent


def write(payload):
    handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
    json.dump(payload, handle)
    handle.close()
    return handle.name


def base():
    return {
        "rto_minutes": 60,
        "rpo_minutes": 15,
        "replication_lag_minutes": 5,
        "steps": [
            {"name": "declare", "minutes": 5, "depends_on": [], "owner": "commander"},
            {"name": "promote", "minutes": 20, "depends_on": ["declare"], "owner": "dba"},
        ],
    }


class SampleTests(unittest.TestCase):
    def test_reads_the_sample(self):
        runbook = load_runbook(HERE / "samples" / "failover.json")
        self.assertEqual(len(runbook.steps), 8)
        self.assertEqual(runbook.rto_minutes, 60)
        self.assertEqual(runbook.total_work, 70)

    def test_step_lookup(self):
        runbook = load_runbook(HERE / "samples" / "failover.json")
        self.assertEqual(runbook.step("promote-db").minutes, 20)
        self.assertIsNone(runbook.step("nothing"))

    def test_the_last_step_has_no_owner(self):
        runbook = load_runbook(HERE / "samples" / "failover.json")
        self.assertEqual(runbook.step("dns-switch").owner, "")

    def test_defaults_are_read(self):
        payload = base()
        del payload["replication_lag_minutes"]
        payload["steps"][0].pop("owner")
        runbook = load_runbook(write(payload))
        self.assertEqual(runbook.replication_lag_minutes, 0)
        self.assertEqual(runbook.steps[0].owner, "")

    def test_the_runbook_is_a_record(self):
        self.assertIsInstance(load_runbook(write(base())), Runbook)
        self.assertIsInstance(load_runbook(write(base())).steps[0], Step)


class RefusalTests(unittest.TestCase):
    def assert_refused(self, payload, fragment):
        with self.assertRaises(InventoryError) as caught:
            load_runbook(write(payload))
        self.assertIn(fragment, str(caught.exception))

    def test_a_missing_rto_is_refused(self):
        payload = base()
        del payload["rto_minutes"]
        self.assert_refused(payload, "rto_minutes")

    def test_a_missing_rpo_is_refused(self):
        payload = base()
        del payload["rpo_minutes"]
        self.assert_refused(payload, "rpo_minutes")

    def test_a_zero_rto_is_refused(self):
        payload = base()
        payload["rto_minutes"] = 0
        self.assert_refused(payload, "at least 1")

    def test_an_empty_step_list_is_refused(self):
        payload = base()
        payload["steps"] = []
        self.assert_refused(payload, "non-empty steps")

    def test_a_duplicate_step_is_refused(self):
        payload = base()
        payload["steps"].append(dict(payload["steps"][0]))
        self.assert_refused(payload, "appears twice")

    def test_a_dependency_on_a_missing_step_is_refused(self):
        payload = base()
        payload["steps"][1]["depends_on"] = ["nothing"]
        self.assert_refused(payload, "which is not in the runbook")

    def test_a_step_waiting_on_itself_is_refused(self):
        payload = base()
        payload["steps"][0]["depends_on"] = ["declare"]
        self.assert_refused(payload, "waits on itself")

    def test_a_cycle_is_refused(self):
        payload = base()
        payload["steps"][0]["depends_on"] = ["promote"]
        self.assert_refused(payload, "dependency cycle")

    def test_a_negative_duration_is_refused(self):
        payload = base()
        payload["steps"][0]["minutes"] = -5
        self.assert_refused(payload, "at least 0")

    def test_a_fractional_duration_is_refused(self):
        payload = base()
        payload["steps"][0]["minutes"] = 2.5
        self.assert_refused(payload, "whole number")

    def test_a_text_duration_is_refused(self):
        payload = base()
        payload["steps"][0]["minutes"] = "five"
        self.assert_refused(payload, "not a number")

    def test_dependencies_that_are_not_a_list_are_refused(self):
        payload = base()
        payload["steps"][0]["depends_on"] = "declare"
        self.assert_refused(payload, "depends_on must be a list")

    def test_a_blank_step_name_is_refused(self):
        payload = base()
        payload["steps"][0]["name"] = "  "
        self.assert_refused(payload, "non-empty string")

    def test_a_step_that_is_not_an_object_is_refused(self):
        payload = base()
        payload["steps"] = ["declare"]
        self.assert_refused(payload, "must be a JSON object")

    def test_a_top_level_list_is_refused(self):
        handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        handle.write("[]")
        handle.close()
        with self.assertRaises(InventoryError):
            load_runbook(handle.name)

    def test_invalid_json_is_refused(self):
        handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        handle.write("{not json")
        handle.close()
        with self.assertRaises(InventoryError):
            load_runbook(handle.name)

    def test_a_missing_file_raises(self):
        with self.assertRaises(FileNotFoundError):
            load_runbook("/tmp/definitely-not-here-failover.json")


if __name__ == "__main__":
    unittest.main()
