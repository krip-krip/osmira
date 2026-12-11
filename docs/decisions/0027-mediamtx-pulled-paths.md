# 0027 — Sources pulled by MediaMTX, added through its API and kept by the agent

- Status: Accepted
- Date: 2026-12-11

## Context
A source reached through a media server (`media.path = "media_server"`,
ADR 0011, 0017) reads a MediaMTX path that someone wrote by hand in
`mediamtx.yml` on the MediaMTX machine. Adding or removing a pulled source
(MediaMTX connects to the sender, e.g. `srt://camera:2020`) means going to
that machine. The user wants to do it from Osmira.

The module `mediamtx` only reads today (ADR 0010, update of ADR 0019 step
5b). Bench tests on MediaMTX v1.21.4
([measurements](../mesures/2026-12-11-mediamtx-api-paths.md)) showed:

- `POST /v3/config/paths/add/<name>` adds a pulled path live, without
  disturbing the other paths; `patch`, `replace` and `delete` work the same.
- These changes live **in memory only**: `mediamtx.yml` is not written, and
  the path is **gone after a restart** of MediaMTX.
- **Any edit of `mediamtx.yml`** (hot reload, the process keeps running and
  `/v3/info` `started` does not change) **also erases every path added
  through the API**, even an edit that only restores the file.
- `add` on a name defined in the file is refused (HTTP 400); `patch` on it
  is accepted and applied live, without warning.
- The API cannot start, stop, restart or reload the MediaMTX process.

## Decision
1. **A source can be pulled by its media server.** For a source with
   `media.path = "media_server"`, a new field **`media.pull_url`**: the URL
   MediaMTX pulls from (`srt://`, `rtsp://`, `rtsps://`, `rtmp://`,
   `rtmps://`, `udp://`). Empty (the default): the path comes from the
   MediaMTX configuration, as today. The MediaMTX path is the source's
   `stream_id`. A pulled path is always pulled (`sourceOnDemand: no`): the
   instances decode their sources all the time (ADR 0002, 0022).
   Such a source is a **pulled source** (glossary): a source whose path
   Osmira adds and keeps. Paths of `mediamtx.yml` may pull a sender too
   (`source: srt://…`): a source reading them is not a pulled source.
2. **Two origins, always shown.** Every path of a media server is either
   - **Osmira** (pulled by Osmira): a source with a `pull_url` asks for it;
     the agent adds it, and adds it again whenever it is missing;
   - **MediaMTX configuration**: anything else, Osmira never changes it.
     This is mostly `mediamtx.yml`; a path added through the API by
     someone else shows here too, until the next reload removes it.

   The web interface shows the origin of each path (Sources page and
   exposed media) and, for an Osmira path, its state (below): who keeps
   the path, never "pulled or not".
3. **One page per media server.** The page of a `mediamtx` instance
   (`/media-servers/{id}`) holds its settings **and** its exposed media
   (paths, origin, state); the separate page `/media-servers/{id}/media`
   goes away (it redirects to the section). Links from the Sources page
   and the source form lead there.
   - **Only the exposed media section reloads itself, every 5 s** (the
     status period: faster shows nothing new); the settings form never
     does (typing, password, open "?" kept). It shows "Updated HH:MM:SS"
     and a clear state when the report is old (node offline, MediaMTX
     unreachable). Read directly, the section shows the Core's last poll:
     it never calls MediaMTX itself. Rows stay sorted by path name, so a
     change of state does not move them under the pointer.
   - **Two actions, two names**: on each path without a source, **Create
     source** (a source reading this existing path, as today); above the
     list, **Create pulled source** (a new path pulled from a URL). Both
     open the usual source form with the media server filled in, the same
     form as from the Sources page.
