# Tests

```bash
python -m unittest discover -s tests
```

| File | What it checks |
|---|---|
| `test_alarms.py`, `test_limits.py` | rules, hysteresis, exact limits, life of an alarm |
| `test_chain.py`, `test_atomic.py` | chain messages, all stages or none |
| `test_delays_store.py` | delays, the event file, cut lines and rewriting |
| `test_nan.py`, `test_cli_and_strict_config.py`, `test_config_strict.py` | readings and settings that are refused, command line |
| `test_mqtt.py` | MQTT settings, every check of a message, packets, the connection with a stand-in broker |
| `test_mqtt_broker.py` | a real broker with TLS, accounts and an access list; skipped without mosquitto, run by the `MQTT broker` workflow |
| `test_docs.py` | the documentation names every setting and every linked document exists |

The tests are deterministic and need no hardware. Nothing has been tried with readings of real equipment.
