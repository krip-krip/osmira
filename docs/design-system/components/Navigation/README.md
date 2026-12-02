# Navigation

The main sidebar of the Core web interface.

- `os-nav` on `bg-1`, `sidebar-width` wide, with a 1px `border` on its right edge in the app shell.
- Items are links; the current page gets `aria-current="page"`, which applies `surface-2` and `text-primary`.
- **Operation pages, top**, in this order: Overview, Routing, Sources, Nodes, Tally and UMD, Drivers. "Nodes" is one page showing each node with the instances it runs (see NodeGroup); there is no separate Instances page.
- **Technical pages, bottom**, pushed down by `os-nav__spacer` and separated by a rule (`os-nav__group`): Metrics, Core setup, API. They are used for setup and diagnosis, not during a show.
- A Core connection status line may sit below the bottom group.
- On narrow screens the sidebar stacks above the content.
