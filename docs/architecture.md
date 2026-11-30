# Architecture

> Architecture cible en cours de mise en place : nodes, agent générique,
> modules et instances ([ADR 0019](decisions/0019-nodes-agents-modules-instances.md),
> [glossaire](glossary.md)). Ce document décrit l'état actuel ; il sera
> réécrit en anglais à l'étape 4 de la refonte.

## Trois chemins séparés

| Chemin | Trajet | Exigence | Si OsmiraCore tombe |
|---|---|---|---|
| **Vidéo** | caméras → MediaMTX → Pi (SRT) | latence minimale | continue |
| **PTZ** | manette (DualShock 4…) → Pi → caméra, en direct | latence minimale | continue |
| **Contrôle** | OsmiraCore ↔ Pi (REST + SSE) | fiabilité, pas de temps réel | le Pi garde sa dernière config ; tally/UMD figés |

```
                 ┌──────────────── OsmiraCore (Linux, VPS ou autre) ───────────────┐
                 │ Modèle : caméras, sites, postes, droits, profils d'entrée       │
                 │ Interface web · API REST · flux d'événements SSE                │
                 └──────────────┬───────────────────────────────▲──────────────────┘
          config, tally, UMD    │ SSE (poussé)                  │ REST (état, signal de vie)
                                ▼                               │
   ┌──────────────────────── Poste OsmiraCam (Raspberry Pi) ────┴───────┐
   │  agent (Python)                                                    │
   │   ├─ connecteur OsmiraCore (config enregistrée en local)           │
   │   ├─ entrées : manette (evdev) → événements génériques             │
   │   ├─ mappage : événements → actions (profil venant du Core)        │
   │   ├─ pilotes caméras : Panasonic, Sony, Canon…  ──────────────► caméras PTZ
   │   └─ pilote osmiracam-player en HTTP local                         │
   │  osmiracam-player (C) : N décodages HEVC permanents → HDMI, calques│
   └────────────────────▲───────────────────────────────────────────────┘
                        │ SRT/H.265
                   MediaMTX ◄──── caméras (SRT listener)
```

## Composants

### osmiracam-player — moteur vidéo d'OsmiraCam (C, ex-`osmiracam-player`)
- Reçoit 4 flux SRT (MPEG-TS/HEVC) depuis MediaMTX et les décode en permanence
  (FFmpeg `+rpt`, hwaccel `drm`, décodeur `rpi-hevc-dec`, images DRM PRIME en
  zéro copie).
- Affichage DRM/KMS atomique : la caméra choisie sur le plan primaire (format
  NV12 SAND), calques tally/UMD/NO SIGNAL sur un plan ARGB au-dessus, redessinés
  seulement quand l'état change.
- Bascule = changement de tampon au prochain rafraîchissement : 18 à 60 ms mesurés.
- Reconnexion automatique de chaque entrée (environ toutes les 2 s) ; dernière
  image figée + « NO SIGNAL » en cas de perte.
- API HTTP locale : `/status`, `/select/N`, `/tally/N/off|pvw|pgm`, `/label/N`,
  `/input/N` (nouvelle URL d'une entrée à chaud ; vide = désactivée).
- Nombre d'entrées réglable (`cameras`, 1 à 16, 4 par défaut ; `slots` de l'agent).
- Plusieurs sorties vidéo (`outputs`, 1 à 4) : un thread d'affichage par écran,
  chaque sortie montre sa caméra (`/output/M/select/N`).

### agent OsmiraCam (Python)
- **Connecteur Core** : récupère la configuration complète (versionnée), l'enregistre
  en local, écoute le flux SSE, envoie son état (signal de vie).
- **Pilotage** (détail : `pilotage.md`, ADR 0015), quatre couches :
  - **entrées** : un module par famille de périphériques (`evdev` : manettes,
    d'abord la DualShock 4 en USB ; plus tard MIDI, pupitre ; ADR 0016) →
    événements génériques (axe, bouton, périphérique perdu) ;
  - **mappage** : profil d'entrée défini dans OsmiraCore (zone morte, courbe,
    inversion, affectation des boutons) → actions génériques (vitesse
    pan/tilt/zoom, focus, presets, choix de caméra…) ;
  - **contrôleur** : caméra pilotée, fusion des entrées, sécurité « homme
    mort » (stop si le périphérique disparaît, si la caméra pilotée change, si
    l'agent s'arrête ou redémarre) ;
  - **pilotes caméras** : interface commune, une implémentation par marque,
    choisie par `control.driver`. Une base commune gère l'intervalle minimal
    entre commandes (seule la dernière valeur part), le stop prioritaire et la
    reconnexion.
  - L'agent annonce son **catalogue** (pilotes, types d'entrée) dans son signal
    de vie ; le Core s'en sert pour le menu des pilotes.
