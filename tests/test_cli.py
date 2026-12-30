import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from failover.cli import EXIT_CLEAN, EXIT_FINDINGS, EXIT_INPUT_ERROR, main

HERE = Path(__file__).resolve().parent.parent
SAMPLE = str(HERE / "samples" / "failover.json")


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


def clean_runbook():
    handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
    json.dump(
        {
            "rto_minutes": 120,
            "rpo_minutes": 30,
            "replication_lag_minutes": 5,
            "steps": [
                {"name": "declare", "minutes": 5, "depends_on": [], "owner": "commander"},
                {"name": "promote", "minutes": 20, "depends_on": ["declare"], "owner": "dba"},
            ],
        },
        handle,
    )
    handle.close()
    return handle.name


class SampleRunTests(unittest.TestCase):
    def test_the_sample_exits_two_on_high(self):
        code, out, _ = run(SAMPLE, "--fail-on", "high")
        self.assertEqual(code, EXIT_FINDINGS)
        self.assertIn("FAI001", out)

    def test_the_sample_exits_zero_without_a_gate(self):
        code, out, _ = run(SAMPLE)
        self.assertEqual(code, EXIT_CLEAN)
        self.assertIn("6 finding(s)", out)

    def test_the_table_names_the_critical_path(self):
        _, out, _ = run(SAMPLE)
        self.assertIn("critical path: declare -> promote-db", out)

    def test_the_table_shows_the_slack(self):
        _, out, _ = run(SAMPLE)
        self.assertIn("slack -5 min", out)

    def test_json_output_parses(self):
        _, out, _ = run(SAMPLE, "--json")
        payload = json.loads(out)
        self.assertEqual(payload["duration"], 65)
        self.assertEqual(payload["counts"]["high"], 2)

    def test_a_clean_runbook_exits_zero_with_a_gate(self):
        code, out, _ = run(clean_runbook(), "--fail-on", "low")
        self.assertEqual(code, EXIT_CLEAN)
        self.assertIn("no findings", out)


class ErrorTests(unittest.TestCase):
    def test_a_missing_file_exits_one(self):
        code, _, err = run("/tmp/definitely-not-here-failover.json")
        self.assertEqual(code, EXIT_INPUT_ERROR)
        self.assertIn("error:", err)

    def test_invalid_json_exits_one(self):
        handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        handle.write("{not json")
        handle.close()
        code, _, err = run(handle.name)
        self.assertEqual(code, EXIT_INPUT_ERROR)
        self.assertIn("not valid JSON", err)

    def test_a_cycle_exits_one(self):
        handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump(
            {
                "rto_minutes": 60,
                "rpo_minutes": 15,
                "steps": [
                    {"name": "a", "minutes": 5, "depends_on": ["b"]},
                    {"name": "b", "minutes": 5, "depends_on": ["a"]},
                ],
            },
            handle,
        )
        handle.close()
        code, _, err = run(handle.name)
        self.assertEqual(code, EXIT_INPUT_ERROR)
        self.assertIn("cycle", err)


if __name__ == "__main__":
    unittest.main()
