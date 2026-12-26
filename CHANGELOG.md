# Changelog

## [Unreleased]

- Shared project tool: `ctest` runs with `--no-tests=error`, so a test build that registers no test fails instead of passing.
- The changelog is no longer merged with `merge=union`, which left entries repeated or in the wrong section.
- Fixed: a report file too large to be sent also held back the smaller files that came after it (a large PDF kept the CSV out of the e-mail); each file that fits within the limit is now sent.

## [0.0.6] - Reports by email and Telegram, filtered history and metrics

- Alarm history of the page: filtered by node and severity, and the whole history kept downloaded as CSV.
- Charts: the points of the reading on screen are downloaded as CSV.
- `GET /metrics` for Prometheus with the last readings, the silent nodes and the active alarms; off as shipped (`metrics` in the web settings) and only for who may read the page. Tried with simulated readings only.
- Overview: nodes that are silent or in alarm come first, a silent one says for how long, and a reading beyond its limit is marked.
- A tone and a browser notice for each new critical alarm, off until switched on in that browser.
- Each scheduled report can reach e-mail and Telegram: it is offered to the server, which sends it by the channels set up there (off from the factory), with its own switch `send_server`; a channel that fails is a notice on the page. Tried against a stand-in server only.
- Stations (named groups of nodes) and their comparison for a day, week or month with the one before it: readings, alarms raised and time with an alarm, a critical one or without data.
- Weekly reports, the report of one station, and downloads as PDF (made by the service, without a new dependency, in the eight languages) besides CSV and JSON.
- Scheduled reports and comparisons written to the data folder, with retention, and notices on the page; alarms `report_attention` and `report_failed` to the server when a station had too long a critical alarm or a report could not be written. Off as shipped; the scheduled reports, the comparison, the downloads and the alarms each have their switch. Tried with simulated readings only.
- The password and access key fields of the web page have an eye that shows what is typed and hides it again; a test stops a secret field without one.

## [0.0.5] - Web with the sign-in of the server users

- The web page signs people in with their account of NEXUSWAVE-SERVER, second factor and recovery codes included, and its roles say who changes limits (administrator, technician) and silences (also operator). The keys of this service are accepted only while the server does not answer. `sign_in` chooses between this, accounts only, both, or keys only. A page that used only keys needs `sign_in` `keys` to work as before.
- Station tab of the web page: the power level of the timetable of the server, the live texts of the RDS, the changes because of silence and the broadcast log, read with the account of the person signed in. Each part can be switched off, in the settings (`readings`) and in the browser.
- New optional settings of the web page: `sign_in`, `server`, `server_ca_file`, `server_allow_plaintext`, `session_grace_minutes` and `readings`. The page is still off as shipped.
- Sign-in form of its own, the signed-in name and role in the header, and forms closed to whoever may not use them, in the eight languages.
- README (eight languages): the sections on what the repository does today and the number of automated tests are up to date.
- CI: a push starts the workflows only on `main`, so a pull request is no longer checked twice.

## [0.0.4] - Monitoring service and thresholds

- History of the readings and of the alarms (SQLite, standard library): points with lowest, mean and highest value for 24 hours as shipped (up to a year), and daily summaries and alarm history for 400 days. A history that cannot be opened or written does not stop the alarms.
- Daily and monthly reports (UTC), as a page to print, CSV and JSON.
- Web page of the service in eight languages, white, silver and blue: last readings, charts with limits, alarms, silences, reports and settings. Off as shipped, on the loopback; a token and HTTPS are needed outside this computer, and changes need the administrator token.
- The limits of the alarms (on or off, value, hysteresis, delays) and the retention can be changed while running; only what differs from the shipped files is kept, in `settings.json`.
- Silences with a mandatory end (at most 7 days): no message is raised or sent again to the server while they last; the alarm is still shown and recorded.
- `serve --demo`: made-up readings, marked as simulated, to look at the page; nothing is sent or kept. Tried only with made-up and simulated readings, on the loopback; not on hardware.
- `serve` can read the readings the nodes publish over MQTT (`config/mqtt.json`, off as shipped): telemetry of `audio/mpx|source|processing/status` and the status of the chain, each message checked for size, topic and exact form; TLS and an account, without a new dependency. Tried with made-up readings, a stand-in broker and a real broker in GitHub Actions; not on hardware, and no node image publishes readings yet.
- Service package `nexuswave-monitoring-X.Y.Z.tgz` (`tools/make_package.py`, also made by the package build), which the installer of NEXUSWAVE-SERVER runs as a service.
- The message of an alarm of simulated readings ends with `[simulated]`: with the new option `serve --simulated`, when the telemetry says `"simulated": true`, or when the audio chain of the server is simulated.
- Fixed: an alarm sent again lost its message on the server.
- Fixed: when the server did not answer at start, its active alarms were never read and could stay active for ever; they are now asked for again until it answers. A report counts such an alarm from when it began.
- CodeQL workflow: newer pinned version of the CodeQL action.
- The project manifest and the texts of the README files (eight languages) describe what the repository does today in place of calling it a skeleton.
- README (eight languages): the quick facts give the number of automated tests. The list of repositories includes NEXUSWAVE-IOS.

