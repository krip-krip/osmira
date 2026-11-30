# Modèle de données d'OsmiraCore

Ce document décrit ce que le Core sait du système. La colonne **Incr. 1**
indique ce qui est codé dans le premier incrément (configuration seulement) ;
le reste est prévu, pour que le schéma n'ait pas à être refait.

Conventions :
- tout ce qui apparaît dans le code est en anglais : entités, champs, JSON,
  routes (ADR 0008). Le « poste » OsmiraCam s'appelle `station` dans le code ;
- identifiants **texte** choisis par l'utilisateur (`cam1`, `panelTest`) :
  lisibles dans `curl`, stables dans la configuration des postes ;
- format d'un identifiant : lettres, chiffres, `-` et `_`, 1 à 32 caractères.

## Vue d'ensemble

```
Site 1───* Camera                Station 1───* Right *───1 Camera
Site 1───* Station               Station *───* InputProfile
Camera 1───1 CameraState (tally, UMD)
```

## Source — Incr. 1 (ADR 0017)

Une source = un flux reçu dans le système : un bloc **média** (comment le
recevoir) + un bloc **contrôle** (comment la piloter si c'est une caméra),
indépendants (ADR 0006). Sans pilote (`control.driver` = `none`), la source
n'est pas une caméra : elle se voit, mais ne se pilote pas.

| Champ | Type | Exemple | Notes |
|---|---|---|---|
| `id` | texte | `cam1` | identifiant fixe |
| `label` | texte | `CAM 1` | nom affiché : texte de l'UMD par défaut |
| **média** | | | |
| `media.type` | `srt` | `srt` | type de flux ; seul SRT pour l'instant |
| `media.via` | `direct` \| `media_server` | `direct` | d'où vient le flux : l'émetteur lui-même (par défaut) ou un serveur média (ADR 0011) |
| `media.media_server_id`, `media.path` | texte | `mtx`, `cam1` | via `media_server` |
| `media.mode` | `caller` \| `listener` | `caller` | via `direct` : rôle du poste |
| `media.host`, `media.port` | texte, entier | `192.168.105.51`, `2020` | via `direct` (hôte facultatif en listener) |
| `media.srt_url` | texte | `srt://192.168.104.253:8890?mode=caller&streamid=read:cam1` | URL **effective** : calculée, ou imposée (override) ; sans `latency=` |
| `media.latency_ms` | entier | `20` | en **millisecondes** |
| `media.codec` | `hevc` \| `h264` \| vide | vide | vide = auto |
| `media.width` / `media.height` | entier \| vide | vide | vide = auto |
| `media.fps` | entier \| vide | vide | vide = auto |
| **contrôle** | | | |
| `control.driver` | texte | `panasonic_aw` | nom du pilote de l'agent ; `none` = pas de pilotage |
| `control.host` | texte | `192.168.105.51` | |
| `control.port` | entier | `80` | |
| `control.username` | texte | `admin` | facultatif |
| `control.password` | texte | — | facultatif, **jamais renvoyé** par l'API de gestion |
| `control.options` | objet JSON | `{}` | paramètres propres au pilote |

Codec, taille et cadence sont **facultatifs** (« auto ») : les postes jouent ce
qu'ils reçoivent et le Core affiche le format **réellement reçu** (remonté par
les postes en ligne). Une valeur déclarée devient une valeur attendue : un
flux différent est signalé (`warnings`).

Plus tard : `site_id`, et des adresses média/contrôle différentes selon le
site du poste (un poste distant ne passe pas par le même MediaMTX).

## Station (poste) — Incr. 1

Un poste = un Raspberry Pi OsmiraCam.

| Champ | Type | Exemple | Notes |
|---|---|---|---|
| `id` | texte | `panelTest` | identifiant fixe, connu du Pi |
| `label` | texte | `Cadreur 1` | |
| `max_decoders` | entier | `4` | nombre de flux décodables en permanence (ADR 0002) |
| `outputs` | entier ≥ 1 | `1` | sorties vidéo (HDMI) : les destinations de la matrice |

