# History, reports and web page

## Looking at it without equipment

```
python -m nexuswave_monitoring serve --demo
```

Then open `http://127.0.0.1:18195/`. Every reading is made up and marked as simulated; no message is sent, nothing is kept on disk and no server is needed or signed in to.

![The overview of the page with made-up readings](screenshots/monitoring-web.png)

The page, taken from the running service with `--demo`. Simulated data.

## With real inputs

```
python -m nexuswave_monitoring serve --chain --events events.jsonl --web
```

The page is off unless `--web` or [`config/web.json`](CONFIGURATION.md) turns it on. It has six parts, in English, Spanish, German, French, Italian, Japanese, Chinese and Portuguese:

* **Overview**: the last readings of each node and the active alarms.
* **Station**: what NEXUSWAVE-SERVER knows: the power level its timetable asks for, the live texts of the RDS of a node, the changes of source because of silence and the broadcast log. Only for a person signed in, with the roles of the server (the RDS is not shown to an observer). Each part has a switch, kept in the browser, and `readings` in the settings. The power level is computed by the server, not measured. A server that does not have a part says so.
* **Charts**: one reading of one node, with the mean, the range from minimum to maximum and the limits; also as a table.
* **Alarms**: the active ones, the silences and the history.
* **Reports**: of a day or a month, in UTC, as a page to print (or save as PDF), CSV or JSON.
* **Settings**: the limits of the alarms and how long the data is kept.

Readings and alarms that come from simulated data say so on the page and in the reports.

## Signing in

With `sign_in` `server`, as shipped, the page asks for the user and the password of NEXUSWAVE-SERVER and, when the account has a second factor, its code or a recovery code. The server needs a data folder and at least one account (see its documentation). The other ways are in [CONFIGURATION.md](CONFIGURATION.md).

| Role | Reads | Limits and retention | Silences |
|---|---|---|---|
| administrator, technician | yes | yes | yes |
| operator | yes | no | yes |
| observer | yes | no | no |

While the server does not answer, the page offers the access key of this service instead.

## Checking it on the machine of the server

Ports: the page listens on **18195** (this computer only), NEXUSWAVE-SERVER on **18190** (this computer only), and Studio over HTTPS on **18543**.

1. With the server installed and running, create the first account in Studio if there is none.
2. In a copy of this repository on that machine, try the page without touching the installed services (`--dry-run` sends no alarm to the server):

   ```
   export NEXUSWAVE_MONITORING_ADMIN_TOKEN="$(openssl rand -hex 24)"
   echo "$NEXUSWAVE_MONITORING_ADMIN_TOKEN"   # the key for when the server is down
   export NEXUSWAVE_READ_TOKEN="$(sudo sed -n 's/^NEXUSWAVE_READ_TOKEN=//p' /opt/nexuswave/etc/server.env)"
   PYTHONPATH=src python3 -m nexuswave_monitoring serve --dry-run --chain --web --data /tmp/nexuswave-monitoring
   ```

3. From another computer open a tunnel, `ssh -L 18195:127.0.0.1:18195 user@machine`, and open `http://127.0.0.1:18195/` there. No port has to be opened on the machine.
4. Sign in with the account. Then stop the server (`sudo systemctl stop nexuswave-server`), wait some seconds, reload: the page offers the access key. Start it again (`sudo systemctl start nexuswave-server`).

For the installed service, put the settings in `/opt/nexuswave/etc/monitoring-web.json` (the content of `config/web.json` with `enabled` `true`) and name the file in a drop-in, which the installer does not overwrite:

```
sudo systemctl edit nexuswave-monitoring
[Service]
Environment=NEXUSWAVE_MONITORING_WEB_CONFIG=/opt/nexuswave/etc/monitoring-web.json
```

To open it to the network instead of using a tunnel, set `host`, `cert_file` and `key_file`; the key must be readable by the user `nexuswave`, which the key of Studio is not.

## What is kept

Points of `step_s` seconds (lowest, mean and highest) for `retention_hours`, 24 as shipped. A summary per day, node and reading, and the alarm history, for `summary_days`, 400 as shipped. They are in `history.sqlite` of the data folder. A history file that is damaged is renamed and a new one is started; one that cannot be opened is reported and the history is kept in memory, so that the alarms go on.

## Silences

A silence names a node and an alarm, or all of them, for 1 minute to 7 days. While it lasts no message about them is raised or sent again to the server; clearing is still sent. The alarm is shown and kept in the history as silenced.

## HTTP interface

The token of a session, or a key when keys are accepted, goes in `Authorization: Bearer`. Everything below but the first two needs one, except on an open loopback page (`sign_in` `keys` with no read key).

| Method and path | What it does |
|---|---|
| `GET /api/session` | anyone: how to sign in and, with a token, who is signed in |
| `POST /api/signin` | anyone: `name`, `password` and `code` of the second factor; answers `token`, `name`, `role` |
| `POST /api/signout` | ends the session here and on the server |
| `GET /api/server?node=` | a person signed in: `power`, `rds`, `silence` and `broadcast_log` of the server |
| `GET /api/status` | last readings, active alarms, silences, what the caller may change |
| `GET /api/series` | the readings that have history |
| `GET /api/history?node=&metric=&hours=` | points of one reading and its limits |
| `GET /api/alarms/log` | the last 200 alarms |
| `GET /api/report?period=day&date=YYYY-MM-DD` | report; `period=month&date=YYYY-MM`; `format=csv` |
| `GET /api/settings` | limits and retention |
| `PUT /api/settings` | administrator or technician: `limits`, `retention_hours`, `summary_days` |
| `POST /api/silences` | administrator, technician or operator: `node_id`, `code`, `minutes`, `reason` |
| `DELETE /api/silences/<id>` | administrator, technician or operator |

Run against simulated readings, a stand-in of the server and NEXUSWAVE-SERVER on the loopback only; not on the board, not behind a proxy and not with real equipment.
