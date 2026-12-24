# Programming interface

The service is a client of the HTTP interface of NEXUSWAVE-SERVER ([SERVICE.md](SERVICE.md)). With the web page on it also has its own interface ([WEB.md](WEB.md)).

## `nexuswave_monitoring.chain`

* `load_config(path)` and `parse_config(data)` return a `Config`; see [CONFIGURATION.md](CONFIGURATION.md).
* `ChainMonitor(config).ingest_chain(message, now=None)` takes a `chain_status` message and returns the events. It applies all the stages or none.
* `ingest_reading(node_id, metric, value, now=None)` returns an event or `None`. A metric without a rule is ignored.
* `active_alarms()` returns `(node, metric, acknowledged)`, sorted.

## `nexuswave_monitoring.alarms`

* `AlarmEngine(rules, history_size)`, `update(...)`, `acknowledge(node_id, metric)`, `history`.
* `Event(node_id, metric, kind, value, at)`; `kind` is `raised`, `acknowledged` or `cleared`.

A reading that is not a finite number raises `ValueError`. A rule with a delay needs the time of the reading.

## `nexuswave_monitoring.store`

* `EventStore(path, max_events=1000, max_age_s=None)`: `append(event, now=None)`, `load(now=None)`, `compact(now=None)` and `skipped`, the lines that could not be read.

## Command line

`python -m nexuswave_monitoring --high 60 55 61 58` prints what a rule with that upper limit does with those readings.
