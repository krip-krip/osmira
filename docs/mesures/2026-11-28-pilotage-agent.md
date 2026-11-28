# Mesures — pilotage par l'agent, en conditions réelles (2026-11-28)

Première chaîne complète : Core sur le PC (10.7.1.63:8000) → panelTest
(agent + `ptzview`, DS4 en USB) → AW-UE150 (`cam1`, 192.168.105.51, image
via MediaMTX). Agent de la PR E (`pilot.py`), profil DS4 intégré,
`[control] allow_preset_store = false` (aucun preset écrit).

## Mise en place
- Droits de panelTest : `cam1` (décoder, voir, piloter) en position 1,
  mires `test2..4` sans pilotage ; puis l'opérateur a donné le droit de
  pilotage sur `cam2..4` (192.168.105.52–54) depuis le Core : 6 nouvelles
  configurations reçues en 25 s, appliquées sans coupure de l'image.
- Démarrage de l'agent : manette reconnue en 0,2 s, profil `ds4-default`,
  sortie 1 sur `test4` (choix du Core) → barre orange (pas de droit).

## Constaté par l'opérateur
- Croix ← → : bascule de l'image à chaque appui ; sur `cam1`, barre bleue
  et pilotage pan/tilt/zoom/focus de l'UE150 ; sur une mire, stop et barre
  orange.
- La matrice du Core suit les bascules faites à la manette.
- Débranchement en mouvement : stop.
- Journal : à chaque bascule, `gamepad: output 1 -> camN` puis `driving
  camera camN` 2 à 4 ms après (stop de l'ancienne d'abord).

## Core arrêté (22:14:36 → 22:15:55)
- Bascule à la croix et pilotage continuent ; la bascule non envoyée est
  gardée (un seul message `not sent to the Core yet`).
- Au retour du Core : flux d'événements reconnecté en 1 s ; la matrice
  montre `cam2`, la dernière caméra choisie à la manette pendant la coupure
  (l'ancien choix du Core ne l'a pas écrasée).

## Corrigé à la suite
- Une caméra qui devient pilotable en cours de route (droit donné dans le
  Core) reçoit désormais un stop d'abord, comme au démarrage.
