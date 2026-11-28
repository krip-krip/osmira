# 0015 — Architecture du pilotage : entrées, mappage, contrôleur, pilotes

- Statut : Accepté
- Date : 2026-11-28
- Complète : ADR 0004, ADR 0006

## Contexte
On démarre le pilotage PTZ. On veut beaucoup de marques de caméras, le pilote
étant choisi dans une liste pour chaque caméra. On veut aussi plusieurs types
de périphériques (manette PS4, clavier, puis MIDI, pupitre du fabricant…), le
tout ajouté au fur et à mesure. L'ADR 0006 posait le principe (pilotes et
entrées modulaires, profils dans le Core) sans dire comment les morceaux
s'assemblent ni comment le Core connaît les pilotes. Les périphériques sont
toujours branchés sur le Pi (USB, ou réseau vers le Pi).

## Décision
1. **Quatre couches dans l'agent**, reliées par des types génériques
   (détail : `docs/pilotage.md`) :
   - **modules d'entrée** : un par famille (`evdev` couvre manettes et
     claviers) → événements `Axis`, `Button`, `DeviceLost` ;
   - **mappage** : profil du Core → **actions génériques** (`Move`, `Zoom`,
     `Focus`, `PresetRecall`, `SelectCamera`, `Stop`…) en vitesses -1..1 ;
   - **contrôleur** central, sans matériel : caméra pilotée, fusion des
     entrées (la dernière commande gagne), sûreté « homme mort » ;
   - **pilotes** : interface commune `CameraDriver`. Une base commune gère le
     débit limité (seule la dernière valeur part), le stop prioritaire et la
     reconnexion ; un pilote n'écrit que la traduction vers son protocole.
2. **Registre** : chaque pilote et chaque module d'entrée s'inscrit sous un
   nom (`panasonic_aw`, `evdev`). Ce nom est la valeur de `control.driver`.
3. **Catalogue remonté par les postes** : l'agent envoie dans son signal de
   vie ses pilotes (nom, libellé, capacités, options) et ses types d'entrée.
   Le Core garde le dernier catalogue connu, propose les pilotes dans un menu
   et dessine le formulaire d'options à partir de leur description.
4. **Sûreté fondée sur la présence des périphériques**, pas sur le rythme des
   événements : un stick tenu immobile n'envoie rien. Stop sur perte du
   périphérique, changement de caméra pilotée, retrait du droit, arrêt de
   l'agent et au démarrage de l'agent.
5. **Pupitre du fabricant** : prévu comme module d'entrée réseau (le Pi se fait
   passer pour une caméra), ou en cohabitation (le pilote lit l'état de la
   caméra). À étudier plus tard.

## Options écartées
- **Liste des pilotes écrite en dur dans le Core** : chaque marque ajoutée
  toucherait aussi le Core.
- **Profil traduit directement en commandes de marque** (sans actions
  génériques) : chaque profil dépendrait de la marque de la caméra.
- **Homme mort sur « absence d'événement récent »** : il arrêterait la caméra
  pendant un mouvement tenu immobile au stick.
- **Pilotes chargés depuis des paquets séparés (entry points) dès
  maintenant** : inutile dans un monorepo. Le registre le permettra plus tard
  sans changer l'interface.

## Conséquences
- Les pilotes `fake` (caméra) et `fake` (entrée) rendent tout le pilotage
  testable en CI, sans Pi ni caméra.
- Le signal de vie et la configuration du poste s'enrichissent (catalogue,
  bloc `control`, profils) : à décrire dans `docs/api.md` avec les PR
  concernées.
- « Profil de manette » devient **profil d'entrée** (manette, clavier, autre).
- Le menu du Core est vide tant qu'aucun poste à jour ne s'est annoncé.
- Le comportement d'une caméra après un plantage brutal du Pi reste à mesurer
  par marque.
