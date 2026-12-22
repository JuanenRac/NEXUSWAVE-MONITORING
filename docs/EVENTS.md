# Events

An alarm produces `raised`, `acknowledged` and `cleared` events. The alarm engine keeps a bounded history in memory. `nexuswave_monitoring.store.EventStore` can keep the events in a file too, one JSON object per line, with a limit by number (`history_size`) and, optionally, by age. The server is not connected to it yet.
