# Breadcrumb

Where a page sits, above its title: `Nodes / Instances`, then the title is the record's label ("Cadreur 1").

- `<ol class="os-crumbs"><li><a href="/nodes">Nodes</a></li><li>Instances</li></ol>`; the `/` separators come from the CSS.
- A crumb is a link only when that page exists ("Instances" has no page of its own: plain text).
- The record itself is not repeated in the breadcrumb: it is the `h1` just below.
