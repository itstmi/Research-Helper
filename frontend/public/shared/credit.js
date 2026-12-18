import { DEVELOPER, SITE } from "./config.js";
import { el } from "./api.js";

export function renderCredit() {
  const footer = document.getElementById("credit");
  if (!footer) return;
  footer.replaceChildren(
    el("p", { class: "dev" }, "Developed by ", el("strong", {}, DEVELOPER)),
    el("p", { class: "legal-links" },
      el("a", { href: `${SITE}/privacy` }, "Privacy policy"), " · ", el("a", { href: `${SITE}/terms` }, "Terms of service")),
  );
}

renderCredit();
