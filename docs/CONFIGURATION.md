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
