# Fichiers statiques de l'interface

Servis sous `/static/`. Les bibliothèques sont copiées ici (pas de CDN) pour
que l'interface marche sans accès à Internet.

| Fichier | Origine | Version | SHA-256 |
|---|---|---|---|
| `htmx.min.js` | https://unpkg.com/htmx.org@2.0.4/dist/htmx.min.js | 2.0.4 | `e209dda5c8235479f3166defc7750e1dbcd5a5c1808b7792fc2e6733768fb447` |
| `uPlot.iife.min.js` | https://unpkg.com/uplot@1.6.31/dist/uPlot.iife.min.js | 1.6.31 | `2d27e8ad3d228164525ce213f9dc716f39b4e3aee0cc773fb3491c96cf4921a2` |
| `uPlot.min.css` | https://unpkg.com/uplot@1.6.31/dist/uPlot.min.css | 1.6.31 | `df630c6a8d6f8eeaff264b50f73ce5b114f646ffd9a0bb74f049b0a00135fa04` |
| `fonts/Inter-Regular.woff2` | https://github.com/rsms/inter/releases/download/v4.1/Inter-4.1.zip (`web/`) | 4.1 | `e06f6b1bc553aaea4e4668023ed0ab0a147129c3107f511bc7d03d361b0ae085` |
| `fonts/Inter-Medium.woff2` | idem | 4.1 | `0ff3e94614e1493eb556314fd247ae6c4a85a7783b4cc86be539940cf83f2a48` |
| `fonts/Inter-SemiBold.woff2` | idem | 4.1 | `5cb7103e4e605989afebc03d989c79201e54b21b5183db33981f70db9178a301` |
| `fonts/JetBrainsMono-Regular.woff2` | https://github.com/JetBrains/JetBrainsMono/releases/download/v2.304/JetBrainsMono-2.304.zip (`fonts/webfonts/`) | 2.304 | `a9cb1cd82332b23a47e3a1239d25d13c86d16c4220695e34b243effa999f45f2` |
| `fonts/JetBrainsMono-Medium.woff2` | idem | 2.304 | `086c48dfbea9ddaff1320f7e09399b8e2924e88ce67453721255db3bdbb5a353` |

Polices sous licence SIL OFL 1.1 : `fonts/LICENSE-Inter.txt`,
`fonts/LICENSE-JetBrainsMono.txt`.

Mise à jour : télécharger la nouvelle version, mettre ce tableau à jour,
relancer les tests.

`tokens.css`, `components.css` et `fonts.css` sont des copies du système de
design (`docs/design-system/`, la référence) : modifier là-bas, recopier ici.
`tests/test_design_system.py` échoue tant que les deux diffèrent.
