# Pilotage des caméras (PTZ)

Conception du pilotage des caméras depuis un poste OsmiraCam. Décision :
ADR 0015 (complète 0004 et 0006) et ADR 0016 (manette DualShock 4). Ce
document sert de référence pour les PR de l'étape 4 (voir `roadmap.md`).

## Objectifs

- Piloter **beaucoup de marques** de caméras. Le pilote de chaque caméra est
  **choisi dans une liste** dans OsmiraCore.
- Piloter depuis **plusieurs types de périphériques** : d'abord la manette
  **DualShock 4** (PS4) en USB, puis d'autres manettes, MIDI, pupitre du
  fabricant… (le clavier est écarté pour l'instant, ADR 0016).
- **Ajouter au fur et à mesure** une marque ou un périphérique sans toucher
  au reste du code.
- Sûreté : toute perte (périphérique, agent, réseau) doit **arrêter** la
  caméra, car les commandes sont des vitesses.

Règles reprises des ADR existants :
- les commandes vont **directement du Pi à la caméra**, jamais par le Core
  (ADR 0004) ;
- les périphériques sont **branchés sur le Pi** (USB, ou réseau vers le Pi) ;
- le Core fournit droits, paramètres de contrôle et profils ; s'il est
  injoignable, le poste continue avec les derniers connus.

## Les quatre couches de l'agent

```
 périphériques          mappage             contrôleur              pilotes
 (modules d'entrée)     (profil du Core)    (cœur, sans matériel)   (un par marque)

 DualShock 4 ─┐                                                    ┌─► panasonic_aw ─► AW-UE150
 (USB)        ├─► événements ─► profil ─► actions ─► caméra pilotée┼─► sony_cgi ─────► FR7
 pupitre ─────┘   génériques              génériques  sûreté, débit└─► fake (tests)
 (plus tard)      Axis, Button,           Speed,
                  DeviceLost              Preset…
```

Chaque couche ne connaît que les **types génériques** de ses voisines. Le
contrôleur ne sait pas qu'une manette PS4 existe, et le pilote Panasonic ne
sait pas d'où vient la commande. Ajouter un périphérique, c'est écrire un
module d'entrée (ou seulement un profil). Ajouter une marque, c'est écrire un
pilote.

Emplacement : module OsmiraCam, `modules/osmiracam/src/osmiracam/control/` (ADR 0019)

```
control/
  actions.py        actions génériques
  controller.py     caméra pilotée, sûreté, fusion des entrées
  mapping.py        profil → actions
  profiles.py       profils intégrés (DS4 par défaut)
  drivers/          __init__.py (registre), base.py, fake.py, panasonic_aw.py…
  inputs/           __init__.py (registre), base.py, fake.py, linux_evdev.py…
  controllers/      modèles de manettes (contrôles, codes) : ds4.py…
  cli.py            outil osmiracam-ptz
```

### 1. Modules d'entrée (`inputs/`)

Un module par **famille** de périphériques, pas par modèle :
- `evdev` (`linux_evdev.py`, dépendance `evdev`) : les **manettes** vues par
  Linux (`/dev/input/event*`, groupe `input`). La liste des périphériques est
  relue chaque seconde (branchement à chaud). Les autres périphériques sont
  ignorés : capteurs de mouvement et pavé tactile de la DS4 (qui sont des
  périphériques séparés), claviers, souris. Une nouvelle manette standard ne
  demande **qu'un profil**, pas de code ; décrire son modèle
  (`controllers/`) ajoute les noms des contrôles et son dessin dans le Core.
- plus tard : `midi`, `panasonic_rp` (pupitre réseau, voir plus bas)…
- `fake` : entrée programmable pour les tests.

Chaque module produit des **événements génériques** :

| Événement | Contenu |
|---|---|
| `Axis` | périphérique, nom de l'axe (`ABS_X`…), valeur normalisée -1..1 |
| `Button` | périphérique, nom du bouton (`BTN_SOUTH`…), appuyé/relâché (répétitions ignorées) |
| `DeviceAdded` | périphérique apparu : nom, identifiant USB, type |
| `DeviceLost` | périphérique disparu (débranché, erreur de lecture) |

Les codes sont les noms evdev quel que soit le module, et une gâchette au
repos vaut -1. La source est un identifiant stable :
`evdev:<fabricant>:<modèle>:<numéro>`, où le numéro est le numéro unique
du périphérique s'il en a un (la DS4 donne son adresse Bluetooth, aussi en
USB : même identifiant sur n'importe quel port), sinon son port USB
(`phys` ou le lien `/dev/input/by-path`), sinon son chemin `/dev/input`. Le
**type** de manette, lui, vient de l'identifiant USB fabricant:modèle, quel
que soit le port.

**Modèles de manettes** (`controllers/`) : pour chaque modèle connu, la liste
de ses contrôles (identifiant, code evdev, libellé, type `stick` |
`trigger` | `button` | `dpad`). Le Core s'en sert pour dessiner la manette.
DualShock 4 : `054c:05c4` et `054c:09cc`. Les codes sont ceux du pilote noyau
et restent à confirmer avec une vraie manette (`osmiracam-ptz monitor`). Le
pavé tactile et les capteurs ne sont pas utilisés.

Point important : un stick tenu immobile n'envoie **aucun** événement (evdev
ne signale que les changements). L'absence d'événement ne veut donc pas dire
« plus personne ». La sûreté se fonde sur la **présence du périphérique**,
pas sur le rythme des événements (voir Sûreté).

