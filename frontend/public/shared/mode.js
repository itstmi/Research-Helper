// Live is the default. The sandbox is chosen from the menu and remembered on this device.
const KEY = "rh_mode";

export function getMode() {
  const fromUrl = new URLSearchParams(location.search).get("mode");
  if (fromUrl === "sandbox" || fromUrl === "live") return fromUrl;
  try { return localStorage.getItem(KEY) === "sandbox" ? "sandbox" : "live"; } catch { return "live"; }
}

export function setMode(mode) {
  try { localStorage.setItem(KEY, mode); } catch {}
}
