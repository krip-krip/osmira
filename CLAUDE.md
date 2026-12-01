# Osmira — instructions pour Claude Code

## Le projet

Osmira est un système de production vidéo à distance, construit par modules.
Premier module : **OsmiraCam** — un Raspberry Pi par cadreur, qui affiche une
caméra PTZ choisie parmi plusieurs (latence minimale, bascule instantanée) et
pilote cette caméra avec une manette. **OsmiraCore** est le serveur central qui
configure les instances OsmiraCam et leur envoie tally et UMD.

Vision et contraintes : @docs/vision.md
Architecture : @docs/architecture.md

## Vocabulaire

Glossaire (à respecter partout : code, docs, interface, commits) :
@docs/glossary.md

- **Un node héberge, une instance fait, l'agent relie** (ADR 0019).
- Ne jamais utiliser « station » ni « poste » pour un node (une machine).
  « Poste cadreur » n'est qu'un libellé d'interface pour une instance OsmiraCam.
- Le Core n'est pas un module.
- Refonte ADR 0019 (une PR par étape) : `MediaServer` est devenu une
  instance du module `mediamtx` (étape 5a), lue en direct par le Core ou par
  l'agent de sa machine (étape 5b) ; « Media server » reste un libellé
  d'interface.

## Langue et façon de travailler

- Réponds en français. **Tout le code en anglais** : identifiants, routes
  d'API, champs JSON, commentaires, messages de commit (termes du glossaire
  ci-dessus). **Depuis le 2026-11-29, tout nouveau document du dépôt
  (`docs/`, README, ADR, mesures) et tout nom de fichier sont aussi en
  anglais.** Les documents existants en français restent tels quels tant
  qu'on ne les retraduit pas. Les échanges avec l'utilisateur restent en
  français.