### 2. Mappage (`mapping.py`)

Un **profil** traduit les événements en actions. Les profils forment une
**bibliothèque** dans le Core (page Profiles, `/api/input-profiles`), et
chaque poste en choisit un, avec la sortie suivie par sa manette (page
Stations, `/api/stations/{id}/control`) ; sans choix, l'agent garde son
profil intégré (ADR 0016). Ils
s'éditent sur un **dessin de la manette** : on clique sur un contrôle, puis
on lui choisit une fonction.
- Axes : fonction (pan, tilt, zoom, focus), zone morte, courbe, inversion,
  vitesse maximale.
- Boutons :
  - vitesse **tant que le bouton est tenu** ;
  - preset : **appui court = rappel, appui long (~1,5 s) = mémorisation**,
    avec une vibration de confirmation ;
  - caméra précédente / suivante / précise ;
  - stop.
- Une seule couche : pas de bouton « shift ».

Format d'un profil (`control/mapping.py`, identifiants en anglais comme
tout le JSON ; profil DS4 intégré : `control/profiles.py`) :

```json
{
  "id": "ds4-default",
  "label": "DualShock 4 (default)",
  "match": {"input": "evdev", "usb_ids": ["054c:05c4", "054c:09cc"]},
  "long_press_s": 1.5,
  "rumble": {"camera_error": false, "preset_store": false, "preset_recall": false},
  "axes": {
    "ABS_X":  {"action": "pan",  "deadzone": 0.15, "curve": 2.0},
    "ABS_Y":  {"action": "tilt", "deadzone": 0.15, "curve": 2.0, "invert": true},
    "ABS_RY": {"action": "zoom", "deadzone": 0.15, "curve": 1.0, "invert": true},
    "ABS_Z":  {"action": "focus", "range": "trigger", "direction": -1, "max_speed": 0.4},
    "ABS_RZ": {"action": "focus", "range": "trigger", "direction": 1,  "max_speed": 0.4}
  },
  "buttons": {
    "BTN_SOUTH": {"action": "preset", "number": 1},
    "BTN_TL":    {"action": "select_source", "target": "previous"},
    "BTN_THUMBR": {"action": "autofocus", "on": true}
  }
}
```

- `match` : module d'entrée et identifiants USB (liste vide = tout
  périphérique de ce module) ; le premier profil qui correspond est pris,
  un périphérique sans profil est ignoré.
- Axe : `action` (`pan`, `tilt`, `zoom`, `focus`), `deadzone` (0 à 0,9),
  `curve` (exposant), `invert`, `max_speed` (0 à 1), `range` = `stick`
  (-1..1) ou `trigger` (repos -1 → 0..1, signé par `direction` ±1).
  Vitesse = signe × ((|v| − zone morte) / (1 − zone morte))^courbe × vitesse
  max, arrondie au centième. Plusieurs contrôles sur le même axe
  s'additionnent (L2 + R2 pour le focus). Une vitesse n'est envoyée que si
  elle change.
- `rumble` : vibration choisie **séparément** pour trois évènements —
  erreur caméra (`camera_error`), preset mémorisé (`preset_store`), preset
  rappelé (`preset_recall`) — tous **désactivés par défaut**, activables par
  profil dans le Core (choix du 2026-11-28).
