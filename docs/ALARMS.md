# Alarms

A rule has a metric and a low and/or high limit, and optionally a hysteresis: once raised, the alarm clears only when the value is back inside the limits by at least that margin. Delays are not implemented yet.

## Chains

`ChainMonitor` takes `chain_status` messages (`chain_id` and `stages` with `node_id` and `status`) and gives every stage its own alarm, named `<chain_id>/<node_id>`, on the reserved metric `chain_stage_severity`. A stage raises when the severity of its status is above `raise_above`; with the shipped configuration `degraded` and `fault` raise and `unknown` does not.

## Configuration

The rules, the severity of every status and the history size are read from `config/monitoring.json`; nothing is fixed in the code.
