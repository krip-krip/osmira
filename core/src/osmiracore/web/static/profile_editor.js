// Profile editor: click a control on the drawing to reach its row; show the
// settings of the chosen function only; highlight the assigned controls.
(() => {
  const editor = document.querySelector(".profile-editor");
  if (!editor) return;
  const rows = new Map([...editor.querySelectorAll("tr[data-code]")].map((r) => [r.dataset.code, r]));
  const shapes = [...editor.querySelectorAll(".gamepad .ctl[data-code]")];

  function refresh(row) {
    const action = row.querySelector("select.action").value;
    for (const block of row.querySelectorAll("[data-show]")) {
      block.hidden = !block.dataset.show.split(" ").includes(action);
    }
    for (const shape of shapes) {
      if (shape.dataset.code === row.dataset.code) shape.classList.toggle("assigned", action !== "");
    }
  }

  function select(code) {
    for (const [c, row] of rows) row.classList.toggle("os-padmap__row--selected", c === code);
    for (const shape of shapes) shape.classList.toggle("selected", shape.dataset.code === code);
  }

  for (const row of rows.values()) {
    refresh(row);
    row.querySelector("select.action").addEventListener("change", () => refresh(row));
    row.addEventListener("focusin", () => select(row.dataset.code));
  }
  for (const shape of shapes) {
    shape.addEventListener("click", () => {
      const row = rows.get(shape.dataset.code);
      if (!row) return;
      select(shape.dataset.code);
      row.scrollIntoView({ block: "center", behavior: "smooth" });
      row.querySelector("select.action").focus({ preventScroll: true });
    });
  }
})();
