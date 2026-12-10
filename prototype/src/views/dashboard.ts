import core from "../data/core-results.json";
import { deliveries } from "../data/deliveries";
import { type Asset, assets, assetsForCustomer, classes, DAY_START, hoursToday, projects, statusAt } from "../data/fleet";
import { clock, esc, money, money0, pct } from "../lib/format";
import { CUSTOMER_ID, ROLE_LABEL, store } from "../state";
import { STATUS_LABEL } from "./map";

interface AssetDay { a: Asset; productive: number; idle: number }

function fleetDay(list: Asset[], minute: number): AssetDay[] {
  return list.filter((a) => classes[a.classId]!.engine).map((a) => ({ a, ...hoursToday(a, minute) }));
}

function hbars(rows: { label: string; value: number; max: number; text: string; color?: string }[]): string {
  return `<div class="hbars">${rows.map((r) => `<div class="row"><span>${esc(r.label)}</span>
    <div class="bar"><span style="width:${Math.min(100, (r.value / Math.max(r.max, 0.0001)) * 100)}%;background:${r.color ?? "var(--asphalt)"}"></span></div>
    <span class="num" style="text-align:right">${esc(r.text)}</span></div>`).join("")}</div>`;
}

function figures(items: [string, string][]): string {
  return `<div class="figures span-12">${items.map(([v, d]) => `<div><span class="v">${v}</span><span class="d">${esc(d)}</span></div>`).join("")}</div>`;
}

function deliveriesTable(list = deliveries): string {
  return `<div class="table-scroll"><table><thead><tr><th>Delivery</th><th>Vehicle</th><th>Material</th><th>Status</th><th class="r">ETA</th><th>Proof of delivery</th></tr></thead><tbody>
    ${list.map((d) => `<tr><td class="nw">${d.id}<br><span class="small muted">${d.projectId}</span></td><td>${d.vehicle}</td><td>${esc(d.material)}, ${esc(d.qty)}</td>
      <td><span class="chip">${d.status}</span></td><td class="r">${d.eta}${d.deadline ? `<br><span class="small" style="color:var(--crit)">discharge by ${d.deadline}</span>` : ""}</td>
      <td class="small">${esc(d.pod ?? "")}</td></tr>`).join("")}</tbody></table></div>`;
}

function fleetManager(minute: number): string {
  const days = fleetDay(assets, minute);
  const prod = days.reduce((s, d) => s + d.productive, 0);
  const idle = days.reduce((s, d) => s + d.idle, 0);
  const idleCost = days.reduce((s, d) => s + d.idle * d.a.idleCostPerH, 0);
  const working = assets.filter((a) => ["working", "in_transit"].includes(statusAt(a, minute))).length;
  const down = assets.filter((a) => ["broken_down", "maintenance"].includes(statusAt(a, minute)));
  const elapsed = Math.max((minute - 7 * 60) / 60, 0.1);
  const byProject = projects.map((p) => {
    const d = days.filter((x) => x.a.projectId === p.id);
    const planned = d.length * elapsed * 0.75;
    const actual = d.reduce((s, x) => s + x.productive, 0);
    return { label: `${p.id} ${p.name}`, value: actual, max: planned, text: pct((actual / Math.max(planned, 0.01)) * 100) };
  });
  const topIdle = [...days].sort((x, y) => y.idle * y.a.idleCostPerH - x.idle * x.a.idleCostPerH).slice(0, 5);
  const critical = store.alerts.filter((a) => a.severity === "critical" && a.status !== "resolved").length;
  return `${figures([
    [`${working}/${assets.length}`, "Assets working or moving now"],
    [`${(prod + idle).toFixed(0)} h`, "Engine hours today"],
    [pct((idle / Math.max(prod + idle, 0.01)) * 100), "Idle share of engine time"],
    [money0(idleCost), "Idle cost so far today"],
    [String(critical), "Open critical alerts"],
  ])}
  <section class="panel span-6"><header><h2>Planned vs Actual Productive Hours</h2></header><div class="body">
    ${hbars(byProject.map((r) => ({ ...r, color: "var(--ok)" })))}<p class="small muted" style="margin-top:8px">Plan: 75% utilisation of assigned machines since 07:00.</p></div></section>
  <section class="panel span-6"><header><h2>Idle Cost by Asset</h2></header><div class="body">
    ${hbars(topIdle.map((d) => ({ label: d.a.id, value: d.idle * d.a.idleCostPerH, max: topIdle[0]!.idle * topIdle[0]!.a.idleCostPerH, text: money0(d.idle * d.a.idleCostPerH), color: "var(--idle)" })))}</div></section>
  <section class="panel span-6"><header><h2>Downtime Now</h2></header><div class="body"><ul class="events">
    ${down.map((a) => `<li><span class="dot st-${statusAt(a, minute)}"></span> <a href="#/map?asset=${a.id}">${esc(a.name)}</a>: ${STATUS_LABEL[statusAt(a, minute)]}</li>`).join("")}</ul>
    <p style="margin-top:10px"><a class="btn primary" href="#/plans">Review EX-07 Alternatives</a></p></div></section>
  <section class="panel span-6"><header><h2>Rented-In Machines</h2></header><div class="body">
    ${hbars(days.filter((d) => d.a.ownership === "rented_in").map((d) => ({ label: d.a.id, value: d.productive, max: elapsed, text: `${d.productive.toFixed(1)} h`, color: d.productive < 1 ? "var(--crit)" : "var(--ok)" })))}
    <p class="small muted" style="margin-top:8px">Productive hours today against the elapsed shift; red marks a likely unnecessary rental.</p></div></section>`;
}

