# Measurements — the agent as a systemd service on the Pi (2026-12-11)

First bench run of `agent/linux/install.sh` (ADR 0026) on panelTest, before
the pull request was merged.

## Setup

- panelTest: Raspberry Pi 4 (1 GB), Raspberry Pi OS Trixie, Debian's
  Python 3.13.5, one HDMI screen on HDMI-A-1 (HDMI-A-2 empty), OsmiraCam
  instance `ins-35vy69`, sources through MediaMTX (SRT, NetBird).
- Before: the agent started by hand (`setsid nohup uv run …`) from a copy of
  the repository in the home folder, node `node-wzqvew`.
- `sudo install.sh install --import-from ~/osmira/agent` after stopping the
  hand-started agent (SIGINT: "stopping", player "terminé").
- First try failed: `uv pip install` ran outside the repository folder and
  could not find `./agent` (the CI ran from that folder). Fixed in the same
  pull request; the CI now runs the test from `/`.

## Results

| Check | Result |
|---|---|
| Install (venv on Debian's python3, player built with `make`, user, unit, udev rule) | OK |
| Same node in the Core (state taken over) | OK, `node-wzqvew` |
| Processes | agent and player as `osmira`, player from `/opt/osmira/bin` |
| `/etc/osmira` | `root:osmira`, not readable by the person's account (by design) |
| Reboot | Pi up at 20:44:07, agent started 6 s later without any login, node taken back, picture shown |
| `systemctl restart` | "stopping" 3 ms after the request, player stopped by the agent 110 ms later, service stopped after 0.4 s; first picture 2.2 s after the request |
| `kill -9` of the agent | systemd killed the orphan player at once (`KillMode=mixed`), restart 5.2 s later (`RestartSec=5`), first picture 7.2 s after the kill; no stop sent to the cameras (ADR 0026) |

## Notes

- **Journal in memory only**: Raspberry Pi OS sets `Storage=volatile`
  (`/usr/lib/systemd/journald.conf.d/40-rpi-volatile-storage.conf`) to spare
  the SD card. The journal of the boot before is lost: the first restart
  and kill of this run could not be read after the reboot and were done
  again. Decision: the journal stays volatile (ADR 0026).
- A first combined command (`restart; sleep; kill -9`) hung before the
  restart over `ssh -t`; the same steps one by one worked. Not explained.
- The udev rule of the gamepad LEDs also sits in `/etc/udev/rules.d` from an
  earlier manual install (same content); the package path is
  `/usr/lib/udev/rules.d`.
