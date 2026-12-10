import * as maplibregl from "maplibre-gl";
import type { GeoJSONSource, Map as MLMap } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";
import {
  type Asset, type LngLat, type Status, assets, assetsForCustomer, classes, DAY_START,
  positionAt, projects, routes, siteById, sites, statusAt, telemetryAt, hoursToday, timeline,
} from "../data/fleet";
import { circlePolygon, distanceM } from "../lib/geo";
import { clock, esc, hours, money } from "../lib/format";
import { ATTRIBUTION, OFFLINE_STYLE, ONLINE_STYLE } from "../lib/mapstyle";
import { CUSTOMER_ID, store } from "../state";

export const STATUS_LABEL: Record<Status, string> = {
  working: "Working", idle: "Idling", off: "Engine off", maintenance: "In maintenance",
  broken_down: "Broken down", in_transit: "In transit",
};
const STATUS_COLOR: Record<Status, string> = {
  working: "#2e7d32", idle: "#b7791f", off: "#8b959d", maintenance: "#2d6a9f", broken_down: "#c3272b", in_transit: "#6b4fa0",
};

interface Filters { project: string; category: string; status: string; q: string }

function visibleAssets(): Asset[] {
  return store.role === "customer" ? assetsForCustomer(CUSTOMER_ID) : assets;
}

function matches(a: Asset, f: Filters, minute: number): boolean {
  if (f.project && a.projectId !== f.project && !(f.project === "depot" && !a.projectId)) return false;
  if (f.category && classes[a.classId]!.category !== f.category) return false;
  if (f.status && statusAt(a, minute) !== f.status) return false;
  if (f.q && !a.name.toLowerCase().includes(f.q.toLowerCase())) return false;
  return true;
}

function geofenceEvents(a: Asset, upTo: number): string[] {
  if (!a.route) return [];
  const out: string[] = [];
  let inside: string | null = null;
  for (let m = DAY_START; m <= upTo; m += 2) {
    const p = positionAt(a, m);
    const site = sites.find((s) => distanceM(p, s.center) <= s.radiusM) ?? null;
    if (site?.id !== inside) {
      if (inside) out.push(`${clock(m)} departed ${siteById.get(inside)!.name}`);
      if (site) out.push(`${clock(m)} arrived ${site.name}`);
      inside = site?.id ?? null;
    }
  }
  return out.slice(-6).reverse();
}

function sparkline(a: Asset, minute: number): string {
  const pts: number[] = [];
  for (let m = Math.max(DAY_START, minute - 120); m <= minute; m += 4) pts.push(telemetryAt(a, m).coolantC ?? 0);
  if (pts.length < 2) return "";
  const lo = 20, hi = 115;
  const w = 300, h = 64;
  const xy = pts.map((v, i) => `${((i / (pts.length - 1)) * w).toFixed(1)},${(h - ((v - lo) / (hi - lo)) * h).toFixed(1)}`);
  const limitY = h - ((105 - lo) / (hi - lo)) * h;
  return `<svg class="sparkline" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" role="img" aria-label="Coolant temperature, last two hours">
    <line x1="0" x2="${w}" y1="${limitY}" y2="${limitY}" stroke="#c3272b" stroke-dasharray="4 3" stroke-width="1"/>
    <polyline fill="none" stroke="#1d252c" stroke-width="2" points="${xy.join(" ")}"/></svg>`;
}

function gauge(label: string, v: number | null, unit: string, warn = false): string {
  const val = v === null ? `<span class="v na">n/a</span>` : `<span class="v ${warn ? "warn" : ""}">${v}${unit}</span>`;
  return `<div>${val}<span class="small muted">${label}</span></div>`;
}

