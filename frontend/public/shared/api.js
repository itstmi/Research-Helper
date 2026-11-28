import { API, TIMEZONE } from "./config.js";
import { getMode } from "./mode.js";

export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

function withMode(path) {
  if (getMode() !== "sandbox") return path;
  return path + (path.includes("?") ? "&" : "?") + "mode=sandbox";
}

export async function api(path, { method = "GET", body } = {}) {
  const response = await fetch(API + withMode(path), {
    method,
    credentials: "include",
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = Array.isArray(data.detail) ? data.detail.map((d) => d.msg).join(", ") : data.detail;
    throw new ApiError(response.status, detail || "Something went wrong. Try again.");
  }
  return data;
}

export const fileUrl = (id) => API + withMode(`/api/files/${id}`);

export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (value !== false && value != null) node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat(Infinity)) {
    if (child == null || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

export function when(iso, withDate = false) {
  if (!iso) return "";
  const options = { timeZone: TIMEZONE, hour: "2-digit", minute: "2-digit", hour12: false };
  if (withDate) Object.assign(options, { day: "numeric", month: "short" });
  return new Intl.DateTimeFormat("en-GB", options).format(new Date(iso));
}
