import unittest
from pathlib import Path

from failover.inventory import Runbook, Step, load_runbook
from failover.plan import SLACK_SHARE, analyse, critical_path, schedule

HERE = Path(__file__).resolve().parent.parent


def step(name, minutes, depends=(), owner="oncall"):
    return Step(name, minutes, tuple(depends), owner)


def runbook(steps, rto=60, rpo=15, lag=5):
    return Runbook(rto, rpo, lag, tuple(steps))


def simple():
    return runbook([
        step("declare", 5),
        step("promote", 20, ["declare"]),
        step("verify", 10, ["promote"]),
    ])


def codes(plan):
    return sorted({finding.code for finding in plan.findings})


class ScheduleTests(unittest.TestCase):
    def test_a_chain_runs_in_order(self):
        order = {item.step.name: item for item in schedule(simple())}
        self.assertEqual(order["declare"].start, 0)
        self.assertEqual(order["promote"].start, 5)
        self.assertEqual(order["verify"].finish, 35)

    def test_independent_steps_start_together(self):
        order = {item.step.name: item for item in schedule(runbook([step("a", 5), step("b", 10)]))}
        self.assertEqual(order["a"].start, 0)
        self.assertEqual(order["b"].start, 0)

    def test_a_step_waits_for_the_slower_parent(self):
        plan = runbook([step("a", 10), step("b", 4), step("c", 1, ["a", "b"])])
        order = {item.step.name: item for item in schedule(plan)}
        self.assertEqual(order["c"].start, 10)

    def test_gates_count_every_transitive_dependent(self):
        order = {item.step.name: item for item in schedule(simple())}
        self.assertEqual(order["declare"].gates, 2)
        self.assertEqual(order["promote"].gates, 1)
        self.assertEqual(order["verify"].gates, 0)

    def test_the_critical_path_follows_the_dependencies(self):
        chain, duration = critical_path(simple(), schedule(simple()))
        self.assertEqual(chain, ("declare", "promote", "verify"))
        self.assertEqual(duration, 35)

    def test_the_critical_path_picks_the_longer_branch(self):
        plan = runbook([step("a", 5), step("slow", 30, ["a"]), step("fast", 2, ["a"])])
        chain, duration = critical_path(plan, schedule(plan))
        self.assertEqual(chain, ("a", "slow"))
        self.assertEqual(duration, 35)


class TargetTests(unittest.TestCase):
    def test_a_plan_inside_the_rto_has_no_critical_finding(self):
        self.assertNotIn("FAI001", codes(analyse(simple())))

    def test_a_plan_over_the_rto_is_high(self):
        plan = analyse(runbook([step("a", 40), step("b", 40, ["a"])], rto=60))
        self.assertIn("FAI001", codes(plan))
        self.assertEqual([f.severity for f in plan.findings if f.code == "FAI001"], ["high"])

    def test_the_message_names_the_overrun(self):
        plan = analyse(runbook([step("a", 40), step("b", 40, ["a"])], rto=60))
        message = [f.message for f in plan.findings if f.code == "FAI001"][0]
        self.assertIn("20 over", message)

    def test_slack_is_rto_minus_duration(self):
        self.assertEqual(analyse(simple()).slack, 25)

    def test_a_plan_with_little_slack_is_low(self):
        plan = analyse(runbook([step("a", 55)], rto=60))
        self.assertIn("FAI005", codes(plan))
        self.assertEqual([f.severity for f in plan.findings if f.code == "FAI005"], ["low"])

    def test_a_plan_with_room_is_not_flagged_for_slack(self):
        self.assertNotIn("FAI005", codes(analyse(simple())))

    def test_an_overrun_does_not_also_report_slack(self):
        plan = analyse(runbook([step("a", 70)], rto=60))
        self.assertNotIn("FAI005", codes(plan))

    def test_lag_inside_the_rpo_is_fine(self):
        self.assertNotIn("FAI002", codes(analyse(runbook([step("a", 5)], lag=10))))

    def test_lag_past_the_rpo_is_high(self):
        plan = analyse(runbook([step("a", 5)], lag=20))
        self.assertIn("FAI002", codes(plan))
        self.assertEqual([f.severity for f in plan.findings if f.code == "FAI002"], ["high"])


class StepTests(unittest.TestCase):
    def test_a_step_without_an_estimate_is_medium(self):
        plan = analyse(runbook([step("a", 5), step("b", 0, ["a"])]))
        self.assertIn("FAI003", codes(plan))

    def test_a_step_gating_most_of_the_plan_is_medium(self):
        plan = analyse(runbook([step("a", 5), step("b", 5, ["a"]), step("c", 5, ["b"])]))
        self.assertIn("FAI004", codes(plan))

    def test_a_step_gating_a_minority_is_not_flagged(self):
        plan = analyse(runbook([step("a", 5), step("b", 5, ["a"]), step("c", 5)]))
        self.assertNotIn("FAI004", codes(plan))

    def test_a_step_without_an_owner_is_low(self):
        plan = analyse(runbook([step("a", 5, owner="")]))
        self.assertIn("FAI006", codes(plan))
        self.assertEqual([f.severity for f in plan.findings if f.code == "FAI006"], ["low"])

    def test_a_fully_owned_plan_has_no_owner_finding(self):
        self.assertNotIn("FAI006", codes(analyse(simple())))


class ReportTests(unittest.TestCase):
    def test_parallelism_is_work_over_duration(self):
        plan = analyse(runbook([step("a", 10), step("b", 10)]))
        self.assertAlmostEqual(plan.parallelism, 2.0)

    def test_counts_group_the_findings(self):
        plan = analyse(runbook([step("a", 70)], rto=60, lag=30))
        self.assertEqual(plan.counts["high"], 2)

    def test_at_or_above_keeps_the_floor(self):
        plan = analyse(runbook([step("a", 70)], rto=60))
        self.assertTrue(all(f.severity == "high" for f in plan.at_or_above("high")))

    def test_findings_are_sorted_by_severity(self):
        plan = analyse(runbook([step("a", 70, owner=""), step("b", 0, ["a"])], rto=60, lag=30))
        order = [f.severity for f in plan.findings]
        self.assertEqual(order, sorted(order, key=lambda s: {"high": 0, "medium": 1, "low": 2}[s]))

    def test_the_dictionary_carries_the_steps(self):
        payload = analyse(simple()).as_dict()
        self.assertEqual(payload["duration"], 35)
        self.assertEqual(payload["critical_path"], ["declare", "promote", "verify"])
        self.assertEqual(payload["steps"][0]["name"], "declare")

    def test_the_slack_share_is_a_fifth(self):
        self.assertEqual(SLACK_SHARE, 0.20)

    def test_the_sample_reports_the_expected_findings(self):
        plan = analyse(load_runbook(HERE / "samples" / "failover.json"))
        self.assertEqual(codes(plan), ["FAI001", "FAI002", "FAI003", "FAI004", "FAI006"])
        self.assertEqual(plan.counts, {"low": 1, "medium": 3, "high": 2})
        self.assertEqual(plan.duration, 65)


if __name__ == "__main__":
    unittest.main()
