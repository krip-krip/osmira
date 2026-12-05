# Button

Triggers an action; label starts with a verb.

- `os-btn--primary`: the single main action of a view. Never more than one per screen area.
- `os-btn--secondary`: default for every other action.
- `os-btn--ghost`: low-emphasis actions and navigation inside panels.
- `os-btn--danger`: destructive or on-air actions (stop, delete, cut). Always behind a confirmation. Never placed directly next to a primary button.
- `os-btn--sm`: compact size inside table rows.

Use a real `<button type="button">` for an action; an `<a class="os-btn …">` only when the button goes to another page ("Add node"). Prefer keeping buttons enabled and explaining on use rather than disabling them.
