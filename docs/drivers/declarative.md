# Writing a declarative camera driver

A declarative driver describes a camera's control protocol in JSON (ADR 0018).
Write it in the Core (**Drivers** page, or `POST /api/drivers`); the stations
receive it with the sources that use it. Start from the example
[`examples/panasonic_aw_http.json`](examples/panasonic_aw_http.json) ("Start
from an example" on the page).

Try a file on a real camera before saving it, from any computer with the
agent installed (no Core needed):

```
cd modules/osmiracam
uv run osmiracam-ptz --definition my_driver.json --host 192.168.105.51 -v move 0.3 0 --duration 1
uv run osmiracam-ptz --definition my_driver.json --host 192.168.105.51 -v zoom -0.5
uv run osmiracam-ptz --definition my_driver.json --host 192.168.105.51 drive   # with the gamepad
```

A long press does not store a preset unless `--allow-store` is given.

## Structure

```json
{
  "name": "my_camera",              // a-z, 0-9, _ ; fixed after creation
  "label": "My camera (HTTP)",      // shown in the menus
  "transport": {...},
  "values": {...},                  // value encodings, named by you
  "commands": {...},                // pan_tilt is required
  "response": {...}
}
```
(JSON has no comments: they are only here to explain.)

### `transport`
| Field | Default | Meaning |
|---|---|---|
| `type` | `http` | only `http` for now |
| `port` | `80` | used when the source has no port |
| `timeout_ms` | `1000` | answer timeout (50–30000) |
| `min_interval_ms` | `50` | minimum gap between two commands (0–5000); only the latest speed is sent |
| `auth` | `digest` | `none`, `basic` or `digest`, used when the source has a username |
| `keep_alive` | `false` | `false`: one connection per command (cameras that close each one) |

Address, port, username and password are those of the source (Sources page).

### `values`: how numbers become text
| Type | Fields | Example |
|---|---|---|
| `scale` | `min`, `center`, `max`, `format` | speed -1..1 → `min`..`max`, `center` = stop: `{"type": "scale", "min": 1, "center": 50, "max": 99, "format": "02d"}` gives `01`…`50`…`99` |
| `offset` | `first`, `count`, `offset`, `format` | preset number: `{"type": "offset", "first": 1, "count": 100, "offset": -1, "format": "02d"}` gives preset 1 = `00`, preset 100 = `99` |
| `bool` | `true`, `false` | `{"type": "bool", "true": "1", "false": "0"}` |

`format`: `d` (decimal), `02d` (2 digits, zero padded), `02X` / `02x`
(hexadecimal). The negative side of a scale uses `center - min`, the positive
side `max - center`.

### `commands`
Each command: `method` (`GET` default, or `POST`), `path` (starts with `/`),
`query` (parameters), optional `body` and `content_type` (POST). Texts may
contain placeholders `{variable:value}`; write `{{` and `}}` for literal braces.

| Command | Variables | Value type |
|---|---|---|
| `pan_tilt` (required) | `pan`, `tilt` | `scale` |
| `zoom`, `focus` | `speed` | `scale` |
| `preset_recall`, `preset_store` | `number` | `offset` |
| `autofocus` | `on` | `bool` |
| `stop` (optional) | — | — |

Without `stop`, the agent stops by sending speed 0 (the `center`) on pan/tilt,
zoom and focus. What the camera can do (shown in the Core) follows from the
commands present; the number of presets from the `offset` used.

Example: `"pan_tilt": {"path": "/cgi-bin/aw_ptz", "query": {"cmd": "#PTS{pan:speed}{tilt:speed}", "res": "1"}}`
sends `GET /cgi-bin/aw_ptz?cmd=%23PTS0199&res=1` for full left, full up.

### `response`
| Field | Default | Meaning |
|---|---|---|
| `ok_status` | `[200]` | HTTP codes that mean "sent"; 401 is always "authentication refused" |
| `error.match` | — | regular expression: an answer that matches is an error |
| `error.messages` | — | text per value of the first group of `match` |

Example (Panasonic): `{"match": "^[eE][rR](\\d)", "messages": {"2": "camera busy or in standby"}}`.

## What stays in the agent
Rate limit, stop first, stop when the gamepad is lost or the shown camera
changes, retries and error reporting are the same for every driver: a
definition cannot change them (`docs/pilotage.md`).

## For developers
The format is checked by `modules/osmiracam/src/osmiracam/control/drivers/definition.py`
(agent) and its exact copy `core/src/osmiracore/driver_format.py`
(Core). Change both together: a Core test fails if they differ.
