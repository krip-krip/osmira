# OsmiraCam — module du poste cadreur

Code Python du module OsmiraCam (paquet `osmiracam`), chargé par l'agent
générique du node (`agent/`, ADR 0019) au travers de son adapter
(`src/osmiracam/adapter.py`). Le moteur vidéo est `player/`
(`osmiracam-player`, en C).

L'agent parle au Core (configuration, événements, signal de vie) et garde la
dernière configuration (`state/node-config.json`) ; il la transmet à
l'instance OsmiraCam, qui garde ses propres fichiers dans
`state/<instance>/`. L'instance :

1. reçoit sa configuration, partie de celle du node
   (`GET /api/nodes/<node>/config`) ;
2. écrit `osmiracam-player.conf` à partir de cette configuration ;
3. lance `osmiracam-player`, le relance s'il s'arrête, et le relance quand la
   configuration change ;
4. reçoit, par l'agent, les événements du Core (`GET /api/nodes/<node>/events`, SSE) :
   - `select` : bascule la sortie concernée sur la caméra choisie dans la
     matrice (`/select/N` pour la sortie 1, `/output/M/select/N` pour les
     autres, sans relance) ; le nombre de sorties vient du Core (`outputs` de
     l'instance, 4 au plus) ;
   - `config_changed` : l'agent récupère tout de suite la nouvelle configuration ;
   - `state` (à chaque connexion) : se remet à jour ;
   - coupure : l'agent se reconnecte toutes les `events_retry_s` secondes ;
5. garde aussi une copie de la dernière caméra choisie pour chaque sortie
   (`state/<instance>/selection.json`) : après un redémarrage, chaque sortie repart sur
   elle, même sans Core ;
6. l'agent vérifie aussi la configuration toutes les `poll_interval_s`
   secondes, en secours du flux d'événements ;
7. si le Core est injoignable, continue avec la dernière configuration et la
   dernière caméra choisie ;
8. **pilote la caméra affichée** sur la sortie suivie par la manette
   (`pilot.py`) : profil et sortie suivie viennent du Core (page Nodes ;
   sinon profil intégré, sortie 1), seulement pour les caméras où le poste a
   le droit `control`. La croix (ou L1/R1) change de caméra : l'image bascule
   tout de suite, puis l'agent envoie le choix au Core (`PUT
   /api/instances/<instance>/outputs/<n>/selection`) ; Core injoignable : le choix
   attend et part à son retour, sans être écrasé par l'ancien choix du Core.
   Un stop part au démarrage, à chaque changement de caméra pilotée, quand
   une caméra devient pilotable, quand la manette est débranchée et à
   l'arrêt de l'instance ou de l'agent (le pilotage s'arrête avant le player).

Réglages `[osmiracam.control]` de `agent.toml` : `enabled` (vrai) et
`allow_preset_store` (vrai : l'appui long **écrase** le preset de la
caméra ; `false` pendant les essais sur des caméras dont les presets doivent
rester). La manette demande le groupe `input` et, pour sa barre lumineuse,
la règle udev (plus bas).

Si le Core n'a choisi aucune caméra (ou une caméra que le poste ne peut pas
voir), le poste affiche sa première caméra visible (ADR 0009).

L'agent envoie aussi l'**état** du poste au Core toutes les 5 s (`POST /api/nodes/<node>/status`,
c'est son signal de vie) : versions de l'agent et de la config, caméra
affichée, flux reçus par `osmiracam-player` (i/s, débit, résolution, erreurs),
matériel (modèle du Pi, RAM, OS), température, CMA libre. La page Nodes du
Core l'affiche (en ligne / hors ligne).

Le node s'annonce seul au Core (ADR 0023) : identifiant tiré au premier
démarrage et gardé dans `state/node_id`, nom donné par `label` dans
`agent.toml` (à défaut le **hostname** du Pi). L'instance est créée dans le
Core, page Nodes (« Add instance » sur ce node).

Chaque connexion SRT est signée avec l'identifiant du poste
(`streamid=read:cam1:::instance=cam-op1`) : le Core attribue ainsi les
statistiques SRT lues dans MediaMTX au bon poste, même derrière un relais
(ADR 0010). Désactivable avec `tag_srt_streamid = false` dans `[osmiracam]`.

Sorties 2 et suivantes : réglages dans `[osmiracam.player.output2]`… de `agent.toml`
(mêmes clés que la sortie 1 : `connector`, `hdmi_mode`, `video_plane`) ; par
défaut `connector = "auto"` (le prochain écran branché).

Pas encore : tally/UMD, manette, pilotage PTZ.

Le socle du pilotage existe déjà dans `src/osmiracam/control/`, mais il
n'est pas encore branché : actions génériques, pilotes de caméras (registre,
base commune à débit limité, fausse caméra `fake`), contrôleur avec la sécurité
« homme mort ». Conception : `docs/pilotage.md`. Pilotes : `fake`,
`panasonic_aw` (AW-UE150, AW-HE145…). Entrée : manette DualShock 4 en USB
(module `evdev`).

### Installation : manette

- La bibliothèque `evdev` se compile à l'installation (`uv sync`). Il faut
  `gcc` (déjà là pour `osmiracam-player`) et les en-têtes Python. Si `uv sync` échoue
  sur `evdev` : `sudo apt install python3-dev`.
- Lire les manettes demande d'être dans le groupe `input` :
  `sudo usermod -aG input $USER`, puis se reconnecter. Sinon `osmiracam-ptz
  inputs` le signale.
- Changer la couleur de la barre lumineuse demande une règle udev (les LED
  appartiennent à root sinon), à installer une fois :
  ```
  sudo cp udev/70-osmiracam-gamepad-leds.rules /etc/udev/rules.d/   # depuis modules/osmiracam
  sudo udevadm control --reload
  ```
  puis rebrancher la manette. Sans elle, le pilotage marche ; le journal dit
  « light bar not writable ». La vibration ne demande rien de plus.

## Essayer une caméra : `osmiracam-ptz`

Petit outil pour piloter une caméra avec un pilote, depuis n'importe quel
ordinateur qui la joint (PC, Pi), sans Core (commandes à lancer dans
`modules/osmiracam`) :

```
uv run osmiracam-ptz --host 192.168.105.51 move 0.3 0 --duration 1   # pan à droite 1 s
uv run osmiracam-ptz --host 192.168.105.51 move 0 -0.5               # tilt vers le bas 0,5 s
uv run osmiracam-ptz --host 192.168.105.51 zoom 1 --duration 2       # zoom télé
uv run osmiracam-ptz --host 192.168.105.51 preset recall 1
uv run osmiracam-ptz --host 192.168.105.51 preset store 3   # ÉCRASE le preset 3 de la caméra
uv run osmiracam-ptz --host 192.168.105.51 autofocus on
uv run osmiracam-ptz --host 192.168.105.51 stop
uv run osmiracam-ptz catalog         # pilotes, types d'entrée, modèles de manettes
uv run osmiracam-ptz inputs          # manettes vues, périphériques ignorés et pourquoi
uv run osmiracam-ptz monitor         # événements de la manette en direct (Ctrl+C)
```

- Vitesses de -1 à 1 : pan négatif = gauche, tilt négatif = bas, zoom négatif
  = grand angle, focus négatif = près.
- Un mouvement dure `--duration` secondes (0,5 par défaut), puis **un stop
  part toujours**, même sur Ctrl+C ou en cas d'erreur.
- `-v` affiche chaque commande avec sa durée (latence de commande).
- `--driver` (par défaut `panasonic_aw`), `--port`, `--user`, `--password`,
  `--option clé=valeur` (options du pilote, voir `catalog`).
- `--driver fake` : démonstration sans caméra.
- Code de sortie 1 si la caméra a refusé ou manqué une commande, ou si le stop
  n'a pas été confirmé.

### Piloter à la manette : `drive`

```
uv run osmiracam-ptz --host 192.168.105.51 drive                      # profil DS4 intégré
uv run osmiracam-ptz profile > p.json                                 # profil intégré, à modifier
uv run osmiracam-ptz --host 192.168.105.51 -v drive --profile p.json  # autre profil
```

Manette (evdev) → profil → contrôleur → caméra, jusqu'à Ctrl+C. Un stop part
au démarrage, quand la manette est débranchée et à la sortie. Chaque action
est affichée (`pan +0.42`, `PresetRecall number=2`…).

Profil DS4 intégré (`control/profiles.py`, format dans `docs/pilotage.md`) :

| Contrôle | Fonction |
|---|---|
| Stick gauche | pan / tilt (zone morte 0,15, courbe 2) |
| Stick droit ↑ ↓ | zoom (zone morte 0,15, linéaire) |
| L2 / R2 | focus près / loin (vitesse max 0,4) |
| ✕ ○ □ △ | presets 1 à 4 : appui court = rappel |
| L1 / R1, croix ← → | caméra précédente / suivante (ignoré par l'outil : une seule caméra) |
| R3 / L3 | autofocus on / off |

**Retour sur la manette** (`--no-feedback` pour le couper) :

| Barre lumineuse | Signification |
|---|---|
| bleue | prête : la caméra répond |
| orange clignotant | caméra injoignable ou en erreur (ou aucune caméra à piloter) |
| rouge / verte | caméra au PGM / au PVW (avec le tally, plus tard) |

Vibration, **désactivée par défaut**, choisie évènement par évènement dans
le profil (`"rumble": {"camera_error", "preset_store", "preset_recall"}`,
réglé dans le Core) ; `drive --rumble` les active toutes. Une impulsion courte =
preset rappelé, deux = preset mémorisé, une longue et forte = la caméra a
refusé ou manqué une commande (une fois par problème). À la sortie, la barre
revient au bleu.

**Sensibilité** : dans le profil, par axe : `max_speed` (vitesse maximale,
0 à 1) et `curve` (1 = linéaire ; 2 = plus fin près du centre). Par exemple
`"max_speed": 0.5` sur `ABS_X` et `ABS_Y` pour un pan/tilt deux fois plus
lent. Pas de bouton stop par défaut : l'action `stop` reste possible dans un
profil.

**Mémorisation des presets désactivée par défaut** : un appui long (1,5 s)
ne fait rien. `--allow-store` l'active : l'appui long **écrase** alors le
preset de la caméra.

## Changements de configuration sans coupure

Chaque caméra garde son entrée de `osmiracam-player` (`state/<instance>/slots.json`) : une caméra
retirée libère la sienne (désactivée, aucune tentative de connexion), une
nouvelle prend une entrée libre. À un changement de configuration, l'agent
ne met à jour que les entrées modifiées (`/input/N`, `/label/N`) : l'image à
l'écran n'est pas coupée. `osmiracam-player` n'est relancé que si un réglage global
change dans `agent.toml` (`[osmiracam.player.general]`). La latence SRT est propre à
chaque entrée : la changer dans le Core ne reconnecte que l'entrée concernée.

## Limite actuelle du player

`osmiracam-player` a 4 entrées fixes. Les caméras de la configuration les remplissent
dans l'ordre des `position` puis gardent leur entrée ; au-delà de 4, elles
sont ignorées (message dans le journal) ; les entrées libres affichent NO SIGNAL.

## Installation sur le Pi (une fois)

Copie depuis le PC : `git archive HEAD pyproject.toml uv.lock agent modules | ssh paneltest 'tar -x -C ~/osmira'`.

```
curl -LsSf https://astral.sh/uv/install.sh | sh     # installe uv dans ~/.local/bin
cd ~/osmira/modules/osmiracam/player && make         # compile le player (voir son README)
cd ~/osmira/modules/osmiracam && uv sync             # agent + module OsmiraCam (workspace uv)
cd ~/osmira/agent && cp agent.toml.example agent.toml   # puis régler core_url
```

L'agent et les modules partagent un seul environnement Python (workspace uv,
`pyproject.toml` à la racine). Lancer l'agent **depuis `modules/osmiracam`**
(ou `uv run --package osmiracam ...` depuis n'importe où) : un `uv run`
dans `agent/` n'installe que l'agent, sans module, et l'agent démarrerait
sans adapter.

## Lancement (à la main, depuis SSH)

```
killall mpv ffmpeg osmiracam-player 2>/dev/null   # rien d'autre ne doit tenir l'écran
cd ~/osmira/modules/osmiracam
uv run osmira-agent -c ../../agent/agent.toml
```

Ctrl+C arrête l'agent : l'instance OsmiraCam arrête les caméras, puis `osmiracam-player`, proprement. Le journal de
`osmiracam-player` s'affiche dans le même terminal que celui de l'agent.

Côté Core, le poste doit exister et avoir des droits `decode` sur des
caméras. Changer ces droits (ajout, retrait, ordre) est appliqué aussitôt
(relance de `osmiracam-player`, quelques secondes de coupure). Choisir une caméra dans
la matrice bascule sans relance :

```
curl -X PUT http://<core>:8000/api/instances/cam-op1/outputs/1/selection \
  -H 'Content-Type: application/json' -d '{"source_id": "cam2"}'
```

## Développement

```
uv run pytest            # tests avec l'agent (faux Core, faux player : pas besoin de Pi)
uv run ruff check        # style
uv run ruff format       # mise en forme
```
