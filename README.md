# Osmira

Système de production vidéo à distance, construit par modules.

**OsmiraCore** (le Core) est le contrôleur central : configuration des nodes
et des instances, droits, matrice, tally, UMD, supervision, interface web. Ce
n'est pas un module.

| Module | Rôle |
|---|---|
| **OsmiraCam** | Poste cadreur : affichage d'une caméra PTZ parmi plusieurs, bascule instantanée, pilotage à la manette (Raspberry Pi) |
| **OsmiraView** | Multiview (futur, PC Windows avec GPU) |
| **MediaMTX** | Serveur média externe, relié par un adapter |
| Réalisation, mixage… | Modules futurs |

Vocabulaire (node, agent, module, instance, adapter…) : [glossaire](docs/glossary.md).

Documentation : [`docs/`](docs/)

- [Vision et contraintes](docs/vision.md)
- [Architecture](docs/architecture.md)
- [Data model](docs/data-model.md)
- [API](docs/api.md)
- [Glossary](docs/glossary.md)
- [Décisions (ADR)](docs/decisions/README.md)
- [Environnement de test](docs/environnement-de-test.md)
- [Mesures](docs/mesures/)
- [Feuille de route](docs/roadmap.md)
