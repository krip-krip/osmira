"""The node's own id (ADR 0023): drawn at the first start, kept in the state
folder, never written in agent.toml. Same format as the ids of the Core:
"node-" and 6 characters without look-alikes."""

import secrets
from pathlib import Path

ALPHABET = "23456789abcdefghjkmnpqrstuvwxyz"
FILE = "node_id"


def new_node_id() -> str:
    return "node-" + "".join(secrets.choice(ALPHABET) for _ in range(6))


def node_id(state_dir: Path) -> str:
    """The id kept in state_dir/node_id, drawn and saved the first time.
    Deleting the file (or the state folder) makes the machine a new node."""
    path = state_dir / FILE
    try:
        kept = path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        kept = ""
    if kept:
        return kept
    state_dir.mkdir(parents=True, exist_ok=True)
    drawn = new_node_id()
    temp = path.with_suffix(".tmp")
    temp.write_text(drawn + "\n", encoding="utf-8")
    temp.replace(path)  # never a half-written id
    return drawn
