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

The package reads no environment variable.
