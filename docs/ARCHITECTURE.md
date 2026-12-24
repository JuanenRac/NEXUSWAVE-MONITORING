# Architecture

A library, and on top of it a service (`serve`, see [SERVICE.md](SERVICE.md)) with a history and a web page ([WEB.md](WEB.md)). The library modules open no connection and have no clock of their own.

| Module | Part |
|---|---|
| `alarms` | rules (limits, hysteresis, delays) and the life of an alarm: raised, acknowledged, cleared |
| `chain` | reads the configuration, turns `chain_status` messages and readings into events |
| `store` | keeps the events in a file, limited by number and age |
| `cli` | tries one rule with numbers given on the command line |
| `service`, `run`, `link`, `mqtt` | the readings of the nodes in, alarm messages to the server out |
| `history` | points and daily summaries of the readings, alarm history and reports (SQLite) |
| `settings` | limits, retention and silences changed while running |
| `station` | the service with its history and settings, shared with the web page |
| `web` | the web page and its HTTP interface |
| `demo` | made-up readings |

The caller passes the readings and their time in, and receives events. Active alarms are kept in memory only: after a restart they are raised again by the next reading out of limits, without their acknowledgement. NEXUSWAVE-SERVER does not use the library yet.