Dernier état remonté par le poste (`POST /status`) : table `station_status`
(heure de réception côté Core + contenu JSON), une ligne par poste, supprimée
avec lui. Le poste est « en ligne » si cet état a moins de 15 s.

L'identifiant est le `station_id` de l'agent : par défaut le hostname du Pi.

Plus tard : `site_id`, `gamepad_profile_id`, jeton d'accès.

## Right (droit d'un poste sur une source) — Incr. 1

Une ligne par couple poste × source. Pas de ligne = aucun droit.

| Champ | Type | Notes |
|---|---|---|
| `station_id`, `source_id` | texte | clé du droit |
| `position` | entier ≥ 1 | ordre des sources sur le poste (cam1…camN de `osmiracam-player`) ; unique par poste |
| `decode` | booléen | le poste reçoit et décode le flux en permanence ; **compte dans `max_decoders`** |
| `view` | booléen | l'opérateur peut l'afficher ; implique `decode` (ADR 0002 : on n'affiche qu'un flux déjà décodé) |
| `control` | booléen | l'opérateur peut la piloter ; implique `view` |

Règles vérifiées à l'enregistrement :
- `view` ⇒ `decode`, `control` ⇒ `view` (sinon refus) ;
- nombre de droits `decode` du poste ≤ `max_decoders` (sinon refus) ;
- `position` unique par poste.

