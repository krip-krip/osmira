# osmira-drivers

The drivers of this Osmira release, described once (ADR 0024): name, label,
capabilities and options of each camera driver. No hardware code here: the
code of a driver lives in its module (`modules/osmiracam/.../control/drivers/`),
registered under the same name; a test of the module checks both lists match.

The Core and the modules depend on this package, so the Core knows every
driver of the release even when no agent is connected.

Adding a camera brand:
1. describe its driver in `src/osmira_drivers/camera.py`;
2. write its code in OsmiraCam (a class with the same `name`, `@register`).

Commands (workspace at the repository root): `uv run pytest`,
`uv run ruff check`, `uv run ruff format --check`, from this folder.
