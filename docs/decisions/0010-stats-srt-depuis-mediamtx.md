# 0010 — Statistiques SRT lues par le Core dans l'API MediaMTX

- Statut : Accepté
- Date : 2026-11-27

## Contexte
Il faut mesurer la robustesse des liaisons SRT (pertes, retransmissions,
paquets jetés, RTT, débit) et garder l'historique pour comparer des essais.
Deux liaisons par image : caméra → MediaMTX et MediaMTX → poste. MediaMTX
(v1.21) expose déjà ces compteurs pour les deux, côté récepteur pour la
première, côté émetteur pour la seconde. Les postes passent par un relais
(`192.168.104.252`) : MediaMTX voit l'adresse du relais, pas celle du Pi.

## Décision
- Nouvelle entité **serveur média** (MediaMTX) : adresse de l'API, identifiants
  facultatifs (mot de passe en écriture seule), activée ou non.
- Le Core lit l'API de chaque serveur **en lecture seule** toutes les 5 s
  (`paths/list`, `paths/static-sources/get/<chemin>`, `srtconns/list`) et
  stocke un relevé par liaison dans SQLite (table `srt_samples`, compteurs
  cumulés tels que donnés par MediaMTX), gardé 7 jours (réglable).
- **Caméra** d'une liaison : par l'URL SRT de la caméra (même hôte que l'API,
  chemin pris dans `streamid=read:<chemin>`).
- **Poste** d'une liaison : l'agent ajoute `station=<id>` à son streamid
  (`read:cam1:::station=panelTest`) ; MediaMTX l'affiche dans le champ `query`
  de la connexion. Vérifié sur MediaMTX v1.21.4. Réglable (`tag_srt_streamid`).
- Le codec, la taille et l'état « prêt » de chaque chemin MediaMTX servent
  aussi à la page Cameras (format vu par le serveur).
- Rien de temps réel n'en dépend : serveur injoignable → seules ses
  statistiques s'arrêtent, signalé dans la page Media servers.

## Options écartées
- **Retrouver le poste par son adresse IP** : faux derrière le relais/NAT.
- **Statistiques SRT lues sur le Pi** : FFmpeg n'expose pas les statistiques
  libsrt à `ptzview` sans modifier le C ; le Pi remonte déjà les symptômes
  (i/s, erreurs de décodage, reconnexions) dans son état. *Revu le 28/11 :
  ajouté en complément, voir ADR 0013.*
- **Prometheus / InfluxDB** : composants de plus à installer ; SQLite suffit
  pour quelques dizaines de liaisons à 5 s (≈ 140 000 lignes par jour pour 8
  liaisons).
- **Stocker des taux plutôt que des compteurs** : les compteurs cumulés
  permettent de recalculer n'importe quel intervalle.

## Conséquences
- Le Core doit pouvoir joindre l'API MediaMTX (port 9997) ; si le Core est
  sur un VPS, il faudra une route (NetBird) ou un relais local.
- MediaMTX donne les pertes MediaMTX → poste vues par l'émetteur ; les paquets
  jetés côté Pi (`RCV-DROPPED`) restent visibles par l'état du poste
  (erreurs de décodage).
- Côté réception (caméra → MediaMTX), `packetsReceivedDrop` compte surtout
  des doublons, pas des pertes ; le Core prend `packetsReceivedBelated`, un
  minimum, car MediaMTX ne publie pas les paquets jamais arrivés
  (`mesures/2026-11-28-srt-dropped-doublons.md`).
- La base grossit : purge automatique au-delà de la durée de conservation ;
  les sessions de mesure (6c) devront être protégées de cette purge.

## Update — 2026-12-01 (ADR 0019, step 5a)
The **media server** entity is now an **instance of module `mediamtx`**
(ADR 0019): same settings (`api_url`, `srt_address`, credentials with a
write-only password, enabled), kept in the instance's `settings`; managed
with `/api/instances`, its state at `/api/instances/{id}/mediamtx`. The web
page "Media servers" stays. Samples name it `media_instance_id`. Reading is
unchanged: the Core polls the API of the `mediamtx` instances without a
node, every 5 s, read only.

## Update — 2026-12-01 (ADR 0019, step 5b): two ways to read MediaMTX
Chosen per server in the Media servers page, both kept:
- **direct** (`node_id` empty): as above, the Core calls the API;
- **through an agent** (`node_id` set): the agent of the MediaMTX machine
  (module `mediamtx`, Linux or Windows) reads the local API at each status
  and sends the answers as they are; the Core parses them with the same
  code. The agent opens the connection: the Core may be on a VPS, and the
  API may listen on 127.0.0.1 only. Only `srt` and `srtAddress` leave the
  machine from the MediaMTX configuration (the rest may hold credentials).
  The SRT address the instances call must then be given (the Core cannot
  guess it). The page says which mode is used and, through an agent, why a
  server cannot be read (node offline, module not installed, MediaMTX
  unreachable from the agent). "Exposed media" shows the last report (a few
  seconds old) instead of a live read.
- Rejected: parsing the answers in the module (two parsers to keep in step
  with MediaMTX versions); sending the whole MediaMTX configuration.

## Update — 2026-12-11 (ADR 0027): no longer read only
Through an agent, the module `mediamtx` also adds, replaces and removes the
paths of the sources pulled by Osmira (`media.pull_url`), and only those:
it never changes a path of the MediaMTX configuration. Reading for the
statistics is unchanged.
