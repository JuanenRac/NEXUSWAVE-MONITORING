# Installation

A Python 3.11 package with no dependency outside the standard library.

```bash
git clone https://github.com/JuanenRac/NEXUSWAVE-MONITORING
cd NEXUSWAVE-MONITORING
python -m pip install .
```

The default configuration is read from `config/monitoring.json` of the repository. An installed wheel does not carry that file: pass your own to `load_config(path)`.

There is no service to start and no program of the ecosystem imports the library yet.
