# oci-failover-timing-planner

Schedules a failover runbook, measures the critical path against the RTO, and checks the replication lag against the RPO.

A runbook with eight steps and seventy minutes of work can still finish in sixty-five minutes if some steps run side by side, and it can still miss a sixty-minute RTO. The only number that matters is the longest chain through the dependencies, and nobody reads that off a checklist. This tool reads a runbook, schedules every step as early as its dependencies allow, reports the critical path and the slack, and names the steps that decide whether the plan fits. It does not run the failover.

## What it reports

```
$ python -m failover.cli samples/failover.json --fail-on high
rto 60 min, rpo 15 min, replication lag 18 min
8 steps, 70 minutes of work, critical path 65 min, slack -5 min, parallelism 1.08x

  declare            5 min  start   0  finish   5  gates 7
  notify             0 min  start   5  finish   5  gates 0
  freeze-app         5 min  start   5  finish  10  gates 3
  promote-db        20 min  start   5  finish  25  gates 4
  verify-db         10 min  start  25  finish  35  gates 3
  start-app         10 min  start  35  finish  45  gates 2
  smoke-tests       15 min  start  45  finish  60  gates 1
  dns-switch         5 min  start  60  finish  65  gates 0

critical path: declare -> promote-db -> verify-db -> start-app -> smoke-tests -> dns-switch

6 finding(s):
  high   FAI001  critical path: takes 65 minutes against an RTO of 60, 5 over, along declare -> promote-db -> verify-db -> start-app -> smoke-tests -> dns-switch
  high   FAI002  replication: lags 18 minutes against an RPO of 15, so a failover right now loses 18 minutes of writes
  medium FAI003  notify: has no duration estimate, so the plan's total is whatever someone guessed
  medium FAI004  declare: gates 7 of the 7 other steps, so its estimate is the one that decides whether the plan fits
  medium FAI004  promote-db: gates 4 of the 7 other steps, so its estimate is the one that decides whether the plan fits
  low    FAI006  dns-switch: has no owner, so nobody is on the hook for running it at three in the morning
```

Exit codes: `0` nothing at or above `--fail-on`, `2` something is, `1` the runbook could not be read.

## The arithmetic

```
start(step)   = max(finish(dependency)) over its dependencies, zero when it has none
finish(step)  = start(step) + minutes(step)
duration      = max(finish(step))
slack         = rto_minutes - duration
parallelism   = total work / duration
```

Gates are counted transitively: a step gates every step that reaches it through any chain, not only its direct dependents. The critical path is found by walking back from the latest finish through the dependency that finished last.

## Rules

| Code | Severity | What it catches |
| --- | --- | --- |
| FAI001 | high | The critical path is longer than the RTO |
| FAI002 | high | Replication lag is longer than the RPO |
| FAI003 | medium | A step has no duration estimate |
| FAI004 | medium | A step gates more than half of the other steps |
| FAI005 | low | The plan fits the RTO with less than a fifth of it to spare |
| FAI006 | low | A step has no owner |

## The input

```json
{
  "rto_minutes": 60,
  "rpo_minutes": 15,
  "replication_lag_minutes": 18,
  "steps": [
    {"name": "declare", "minutes": 5, "depends_on": [], "owner": "incident-commander"},
    {"name": "promote-db", "minutes": 20, "depends_on": ["declare"], "owner": "dba-oncall"},
    {"name": "verify-db", "minutes": 10, "depends_on": ["promote-db"], "owner": "dba-oncall"}
  ]
}
```

`--json` prints the whole result as JSON. A dependency on a step that is not in the runbook, a step that waits on itself, a dependency cycle, a duplicate step, a negative or fractional duration, and an RTO or RPO below one minute all stop the run.

## Terraform

`terraform/` creates the disaster recovery protection group the plan is written against: the association to a peer region, the log location, and one member per protected resource.

```
cd terraform
terraform init -backend=false
terraform validate
terraform test
```

`terraform test` runs nine cases against a mocked provider: two plans (a primary group with one member, and a standby group with two) and seven refusals (a group name with capitals, an unknown role, a bucket name with a capital, an empty member list, a member that is not an OCID, a group peering with its own region, and a compartment that is not an OCID).

## Deployment status

**Not deployed.** Nothing in `terraform/` has been applied to a tenancy. CI plans against a mocked provider only, so there are no credentials and no OCI account involved. The runbook in `samples/` is a fictional one, and no protection group, peer region or member described here exists in any tenancy.

## Limits

- Durations are point estimates. A promotion that takes twenty minutes on a quiet Tuesday takes forty when the storage is busy, and this tool has one number per step.
- Dependencies are modelled as finish-to-start. A step that can overlap the tail of its predecessor is measured as if it cannot, which makes the plan look slower than it may be.
- The plan is measured as written. Steps that get skipped, retried or rolled back are not in the model, and neither is the time it takes to decide to fail over.
- Replication lag is one number for the whole estate. A per-database lag, or a lag that grows during the incident, is not represented.
- Nothing here verifies that a step is correct, only that it is scheduled.
