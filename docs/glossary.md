# Glossary

The words below are used the same way everywhere: code, docs, web interface,
commits. Decision: [ADR 0019](decisions/0019-nodes-agents-modules-instances.md).

> **A node hosts, an instance does, the agent links.**

## Main terms

| Term | Definition | In code | French | Not to be confused with |
|---|---|---|---|---|
| **Core** | The central controller, only one. Configures, supervises, broadcasts the state. It is **not** a module. | `osmiracore`, folder `core/` | Core (OsmiraCore) | module |
| **Node** | A machine of the system (physical or VM): OS, resources (CPU, RAM, CMA, HDMI outputs, decoders), identity, token. | `node`, `node_id` (default: hostname) | nœud | instance, station |
| **Agent** | The only program of a node that talks to the Core. **One per node**, generic, knows no module. Keeps the config locally, supervises the instances, reports the node metrics, routes the events. | `osmira_agent`, command `osmira-agent`, folder `agent/` | agent | adapter, module |
| **Module** | A *type* of software plugged into the system, ours or third-party. | `module` (`"osmiracam"`, `"osmiraview"`, `"mediamtx"`) | module | instance |
| **Instance** | A running copy of a module, with an id chosen by the user. Receives a config and rights, has outputs (matrix destinations). On a node (managed by an agent) or reached directly by the Core. | `instance`, `instance_id` (e.g. `cam-op1`) | instance | node, module |
| **Adapter** | Thin code that translates between the generic interface and the language of a module (file, local HTTP, API…). Runs in the agent, or in the Core for a module reached through its API. | class implementing `ModuleAdapter` | adaptateur | driver, module |
| **Engine** | Internal component of a module, invisible to the Core. | `osmiracam-player` is the engine of OsmiraCam | moteur | module |
| **Player** | Video engine of OsmiraCam, in C: receives and decodes the SRT sources permanently, displays through DRM/KMS, draws tally/UMD/NO SIGNAL, local HTTP API. **Does no PTZ.** Tied to Linux without a desktop (KMS, DRM PRIME). Formerly `ptzview`. | `osmiracam-player`, `osmiracam-player.conf` | lecteur | OsmiraCam (the whole module) |
| **Device** | Equipment we command without installing software on it: PTZ camera, gamepad, switcher. | — | appareil | node |
| **Driver** | Code that commands one brand of device; belongs to a module (OsmiraCam). ADR 0006, 0015, 0018. | `CameraDriver`, declarative drivers | pilote | adapter |
| **Source** | A stream received in the system (ADR 0017). A source with a control block is a camera. | `source` | source | camera, input |
| **Output** | A video output of an instance, destination of the matrix. | `output` (1…n) | sortie | node HDMI port |

## Forbidden synonyms

| Do not say | For | Say |
|---|---|---|
| station, poste, host | a machine | **node** |
| station, unit, service, app | a running module | **instance** |
| plugin, connector, driver | the glue between agent and module | **adapter** |
| module | a component inside a module | **engine** |
| module | the Core | **Core** |

"Poste cadreur" (camera operator position) may stay as a **label** in the web
interface for an OsmiraCam instance, never as an entity in code or docs.

## Other terms

| Term | Definition | French |
|---|---|---|
| **Matrix** | Choice of the source shown on each output of each instance (ADR 0009). The Core commands, the instance executes. | matrice |
| **Right** | Per instance and source: `view`, `decode`, `control`. | droit |
| **Input profile** | Mapping of an input device (dead zone, curve, inversion, buttons) to generic actions (ADR 0015, 0016). | profil d'entrée |
| **Catalog** | What a node announces it can run: adapters, and per adapter its drivers, input types, engines. | catalogue |
| **Tally** | Per source: `off`, `pvw` (green), `pgm` (red). | tally |
| **UMD** | Text under the picture (under monitor display); the source label by default. | UMD |
| **Displayed source / controlled camera** | What an output shows vs what the gamepad drives; the same at first, kept apart in the model. | source affichée / caméra pilotée |

## Legacy names

Still in the code until their step of the refactor (ADR 0019). Do not rename
them on the fly: each rename has its own pull request.

| Legacy | Becomes | Refactor step |
|---|---|---|
| folders `osmiracore/`, `osmiracam/` | `core/`, `agent/`, `modules/osmiracam/`… | 2 |
| `ptzview` | `osmiracam-player` (ADRs and measurements keep `ptzview`) | 3 |
| `osmiracam_agent`, `osmiracam-agent` | `osmira_agent`, `osmira-agent` + module `osmiracam` | 3 |
| `station` (Core, API, agent) | node + instance | 4 |
| `MediaServer` | instance of module `mediamtx` | 5 |
