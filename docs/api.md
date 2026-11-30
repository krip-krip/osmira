# API d'OsmiraCore

Une seule API REST sert les postes, l'interface web et les futurs modules
(ADR 0005). Base : `http://<core>:8000/api`. Corps et réponses en JSON.
Documentation interactive générée par FastAPI : `http://<core>:8000/docs`.
Interface d'administration (HTML, mêmes règles que l'API) : `http://<core>:8000/`
(pages Matrix, Cameras, Stations, Media servers, Links).

Routes et champs JSON en anglais, comme tout le code (ADR 0008) : un poste
OsmiraCam s'appelle `station`. Modèle des données : `docs/modele-donnees.md`.

## Codes de réponse

| Code | Cas |
|---|---|
| `200` / `201` | lu / créé |
| `204` | supprimé |
| `304` | configuration inchangée (`If-None-Match`) |
| `404` | identifiant inconnu |
| `409` | conflit : identifiant déjà pris, `position` déjà utilisée, capacité de décodage dépassée |
| `422` | données invalides (champ manquant, règle `view` ⇒ `decode` non respectée, option de pilote refusée…) |

Les erreurs renvoient `{"detail": "<message lisible>"}`.

## Incrément 1 — configuration

### Santé
- `GET /api/health` → `{"status": "ok", "version": "<version du Core>"}`

### Sources
- `GET /api/sources` → liste
- `POST /api/sources` → création (`201`)
- `GET /api/sources/{id}`
- `PUT /api/sources/{id}` → remplacement complet
- `DELETE /api/sources/{id}` → supprime aussi ses droits (`204`)

