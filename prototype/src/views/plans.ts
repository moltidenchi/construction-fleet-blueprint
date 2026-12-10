import core from "../data/core-results.json";
import { esc, hours, money0 } from "../lib/format";
import { type Incident, type Option, type Ranked, rankOptions, type Weights } from "../lib/plans";
import { store } from "../state";
import { toast } from "./alerts";

const incident = core.incident as unknown as Incident;
const options = core.options as unknown as Option[];
const KIND = { owned_substitute: "Own fleet", rental: "Rental", repair_and_wait: "Repair and wait", reschedule: "Reschedule" } as const;

function updatesFor(r: Ranked): string[] {
  const o = r.option;
  const eta = `${Math.floor(9.7 + r.delay_h) % 24}:${String(Math.round(((9.7 + r.delay_h) % 1) * 60)).padStart(2, "0")}`;
  const common = [
    `Task T-4471 revised: resume in ${hours(r.delay_h)} (about ${eta}); crew of 6 reassigned to pipe bedding until then.`,
    "EX-07 marked broken down; work order opened for coolant fault SPN 110 FMI 0.",
  ];
  if (o.kind === "owned_substitute")
    return [`Dispatch TR-40 lowbed with TL-02 to collect ${o.label.split(" (")[0]} via a truck-compatible route (${r.distance_km} km).`, ...common, "Customer portal shows the revised completion for section B."];
  if (o.kind === "rental")
    return [`Purchase order raised: ${o.label}, ${money0(o.daily_rate)}/day + ${money0(o.transport_cost)} transport; rental contract and on-hire record created.`, ...common, "Rental cap alert set at 80% of the PO value."];
  return [...common, "Daily standby review scheduled with the mechanic; penalty exposure flagged to the project manager."];
}

