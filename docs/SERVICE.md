# The monitoring service

`serve` turns what the nodes report into alarms on NEXUSWAVE-SERVER. It uses only what the contract already has: it reads messages of the contract and sends `node.alarm.event` messages with `POST /api/v1/messages`.

## Where the readings come from

* Standard input, one JSON message per line, with a telemetry payload (`node_id` and `metrics`), normally `audio.mpx.status`. From a broker: `mosquitto_sub -t 'nexuswave/+/audio/mpx/status' | python -m nexuswave_monitoring serve`. NEXUSWAVE-NODE-MONITOR has a host simulator that writes such lines.
* With `--chain`, also `GET /api/v1/chain` every second: level, clock drift and the share of RTP packets lost.
* From an MQTT broker the nodes publish to, when `config/mqtt.json` turns it on (off as shipped). See below.

Metrics with a limit in `config/service.json` can raise alarms; the usual ones are `level_dbfs`, `deviation_khz`, `pilot_percent` and `rds_percent`. The alarm codes are those of the catalogue of NEXUSWAVE-CORE.

## MQTT input

Off as shipped. Set `enabled` to `true` in the MQTT settings ([CONFIGURATION.md](CONFIGURATION.md)) and name the broker; `serve` then also reads it, and no longer ends when its standard input ends. It only subscribes (QoS 0, MQTT 3.1.1) and publishes nothing.

| Topic | What is taken |
|---|---|
| `nexuswave/<node_id>/audio/mpx/status`, `.../audio/source/status`, `.../audio/processing/status` | an envelope of the contract with a telemetry payload |
| `nexuswave/<node_id>/chain` (only without `--chain`) | the status of the audio chain of that node: `ChainNode` of the contract |

A message is a reading only when all of this holds, and is counted as rejected otherwise:

* it is not longer than `max_message_bytes` (a chain status: 4096 bytes) and is a JSON object; `NaN` and infinity are refused;
* a telemetry envelope has the fields of the contract and no other, `msg_type` matches the topic, and `source` and `payload.node_id` are the node of the topic;
* the payload is `node_id`, `metrics` (at most 32, finite numbers) and optionally `simulated`;
* a chain status has exactly the fields of `ChainNode`, within their ranges, and its `updated_ms` is at most 10 s old and 5 s ahead;
* a retained telemetry message is ignored: it is the past.

The broker has to let this account read `nexuswave/+/audio/+/status` and `nexuswave/+/chain`, and each node write only its own `nexuswave/<node_id>/#`: the service takes the node from the topic, so who may publish where is decided by the broker.

The node images of today send heartbeats, health reports and command results, and no readings: nothing on the chip feeds this input yet. The programs `monitor_sim` and `mpx_monitor` of NEXUSWAVE-NODE-MONITOR write the messages it takes (made-up signals).

## Running it

```
python -m nexuswave_monitoring serve --server http://127.0.0.1:18190 [--chain] [--events FILE] [--data FOLDER] [--web] [--report FILE] [--simulated] [--dry-run]
```

The ingest token is read from `NEXUSWAVE_INGEST_TOKEN` (never from the command line). Without `--chain`, MQTT or the web page the command ends when its input ends; it exits 1 if alarm messages could not be delivered.

While the server does not answer, up to 1000 alarm messages wait, the oldest dropped first. At start the active alarms of the server are read, so that a restarted service can clear those whose codes it manages, whoever raised them. While the server does not answer they are asked for again every 5 seconds; a server that asks for a read token needs `NEXUSWAVE_READ_TOKEN`. The report counts such an alarm from the time the server says it began.

## As a service

The installer of NEXUSWAVE-SERVER runs it as `nexuswave-monitoring.service` when it is given the service package (`--monitoring nexuswave-monitoring-X.Y.Z.tgz`, signed like the other packages; `python tools/make_package.py OUTPUT_FOLDER` makes it). The service runs `serve --chain` against the server of the same machine and keeps its events in `/var/lib/nexuswave/monitoring`. It reads the audio chain of the server; to read a broker too, keep an MQTT settings file outside the installed version and name it in `/opt/nexuswave/etc/monitoring.env` with `NEXUSWAVE_MQTT_CONFIG` (and the password with `password_file` or `NEXUSWAVE_MQTT_PASSWORD`). Tried in a container of GitHub Actions, not on the board; the service with MQTT has not been tried as an installed unit.

## History and web page

With `--events` or `--data`, or with the web page on, the service keeps the history of the readings and alarms: [WEB.md](WEB.md).

## What the alarm says

The message of an alarm is the reading that raised it, and it is the same every time the alarm is sent again. It ends with ` [simulated]` when the readings are simulated: with `--simulated`, when the payload of the telemetry has `"simulated": true`, or when the audio chain of the server says it is simulated. NEXUSWAVE-STUDIO and NEXUSWAVE-ANDROID show that mark in the language of the screen.

## Reports

`python -m nexuswave_monitoring report recorded.jsonl` replays recorded messages on their own `timestamp_ms` and prints, per node and reading, the count, minimum, maximum and mean, and per alarm how often it was raised and for how long it was active. `serve --report FILE` writes the same for the run when it ends.

Everything here has been run against simulated readings and a test server only.

## Alarms of the scheduled reports

With the web page or a data folder, the [scheduled reports](WEB.md#stations-comparison-and-scheduled-reports) can raise `report_attention` and `report_failed` (warning) for the node `report-<id of the schedule>`, with the same `node.alarm.event` message as the others. They are off as shipped.
