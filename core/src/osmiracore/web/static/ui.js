// Small behaviours of the design system (docs/design-system/), no library.
// Event delegation: also works in parts of the page htmx reloads.
(function () {
  "use strict";

  function popoverOf(button) {
    return document.getElementById(button.getAttribute("aria-controls"));
  }

  function close(button) {
    var popover = popoverOf(button);
    if (popover) popover.hidden = true;
    button.setAttribute("aria-expanded", "false");
  }

  function closeAll(except) {
    document.querySelectorAll('.os-info[aria-expanded="true"]').forEach(function (button) {
      if (button !== except) close(button);
    });
  }

  // "?" next to a label: opens or closes its help (os-popover).
  document.addEventListener("click", function (event) {
    var button = event.target.closest(".os-info");
    if (button) {
      var popover = popoverOf(button);
      if (!popover) return;
      var open = button.getAttribute("aria-expanded") === "true";
      closeAll(button);
      popover.hidden = open;
      button.setAttribute("aria-expanded", open ? "false" : "true");
      return;
    }
    if (!event.target.closest(".os-popover")) closeAll(null);
  });

  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape") closeAll(null);
  });

  // "Copy" next to a read-only value (data-copy = id of its input). The
  // Clipboard API needs HTTPS or localhost: plain HTTP selects and copies.
  document.addEventListener("click", function (event) {
    var button = event.target.closest("[data-copy]");
    if (!button) return;
    var input = document.getElementById(button.getAttribute("data-copy"));
    if (!input) return;
    var text = button.textContent;
    function done() {
      button.textContent = "Copied";
      setTimeout(function () { button.textContent = text; }, 1500);
    }
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(input.value).then(done);
    } else {
      input.select();
      if (document.execCommand("copy")) done();
    }
  });
})();
