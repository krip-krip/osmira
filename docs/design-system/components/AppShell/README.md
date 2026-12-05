# AppShell

The frame of every page of the Core web interface: the sidebar (Navigation) on the left, the page on the right.

- `os-app`: a two-column grid, `sidebar-width` then the page; `bg-1` everywhere, one 1px `border` between the columns.
- `os-app__nav`: the sidebar column, sticky, full height. It holds `os-app__brand` ("OsmiraCore", `panel-title` style), the `os-nav` (see Navigation) and, at the bottom, an optional `os-app__status` line (Core version, connection).
- `os-app__main`: the page, padded `space-6` / `space-8`. It never scrolls sideways; wide tables scroll in their own box.
- `os-page-header` at the top of each page: `os-page-header__title` (`page-title` style, the page name as in the sidebar), an optional `os-page-header__desc` (one or two sentences, `text-secondary`), and `os-page-header__actions` on the right (at most one primary button).
- Below 900px the sidebar stacks above the page and its items wrap on one line; the bottom group follows the top items.
- No other chrome: no top bar, no breadcrumbs bar. A form page may show a back link (`os-btn--ghost`) above its title.
