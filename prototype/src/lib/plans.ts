/**
 * TypeScript port of fleetcore.plans (weighted scoring) so the prototype can
 * re-rank live when the user moves the weight sliders. A unit test checks that
 * the default weights reproduce the Python engine's exported ranking exactly.
 */
export interface Incident {
  task_id: string;
  required_class: string;
  min_capacity: number;
  site_lat: number;
  site_lon: number;
  remaining_task_h: number;
  crew_cost_per_h: number;
  penalty_per_day: number;
  schedule_float_h: number;
  compatible_classes: string[];
}

export interface Option {
  option_id: string;
  kind: "owned_substitute" | "rental" | "repair_and_wait" | "reschedule";
  label: string;
  asset_class: string | null;
  capacity: number | null;
  lat: number | null;
  lon: number | null;
  available: boolean;
  hourly_cost: number;
  daily_rate: number;
  transport_cost: number;
  lead_time_h: number;
  hours_to_service: number | null;
  truck_route_ok: boolean;
  reliability: number;
  note: string;
}

export interface Weights { cost: number; delay: number; risk: number }

export interface Ranked {
  option: Option;
  feasible: boolean;
  reasons: string[];
  distance_km: number | null;
  delay_h: number;
  direct_cost: number;
  idle_crew_cost: number;
  penalty_exposure: number;
  total_cost: number;
  score: number;
  rank: number | null;
}

const ROAD_FACTOR = 1.3;
const LOWBED_KMH = 45;
const WORKDAY_H = 8;

// Python's round() is banker's rounding on binary floats; for 2-4 decimals of
// these magnitudes a plain half-up rounding gives the same digits in practice.
const round = (v: number, d: number): number => Math.round(v * 10 ** d) / 10 ** d;

export function haversineKm(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const r = 6371.0088;
  const p1 = (lat1 * Math.PI) / 180;
  const p2 = (lat2 * Math.PI) / 180;
  const dp = p2 - p1;
  const dl = ((lon2 - lon1) * Math.PI) / 180;
  const a = Math.sin(dp / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin(dl / 2) ** 2;
  return 2 * r * Math.asin(Math.sqrt(a));
}

function costOption(inc: Incident, o: Option): Omit<Ranked, "score" | "rank"> {
  const reasons: string[] = [];
  let distance: number | null = null;
  let travel = 0;
  if (o.lat !== null && o.lon !== null) {
    distance = haversineKm(inc.site_lat, inc.site_lon, o.lat, o.lon) * ROAD_FACTOR;
    travel = distance / LOWBED_KMH;
  }
  const delay = o.lead_time_h + travel;
  if (o.kind === "owned_substitute" || o.kind === "rental") {
    const allowed = new Set([inc.required_class, ...inc.compatible_classes]);
    if (!allowed.has(o.asset_class ?? "")) reasons.push(`class ${o.asset_class} cannot do ${inc.required_class} work`);
    if (o.capacity !== null && o.capacity < inc.min_capacity) reasons.push(`capacity ${o.capacity} below required ${inc.min_capacity}`);
    if (!o.available) reasons.push("not available in the window");
    if (o.hours_to_service !== null && o.hours_to_service < inc.remaining_task_h)
      reasons.push(`service due in ${o.hours_to_service.toFixed(0)} h, job needs ${inc.remaining_task_h.toFixed(0)} h`);
    if (!o.truck_route_ok) reasons.push("no truck-compatible route (weight/height restriction)");
  }
  const direct =
    o.kind === "rental"
      ? Math.ceil(inc.remaining_task_h / WORKDAY_H) * o.daily_rate + o.transport_cost
      : inc.remaining_task_h * o.hourly_cost + o.transport_cost;
  const idle = delay * inc.crew_cost_per_h;
  const penalty = (Math.max(0, delay - inc.schedule_float_h) / 24) * inc.penalty_per_day;
  const r = {
    option: o,
    feasible: reasons.length === 0,
    reasons,
    distance_km: distance === null ? null : round(distance, 1),
    delay_h: round(delay, 2),
    direct_cost: round(direct, 2),
    idle_crew_cost: round(idle, 2),
    penalty_exposure: round(penalty, 2),
  };
  return { ...r, total_cost: round(r.direct_cost + r.idle_crew_cost + r.penalty_exposure, 2) };
}

function minmax(v: number[]): number[] {
  const lo = Math.min(...v);
  const hi = Math.max(...v);
  return v.map((x) => (hi === lo ? 0 : (x - lo) / (hi - lo)));
}

export function rankOptions(inc: Incident, options: Option[], w: Weights): Ranked[] {
  const sum = w.cost + w.delay + w.risk;
  if (sum <= 0) throw new Error("weights must sum to a positive number");
  const n = { cost: w.cost / sum, delay: w.delay / sum, risk: w.risk / sum };
  const costed = options.map((o) => costOption(inc, o));
  const feasible = costed.filter((c) => c.feasible);
  const costN = minmax(feasible.map((c) => c.direct_cost + c.idle_crew_cost + c.penalty_exposure));
  const delayN = minmax(feasible.map((c) => c.delay_h));
  const scored = feasible.map((c, i) => ({
    ...c,
    score: round(1 - (n.cost * costN[i]! + n.delay * delayN[i]! + n.risk * (1 - c.option.reliability)), 4),
  }));
  scored.sort((a, b) => b.score - a.score || a.total_cost - b.total_cost || a.option.option_id.localeCompare(b.option.option_id));
  const ranked: Ranked[] = scored.map((c, i) => ({ ...c, rank: i + 1 }));
  for (const c of costed) if (!c.feasible) ranked.push({ ...c, score: 0, rank: null });
  return ranked;
}
