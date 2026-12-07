"""One OsmiraCam instance: keeps osmiracam-player running with the latest
configuration and shows on each output the source chosen in the Core's
matrix (ADR 0009). The agent talks to the Core; the adapter (adapter.py)
hands this class the configuration and the events.

- A new configuration rewrites osmiracam-player.conf and, when needed,
  restarts the player, which then starts each output on its selected source;
  otherwise only the inputs that changed are updated live.
- Decoding window (ADR 0022, window.py): the instance may show any number of
  sources; the player decodes the shown source of each output and, for the
  output the gamepad follows, its previous and next sources. Switching inside
  the window is instant, then the window moves (only the input that leaves it
  changes). A jump outside it keeps the picture until the new source is
  decoded, then cuts (or NO SIGNAL after jump_timeout_s). Other outputs are
  meant for a fixed source: their input is simply pointed at the new one.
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

from osmiracam import player_conf, window
from osmiracam.config import InstanceConfig, SelectionStore, SlotsStore, Source
from osmiracam.control.actions import SelectSource
from osmiracam.pilot import Pilot
from osmiracam.player_client import PlayerClient, PlayerUnavailable
from osmiracam.player_conf import TALLY_VALUES, tally_of, umd_text
from osmiracam.settings import MAX_OUTPUTS, OsmiraCamSettings

log = logging.getLogger(__name__)

SELECT_RETRY_INTERVAL_S = 0.5
# An error the player still shows from an input's previous source is taken as
# the new source's own after this long (same message, e.g. both unreachable).
STALE_ERROR_S = 0.5
READY_POLL_S = 0.05  # how often a jump asks the player whether the new source is decoded
WATCH_POLL_S = 0.1  # how often the inputs just repointed are checked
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
        # Watches the inputs just pointed at new sources (status sent when ready).
        self._watch_task: asyncio.Task[None] | None = None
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
        # Codec of each source as the player last reported it (ADR 0022: one H.264).
        self._codecs: dict[str, str] = {}
        # Per input pointed at a new source: its connection count and error
        # before the change. Until the player connects again, what it reports
        # for that input (state, error, codec) is about the previous source.
        self._repointed: dict[int, tuple[int, str]] = {}
        self._pilot = pilot
        if pilot is not None:
            pilot.on_switch = self.gamepad_switch
            pilot.tally_of = lambda source_id: tally_of(source_id, self.tally)

    # --- start and configuration ----------------------------------------------

    async def apply(self, data: dict[str, Any]) -> None:
        """A configuration from the Core (or the local copy)."""
        config = InstanceConfig.from_json(data)
        ptz = self._settings.player
        tag = self._settings.tag_srt_streamid
        old_config, old_assignment = self.config, self.assignment
        targets = {
            o: self._target(config, o) for o in range(1, player_conf.output_count(config) + 1)
        }
        assignment = self._window_for(config, targets, old_assignment)
        text = player_conf.render(config, ptz, self.selected, tag, assignment, self.umd, self.tally)
        _write_atomic(ptz.conf_path, text)  # for the next start of the player
        self.config, self.assignment = config, assignment
        self._slots_store.save(assignment)
        if self._pilot is not None:
            await self._pilot.apply(config)
            await self._pilot.follow(self.shown_source(self._pilot.output))

        if not self._supervisor.running:
            self._supervisor.start()
            self._started_on(config, assignment)
            return
        if old_config is None or player_conf.restart_settings(
            old_config, ptz, old_assignment
        ) != player_conf.restart_settings(config, ptz, assignment):
            log.info("player settings changed: restarting it")
            await self._supervisor.restart()
            self._started_on(config, assignment)
            return
        # Only the inputs that changed, without disturbing the picture on screen.
        try:
            await self._push_inputs(old_config, old_assignment, config, assignment)
        except PlayerUnavailable as exc:
            log.warning("cannot update the player inputs live (%s): restarting it", exc)
            await self._supervisor.restart()
            return
        # A shown source may have left: show the sources chosen by the Core again.
        for output in range(1, player_conf.output_count(config) + 1):
            await self.select(self.selected.get(output), output)

    # --- selection --------------------------------------------------------------

    async def select(self, source_id: str | None, output: int = 1) -> None:
        """Show on `output` the source chosen by the Core or the gamepad (None:
        first viewable source). The latest choice of an output wins."""
        if source_id != self.selected.get(output):
            self.selected[output] = source_id
            self._selection_store.save(self.selected)
        if self.config is None:
            return  # applied as start_camera once a configuration arrives
        previous = self._select_tasks.get(output)
        if previous is not None:
            previous.cancel()
        self._select_tasks[output] = asyncio.create_task(
            self._switch(output), name=f"player-select-{output}"
        )

    async def _switch(self, output: int) -> None:
        """Bring the chosen source of `output` on screen (ADR 0022)."""
        config = self.config
        assert config is not None
        target = self._target(config, output)
        if target is None:
            await self._push_select(1, output)
            return
        slot = self._slot_of(target)
        jump_now = False
        if slot is None:
            if output == self._gamepad_output(config) and not self._second_h264(target):
                slot = await self._load(output, target)  # outside the window
            else:
                # A fixed source (multiviewer, program), or an H.264 source
                # while another H.264 one is decoded: never two at once (ADR
                # 0020). Point the input at it at once, NO SIGNAL until decoded.
                jump_now = output == self._gamepad_output(config)
                if jump_now:
                    log.info(
                        "output %d: '%s' is H.264 like a decoded source: no preload", output, target
                    )
                await self._move_window({output: target})
                slot = self._slot_of(target)
        if slot is None:
            log.warning("source '%s' does not fit in the player inputs", target)
            return
        if output == self._gamepad_output(config) and not jump_now:
            await self._wait_decoded(slot, target)
        if await self._push_select(slot, output):
            await self._move_window()

    async def _load(self, output: int, target: str) -> int | None:
        """Load a source outside the window into an input that no output shows,
        the picture on screen stays meanwhile."""
        config = self.config
        assert config is not None and self.assignment is not None
        shown = {**self._shown_ids(), output: target}
        final = window.wanted(
            config, shown, self._gamepad_output(config), self._window_size(), self._codec_map()
        )
        # Never an input on screen, even before the first switch (start_camera).
        keep = set(self.shown_slots.values()) | {
            slot for sid in self._shown_ids().values() if sid and (slot := self._slot_of(sid))
        }
        slot = window.load_slot(self.assignment, self._used(config), keep, final)
        assignment = list(self.assignment)
        assignment[slot - 1] = target
        try:
            await self._set_assignment(assignment)
        except PlayerUnavailable as exc:
            log.warning("cannot load '%s' into input %d: %s", target, slot, exc)
            return None
        log.info("output %d: loading '%s' into input %d (outside the window)", output, target, slot)
        return slot

    async def _wait_decoded(self, slot: int, source_id: str) -> None:
        """Until the player decodes `source_id` on input `slot`: at once inside
        the window, about one key frame interval after a load. Gives up when
        the input fails or after jump_timeout_s: the switch then goes on."""
        loop = asyncio.get_running_loop()
        start = loop.time()
        deadline = start + self._settings.player.jump_timeout_s
        url = self._input_url(slot)
        while loop.time() < deadline:
            try:
                status = await self._player.status()
            except PlayerUnavailable:
                status = {}
            entry = next((e for e in status.get("cameras", []) if e.get("cam") == slot), None)
            if entry is not None and entry.get("url", url) == url:
                streaming = entry.get("state") == "streaming" and entry.get("signal", True)
                if streaming and self._fresh(slot, entry):
                    return
                if self._failed(slot, entry, loop.time() - start):
                    log.info(
                        "'%s' unavailable (%s): switching anyway", source_id, entry["last_error"]
                    )
                    return
            await asyncio.sleep(READY_POLL_S)
        log.info(
            "'%s' not decoded after %.0f s: switching anyway",
            source_id,
            self._settings.player.jump_timeout_s,
        )

    async def _push_select(self, slot: int, output: int) -> bool:
        """Switch the player, retrying while it is (re)starting. True once done."""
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
                    return False
                await asyncio.sleep(SELECT_RETRY_INTERVAL_S)
            else:
                self.shown_slots[output] = slot
                if self._pilot is not None and output == self._pilot.output:
                    await self._pilot.follow(self._slot_source_id(slot))
                # The status goes at once, so that the Core's matrix sees the
                # switch acknowledged (orange -> blue) without waiting.
                self._context.report_now()
                log.info(
                    "output %d: showing input %d (%s)",
                    output,
                    slot,
                    self.selected.get(output) or "first viewable source",
                )
                return True

    async def _move_window(self, targets: dict[int, str] | None = None) -> None:
        """Point the inputs at the window around what the outputs show (plus
        `targets`, sources about to be shown); the shown inputs never change."""
        config = self.config
        if config is None:
            return
        shown = {**self._shown_ids(), **(targets or {})}
        assignment = self._window_for(config, shown, self.assignment)
        if assignment != self.assignment:
            try:
                await self._set_assignment(assignment)
            except PlayerUnavailable as exc:
                log.warning("decoding window not moved: %s", exc)

    async def _set_assignment(self, assignment: list[str | None]) -> None:
        """New sources per input: the inputs that changed reconnect, the conf
        file and the saved copy follow."""
        config = self.config
        assert config is not None
        old = self.assignment
        self.assignment = assignment
        self._slots_store.save(assignment)
        ptz = self._settings.player
        text = player_conf.render(
            config,
            ptz,
            self.selected,
            self._settings.tag_srt_streamid,
            assignment,
            self.umd,
            self.tally,
        )
        _write_atomic(ptz.conf_path, text)
        await self._push_inputs(config, old, config, assignment)
        changed = {c for c in assignment if c is not None and c not in (old or [])}
        await self._show_states(changed)

    async def _push_inputs(
        self,
        old_config: InstanceConfig,
        old_assignment: list[str | None] | None,
        config: InstanceConfig,
        assignment: list[str | None],
    ) -> None:
        """Send the player the inputs that changed (URL, latency, label)."""
        slots, tag = self._settings.player.slots, self._settings.tag_srt_streamid
        before = player_conf.slot_inputs(old_config, slots, old_assignment, tag, self.umd)
        after = player_conf.slot_inputs(config, slots, assignment, tag, self.umd)
        changed = [
            slot
            for slot, (old, new) in enumerate(zip(before, after, strict=True), start=1)
            if (new[0], new[2]) != (old[0], old[2])
        ]
        if changed:
            await self._mark_repointed(changed)
            self._watch(changed)
        for slot, (old, new) in enumerate(zip(before, after, strict=True), start=1):
            if slot in changed:
                await self._player.set_input(slot, new[0], new[2])
                log.info("input %d: %s (%d ms)", slot, new[0] or "disabled", new[2])
            if new[1] != old[1]:
                await self._player.set_label(slot, new[1])

    # --- decoding window helpers -------------------------------------------------

    async def _mark_repointed(self, slots: list[int]) -> None:
        """Note the connection count and error of inputs about to change source."""
        try:
            status = await self._player.status()
        except PlayerUnavailable:
            status = {}
        entries = {e.get("cam"): e for e in status.get("cameras", [])}
        for slot in slots:
            entry = entries.get(slot, {})
            self._repointed[slot] = (
                int(entry.get("connects", 0) or 0),
                str(entry.get("last_error") or ""),
            )

    def _watch(self, slots: list[int]) -> None:
        """Send the status as soon as the repointed inputs decode (or fail),
        not at the next heartbeat: the Core shows them at once."""
        if self._watch_task is not None and not self._watch_task.done():
            self._watch_task.cancel()
        pending = set(self._repointed) | set(slots)
        self._watch_task = asyncio.create_task(
            self._report_when_ready(pending), name="player-inputs-watch"
        )

    async def _report_when_ready(self, slots: set[int]) -> None:
        loop = asyncio.get_running_loop()
        start = loop.time()
        deadline = start + self._settings.player.jump_timeout_s
        pending = set(slots)
        while pending and loop.time() < deadline:
            await asyncio.sleep(WATCH_POLL_S)
            try:
                status = await self._player.status()
            except PlayerUnavailable:
                continue
            entries = {e.get("cam"): e for e in status.get("cameras", [])}
            settled = set()
            for slot in pending:
                entry = entries.get(slot)
                if entry is None or entry.get("url") == "":
                    settled.add(slot)  # disabled input: nothing to wait for
                    continue
                streaming = entry.get("state") == "streaming" and entry.get("signal", True)
                if (streaming and self._fresh(slot, entry)) or self._failed(
                    slot, entry, loop.time() - start
                ):
                    settled.add(slot)
            if settled:
                pending -= settled
                self._context.report_now()

    def _fresh(self, slot: int, entry: dict[str, Any]) -> bool:
        """The player connected input `slot` since it changed source: what it
        reports is about the new source."""
        before = self._repointed.get(slot)
        if before is None:
            return True
        # Fewer connections than before: the player started again since.
        if int(entry.get("connects", 0) or 0) != before[0]:
            del self._repointed[slot]
            return True
        return False

    def _failed(self, slot: int, entry: dict[str, Any], waited_s: float) -> bool:
        """The input could not connect to its new source. An error left by the
        previous source does not count, unless it lasts (same message again)."""
        error = str(entry.get("last_error") or "")
        if entry.get("state") not in ("waiting", "disabled") or not error:
            return False
        before = self._repointed.get(slot)
        return before is None or error != before[1] or waited_s >= STALE_ERROR_S

    def _started_on(self, config: InstanceConfig, assignment: list[str | None]) -> None:
        """A (re)started player shows start_camera on each output: the inputs
        on screen, which a jump must not take."""
        slots = self._settings.player.slots
        self._repointed.clear()  # connection counts start again
        self.shown_slots = {
            o: player_conf.display_slot(config, slots, self.selected.get(o), assignment)
            for o in range(1, player_conf.output_count(config) + 1)
        }

    def _second_h264(self, source_id: str) -> bool:
        """`source_id` is H.264 and another H.264 source is decoded now."""
        codecs = self._codec_map()
        if codecs.get(source_id) != window.H264:
            return False
        return any(
            c and c != source_id and codecs.get(c) == window.H264 for c in self.assignment or []
        )

    def _gamepad_output(self, config: InstanceConfig) -> int:
        return self._pilot.output if self._pilot is not None else config.input_output

    def _window_size(self) -> int:
        return self._settings.player.window

    def _used(self, config: InstanceConfig) -> int:
        return window.capacity(
            self._settings.player.slots, self._window_size(), player_conf.output_count(config)
        )

    def _codec_map(self) -> dict[str, str]:
        """Declared codecs, completed by what the player saw."""
        declared = {c.id: c.codec for c in self.config.sources if c.codec} if self.config else {}
        return {**declared, **self._codecs}

    def _window_for(
        self,
        config: InstanceConfig,
        shown: dict[int, str | None],
        previous: list[str | None] | None,
    ) -> list[str | None]:
        wanted = window.wanted(
            config, shown, self._gamepad_output(config), self._window_size(), self._codec_map()
        )
        return window.assign(
            wanted,
            previous,
            self._settings.player.slots,
            self._used(config),
            window.viewable(config),
        )

    def _target(self, config: InstanceConfig, output: int) -> str | None:
        """Source to show on `output`: the chosen one if viewable, else the first viewable."""
        order = window.viewable(config)
        chosen = self.selected.get(output)
        if chosen in order:
            return chosen
        return order[0] if order else None

    def _shown_ids(self) -> dict[int, str | None]:
        """Source on screen per output (the chosen one before the first switch)."""
        if self.config is None:
            return {}
        return {
            o: self.shown_source(o) for o in range(1, player_conf.output_count(self.config) + 1)
        }

    def _slot_of(self, source_id: str) -> int | None:
        assignment = self.assignment or []
        return assignment.index(source_id) + 1 if source_id in assignment else None

    def _input_url(self, slot: int) -> str:
        assert self.config is not None
        inputs = player_conf.slot_inputs(
            self.config,
            self._settings.player.slots,
            self.assignment,
            self._settings.tag_srt_streamid,
            self.umd,
        )
        return inputs[slot - 1][0]

    def shown_source(self, output: int) -> str | None:
        """Source shown on an output: the input last switched to, else the
        Core's choice, or the first viewable one."""
        if self.config is None:
            return None
        if output in self.shown_slots:
            return self._slot_source_id(self.shown_slots[output])
        target = self._target(self.config, output)
        return target if target in (self.assignment or []) else None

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
        viewable = window.viewable(self.config)  # the window follows (ADR 0022)
        if not viewable:
            return
        # The latest choice, not the picture on screen: two fast presses go two steps.
        current = self._target(self.config, output)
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
                if entry.get("codec") and self._fresh(index + 1, entry):
                    self._codecs[source.id] = str(entry["codec"])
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
        tasks = [*self._select_tasks.values()]
        if self._watch_task is not None:
            tasks.append(self._watch_task)
        for task in tasks:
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