function detailHtml(a: Asset, minute: number): string {
  const st = statusAt(a, minute);
  const t = telemetryAt(a, minute);
  const h = hoursToday(a, minute);
  const cls = classes[a.classId]!;
  const engineH = h.productive + h.idle;
  const total = Math.max(h.productive + h.idle + h.off, 0.01);
  const site = siteById.get(a.siteId)!;
  const project = projects.find((p) => p.id === a.projectId);
  const tl = timeline(a, DAY_START, Math.max(minute, DAY_START + 5), 10)
    .map((s) => `<span style="background:${STATUS_COLOR[s.status]}" title="${clock(s.minute)} ${STATUS_LABEL[s.status]}"></span>`).join("");
  const alerts = store.alerts.filter((x) => x.assetId === a.id && x.status !== "resolved");
  const events = geofenceEvents(a, minute);
  return `
  <header class="panel-head" style="padding:14px;border-bottom:1px solid var(--line)">
    <h2>${esc(a.name)}</h2>
    <p class="small muted">${esc(cls.label)} at ${esc(site.name)}${project ? ` (${project.id})` : ""}</p>
    <div class="btn-row" style="margin-top:8px">
      <span class="chip"><span class="dot st-${st}"></span>${STATUS_LABEL[st]}</span>
      <span class="chip">${a.ownership.replace("_", " ")}</span>
      <button class="btn small" data-close aria-label="Close asset details">Close</button>
    </div>
  </header>
  <div class="body">
    ${cls.engine ? `<section aria-label="Live telemetry">
      <h3>Telemetry at ${clock(minute)}</h3>
      <div class="gauges" style="margin-top:6px">
        ${gauge("Engine speed", t.rpm, " rpm")}
        ${gauge("Coolant", t.coolantC, " °C", (t.coolantC ?? 0) >= 105)}
        ${gauge("Fuel level", t.fuelPct, "%", (t.fuelPct ?? 100) < 15)}
        ${gauge("Engine load", t.loadPct, "%")}
        ${gauge("Supply voltage", t.voltage, " V")}
        ${gauge("Speed", t.speedKmh, " km/h")}
      </div>
    </section>
    <section aria-label="Engine hours today">
      <h3>Engine hours today</h3>
      <div class="bar" style="margin:6px 0" role="img" aria-label="Productive ${hours(h.productive)}, idle ${hours(h.idle)}">
        <span style="width:${(h.productive / total) * 100}%;background:var(--ok)"></span>
        <span style="width:${(h.idle / total) * 100}%;background:var(--idle)"></span>
      </div>
      <dl class="kv">
        <dt>Productive</dt><dd>${hours(h.productive)}</dd>
        <dt>Idle</dt><dd>${hours(h.idle)} (${engineH ? Math.round((h.idle / engineH) * 100) : 0}% of engine time)</dd>
        <dt>Idle cost</dt><dd>${money(h.idle * a.idleCostPerH)} at €${a.idleCostPerH}/h</dd>
        <dt>Engine hour meter</dt><dd>${(a.meterStart + engineH).toFixed(1)} h (SPN 247)</dd>
      </dl>
    </section>
    <section aria-label="Coolant trend"><h3>Coolant, last 2 h</h3>${sparkline(a, minute)}<p class="small muted">Dashed line: 105 °C alert threshold</p></section>`
    : `<section><p class="small">No engine. Location from ${esc(a.device)}; last seen at ${esc(site.name)}.</p></section>`}
    <section aria-label="Day timeline"><h3>Day so far</h3><div class="timeline" style="margin-top:6px">${tl}</div>
      <p class="small muted">06:00 to ${clock(minute)}, 10-minute slots</p></section>
    ${a.id === "EX-07" && minute >= (a.breakdownAt ?? 9999) ? `<section class="callout"><h3>Active fault (DM1)</h3>
      <p class="small">Red stop lamp on. SPN 110 engine coolant temperature, FMI 0 data valid but above normal operating range (most severe), occurrence 1.</p></section>` : ""}
    ${events.length ? `<section><h3>Geofence events</h3><ul class="events">${events.map((e) => `<li>${esc(e)}</li>`).join("")}</ul></section>` : ""}
    ${alerts.length ? `<section><h3>Open alerts</h3><ul class="events">${alerts.map((x) => `<li><a href="#/alerts?id=${x.id}">${esc(x.title)}</a></li>`).join("")}</ul></section>` : ""}
    <section><dl class="kv"><dt>Device</dt><dd>${esc(a.device)}</dd><dt>Internal rate</dt><dd>€${a.hourlyCost}/h</dd></dl></section>
  </div>`;
}