4. **The Core holds the list, the agent applies it** ("the Core commands,
   the node executes"). The node configuration of a `mediamtx` instance gets
   `pulled_paths`: `[{"path": "cam6", "url": "srt://…"}]`, computed from the
   sources that use this server. The agent keeps it with the rest of its
   saved configuration: after a MediaMTX restart or a file edit, the paths
   come back even when the Core is unreachable.
5. **Reconciliation by the agent** (module `mediamtx`), at each status
   (every 5 s) and when the configuration changes. It reads
   `/v3/config/paths/list` and compares only what it sets (`source`,
   `sourceOnDemand`) with the wanted list and with what **it last applied**
   (kept in the instance folder, so it survives an agent restart):
   - wanted, missing → `add` (state `added`, or `readded` with a counter and
     the time when it had been applied before);
   - present and equal to the wanted → nothing (`ok`);
   - present, equal to what it last applied but not to the wanted (the URL
     changed in the Core) → `replace`;
   - present and different from both (written in `mediamtx.yml`, or changed
     by hand) → **untouched**, state `conflict`;
   - applied before, no longer wanted → `delete` if it is still what it
     applied, otherwise left alone and forgotten.

   The agent **never changes a path it did not add** (never a `patch`).
6. **The Core refuses** a `pull_url` whose `stream_id` is a path of the
   MediaMTX configuration on that server (seen in its last status), and two
   sources asking the same path of the same server with different URLs.
7. **Status**: per Osmira path, its state (`ok`, `added`, `readded`,
   `conflict`, `error` with the MediaMTX message), the readd counter and the
   time of the last readd; plus the **names** of the configured paths, so the
   Core knows the origin of each one. Not the URLs: the Core has them.
8. **The URL is readable.** `pull_url` may hold `passphrase=`: SRT
   passphrases are not treated as secrets in Osmira, they show in clear in
   the API and the web interface, like the other SRT URLs (decided during
   step 2, instead of "write only like `api_password`").
9. **Only through an agent.** A pulled source needs a media server read
   through the agent of its machine (ADR 0019 step 5b); a server read
   directly by the Core refuses `pull_url`.
10. **Removing a pulled path is confirmed.** Deleting a pulled source, or
   emptying its `pull_url`, removes the path from MediaMTX and cuts every
   instance reading it: the web interface asks first and names those
   instances and the outputs showing it. The API does it without asking
   (it is for programs).
11. **The MediaMTX process stays out of Osmira** for now: the agent does not
   start, stop or restart it. Making MediaMTX a service (Windows, systemd) is
   worth doing, as a **separate, optional** installation with its own ADR,
   not part of the agent's installation.

## Rejected options
- **Write the Osmira paths in `mediamtx.yml`**: they would survive restarts
  and reloads, but the agent and a person would write the same file
  (comments lost, edits crossing, a broken file stops MediaMTX at its next
  start); the agent would need write access to the MediaMTX folder.
- **A name prefix for the Osmira paths** (`osm-…`): visible in MediaMTX
  itself, but forces names on the readers' `streamid` and is not needed:
  the Core's list says which paths are Osmira's.
- **Read `mediamtx.yml` to tell its paths exactly**: one more setting (where
  the file is), a file that may hold credentials; the names in
  `/v3/config/paths/list` that Osmira did not ask for are enough.
- **Reconciliation by the Core for servers read directly**: a second
  implementation in the Core, and nothing would come back while the Core is
  unreachable (it may be on a VPS). May come later if a server without
  agent needs it.
- **Pulled paths as a list in the media server's settings**, separate from
  the sources: two places to describe one stream; a pulled path is read by
  instances through a source anyway.
- **`sourceOnDemand`**: a jump to a source not yet pulled would wait for the
  pull to start, against priority 2 (instant switch).
- **Start, stop and restart MediaMTX from the agent**: not needed for pulled
  sources (the API changes paths live; a crash is handled by a service
  manager). Stopping it from the Core would cut the video of every position
  at once (a restart cost ~20 s of picture on the bench), with no strong
  authentication yet. It would need rights on another service (the agent
  runs as `NETWORK SERVICE` on Windows, ADR 0025). Can be reconsidered in
  the MediaMTX service ADR, then a confirmed **Restart** at most.

## Update — 2026-12-11 (step 2, the Core)
- A server with pulled sources cannot be switched to direct reading (`409`):
  only its agent keeps the paths.
- `GET /api/instances/{id}/mediamtx/paths` gives the origin of each path
  (`osmira` | `mediamtx`) and `pulled`: each pulled path with its URL, its
  sources and its state, `pending` until the agent reports it (or an agent
  whose module predates 0.2).
- Until the web form gets its field (step 3), saving a pulled source with
  the form keeps its `pull_url`.
- Moving a media server to another node: the new agent adds the paths; the
  old one leaves them in its MediaMTX (removed at its next restart).

## Consequences
- The module `mediamtx` is no longer read only: it writes, but only paths
  of its own list. Update of ADR 0010; its README and `architecture.md` change
  with the code.
- After a MediaMTX restart or an edit of `mediamtx.yml`, an Osmira path is
  missing for up to 5 s (one status), then the pull starts again and the
  sender must accept the new connection (some cameras keep the old one
  until it times out: ~15–20 s seen after a restart). Whether a hot reload
  disturbs the paths it does not change was **not measured** (cameras off
  during the test).
- An edit of `mediamtx.yml` may now create a conflict (same name as an
  Osmira path): shown on the source, never solved by the agent.
- Implementation in small PRs: (1) module `mediamtx`: reconciliation with a
  fake MediaMTX, tests on Linux and Windows; (2) Core: `media.pull_url`,
  checks, `pulled_paths` in the node configuration, states from the status;
  (3) web interface: field in the source form, origin and state on the
  Sources page, media server settings and exposed media on one page
  (section reloaded every 5 s, Create source / Create pulled source,
  confirmation before removing a pulled path; design system). Then a bench
  run.
