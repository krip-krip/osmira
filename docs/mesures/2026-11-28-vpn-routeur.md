# 2026-11-28 — VPN sur le routeur plutôt que sur le Pi

Le Pi `paneltest` joignait MediaMTX (192.168.104.253) et les caméras
(192.168.105.x) par son propre tunnel NetBird (`wt0`, adresse
100.83.219.117). Le tunnel est maintenant fait **en amont, par le routeur du
site** : le Pi passe par `eth0` et sa passerelle 10.7.1.1, sans NetBird.
Le lien Pi → Core (10.7.1.63, réseau local) ne change pas.

Mesure : Core redémarré à 23:07 pour repartir de zéro. Liaison MediaMTX → Pi,
cam1 à cam4 (UE150, HEVC 1080p50, ~16 Mb/s, latence SRT 20 ms) ; pertes vues
par MediaMTX (émetteur) et par `ptzview` (récepteur).

| | NetBird sur le Pi (23:03–23:07, 4 min) | VPN sur le routeur (23:07–23:10, 3 min) |
|---|---|---|
| Pertes vues par MediaMTX | 7,6 à 8,3 % | 0,17 à 0,30 % |
| Pertes vues par le Pi | 4,9 à 5,6 % | 0,16 à 0,30 % |
| Retransmissions par caméra | ~20 000 | 500 à 900 |
| RTT vu par le Pi | 5 à 7 ms | ~4 ms |
| Paquets jetés (Pi, `dropped`) | 0 à 33 | 0 |
| Erreurs de décodage | 0 | 0 |

Ping Pi → MediaMTX après le changement : 20/20, 3,8 ms en moyenne (2,6–6,0).

## Conclusions

- Les ~8 % de pertes MediaMTX → Pi relevées depuis le 2026-11-27 venaient du
  tunnel fait par le Pi : environ 25 fois moins de pertes avec le tunnel sur
  le routeur.
- Cause non vérifiée. Hypothèse : chiffrement WireGuard en logiciel sur le
  Pi 4 (NetBird en espace utilisateur), à confirmer si un poste doit un jour
  porter son propre tunnel.
- Pour la production : faire le VPN sur le routeur du site, pas sur les postes.

## Réserves

- Périodes courtes (4 et 3 min). La période « avant » contient aussi le
  redémarrage de l'agent (1 reconnexion, 5 s sans image), sans lien avec le
  VPN.
- À refaire : endurance de 30 min ou plus dans cette configuration, pour
  voir si les ~0,3 % restants sont stables, et revoir la latence SRT (20 ms
  pourrait suffire avec si peu de pertes).
