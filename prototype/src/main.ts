import "@fontsource/barlow/400.css";
import "@fontsource/barlow/500.css";
import "@fontsource/barlow/600.css";
import "@fontsource/barlow-semi-condensed/600.css";
import "@fontsource/barlow-semi-condensed/700.css";
import "./styles.css";
import { DAY_END, DAY_START, NOW, SIM_DATE } from "./data/fleet";
import { clock, esc } from "./lib/format";
import { type Role, ROLE_LABEL, store } from "./state";
import { renderAlerts } from "./views/alerts";
import { renderBilling } from "./views/billing";
import { renderDashboard } from "./views/dashboard";
import { renderMap } from "./views/map";
import { renderPlans } from "./views/plans";

type View = (root: HTMLElement) => () => void;
interface Route { path: string; label: string; view: View; roles: Role[] }

const ROUTES: Route[] = [
  { path: "dashboard", label: "Dashboard", view: renderDashboard, roles: ["fleet_manager", "dispatcher", "finance", "customer"] },
  { path: "map", label: "Live Map", view: renderMap, roles: ["fleet_manager", "dispatcher", "finance", "customer"] },
  { path: "alerts", label: "Alerts", view: renderAlerts, roles: ["fleet_manager", "dispatcher", "finance"] },
  { path: "plans", label: "Alternative Plans", view: renderPlans, roles: ["fleet_manager", "dispatcher"] },
  { path: "billing", label: "Rental Billing", view: renderBilling, roles: ["fleet_manager", "finance", "customer"] },
];

const REPO = "https://github.com/moltidenchi/construction-fleet-blueprint";
const app = document.querySelector<HTMLDivElement>("#app")!;

app.innerHTML = `<div class="shell">
  <header class="topbar">
    <div class="brand"><svg width="26" height="26" viewBox="0 0 32 32" aria-hidden="true"><rect width="32" height="32" rx="6" fill="#f2b705"/><path d="M6 22h20v4H6zM9 14l7-7 7 7v6H9z" fill="#1d252c"/></svg>Fleet Blueprint</div>
    <span class="demo-flag">Prototype, synthetic data</span>
    <span class="spacer"></span>
    <span class="sim-clock" id="clock" title="Synthetic day ${SIM_DATE}"></span>
    <label>View as<select id="role">${(Object.keys(ROLE_LABEL) as Role[]).map((r) => `<option value="${r}">${esc(ROLE_LABEL[r])}</option>`).join("")}</select></label>
  </header>
  <nav class="nav" aria-label="Main"></nav>
  <main id="main" tabindex="-1"></main>
</div>`;

const nav = app.querySelector<HTMLElement>(".nav")!;
const main = app.querySelector<HTMLElement>("#main")!;
const roleSel = app.querySelector<HTMLSelectElement>("#role")!;
let cleanup: () => void = () => {};
let current = "";

function routeFromHash(): Route {
  const path = location.hash.replace(/^#\/?/, "").split("?")[0] || "map";
  const allowed = ROUTES.filter((r) => r.roles.includes(store.role));
  return allowed.find((r) => r.path === path) ?? allowed[0]!;
}

function renderNav(active: string): void {
  const open = store.alerts.filter((a) => a.status !== "resolved" && a.severity === "critical").length;
  nav.innerHTML =
    ROUTES.filter((r) => r.roles.includes(store.role))
      .map((r) => `<a href="#/${r.path}" ${r.path === active ? 'aria-current="page"' : ""}>${r.label}${r.path === "alerts" && open ? `<span class="count" aria-label="${open} open critical">${open}</span>` : ""}</a>`)
      .join("") +
    `<p class="foot">Synthetic data only. <a href="${REPO}" target="_blank" rel="noopener">Source and blueprint</a>. Map data &copy; OpenStreetMap contributors.</p>`;
}

function navigate(force = false): void {
  const r = routeFromHash();
  const key = `${r.path}|${location.hash}|${store.role}`;
  if (!force && key === current) return;
  current = key;
  cleanup();
  renderNav(r.path);
  main.innerHTML = "";
  const host = document.createElement("div");
  main.append(host);
  cleanup = r.view(host);
  document.title = `${r.label} | Fleet Blueprint Prototype`;
}

roleSel.addEventListener("change", () => {
  store.setRole(roleSel.value as Role);
  navigate(true);
});
window.addEventListener("hashchange", () => navigate());
store.subscribe(() => renderNav(routeFromHash().path));

const params = new URLSearchParams(location.search);
const initialRole = params.get("role") as Role | null;
if (initialRole && initialRole in ROLE_LABEL) {
  store.role = initialRole;
  roleSel.value = initialRole;
}

// ?t=0915 starts the synthetic day at 09:15 (used for screenshots and tests).
const t = params.get("t");
if (t && /^\d{4}$/.test(t)) store.minute = Math.min(Math.max(Number(t.slice(0, 2)) * 60 + Number(t.slice(2)), DAY_START), NOW);

const clockEl = app.querySelector<HTMLElement>("#clock")!;
const tick = () => { clockEl.textContent = `${clock(store.minute)} local`; };
tick();
// The synthetic day advances in real time; views refresh every 5 seconds.
if (!params.has("freeze")) {
  window.setInterval(() => {
    store.minute = Math.min(DAY_END, store.minute + 5 / 60);
    tick();
  }, 5000);
}
navigate(true);