Une **source** est un flux reçu dans le système (ADR 0017) : `id` (court,
fixé à la création) et `label` (texte de l'UMD par défaut). `media.type` :
type de flux, `srt` seulement pour l'instant. Une source avec un pilote
(`control.driver` différent de `none`) est une **caméra** pilotable.

Arrivée du flux (ADR 0011, 0017) : `via` = `direct` (depuis l'émetteur, par
défaut ; avec `mode` `caller` | `listener`, `host`, `port`) ou `media_server`
(avec `media_server_id` et `path`). Le Core calcule l'URL SRT ; `srt_url` en écriture **impose**
une autre URL (absent, `null` ou égal à l'URL calculée = URL calculée). En
lecture : `srt_url` (effective), `srt_url_computed`, `srt_url_overridden`.

```
curl -X POST localhost:8000/api/sources -H 'Content-Type: application/json' -d '{
  "id": "cam1", "label": "CAM 1",
  "media": {"via": "media_server", "media_server_id": "mtx", "path": "cam1"}}'
# → srt_url = srt://192.168.104.253:8890?mode=caller&streamid=read:cam1
```

Les postes ne reçoivent que `srt_url` (effective), `latency_ms` (20 par défaut)
et le format attendu ; `codec`, `width`, `height`, `fps` sont facultatifs (`null` = auto).
La lecture ajoute `received` (format réellement reçu par un poste en ligne :
`station_id`, `width`, `height`, `fps`, `seconds_since`, ou `null`) et
`warnings` (valeurs déclarées différentes du flux reçu).

`control.options` est vérifié d'après la description du pilote dans le
catalogue des postes (voir « Catalogue ») : type (`int`, `float`, `bool`,
`str`, `choice`), choix permis, option inconnue refusée (`422`). Une valeur
`null` = valeur par défaut du pilote, non enregistrée. Un pilote qu'aucun poste
n'a annoncé est accepté tel quel (agent plus récent que ce que le Core a vu) ;
`driver` `none` n'a pas d'options.

`control.password` est accepté en écriture mais jamais renvoyé : la lecture
donne `"password_set": true|false`. En `PUT`, un `password` absent conserve
l'ancien ; `""` l'efface.

```
curl -X POST localhost:8000/api/sources -H 'Content-Type: application/json' -d '{
  "id": "cam1", "label": "CAM 1",
  "media":   {"srt_url": "srt://192.168.104.253:8890?mode=caller&streamid=read:cam1",
              "latency_ms": 20, "codec": "hevc", "width": 1920, "height": 1080, "fps": 50},
  "control": {"driver": "panasonic_aw", "host": "192.168.105.51", "port": 80,
              "username": "admin", "password": "…", "options": {}}
}'
```

### Postes (`stations`)
- `GET /api/stations` · `POST /api/stations` · `GET|PUT|DELETE /api/stations/{id}`

```
curl -X POST localhost:8000/api/stations -H 'Content-Type: application/json' \
  -d '{"id": "panelTest", "label": "Cadreur 1", "max_decoders": 4}'
```

### Droits
- `GET /api/stations/{id}/rights` → droits du poste, triés par `position`
- `PUT /api/stations/{id}/rights/{source_id}` → crée ou remplace le droit
- `DELETE /api/stations/{id}/rights/{source_id}` (`204`)

```
curl -X PUT localhost:8000/api/stations/panelTest/rights/cam1 -H 'Content-Type: application/json' \
  -d '{"position": 1, "decode": true, "view": true, "control": true}'
```

### Configuration d'un poste (lue par le Pi)
- `GET /api/stations/{id}/config`
  - en-tête `ETag: "<version>"` ;
  - avec `If-None-Match: "<version>"` → `304` sans corps si rien n'a changé.

```json
{
  "station": {"id": "panelTest", "label": "Cadreur 1", "max_decoders": 4},
  "version": "sha256:3f2a…",
  "sources": [
    {
      "id": "cam1", "label": "CAM 1", "position": 1,
      "rights": {"decode": true, "view": true, "control": true},
      "media":   {"type": "srt", "srt_url": "srt://192.168.104.253:8890?mode=caller&streamid=read:cam1",
                  "latency_ms": 20, "codec": "hevc", "width": 1920, "height": 1080, "fps": 50},
      "control": {"driver": "panasonic_aw", "host": "192.168.105.51", "port": null,
                  "username": null, "password": null, "options": {}}
    }
  ],
  "input": {
    "output": 1,
    "profile": {"id": "ds4-soft", "label": "DS4 soft",
                "match": {"input": "evdev", "usb_ids": ["054c:05c4", "054c:09cc"]},
                "long_press_s": 1.5,
                "rumble": {"camera_error": false, "preset_store": false,
                           "preset_recall": false},
                "axes": {"ABS_X": {"action": "pan", "deadzone": 0.15, "curve": 2.0,
                                   "invert": false, "max_speed": 0.5,
                                   "range": "stick", "direction": 1}},
                "buttons": {"BTN_SOUTH": {"action": "preset", "number": 1}}}
  }
}
```

- Seules les sources avec `decode` apparaissent, triées par `position`.
  Aucune limite globale du nombre de sources : seule la capacité
  `max_decoders` de chaque poste compte.
- **Bloc `control`** (pilote, adresse, identifiants de la caméra) :
  seulement pour les sources où le poste a le droit `control` et dont le
  pilote n'est pas `none` ; `null` sinon. Le poste pilote la caméra
  lui-même (ADR 0004).
- **Bloc `input`** : sortie vidéo dont la manette pilote la caméra, et
  profil de la manette (`null` : profil intégré de l'agent). Modifier le
  profil utilisé ou la sortie suivie change la `version`.
- Changer les droits d'un poste (ajouter, retirer, réordonner des sources)
  change sa `version` : le poste recharge sa config (signal `config_changed`
  par SSE, incrément suivant).
- `version` = `sha256:` + empreinte du JSON canonique (clés triées, sans
  espaces) de l'objet **sans** le champ `version`.

### Profils de manette (ADR 0016)

- `GET /api/input-profiles` — liste ; chaque profil indique les postes qui
  l'utilisent (`stations`).
- `POST /api/input-profiles` — `{"id", "label", "gamepad": "ds4", "data": {…}}`
  (`data` : format du bloc `input.profile` ci-dessus, sans `id` ni
  `label`) ; `409` si l'identifiant existe, `422` si le profil est invalide
  (action inconnue, zone morte hors 0–0,9, contrôle absent du modèle de
  manette…).
- `GET|PUT|DELETE /api/input-profiles/{id}` — modifier un profil l'envoie
  aussitôt aux postes qui l'utilisent (`config_changed`) ; le supprimer les
  ramène au profil intégré de l'agent.
- `GET /api/input-profiles/gamepads` — modèles de manette : contrôles (codes
  evdev) et profil par défaut.
- `GET|PUT /api/stations/{id}/control` — `{"profile_id": "ds4-soft" | null,
  "output": 1}` : profil du poste et sortie suivie par sa manette ; `409` si
  la sortie n'existe pas sur le poste.

Réglages par axe : `max_speed` (sensibilité : vitesse atteinte en bout de
course, 0 à 1), `deadzone` (0 à 0,9), `curve` (exposant, 1 = linéaire),
`invert`, `range` (`stick` | `trigger`) et `direction` (±1, gâchettes).
Boutons : `preset` (`number`, 1–100), `select_source` (`target` :
`previous` | `next` | numéro), `stop`, `autofocus` (`on`), `speed`
(`axis`, `value`). Axe `select_source` (croix) : négatif = source
précédente, positif = suivante (`invert` les échange). `rumble` : vibration
sur `camera_error`, `preset_store`, `preset_recall`, chacune `false` par
défaut.

### Caméra affichée par sortie (matrice, ADR 0009)

Une **destination** est une sortie vidéo d'un poste (`outputs` sorties par
poste, 1 par défaut). Le choix est un état, hors configuration versionnée.

- `GET /api/stations/{id}/outputs` → `[{"output": 1, "source_id": "cam2"}]`
  (`null` : aucun choix du Core)
- `PUT /api/stations/{id}/outputs/{output}/selection` avec
  `{"source_id": "cam2"}` : le poste doit avoir le droit `view` sur la source
  (sinon `409`) ; sortie inexistante : `404`.
- `GET /api/matrix` → la matrice complète pour l'interface :

```json
{
  "sources": [{"source_id": "cam1", "label": "CAM 1"}, …],
  "destinations": [
    {"station_id": "panelTest", "station_label": "Cadreur 1", "output": 1,
     "selected": "cam2", "allowed": ["cam1", "cam2", "cam3", "cam4"],
     "cells": {"cam1": "shown", "cam2": "pending", "cam3": "ready",
               "cam4": "idle", "cam5": "forbidden"}}
  ]
}
```

`cells` : état de chaque source sur cette sortie, couleur de la case dans la
page Matrix (une couleur, pas de texte) ; du plus fort au plus faible :

| État | Couleur | Sens |
|---|---|---|
| `shown` | bleu | à l'écran, d'après l'état remonté par le poste |
| `pending` | orange | demandée par le Core, pas encore à l'écran ; le reste tant que le poste ne l'affiche pas (hors ligne compris) |
| `ready` | vert | décodée par le poste avec du signal : bascule immédiate |
| `no_signal` | vert pâle | décodée, sans signal en ce moment |
| `idle` | vide | droit `view`, mais pas décodée (au-delà des entrées de `osmiracam-player`, poste hors ligne) |
| `forbidden` | X | pas de droit `view` |

Le poste envoie son état **aussitôt après chaque bascule** (en plus du signal
de vie de 5 s) et la grille se recharge chaque seconde : l'orange passe au
bleu en une seconde environ.

Retirer le droit `view` (ou supprimer la source, ou la sortie) efface la
sélection correspondante.

### Événements d'un poste (SSE)

- `GET /api/stations/{id}/events` — connexion permanente ouverte par le poste
  (`curl -N` pour la voir). Un commentaire de maintien (`: ping`) passe quand
  rien ne se passe.

| Événement | Données | Quand |
|---|---|---|
| `state` | `{"config_version": "sha256:…", "selections": [{"output": 1, "source_id": "cam2"}], "sources": [{"source_id": "cam2", "tally": "pgm", "umd": "CAM 2"}]}` | à chaque connexion, en premier |
| `select` | `{"output": 1, "source_id": "cam2"}` (`null` : choix effacé) | la source choisie pour une sortie change |
| `config_changed` | `{"version": "sha256:…"}` | la configuration du poste change : le poste refait `GET /config` |
| `tally` | `{"source_id": "cam2", "tally": "pgm"}` (`off` \| `pvw` \| `pgm`) | le tally d'une source que le poste décode change |
| `umd` | `{"source_id": "cam2", "text": "PLATEAU LARGE"}` | le texte affiché de l'UMD change (texte forcé, ou nom de la source) |

`sources` de `state`, `tally` et `umd` ne concernent que les sources que le
poste décode. `umd` est le texte **à afficher** : le texte forcé, sinon le nom
de la source ; renommer une source sans texte forcé envoie donc aussi `umd`.
Une source qui arrive sur le poste (nouveau droit) part de la configuration
(tally `off`, son nom) : `tally` et `umd` ne suivent que si son état diffère.
Le tally et l'UMD ne font pas partie de la configuration versionnée.

Seuls les vrais changements sont envoyés (pas d'événement si on re-choisit la
même source ou si une autre station change). Après une coupure, le poste se
reconnecte et repart de l'événement `state`. À l'arrêt (Ctrl+C, SIGTERM,
relance `--reload`), le Core ferme lui-même les flux : sans cela uvicorn
attendrait leur fin indéfiniment. Le poste se reconnecte alors au nouveau
processus.

```
curl -N localhost:8000/api/stations/panelTest/events
```

### État d'un poste (signal de vie)

- `POST /api/stations/{id}/status` — envoyé par l'agent toutes les 5 s
  (`status_interval_s`) ; réponse `204`, `404` si le poste n'est pas déclaré.
  Les champs inconnus sont ignorés (un agent plus récent reste accepté).

```json
{
  "agent_version": "0.1.0",
  "hostname": "panelTest",
  "addresses": ["10.7.1.30", "100.83.219.117"],
  "config_version": "sha256:…",
  "selected_source": "cam2",
  "player": {
    "running": true,
    "shown_source": "cam2",
    "sources": [{"source_id": "cam1", "state": "streaming", "fps": 49.9, "mbps": 16.2,
                 "width": 1920, "height": 1080, "connects": 1, "decode_errors": 0,
                 "last_error": "",
                 "srt": {"rtt_ms": 4.8, "recv_mbps": 12.2, "bandwidth_mbps": 600.0,
                         "latency_ms": 20, "buffer_ms": 1, "packets": 69041,
                         "lost": 5218, "retrans": 5972, "dropped": 173, "belated": 1495}}],
    "outputs": [{"output": 1, "connected": true, "screen": "HDMI-A-1 1920x1080@50",
                 "selected_source": "cam2", "shown_source": "cam2"},
                {"output": 2, "connected": false, "screen": null,
                 "selected_source": "cam1", "shown_source": "cam1"}]
  },
  "hardware": {"model": "Raspberry Pi 4 Model B Rev 1.5", "arch": "aarch64", "ram_mb": 905,
               "os": "Debian GNU/Linux 13 (trixie)", "kernel": "6.12…", "python": "3.13.5"},
  "system": {"uptime_s": 3600, "temp_c": 51.6, "mem_available_mb": 450,
             "cma_free_mb": 71, "cma_total_mb": 512},
  "catalog": {"drivers": [{"name": "panasonic_aw", "label": "Panasonic AW (HTTP)",
                           "capabilities": {"pan_tilt": true, "zoom": true, "focus": true,
                                            "autofocus": true, "presets": 100},
                           "options": [{"name": "min_interval_ms", "type": "int",
                                        "label": "Minimum gap between commands (ms)",
                                        "default": 40, "choices": []}]}],
              "inputs": [{"name": "evdev", "label": "USB gamepad (Linux evdev)"}],
              "gamepads": [{"id": "ds4", "label": "Sony DualShock 4",
                            "usb_ids": ["054c:09cc"], "controls": [...]}]}
}
```

- `catalog` (ADR 0015) : ce que l'agent sait faire, envoyé à chaque état
  (`osmiracam-ptz catalog` l'affiche). Le Core garde le dernier reçu dans sa
  propre table : un état sans `catalog` (agent ancien) ne l'efface pas, et il
  reste connu quand le poste est éteint. Il n'est pas répété dans le `status`
  renvoyé par `GET /status` (`"catalog": null`).

- `srt` : statistiques SRT vues par le poste (récepteur, ADR 0013), lues
  dans `osmiracam-player`. Compteurs cumulés depuis la connexion (une reconnexion fait
  changer `connects`) ; `dropped` = paquets jamais arrivés à temps (image
  abîmée). `null` ou absent si l'entrée n'est pas connectée ou si le lecteur
  est ancien.
- `GET /api/stations/{id}/status` → `online` (dernier état reçu il y a moins de
  `OSMIRACORE_ONLINE_TIMEOUT_S`, 15 s par défaut), `last_seen` (UTC),
  `seconds_since`, `config_up_to_date` (la version appliquée par le poste
  est-elle la version actuelle ?) et le dernier `status` reçu.
- `player.outputs` : une entrée par sortie vidéo du poste. `connected` :
  écran trouvé au démarrage du lecteur ; `screen` : connecteur et mode (`null`
  sans écran) ; `selected_source` : source choisie par le Core, telle que le
  poste la connaît ; `shown_source` : source réellement sur cette sortie.
  Absent avec un agent ancien (seul `shown_source`, sortie 1).
- `GET /api/matrix` : chaque destination porte aussi `online`, et pour une
  station en ligne ce qu'elle dit de cette sortie : `connected`, `screen`,
  `shown` (`null` si inconnu : hors ligne, agent ancien, lecteur arrêté).
  L'interface affiche « ▣ écran », « no screen », et « showing … » quand la
  source à l'écran n'est pas celle choisie. `cells` en découle (voir Matrice).
- L'état contient aussi `metrics` (toutes les 5 s) : `cpu_pct`, `load1`,
  `cpu_mhz`, `temp_c`, `throttled` (drapeaux du Pi : bit 0 sous-tension, 1
  fréquence limitée, 2 bridage, 3 limite thermique ; bits 16–19 : depuis le
  démarrage), `mem_total_mb`, `mem_available_mb`, `swap_used_mb`,
  `cma_total_mb`, `cma_free_mb`, `disk_used_pct`, `uptime_s`, `net` (par
  interface : `rx_mbps`, `tx_mbps`, `rx_dropped`, `errors`) et `processes`
  (`ptzview` — le player, nom gardé jusqu'à l'étape 4 de l'ADR 0019 —, `agent` : `cpu_pct`, `rss_mb`).
- `GET /api/stations/{id}/metrics?since=&until=&points=` : courbes de ces
  mesures par tranches (`series` : moyenne, mais minimum pour la RAM et la
  CMA libres et maximum pour la température ; `under_voltage` / `throttled` à
  1 si un épisode a eu lieu dans la tranche), `net` par interface, `sources`
  (i/s, erreurs de décodage), `latest` (dernières valeurs) et `summary` (CPU
  et température maximaux, CMA et RAM minimales, durées de sous-tension et de
  bridage, redémarrages). Par défaut depuis le démarrage du Core.

### Catalogue (pilotes, entrées, manettes ; ADR 0015)

- `GET /api/stations/{id}/catalog` → dernier catalogue du poste :
  `station_id`, `received_at` (UTC), `agent_version`, `catalog` ; `null` si le
  poste n'en a encore envoyé aucun.
- `GET /api/catalog` → `drivers` : union des pilotes des postes, triés par
  nom, chacun avec `stations` (postes qui le connaissent) ; la description vient
  du catalogue le plus récent. `stations` : le catalogue de chaque poste.
- Interface web : menu « Driver » de la page Sources (pilotes connus), champs
  d'options dessinés d'après la description du pilote (vide = valeur par
  défaut) ; JSON libre pour un pilote qu'aucun poste n'a annoncé. La liste des
  sources signale (⚠) un poste qui a le droit `control` sur une source mais ne
  connaît pas son pilote, ou n'a pas encore envoyé de catalogue. La page d'un
  poste montre son catalogue.

### Pilotes déclaratifs (ADR 0018)

Un pilote déclaratif est une définition JSON écrite dans le Core (format :
`docs/drivers/declarative.md`). Le corps de `POST` et `PUT` **est** la
définition.
- `GET /api/drivers` → liste : `name`, `label`, `definition`, `capabilities`
  (déduites des commandes), `sources` (sources qui l'utilisent).
- `POST /api/drivers` (`201`) · `GET|PUT|DELETE /api/drivers/{name}`.
  `422` : définition refusée, avec l'endroit (`commands.zoom.query.cmd: unknown
  value encoding 'sped'`) ; `409` : nom déjà pris, `none`, ou nom d'un pilote
  intégré annoncé par un poste ; `DELETE` refusé (`409`) tant qu'une source
  l'utilise. Le nom ne change pas (`PUT` avec un autre nom : `422`).
- `GET /api/drivers/examples` → exemples livrés avec le Core.
- Une source qui l'utilise a `control.driver` = son nom et pas d'options. La
  configuration du poste porte alors `control.definition` (sinon `null` :
  pilote intégré à l'agent). Modifier un pilote utilisé change la `version`
  des configurations concernées.
- Le catalogue d'un agent annonce ses moteurs : `"engines": {"http": 1}` ; la
  page Sources signale un poste qui ne sait pas exécuter un pilote déclaratif.

### Serveurs média et statistiques SRT (ADR 0010)

- `GET|POST /api/media-servers`, `GET|PUT|DELETE /api/media-servers/{id}` :
  `{"id": "mtx", "label": "MediaMTX régie", "api_url": "http://192.168.104.253:9997",
  "api_username": null, "api_password": null, "enabled": true}`. Mot de passe en
  écriture seule (`password_set`). La lecture ajoute `state` : `reachable`,
  `last_ok`, `last_error`, `version` de MediaMTX, nombre de chemins (`paths`).
- `srt_address` du serveur : hôte:port appelé par les postes (vide à la
  création = hôte de l'API, port 8890). Le changer recalcule l'URL des sources
  qui l'utilisent (sauf URL imposée). `DELETE` refusé (`409`) si des sources
  l'utilisent.
- `GET /api/media-servers/{id}/paths` : médias exposés, lus **en direct** dans
  MediaMTX : `reachable`, `error`, `srt_address_detected` (lu dans la config
  MediaMTX) et `paths` (`name`, `ready`, `source_type`, `codec`, `width`,
  `height`, `readers`, `sources` du Core qui l'utilisent).
- `GET /api/srt/links` : liaisons vues dans les 15 dernières secondes.

| Champ | Sens |
|---|---|
| `link` | `source` (source → MediaMTX, côté récepteur) ou `station` (MediaMTX → poste, côté émetteur) |
| `path`, `source_id`, `station_id`, `remote_addr` | chemin MediaMTX, source et poste reconnus, adresse vue par MediaMTX |
| `rtt_ms`, `mbps`, `link_capacity_mbps`, `buffer_ms` | valeurs instantanées |
| `interval_s`, `loss_percent`, `retrans_per_s`, `dropped` | sur le dernier intervalle (≈ 5 s) |
| `packets`, `packets_lost`, `packets_retrans`, `packets_dropped` | cumulés depuis le début de la connexion |

`dropped` / `packets_dropped` : paquets trop tard pour être lus. Liaison
`camera` : `packetsReceivedBelated` de MediaMTX (reçus après leur heure de
lecture), un **minimum** : MediaMTX ne compte pas un paquet jamais arrivé, et
son `packetsReceivedDrop` compte surtout des doublons (voir
`mesures/2026-11-28-srt-dropped-doublons.md`). Liaison `station` :
`packetsSendDrop` (abandonnés par l'émetteur).

- `GET /api/srt/samples?since=<ISO>&until=&source_id=&station_id=&link=&limit=` :
  relevés bruts (compteurs cumulés), du plus ancien au plus récent.
- Les sources ajoutent `server_stream` : le flux tel que MediaMTX le voit (`server_id`,
  `path`, `ready`, `codec`, `width`, `height`) ; un codec déclaré différent
  donne un `warning`.

### Liaisons (historique)

- `GET /api/links?since=<ISO>&until=<ISO>` : toutes les liaisons vues sur la
  période (par défaut depuis le démarrage du Core), actives ou terminées, une
  par **paire de bouts** :
  - `source_server` : source → serveur média (MediaMTX, côté réception) ;
  - `server_station` : serveur média → poste (MediaMTX côté envoi + ce que le
    poste remonte) ; lecteur non signé : `station_id` = `?<adresse>` ;
  - `source_station` : source → poste en direct (ce que le poste remonte).

  Champs : `id`, `kind`, `source_id`, `server_id`, `path`, `station_id`,
  `active`, `first_seen`, `last_seen`, `duration_s` ; SRT (`null` en direct) :
  `connections`, `packets`, `packets_lost`, `packets_retrans`,
  `packets_dropped`, `loss_percent`, `rtt_avg_ms`, `rtt_max_ms`, `mbps_avg` ;
  poste (`null` côté source → serveur) : `fps_avg`, `fps_min`, `no_picture_s`
  (temps sans image), `decode_errors`, `reconnects` ; SRT vu par le poste
  (`null` s'il ne le remonte pas) : `station_packets`, `station_lost`,
  `station_retrans`, `station_dropped`, `station_loss_percent`,
  `station_rtt_avg_ms`, `station_latency_ms` (dernière latence négociée). Les
  connexions successives et redémarrages du lecteur sont additionnés.
- `GET /api/links/series?id=<id>&since=&until=&points=600` : courbes d'une
  liaison par tranches de temps (`t`, `rtt_ms`, `mbps`, `loss_percent`,
  `retrans_per_s`, `dropped`, `fps`, `station_mbps`, `decode_errors`,
  `station_rtt_ms`, `station_loss_percent`, `station_retrans_per_s`,
  `station_dropped` ; `null` = pas de donnée).

### Tally et UMD

Pour l'interface web (page Tally) et les modules (mélangeur). Chaque
changement part aussitôt par SSE aux postes qui décodent la source.

- `GET /api/tally` — état de toutes les sources : `source_id`, `label`,
  `tally`, `umd` (texte forcé, `null` : aucun), `umd_text` (texte affiché).
- `POST /api/tally` — `{"source_id": "cam1", "tally": "pgm"}` (`off` \| `pvw`
  \| `pgm`). Les autres sources ne changent pas : plusieurs sources peuvent être
  au PGM ; pour passer le PGM d'une source à l'autre, envoyer les deux.
- `POST /api/umd` — `{"source_id": "cam1", "text": "PLATEAU LARGE"}` ; vide ou
  `null` : retour au nom de la source. Une ligne, 64 caractères au plus.
- L'état est gardé en base (il survit à un redémarrage du Core) et supprimé
  avec la source.

```
curl -X POST localhost:8000/api/tally -H 'content-type: application/json' \
     -d '{"source_id": "cam1", "tally": "pgm"}'
```

## Prévu (incréments suivants, à préciser le moment venu)

- Sites, prise de main.
- Authentification des postes par jeton (hors périmètre pour l'instant).
