# WBERS — West Bank Emergency Routing System
GIS research project · Karabük University
Supervisor: Dr. Öğr. Üyesi Sohaib K. M. Abujayyab

Students:
- ANAS A A KHAMAYSA — 2210213581
- ABDALJAWWAD M.A. TARADEH — 2210213586

## Local setup (Windows PowerShell)
Open the extracted directory in VS Code. Use Python 3.11 or 3.12.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Open http://127.0.0.1:8000 . Do not open index.html directly. Leaflet is loaded from a CDN and requires internet on first load. The optional OSM basemap is enabled initially; disable it in the map layer menu. Analysis uses only the local database. No external routing API.

## Verification
Select Reference case, keep Travel time and historical restrictions selected, and run analysis. Expected results: IDs 45, 5, 12; travel times 15.559662, 18.965703, 26.397520 minutes. Python engine benchmark and source syntax checks passed; Flask/browser integration was not tested in the build environment.

## Hosting
Use a Python-capable host with sufficient RAM and a real copy of the GeoPackage. Example production command: `waitress-serve --listen=0.0.0.0:8000 --threads=2 app:app`. Set the host's port as required. The database exceeds GitHub's ordinary 100 MiB file limit; provision separately or use supported Git LFS. Review source licences and attribution, validate multiple incidents, and configure public request rate limits before deployment. No public URL has been created.

## Limitations
Historical 2025 restriction scenario and estimated traffic, not live emergency navigation. Facility capabilities and current access are not independently verified. Four optimization criteria; barrier added costs apply to TravelTime only. The map shows facilities, administrative boundaries and modeled results; historical closures are displayed and roads load at zoom 12 or above within a limited viewport. The closest-facility solver and GeoPackage are unchanged; service area methods have been appended to the engine.

## Service Area and manual coordinates
The Closest Facilities tab supports WGS 84 latitude/longitude entry; the server validates the exact study boundary and 30 m snapping tolerance during analysis. Existing 1–3 facility selection is unchanged. Result cards offer View route and Analysis details. The Service Area tab computes travel toward the 54 modeled facilities, with selectable time breaks (default 5, 10, 20, 30, 60 minutes), base/traffic/full travel costs and historical restrictions. Reverse multi-source Dijkstra uses the existing direction and U-turn policy, saved network positions and point barriers. Direct added barrier costs apply only to the TravelTime impedance, matching the original solver.

The service area map is a **road-sampled 250 m grid** in EPSG:32636, not an exact ArcGIS service-area polygon. Each road piece is sampled at intervals of at most 125 m; a cell takes the minimum time among its sampled road points. Cells containing only unreachable samples have a separate class; blank cells have no sample and are not classified. Cell polygons are clipped to the study boundary and converted to WGS 84 for rendering. Counts are cells, not population, exact land area or guaranteed accessibility anywhere within the cell. Overlapping accessible and inaccessible road samples in one cell receive the fastest sampled time. The service area is a historical modeled scenario, not current emergency access.

## Additional validation
The existing reference case retains its three expected travel times. The reverse search matches the fastest reference time (15.5596616657 min). The full model default service area generated 51,822 sampled cells: 3,352 (0–5), 6,240 (5–10), 15,019 (10–20), 11,556 (20–30), 12,771 (30–60), 1,832 (>60), 1,052 (unreachable). These counts are not an independent ArcMap service area validation. Flask/browser integration still requires local testing.

## Source organization
The source files are formatted for readability, with English comments describing the API, directed graph, route reconstruction, service-area classification, map layers and interface events. No features or dependencies were added in this cleanup. The original routing benchmark was rerun successfully; source structure checks confirmed that the Python and JavaScript logic and CSS rules were preserved. Browser integration was not rerun in the cleanup environment.
