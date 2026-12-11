# 0026 — The agent as a systemd service, laid out like the future .deb

- Status: Accepted
- Date: 2026-12-11

## Context
On a Linux node (the Pi of an OsmiraCam position, or a Linux MediaMTX
machine) the agent is started by hand in the background (`setsid nohup uv
run …`) from a copy of the repository in the user's home: it does not start
again after a reboot or a crash, runs with the rights of a person's account
(`sudo`, SSH keys) and writes its log to a file of the repository. Windows
now has a service (ADR 0025). A `.deb` package will later automate the
whole installation: the layout chosen now must be the package's.

## Decision
1. **systemd service `osmira-agent`**, started at boot after the network
   (`network-online.target`), restarted 5 s after a failure
   (`Restart=on-failure`).
2. **Stop**: `KillMode=mixed`: systemd sends SIGTERM to the agent only, which
   stops its instances itself and in order (OsmiraCam: cameras, then the
   player); whatever is left is killed after `TimeoutStopSec=15`. systemd
   waits this time at shutdown too.
3. **System user `osmira`** (no password, no login shell), member of `video`
   (DRM/KMS display, `vcgencmd`), `render` (hardware decoding) and `input`
   (gamepad and its LEDs, udev rule of the module). Declared in a
   `sysusers.d` file: the same for the install script and the package.
4. **Layout (FHS), the package's**:
   - `/opt/osmira/venv`: virtual environment on **Debian's `python3`**
     (security fixes through `apt`), the agent and the module installed
     non-editable exactly from `uv.lock`; `/opt/osmira/bin/osmiracam-player`;
   - `/etc/osmira/agent.toml` (root, readable by `osmira`; a conffile of the
     package: never overwritten by an update);
   - `/var/lib/osmira` (`StateDirectory`): `node_id`, stored configuration,
     instance folders;
   - log: the journal (`journalctl -u osmira-agent`), no `log_dir`; kept
     **in memory** as Raspberry Pi OS sets it (`Storage=volatile`, spares
     the SD card): lost at each reboot, by choice;
   - unit in `/usr/lib/systemd/system`, user in `/usr/lib/sysusers.d`, udev
     rule in `/usr/lib/udev/rules.d`.
5. **Until the package: `agent/linux/install.sh`** (`install`, `update`,
   `uninstall`, `status`), the counterpart of `install.ps1`; builds the
   player on the node (`make`) unless given one; `--import-from` takes the
   settings and state of an agent started by hand (same node id).
6. **No stop sent from outside after a brutal death of the agent** (killed,
   out of memory). The agent keeps sending a stop to the camera it drives
   when the gamepad is lost, when the driven camera changes and when it or
   an instance stops (ADR 0015); a process that is killed cannot. A stop
   sent afterwards by systemd (`ExecStopPost`) was refused: several
   positions may drive the same camera (ADR 0021), and a crashed node must
   not cut another operator's move.

## Rejected options
- **Run as the person's account**: not on every node, too many rights.
  **As root**: a fault in the agent or a module would have every right.
  **`DynamicUser`**: state files owned by a changing id, harder to help on
  site.
- **A Python of our own (uv) as on Windows**: same version everywhere, but
  heavier and patched by us; Debian's is there and kept up to date.
- **`ExecStopPost` stop to every camera, or to the last moving one**: see 6.

## Consequences
- Measured: the FR7 and the CR-N300 have no watchdog, they keep moving
  without commands (`docs/mesures/camera-comparison.md`); the UE150 is not
  measured yet. After a brutal death the camera goes on until an operator
  takes it back: the agent is running again ~5 s later, and moving then
  releasing the stick sends the stop.
- A power or network loss of the node is not covered either: only a camera
  that stops by itself would be.
- The package (arm64, built in CI) will ship the same files, build the
  virtual environment and the player in CI, and create the user through
  `sysusers.d`.
- Debian's `python3` changes only with a Debian release: the environment
  is rebuilt then (`install.sh update`, later a new package).
