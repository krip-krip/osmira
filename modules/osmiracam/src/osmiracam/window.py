"""Decoding window (ADR 0022): which sources the player decodes.

An instance may show many sources, the player only has a few inputs. The
output the gamepad follows decodes its shown source and its neighbours in
position order (previous / next, wrapping around): switching to them is
instant. Every other output decodes its shown source only. At most one
H.264 source among them (ADR 0020). The decoded sources are exactly the
window: nothing else is preloaded.

Pure functions, no player access: instance.py applies the result.
"""

from collections.abc import Mapping, Sequence

from osmiracam.config import InstanceConfig, Source

H264 = "h264"
Assignment = list[str | None]  # source id per player input (index 0 = cam1), None = free


def viewable(config: InstanceConfig) -> list[str]:
    """Sources the instance may show, in position order."""
    return [c.id for c in config.sources if c.view]


def neighbours(order: Sequence[str], source_id: str, count: int) -> list[str]:
    """Up to `count` sources around `source_id`, closest first: next, previous,
    then the ones after and before those (wrapping around)."""
    if source_id not in order or count <= 0:
        return []
    index = order.index(source_id)
    found: list[str] = []
    for step in range(1, len(order)):
        for candidate in (order[(index + step) % len(order)], order[(index - step) % len(order)]):
            if candidate != source_id and candidate not in found:
                found.append(candidate)
            if len(found) == count:
                return found
    return found


def capacity(slots: int, window: int, outputs: int) -> int:
    """Inputs used: the window of the gamepad's output plus one per other
    output; the rest stays free (an instance with one output leaves its 4th
    input unused on a Pi 4)."""
    return min(slots, window + max(0, outputs - 1))


def wanted(
    config: InstanceConfig,
    shown: Mapping[int, str | None],
    gamepad_output: int,
    window: int,
    codec_of: Mapping[str, str] | None = None,
) -> list[str]:
    """Sources to decode, most needed first: the shown source of each output,
    then the neighbours of the gamepad's output. A second H.264 neighbour is
    left out (a shown source always stays)."""
    order = viewable(config)
    codecs = codec_of or {}
    result: list[str] = []
    for output in sorted(shown, key=lambda o: (o != gamepad_output, o)):
        source_id = shown[output]
        if source_id in order and source_id not in result:
            result.append(source_id)
    centre = shown.get(gamepad_output)
    h264 = sum(1 for c in result if codecs.get(c) == H264)
    for source_id in neighbours(order, centre, max(0, window - 1)) if centre else []:
        if source_id in result:
            continue
        if codecs.get(source_id) == H264:
            if h264 >= 1:
                continue  # never two H.264 among the decoders: not preloaded
            h264 += 1
        result.append(source_id)
    return result


def assign(
    wanted_ids: Sequence[str],
    previous: Assignment | None,
    slots: int,
    used: int,
    order: Sequence[str] = (),
) -> Assignment:
    """Sources keep their input; the others take the free inputs among the
    first `used` ones, in position order (`order`); inputs beyond `used` stay
    free. Sources that do not fit are left out (least needed last in
    `wanted_ids`)."""
    kept: Assignment = [c if c in wanted_ids else None for c in (previous or [])[:used]]
    kept += [None] * (used - len(kept))
    newcomers = [c for c in wanted_ids if c not in kept][: kept.count(None)]
    rank = {c: i for i, c in enumerate(order)}
    for source_id in sorted(newcomers, key=lambda c: rank.get(c, len(rank))):
        kept[kept.index(None)] = source_id
    return kept + [None] * (slots - used)


def load_slot(
    assignment: Assignment, used: int, keep: set[int], target_window: Sequence[str]
) -> int:
    """Input where a source outside the window is loaded while the outputs keep
    their picture: never a shown input (`keep`, 1-based); first one whose
    source will leave the window, else a free one, else any other."""
    candidates = [i for i in range(1, used + 1) if i not in keep]
    for index in candidates:
        if assignment[index - 1] is not None and assignment[index - 1] not in target_window:
            return index
    for index in candidates:
        if assignment[index - 1] is None:
            return index
    return candidates[0] if candidates else 1


def by_id(config: InstanceConfig) -> dict[str, Source]:
    return {c.id: c for c in config.sources}
