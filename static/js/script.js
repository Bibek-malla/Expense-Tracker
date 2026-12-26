// Small progressive enhancements. Every page also works without JavaScript.
document.documentElement.classList.add("js");
document.querySelectorAll("[data-dismiss]").forEach((b) => b.addEventListener("click", () => b.parentElement.remove()));
// Success messages leave on their own; warnings and errors stay until dismissed.
document.querySelectorAll(".toast.success").forEach((t) => setTimeout(() => t.remove(), 6000));
document.querySelectorAll("form[data-confirm]").forEach((f) => f.addEventListener("submit", (e) => {
  if (!confirm(f.dataset.confirm)) { e.preventDefault(); e.stopImmediatePropagation(); }
}));

// Filters apply as soon as a dropdown or date changes.
document.querySelectorAll("form[data-autosubmit]").forEach((form) => {
  form.querySelectorAll("select, input[type='date']").forEach((el) =>
    el.addEventListener("change", () => form.requestSubmit()));
});

document.querySelectorAll("[data-reveal]").forEach((button) => {
  button.addEventListener("click", () => {
    const input = document.getElementById(button.dataset.reveal);
    const show = input.type === "password";
    input.type = show ? "text" : "password";
    button.title = show ? "Hide password" : "Show password";
    button.setAttribute("aria-label", button.title);
    button.setAttribute("aria-pressed", String(show));
  });
});

// Show only the fields and categories that fit the chosen transaction type.
document.querySelectorAll("form[data-txn]").forEach((form) => {
  const category = form.querySelector("select[name='category']");
  const update = () => {
    const kind = form.querySelector("input[name='kind']:checked")?.value || "expense";
    form.querySelectorAll("[data-for]").forEach((el) => { el.hidden = !el.dataset.for.split(" ").includes(kind); });
    if (!category) return;
    const wanted = kind === "income" ? "Income" : "Spending";
    category.querySelectorAll("optgroup").forEach((group) => {
      group.hidden = group.disabled = group.label !== wanted;
    });
    if (category.selectedOptions[0]?.parentElement.label !== wanted) {
      const group = category.querySelector(`optgroup[label="${wanted}"]`);
      const other = [...group.children].find((o) => o.text === "Other") || group.firstElementChild;
      other.selected = true;
    }
  };
  form.querySelectorAll("input[name='kind']").forEach((r) => r.addEventListener("change", update));
  update();
});

// Quick add dialog; without JavaScript the link opens the full form instead.
document.querySelectorAll("[data-open]").forEach((opener) => {
  const dialog = document.getElementById(opener.dataset.open);
  if (!dialog?.showModal) return;
  opener.addEventListener("click", (event) => { event.preventDefault(); dialog.showModal(); });
  dialog.querySelectorAll("[data-close]").forEach((b) => b.addEventListener("click", () => dialog.close()));
});

const toggle = document.querySelector(".menu-toggle");
toggle?.addEventListener("click", () => {
  const open = toggle.getAttribute("aria-expanded") !== "true";
  toggle.setAttribute("aria-expanded", String(open));
  document.getElementById("drawer").classList.toggle("open", open);
});

// Stop a double click from saving the same record twice, and show that it is working.
document.querySelectorAll("form[data-once], .auth form").forEach((form) => {
  form.addEventListener("submit", (event) => {
    if (form.dataset.sent) { event.preventDefault(); return; }
    form.dataset.sent = "1";
    event.submitter?.setAttribute("aria-busy", "true");
  });
});
window.addEventListener("pageshow", () => document.querySelectorAll("form").forEach((form) => {
  delete form.dataset.sent;
  form.querySelectorAll("[aria-busy]").forEach((b) => b.removeAttribute("aria-busy"));
}));
