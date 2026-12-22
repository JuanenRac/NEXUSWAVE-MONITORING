# Alarms

A rule has a metric and a low and/or high limit, and optionally a hysteresis: once raised, the alarm clears only when the value is back inside the limits by at least that margin. A rule may also set `raise_after_s` and `clear_after_s`: the value must stay out of limits, or back inside them, for that long before the alarm changes; a reading that goes back starts the wait again. The library has no clock: the caller passes the time of every reading, and a rule with a delay refuses a reading without it. The chain rules have no delay.

## Chains

`ChainMonitor` takes `chain_status` messages (`chain_id` and `stages` with `node_id` and `status`) and gives every stage its own alarm, named `<chain_id>/<node_id>`, on the reserved metric `chain_stage_severity`. A stage raises when the severity of its status is above `raise_above`; with the shipped configuration `degraded` and `fault` raise and `unknown` does not.

## Configuration

The rules, the severity of every status and the history size are read from `config/monitoring.json`; nothing is fixed in the code.
