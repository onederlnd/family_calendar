// The grocery list's "Which Aisle?" pop-up. pop.js opens it; this fills in what was tapped:
// a section's aisle, or one item's (then "Just This" or the whole section can be picked).
(() => {
  const pop = document.getElementById("aisle-pop");
  if (!pop) return;
  const form = pop.querySelector("form");
  const scopes = pop.querySelector(".aisle-scope");
  const more = pop.querySelector("[data-more]");

  function setScope(scope) {
    form.elements.scope.value = scope;
    scopes.querySelectorAll("[data-scope]").forEach((b) =>
      b.setAttribute("aria-pressed", String(b.dataset.scope === scope)));
  }

  function showPage(page) {
    pop.querySelectorAll("[data-page]").forEach((b) => (b.hidden = b.dataset.page !== page));
    more.dataset.more = page;
    more.textContent = page === "1" ? "26+" : "1\u201325";
  }

  document.addEventListener("click", (e) => {
    const tag = e.target.closest('[data-opens="aisle-pop"]');
    if (!tag) return;
    const { section, sectionName, items, name, aisle } = tag.dataset;
    pop.querySelector("#aisle-title").textContent = `${name}: Which Aisle?`;
    form.elements.section.value = section;
    form.elements.item_ids.value = items;
    scopes.hidden = !items;
    scopes.querySelector('[data-scope="section"]').textContent = `All ${sectionName}`;
    setScope(items ? "items" : "section");
    showPage(Number(aisle) > 25 ? "2" : "1");
    pop.querySelectorAll('button[name="aisle"]').forEach((b) =>
      b.setAttribute("aria-pressed", String(!!aisle && b.value === aisle)));
  });
  scopes.addEventListener("click", (e) => {
    const b = e.target.closest("[data-scope]");
    if (b) setScope(b.dataset.scope);
  });
  more.addEventListener("click", () => showPage(more.dataset.more === "1" ? "2" : "1"));
})();