- Axe `select_source` (la croix) : côté négatif = caméra précédente, côté
  positif = suivante (`invert` les échange), une fois par appui. Profil par
  défaut : croix ← → (et L1 / R1).
- Bouton : `speed` (`axis`, `value`, tant qu'il est tenu), `preset`
  (`number`), `select_source` (`target` : `previous`, `next` ou un numéro),
  `stop`, `autofocus` (`on`).
- **Sensibilité** : par axe, dans le profil (`max_speed`, `curve`), sans
  réglage à chaud sur la manette (choix du 2026-11-28). `osmiracam-ptz
  profile` affiche le profil intégré pour partir de lui ; le Core l'éditera
  (PR D).
- Pas de bouton stop dans le profil DS4 par défaut (choix du 2026-11-28) ;
  l'action reste disponible. Ce stop n'est pas verrouillé : un stick encore
  poussé relance aussitôt le mouvement.
- Zone morte de 0,15 sur les sticks de la DS4 : un stick relâché doucement
  peut rester à 0,15 (`mesures/2026-11-28-ds4-pi.md`).
- **Mémorisation sous garde-fou** : le mappage a un réglage `allow_store`.
  `osmiracam-ptz drive` le laisse désactivé par défaut (`--allow-store` pour
  l'activer) : un appui long ne fait alors rien, pour ne pas écraser un preset
  pendant un essai.

### 3. Actions génériques (`actions.py`)

| Action | Paramètres | Notes |
|---|---|---|
| `Speed` | `axis` (`pan`, `tilt`, `zoom`, `focus`), `value` en -1..1 | vitesse d'**un** axe ; 0 = arrêt de l'axe. pan : négatif = gauche ; tilt : négatif = bas ; zoom : négatif = grand angle ; focus : négatif = près |
| `AutoFocus` | `on` | |
| `PresetRecall` / `PresetStore` | `number` | |
| `SelectSource` | `previous` \| `next` \| numéro | bascule la source affichée (et pilotée) |
| `Stop` | | tout arrêter (produite aussi par la sûreté) |

Une action ne porte qu'**un** axe : deux périphériques peuvent ainsi piloter
des axes différents en même temps, la dernière commande gagnant axe par axe.

**Bascule à la manette** : la caméra change tout de suite sur le poste, puis
le poste le signale au Core pour que la matrice montre le vrai choix (la
dernière commande gagne, ADR 0009). La bascule marche même si le Core est
injoignable. Le réglage du poste dans le Core dit **quelle sortie vidéo**
suit la manette.

La liste s'allongera (iris, gain, balance des blancs…). Une action qu'un
pilote ne sait pas faire est ignorée, et ce pilote ne l'annonce pas dans ses
capacités.

### 4. Contrôleur (`controller.py`)

Le cœur, sans aucun matériel, donc entièrement testable avec `fake` :
- tient la **caméra pilotée** : par défaut la caméra affichée sur la sortie
  du poste (« caméra affichée » et « caméra pilotée » restent deux notions
  distinctes) ; refuse une caméra sans droit `control` ;
- **fusionne** plusieurs périphériques : la dernière commande gagne, axe par
  axe ;
- applique la **sûreté** (ci-dessous) ;
- passe les actions au pilote de la caméra pilotée.

### 5. Pilotes caméras (`drivers/`)

Classe de base commune `CameraDriver` (`drivers/base.py`), tout en vitesses
normalisées. Un pilote déclare qui il est et n'écrit que la traduction vers
son protocole :

```python
@register
class PanasonicAW(CameraDriver):
    name = "panasonic_aw"               # value of control.driver
    label = "Panasonic AW (HTTP)"       # shown in the Core's list
    capabilities = Capabilities(pan_tilt=True, zoom=True, focus=True, presets=100)
    options = (OptionSpec("...", "int", "..."),)   # driver-specific settings
    min_interval_s = 0.04               # brand limit between two commands

    async def _send_pan_tilt(self, pan: float, tilt: float) -> None: ...
    async def _send_zoom(self, speed: float) -> None: ...
    async def _send_focus(self, speed: float) -> None: ...
    async def _send_preset_recall(self, number: int) -> None: ...
    # _send_preset_store, _send_autofocus; _send_stop (default: every axis at 0)
```

Le contrôleur appelle, sans jamais attendre la caméra : `set_speeds`,
`preset_recall/store`, `autofocus`, `request_stop`. Il appelle aussi `stop`
(qui attend la confirmation, avec une limite de temps) et `close`.

La base gère ce qui est pareil partout :
- **débit limité** : seule la dernière valeur demandée part, au rythme
  autorisé par la marque (`min_interval`) ; les valeurs intermédiaires sont
  sautées. On ne fait jamais la queue derrière des commandes périmées ;
- **stop prioritaire** : il passe devant tout le reste ;
- n'envoie que les changements, sauf le **focus tenu** quand un pilote
  définit `focus_repeat_s` : la base le renvoie à ce rythme tant que la
  vitesse de focus n'est pas nulle (après pan/tilt et zoom). Sert aux
  caméras dont le focus ne prend que des positions (Sony FR7 : chaque appel
  devient un petit pas `AbsoluteFocus`) ;
- reconnexion et journal des erreurs.

Un pilote n'écrit que la **traduction** vers le protocole de sa marque.

**Registre et liste des pilotes.** Chaque pilote s'inscrit avec
`@register`. Les fichiers du dossier `drivers/` sont importés
automatiquement : ajouter un pilote, c'est ajouter un fichier. Le nom (`panasonic_aw`) est la valeur
de `control.driver` de la caméra dans le Core. Plus tard, des pilotes
pourront venir de paquets séparés (entry points Python) sans changer cette
interface.

**Options d'un pilote** : liste simple de champs (`name`, `type` :
`int` | `float` | `bool` | `str` | `choice`, `label`, `default`, `choices`).
Le Core s'en sert pour dessiner le formulaire de la caméra. Les valeurs vont
dans `control.options`.

## Liste des pilotes dans le Core (catalogue remonté)

Les pilotes sont du code de l'agent. C'est donc **le poste qui annonce** ce
qu'il sait faire :
1. l'agent ajoute à son signal de vie (`POST /status`) son **catalogue** :
   pilotes (nom, libellé, capacités, options) et types d'entrée connus ;
2. le Core garde le **dernier catalogue connu** de chaque poste, enregistré
   en base, donc encore disponible quand les postes sont éteints ;
3. la page Sources propose dans un **menu** les pilotes connus (union des
   postes), et le formulaire d'options suit le pilote choisi ;
4. le Core **signale** une caméra dont le pilote est inconnu d'un poste qui a
   le droit `control` sur elle (agent pas à jour).

Ajouter une marque se fait donc dans l'agent seulement : le Core la découvre
au signal de vie suivant.

Depuis l'ADR 0018, il existe aussi des **pilotes déclaratifs**, écrits dans
le Core (page Drivers) : une description JSON du protocole (requêtes par
commande, encodage des valeurs, lecture de la réponse), envoyée aux postes
dans le bloc `control` de leur configuration et exécutée par le moteur HTTP de
l'agent (`control/drivers/declarative.py`). Rien n'y est exécuté comme du
code ; la base commune (débit, stop prioritaire, homme mort) reste la même.
Les deux sortes coexistent dans le menu des pilotes. Format :
`drivers/declarative.md`.

Fait (D2) : le catalogue part à chaque signal de vie (environ 4 Ko) ; table
`station_catalog`, `GET /api/catalog` et `GET /api/stations/{id}/catalog`
(`api.md`). Les options sont vérifiées d'après la description du pilote quand
il est connu ; un pilote qu'aucun poste n'a annoncé garde ses options en JSON
libre. Les modèles de manette du catalogue sont gardés et affichés ; l'éditeur
de profils utilise encore le modèle du Core (`core/src/osmiracore/gamepads/`, qui porte
le dessin).

## Configuration reçue par le poste

La configuration du poste (`GET /config`) s'enrichit pour les caméras où il a
le droit `control` (et seulement celles-là, identifiants compris) :

```json
"control": {"driver": "panasonic_aw", "host": "192.168.105.51", "port": 80,
            "username": null, "password": null, "options": {}}
```

et du bloc **`input`** (sortie suivie par la manette, profil ou `null` pour
le profil intégré). Tout est gardé en local comme le reste de la
configuration : le pilotage continue si le Core est injoignable.

## Dans l'instance OsmiraCam (`osmiracam/pilot.py`)

`Pilot` assemble les couches : entrée evdev → retour manette → mappage →
contrôleur → pilotes. L'agent lui donne la configuration (caméras
pilotables, profil, sortie suivie) et la **caméra affichée sur la sortie
suivie**, qui devient la caméra pilotée (choix du Core ou de la manette,
repli « première caméra visible » compris) ; une caméra sans droit
`control` n'est pas pilotée (barre orange).

