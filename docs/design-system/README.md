# Osmira Graphite

The design system for the osmiracore web interface: a dark, sober control surface for remote broadcast production. Graphite is a neutral cool grey, never pure black, with one blue accent for actions and broadcast-standard tally colors for what is on air.

All interface copy is in **English**.

## Principles

1. **Glanceable under pressure.** An operator reads the screen in a second, often from a distance. On-air state, node health and errors are visible without opening anything.
2. **Color means something.** Grey is the default. Blue (`accent`) means "you can act". Red (`tally-program`) means "on air". Green (`tally-preview`, `success`) means "ready" or "running". Amber (`warning`) means "look at this soon". Nothing is colored for decoration.
3. **Nothing moves on its own.** No auto-scrolling, no reordering lists, no layout shift when values update. Values change in place; tabular figures keep them aligned.
4. **Dangerous actions are deliberate.** Anything that changes what goes to air (take, route a source, stop an instance) needs a confirmation or a hold, and is never placed next to a routine button.
5. **Dense but calm.** 13px body text, 1px borders, no shadows. Depth comes from lighter surfaces, not from effects.

## Color

Surfaces step up in lightness as they come forward: `bg-0` (canvas) → `bg-1` (content, sidebar) → `surface-1` (panels) → `surface-2` (hover, fields) → `surface-3` (menus). Never use pure black or shadows for depth.

Text uses `text-primary` for content, `text-secondary` for support, `text-muted` for small labels and timestamps. `text-disabled` is for disabled controls only, never for content someone must read.

The accent is for actions only: `accent` fill with `on-accent` text for the one primary button per view, `accent-text` for links. Use `info` (cyan) for information, never the accent, so an info badge is not mistaken for a button.

### Tally versus errors

`tally-program` and `danger` are both red. They are told apart by **form**:

- **ON AIR** is always a solid `tally-program` badge or a 2px `tally-program` border on an output. Uppercase label.
- **An error** is always a tinted badge (`danger-bg` + `danger-text`) with an icon, in sentence case. Never a solid red fill.

Preview follows the same rule with `tally-preview` (solid) versus `success` (tinted, for "Online" or "Running").

## Typography

Inter for everything, with tabular figures on (`font-feature-settings: "tnum"`), so metrics and bitrates stay aligned without a mono font. JetBrains Mono for timecodes, IDs, IP addresses, versions and log timestamps only.

Fonts are served next to the stylesheets (`fonts.css`, `fonts/*.woff2`: Inter 4.1, JetBrains Mono 2.304, SIL Open Font License), never from a CDN: the Core's web interface must work without Internet access.

Weights: 400 for text, 500 for names and labels, 600 for titles and metric values. No 700.

## Spacing and shape

A 4px base: `space-1` to `space-8`. Panels pad with `space-4`, sit `space-5` apart, and metric tiles use a `space-3` gap. Radius: `radius-sm` for badges, `radius-md` for controls, `radius-lg` for panels. Controls are `control-height` (36px) tall, `control-height-sm` inside tables.

## Content

- Sentence case for everything except tally labels (ON AIR, PREVIEW) and table headers.
- Buttons start with a verb: "Add instance", "Restart agent", "Take".
- Use the system vocabulary exactly: **Core**, **Node**, **Agent**, **Module**, **Instance**, **Adapter**, **Source**, **Output**. Never "station". "Camera operator position" may label an OsmiraCam instance, never a node.
- Errors say what happened, then what to do: "Instance mv-1 not started: the osmiraview adapter is missing on this node."
- Times are relative when recent ("2 s ago"), absolute in logs (`15:41:02`).

## Components

Plain CSS classes in `components.css`, prefixed `os-`, on top of `tokens.css` and `fonts.css`. They are framework-neutral so the Core's web interface can use them as they are or port them to its own components. Each component folder has a live preview and usage guidelines.

## In the Core

The Core serves copies of `tokens.css`, `components.css` and `fonts.css` from `core/src/osmiracore/web/static/` (with the font files in `static/fonts/`). This folder is the reference: change a file here, copy it there; a Core test fails while the two differ. The previews load the fonts from the Core's copy.
