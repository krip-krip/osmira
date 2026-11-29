# 0016 — Manette DualShock 4 : mappage, retour et bascule

- Statut : Accepté
- Date : 2026-11-28
- Complète : ADR 0009, ADR 0015

## Contexte
L'ADR 0015 prévoit plusieurs familles de périphériques. Pour avancer, il
faut préciser la première : ce qu'on peut affecter, comment on remappe, ce
que la manette renvoie à l'opérateur, et comment une bascule faite à la
manette cohabite avec la matrice du Core. Pas de multi-utilisateur pour
l'instant.

## Décision
1. **Première manette : Sony DualShock 4, en USB seulement.** Le clavier est
   écarté pour l'instant. Lecture par la bibliothèque `evdev` (python-evdev),
   seuls les périphériques de type manette sont gardés.
2. **Fonctions affectables** :
   - pan, tilt, zoom et focus (vitesses) ;
   - stop ;
   - presets ;
   - caméra précédente, suivante ou précise.
3. **Une seule couche** (pas de touche « shift »). Preset : **appui court =
   rappel, appui long (~1,5 s) = mémorisation**, avec une vibration de
   confirmation.
4. **Réglages par axe** : zone morte, courbe, inversion, vitesse maximale.
5. **Profils en bibliothèque dans le Core**, édités sur un **dessin de la
   manette** (clic sur un contrôle, puis choix de la fonction ; pas de mode
   apprentissage). Chaque poste choisit un profil, et la **sortie vidéo**
   que suit sa manette. Le dessin s'appuie sur la description du modèle
   (contrôles, codes) que l'agent annonce.
6. **Retour à l'opérateur** :
   - barre lumineuse rouge = PGM, vert = PVW, bleu = prête, orange
     clignotant = caméra injoignable ou sans droit ;
   - vibration sur preset et sur erreur.
7. **Bascule à la manette** : immédiate sur le poste, puis signalée au Core
   (le poste initie la requête, ADR 0005). La dernière commande gagne entre
   manette et matrice (ADR 0009). Si le Core est injoignable, la bascule
   locale marche quand même ; le Core est prévenu dès qu'il revient.

## Options écartées
- **Touche « shift »** : double les fonctions mais complique l'éditeur et
  l'apprentissage ; l'appui long suffit pour mémoriser.
- **Bluetooth** : appairage à gérer sur le Pi, coupures radio ; l'USB détecte
  aussitôt un débranchement.
- **Mode apprentissage** (appuyer sur la manette pour la voir s'allumer dans
  le Core) : demande un flux poste → Core en direct, pas nécessaire pour
  commencer.
- **Lecture de `/dev/input` sans bibliothèque** : plus de code à maintenir
  pour le même résultat.

## Conséquences
- Nouvelle dépendance `evdev` (sources seulement, compilée à l'installation :
  `gcc`, `python3-dev`). L'utilisateur qui lance l'agent doit être dans le
  groupe `input`.
- Les codes de la DS4 sont ceux du pilote noyau, à confirmer avec une vraie
  manette (`osmiracam-ptz monitor`).
- Rouge/vert avec le tally par SSE depuis le 2026-11-29 ; l'orange (erreur,
  pas de droit) passe avant le rouge : voir `pilotage.md`.
- Plus tard : profils par utilisateur, autres manettes, Bluetooth.