- Pilote `osmiracam-player` (bascule, tally, UMD). Tally et UMD reçus par SSE, poussés
  sur l'entrée de la caméra et écrits dans `osmiracam-player.conf` ; vérifiés à chaque
  signal de vie (5 s) contre le `/status` de `osmiracam-player`. Gardés en mémoire
  seulement : après un redémarrage de l'agent sans Core, tally éteint et nom
  des caméras ; pendant une coupure du Core, le dernier tally reste.

### OsmiraCore (Python, FastAPI)
- Modèle de données (première version, à détailler dans `docs/api.md`) :
  - **Site** : lieu physique, avec ses points d'accès (MediaMTX, réseau caméras).
  - **Source** (ADR 0017) : flux reçu dans le système (SRT pour l'instant),
    en direct depuis l'émetteur ou via un serveur média ; Id et Label (texte de
    l'UMD par défaut), site, bloc **média** (type, via, URL SRT, latence, codec,
    résolution, cadence). Une source peut être une **caméra** : bloc
    **contrôle** en plus (pilote, adresse, port, identifiants, options).
  - **Poste** : un Pi OsmiraCam, identifiant fixe, site, capacités (nombre de
    décodages possibles).
  - **Profil d'entrée** : bibliothèque de mappages de manette ; chaque poste
    en choisit un, et la sortie vidéo que suit sa manette (ADR 0016).
  - **Catalogue** : pilotes et types d'entrée annoncés par chaque poste.
  - **Droits** : par poste et par source : voir, décoder, piloter.
  - **État** : tally et UMD par source.
- Calcule pour chaque poste sa configuration (adresses média et contrôle selon
  le site du poste ; respect de la capacité de décodage).
- Matrice (ADR 0009) : choisit la source affichée sur chaque sortie vidéo de
  chaque poste ; envoyée par SSE, exécutée par le poste. La manette pourra
  aussi commuter (la dernière commande gagne).
- Distingue dès le modèle « source affichée » et « caméra pilotée » (identiques
  au départ).
- Prise de main / arbitrage entre opérateurs : géré par le Core ; en cas de
  coupure, les derniers droits connus s'appliquent.
- Supervision : état remonté par chaque poste toutes les 5 s ; statistiques
  SRT des deux liaisons (caméra → MediaMTX, MediaMTX → poste) lues dans l'API
  MediaMTX en lecture seule et gardées 7 jours (ADR 0010).
- SQLite au départ ; déployé en Docker.

## Communication OsmiraCore ↔ OsmiraCam (voir ADR 0005)

1. Au démarrage : `GET /api/stations/<id>/config` → configuration complète avec
   numéro de version ; enregistrée en local.
2. Connexion permanente `GET /api/stations/<id>/events` (SSE) : événements
   `state` (à la connexion), `select`, `config_changed`, puis `tally`, `umd`…
3. `POST /api/stations/<id>/status` toutes les quelques secondes (état + signal de vie).
4. Après une coupure : reconnexion SSE, nouvelle récupération de la config si la
   version a changé.

Une seule API sert les postes, l'interface web et les futurs modules
(un module mélangeur fera `POST /api/tally`).

## Points d'attention connus

- **Latence tally** : avec un Core distant, le tally traverse Internet
  (quelques dizaines de ms). Un relais local par site pourra venir plus tard
  sans changer l'API.
- **Arrêt des caméras** : si le Pi meurt brutalement en plein mouvement, certaines
  caméras continuent de bouger. À vérifier marque par marque.
- **Capacité de décodage** : 4 flux 1080p50 par Pi 4 ; probablement 5–6 en 25p,
  limité alors par la CMA (voir mesures).
- **Réseau** : le Pi doit joindre directement MediaMTX *et* le réseau des caméras.
