# Configuration

`config/monitoring.json` is the configuration that is shipped. It is read strictly: an unknown setting, a repeated metric or a value of the wrong type is refused with a `ValueError`.

## `rules`

A list, one rule per metric.

| Setting | Default | Meaning |
|---|---|---|
| `metric` | required | name of the reading; `chain_stage_severity` is reserved |
| `low`, `high` | none | limits, finite numbers; at least one. A value equal to the limit is inside |
| `hysteresis` | 0 | margin needed to clear a raised alarm; not negative |
| `raise_after_s` | 0 | seconds out of limits before the alarm is raised |
| `clear_after_s` | 0 | seconds back inside before it clears |

## `chain`

| Setting | Default | Meaning |
|---|---|---|
| `status_severity` | required | a whole number from 0 for every status of a stage |
| `raise_above` | required | a stage whose severity is above this raises; whole number from 0 |
| `history_size` | 1000 | events kept in memory; whole number from 1 |

## Service: `config/service.json`

Read by `serve` and `report`, as strictly as the file above.

| Setting | Meaning |
|---|---|
| `limits` | a list, one alarm code each: `code`, `metric`, `severity` (`info`, `warning`, `critical`), exactly one of `below` and `above`, and optionally `hysteresis`, `raise_after_s` and `clear_after_s` |
| `telemetry_lost_after_s` | a node that sends nothing for longer than this raises `telemetry_lost` |
| `resend_after_s` | the active alarms are sent again this often, so that a server that lost them has them again |

The shipped limits (silence below -50 dBFS for 10 s, deviation above 75 kHz, pilot outside 8 to 10 % and the others in the file) are starting values for the simulation; none has been compared with an instrument. `clock_drift_ppm` is taken without its sign.

## MQTT input: `config/mqtt.json`

Read by `serve`, strictly, and all the settings are present. Another file: `--mqtt-config FILE` or `NEXUSWAVE_MQTT_CONFIG`. A wrong setting stops the start.

| Setting | As shipped | Meaning |
|---|---|---|
| `enabled` | `false` | `true` reads the broker |
| `url` | `mqtts://127.0.0.1:8883` | `mqtts://` (certificate and name always checked) or `mqtt://`; no account in it |
| `username` | empty | account of the broker |
| `password_file` | empty | file with the password on one line; or `NEXUSWAVE_MQTT_PASSWORD`, not both |
| `ca_file` | empty | PEM of the authority of the installation; empty uses those of the system |
| `allow_plaintext` | `false` | needed for `mqtt://` to a broker outside this computer |
| `client_id` | `nexuswave-monitoring` | name of the connection; two services need different ones |
| `keepalive_s` | 30 | 5 to 3600 |
| `max_message_bytes` | 16384 | 256 to 65536; a longer message is thrown away as it arrives |

`serve` reads two environment variables besides the MQTT ones: `NEXUSWAVE_INGEST_TOKEN`, required unless `--dry-run`, and `NEXUSWAVE_READ_TOKEN`, when the server asks for one.

## History: `config/history.json`

All the settings are present. Another file: `--history-config FILE`.

| Setting | As shipped | Meaning |
|---|---|---|
| `retention_hours` | 24 | how long the points of the charts are kept; 24 to 8760 |
| `step_s` | 10 | what one point covers, in seconds; 1 to 600 |
| `summary_days` | 400 | how long the daily summaries and the alarm history are kept; 31 to 3660 |
| `max_points` | 5000000 | most points of all series together; the oldest go first |

## Web page: `config/web.json`

Off as shipped. The first six settings are present in every file; the others may be left out and then take the value shown. Another file: `--web-config FILE` or `NEXUSWAVE_MONITORING_WEB_CONFIG`; `--web` turns the page on without changing the file.

| Setting | As shipped | Meaning |
|---|---|---|
| `enabled` | `false` | `true` serves the page |
| `host` | `127.0.0.1` | address to listen on |
| `port` | 18195 | port; 0 takes a free one |
| `cert_file` | empty | certificate (PEM) for HTTPS |
| `key_file` | empty | its key; both or neither |
| `allow_plaintext` | `false` | needed to serve plain HTTP outside this computer |
| `sign_in` | `server` | who gets in, see the table below |
| `server` | empty | address of NEXUSWAVE-SERVER for signing in; empty uses that of `serve --server` |
| `server_ca_file` | empty | PEM of the authority of an `https://` server; empty uses those of the system |
| `server_allow_plaintext` | `false` | needed to send passwords over `http://` to a server outside this computer |
| `session_grace_minutes` | 5 | while the server does not answer, how long a person already signed in may still read; 0 to 60, 0 ends it at once |
| `readings` | all four | what the Station tab asks the server for: `broadcast_log`, `silence`, `power`, `rds`; an empty list removes the tab |
| `metrics` | `false` | `true` answers `GET /metrics` in the text format of Prometheus, to the same callers that may read the page |

| `sign_in` | Accounts of the server | Keys of this service |
|---|---|---|
| `server` | yes | only while the server does not answer |
| `server_only` | yes | never |
| `server_and_keys` | yes | always |
| `keys` | no, the server is not asked | always; with no read key the loopback page is open to read |

The keys come from `NEXUSWAVE_MONITORING_READ_TOKEN` and `NEXUSWAVE_MONITORING_ADMIN_TOKEN` (at least 16 characters, different from each other). Outside this computer a read key is required with `sign_in` `keys`. Set the keys with `server` too, so that the page can be used while the server is down.

## Changes made on the page: `settings.json`

Written in the data folder (`--data`, or that of `--events`). It holds only what differs from the shipped files: the limits (on or off, value, hysteresis and delays), `retention_hours`, `summary_days` and the silences. An update of the service keeps it. A file that is not valid stops the start; deleting it goes back to the shipped values.
