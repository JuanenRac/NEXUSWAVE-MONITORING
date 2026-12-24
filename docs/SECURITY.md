# Security

* The library listens on no port and runs no program. Only `serve` sends anything: alarm messages to the server it is told, with the ingest token from the environment. Over plain HTTP the token travels unencrypted.
* The MQTT input is off as shipped. When on, the service connects out to the broker and only subscribes. Every message is checked for size and form before it is a reading; the checks do not say who sent it: the access list of the broker has to give each node only its own topics. `mqtt://` sends the password unencrypted.
* It trusts its caller: who may send a reading or acknowledge an alarm has to be decided by the program that uses it.
* The event file holds node identifiers, metric names and values. It is created with the permissions of the process.
* The event file is for one writer: two processes appending and compacting the same file can lose events.
* An alarm is information. It is not a protection of equipment: critical protections are physical or in an independent controller.