- Les manuels constructeurs ne sont pas versionnés (droits d'auteur, poids) :
  ils restent en local dans `docs/PTZ_manuals/` (ignoré par git) ; le dépôt
  garde une fiche de synthèse par marque dans `docs/drivers/`.
- L'utilisateur est technicien broadcast, à l'aise en Linux et ligne de commande,
  débutant en git et peu à l'aise en C. Explique les commandes git avant de les
  lancer, en une ligne.
- Commence chaque fonctionnalité en plan mode : propose un plan, attends la
  validation avant de modifier des fichiers.
- Petites étapes testables. Une fonctionnalité = une branche = une PR.
- Pas de nouvelle dépendance ni de changement d'architecture sans le proposer d'abord.

## Règles d'architecture (ne pas enfreindre)

- Les commandes PTZ vont **directement du Pi à la caméra**. Elles ne passent
  jamais par OsmiraCore.
- La vidéo va caméras → MediaMTX → Pi. Elle ne passe jamais par OsmiraCore.
- OsmiraCore sert uniquement à la configuration, aux droits, au tally, à l'UMD,
  au choix de la source affichée par sortie (matrice, ADR 0009 ; une source est
  un flux reçu, caméra ou non, ADR 0017) et à la supervision (état des postes,
  stats SRT lues dans MediaMTX, ADR 0010). Il peut être loin (VPS) : rien ne
  doit **s'arrêter** s'il tombe (image, pilotage, bascule locale). Le Core
  commande, le poste exécute.
- Si OsmiraCore est injoignable, le Pi continue avec sa dernière configuration
  enregistrée (image + pilotage caméra).
- Communication Pi ↔ OsmiraCore : API REST + flux d'événements SSE. Le Pi initie
  toujours la connexion. Pas de MQTT (voir ADR 0005).
- Les commandes PTZ sont des vitesses : toute perte de manette, plantage de
  l'agent ou coupure doit envoyer un **stop** à la caméra.
- Les marques de caméras et les types de manettes sont des modules
  interchangeables (pilotes, profils) : ajouter une marque ne doit pas toucher
  au reste du code.
- Le moteur vidéo (`osmiracam-player`, ex-`ptzview`, en C) est une boîte noire pilotée en HTTP local.
  On le modifie rarement et seulement si nécessaire.
- Avant de reproposer une piste, vérifier qu'elle n'a pas été écartée dans
  `docs/decisions/`.

## Organisation du dépôt

```
core/                      OsmiraCore : serveur central (Python, FastAPI) + interface web
agent/                     agent générique du node (Python, osmira_agent) : lien Core,
                           config locale, supervision des instances, ModuleAdapter
modules/osmiracam/         module OsmiraCam (Python, osmiracam) : adapter, instance,
                           pilotage (manette, pilotes caméras), outil osmiracam-ptz
modules/osmiracam/player/  osmiracam-player (C : FFmpeg +rpt, DRM/KMS, cairo, libmicrohttpd)
modules/osmiracam/udev/    règle udev des LED de la manette
modules/mediamtx/          module mediamtx (Python, osmira_mediamtx) : adapter qui lit
                           l'API MediaMTX locale pour le Core (mode « through an agent »)
docs/                      vision, architecture, decisions/ (ADR), mesures/, roadmap
```

## Commandes

- Moteur vidéo : `cd modules/osmiracam/player && make` (sur le Pi : paquets listés dans
  son README ; doit compiler sans avertissement).
- Compilation stricte, identique à la CI :
  `cd modules/osmiracam/player && CFLAGS="-O2 -g -Wall -Wextra -Werror" make`
  (CFLAGS par l'environnement, pas en argument de `make`).
- CI GitHub (`.github/workflows/build-player.yml`) : compile `osmiracam-player` sur
  ubuntu-latest à chaque PR et sur `main`. FFmpeg y est standard (sans `+rpt`) :
  la CI vérifie la compilation, pas le fonctionnement sur le Pi.
- OsmiraCore (`cd core`, outil `uv`) :
  - `uv sync` : installe l'environnement et les dépendances figées (`uv.lock`) ;
  - `uv run pytest` : tests ;
  - `uv run ruff check` et `uv run ruff format --check` : style (la CI échoue
    sinon ; `uv run ruff format` corrige la mise en forme) ;
  - `uv run uvicorn osmiracore.main:app --reload` : serveur de dev sur
    http://localhost:8000 (interface web sur `/`, doc interactive de l'API sur
    `/docs`). Ajouter `--host 0.0.0.0` pour qu'un Pi puisse le joindre.
  - CI : `.github/workflows/core.yml` (job `test`), à chaque PR et sur `main`.
- Agent et modules : un **workspace uv** (`pyproject.toml` et `uv.lock` à la
  racine), un seul environnement. Mêmes commandes que le Core
  (`uv sync`, `uv run pytest`, `uv run ruff check`, `uv run ruff format`),
  dans `agent/` (agent seul, faux adapters) ou `modules/osmiracam/` (module
  avec l'agent). Lancement depuis `modules/osmiracam` :
  `uv run osmira-agent -c ../../agent/agent.toml` (voir les READMEs).
  CI : `.github/workflows/agent.yml` (jobs `agent` et `agent-windows`),
  `.github/workflows/osmiracam.yml` (job `osmiracam`),
  `.github/workflows/mediamtx.yml` (job `mediamtx`, Linux et Windows ;
  lancer l'agent depuis `modules/mediamtx` sur la machine MediaMTX).

## Conventions

- Python 3.11+, typage (type hints) partout, `ruff` pour le style, `pytest`.
- Séparer la logique du matériel : fausse caméra et fausse manette pour les
  tests, afin que la CI GitHub tourne sans Pi ni caméra.
- Commits au format Conventional Commits : `feat:`, `fix:`, `docs:`,
  `refactor:`, `test:`, `ci:`, `chore:`.
- Aucun secret dans git (identifiants caméras, jetons des Pi) : fichier
  `.example` versionné, vrai fichier dans `.gitignore`.
- Quand une décision change, mettre à jour ou ajouter un ADR dans la même PR.
- Les résultats de tests sur le matériel vont dans `docs/mesures/`.

## Matériel de référence

Raspberry Pi 4, 1 Go de RAM, Raspberry Pi OS Trixie sans bureau. Mémoire CMA
limitée : chaque décodeur (HEVC ou H.264) coûte de l'ordre de 85 à 90 Mo de
CMA. Capacité : 4 flux 1080p50 maximum, dont au plus un en H.264 (bloc
`bcm2835-codec`, ADR 0020 ; surchargé, il peut se bloquer jusqu'à empêcher le
reboot). Détails : `docs/environnement-de-test.md` et `docs/mesures/`.
