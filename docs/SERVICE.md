# The monitoring service

`serve` turns what the nodes report into alarms on NEXUSWAVE-SERVER. It uses only what the contract already has: it reads messages of the contract and sends `node.alarm.event` messages with `POST /api/v1/messages`.

## Where the readings come from

* Standard input, one JSON message per line, with a telemetry payload (`node_id` and `metrics`), normally `audio.mpx.status`. From a broker: `mosquitto_sub -t 'nexuswave/+/audio/mpx/status' | python -m nexuswave_monitoring serve`. NEXUSWAVE-NODE-MONITOR has a host simulator that writes such lines.
* With `--chain`, also `GET /api/v1/chain` every second: level, clock drift and the share of RTP packets lost.

Metrics with a limit in `config/service.json` can raise alarms; the usual ones are `level_dbfs`, `deviation_khz`, `pilot_percent` and `rds_percent`. The alarm codes are those of the catalogue of NEXUSWAVE-CORE.

## Running it

```
python -m nexuswave_monitoring serve --server http://127.0.0.1:18190 [--chain] [--events FILE] [--report FILE] [--simulated] [--dry-run]
```

The ingest token is read from `NEXUSWAVE_INGEST_TOKEN` (never from the command line). Without `--chain` the command ends when its input ends; it exits 1 if alarm messages could not be delivered.

While the server does not answer, up to 1000 alarm messages wait, the oldest dropped first. At start the active alarms of the server are read, so that a restarted service can clear those whose codes it manages, whoever raised them. While the server does not answer they are asked for again every 5 seconds; a server that asks for a read token needs `NEXUSWAVE_READ_TOKEN`. The report counts such an alarm from the time the server says it began.

## As a service

The installer of NEXUSWAVE-SERVER runs it as `nexuswave-monitoring.service` when it is given the service package (`--monitoring nexuswave-monitoring-X.Y.Z.tgz`, signed like the other packages; `python tools/make_package.py OUTPUT_FOLDER` makes it). The service runs `serve --chain` against the server of the same machine and keeps its events in `/var/lib/nexuswave/monitoring`. It reads the audio chain of the server only: telemetry of a broker is not fed to it. Tried in a container of GitHub Actions, not on the board.

## What the alarm says

The message of an alarm is the reading that raised it, and it is the same every time the alarm is sent again. It ends with ` [simulated]` when the readings are simulated: with `--simulated`, when the payload of the telemetry has `"simulated": true`, or when the audio chain of the server says it is simulated. NEXUSWAVE-STUDIO and NEXUSWAVE-ANDROID show that mark in the language of the screen.

## Reports

`python -m nexuswave_monitoring report recorded.jsonl` replays recorded messages on their own `timestamp_ms` and prints, per node and reading, the count, minimum, maximum and mean, and per alarm how often it was raised and for how long it was active. `serve --report FILE` writes the same for the run when it ends.

Everything here has been run against simulated readings and a test server only.
