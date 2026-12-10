/**
 * Synthetic fleet: projects, sites, assets and a deterministic simulation of one
 * working day (06:00-18:00). Nothing here describes a real company or machine.
 */
import routesJson from "./routes.json";
import { hashSeed, mulberry32 } from "../lib/rng";

export type Status = "working" | "idle" | "off" | "maintenance" | "broken_down" | "in_transit";
export type Ownership = "owned" | "rented_in" | "rented_out";
export type LngLat = [number, number];

export interface Customer { id: string; name: string }
export interface Project { id: string; name: string; customerId: string; siteId: string; penaltyPerDay: number }
export interface Site { id: string; name: string; projectId: string | null; center: LngLat; radiusM: number; kind: "project" | "depot" }

export interface AssetClass { id: string; label: string; category: string; engine: boolean; utilisation: number }

export interface Asset {
  id: string;
  name: string;
  classId: string;
  ownership: Ownership;
  projectId: string | null;
  siteId: string;
  route?: string; // mobile assets drive a route back and forth
  device: string;
  hourlyCost: number;
  idleCostPerH: number;
  meterStart: number; // engine hours at 06:00
  fixed?: Status; // e.g. maintenance for the whole day
  breakdownAt?: number; // minutes since midnight
  customerId?: string; // rented out to
}

export const DAY_START = 6 * 60;
export const DAY_END = 18 * 60;
export const NOW = 10 * 60 + 30; // "current" time of the synthetic day
export const SIM_DATE = "2026-03-09";

export const customers: Customer[] = [
  { id: "C-01", name: "Northgate Developments (synthetic)" },
  { id: "C-02", name: "Municipal Roads Agency (synthetic)" },
];

export const sites: Site[] = [
  { id: "S-RIV", name: "Riverside Trench", projectId: "P-12", center: [19.065, 47.447], radiusM: 320, kind: "project" },
  { id: "S-BRG", name: "Ring Road Bridge", projectId: "P-07", center: [19.18, 47.43], radiusM: 380, kind: "project" },
  { id: "S-LOG", name: "Logistics Park", projectId: "P-21", center: [19.26, 47.45], radiusM: 450, kind: "project" },
  { id: "S-DEP", name: "Depot North", projectId: null, center: [19.105, 47.565], radiusM: 220, kind: "depot" },
];

export const projects: Project[] = [
  { id: "P-12", name: "Riverside Trench", customerId: "C-02", siteId: "S-RIV", penaltyPerDay: 3000 },
  { id: "P-07", name: "Ring Road Bridge", customerId: "C-02", siteId: "S-BRG", penaltyPerDay: 5000 },
  { id: "P-21", name: "Logistics Park", customerId: "C-01", siteId: "S-LOG", penaltyPerDay: 2000 },
];

export const classes: Record<string, AssetClass> = {
  excavator: { id: "excavator", label: "Crawler excavator", category: "Earthmoving", engine: true, utilisation: 0.7 },
  loader: { id: "loader", label: "Wheel loader", category: "Earthmoving", engine: true, utilisation: 0.55 },
  dozer: { id: "dozer", label: "Dozer", category: "Earthmoving", engine: true, utilisation: 0.6 },
  roller: { id: "roller", label: "Roller", category: "Earthmoving", engine: true, utilisation: 0.5 },
  crane: { id: "crane", label: "Mobile crane", category: "Lifting", engine: true, utilisation: 0.45 },
  truck: { id: "truck", label: "Dump truck", category: "Vehicles", engine: true, utilisation: 0.8 },
  mixer: { id: "mixer", label: "Concrete mixer", category: "Vehicles", engine: true, utilisation: 0.8 },
  lowbed: { id: "lowbed", label: "Lowbed tractor", category: "Vehicles", engine: true, utilisation: 0.6 },
  pickup: { id: "pickup", label: "Pickup", category: "Vehicles", engine: true, utilisation: 0.4 },
  generator: { id: "generator", label: "Generator", category: "Power", engine: true, utilisation: 0.85 },
  light: { id: "light", label: "Light tower", category: "Power", engine: true, utilisation: 0.2 },
  trailer: { id: "trailer", label: "Trailer", category: "Trailers", engine: false, utilisation: 0 },
  attachment: { id: "attachment", label: "Attachment", category: "Attachments & tools", engine: false, utilisation: 0 },
  tool: { id: "tool", label: "Portable tool", category: "Attachments & tools", engine: false, utilisation: 0 },
};

const CAN = "GPS + CAN/J1939 tracker";
const OBD = "GPS + OBD-II tracker";
const AEMP = "OEM telematics (AEMP 2.0 API)";
const BLE = "BLE tag (seen by nearby trackers / phones)";
const BAT = "Battery GPS tracker (4 fixes/day)";

