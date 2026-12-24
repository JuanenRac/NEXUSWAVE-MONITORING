# Security

* The library listens on no port and runs no program. `serve` sends alarm messages to the server it is told, with the ingest token from the environment. Over plain HTTP the token travels unencrypted.
* The web page is off as shipped. When on, it listens on the loopback; on another address the service does not start without HTTPS unless `allow_plaintext` says so, and with `sign_in` `keys` without a read key.
* People sign in with their account of NEXUSWAVE-SERVER. The server checks the password and the second factor; the service keeps neither, never follows a redirection and uses no proxy of the environment for these calls. The token of the server stays in the service: the browser gets another one. Sessions are in memory only, end after 30 minutes unused or 12 hours, and at a restart.
* The account is asked again at most 30 seconds later, and before every change. Removing it, or changing its password or role, takes effect then.
* While the server does not answer, a person already signed in can only read, for `session_grace_minutes`; a removed account cannot be noticed during that time. The keys of this service are accepted then, unless `sign_in` is `server_only`. Whoever can stop the server from answering can make the keys count: protect them as passwords.
* The server counts wrong passwords against the address of this service, not of the browser.
* With `sign_in` `keys` and no read key, whoever reaches the loopback reads the page, also through a proxy of the same computer: set the key in that case.
* Changes need a role of the server (limits and retention: administrator or technician; silences: also operator) or the administrator key. They are written to the log of the service with the name and the address they came from. Ten wrong tokens or passwords in five minutes block the address for a while.
* The page loads nothing from outside, has a strict content security policy and keeps the token only for the browser tab. On the loopback it answers only to the names of this computer.
* The service keeps no accounts and no roles of its own: those are of NEXUSWAVE-SERVER.
* A silence holds back alarm messages, also critical ones, for at most seven days. An alarm already on the server stays there as it is.
* The MQTT input is off as shipped. When on, the service connects out to the broker and only subscribes. Every message is checked for size and form before it is a reading; the checks do not say who sent it: the access list of the broker has to give each node only its own topics. `mqtt://` sends the password unencrypted.
* It trusts its caller: who may send a reading or acknowledge an alarm has to be decided by the program that uses it.
* The history (`history.sqlite`) and `settings.json` are in the data folder, with the permissions of the process.
* The event file holds node identifiers, metric names and values. It is created with the permissions of the process.
* The event file is for one writer: two processes appending and compacting the same file can lose events.
* An alarm is information. It is not a protection of equipment: critical protections are physical or in an independent controller.