export function renderPlans(root: HTMLElement): () => void {
  const w: Weights = { cost: 0.45, delay: 0.35, risk: 0.2 };

  root.innerHTML = `<div class="page">
    <div class="page-head"><h1>Alternative Plans</h1><p>Ranked recovery options when an incident threatens a task. Rules and weighted scoring now; predictions later.</p></div>
    <article class="panel incident" aria-labelledby="inc-title">
      <div class="hazard" aria-hidden="true"></div>
      <header><h2 id="inc-title">EX-07 22 t excavator broke down at Riverside Trench</h2><span class="chip sev sev-critical" style="margin-left:auto">Task at risk</span></header>
      <div class="body">
        <dl class="kv">
          <dt>Task</dt><dd>${esc(incident.task_id)}, ${incident.remaining_task_h} machine hours left</dd>
          <dt>Needs</dt><dd>Crawler excavator of at least ${incident.min_capacity} t (wheeled accepted)</dd>
          <dt>Crew waiting</dt><dd>${money0(incident.crew_cost_per_h)}/h idle crew cost</dd>
          <dt>Schedule float</dt><dd>${incident.schedule_float_h} h, then liquidated damages of ${money0(incident.penalty_per_day)}/day</dd>
          <dt>Cause</dt><dd>DM1 SPN 110 FMI 0, coolant overheating; field repair estimated at 30 h</dd>
        </dl>
        <fieldset class="weights" style="border:1px solid var(--line);border-radius:6px;padding:10px 12px">
          <legend class="small">What matters most for this decision</legend>
          ${(["cost", "delay", "risk"] as const).map((k) => `<label for="w-${k}">${{ cost: "Total cost", delay: "Time to resume", risk: "Delivery risk" }[k]}
            <input id="w-${k}" type="range" min="0" max="100" value="${Math.round(w[k] * 100)}" data-w="${k}">
            <output class="num" id="o-${k}">${Math.round(w[k] * 100)}</output></label>`).join("")}
          <p class="small muted">Weights are normalised. Defaults reproduce the Python engine's ranking exactly (unit-tested).</p>
        </fieldset>
      </div>
    </article>
    <section class="panel" style="margin-top:16px" aria-label="Ranked options">
      <header><h2>Options</h2><span class="small muted" style="margin-left:auto">
        <span class="chip"><span class="dot" style="background:#4c5b66"></span>Direct</span>
        <span class="chip"><span class="dot" style="background:var(--idle)"></span>Idle crew</span>
        <span class="chip"><span class="dot" style="background:var(--crit)"></span>Penalty</span></span></header>
      <div class="table-scroll"><table id="plan-table">
        <thead><tr><th>Rank</th><th>Option</th><th class="r">Resume in</th><th class="r">Direct cost</th><th class="r">Idle crew</th><th class="r">Penalty</th><th class="r">Total</th><th>Cost mix</th><th class="r">Score</th><th></th></tr></thead>
        <tbody></tbody></table></div>
    </section>
    <section id="decision" style="margin-top:16px"></section>
  </div>`;

  const tbody = root.querySelector("#plan-table tbody")!;
  const decision = root.querySelector<HTMLElement>("#decision")!;

  function render(): void {
    let ranked: Ranked[];
    try { ranked = rankOptions(incident, options, w); } catch { ranked = []; }
    const maxTotal = Math.max(...ranked.map((r) => r.total_cost));
    tbody.innerHTML = ranked.map((r) => {
      const pct = (v: number) => `${(v / maxTotal) * 100}%`;
      return `<tr class="${r.feasible ? "" : "excluded"}" data-option="${r.option.option_id}">
        <td><span class="rank-badge">${r.rank ?? "Excluded"}</span></td>
        <td><strong>${esc(r.option.label)}</strong><br><span class="small muted">${KIND[r.option.kind]}${r.distance_km !== null ? `, ${r.distance_km} km by road` : ""}${r.option.note ? `, ${esc(r.option.note)}` : ""}</span>
          ${r.reasons.length ? `<br><span class="small" style="color:var(--crit)">${r.reasons.map(esc).join("; ")}</span>` : ""}</td>
        <td class="r">${hours(r.delay_h)}</td><td class="r">${money0(r.direct_cost)}</td><td class="r">${money0(r.idle_crew_cost)}</td>
        <td class="r">${money0(r.penalty_exposure)}</td><td class="r"><strong>${money0(r.total_cost)}</strong></td>
        <td><div class="stack" role="img" aria-label="Cost mix"><span class="c-direct" style="width:${pct(r.direct_cost)}"></span><span class="c-idle" style="width:${pct(r.idle_crew_cost)}"></span><span class="c-pen" style="width:${pct(r.penalty_exposure)}"></span></div></td>
        <td class="r num">${r.feasible ? r.score.toFixed(2) : ""}</td>
        <td>${r.feasible ? `<button class="btn ${r.rank === 1 ? "primary" : ""}" data-pick="${r.option.option_id}">Select</button>` : ""}</td>
      </tr>`;
    }).join("");
    const d = store.decision;
    const chosen = d ? ranked.find((r) => r.option.option_id === d.optionId) : undefined;
    decision.innerHTML = chosen ? `<article class="panel decision" aria-live="polite"><header><h2>Decision Recorded</h2><span class="small muted" style="margin-left:auto">${d!.at} by ${esc(store.role.replace("_", " "))}</span></header>
      <div class="body"><p><strong>${esc(chosen.option.label)}</strong> selected: resume in ${hours(chosen.delay_h)}, expected total ${money0(chosen.total_cost)}.</p>
      <h3 style="margin-top:10px">Operational updates sent</h3><ul>${updatesFor(chosen).map((u) => `<li>${esc(u)}</li>`).join("")}</ul></div></article>` : "";
  }

  root.addEventListener("input", (e) => {
    const el = e.target as HTMLInputElement;
    const k = el.dataset.w as keyof Weights | undefined;
    if (!k) return;
    w[k] = Number(el.value) / 100;
    root.querySelector(`#o-${k}`)!.textContent = el.value;
    render();
  });
  root.addEventListener("click", (e) => {
    const b = (e.target as HTMLElement).closest<HTMLButtonElement>("[data-pick]");
    if (b) { store.decide(b.dataset.pick!); toast("Plan selected and updates sent"); }
  });
  const unsub = store.subscribe(render);
  render();
  return unsub;
}
