import { CREDIT, SITE } from "./config.js";
import { el } from "./api.js";

// Sponsor names are set in text, not copied logo images.
function wordmark(name) {
  if (name === "LOGIN") {
    return el("span", { class: "wordmark-login", role: "img", "aria-label": "LOGIN Smart Technology" },
      el("span", { class: "word", "aria-hidden": "true" }, "L", el("span", { class: "o" }), "GIN"),
      el("span", { class: "tag", "aria-hidden": "true" }, "Smart Technology"));
  }
  return el("span", { class: "wordmark-google" }, name);
}

export function renderCredit() {
  const footer = document.getElementById("credit");
  if (!footer) return;
  footer.replaceChildren(
    el("p", { class: "event" },
      el("span", { class: "brace" }, "{"), el("span", { class: "name" }, CREDIT.event), el("span", { class: "brace" }, "}"),
      el("span", { class: "year" }, CREDIT.year), el("span", { class: "track" }, CREDIT.track)),
    el("p", { class: "organiser" }, CREDIT.organiser),
    el("div", { class: "sponsors", "aria-label": "Sponsors" },
      el("span", { class: "sponsors-label" }, "Sponsored by"),
      CREDIT.sponsors.map(wordmark)),
    el("p", { class: "dev" }, "Developed by ", el("strong", {}, CREDIT.developer)),
    el("p", { class: "legal-links" },
      el("a", { href: `${SITE}/privacy` }, "Privacy policy"), " · ", el("a", { href: `${SITE}/terms` }, "Terms of service")),
  );
}

renderCredit();
