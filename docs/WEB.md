# History, reports and web page

## Looking at it without equipment

```
python -m nexuswave_monitoring serve --demo
```

Then open `http://127.0.0.1:18195/`. Every reading is made up and marked as simulated; no message is sent and nothing is kept on disk.

![The overview of the page with made-up readings](screenshots/monitoring-web.png)

The page, taken from the running service with `--demo`. Simulated data.

## With real inputs

```
python -m nexuswave_monitoring serve --chain --events events.jsonl --web
```

The page is off unless `--web` or [`config/web.json`](CONFIGURATION.md) turns it on. It has five parts, in English, Spanish, German, French, Italian, Japanese, Chinese and Portuguese:

* **Overview**: the last readings of each node and the active alarms.
* **Charts**: one reading of one node, with the mean, the range from minimum to maximum and the limits; also as a table.
* **Alarms**: the active ones, the silences and the history.
* **Reports**: of a day or a month, in UTC, as a page to print (or save as PDF), CSV or JSON.
* **Settings**: the limits of the alarms and how long the data is kept.

Readings and alarms that come from simulated data say so on the page and in the reports.

## What is kept

Points of `step_s` seconds (lowest, mean and highest) for `retention_hours`, 24 as shipped. A summary per day, node and reading, and the alarm history, for `summary_days`, 400 as shipped. They are in `history.sqlite` of the data folder. A history file that is damaged is renamed and a new one is started; one that cannot be opened is reported and the history is kept in memory, so that the alarms go on.

## Silences

A silence names a node and an alarm, or all of them, for 1 minute to 7 days. While it lasts no message about them is raised or sent again to the server; clearing is still sent. The alarm is shown and kept in the history as silenced.

## HTTP interface

Tokens go in `Authorization: Bearer`. Reading needs the read or the administrator token when a read token is set.

| Method and path | What it does |
|---|---|
| `GET /api/status` | last readings, active alarms, silences |
| `GET /api/series` | the readings that have history |
| `GET /api/history?node=&metric=&hours=` | points of one reading and its limits |
| `GET /api/alarms/log` | the last 200 alarms |
| `GET /api/report?period=day&date=YYYY-MM-DD` | report; `period=month&date=YYYY-MM`; `format=csv` |
| `GET /api/settings` | limits and retention |
| `PUT /api/settings` | administrator: `limits`, `retention_hours`, `summary_days` |
| `POST /api/silences` | administrator: `node_id`, `code`, `minutes`, `reason` |
| `DELETE /api/silences/<id>` | administrator |

Run against simulated readings and on the loopback only; not on the board, not behind a proxy and not with real equipment.