Bascule à la manette (`select_source`) : caméra précédente / suivante parmi
les caméras visibles du poste, dans l'ordre des positions, **en boucle** ;
« n° » = n-ième caméra visible. L'image bascule tout de suite, puis le
choix est envoyé au Core (`PUT /api/stations/{id}/outputs/{n}/selection`).
Core injoignable : le choix attend, part dès son retour, et l'événement
`state` de la reconnexion ne l'écrase pas (la dernière commande gagne,
ADR 0016). Un choix refusé par le Core est abandonné (le Core renvoie le
sien).

`agent.toml`, `[osmiracam.control]` : `enabled`, `allow_preset_store` (essais :
`false`).

## Retour à l'opérateur (DualShock 4)

Le retour est générique : le module d'entrée reçoit un **état** à montrer
(`Indicator` : `ready`, `warning`, `pgm`, `pvw`, `off`) et des **signaux**
(`Pulse` : `confirm`, `stored`, `error`). Un module qui ne sait pas les
montrer les ignore. `control/feedback.py` décide quoi montrer ; le module
`evdev` le traduit pour la DS4.

- **Barre lumineuse** :
  - **bleu** = prête (caméra pilotée qui répond) ;
  - **orange clignotant** (2 Hz) = caméra injoignable ou en erreur, ou pas de
    caméra pilotable ;
  - **rouge** = caméra pilotée au PGM, **vert** = au PVW (tally reçu du Core).

  Ordre de priorité (choix de l'opérateur, 2026-11-29) : orange, puis rouge,
  puis vert, puis bleu. Une panne de pilotage masque donc le tally sur la
  manette ; la bordure de l'écran reste rouge. Seul compte le tally de la
  caméra **pilotée**, pas celui des autres caméras du poste. Un changement de
  tally met la barre à jour aussitôt (sans attendre les 0,25 s).

  État recalculé toutes les 0,25 s et à chaque nouvelle manette, envoyé
  seulement quand il change ; retour au bleu à la sortie. Écrite dans les LED
  du pilote noyau `hid-playstation` (`/sys/class/input/eventN/device/device/leds/inputM:red|green|blue`),
  qui appartiennent à root : règle udev `modules/osmiracam/udev/` (groupe
  `input`).
- **Vibration**, seulement pour les évènements que le profil active
  (`rumble`, tous désactivés par défaut) ; effet `FF_RUMBLE` d'evdev, accessible au groupe `input` :
  une impulsion courte = preset rappelé, deux = preset mémorisé, une longue
  et forte = la caméra a refusé ou manqué une commande (une fois par
  problème, pas à chaque nouvel essai).
- Le retour ne bloque jamais le pilotage : une LED non accessible ou une
  vibration absente est journalisée une fois, puis ignorée.

## Outils

`osmiracam-ptz` (README de `modules/osmiracam`) :
- `inputs` : manettes vues, et pourquoi un périphérique est ignoré ;
- `monitor` : événements en direct, avec le nom du contrôle (pour confirmer
  les codes d'une manette) ;
- `catalog` : pilotes, types d'entrée et modèles de manettes, tels qu'ils
  seront annoncés au Core.

## Sûreté (« homme mort »)

| Situation | Réaction |
|---|---|
| Périphérique débranché ou en erreur (`DeviceLost`) | `Stop` des axes qu'il pilotait |
| Entrée réseau (pupitre…) sans signal de vie depuis `input_timeout` | `Stop` |
| Changement de caméra pilotée | `Stop` de l'ancienne **avant** de piloter la nouvelle |
| Droit `control` retiré | `Stop`, puis plus de commande |
| Arrêt normal de l'agent (SIGTERM, Ctrl+C) | `Stop` de toutes les caméras pilotées |
| **Démarrage** de l'agent | `Stop` des caméras pilotables (couvre un plantage précédent) |
| Plantage brutal du Pi en plein mouvement | rien n'est possible côté Pi : dépend de la caméra (à mesurer par marque) |
| Commande refusée ou caméra injoignable | erreur journalisée et remontée au Core ; nouvel essai du stop |

Le délai, les limites de vitesse et la caméra pilotée sont des réglages, pas
des constantes.

## Pupitre du fabricant (plus tard)

L'architecture prévoit deux usages, à étudier plus tard :
1. **Pupitre comme entrée d'Osmira** : un module d'entrée réseau
   (`panasonic_rp`…) se fait passer pour une caméra auprès du pupitre (par ex.
   AW-RP150), reçoit ses commandes et les traduit en actions génériques. Le
   pupitre pilote alors n'importe quelle marque, avec la même sûreté.
2. **Cohabitation** avec un pupitre branché en direct sur ses caméras : le
   pilote lit l'état de la caméra (méthode `watch()` à ajouter ; Panasonic :
   notifications d'état en TCP) pour savoir qu'un autre la pilote, et ne se bat
   pas avec lui.

## Notes Sony FR7 (fiche : `drivers/Sony_ILME-FR7.md`)

Pilote : `control/drivers/sony_cgi.py` (`sony_cgi`), par l'API HTTP de
l'interface web de la caméra (non publiée par Sony). Options :
`min_interval_ms` (40), `timeout_ms` (1000), `auth` (`digest` | `basic`),
`pan_tilt_max_speed` (`auto` | `24` | `50`), `preset_speed` (25),
`focus_max_step` (5120).

- Digest **et en-tête `Referer`** obligatoires (sinon 403) ; réponse 204.
- Pan/tilt, zoom, autofocus et presets ; **focus en vitesse imité** par
  petits pas `AbsoluteFocus` (`Move=near|far` accepté sans effet, même avec
  une image), environ 4 par seconde ; ignoré en autofocus (passer d'abord en
  manuel).
- La caméra n'a pas de chien de garde : sans stop, elle continue de bouger.
- Mesures : `mesures/2026-12-01-sony-fr7-cgi.md`.

## Notes Panasonic AW-UE150 (fiche : `drivers/Panasonic_AW-HUE150.md`)

Pilote : `control/drivers/panasonic_aw.py` (`panasonic_aw`). Options :
`min_interval_ms` (40), `timeout_ms` (1000), `auth` (`digest` | `basic`).


- HTTP CGI : `GET /cgi-bin/aw_ptz?cmd=%23PTS5050&res=1` pour le PTZ,
  `/cgi-bin/aw_cam?cmd=…&res=1` pour les réglages caméra. Réponse `200` avec
  l'écho de la commande (`pTS5050`, `zS50`, `s00`…), ou `eR1` (commande non
  gérée), `eR2` (occupée, en veille), `eR3` (valeur hors plage).
- Vitesses de 01 à 99, 50 = arrêt : `#PTS[pan][tilt]` (pan 01 = gauche max,
  99 = droite max ; tilt 01 = bas max, 99 = haut max), `#Z` (01 grand angle,
  99 télé), `#F` (01 près, 99 loin). Conversion : `50 + round(v × 49)`.
- Presets : `#R[nn]` rappel, `#M[nn]` mémorisation ; `00` = preset 1 …
  `99` = preset 100.
- Mise au point : `#D11` auto, `#D10` manuelle.
- **40 ms au minimum** entre deux commandes PTZ. Pas de keep-alive : une
  connexion TCP par commande.
- Contrôle « Live » sans identifiant tant que l'authentification utilisateur
  de la caméra est désactivée (réglage d'usine). Sinon, identifiant de
  contrôle requis. Le type (Digest ou Basic) n'est pas dans le manuel : c'est
  l'option `auth`, à vérifier sur la caméra.
- Notifications d'état poussées par la caméra en TCP
  (`/cgi-bin/event?connect=start&my_port=…`), utiles pour la cohabitation.
- À mesurer : la caméra s'arrête-t-elle seule si elle ne reçoit plus rien ?
  Latence d'une commande.

## Étapes

Voir `roadmap.md`, étape 4. Ordre : socle (actions, pilote `fake`,
contrôleur, sûreté), puis pilote Panasonic, puis entrées evdev et profils,
puis côté Core (catalogue, menu, profils), puis essai sur le banc.
