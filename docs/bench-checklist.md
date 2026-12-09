# Bench checklist — tests waiting for the Pi

Everything merged without the Pi (PRs #56, #57, #58, 2026-11-29) and the
older open questions of the roadmap, in the order to run them. Tick each line
and write the results in `docs/mesures/` (one file per session).

Rules on the real cameras: **never store or delete a preset** (no
`--allow-store`, no long press stored), and warn before anything that could.

## 0. Before starting
- [x] On the laptop: nothing must post statuses as panelTest (old
      `fake_station.py`, test agents).
- [x] The Core runs on a **new database** since ADR 0019 step 4 (the old
      one: `core/osmiracore-old-20261130.db`): create the node `panelTest`
      (Nodes page: 4 decoders, 2 HDMI outputs), its OsmiraCam instance
      `cam-op1` ("Add instance" on its node, Nodes page), the real sources (cam1–cam4 via `mtx`,
      test1–test4 test patterns) and the rights of `cam-op1`. Done (2026-11-30, `mesures/2026-11-30-bench-adr0019.md`)
      without test patterns (test1/test2 are fake sources with no stream).
- [x] Deploy `main` on panelTest (2026-11-30, `mesures/2026-11-30-bench-adr0019.md`). ADR 0019 steps 2–3 moved the folders
      (`osmiracam/agent` → `agent` + `modules/osmiracam`, `osmiracam/player`
      → `modules/osmiracam/player`), renamed ptzview `osmiracam-player` and
      made the agent generic, so the first time:
      1. `git archive HEAD pyproject.toml uv.lock agent modules | ssh paneltest 'tar -x -C ~/osmira'`
      2. on the Pi: `mv ~/osmira/osmiracam/agent/agent.toml ~/osmira/osmiracam/agent/state ~/osmira/agent/`
      3. rewrite `~/osmira/agent/agent.toml` from `agent.toml.example`:
         `station_id` may stay (or becomes `node_id`); `tag_srt_streamid`,
         `[control]` and `[ptzview]` go under `[osmiracam]`,
         `[osmiracam.control]`, `[osmiracam.player]` (`.general`,
         `.outputN`); drop `binary` and `conf_path` (defaults are right).
         The agent refuses the old layout with a message.
      4. `cd ~/osmira/modules/osmiracam/player && make`, then
         `cd ~/osmira/modules/osmiracam && ~/.local/bin/uv sync`
      5. run: `cd ~/osmira/modules/osmiracam && ~/.local/bin/uv run osmira-agent -c ../../agent/agent.toml`.
         First start: the saved configuration is taken over
         (`state/config.json` → `state/node-config.json`, selection and
         slots → `state/panelTest/`), so it starts even with the Core
         stopped.
      6. the udev rule is the same file (`modules/osmiracam/udev/`): nothing
         to reinstall
      7. once the agent works: `rm -r ~/osmira/osmiracam` (the environment
         is `~/osmira/.venv`, workspace root: nothing else to remove).
         **Not done yet.**

## 1. Agent after the "sources" renaming (#56)
- [x] **First, with the Core stopped**: start the agent. It must start from
      the configuration saved by the old agent (key `cameras`) and show the
      pictures. That proves the agent can still start with no Core.
- [x] Start the Core: the agent fetches the new config (`sources`), and its
      status is accepted (Core log: `POST /api/nodes/panelTest/status 204`,
      no 422). Nodes page: panelTest online, cam-op1 running.
- [x] Matrix switch from the Core: the picture changes (`select` event with
      `source_id`).
- [x] Tally page: PGM / PVW → red / green border on screen and on the DS4
      light bar; UMD text forced then cleared (back to the Label).
- [x] D-pad switching (`select_source`) with the built-in profile and with a
      Core profile; the switch shows up in the matrix.
- [x] Sources page: the built-in drivers (`panasonic_aw`, `fake`) are back in
      the menu once the agent has reported; the "no catalog" warning is gone.

## 2. Matrix colours (#57)
- [x] Click a cell: **orange**, then **blue** in less than 0.5 s (the status
      is sent right after the switch, about 0.2 s; the grid is reloaded every
      300 ms while a cell is orange).
- [x] Gamepad switch: the blue cell follows the gamepad.
- [x] **Green** for every source the instance decodes with pictures;
      **pale green** for an input without signal (unplug one camera or test
      pattern); **empty** for a source with the view right but not decoded
      (more viewable sources than player inputs); **X** without the view right.
- [x] Stop the agent: a cell clicked now stays **orange** (never
      acknowledged); start the agent again → it turns blue.
- [ ] Browser: after an update, the page uses the new style sheet without
      Ctrl+Shift+R (versioned static files).

## 3. Declarative driver, Panasonic example (#58)
**Dropped**: declarative drivers were removed by ADR 0024; kept for the record.
From the PC first, no Core needed (`cd modules/osmiracam`):
- [ ] `uv run osmiracam-ptz --definition ../../docs/drivers/examples/panasonic_aw_http.json --host 192.168.105.51 -v move 0.3 0 --duration 1`
      → moves right, then stops.
- [ ] Same with `move 0 0.3`, `zoom -0.5`, `focus 0.3`, `autofocus on|off`,
      `preset recall 1` (**recall only**), `stop`; compare the latency of each
      command (`-v`) with `--driver panasonic_aw` (24–53 ms measured on
      2026-11-28).
- [ ] `drive` with the DS4 (no `--allow-store`): directions, speeds, stop when
      the DS4 is unplugged.
Then through the agent on panelTest:
- [x] Set a source to `panasonic_aw_http` with the control right: config has
      `control.definition`; no ⚠ on the Sources page (agent announces the
      `http` engine).
- [ ] Drive it with the DS4: same behaviour as `panasonic_aw`; stop on unplug
      (55–70 ms on 2026-11-28); stop when the shown source changes.
- [ ] Core stopped: still drivable (definition kept in the saved config).
      2026-11-30: driver recreated from the saved definition, agent
      restarted without the Core; driving not tried (no movement).
- [x] Edit the driver in the Core (e.g. `min_interval_ms`): the instance gets
      the new config, the driver is recreated, the camera is stopped first.
- [ ] Camera in standby or wrong password: the Core shows the error
      (`camera busy or in standby`, `authentication refused`).
      2026-11-30: unreachable camera (wrong port) seen in the node status
      (API) within 5 s; **no web page shows it** (to add).
- [ ] UE150 with "User auth" on: Digest works for control (open question).

## 4. Older open tests (roadmap)
- [ ] **Two screens** on the two HDMI outputs of the Pi 4 (`outputs = 2`,
      one source per output, matrix columns `out 1` / `out 2`).
- [ ] **Endurance ≥ 30 min** with the VPN on the site router: SRT loss
      (~0.3 % expected), `dropped` / `belated` at SRT latency **20 vs 40 ms**,
      free CMA over time, no stream stall.
- [ ] **Number of streams**: 6 streams at 50 fps in endurance (CMA).
- [ ] **Camera with no more commands**: what the UE150 does if the Pi dies
      while moving (pull the network cable of the Pi during a move).
- [ ] **osmiracam-player in SRT listener mode** (ADR 0011): a source that calls the
      instance.
- [ ] **On site**: glass-to-glass latency, UE150 pan/tilt ramp, high-speed
      video for the Pi part (protocol: `mesures/protocol-ptz-to-picture-latency.md`).
