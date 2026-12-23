# Architecture

A library. It opens no connection, has no clock of its own and runs no service.

| Module | Part |
|---|---|
| `alarms` | rules (limits, hysteresis, delays) and the life of an alarm: raised, acknowledged, cleared |
| `chain` | reads the configuration, turns `chain_status` messages and readings into events |
| `store` | keeps the events in a file, limited by number and age |
| `cli` | tries one rule with numbers given on the command line |

The caller passes the readings and their time in, and receives events. Active alarms are kept in memory only: after a restart they are raised again by the next reading out of limits, without their acknowledgement. NEXUSWAVE-SERVER does not use the library yet.
