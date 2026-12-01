// The only place the site addresses are written. The worker (src/worker.js) reads them from here too.
export const API = "https://rh-api.faahtech.pk";
export const TIMEZONE = "Asia/Karachi";
// The main site. The agent view links back to it for the privacy policy and terms.
export const SITE = "https://rh.faahtech.pk";
// The agent view, where the researcher watches the agents work.
export const AGENT_SITE = "https://rh-agent.faahtech.pk";
// Public Turnstile site key (safe to show). The secret key lives only on the server.
export const TURNSTILE_SITEKEY = "0x4AAAAAAGXC2tBH3RT0wmu9";

// Buildathon credit shown at the bottom of every page.
export const CREDIT = {
  organiser: "Google Developer Group Live Pakistan",
  event: "DevFest",
  year: "2026",
  track: "Buildathon",
  sponsors: ["Google", "LOGIN"],
  developer: "TAYYAB",
};