Plus tard : « source affichée » et « caméra pilotée » distinctes, prise de main
et arbitrage entre postes (qui pilote quoi à l'instant t).

## Selection (source affichée par sortie) — ADR 0009

État, pas configuration : ne change pas la version de config.

| Champ | Type | Notes |
|---|---|---|
| `station_id`, `output` | texte, entier | clé : une sortie d'un poste (1…`outputs`) |
| `source_id` | texte | source choisie ; le poste doit avoir le droit `view` |

Pas de ligne = aucun choix du Core (le poste affiche sa première source
visible). Effacée si le droit `view` disparaît, si la source est supprimée ou
si la sortie n'existe plus.

## MediaServer (serveur média) et SrtSample — ADR 0010

- **MediaServer** : `id`, `label`, `api_url`, `srt_address` (hôte:port que les
  postes appellent, ADR 0011), `api_username`, `api_password` (écriture
  seule), `enabled`. Non supprimable tant que des sources l'utilisent.
- **SrtSample** : un relevé par liaison toutes les 5 s, gardé 7 jours : `ts`,
  `server_id`, `link` (`source` | `station`), `path`, `source_id`, `station_id`,
  `connection_id`, `remote_addr`, `rtt_ms`, `mbps`, `link_capacity_mbps`,
  `packets`, `packets_lost`, `packets_retrans`, `packets_dropped`, `buffer_ms`.
  Pas de clé étrangère : l'historique survit aux sources et postes supprimés.

## StationSample (ce que remonte un poste)

Une ligne par source reçue à chaque état d'un poste (toutes les 5 s), plus une
ligne par poste (`source_id` vide : température, CMA libre). Champs : `ts`,
`station_id`, `source_id`, `via_server_id` et `via_path` (comment la source
arrivait à ce moment ; vides = en direct), `state`, `fps`, `mbps`, `width`,
`height`, `connects`, `decode_errors` (cumulés depuis le lancement du lecteur),
SRT vu par le poste (ADR 0013, cumulés depuis la connexion) : `srt_rtt_ms`,
`srt_mbps`, `srt_bandwidth_mbps`, `srt_latency_ms`, `srt_buffer_ms`,
`srt_packets`, `srt_lost`, `srt_retrans`, `srt_dropped`, `srt_belated` ;
`temp_c`, `cma_free_mb`. Purgé avec les relevés SRT (7 jours). Seule source
de statistiques des liaisons directes ; pour les liaisons par un serveur
média, complète la vue de l'émetteur (MediaMTX).

## StationMetric (mesures système d'un poste)

Une ligne par état reçu (5 s) : CPU, charge, fréquence, température,
drapeaux d'alimentation/bridage du Pi, RAM, swap, CMA, disque, durée de
fonctionnement, CPU et mémoire de `osmiracam-player` et de l'agent, réseau par
interface (JSON). Table à part (sans toucher aux tables existantes), purgée
avec les autres relevés (7 jours).

## InputProfile (profil de manette) — ADR 0016

Bibliothèque de profils (table `input_profiles`) : `id`, `label`,
`gamepad` (modèle de manette du Core, `ds4`), `data` (JSON) : `match`
(module d'entrée et identifiants USB), `long_press_s`, `rumble` (vibration
sur erreur caméra, preset mémorisé, preset rappelé, chacune désactivée par
défaut), `axes` (fonction, zone morte, courbe, inversion, vitesse max =
sensibilité, stick ou gâchette ; ou changement de source pour la croix) et `buttons` (preset, source
précédente/suivante/n°, stop, autofocus, vitesse). Même format que
l'agent (`modules/osmiracam/src/osmiracam/control/mapping.py`), validé par le Core
(`ProfileData`). Modèles de manette (contrôles, dessin, profil par défaut) :
`core/src/osmiracore/gamepads/`.

## StationControl (manette d'un poste) — ADR 0016

Table `station_control`, une ligne par poste qui a un réglage : `profile_id`
(NULL = profil intégré de l'agent ; un profil supprimé y revient),
`output` (sortie vidéo dont la manette pilote la caméra). Pas de ligne =
profil intégré, sortie 1. Table à part plutôt que des colonnes de
`stations` : pas de migrations (ADR 0008), les bases existantes restent
utilisables.

## StationCatalog (catalogue d'un poste) — ADR 0015

Table `station_catalog`, une ligne par poste qui a envoyé un catalogue :
`received_at`, `agent_version`, `payload` (pilotes : nom, libellé, capacités,
options ; types d'entrée ; modèles de manette). Mise à jour à chaque état qui
contient un `catalog` ; un agent ancien qui n'en envoie pas ne l'efface pas.
Table à part de `station_status` pour cette raison. Sert au menu « pilote »
de la page Sources, à la vérification des `control.options` et aux
avertissements (pilote inconnu d'un poste qui a le droit `control`).

## SourceState (tally et UMD d'une source)

| Champ | Type | Exemple | Sens |
|---|---|---|---|
| `source_id` | identifiant | `cam1` | clé, supprimé avec la source |
| `tally` | `off` \| `pvw` \| `pgm` | `pgm` | tally de la source |
| `umd` | texte ou vide | `PLATEAU LARGE` | texte forcé de l'UMD ; vide : le nom de la source |

État d'exploitation, comme Selection : pas de ligne = tally `off` et nom de la
source. Modifié par la page Tally ou un module (mélangeur) via
`POST /api/tally` et `POST /api/umd`, poussé par SSE aux postes qui décodent
la source. Ne fait **pas** partie de la configuration versionnée. Plusieurs
sources peuvent être au PGM.

## Prévu, hors incrément 1

- **Site** : `id`, `label`, adresse du MediaMTX, réseau caméras.

## Configuration d'un poste

Calculée à la demande (`GET /api/stations/{id}/config`) à partir de Station,
Right et Camera ; elle n'est pas stockée. Sa **version** est l'empreinte
SHA-256 de son contenu (JSON canonique) : elle change dès qu'une donnée qui
la concerne change, et seulement dans ce cas. Exemple : `docs/api.md`.

Elle contient, par source décodée, le bloc **média** et, seulement pour
les sources où le poste a le droit `control` (et un pilote autre que
`none`), le bloc **`control`** avec ses identifiants. Au niveau du poste, le
bloc **`input`** : sortie suivie par la manette et profil (ou `null` pour le
profil intégré de l'agent).

Pas de limite globale du nombre de sources : seule la capacité
`max_decoders` de chaque poste limite les flux qu'il reçoit.
