<p align="center">
  <img src="images/NEXUSWAVE_BANNER.svg" alt="NEXUSWAVE-MONITORING banner" width="100%">
</p>

# NEXUSWAVE-MONITORING

<p align="center">
  <a href="README.md">English</a> |
  <a href="README_spa.md">Español</a> |
  <a href="README_deu.md">Deutsch</a> |
  <a href="README_fra.md">Français</a> |
  <b>Italiano</b> |
  <a href="README_jpn.md">日本語</a> |
  <a href="README_zho.md">简体中文</a> |
  <a href="README_por.md">Português</a>
</p>

### Servizio di telemetria e allarmi del server

<p align="center">
  <img src="https://img.shields.io/badge/License-GPL--3.0--or--later-0284c7.svg" alt="License">
  <img src="https://img.shields.io/badge/Version-0.0.1-1d4ed8.svg" alt="Version">
  <img src="https://img.shields.io/badge/Maturity-scaffolding-94a3b8.svg" alt="Maturity">
</p>

---

**A che punto è:** la versione 0.0.1 è uno scheletro. Esiste una struttura minima con i suoi test; le funzioni descritte sotto sono previste. Nulla è stato provato su hardware reale.

## Panoramica

NEXUSWAVE è una piattaforma modulare di nodi, sottosistemi e strumenti per generare, elaborare, distribuire, sorvegliare e controllare la radiodiffusione FM analogica. Lavora con MPX in banda base; non genera né amplifica RF.

La libreria che il server usa per trasformare telemetria e rapporti di stato in allarmi e storico. Decide quando un allarme viene attivato, riconosciuto e cancellato.

## Stato del progetto

🟢 Fatto e verificato · 🟡 Funziona con limiti noti · 🟠 Parziale o non verificato · 🔴 Non fatto

| Area | Stato | Cosa significa |
|---|---|---|
| Software | 🟠 | Scheletro minimo; le funzioni previste non sono scritte. |
| Test | 🟠 | I test coprono solo lo scheletro. |
| Hardware | 🔴 | Nulla è stato eseguito su hardware reale. |
| Documentazione | 🟠 | Otto README e prime note; crescerà con il codice. |

## Ambito previsto

- Regole di allarme con soglie
- Ciclo attivato, riconosciuto e cancellato
- Storico degli eventi conservato dal server

## Architettura

<p align="center">
  <img src="images/architecture.svg" alt="NEXUSWAVE-MONITORING - Architettura" width="100%">
</p>

Parti principali: Alarm rules, Alarm state, History.

## Struttura del repository

<p align="center">
  <img src="images/repository-structure.svg" alt="NEXUSWAVE-MONITORING - Struttura del repository" width="100%">
</p>

## Per iniziare

Clona il repository ed esegui il controllo e i test (Python 3.11 o superiore; gli altri strumenti dipendono dal linguaggio del repository):

```bash
git clone https://github.com/JuanenRac/NEXUSWAVE-MONITORING.git
cd NEXUSWAVE-MONITORING
python tools/nexuswave_ci_validate.py
python tools/nexuswave_project_tool.py build-test .
```

## Regole di base

- Qui nulla è validato su hardware reale; i risultati vengono da documenti, test o simulatori.
- Le protezioni critiche sono fisiche o in un controllore indipendente; nessun ruolo o comando le esclude e ogni nodo resta autonomo.
- Al banco usa un carico fittizio o nessuno stadio RF e rispetta la legge del tuo paese.

## Repository collegati

[NEXUSWAVE-SERVER](https://github.com/JuanenRac/NEXUSWAVE-SERVER) · [NEXUSWAVE-NETWORK](https://github.com/JuanenRac/NEXUSWAVE-NETWORK) · [NEXUSWAVE-DOCS](https://github.com/JuanenRac/NEXUSWAVE-DOCS) · [NEXUSWAVE-CORE](https://github.com/JuanenRac/NEXUSWAVE-CORE) · [NEXUSWAVE-API](https://github.com/JuanenRac/NEXUSWAVE-API)

## Licenza

GPL-3.0-or-later. Vedi [LICENSE](LICENSE). Controlla le licenze del codice di terzi prima di riutilizzarlo.
