# Security

* The library listens on no port and runs no program. `serve` sends alarm messages to the server it is told, with the ingest token from the environment. Over plain HTTP the token travels unencrypted.
* The web page is off as shipped. When on, it listens on the loopback; on another address the service does not start without a read token, and without HTTPS unless `allow_plaintext` says so.
* Without a read token, whoever reaches the loopback reads the page, also through a proxy of the same computer: set the token in that case.
* Changes (limits, retention, silences) need the administrator token; without one nothing can be changed. They are written to the log of the service with the address they came from. Ten wrong tokens in five minutes block the address for a while.
* The page loads nothing from outside, has a strict content security policy and keeps the token only for the browser tab. On the loopback it answers only to the names of this computer.
* The page has no accounts and no roles: those are of NEXUSWAVE-SERVER.
* A silence holds back alarm messages, also critical ones, for at most seven days. An alarm already on the server stays there as it is.
* The MQTT input is off as shipped. When on, the service connects out to the broker and only subscribes. Every message is checked for size and form before it is a reading; the checks do not say who sent it: the access list of the broker has to give each node only its own topics. `mqtt://` sends the password unencrypted.
* It trusts its caller: who may send a reading or acknowledge an alarm has to be decided by the program that uses it.
* The history (`history.sqlite`) and `settings.json` are in the data folder, with the permissions of the process.
* The event file holds node identifiers, metric names and values. It is created with the permissions of the process.
* The event file is for one writer: two processes appending and compacting the same file can lose events.
* An alarm is information. It is not a protection of equipment: critical protections are physical or in an independent controller.
