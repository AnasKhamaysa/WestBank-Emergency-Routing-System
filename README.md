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
Select Reference case, keep Travel time and historical restrictions selected, and run analysis. Expected results: IDs 45, 5, 12; travel times 15.559662, 18.965703, 26.397520 minutes. The optimized Python engine and Flask test client reproduced these results; a local Gunicorn HTTP smoke test also passed. The deployed Render service and browser have not been tested.

## Hosting on Render (Free)
This optimization patch replaces only app.py, routing_v2.py, requirements.txt and
README.md. Keep the existing index.html, style.css, script.js and original
WestBank_v2.gpkg in the repository root.

In the existing Render Web Service, configure:
- Instance Type: Free (512 MB RAM)
- Build Command: `pip install -r requirements.txt`
- Start Command: `gunicorn --workers 1 --threads 1 --timeout 300 --bind 0.0.0.0:$PORT app:app`

Use one worker so the network is not duplicated. Keep the database as an actual
GeoPackage (not a Git LFS pointer); its size is 112,664,576 bytes. Commit the four
patch files, then deploy the latest commit. If necessary, use Manual Deploy >
Clear build cache & deploy. Do not replace the database or alter the frontend.
The first analysis loads the routing engine lazily, so it can be slower than
subsequent requests. The free service also sleeps after periods of inactivity.

The memory optimization reads GeoPackage rows directly through SQLite, converts
only the needed geometry, uses the existing R-tree for road display, stores
directed graph arcs and Dijkstra states in typed arrays, and caches only one
service-area scenario. Road features are serialized individually to lower peak
memory. ArcMap costs, one-way codes, historical barrier positions, 30 m snapping
tolerance and 250 m service-area grid are unchanged.

## Memory and API verification
On the local Linux Python 3.12 environment, Gunicorn with one sync worker and
its master process reached a combined peak RSS of 375.8 MiB (sampled every 50 ms).
The actual HTTP test included the map, reference route, three service-area
scenarios and two dense road viewports (64,144 and 53,766 road features).
The Flask test client also verified all eight closest-facility cost/barrier
combinations and manual coordinate input. The default reference route values
and all seven default service-area class counts match the previous benchmark.

The local benchmark does not guarantee memory or response times on Render.
Use the Render Metrics and Logs views to verify peak RAM and check for timeouts.
Keep the project for academic use, not live emergency response; review data
licences and attribution and add request rate limits before production use.

## Limitations
Historical 2025 restriction scenario and estimated traffic, not live emergency navigation. Facility capabilities and current access are not independently verified. Four optimization criteria; barrier added costs apply to TravelTime only. The map shows facilities, administrative boundaries and modeled results; historical closures are displayed and roads load at zoom 12 or above within a limited viewport. The GeoPackage and analysis semantics are unchanged; the graph and loading implementation have been optimized.

## Service Area and manual coordinates
The Closest Facilities tab supports WGS 84 latitude/longitude entry; the server validates the exact study boundary and 30 m snapping tolerance during analysis. Existing 1–3 facility selection is unchanged. Result cards offer View route and Analysis details. The Service Area tab computes travel toward the 54 modeled facilities, with selectable time breaks (default 5, 10, 20, 30, 60 minutes), base/traffic/full travel costs and historical restrictions. Reverse multi-source Dijkstra uses the existing direction and U-turn policy, saved network positions and point barriers. Direct added barrier costs apply only to the TravelTime impedance, matching the original solver.

The service area map is a **road-sampled 250 m grid** in EPSG:32636, not an exact ArcGIS service-area polygon. Each road piece is sampled at intervals of at most 125 m; a cell takes the minimum time among its sampled road points. Cells containing only unreachable samples have a separate class; blank cells have no sample and are not classified. Cell polygons are clipped to the study boundary and converted to WGS 84 for rendering. Counts are cells, not population, exact land area or guaranteed accessibility anywhere within the cell. Overlapping accessible and inaccessible road samples in one cell receive the fastest sampled time. The service area is a historical modeled scenario, not current emergency access.

## Additional validation
The existing reference case retains its three expected travel times. The reverse search matches the fastest reference time (15.5596616657 min). The full model default service area generated 51,822 sampled cells: 3,352 (0–5), 6,240 (5–10), 15,019 (10–20), 11,556 (20–30), 12,771 (30–60), 1,832 (>60), 1,052 (unreachable). These counts are not an independent ArcMap service area validation. The optimized Flask API reproduced the default service-area counts. Browser and deployed Render validation are still required.

## Source organization
The source files are formatted for readability, with English comments describing the API, directed graph, route reconstruction, service-area classification, map layers and interface events. The Render patch removes GeoPandas, pyogrio and waitress from the runtime dependencies and adds Gunicorn. The existing HTML, CSS, JavaScript and database are unchanged.
