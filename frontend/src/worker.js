import { AGENT_SITE, API } from "../public/shared/config.js";

const AGENT_HOST = new URL(AGENT_SITE).hostname;

const SECURITY_HEADERS = {
  "Content-Security-Policy": [
    "default-src 'self'",
    "script-src 'self' https://challenges.cloudflare.com https://static.cloudflareinsights.com",
    "frame-src https://challenges.cloudflare.com",
    `connect-src 'self' ${API} https://cloudflareinsights.com`,
    "style-src 'self' https://fonts.googleapis.com",
    "font-src https://fonts.gstatic.com",
    "img-src 'self' data:",
    "frame-ancestors 'none'",
    "base-uri 'none'",
    "form-action 'self'",
  ].join("; "),
  "X-Content-Type-Options": "nosniff",
  "Referrer-Policy": "no-referrer",
  "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
  "Strict-Transport-Security": "max-age=31536000",
};

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    // The agent view lives in /agent; both sites share /shared.
    if (url.hostname === AGENT_HOST && !url.pathname.startsWith("/shared/")) {
      url.pathname = "/agent" + (url.pathname === "/" ? "/" : url.pathname);
    } else if (url.pathname.startsWith("/agent")) {
      return new Response("Not found", { status: 404 });
    }
    const asset = await env.ASSETS.fetch(new Request(url, request));
    const response = new Response(asset.body, asset);
    for (const [name, value] of Object.entries(SECURITY_HEADERS)) response.headers.set(name, value);
    // Pages and scripts are small. Asking the browser to check for a newer copy every time means a new
    // version is never hidden behind an old cached script.
    response.headers.set("Cache-Control", "no-cache");
    return response;
  },
};