const ROUTES_CREDIT = 'Routes: <a href="https://project-osrm.org" target="_blank" rel="noopener">OSRM</a>';

// Bundlers rename assets, so point MapLibre at the emitted worker file explicitly.
maplibregl.setWorkerUrl(workerUrl);

export function renderMap(root: HTMLElement): () => void {
  const params = new URLSearchParams(location.hash.split("?")[1] ?? "");
  const filters: Filters = { project: "", category: "", status: "", q: "" };
  let selected: string | null = params.get("asset");
  let minute = store.minute;
  let playing = false;
  let speed = 300; // sim seconds per real second
  let mode: "live" | "playback" = "live";
  const categories = [...new Set(Object.values(classes).map((c) => c.category))];
  const projOptions = store.role === "customer" ? projects.filter((p) => p.customerId === CUSTOMER_ID) : projects;

  root.innerHTML = `
  <div class="mapview ${selected ? "" : "no-detail"}">
    <aside class="side" aria-label="Assets">
      <div class="filters">
        <h1 style="font-size:var(--step-1)">Live Map</h1>
        <label class="sr-only" for="f-q">Search assets</label>
        <input id="f-q" type="search" placeholder="Search by fleet number or name" />
        <div class="row">
          <label><span class="sr-only">Project</span><select id="f-project"><option value="">All projects</option>
            ${projOptions.map((p) => `<option value="${p.id}">${p.id} ${esc(p.name)}</option>`).join("")}
            ${store.role === "customer" ? "" : `<option value="depot">Depot</option>`}</select></label>
          <label><span class="sr-only">Asset class</span><select id="f-cat"><option value="">All classes</option>
            ${categories.map((c) => `<option>${esc(c)}</option>`).join("")}</select></label>
        </div>
        <label><span class="sr-only">Status</span><select id="f-status"><option value="">Any status</option>
          ${Object.entries(STATUS_LABEL).map(([k, v]) => `<option value="${k}">${v}</option>`).join("")}</select></label>
        <p class="small muted" id="f-count" aria-live="polite"></p>
      </div>
      <ul class="asset-list" id="asset-list"></ul>
    </aside>
    <div class="map-wrap">
      <div id="map" role="region" aria-label="Fleet map"></div>
      <div class="legend" aria-label="Legend">
        ${(Object.keys(STATUS_LABEL) as Status[]).map((s) => `<label><span class="dot st-${s}"></span>${STATUS_LABEL[s]}</label>`).join("")}
      </div>
      <div class="playback" aria-label="Playback controls">
        <button class="btn" id="pb-play" aria-label="Play route playback">Play</button>
        <span class="sim-clock num" id="pb-clock" aria-live="off"></span>
        <label><span class="sr-only">Time of day</span><input id="pb-range" type="range" min="${DAY_START}" max="${Math.ceil(store.minute)}" step="1" value="${minute}"></label>
        <label class="speed small"><span class="sr-only">Playback speed</span><select id="pb-speed">
          <option value="60">1 min/s</option><option value="300" selected>5 min/s</option><option value="900">15 min/s</option></select></label>
        <button class="btn mode" id="pb-live">Back to Live</button>
      </div>
    </div>
    <aside class="detail" id="detail" aria-label="Asset details" ${selected ? "" : "hidden"}></aside>
  </div>`;

  const $ = <T extends HTMLElement>(sel: string) => root.querySelector(sel) as T;
  const list = $<HTMLUListElement>("#asset-list");
  const detail = $<HTMLElement>("#detail");
  const range = $<HTMLInputElement>("#pb-range");

  const offline = new URLSearchParams(location.search).has("offline");
  const map: MLMap = new maplibregl.Map({
    container: $("#map"),
    style: offline ? OFFLINE_STYLE : ONLINE_STYLE,
    center: [19.15, 47.495],
    zoom: 10.8,
    attributionControl: false,
    fadeDuration: 0,
  });
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
  map.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-right");
  // Tile attribution comes from the style itself; the offline style credits OSM via routes.
  map.addControl(new maplibregl.AttributionControl({ compact: true, customAttribution: offline ? [ATTRIBUTION, ROUTES_CREDIT] : [ROUTES_CREDIT] }));
  map.once("idle", () => root.querySelector(".maplibregl-ctrl-attrib")?.classList.remove("maplibregl-compact-show"));
  (window as unknown as { __fleetMap: MLMap }).__fleetMap = map;

  const fleetGeo = () => ({
    type: "FeatureCollection" as const,
    features: visibleAssets().filter((a) => matches(a, filters, minute)).map((a) => ({
      type: "Feature" as const,
      properties: { id: a.id, status: statusAt(a, minute), selected: a.id === selected ? 1 : 0 },
      geometry: { type: "Point" as const, coordinates: positionAt(a, minute) },
    })),
  });

  const trailGeo = () => {
    const a = selected ? visibleAssets().find((x) => x.id === selected) : undefined;
    const coords: LngLat[] = [];
    if (a?.route) for (let m = Math.max(DAY_START, minute - 90); m <= minute; m += 1) coords.push(positionAt(a, m));
    return { type: "Feature" as const, properties: {}, geometry: { type: "LineString" as const, coordinates: coords.length > 1 ? coords : [] } };
  };

  function addLayers(): void {
    if (map.getSource("fleet")) return;
    map.addSource("sites", {
      type: "geojson",
      data: { type: "FeatureCollection", features: sites.map((s) => ({ type: "Feature", properties: { name: s.name, kind: s.kind }, geometry: { type: "Polygon", coordinates: [circlePolygon(s.center, s.radiusM)] } })) },
    });
    map.addSource("routes", {
      type: "geojson",
      data: { type: "FeatureCollection", features: Object.entries(routes).filter(([k]) => k !== "R5").map(([k, r]) => ({ type: "Feature", properties: { id: k }, geometry: { type: "LineString", coordinates: r.coordinates } })) },
    });
    map.addSource("trail", { type: "geojson", data: trailGeo() });
    map.addSource("fleet", { type: "geojson", data: fleetGeo(), cluster: true, clusterRadius: 36, clusterMaxZoom: 13 });
    map.addLayer({ id: "site-fill", type: "fill", source: "sites", paint: { "fill-color": ["match", ["get", "kind"], "depot", "#2d6a9f", "#f2b705"], "fill-opacity": 0.14 } });
    map.addLayer({ id: "site-line", type: "line", source: "sites", paint: { "line-color": ["match", ["get", "kind"], "depot", "#2d6a9f", "#9a7400"], "line-width": 2, "line-dasharray": [3, 2] } });
    map.addLayer({ id: "route-line", type: "line", source: "routes", paint: { "line-color": "#6b4fa0", "line-width": 2, "line-opacity": 0.45 } });
    map.addLayer({ id: "trail-line", type: "line", source: "trail", paint: { "line-color": "#1d252c", "line-width": 4, "line-opacity": 0.8 } });
    map.addLayer({ id: "clusters", type: "circle", source: "fleet", filter: ["has", "point_count"],
      paint: { "circle-color": "#1d252c", "circle-radius": ["step", ["get", "point_count"], 15, 5, 19, 10, 24], "circle-stroke-color": "#f2b705", "circle-stroke-width": 3 } });
    map.addLayer({ id: "points", type: "circle", source: "fleet", filter: ["!", ["has", "point_count"]],
      paint: {
        "circle-color": ["match", ["get", "status"], ...Object.entries(STATUS_COLOR).flat(), "#8b959d"] as never,
        "circle-radius": ["case", ["==", ["get", "selected"], 1], 10, 7],
        "circle-stroke-color": ["case", ["==", ["get", "selected"], 1], "#f2b705", "#ffffff"],
        "circle-stroke-width": ["case", ["==", ["get", "selected"], 1], 4, 2],
      } });
    if (!offline) {
      map.addLayer({ id: "cluster-count", type: "symbol", source: "fleet", filter: ["has", "point_count"],
        layout: { "text-field": ["get", "point_count_abbreviated"], "text-font": ["Noto Sans Bold"], "text-size": 13, "text-allow-overlap": true },
        paint: { "text-color": "#ffffff" } });
      map.addLayer({ id: "point-label", type: "symbol", source: "fleet", filter: ["!", ["has", "point_count"]], minzoom: 12.5,
        layout: { "text-field": ["get", "id"], "text-font": ["Noto Sans Regular"], "text-size": 12, "text-offset": [0, 1.3], "text-anchor": "top" },
        paint: { "text-color": "#1d252c", "text-halo-color": "#ffffff", "text-halo-width": 1.5 } });
      map.addLayer({ id: "site-label", type: "symbol", source: "sites", minzoom: 10,
        layout: { "text-field": ["get", "name"], "text-font": ["Noto Sans Bold"], "text-size": 13, "text-offset": [0, -2.2] },
        paint: { "text-color": "#5c4500", "text-halo-color": "#ffffff", "text-halo-width": 2 } });
    }
    map.on("click", "clusters", async (e) => {
      const f = e.features?.[0];
      if (!f) return;
      const src = map.getSource("fleet") as GeoJSONSource;
      const zoom = await src.getClusterExpansionZoom(f.properties!.cluster_id as number);
      map.easeTo({ center: (f.geometry as unknown as { coordinates: LngLat }).coordinates, zoom });
    });
    map.on("click", "points", (e) => {
      const id = e.features?.[0]?.properties?.id as string | undefined;
      if (id) select(id);
    });
    for (const layer of ["clusters", "points"]) {
      map.on("mouseenter", layer, () => (map.getCanvas().style.cursor = "pointer"));
      map.on("mouseleave", layer, () => (map.getCanvas().style.cursor = ""));
    }
    root.querySelector(".map-wrap")!.setAttribute("data-ready", "1");
  }

  map.on("load", addLayers);
  // Frame all sites on any screen size, clear of the legend and playback bar.
  const narrow = window.matchMedia("(max-width: 760px)").matches;
  const lons = sites.map((s) => s.center[0]);
  const lats = sites.map((s) => s.center[1]);
  if (!selected) map.fitBounds([[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]], { padding: narrow ? { top: 50, bottom: 90, left: 40, right: 50 } : { top: 60, bottom: 120, left: 200, right: 70 }, duration: 0 });
  // If the free tile service is unreachable, fall back to the bundled offline style.
  const fallback = window.setTimeout(() => {
    if (!map.isStyleLoaded()) {
      map.setStyle(OFFLINE_STYLE);
      map.once("styledata", addLayers);
    }
  }, 8000);

  function renderList(): void {
    const vis = visibleAssets().filter((a) => matches(a, filters, minute));
    $("#f-count").textContent = `${vis.length} of ${visibleAssets().length} assets`;
    list.innerHTML = vis.map((a) => {
      const st = statusAt(a, minute);
      return `<li><button data-asset="${a.id}" aria-pressed="${a.id === selected}">
        <span class="dot st-${st}" aria-hidden="true"></span><strong>${esc(a.name)}</strong>
        <span class="small muted">${a.projectId ?? "Depot"}</span>
        <span class="sub">${STATUS_LABEL[st]}, ${esc(classes[a.classId]!.category)}${a.ownership !== "owned" ? `, ${a.ownership.replace("_", " ")}` : ""}</span>
      </button></li>`;
    }).join("");
  }

  function renderDetail(): void {
    const a = selected ? visibleAssets().find((x) => x.id === selected) : undefined;
    root.querySelector(".mapview")!.classList.toggle("no-detail", !a);
    detail.hidden = !a;
    detail.innerHTML = a ? detailHtml(a, minute) : "";
    map.resize();
  }

  function update(full = true): void {
    $("#pb-clock").textContent = clock(minute);
    range.max = String(Math.ceil(store.minute));
    range.value = String(Math.floor(minute));
    ($("#pb-live") as HTMLButtonElement).disabled = mode === "live";
    const src = map.getSource("fleet") as GeoJSONSource | undefined;
    src?.setData(fleetGeo());
    (map.getSource("trail") as GeoJSONSource | undefined)?.setData(trailGeo());
    if (full) { renderList(); renderDetail(); }
  }

  function select(id: string | null): void {
    selected = id;
    if (id) {
      const a = assets.find((x) => x.id === id);
      if (a) map.easeTo({ center: positionAt(a, minute), zoom: Math.max(map.getZoom(), 13.5) });
    }
    update();
  }

  list.addEventListener("click", (e) => {
    const b = (e.target as HTMLElement).closest<HTMLButtonElement>("[data-asset]");
    if (b) select(b.dataset.asset!);
  });
  detail.addEventListener("click", (e) => {
    if ((e.target as HTMLElement).closest("[data-close]")) select(null);
  });
  $<HTMLInputElement>("#f-q").addEventListener("input", (e) => { filters.q = (e.target as HTMLInputElement).value; update(); });
  $<HTMLSelectElement>("#f-project").addEventListener("change", (e) => { filters.project = (e.target as HTMLSelectElement).value; update(); });
  $<HTMLSelectElement>("#f-cat").addEventListener("change", (e) => { filters.category = (e.target as HTMLSelectElement).value; update(); });
  $<HTMLSelectElement>("#f-status").addEventListener("change", (e) => { filters.status = (e.target as HTMLSelectElement).value; update(); });
  range.addEventListener("input", () => { mode = "playback"; playing = false; minute = Number(range.value); setPlayLabel(); update(); });
  $<HTMLSelectElement>("#pb-speed").addEventListener("change", (e) => { speed = Number((e.target as HTMLSelectElement).value); });
  const setPlayLabel = () => { $("#pb-play").textContent = playing ? "Pause" : "Play"; };
  $("#pb-play").addEventListener("click", () => {
    if (!playing && minute >= store.minute - 1) minute = DAY_START;
    mode = "playback";
    playing = !playing;
    setPlayLabel();
    update();
  });
  $("#pb-live").addEventListener("click", () => { mode = "live"; playing = false; minute = store.minute; setPlayLabel(); update(); });

  // Live: positions refresh every 5 s (the platform's target update rate).
  const live = window.setInterval(() => {
    if (mode === "live") { minute = store.minute; update(); }
  }, 5000);
  let last = performance.now();
  let raf = 0;
  let acc = 0;
  const loop = (t: number) => {
    const dt = (t - last) / 1000;
    last = t;
    if (playing) {
      minute = Math.min(store.minute, minute + (dt * speed) / 60);
      acc += dt;
      const full = acc > 0.5;
      if (full) acc = 0;
      update(full);
      if (minute >= store.minute) { playing = false; mode = "live"; setPlayLabel(); update(); }
    }
    raf = requestAnimationFrame(loop);
  };
  raf = requestAnimationFrame(loop);

  update();
  if (selected) select(selected);
  return () => {
    window.clearInterval(live);
    window.clearTimeout(fallback);
    cancelAnimationFrame(raf);
    map.remove();
  };
}
