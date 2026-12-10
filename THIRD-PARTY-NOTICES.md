# Third-Party Notices and Credits

This project's own code and documents are MIT-licensed (see `LICENSE`). It uses or displays the
following third-party works under their own licences. Versions are pinned in `core/uv.lock` and
`prototype/package-lock.json`.

## Map data and services (prototype)

| Work | Use | Licence / terms |
|---|---|---|
| OpenStreetMap data | Base map and road geometry | © OpenStreetMap contributors, [ODbL 1.0](https://www.openstreetmap.org/copyright). Credited in the map attribution control and the app footer. |
| [OpenFreeMap](https://openfreemap.org) "positron" style and vector tiles | Base map tiles, loaded at runtime | Free public instance; tiles © OpenMapTiles, data © OpenStreetMap contributors |
| [OpenMapTiles](https://openmaptiles.org) schema | Vector tile schema behind OpenFreeMap | BSD-3-Clause (code), CC-BY 4.0 (design) |
| [OSRM](https://project-osrm.org) public demo server | Five synthetic truck routes were generated once and bundled as `prototype/src/data/routes.json` (no runtime calls) | OSRM is BSD-2-Clause; route geometry derives from OpenStreetMap (ODbL) and is credited in the map |
| Noto Sans glyphs | Map labels, served by OpenFreeMap | SIL Open Font License 1.1 |

## Libraries and fonts

| Work | Licence |
|---|---|
| [MapLibre GL JS](https://github.com/maplibre/maplibre-gl-js) | BSD-3-Clause |
| [Barlow and Barlow Semi Condensed](https://github.com/jpt/barlow) via @fontsource | SIL Open Font License 1.1 |
| [Vite](https://vitejs.dev), [Vitest](https://vitest.dev) | MIT |
| [TypeScript](https://www.typescriptlang.org) | Apache-2.0 |
| [Playwright](https://playwright.dev) | Apache-2.0 |
| [marked](https://marked.js.org) (PDF rendering) | MIT |
| [Mermaid](https://mermaid.js.org) (diagrams in the PDF) | MIT |
| [FastAPI](https://fastapi.tiangolo.com), [Starlette](https://www.starlette.io), [Uvicorn](https://www.uvicorn.org) | MIT / BSD-3-Clause |
| [Pydantic](https://docs.pydantic.dev) | MIT |
| [pytest](https://pytest.org), pytest-cov, [Hypothesis](https://hypothesis.works), [HTTPX](https://www.python-httpx.org) | MIT / MPL-2.0 (Hypothesis) / BSD-3-Clause (HTTPX) |
| [Ruff](https://docs.astral.sh/ruff/), [uv](https://docs.astral.sh/uv/) | MIT |

## Referenced, not bundled

The blueprint names technologies proposed for production, such as Traccar (Apache-2.0), NATS (Apache-2.0),
PostgreSQL (PostgreSQL Licence), PostGIS (GPL-2.0, used as a database extension), TimescaleDB
(Apache-2.0 core / Timescale Licence for some features), Valhalla (MIT) and Redis. CI runs the
`timescale/timescaledb-ha` container image only to test the schema. Standards cited (SAE J1939, ISO 15765,
SAE J1979, ISO 15143-3/AEMP 2.0) are described from public summaries; no standard text is reproduced.

## Data

All companies, people, sites, machines, prices and events in this repository are synthetic.
Customer names carry the suffix "(synthetic)". No real deployment or customer is described.
