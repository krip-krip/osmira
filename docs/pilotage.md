# Pilotage des caméras (PTZ)

Conception du pilotage des caméras depuis un poste OsmiraCam. Décision :
ADR 0015 (complète 0004 et 0006). Rien n'est encore codé : ce document sert
de référence pour les PR de l'étape 4 (voir `roadmap.md`).

## Objectifs

- Piloter **beaucoup de marques** de caméras. Le pilote de chaque caméra est
  **choisi dans une liste** dans OsmiraCore.
- Piloter depuis **plusieurs types de périphériques** : manette PS4, clavier,
  puis d'autres manettes, MIDI, pupitre du fabricant…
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

 manette PS4 ─┐                                                    ┌─► panasonic_aw ─► AW-UE150
 clavier ─────┼─► événements ─► profil ─► actions ─► caméra pilotée┼─► sony_visca ───► FR7
 pupitre ─────┘   génériques              génériques  sûreté, débit└─► fake (tests)
 (plus tard)      Axis, Button,           Move, Zoom,
                  DeviceLost              Preset…
```

Chaque couche ne connaît que les **types génériques** de ses voisines. Le
contrôleur ne sait pas qu'une manette PS4 existe, et le pilote Panasonic ne
sait pas d'où vient la commande. Ajouter un périphérique, c'est écrire un
module d'entrée (ou seulement un profil). Ajouter une marque, c'est écrire un
pilote.

Emplacement prévu dans l'agent : `osmiracam/agent/src/osmiracam_agent/control/`

```
control/
  actions.py        actions génériques
  controller.py     caméra pilotée, sûreté, fusion des entrées
  mapping.py        profil → actions
  drivers/          __init__.py (registre), base.py, fake.py, panasonic_aw.py…
  inputs/           __init__.py (registre), base.py, fake.py, evdev.py…
```

### 1. Modules d'entrée (`inputs/`)

Un module par **famille** de périphériques, pas par modèle :
- `evdev` : tout ce que Linux voit comme périphérique d'entrée, donc manettes
  **et** claviers. Le périphérique est reconnu par son identifiant USB
  (fabricant/modèle). Une nouvelle manette de ce type ne demande **qu'un
  profil**, pas de code.
- plus tard : `midi`, `panasonic_rp` (pupitre réseau, voir plus bas)…
- `fake` : entrée programmable pour les tests.

Chaque module produit des **événements génériques** :

| Événement | Contenu |
|---|---|
| `Axis` | périphérique, nom de l'axe (`ABS_X`…), valeur normalisée -1..1 |
| `Button` | périphérique, nom du bouton ou de la touche (`BTN_SOUTH`, `KEY_UP`…), appuyé/relâché |
| `DeviceAdded` / `DeviceLost` | périphérique apparu / disparu (débranché, erreur de lecture) |

Point important : un stick tenu immobile n'envoie **aucun** événement (evdev
ne signale que les changements). L'absence d'événement ne veut donc pas dire
« plus personne ». La sûreté se fonde sur la **présence du périphérique**,
pas sur le rythme des événements (voir Sûreté).

### 2. Mappage (`mapping.py`)

Un **profil** (défini dans le Core) traduit les événements en actions :
- axes : action, zone morte, courbe, inversion, gain ;
- boutons et touches : action ponctuelle (preset), ou vitesse **tant que la
  touche est tenue**. Cela permet de piloter au clavier : flèche gauche
  tenue = pan à -0,5, relâchée = 0 ;
- plus tard : couches (un bouton « shift » qui change le sens des autres).

Exemple de profil (identifiants en anglais, comme tout le JSON ; le format
exact sera fixé avec le mappage) :

```json
{
  "id": "ps4-default",
  "label": "PS4 standard",
  "match": {"input": "evdev", "vendor": "054c", "product": "09cc"},
  "axes": {
    "ABS_X":  {"action": "pan",  "deadzone": 0.08, "curve": 2.0},
    "ABS_Y":  {"action": "tilt", "deadzone": 0.08, "curve": 2.0, "invert": true},
    "ABS_RY": {"action": "zoom", "deadzone": 0.10, "curve": 1.5, "invert": true}
  },
  "buttons": {
    "BTN_SOUTH": {"action": "preset_recall", "number": 1},
    "BTN_TL":    {"action": "select_camera", "direction": "previous"},
    "BTN_TR":    {"action": "select_camera", "direction": "next"}
  }
}
```

```json
{
  "id": "keyboard-default",
  "match": {"input": "evdev", "kind": "keyboard"},
  "buttons": {
    "KEY_LEFT":  {"action": "pan",  "value": -0.5},
    "KEY_RIGHT": {"action": "pan",  "value": 0.5},
    "KEY_1":     {"action": "preset_recall", "number": 1}
  }
}
```

### 3. Actions génériques (`actions.py`)

| Action | Paramètres | Notes |
|---|---|---|
| `Speed` | `axis` (`pan`, `tilt`, `zoom`, `focus`), `value` en -1..1 | vitesse d'**un** axe ; 0 = arrêt de l'axe. pan : négatif = gauche ; tilt : négatif = bas ; zoom : négatif = grand angle ; focus : négatif = près |
| `AutoFocus` | `on` | |
| `PresetRecall` / `PresetStore` | `number` | |
| `SelectCamera` | `previous` \| `next` \| numéro | bascule la caméra affichée et pilotée |
| `Stop` | | tout arrêter (produite aussi par la sûreté) |

Une action ne porte qu'**un** axe : deux périphériques peuvent ainsi piloter
des axes différents en même temps (manette pour pan/tilt, clavier pour le
zoom), la dernière commande gagnant axe par axe.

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
- n'envoie que les changements ;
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
3. la page Caméras propose dans un **menu** les pilotes connus (union des
   postes), et le formulaire d'options suit le pilote choisi ;
4. le Core **signale** une caméra dont le pilote est inconnu d'un poste qui a
   le droit `control` sur elle (agent pas à jour).

Ajouter une marque se fait donc dans l'agent seulement : le Core la découvre
au signal de vie suivant.

## Configuration reçue par le poste

La configuration du poste (`GET /config`) s'enrichit pour les caméras où il a
le droit `control` (et seulement celles-là, identifiants compris) :

```json
"control": {"driver": "panasonic_aw", "host": "192.168.105.51", "port": 80,
            "username": null, "password": null, "options": {}}
```

et des **profils** des périphériques du poste. Tout est gardé en local comme
le reste de la configuration : le pilotage continue si le Core est
injoignable.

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

## Notes Panasonic AW-UE150 (`PTZ_manuals/`)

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
