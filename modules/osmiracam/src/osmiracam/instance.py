"""One OsmiraCam instance: keeps osmiracam-player running with the latest
configuration and shows on each output the source chosen in the Core's
matrix (ADR 0009). The agent talks to the Core; the adapter (adapter.py)
hands this class the configuration and the events.

- A new configuration rewrites osmiracam-player.conf and, when needed,
  restarts the player, which then starts each output on its selected source;
  otherwise only the inputs that changed are updated live.
- "select" switches the player at once.
- Camera control (pilot.py): the source shown on the output followed by the
  gamepad is the one it drives. A switch made on the gamepad shows the new
  source at once, then goes to the Core through the agent, which keeps it
  while the Core is unreachable (the last command wins, ADR 0016).
- Tally and UMD ("tally", "umd" events, and in "state"): pushed to the
  player on the source's input and written in osmiracam-player.conf (a
  restarted player shows them at once); checked against the player's
  /status at every status report. Kept in memory only: after a restart
  without the Core, tally off and the sources' labels, until the Core
  answers. While the Core is merely unreachable, the last tally stays.
"""

import asyncio
import contextlib
import logging
import os
from pathlib import Path
from typing import Any

from osmira_agent.adapter import Event, InstanceContext
from osmira_agent.process import Supervisor

from osmiracam import player_conf
from osmiracam.config import InstanceConfig, SelectionStore, SlotsStore, Source
from osmiracam.control.actions import SelectSource
from osmiracam.pilot import Pilot
from osmiracam.player_client import PlayerClient, PlayerUnavailable
from osmiracam.player_conf import TALLY_VALUES, tally_of, umd_text
from osmiracam.settings import MAX_OUTPUTS, OsmiraCamSettings

log = logging.getLogger(__name__)

SELECT_RETRY_INTERVAL_S = 0.5
LABEL_MAX_BYTES = 95  # the player cuts longer UMD texts


