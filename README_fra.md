<!-- =============================================================================
NEXUSWAVE-MONITORING
Copyright (C) JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
GPL-3.0-or-later - see LICENSE
============================================================================= -->

<p align="center">
  <img src="images/NEXUSWAVE_BANNER.svg" alt="NEXUSWAVE-MONITORING banner" width="100%">
</p>

# NEXUSWAVE-MONITORING

<p align="center">
  <a href="README.md">English</a> |
  <a href="README_spa.md">Español</a> |
  <a href="README_deu.md">Deutsch</a> |
  <b>Français</b> |
  <a href="README_ita.md">Italiano</a> |
  <a href="README_jpn.md">日本語</a> |
  <a href="README_zho.md">简体中文</a> |
  <a href="README_por.md">Português</a>
</p>

### Service de télémétrie et d'alarmes du serveur

<p align="center">
  <img src="https://img.shields.io/badge/License-GPL--3.0--or--later-0284c7.svg" alt="License">
  <img src="https://img.shields.io/badge/Version-0.0.6-1d4ed8.svg" alt="Version">
  <img src="https://img.shields.io/badge/Maturity-scaffolding-94a3b8.svg" alt="Maturity">
</p>

---

**Où en est le projet :** version 0.0.6. Pour l'instant, il y a les premières pièces de la chaîne audio, essayées seulement avec des tests automatiques et en simulation ; les autres fonctions décrites ci-dessous sont prévues. Rien n'a été essayé sur du matériel réel.

| | |
|---|---|
| Tests | 171 (`unittest`) |

## Vue d'ensemble

NEXUSWAVE est une plateforme modulaire de nœuds, de sous-systèmes et d'outils pour générer, traiter, distribuer, surveiller et contrôler la radiodiffusion FM analogique. Elle travaille en MPX bande de base ; elle ne génère ni n'amplifie de RF.

