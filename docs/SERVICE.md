# The monitoring service

`serve` turns what the nodes report into alarms on NEXUSWAVE-SERVER. It uses only what the contract already has: it reads messages of the contract and sends `node.alarm.event` messages with `POST /api/v1/messages`.

## Where the readings come from

* Standard input, one JSON message per line, with a telemetry payload (`node_id` and `metrics`), normally `audio.mpx.status`. From a broker: `mosquitto_sub -t 'nexuswave/+/audio/mpx/status' | python -m nexuswave_monitoring serve`. NEXUSWAVE-NODE-MONITOR has a host simulator that writes such lines.
* With `--chain`, also `GET /api/v1/chain` every second: level, clock drift and the share of RTP packets lost.

Metrics with a limit in `config/service.json` can raise alarms; the usual ones are `level_dbfs`, `deviation_khz`, `pilot_percent` and `rds_percent`. The alarm codes are those of the catalogue of NEXUSWAVE-CORE.

## Running it

```
python -m nexuswave_monitoring serve --server http://127.0.0.1:18190 [--chain] [--events FILE] [--report FILE] [--dry-run]
```

The ingest token is read from `NEXUSWAVE_INGEST_TOKEN` (never from the command line). Without `--chain` the command ends when its input ends; it exits 1 if alarm messages could not be delivered.

While the server does not answer, up to 1000 alarm messages wait, the oldest dropped first. At start the active alarms of the server are read, so that a restarted service can clear those whose codes it manages, whoever raised them.

## Reports

`python -m nexuswave_monitoring report recorded.jsonl` replays recorded messages on their own `timestamp_ms` and prints, per node and reading, the count, minimum, maximum and mean, and per alarm how often it was raised and for how long it was active. `serve --report FILE` writes the same for the run when it ends.

Everything here has been run against simulated readings and a test server only.
