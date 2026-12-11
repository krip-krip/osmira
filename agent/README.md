# osmira-agent — the agent of a node

The only program of a node (a machine of the system) that talks to
OsmiraCore. One per node, generic: it knows no module. Vocabulary:
[glossary](../docs/glossary.md); decision: [ADR 0019](../docs/decisions/0019-nodes-agents-modules-instances.md).

What it does:

1. fetches the configuration of its node from the Core and keeps a local
   copy (`state/node-config.json`): with the Core unreachable, the node
   starts again on it;
2. runs each **instance** listed in that configuration through the
   **adapter** of its module, each one with its own folder
   (`state/<instance>/`) and supervised on its own: an instance that fails
   is stopped (left safe) and started again after `restart_delay_s`,
   without touching the others;
3. follows the Core's event stream (SSE) and routes the events: a new
   configuration is fetched by the agent; `select` goes to the instance it
   names; `tally`, `umd`, `state` concern sources and go to every instance;
4. sends the node status every `status_interval_s` (heartbeat): node figures
   (CPU, memory, temperature, disk, network...), the state of each instance
   and what each one reports, and the **catalog** of the node (its adapters
   and what they offer); the same status is written to `state/status.json`
   for local tools, with `core_reached` and `last_contact`, also while the
   Core is unreachable;
5. sends the Core the switches made locally (the gamepad), keeping them
   while the Core is unreachable.

The Core always receives the connection from the agent (ADR 0005): routes
`/api/nodes/{id}/config`, `/events`, `/status`, and
`/api/instances/{id}/outputs/{n}/selection` for a local switch. `legacy.py`
only takes over the state and refuses the `agent.toml` of agents older than
ADR 0019 step 3 (removed after the bench test).

## Modules and adapters

A module plugs in with an adapter class implementing `ModuleAdapter`
(`src/osmira_agent/adapter.py`), declared in the module's `pyproject.toml`:

```toml
[project.entry-points."osmira.adapters"]
osmiracam = "osmiracam.adapter:OsmiraCamAdapter"
```

Installing the module next to the agent is enough. The agent never imports a
module (a test checks it). The table of `agent.toml` named after the module
(`[osmiracam]`...) is handed to its adapter as is.

Modules today: [OsmiraCam](../modules/osmiracam/README.md) (camera operator
position, Linux) and [mediamtx](../modules/mediamtx/README.md) (MediaMTX read
through the agent of its machine, Linux or Windows).

## Install and run

The agent and the modules share one Python environment: a uv workspace
(`pyproject.toml` and `uv.lock` at the root of the repository). Run the agent
from the folder of a module installed on the node, so that the module is in
the environment; on an OsmiraCam node (the Pi):

```
cd ~/osmira/modules/osmiracam && uv sync
cd ~/osmira/agent && cp agent.toml.example agent.toml   # then set core_url and label
cd ~/osmira/modules/osmiracam && uv run osmira-agent -c ../../agent/agent.toml
```

At its first start the agent draws the node's id (`node-xxxxxx`), keeps it in
`state/node_id` and **announces itself** to the Core (ADR 0023): the node
appears on the Nodes page by itself, with its `label` (the hostname when not
set) and capacities prefilled from its hardware model. A label already used by
another node is refused: the agent logs it and the Nodes page shows it until
`label` is changed and the agent restarted.

On the MediaMTX machine, run it from `modules/mediamtx` instead (see its
README; works on Windows). On Windows, install it as a service instead:
[`windows/README.md`](windows/README.md) (ADR 0025); on Linux (the Pi), as
a systemd service: [`linux/README.md`](linux/README.md) (ADR 0026).

Ctrl+C (or SIGTERM) stops the agent: every instance is stopped and left
safe first. Also works on Windows.

`log_dir` in `agent.toml` also writes the log to `<log_dir>/agent.log`
(5 files of 5 MB at most); without it the log goes to the console only
(journald on the Pi).

## Node figures on Windows

On Linux the figures and machine facts are read in `/proc` and `/sys`. On
Windows (ADR 0025) they come from `psutil`, installed on Windows only, and
the registry: same report, so the Core shows them the same way.

- figures: CPU % (average and busiest core), CPU frequency (often the nominal one), memory, swap
  (page file), system disk, uptime, network per interface that is up
  (loopback left out), followed processes (`mediamtx` matches
  `mediamtx.exe`);
- facts: model (BIOS maker and model), processor, RAM, Windows edition,
  version and build ("Windows 11" when the build is 22000 or more: the
  registry still says "Windows 10"), IPv4 addresses of all interfaces
  (without loopback and 169.254.x.x);
- always empty: load, temperature, throttling, CMA (Linux or Pi only).

## Development

```
cd agent
uv run pytest            # tests of the agent alone, with fake adapters
uv run ruff check        # style
uv run ruff format       # formatting
```

`uv run` in `agent/` installs the agent only (the module tests run in their
own folder). CI: job `agent` of `.github/workflows/ci.yml`, on Linux and Windows.
