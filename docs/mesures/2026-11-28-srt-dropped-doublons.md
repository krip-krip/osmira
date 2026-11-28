# 2026-11-28 — « Dropped » caméra → MediaMTX : des doublons, pas des pertes

Session d'analyse des stats SRT (Core redémarré à 22:46:47 pour repartir de
zéro). La page Links montrait des paquets « dropped » sur la liaison
caméra → MediaMTX pour cam1, cam3 et cam4 (4 dernières minutes : 106, 11 et
75), présentés comme « image abîmée ». C'était faux.

Banc : caméras UE150 cam1–cam5 tirées par MediaMTX v1.21.4 (sources SRT
statiques, latence 20 ms), mires test1–test4 publiées en local ; Pi
`paneltest` lit cam1–cam4 par le relais `.252`.

## Constat

Sur chaque relevé de 5 s, et pour toutes les liaisons :
`packetsReceivedDrop = packetsReceivedRetrans − packetsReceivedLoss`.
Exemple cam1 : 7 perdus, 12 retransmis reçus, 5 « drop ».

Compteurs cumulés de MediaMTX (depuis 12:51), lus à 22:52 :

| Entrée | reçus − uniques | `packetsReceivedDrop` | `packetsReceivedBelated` | pertes détectées |
|---|---|---|---|---|
| cam1 | 2145 | 2145 | 0 | 17 353 |
| cam2 | 602 | 602 | 0 | 16 430 |
| cam3 | 3506 | 3506 | 0 | 30 107 |
| cam4 | 1256 | 1256 | 0 | 28 314 |
| cam5 | 562 | 562 | 0 | 5 777 |
| test1–4 | 11 / 14 / 6 / 2 | 11 / 14 / 6 / 2 | 0 | — |

« drop » = exactement les paquets reçus en double : un paquet perdu a été
retransmis deux fois (deux NAK), la seconde copie est ignorée. Aucun paquet
arrivé trop tard (`belated` = 0). Côté Pi sur la même période : 0 erreur de
décodage, 0 reconnexion, 0 s sans image.

## Pourquoi (code de la bibliothèque SRT de MediaMTX)

MediaMTX utilise `datarhei/gosrt` (Go), pas libsrt. Lu dans
`congestion/live/receive.go` (branche principale) : le compteur de « drop »
du récepteur augmente pour tout paquet **reçu mais ignoré** : doublon, paquet
déjà acquitté, paquet arrivé après son heure de lecture (`belated`, compté
aussi en drop), paquet indéchiffrable ou abandonné par l'émetteur. Un paquet
**jamais arrivé** n'y est pas : gosrt le compte dans `PktLost`, que MediaMTX
**n'expose pas** dans son API (`packetsReceivedLoss` = pertes détectées, même
rattrapées ensuite).

libsrt (dans `ptzview`, sur le Pi) n'a pas ce sens : son `dropped` compte les
paquets manquants à l'heure de lecture, une vraie perte.

## Correction (Core)

Liaison caméra → MediaMTX : `packets_dropped` vient maintenant de
`packetsReceivedBelated` (arrivés après leur heure de lecture : ils
manquaient à la lecture). C'est un **minimum** des dégâts : un paquet qui
n'arrive jamais ne se voit pas dans MediaMTX, seulement plus loin, côté Pi
(`dropped` de `ptzview`, erreurs de décodage). Libellé de l'interface :
« Too late ». Les doublons se lisent par différence (retransmis − perdus).
Liaison MediaMTX → poste : inchangée (`packetsSendDrop` de l'émetteur).

Les relevés enregistrés avant la correction gardent l'ancienne valeur
(doublons) ; ils disparaissent avec la purge (7 jours).

## Côté Pi (libsrt, `ptzview`), compteurs depuis le redémarrage de l'agent (22:35, environ 18 min)

| Entrée | perdus | retransmis | jamais rattrapés (perdus − retransmis) | `dropped` | `belated` | erreurs de décodage |
|---|---|---|---|---|---|---|
| cam1 | 71 965 | 71 949 | 16 | 6 | 20 298 | 0 |
| cam2 | 140 638 | 140 599 | 39 | 86 | 31 756 | 0 |
| cam3 | 151 535 | 151 491 | 44 | 110 | 31 692 | 0 |
| cam4 | 123 038 | 123 024 | 14 | 89 | 28 799 | 0 |

Beaucoup de retransmissions arrivent après l'heure de lecture (`belated`) :
avec 20 ms de latence, la liaison MediaMTX → Pi (environ 7–8 % de pertes,
par le relais `.252`) est juste. Quelques dizaines de paquets réellement
jetés, sans erreur de décodage signalée : à suivre (question ouverte de la
feuille de route sur la latence SRT).
