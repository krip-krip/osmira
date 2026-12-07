# 0017 — Sources instead of cameras

- Status: Accepted
- Date: 2026-11-29

## Context
Until now the Core described **cameras**: every stream received by the
stations was a PTZ camera with a control block. Production also needs streams
that are not cameras (encoder, program return, graphics…), and later other
kinds of stream than SRT. Calling all of them "camera" mixes up two notions:
what the stations receive and what the gamepad drives.

## Decision
- A **source** is a stream received in the system. It replaces the camera
  everywhere: table `sources`, routes `/api/sources`, JSON field `source_id`,
  `sources` in the station config and in the SSE `state` event, status fields
  `selected_source` / `shown_source` / `sources`, link kinds `source_server` and
  `source_station`, web page **Sources**.
- **Type of stream**: `media.type`, only `"srt"` for now; other types will add
  values without changing the rest of the model.
- **How it arrives**: `media.via` (was `media.source`, ADR 0011): `"direct"`
  (from the sender itself, the default) or `"media_server"`. The stream as the
  media server sees it is `server_stream` in the read model.
- **A source may be a camera**: with a driver (`control.driver` other than
  `"none"`) it gets the control block and the `control` right applies. In the
  web form, a "Controllable (PTZ camera)" box shows the control fields.
- **Two names**: the **Id** (short, fixed at creation: `cam1`) and the
  **Label**, which is the UMD text by default; `POST /api/umd` may still force
  another text for a while (empty: back to the label).
- The vocabulary of control stays "camera": camera drivers, driven camera,
  `camera_error`. The gamepad action becomes `select_source` (the agent still
  reads `select_camera`). `ptzview` is not changed (its `cameras` setting and
  `/select/N` keep their names).
- Clarifies ADR 0009 (the matrix routes sources) and ADR 0011 (`via`).

## Update 2026-12-07: `path` and `stream_id`, no declared size

Asked during the simplification of the web interface:
- `media.via` becomes **`media.path`** (`"direct"` or `"media_server"`), and
  the former `media.path` (name of the stream on the media server) becomes
  **`media.stream_id`**: the value the instance reads as
  `streamid=read:<stream_id>`. Renamed everywhere (API, code, database, web
  page), as decided above: one word for one thing. Statistics and links keep
  `path` for the MediaMTX path itself (MediaMTX's own word).
- `media.width`, `media.height` and `media.fps` are **removed**: they were
  never used by the instances, only compared with the stream received. The
  received format stays shown. `media.codec` stays (it counts in the H.264
  limit, ADR 0020).
- An existing database is renamed by hand (`ALTER TABLE sources RENAME COLUMN`
  media_path → media_stream_id, then media_via → media_path); the old size
  columns are ignored.

## Rejected options
- **Rename in the web interface only**: two words for one thing between the
  UI, the API and the code.
- **Keep both entities (camera and other source)**: a camera is a source with
  a control block; two tables would duplicate media, rights and tally.
- **Migration of the existing database**: no data to keep yet (bench data,
  recreated by hand); Alembic comes when data must be kept (ADR 0008).

## Consequences
- An existing `osmiracore.db` must be recreated (the Core refuses to start with
  a clear message).
- Core and agent must be deployed together: an older agent and a newer Core
  do not understand each other (the agent still starts from a configuration
  saved by an older Core).
- In the agent's input layer, "source" still means an input device (gamepad);
  renaming it `device` is left for later.