type Row = [string, string, string, Ownership, string, Partial<Asset>?];
// id, name, class, ownership, site, extras
const rows: Row[] = [
  ["EX-07", "EX-07 22 t excavator", "excavator", "owned", "S-RIV", { breakdownAt: 9 * 60 + 42, device: CAN, hourlyCost: 68, idleCostPerH: 38 }],
  ["EX-09", "EX-09 14 t excavator", "excavator", "owned", "S-RIV", { device: CAN, hourlyCost: 52 }],
  ["LD-03", "LD-03 wheel loader", "loader", "owned", "S-RIV", { device: CAN, idleCostPerH: 31 }],
  ["DZ-01", "DZ-01 dozer", "dozer", "owned", "S-RIV", { device: AEMP }],
  ["RL-02", "RL-02 tandem roller", "roller", "rented_in", "S-RIV", { device: CAN }],
  ["TR-14", "TR-14 4-axle tipper", "truck", "owned", "S-RIV", { route: "R1", device: CAN }],
  ["TR-15", "TR-15 4-axle tipper", "truck", "owned", "S-RIV", { route: "R1", device: CAN }],
  ["GN-01", "GN-01 60 kVA generator", "generator", "owned", "S-RIV", { device: CAN }],
  ["LT-01", "LT-01 light tower", "light", "owned", "S-RIV", { device: BAT }],
  ["LT-02", "LT-02 light tower", "light", "owned", "S-RIV", { device: BAT }],
  ["PK-04", "PK-04 site pickup", "pickup", "owned", "S-RIV", { route: "R3", device: OBD }],
  ["AT-21", "AT-21 hydraulic breaker", "attachment", "owned", "S-RIV", { device: BLE }],
  ["AT-22", "AT-22 ditching bucket", "attachment", "owned", "S-RIV", { device: BLE }],
  ["CR-01", "CR-01 60 t mobile crane", "crane", "owned", "S-BRG", { device: CAN, hourlyCost: 140, idleCostPerH: 55 }],
  ["CR-02", "CR-02 90 t crawler crane", "crane", "rented_in", "S-BRG", { device: AEMP, hourlyCost: 190, idleCostPerH: 70 }],
  ["EX-03", "EX-03 21 t excavator", "excavator", "owned", "S-BRG", { device: CAN }],
  ["TR-21", "TR-21 tipper", "truck", "owned", "S-BRG", { route: "R2", device: CAN }],
  ["PK-01", "PK-01 pickup", "pickup", "owned", "S-BRG", { route: "R2", device: OBD }],
  ["LT-04", "LT-04 light tower", "light", "owned", "S-BRG", { device: BAT }],
  ["LT-05", "LT-05 light tower", "light", "rented_in", "S-BRG", { device: BAT }],
  ["GN-04", "GN-04 20 kVA generator", "generator", "owned", "S-BRG", { device: CAN }],
  ["EX-12", "EX-12 22 t excavator", "excavator", "rented_in", "S-LOG", { device: AEMP, hourlyCost: 80, idleCostPerH: 38 }],
  ["EX-20", "EX-20 22 t excavator", "excavator", "rented_out", "S-LOG", { device: CAN, customerId: "C-01" }],
  ["LD-05", "LD-05 wheel loader", "loader", "owned", "S-LOG", { device: CAN }],
  ["DZ-02", "DZ-02 dozer", "dozer", "rented_out", "S-LOG", { device: AEMP, customerId: "C-01" }],
  ["RL-04", "RL-04 padfoot roller", "roller", "owned", "S-LOG", { device: CAN }],
  ["GN-02", "GN-02 100 kVA generator", "generator", "owned", "S-LOG", { device: CAN }],
  ["TR-31", "TR-31 tipper", "truck", "owned", "S-LOG", { route: "R4", device: CAN }],
  ["MX-01", "MX-01 concrete mixer", "mixer", "owned", "S-LOG", { route: "R4", device: CAN }],
  ["LT-06", "LT-06 light tower", "light", "owned", "S-LOG", { device: BAT }],
  ["TL-01", "TL-01 site trailer", "trailer", "owned", "S-LOG", { device: BAT }],
  ["EX-11", "EX-11 23 t excavator", "excavator", "owned", "S-DEP", { device: CAN, fixed: "off" }],
  ["LD-07", "LD-07 wheel loader", "loader", "owned", "S-DEP", { device: CAN, fixed: "maintenance" }],
  ["TR-40", "TR-40 lowbed tractor", "lowbed", "owned", "S-DEP", { device: CAN, fixed: "off" }],
  ["TL-02", "TL-02 lowbed trailer", "trailer", "owned", "S-DEP", { device: BAT }],
  ["PK-02", "PK-02 pickup", "pickup", "owned", "S-DEP", { device: OBD, fixed: "off" }],
  ["GN-03", "GN-03 60 kVA generator", "generator", "owned", "S-DEP", { device: CAN, fixed: "off" }],
  ["PC-01", "PC-01 plate compactor", "tool", "owned", "S-DEP", { device: BLE }],
  ["PC-02", "PC-02 plate compactor", "tool", "owned", "S-RIV", { device: BLE }],
  ["WX-02", "WX-02 18 t wheeled excavator", "excavator", "owned", "S-RIV", { device: CAN }],
];

