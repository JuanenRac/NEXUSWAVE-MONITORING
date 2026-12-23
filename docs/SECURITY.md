# Security

* The library listens on no port and runs no program. Only `serve` sends anything: alarm messages to the server it is told, with the ingest token from the environment. Over plain HTTP the token travels unencrypted.
* It trusts its caller: who may send a reading or acknowledge an alarm has to be decided by the program that uses it.
* The event file holds node identifiers, metric names and values. It is created with the permissions of the process.
* The event file is for one writer: two processes appending and compacting the same file can lose events.
* An alarm is information. It is not a protection of equipment: critical protections are physical or in an independent controller.
