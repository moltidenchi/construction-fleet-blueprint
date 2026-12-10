import type { StyleSpecification } from "maplibre-gl";

/** Free OSM-based vector tiles, no API key (https://openfreemap.org). */
export const ONLINE_STYLE = "https://tiles.openfreemap.org/styles/positron";

/** Bundled fallback for offline / blocked networks: plain ground, our own layers on top. */
export const OFFLINE_STYLE: StyleSpecification = {
  version: 8,
  sources: {},
  layers: [{ id: "background", type: "background", paint: { "background-color": "#eef0ec" } }],
};

export const ATTRIBUTION =
  '<a href="https://openfreemap.org" target="_blank" rel="noopener">OpenFreeMap</a> ' +
  '<a href="https://www.openmaptiles.org/" target="_blank" rel="noopener">&copy; OpenMapTiles</a> ' +
  'Data from <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a>';