export const assets: Asset[] = rows.map(([id, name, classId, ownership, siteId, extra]) => {
  const rng = mulberry32(hashSeed(id));
  const site = sites.find((s) => s.id === siteId)!;
  return {
    id,
    name,
    classId,
    ownership,
    siteId,
    projectId: site.projectId,
    device: CAN,
    hourlyCost: Math.round(30 + rng() * 60),
    idleCostPerH: Math.round(12 + rng() * 20),
    meterStart: Math.round(800 + rng() * 9000),
    ...extra,
  };
});

export const assetById = new Map(assets.map((a) => [a.id, a]));
export const siteById = new Map(sites.map((s) => [s.id, s]));
export const projectById = new Map(projects.map((p) => [p.id, p]));

interface Route { from: string; to: string; distance_km: number; duration_min: number; coordinates: LngLat[] }
export const routes = routesJson.routes as unknown as Record<string, Route>;
export const routeAttribution = routesJson.attribution;

// ------------------------------------------------------------------ simulation

const SLOT = 10; // minutes

/** Engine state of a stationary machine in a 10-minute slot (deterministic). */
function slotState(a: Asset, minute: number): Status {
  const cls = classes[a.classId]!;
  if (!cls.engine) return "off";
  if (a.fixed) return a.fixed;
  if (a.breakdownAt !== undefined && minute >= a.breakdownAt) return "broken_down";
  if (minute < 7 * 60 || minute >= 17 * 60) return "off";
  if (minute >= 12 * 60 && minute < 12 * 60 + 30) return a.classId === "generator" ? "working" : "off";
  if (a.classId === "light") return minute < 7 * 60 + 40 ? "working" : "off";
  if (a.id === "EX-12") return minute % 60 < 40 ? "idle" : "off"; // rented-in, mostly idle
  const slot = Math.floor(minute / SLOT);
  const r = mulberry32(hashSeed(`${a.id}:${slot}`))();
  if (r < cls.utilisation) return "working";
  if (r < cls.utilisation + (1 - cls.utilisation) * 0.6) return "idle";
  return "off";
}

interface RoutePhase { status: Status; progress: number; forward: boolean }

/** Mobile assets: drive A->B, dwell 15 min, drive back, dwell 15 min. */
function routePhase(a: Asset, minute: number): RoutePhase {
  const r = routes[a.route!]!;
  const drive = r.duration_min * 1.25; // trucks are slower than the car profile
  const dwell = 15;
  const cycle = 2 * (drive + dwell);
  const offset = mulberry32(hashSeed(a.id))() * cycle;
  if (minute < 6 * 60 + 30 || minute >= 17 * 60 + 30) return { status: "off", progress: 0, forward: true };
  const t = (minute - DAY_START + offset) % cycle;
  if (t < drive) return { status: "in_transit", progress: t / drive, forward: true };
  if (t < drive + dwell) return { status: "working", progress: 1, forward: true };
  if (t < 2 * drive + dwell) return { status: "in_transit", progress: (t - drive - dwell) / drive, forward: false };
  return { status: "idle", progress: 1, forward: false };
}

export function statusAt(a: Asset, minute: number): Status {
  return a.route && !a.fixed ? routePhase(a, minute).status : slotState(a, minute);
}

const METERS_PER_DEG_LAT = 111_320;

function along(coords: LngLat[], f: number): LngLat {
  const seg: number[] = [];
  let total = 0;
  for (let i = 1; i < coords.length; i++) {
    const [x0, y0] = coords[i - 1]!;
    const [x1, y1] = coords[i]!;
    const d = Math.hypot((x1 - x0) * Math.cos((y0 * Math.PI) / 180), y1 - y0);
    seg.push(d);
    total += d;
  }
  let target = Math.min(Math.max(f, 0), 1) * total;
  for (let i = 0; i < seg.length; i++) {
    if (target <= seg[i]! || i === seg.length - 1) {
      const k = seg[i]! === 0 ? 0 : target / seg[i]!;
      const [x0, y0] = coords[i]!;
      const [x1, y1] = coords[i + 1]!;
      return [x0 + (x1 - x0) * k, y0 + (y1 - y0) * k];
    }
    target -= seg[i]!;
  }
  return coords[coords.length - 1]!;
}