function dispatcher(minute: number): string {
  const moving = assets.filter((a) => statusAt(a, minute) === "in_transit");
  return `${figures([
    [String(deliveries.filter((d) => ["Dispatched", "En route"].includes(d.status)).length), "Deliveries under way"],
    [String(moving.length), "Vehicles moving"],
    ["1", "Discharge deadline at risk"],
    ["1", "Rejected load today"],
  ])}
  <section class="panel span-8"><header><h2>Deliveries Today</h2></header>${deliveriesTable()}</section>
  <section class="panel span-4"><header><h2>Vehicles Moving</h2></header><div class="body"><ul class="events">
    ${moving.map((a) => `<li><span class="dot st-in_transit"></span> <a href="#/map?asset=${a.id}">${esc(a.name)}</a></li>`).join("") || "<li class='muted'>No vehicles moving right now.</li>"}</ul></div></section>`;
}

function finance(): string {
  const rec = core.reconciliation;
  const chargeback = projects.map((p) => {
    const d = fleetDay(assets.filter((a) => a.projectId === p.id), store.minute);
    const cost = d.reduce((s, x) => s + (x.productive + x.idle) * x.a.hourlyCost, 0);
    return { label: `${p.id} ${p.name}`, value: cost, text: money0(cost) };
  });
  const max = Math.max(...chargeback.map((c) => c.value));
  return `${figures([
    [money0(core.invoice.total), "Draft rental invoice INV-2026-0311"],
    [money(rec.disputed_total), "Supplier overbilling found"],
    ["40/50", "Tracked assets on the Pro plan"],
    ["1", "Payment overdue (12 days)"],
  ])}
  <section class="panel span-6"><header><h2>Equipment Chargeback Today</h2></header><div class="body">${hbars(chargeback.map((c) => ({ ...c, max })))}
    <p class="small muted" style="margin-top:8px">Engine hours × internal hourly rate, allocated to the project's cost codes.</p></div></section>
  <section class="panel span-6"><header><h2>Invoices</h2></header><div class="table-scroll"><table><thead><tr><th>Invoice</th><th>Counterparty</th><th class="r">Amount</th><th>Status</th></tr></thead><tbody>
    <tr><td><a href="#/billing">INV-2026-0311</a></td><td>Northgate Developments</td><td class="r">${money(core.invoice.total)}</td><td><span class="chip">Draft</span></td></tr>
    <tr><td>INV-2026-0298</td><td>Northgate Developments</td><td class="r">${money(3105.5)}</td><td><span class="chip">Paid</span></td></tr>
    <tr><td>INV-2026-0287</td><td>Municipal Roads Agency</td><td class="r">${money(5870)}</td><td><span class="chip" style="color:var(--crit)">Overdue</span></td></tr>
    <tr><td><a href="#/billing?tab=recon">PH-55871 (in)</a></td><td>Vendor A Plant Hire</td><td class="r">${money(rec.supplier_total)}</td><td><span class="chip" style="color:var(--crit)">Disputed</span></td></tr>
  </tbody></table></div><div class="body small muted">Figures are synthetic. Exports: CSV for accounting import from the billing page.</div></section>`;
}

function customer(minute: number): string {
  const mine = assetsForCustomer(CUSTOMER_ID);
  const days = fleetDay(mine, minute);
  const myDeliveries = deliveries.filter((d) => d.customerId === CUSTOMER_ID);
  return `${figures([
    [String(mine.length), "Machines on hire to you"],
    [`${days.reduce((s, d) => s + d.productive + d.idle, 0).toFixed(1)} h`, "Engine hours today"],
    [String(myDeliveries.length), "Your deliveries today"],
    [money0(core.invoice.total), "Draft invoice to review"],
  ])}
  <section class="panel span-6"><header><h2>Your Machines Today</h2></header><div class="body">
    ${hbars(days.map((d) => ({ label: d.a.name, value: d.productive, max: Math.max((minute - DAY_START) / 60, 1), text: `${(d.productive + d.idle).toFixed(1)} h`, color: "var(--ok)" })))}
    <p class="small muted" style="margin-top:8px">Hours come from the machine's engine data; every billed hour links to this evidence.</p></div></section>
  <section class="panel span-6"><header><h2>Your Deliveries</h2></header>${deliveriesTable(myDeliveries)}</section>
  <p class="span-12 small muted">You see only your own deliveries, usage and invoices. Other customers' data is filtered in the database by row-level security.</p>`;
}

export function renderDashboard(root: HTMLElement): () => void {
  const render = () => {
    const role = store.role;
    const body = role === "fleet_manager" ? fleetManager(store.minute) : role === "dispatcher" ? dispatcher(store.minute) : role === "finance" ? finance() : customer(store.minute);
    root.innerHTML = `<div class="page"><div class="page-head"><h1>${role === "customer" ? "Customer Portal" : `${ROLE_LABEL[role]} Dashboard`}</h1>
      <p>Synthetic day, ${clock(store.minute)}. Switch role in the top bar to see other views.</p></div><div class="board">${body}</div></div>`;
  };
  render();
  return store.subscribe(render);
}
