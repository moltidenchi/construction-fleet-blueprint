import core from "../data/core-results.json";
import { dayLabel, esc, money } from "../lib/format";
import { store } from "../state";

interface Line { line_no: number; day: string | null; kind: string; description: string; quantity: string; unit: string; unit_price: string; amount: string; evidence: string[]; adjusts: number[] }
interface Usage { day: string; status: string; productive_h: string; idle_h: string; evidence: string[] }

const lines = core.invoice.lines as unknown as Line[];
const usage = core.usage as unknown as Usage[];
const card = core.rate_card as Record<string, unknown>;
const rec = core.reconciliation;

const FINDING: Record<string, string> = {
  overbilled_hours: "Hours above telemetry",
  day_cap_not_applied: "Daily cap not applied",
  standby_billed_as_working: "Standby billed as working",
  rate_mismatch: "Rate differs from contract",
  no_usage_evidence: "No usage recorded",
  billed_not_chargeable_day: "Breakdown day billed",
  duplicate_line: "Duplicate line",
  period_cap_not_applied: "Weekly cap not applied",
};

async function sha256(text: string): Promise<string> {
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

interface LedgerRow { id: string; day: string; status: string; productive: string; idle: string; meterFrom: number; meterTo: number; prev: string; hash: string }

/** Build a hash-chained view of the week's ledger entries in the browser (SubtleCrypto). */
async function ledger(): Promise<LedgerRow[]> {
  let prev = "0".repeat(64);
  let meter = 4210.35;
  const out: LedgerRow[] = [];
  for (const u of usage) {
    const id = u.evidence[0]!;
    const engine = Number(u.productive_h) + Number(u.idle_h);
    const from = meter;
    meter = +(meter + engine).toFixed(2);
    const hash = await sha256([prev, id, "EX-20", u.day, u.status, u.productive_h, u.idle_h, from, meter].join("|"));
    out.push({ id, day: u.day, status: u.status, productive: u.productive_h, idle: u.idle_h, meterFrom: from, meterTo: meter, prev, hash });
    prev = hash;
  }
  return out;
}

function csv(rows: (string | number)[][]): string {
  return rows.map((r) => r.map((c) => `"${String(c).replaceAll('"', '""')}"`).join(",")).join("\n");
}

function download(name: string, text: string): void {
  const url = URL.createObjectURL(new Blob([text], { type: "text/csv" }));
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  a.click();
  URL.revokeObjectURL(url);
}

export function renderBilling(root: HTMLElement): () => void {
  const customer = store.role === "customer";
  let tab: "invoice" | "recon" = new URLSearchParams(location.hash.split("?")[1] ?? "").get("tab") === "recon" && !customer ? "recon" : "invoice";
  let evidence: string | null = null;
  let rows: LedgerRow[] = [];

  root.innerHTML = `<div class="page">
    <div class="page-head"><h1>Rental Billing</h1><p>Every invoice line links to usage evidence in the immutable hours ledger.</p></div>
    <div class="tabs" role="tablist">
      <button role="tab" id="t-invoice" aria-selected="${tab === "invoice"}">Customer Invoice</button>
      ${customer ? "" : `<button role="tab" id="t-recon" aria-selected="${tab === "recon"}">Supplier Reconciliation</button>`}
    </div>
    <div class="billing"><div id="b-main"></div><aside id="b-side"></aside></div>
  </div>`;
  const main = root.querySelector<HTMLElement>("#b-main")!;
  const side = root.querySelector<HTMLElement>("#b-side")!;

  function invoiceHtml(): string {
    return `<section class="panel" aria-label="Invoice">
      <header style="flex-wrap:wrap"><div><h2>Draft invoice INV-2026-0311</h2>
        <p class="small muted">Northgate Developments (synthetic), contract RC-1180, EX-20 22 t excavator rented out, on hire from Mon 2 Mar 2026</p></div>
        <button class="btn" id="exp-inv" style="margin-left:auto">Export CSV</button></header>
      <div class="table-scroll"><table>
        <thead><tr><th>#</th><th>Day</th><th>Description</th><th class="r">Qty</th><th class="r">Price</th><th class="r">Amount</th><th>Evidence</th></tr></thead>
        <tbody>${lines.map((l) => `<tr>
          <td>${l.line_no}</td><td class="nw">${l.day ? dayLabel(l.day) : ""}</td>
          <td>${esc(l.description)}${l.adjusts.length ? `<br><span class="small muted">adjusts lines ${l.adjusts.join(", ")}</span>` : ""}</td>
          <td class="r nw">${Number(l.quantity)} ${esc(l.unit)}</td><td class="r">${money(l.unit_price)}</td><td class="r">${money(l.amount)}</td>
          <td>${l.evidence.map((e) => (e.startsWith("L") ? `<button class="chip evidence" data-ev="${esc(e)}" aria-label="Show ledger entry ${esc(e)}">${esc(e)}</button>` : `<span class="chip">${esc(e)}</span>`)).join(" ")}</td>
        </tr>`).join("")}
        <tr class="total-row"><td colspan="5">Total (${core.invoice.billable_hours} billable hours)</td><td class="r">${money(core.invoice.total)}</td><td></td></tr>
        </tbody></table></div>
      <div class="body small muted">Rated by fleetcore.billing.rate_rental with rate card: hourly ${money(card.hourly_rate as string)}, daily cap ${money(card.daily_rate as string)}, weekly cap ${money(card.weekly_rate as string)},
        ${card.min_billable_hours} h minimum, overtime above ${card.shift_hours} h at x${card.overtime_multiplier}, standby ${card.standby_pct}%, idle billable up to ${card.idle_allowance_pct}% of productive hours. Unused weekends are free.</div>
    </section>`;
  }

  function reconHtml(): string {
    return `<section class="panel" aria-label="Supplier reconciliation">
      <header style="flex-wrap:wrap"><div><h2>Supplier invoice PH-55871 for EX-12</h2>
        <p class="small muted">Rented in from Vendor A Plant Hire (synthetic). Same synthetic usage week and rate card as the docs worked example.</p></div>
        <button class="btn primary" id="exp-dispute" style="margin-left:auto">Export Dispute</button></header>
      <div class="figures" style="border:0;border-bottom:1px solid var(--line);border-radius:0">
        <div><span class="v">${money(rec.supplier_total)}</span><span class="d">Supplier billed</span></div>
        <div><span class="v">${money(rec.expected_total)}</span><span class="d">Contract rating of our ledger</span></div>
        <div><span class="v" style="color:var(--crit)">${money(rec.overbilled)}</span><span class="d">Overbilled, fully explained by findings</span></div>
      </div>
      <div class="table-scroll"><table>
        <thead><tr><th>Supplier line</th><th>Day</th><th class="r">Billed</th><th>Finding</th><th class="r">Disputed</th><th>Evidence</th></tr></thead>
        <tbody>${rec.supplier_lines.map((s) => {
          const f = rec.discrepancies.find((d) => d.supplier_ref === s.ref);
          return `<tr><td><span class="nw">${s.ref}</span> ${s.kind} ${Number(s.hours)} h x ${money(s.unit_price)}</td><td class="nw">${dayLabel(s.day)}</td><td class="r">${money(s.amount)}</td>
            <td class="finding">${f ? `<strong>${FINDING[f.finding] ?? f.finding}</strong><br><span class="muted">${esc(f.detail)}</span>` : `<span class="muted">Matches contract</span>`}</td>
            <td class="r">${f ? money(f.disputed_amount) : ""}</td>
            <td>${(f?.evidence ?? []).filter((e) => e.startsWith("L")).map((e) => `<button class="chip evidence" data-ev="${esc(e)}">${esc(e)}</button>`).join(" ")}</td></tr>`;
        }).join("")}
        ${rec.discrepancies.filter((d) => !d.supplier_ref).map((d) => `<tr><td colspan="3">Whole invoice</td><td class="finding"><strong>${FINDING[d.finding]}</strong><br><span class="muted">${esc(d.detail)}</span></td><td class="r">${money(d.disputed_amount)}</td><td></td></tr>`).join("")}
        <tr class="total-row"><td colspan="4">Total disputed</td><td class="r">${money(rec.disputed_total)}</td><td></td></tr>
        </tbody></table></div>
    </section>`;
  }

  function sideHtml(): string {
    const row = rows.find((r) => r.id === evidence);
    if (!row) return `<section class="panel"><header><h2>Usage Evidence</h2></header><div class="body small">
      <p>Select an evidence chip to see the ledger entry behind a line: hours, engine-hour meter readings and the hash that chains it to the previous entry.</p>
      <p style="margin-top:8px" class="muted">Hashes are computed in your browser with SHA-256 over the synthetic entries.</p></div></section>`;
    const u = usage.find((x) => x.day === row.day)!;
    const p = Number(row.productive), i = Number(row.idle);
    const tot = Math.max(p + i, 0.01);
    return `<section class="panel" aria-live="polite"><header><h2>Ledger Entry ${esc(row.id)}</h2></header><div class="body" style="display:grid;gap:10px">
      <dl class="kv"><dt>Day</dt><dd>${dayLabel(row.day)}</dd><dt>Day status</dt><dd>${esc(row.status.replace("_", " "))}</dd>
        <dt>Productive</dt><dd>${p.toFixed(2)} h</dd><dt>Idle</dt><dd>${i.toFixed(2)} h</dd>
        <dt>Meter (SPN 247)</dt><dd>${row.meterFrom.toFixed(2)} to ${row.meterTo.toFixed(2)} h</dd>
        <dt>Source</dt><dd>J1939 PGN 65253 + classifier rules v3</dd>
        <dt>Other evidence</dt><dd>${u.evidence.slice(1).map(esc).join(", ") || "none"}</dd></dl>
      ${p + i > 0 ? `<div class="bar" role="img" aria-label="Productive versus idle"><span style="width:${(p / tot) * 100}%;background:var(--ok)"></span><span style="width:${(i / tot) * 100}%;background:var(--idle)"></span></div>` : ""}
      <div class="small"><span class="muted">Previous hash</span><br><code style="word-break:break-all">${row.prev.slice(0, 32)}…</code></div>
      <div class="small"><span class="muted">Entry hash</span><br><code style="word-break:break-all">${row.hash.slice(0, 32)}…</code></div>
      <p class="small muted">Corrections never edit this entry; they are new adjustment entries that need a second approver.</p>
    </div></section>`;
  }

  function render(): void {
    main.innerHTML = tab === "invoice" ? invoiceHtml() : reconHtml();
    side.innerHTML = sideHtml();
    root.querySelectorAll<HTMLButtonElement>("[role=tab]").forEach((b) => b.setAttribute("aria-selected", String(b.id === `t-${tab}`)));
  }

  root.addEventListener("click", (e) => {
    const t = e.target as HTMLElement;
    const ev = t.closest<HTMLButtonElement>("[data-ev]");
    if (ev) { evidence = ev.dataset.ev!; side.innerHTML = sideHtml(); return; }
    if (t.closest("#t-invoice")) { tab = "invoice"; render(); }
    if (t.closest("#t-recon")) { tab = "recon"; render(); }
    if (t.closest("#exp-inv"))
      download("INV-2026-0311.csv", csv([["line", "day", "kind", "description", "quantity", "unit", "unit_price", "amount", "evidence"],
        ...lines.map((l) => [l.line_no, l.day ?? "", l.kind, l.description, l.quantity, l.unit, l.unit_price, l.amount, l.evidence.join(" ")])]));
    if (t.closest("#exp-dispute"))
      download("dispute-PH-55871.csv", csv([["supplier_ref", "day", "finding", "detail", "disputed_amount", "evidence"],
        ...rec.discrepancies.map((d) => [d.supplier_ref ?? "", d.day ?? "", d.finding, d.detail, d.disputed_amount, d.evidence.join(" ")])]));
  });

  void ledger().then((r) => { rows = r; side.innerHTML = sideHtml(); });
  render();
  return () => {};
}