/** Minutes the asset has spent working since 06:00 (drives on-site movement). */
function workMinutes(a: Asset, minute: number): number {
  let n = 0;
  for (let m = DAY_START; m < minute; m += 5) if (statusAt(a, m) === "working") n += 5;
  return n;
}

export function positionAt(a: Asset, minute: number): LngLat {
  if (a.route && !a.fixed) {
    const p = routePhase(a, minute);
    const r = routes[a.route]!;
    if (p.status === "off") return jitter(a, siteCenterFor(a, r.from), 0);
    const f = p.forward ? p.progress : 1 - p.progress;
    return along(r.coordinates, f);
  }
  const site = siteById.get(a.siteId)!;
  return jitter(a, site.center, workMinutes(a, minute));
}

function siteCenterFor(a: Asset, key: string): LngLat {
  const map: Record<string, string> = { riverside: "S-RIV", logistics: "S-LOG", depot: "S-DEP", bridge: "S-BRG" };
  return siteById.get(map[key] ?? a.siteId)?.center ?? siteById.get(a.siteId)!.center;
}

function jitter(a: Asset, center: LngLat, workMin: number): LngLat {
  const rng = mulberry32(hashSeed(`pos:${a.id}`));
  const site = siteById.get(a.siteId)!;
  const radius = site.radiusM * (0.2 + rng() * 0.6);
  const theta = rng() * Math.PI * 2 + workMin * 0.01; // creeps around while working
  const dy = (radius * Math.sin(theta)) / METERS_PER_DEG_LAT;
  const dx = (radius * Math.cos(theta)) / (METERS_PER_DEG_LAT * Math.cos((center[1] * Math.PI) / 180));
  return [center[0] + dx, center[1] + dy];
}

export interface Telemetry {
  rpm: number | null;
  coolantC: number | null;
  fuelPct: number | null;
  voltage: number;
  loadPct: number | null;
  speedKmh: number;
}

export function telemetryAt(a: Asset, minute: number): Telemetry {
  const st = statusAt(a, minute);
  const cls = classes[a.classId]!;
  const rng = mulberry32(hashSeed(`${a.id}:${Math.floor(minute)}`));
  if (!cls.engine) return { rpm: null, coolantC: null, fuelPct: null, voltage: 3.6, loadPct: null, speedKmh: 0 };
  const running = st === "working" || st === "idle" || st === "in_transit";
  const hot = a.breakdownAt !== undefined && minute >= a.breakdownAt - 12 && minute < a.breakdownAt;
  const baseFuel = 92 - ((minute - DAY_START) / (DAY_END - DAY_START)) * 45 * cls.utilisation;
  return {
    rpm: running ? Math.round(st === "idle" ? 720 + rng() * 60 : 1550 + rng() * 350) : 0,
    coolantC: hot ? Math.round(98 + (minute - (a.breakdownAt! - 12)) * 1.1) : running ? Math.round(84 + rng() * 6) : Math.round(30 + rng() * 10),
    fuelPct: a.id === "GN-02" && minute >= 9 * 60 + 55 ? Math.max(0, Math.round(baseFuel - 38)) : Math.round(baseFuel),
    voltage: running ? +(27.6 + rng() * 0.6).toFixed(1) : +(24.6 + rng() * 0.4).toFixed(1),
    loadPct: running ? Math.round(st === "working" ? 55 + rng() * 35 : 8 + rng() * 8) : 0,
    speedKmh: st === "in_transit" ? Math.round(28 + rng() * 30) : 0,
  };
}

export interface HoursToday { productive: number; idle: number; off: number }

/** Productive/idle split since 06:00 using the same rule shape as fleetcore.hours. */
export function hoursToday(a: Asset, minute: number): HoursToday {
  const out = { productive: 0, idle: 0, off: 0 };
  for (let m = DAY_START; m < minute; m++) {
    const st = statusAt(a, m);
    if (st === "working" || st === "in_transit") out.productive += 1 / 60;
    else if (st === "idle") out.idle += 1 / 60;
    else out.off += 1 / 60;
  }
  return out;
}

export function timeline(a: Asset, from: number, to: number, step = 5): { minute: number; status: Status }[] {
  const out = [];
  for (let m = from; m < to; m += step) out.push({ minute: m, status: statusAt(a, m) });
  return out;
}

export function assetsForCustomer(customerId: string): Asset[] {
  const projectIds = new Set(projects.filter((p) => p.customerId === customerId).map((p) => p.id));
  return assets.filter((a) => a.customerId === customerId || (a.ownership === "rented_out" && a.projectId && projectIds.has(a.projectId)));
}
