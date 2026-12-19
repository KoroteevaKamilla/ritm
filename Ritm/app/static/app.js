const dialog = document.querySelector("dialog");

document.addEventListener("click", async (event) => {
  if (event.target.closest("[data-dismiss]")) {
    event.target.closest(".flash").remove();
    return;
  }
  if (dialog.open && event.target.closest("[data-cancel]")) {
    event.preventDefault();
    dialog.close();
    return;
  }
  const link = event.target.closest("a[data-dialog]");
  if (!link || !dialog.showModal || event.ctrlKey || event.metaKey || event.shiftKey) return;
  event.preventDefault();
  try {
    const response = await fetch(link.href, {cache: "no-store"});
    const page = new DOMParser().parseFromString(await response.text(), "text/html");
    const panel = page.querySelector(".form-panel");
    if (!panel) {
      location.assign(link.href);
      return;
    }
    dialog.replaceChildren(panel);
    dialog.showModal();
    panel.querySelector("input:not([type=hidden])")?.focus();
  } catch {
    location.assign(link.href);
  }
});

dialog.addEventListener("close", () => dialog.replaceChildren());
document.querySelector('[aria-invalid="true"]')?.focus();