## [0.0.3] - Monitoring service and thresholds

- Fixed: an answer of the server that was cut short or was not HTTP stopped the service with an error; it is now treated as a server that cannot be reached.
- Fixed: a number too large for a float (a reading, a packet counter, a setting or the time of a recorded message) stopped the service or the report; it is now refused. A `limits` setting that is not a list of objects is refused with a `ValueError`.
- Fixed: when the standard input could not be read, `serve` waited for ever; it now says so, ends and returns an error.
- Tests of those cases, with stand-in servers on the loopback.
- README (eight languages): describe the service that raises alarms from the telemetry of the nodes and sends them to the server.
- Service (`serve`): reads the telemetry of the nodes (and optionally the audio chain of the server), raises alarms for silence, level, frequency deviation, stereo pilot, RDS injection, temperature, buffer, packet loss, clock drift and lost data, and sends them to NEXUSWAVE-SERVER as `node.alarm.event` messages. Limits in `config/service.json`.
- Reports (`report`, and `serve --report`): range of every reading and time each alarm was active. Simulated readings only.
- Fixed: a mistyped setting name in the configuration was ignored in silence, a second rule for the same metric replaced the first, severities and `raise_above` accepted booleans and cut fractions down, and `history_size` accepted 0 (no event was kept). All are refused with a `ValueError`.
- Documentation of architecture, installation, configuration, programming interface, security and tests (`docs/`), with a test that keeps it in step with the code.
- Alarm rules accept `raise_after_s` and `clear_after_s`: a change of state happens only after the value has stayed there that long. The time of each reading is given by the caller; events carry it. None by default, so the behaviour of the shipped configuration is the same.
- Alarm events can be kept in a file (`nexuswave_monitoring.store.EventStore`): one JSON object per line, limited by number and optionally by age, rewritten atomically; a line cut by a power loss is skipped and counted. Host tests only.
- Screenshots in the eight READMEs, taken from the running software (`docs/screenshots/`); the captions say where the data comes from. The `Screenshots` workflow of NEXUSWAVE-DOCS takes them again.

## [0.0.2] - First release

- Manual build workflow (`.github/workflows/package-build.yml`): the Python wheel, with `SHA256SUMS`, a build manifest and a build-provenance attestation. It signs and publishes nothing.

- README (eight languages) and `docs/`: the server does not use this library yet, and it is the alarm engine that keeps the history. The repository structure figure lists the folders the repository has now.
- The configuration is now read strictly: a limit must be a finite number (NaN, infinity, a boolean or text are refused with a `ValueError` instead of silently disabling the rule or failing later), and a hysteresis must be finite and not a boolean (a NaN hysteresis used to make an active alarm clear at once). The command line refuses NaN and infinity as limit or reading with a usage error instead of a traceback. Tests cover the command line and `python -m`, which were not exercised before. Host tests only; nothing verified on hardware.

- `ingest_chain` is now all-or-nothing: every stage is validated before any alarm changes, and the alarm state and history are restored if applying fails, so a bad stage in the middle of a message no longer leaves a partial state. Host tests only; nothing verified on hardware.

- A reading that is not a finite number (NaN, infinity, a boolean or another type) is now rejected with a `ValueError` instead of being compared against the limits: every comparison with NaN is false, so a NaN used to clear an active alarm. Host tests only; nothing verified on hardware.

- Tests of limits and failures of the alarm engine and the configuration: exclusive limits and the exact hysteresis boundary, the life cycle after a clear, the bounded history, independence of nodes and metrics, malformed chain messages, and missing, mistyped or broken configuration files. Deterministic, without hardware.

- README (eight languages) regenerated from the shared source: the overview now states the alarm rules over the chain status and their configuration file.
- Alarm rules over the status of a signal chain: every stage of a `chain_status` message gets its own alarm, raised from a configurable severity.
- Alarm rules accept a hysteresis, so an alarm clears only once the value is back inside the limits by a margin; the default is none and the previous behaviour is kept.
- The rules, the severity of each status and the history size are read from the new `config/monitoring.json` file.
- Tests of the chain rules, the hysteresis and the configuration, all deterministic and without hardware.
- The project manifest states its level of evidence (`evidence`: `none`, nothing has been shown to work on a bench or in use) and whether the repository depends on hardware (`hardware_bound`: `false`).

### Changed

- The banner has the same composition as in the sister ecosystem: the emblem on the left, the name, the group and the technologies.
- The name and e-mail of the author are now in the file headers and in an author section of the README in the eight languages.
- The shared validator requires `evidence` and `hardware_bound` in the project manifest.
- The workflows use the newer pinned versions of the actions they call.

## [0.0.1]

- Repository skeleton: manifest, documentation in eight languages, shared checks and CI.
- Telemetry, health and alarm service used by the server: first minimal structure with its tests.