Une bibliothèque et un service qui transforment la télémétrie des nœuds en alarmes et en historique et envoient les alarmes au serveur. Elle décide quand une alarme est levée, acquittée et effacée. Il propose aussi des règles d'alarme sur l'état de la chaîne audio, avec une alarme par étage déclenchée à partir d'une gravité configurable et une hystérésis facultative, ainsi qu'un fichier de configuration pour les règles, la gravité de chaque état et la taille de l'historique. Un service (serve) lit la télémétrie des nœuds et, sur demande, la chaîne audio du serveur, et envoie à NEXUSWAVE-SERVER des alarmes de silence, niveau, excursion de fréquence, pilote stéréo, injection RDS, température, tampon, perte de paquets, dérive d'horloge et absence de données ; un rapport donne la plage de chaque relevé. Essayé uniquement avec des relevés simulés. Il peut aussi lire les relevés que les nœuds publient par MQTT, en vérifiant la taille et la forme de chaque message (désactivé par défaut ; un nœud peut les publier, également désactivé par défaut, et aucun n'a été essayé sur une carte). Sa page web, désactivée à la livraison, permet de se connecter avec son compte NEXUSWAVE-SERVER et a un onglet station qui lit le niveau de puissance, les textes en direct du RDS, les changements dus au silence et le journal d'émission ; l'outil de mise à jour du serveur peut activer la page en HTTPS. Essayé sur PC et dans un conteneur, pas sur la carte.

## Captures d'écran

<p align="center">
  <img src="docs/screenshots/monitoring-alarm.png" alt="Sortie réelle de la commande qui essaie une règle d'alarme, avec des mesures inventées." width="100%">
</p>

<p align="center"><em>Sortie réelle de la commande qui essaie une règle d'alarme, avec des mesures inventées.</em></p>

## État du projet

🟢 Fait et vérifié · 🟡 Fonctionne avec des limites connues · 🟠 Partiel ou non vérifié · 🔴 Pas fait

| Domaine | État | Signification |
|---|---|---|
| Logiciel | 🟠 | Écrit en partie : l'état de la chaîne audio est fait et essayé en simulation ; les autres fonctions prévues ne sont pas écrites. |
| Tests | 🟠 | Tests automatiques avec des données synthétiques et des doublures ; ni matériel réel, ni vrai broker, ni navigateur. |
| Matériel | 🔴 | Rien n'a tourné sur du matériel réel. |
| Documentation | 🟠 | Huit README et premières notes ; elle grandira avec le code. |

## Périmètre prévu

- Règles d'alarme avec seuils
- Cycle levée, acquittée et effacée
- Historique des événements conservé par le serveur

## Architecture

<p align="center">
  <img src="images/architecture.svg" alt="NEXUSWAVE-MONITORING - Architecture" width="100%">
</p>

Parties principales: Alarm rules, Alarm state, History.

## Structure du dépôt

<p align="center">
  <img src="images/repository-structure.svg" alt="NEXUSWAVE-MONITORING - Structure du dépôt" width="100%">
</p>

## Démarrage

Clonez le dépôt puis lancez le contrôle et les tests (Python 3.11 ou plus récent ; les autres outils dépendent du langage du dépôt) :

```bash
git clone https://github.com/JuanenRac/NEXUSWAVE-MONITORING.git
cd NEXUSWAVE-MONITORING
python tools/nexuswave_ci_validate.py
python tools/nexuswave_project_tool.py build-test .
```

## Règles de base

- Rien ici n'est validé sur du matériel réel ; les résultats viennent de documents, de tests ou de simulateurs.
- Les protections critiques sont physiques ou dans un contrôleur indépendant ; aucun rôle ni commande ne les annule, et chaque nœud reste autonome.
- Au banc, utilisez une charge fictive ou aucun étage RF et respectez la loi de votre pays.

## Dépôts liés

**NEXUSWAVE** est composé de dépôts indépendants. Chacun a sa version, ses tests et son README ; voici toute la famille :

* **[NEXUSWAVE-DOCS](https://github.com/JuanenRac/NEXUSWAVE-DOCS)** - Documentation, marque et générateur de README de NEXUSWAVE
* **[NEXUSWAVE-CORE](https://github.com/JuanenRac/NEXUSWAVE-CORE)** - Contrats, modèles et schémas partagés de NEXUSWAVE
* **[NEXUSWAVE-API](https://github.com/JuanenRac/NEXUSWAVE-API)** - Contrat HTTP, WebSocket et MQTT versionné de NEXUSWAVE
* **[NEXUSWAVE-SDK](https://github.com/JuanenRac/NEXUSWAVE-SDK)** - Bibliothèques clientes de l'API NEXUSWAVE
* **[NEXUSWAVE-TEST](https://github.com/JuanenRac/NEXUSWAVE-TEST)** - Simulateurs, vecteurs de conformité et bancs de NEXUSWAVE
* **[NEXUSWAVE-AUDIO-DSP](https://github.com/JuanenRac/NEXUSWAVE-AUDIO-DSP)** - Algorithmes DSP réutilisables et moteurs MPX et RDS
* **[NEXUSWAVE-FIRMWARE](https://github.com/JuanenRac/NEXUSWAVE-FIRMWARE)** - Logiciel embarqué commun des nœuds NEXUSWAVE
* **[NEXUSWAVE-NODE-IP-MPX](https://github.com/JuanenRac/NEXUSWAVE-NODE-IP-MPX)** - Audio IP vers MPX stéréo et RDS
* **[NEXUSWAVE-NODE-RDS](https://github.com/JuanenRac/NEXUSWAVE-NODE-RDS)** - Nœud de génération RDS
* **[NEXUSWAVE-NODE-AUDIO-PROCESSOR](https://github.com/JuanenRac/NEXUSWAVE-NODE-AUDIO-PROCESSOR)** - Nœud de traitement audio et de redondance des sources
* **[NEXUSWAVE-NODE-MONITOR](https://github.com/JuanenRac/NEXUSWAVE-NODE-MONITOR)** - Moniteur et analyseur audio, MPX et RDS
* **[NEXUSWAVE-NODE-TRANSMITTER-CONTROL](https://github.com/JuanenRac/NEXUSWAVE-NODE-TRANSMITTER-CONTROL)** - Télémétrie, alarmes et contrôle autorisé d'émetteurs
* **[NEXUSWAVE-SERVER](https://github.com/JuanenRac/NEXUSWAVE-SERVER)** - Serveur d'API de NEXUSWAVE
* **[NEXUSWAVE-NETWORK](https://github.com/JuanenRac/NEXUSWAVE-NETWORK)** - Transport, découverte et communication sécurisée
* **NEXUSWAVE-MONITORING** (ce dépôt) - Service de télémétrie et d'alarmes du serveur
* **[NEXUSWAVE-UI](https://github.com/JuanenRac/NEXUSWAVE-UI)** - Composants web partagés et règles de design
* **[NEXUSWAVE-STUDIO](https://github.com/JuanenRac/NEXUSWAVE-STUDIO)** - Console web de NEXUSWAVE
* **[NEXUSWAVE-HMI-LOCAL](https://github.com/JuanenRac/NEXUSWAVE-HMI-LOCAL)** - Écran tactile local d'exploitation
* **[NEXUSWAVE-HARDWARE](https://github.com/JuanenRac/NEXUSWAVE-HARDWARE)** - Électronique, mécanique et chaîne MPX analogique
* **[NEXUSWAVE-TOOLS](https://github.com/JuanenRac/NEXUSWAVE-TOOLS)** - Utilitaires de test, de diagnostic et de maintenance
* **[NEXUSWAVE-UPDATER](https://github.com/JuanenRac/NEXUSWAVE-UPDATER)** - Installe et met à jour NEXUSWAVE sur un ordinateur
* **[NEXUSWAVE-ANDROID](https://github.com/JuanenRac/NEXUSWAVE-ANDROID)** - Exploitation et supervision à distance sur Android
* **[NEXUSWAVE-IOS](https://github.com/JuanenRac/NEXUSWAVE-IOS)** - Exploitation et supervision à distance sur iPhone
* **[NEXUSWAVE-WATCH-ANDROID](https://github.com/JuanenRac/NEXUSWAVE-WATCH-ANDROID)** - État et alarmes sur une montre Wear OS

## 👤 Auteur

**JuanenRac (Electro Hobby 3D)** · electrohobby3d@gmail.com

## Licence

GPL-3.0-or-later. Voir [LICENSE](LICENSE). Vérifiez les licences du code tiers avant de le réutiliser.