class OsmiraCamInstance:
    def __init__(
        self,
        settings: OsmiraCamSettings,
        context: InstanceContext,
        supervisor: Supervisor,
        player: PlayerClient,
        pilot: Pilot | None = None,
    ) -> None:
        self._settings = settings
        self._context = context
        self._supervisor = supervisor
        self._player = player
        self._selection_store = SelectionStore(settings.state_dir)
        # Switch still waiting for the player, per output (the latest choice wins).
        self._select_tasks: dict[int, asyncio.Task[None]] = {}
        self.config: InstanceConfig | None = None
        # Source chosen by the Core for each output (missing or None: no
        # choice), kept on disk to show it again after a restart.
        self.selected: dict[int, str | None] = self._selection_store.load()
        # Last player input successfully switched to, per output (logs, tests).
        self.shown_slots: dict[int, int] = {}
        # Source id in each player input (stable across configuration changes).
        self._slots_store = SlotsStore(settings.state_dir)
        self.assignment: list[str | None] | None = self._slots_store.load()
        # From the Core, per source id (missing: tally off, the source's label).
        self.tally: dict[str, str] = {}
        self.umd: dict[str, str] = {}
        self._pilot = pilot
        if pilot is not None:
            pilot.on_switch = self.gamepad_switch
            pilot.tally_of = lambda source_id: tally_of(source_id, self.tally)

    # --- start and configuration ----------------------------------------------

    async def apply(self, data: dict[str, Any]) -> None:
        """A configuration from the Core (or the local copy)."""
        config = InstanceConfig.from_json(data)
        ptz = self._settings.player
        if len(config.sources) > ptz.slots:
            log.warning(
                "%d sources in the configuration, the player has %d inputs: only the first %d"
                " shown",
                len(config.sources),
                ptz.slots,
                ptz.slots,
            )
        tag = self._settings.tag_srt_streamid
        old_config, old_assignment = self.config, self.assignment
        assignment = player_conf.assign_slots(config, ptz.slots, old_assignment)
        text = player_conf.render(config, ptz, self.selected, tag, assignment, self.umd, self.tally)
        _write_atomic(ptz.conf_path, text)  # for the next start of the player
        self.config, self.assignment = config, assignment
        self._slots_store.save(assignment)
        if self._pilot is not None:
            await self._pilot.apply(config)
            await self._pilot.follow(self.shown_source(self._pilot.output))

        if not self._supervisor.running:
            self._supervisor.start()
            return
        if old_config is None or player_conf.restart_settings(
            old_config, ptz, old_assignment
        ) != player_conf.restart_settings(config, ptz, assignment):
            log.info("player settings changed: restarting it")
            await self._supervisor.restart()
            return
        # Only the inputs that changed, without disturbing the picture on screen.
        before = player_conf.slot_inputs(old_config, ptz.slots, old_assignment, tag, self.umd)
        after = player_conf.slot_inputs(config, ptz.slots, assignment, tag, self.umd)
        try:
            for slot, (old, new) in enumerate(zip(before, after, strict=True), start=1):
                if (new[0], new[2]) != (old[0], old[2]):
                    await self._player.set_input(slot, new[0], new[2])
                    log.info("input %d: %s (%d ms)", slot, new[0] or "disabled", new[2])
                if new[1] != old[1]:
                    await self._player.set_label(slot, new[1])
        except PlayerUnavailable as exc:
            log.warning("cannot update the player inputs live (%s): restarting it", exc)
            await self._supervisor.restart()
            return
        # A shown source may have left: show the sources chosen by the Core again.
        for output in range(1, player_conf.output_count(config) + 1):
            await self.select(self.selected.get(output), output)

    # --- selection --------------------------------------------------------------

    async def select(self, source_id: str | None, output: int = 1) -> None:
        """Show on `output` the source chosen by the Core (None: first viewable source)."""
        if source_id != self.selected.get(output):
            self.selected[output] = source_id
            self._selection_store.save(self.selected)
        if self.config is None:
            return  # applied as start_camera once a configuration arrives
        slots = self._settings.player.slots
        slot = player_conf.display_slot(self.config, slots, source_id, self.assignment)
        if source_id is not None and source_id not in (self.assignment or []):
            log.warning(
                "source '%s' is not among the player inputs: showing input %d", source_id, slot
            )
        if self._pilot is not None and output == self._pilot.output:
            await self._pilot.follow(self._slot_source_id(slot))
        # Latest choice wins: drop a switch of this output still waiting for the player.
        previous = self._select_tasks.get(output)
        if previous is not None:
            previous.cancel()
        self._select_tasks[output] = asyncio.create_task(
            self._push_select(slot, output), name=f"player-select-{output}"
        )

    async def _push_select(self, slot: int, output: int) -> None:
        """Switch the player, retrying while it is (re)starting."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._settings.player.select_retry_s
        while True:
            try:
                await self._player.select(slot, output)
            except PlayerUnavailable as exc:
                if loop.time() >= deadline:
                    log.warning(
                        "could not switch the player output %d to input %d: %s", output, slot, exc
                    )
                    return
                await asyncio.sleep(SELECT_RETRY_INTERVAL_S)
            else:
                self.shown_slots[output] = slot
                # The status goes at once, so that the Core's matrix sees the
                # switch acknowledged (orange -> blue) without waiting.
                self._context.report_now()
                log.info(
                    "output %d: showing input %d (%s)",
                    output,
                    slot,
                    self.selected.get(output) or "first viewable source",
                )
                return

    def shown_source(self, output: int) -> str | None:
        """Source shown on an output: the Core's choice, or the first viewable one."""
        if self.config is None:
            return None
        slots = self._settings.player.slots
        slot = player_conf.display_slot(
            self.config, slots, self.selected.get(output), self.assignment
        )
        return self._slot_source_id(slot)

    def _slot_source_id(self, slot: int) -> str | None:
        if self.config is None:
            return None
        sources = player_conf.slot_sources(
            self.config, self._settings.player.slots, self.assignment
        )
        return _slot_source(sources, slot)

    # --- switch from the gamepad ----------------------------------------------------

    async def gamepad_switch(self, action: SelectSource) -> None:
        """Previous / next / n-th viewable source (in position order, wrapping
        around) on the output the gamepad follows."""
        if self.config is None or self._pilot is None:
            return
        output = self._pilot.output
        viewable = [c.id for c in self.config.sources if c.view and c.id in (self.assignment or [])]
        if not viewable:
            return
        current = self.shown_source(output)
        index = viewable.index(current) if current in viewable else -1
        match action.target:
            case "next":
                source_id = viewable[(index + 1) % len(viewable)]
            case "previous":
                source_id = viewable[(index - 1) % len(viewable)] if index >= 0 else viewable[-1]
            case int(number) if 1 <= number <= len(viewable):
                source_id = viewable[number - 1]
            case _:
                log.info("gamepad asked source %s: no such source here", action.target)
                return
        if source_id == current:
            return
        log.info("gamepad: output %d -> %s", output, source_id)
        await self.select(source_id, output)
        await self._context.send_selection(output, source_id)

    def _known_output(self, output: object) -> bool:
        """An output of this instance that the player has (others are ignored)."""
        if not isinstance(output, int):
            return False
        count = player_conf.output_count(self.config) if self.config else MAX_OUTPUTS
        return 1 <= output <= count

    # --- events from the Core ---------------------------------------------------

    async def on_event(self, event: Event) -> None:
        """Events from the Core. The agent has already fetched a newer
        configuration if needed, and left out the choices of the Core for
        outputs switched on the gamepad and not yet sent."""
        if event.name == "state":
            changed = self._take_states(event.data.get("sources"))
            for item in event.data.get("selections", []):
                if self._known_output(item.get("output")):
                    await self.select(item.get("source_id"), item["output"])
            await self._show_states(changed)
        elif event.name == "select":
            if self._known_output(event.data.get("output")):
                await self.select(event.data.get("source_id"), event.data["output"])
        elif event.name == "tally":
            source_id, value = event.data.get("source_id"), event.data.get("tally")
            if not isinstance(source_id, str) or value not in TALLY_VALUES:
                log.warning("tally event ignored: %s", event.data)
            elif tally_of(source_id, self.tally) != value:
                self.tally[source_id] = str(value)
                await self._show_states({source_id})
        elif event.name == "umd":
            source_id, text = event.data.get("source_id"), event.data.get("text")
            if not isinstance(source_id, str) or not isinstance(text, str):
                log.warning("umd event ignored: %s", event.data)
            elif self.umd.get(source_id) != text:
                self.umd[source_id] = text
                await self._show_states({source_id})
        else:
            log.debug("ignoring unknown event %s", event.name)

    # --- tally and UMD -----------------------------------------------------------

    def _take_states(self, items: object) -> set[str]:
        """Tally and UMD of every source from a "state" event; returns the
        sources whose tally or text changed. None (older Core): left as is."""
        if not isinstance(items, list):
            return set()
        tally: dict[str, str] = {}
        umd: dict[str, str] = {}
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get("source_id"), str):
                continue
            source_id = item["source_id"]
            if item.get("tally") in TALLY_VALUES:
                tally[source_id] = item["tally"]
            if isinstance(item.get("umd"), str):
                umd[source_id] = item["umd"]
        labels = {c.id: c.label for c in self.config.sources} if self.config else {}

        def shown(source_id: str, texts: dict[str, str]) -> str:
            return texts.get(source_id) or labels.get(source_id, "")

        changed = {
            c
            for c in self.tally.keys() | tally.keys() | self.umd.keys() | umd.keys()
            if tally_of(c, self.tally) != tally_of(c, tally) or shown(c, self.umd) != shown(c, umd)
        }
        self.tally, self.umd = tally, umd
        return changed

    async def _show_states(self, source_ids: set[str]) -> None:
        """Write osmiracam-player.conf, then push tally and UMD of these sources to
        the player. If the player does not answer (restarting), the conf file or the
        next check (status report) puts it right."""
        if not source_ids or self.config is None:
            return
        if self._pilot is not None:
            self._pilot.refresh_feedback()  # light bar at once
        ptz = self._settings.player
        text = player_conf.render(
            self.config,
            ptz,
            self.selected,
            self._settings.tag_srt_streamid,
            self.assignment,
            self.umd,
            self.tally,
        )
        _write_atomic(ptz.conf_path, text)
        for slot, source in enumerate(self._slot_sources(), start=1):
            if source is None or source.id not in source_ids:
                continue
            try:
                await self._player.set_tally(slot, tally_of(source.id, self.tally))
                await self._player.set_label(slot, umd_text(source, self.umd))
            except PlayerUnavailable as exc:
                log.debug("tally/UMD of %s not pushed yet: %s", source.id, exc)
                return
            log.info(
                "%s: tally %s, UMD %r",
                source.id,
                tally_of(source.id, self.tally),
                umd_text(source, self.umd),
            )

    async def _check_states(self, ptz_status: dict[str, Any]) -> None:
        """Put right what the player shows when it differs (it restarted, or a
        push was lost)."""
        sources = self._slot_sources()
        for entry in ptz_status.get("cameras", []):
            index = int(entry.get("cam", 0)) - 1
            source = sources[index] if 0 <= index < len(sources) else None
            if source is None:
                continue
            wanted_tally = tally_of(source.id, self.tally)
            wanted_label = umd_text(source, self.umd)
            try:
                if entry.get("tally") != wanted_tally:
                    await self._player.set_tally(index + 1, wanted_tally)
                if not _label_matches(str(entry.get("label", "")), wanted_label):
                    await self._player.set_label(index + 1, wanted_label)
            except PlayerUnavailable:
                return

    def _slot_sources(self) -> list[Source | None]:
        if self.config is None:
            return []
        return player_conf.slot_sources(self.config, self._settings.player.slots, self.assignment)

    # --- status report (heartbeat) ----------------------------------------------

    async def status(self) -> dict[str, Any]:
        """This instance's part of the node status (see docs/api.md)."""
        player: dict[str, Any] = {"running": self._supervisor.running, "shown_source": None}
        sources: list[dict[str, Any]] = []
        system: dict[str, Any] = {}
        ptz_status = None
        if self._supervisor.running:
            with contextlib.suppress(PlayerUnavailable):
                ptz_status = await self._player.status()
        if ptz_status is not None and self.config is not None:
            await self._check_states(ptz_status)
            slots = player_conf.slot_sources(
                self.config, self._settings.player.slots, self.assignment
            )
            for entry in ptz_status.get("cameras", []):
                index = int(entry.get("cam", 0)) - 1
                source = slots[index] if 0 <= index < len(slots) else None
                if source is None:
                    continue  # free input
                if entry.get("cam") == ptz_status.get("active"):
                    player["shown_source"] = source.id  # output 1
                sources.append(
                    {
                        "source_id": source.id,
                        **{
                            key: entry.get(key)
                            for key in (
                                "state",
                                "fps",
                                "mbps",
                                "width",
                                "height",
                                "connects",
                                "decode_errors",
                                "codec",  # "hevc", "h264" (empty before the first stream)
                                "decoder",  # FFmpeg decoder, e.g. "h264_v4l2m2m"
                                "last_error",
                                "srt",
                            )
                        },
                    }
                )
            ptz_system = ptz_status.get("system", {})
            system.update(
                {
                    **({"temp_c": ptz_system["temp_c"]} if "temp_c" in ptz_system else {}),
                    "mem_available_mb": ptz_system.get("mem_available_kb", 0) // 1024,
                    "cma_free_mb": ptz_system.get("cma_free_kb", 0) // 1024,
                    "cma_total_mb": ptz_system.get("cma_total_kb", 0) // 1024,
                }
            )
            # Each output: screen found or not, source shown (older player: no list).
            player["outputs"] = [
                {
                    "output": item.get("output"),
                    "connected": item.get("connected"),
                    "screen": item.get("screen"),
                    "selected_source": self.selected.get(item.get("output")),
                    "shown_source": _slot_source(slots, item.get("active")),
                }
                for item in ptz_status.get("outputs", [])
            ]
        player["sources"] = sources
        return {
            "config_version": self.config.version if self.config else None,
            "selected_source": self.selected.get(1),
            "player": player,
            "system": system,
            "control": self._pilot.status() if self._pilot is not None else None,
        }

    async def close(self) -> None:
        """Drop the switches still waiting for the player, then stop it."""
        for task in self._select_tasks.values():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        await self._supervisor.stop()


def _write_atomic(path: Path, text: str) -> None:
    """Write then rename: the player never reads a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text)
    os.replace(tmp, path)


def _slot_source(slots: list[Source | None], cam: object) -> str | None:
    """Source id in the player input `cam` (1 = cam1), None for a free input."""
    if not isinstance(cam, int) or not 1 <= cam <= len(slots):
        return None
    source = slots[cam - 1]
    return source.id if source else None


def _label_matches(shown: str, wanted: str) -> bool:
    """The player cuts texts longer than LABEL_MAX_BYTES (on a UTF-8 boundary)."""
    if shown == wanted:
        return True
    return len(wanted.encode()) > LABEL_MAX_BYTES and wanted.startswith(shown)
