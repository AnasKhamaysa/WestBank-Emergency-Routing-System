# WBERS — West Bank Emergency Routing System

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25338051.svg)](https://doi.org/10.5281/zenodo.25338051)

**A WebGIS application for healthcare accessibility and emergency routing analysis in the West Bank.**

CME434 Geographic Information Systems | Department of Computer Engineering | Karabük University

**[Live WebGIS application](https://westbank-emergency-routing-system.onrender.com/)**

## Project Overview

The West Bank Emergency Routing System (WBERS) is an interactive geographic information system designed to analyze accessibility to emergency healthcare facilities. It combines a road network, hospital locations, historical road restrictions, traffic estimates, and terrain-related travel costs to identify suitable routes and evaluate the spatial distribution of healthcare accessibility.

The application integrates network analysis with an interactive web map, allowing users to explore how different travel conditions affect the time and distance required to reach healthcare facilities.

## Project Objectives

- Identify the closest emergency healthcare facilities based on network travel costs rather than straight-line distance.
- Evaluate the influence of traffic, terrain slope, and historical road restrictions on accessibility.
- Map healthcare accessibility using travel-time-based service areas.
- Present spatial analysis results through an accessible, interactive WebGIS interface.

## Main Features

### Closest Facilities Analysis

- Select an incident location directly on the map or enter its latitude and longitude manually.
- Find up to three emergency healthcare facilities using the road network.
- Select an impedance criterion: shortest distance, base travel time, traffic-adjusted time, or travel time adjusted for traffic and slope.
- Enable or disable the historical road restriction scenario.
- Visualize calculated routes and inspect their distance, travel-time estimates, and barrier delays.
- Export the analysis results as CSV.

### Service Area Analysis

- Classify road-network accessibility according to the estimated time required to reach a healthcare facility.
- Choose travel-time thresholds of 5, 10, 15, 20, 30, 45, 60, or 90 minutes.
- Compare accessibility under different traffic, terrain, and historical restriction assumptions.
- Display color-coded accessibility zones, an accessibility legend, and the number of sampled grid cells in each class.
- Distinguish sampled locations without a reachable facility from areas without road samples.

### Interactive Map

- West Bank study boundary and administrative regions.
- Emergency healthcare facilities.
- Road network and historical road restrictions.
- Calculated routes, incident locations, and service-area results.
- Layer visibility controls, zoom and navigation tools, and light/dark interface themes.
- Optional OpenStreetMap basemap, with attribution displayed on the map.

## Spatial Data

The application uses a GeoPackage containing the spatial layers and network locations prepared for the GIS analysis.

| Dataset | Description |
| --- | --- |
| West Bank | Study area boundary |
| Administrative regions | 11 administrative areas |
| Road network | 163,026 road segments with geometry, directional restrictions, distance, and travel-cost attributes |
| Healthcare facilities | 54 hospital records with facility attributes and saved network locations |
| Historical road restrictions | 950 closure records, with modeled network barriers used in routing |
| Network locations | Saved facility and point-barrier positions derived from ArcGIS network analysis |

Spatial calculations use **WGS 84 / UTM Zone 36N (EPSG:32636)** to preserve metric distances. Web map coordinates are displayed in **WGS 84 (EPSG:4326)**.

## Methodology

### Network Analysis

The road network is represented as a directed graph. Road endpoints define the network connections, while directional travel costs, one-way restrictions, facility locations, and point barriers determine the permitted paths.

The incident location is snapped to a road within a 30-meter tolerance. A Dijkstra-based shortest-path algorithm identifies reachable healthcare facilities in order of the selected network impedance. The analysis preserves directional travel costs and applies the modeled road restrictions and intersection-based U-turn rules.

| Impedance criterion | Description |
| --- | --- |
| Shortest distance | Minimizes network distance |
| Base travel time | Minimizes baseline road travel time |
| Traffic time | Incorporates modeled traffic pressure |
| Travel time | Incorporates traffic, directional terrain-related costs, and applicable barrier delays |

Historical barriers may prevent traversal or introduce additional costs. Added barrier delays apply to the Travel time criterion when the historical restriction scenario is enabled.

### Healthcare Accessibility

The service-area analysis uses reverse multi-source Dijkstra search to calculate travel costs toward eligible healthcare facilities. Road pieces are sampled at intervals of no more than 125 meters and assigned to a 250-meter grid.

Each sampled cell is classified according to its lowest estimated travel time. The default thresholds are 5, 10, 20, 30, and 60 minutes. Grid polygons are clipped to the study boundary and transformed into web map coordinates for visualization.

This method produces a road-sampled accessibility surface rather than exact continuous service-area polygons.

### Performance and Data Management

The backend reads the GeoPackage directly through SQLite, uses spatial indexing for viewport-based road queries, and stores network graph data in compact typed arrays. The routing engine is loaded when needed and reused, while expensive analyses are processed sequentially to limit memory consumption.

All routing and accessibility calculations are performed using the project's spatial database; no external routing service is required.

## Technology Stack

| Component | Technologies |
| --- | --- |
| Frontend | HTML5, CSS3, JavaScript |
| Web mapping | Leaflet |
| Backend | Python, Flask |
| Spatial database | GeoPackage, SQLite |
| Spatial processing | Shapely, PyProj |
| Network analysis | Dijkstra and reverse multi-source Dijkstra |
| Deployment | Gunicorn, Render |
| Source control | Git, GitHub, Git LFS |

## Project Structure

```text
WestBank-Emergency-Routing-System/
├── app.py               # Flask web server and API endpoints
├── routing_v2.py        # Network routing and service-area algorithms
├── WestBank_v2.gpkg     # Spatial database
├── index.html           # WebGIS interface
├── style.css            # Interface styling
├── script.js            # Map interactions and analysis requests
├── requirements.txt     # Python dependencies
└── README.md            # Project documentation
```

## Installation and Local Execution

**Requirements:** Python 3.11 or 3.12, Git, and Git LFS (when cloning the database from GitHub).

Clone the repository and download the spatial database:

```bash
git lfs install
git clone https://github.com/AnasKhamaysa/WestBank-Emergency-Routing-System.git
cd WestBank-Emergency-Routing-System
git lfs pull
```

Create a virtual environment and install the required dependencies.

**Windows (PowerShell)**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

**Linux / macOS**

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py
```

Open **http://127.0.0.1:8000** in a web browser.

The application must be launched through Flask rather than by opening the HTML file directly. An internet connection is needed to load Leaflet from its CDN and display the optional online basemap.

## Deployment

WBERS can be hosted as a Python Web Service on Render using the GitHub repository.

| Setting | Value |
| --- | --- |
| Runtime | Python |
| Build command | `pip install -r requirements.txt` |
| Start command | `gunicorn --workers 1 --threads 1 --timeout 300 --bind 0.0.0.0:$PORT app:app` |

A single Gunicorn worker prevents unnecessary duplication of the road network in memory. Ensure that the complete GeoPackage is available in the deployment environment, not just its Git LFS pointer.

## Validation

A reference incident was used to compare the network routing results with the prepared ArcGIS Closest Facility analysis. With the Travel time criterion and historical restrictions enabled, the three selected facility IDs and travel times were:

| Rank | Facility ID | Estimated travel time (minutes) |
| --- | ---: | ---: |
| 1 | 45 | 15.559662 |
| 2 | 5 | 18.965703 |
| 3 | 12 | 26.397520 |

The default service-area analysis classified 51,822 sampled grid cells. This provides a reproducible internal check of the accessibility model, rather than an independent validation of real-world accessibility or exact ArcGIS service-area polygons.

The application was also tested for different impedance criteria, historical restriction settings, coordinate input, spatial layer delivery, and web-server operation.

## Limitations

- The application is an academic GIS research tool, not a live emergency dispatch or ambulance navigation system.
- Traffic and terrain-related travel costs are modeled estimates, not real-time observations.
- Historical road restriction data may not reflect current road conditions.
- Hospital availability and emergency service capabilities are not independently verified in real time.
- Service-area classifications represent sampled road accessibility; they do not establish population coverage or guaranteed access throughout a grid cell.

## Project Team

**Karabük University**

| Student | Student ID |
| --- | --- |
| ANAS A A KHAMAYSA | 2210213581 |
| ABDALJAWWAD M.A. TARADEH | 2210213586 |

**Supervisor:** Dr. Öğr. Üyesi Sohaib K. M. Abujayyab

## Academic Archive

The project is archived on Zenodo, including its source code and spatial database.

- Archived software (v1.0.0): [10.5281/zenodo.25338051](https://doi.org/10.5281/zenodo.25338051)
- DOI for all versions: [10.5281/zenodo.25338050](https://doi.org/10.5281/zenodo.25338050)

## Acknowledgments

This project uses geographic data prepared through ArcGIS network analysis and provides a web-based interface for exploring healthcare accessibility in the West Bank. Basemap data is credited to OpenStreetMap contributors.

[Repository on GitHub](https://github.com/AnasKhamaysa/WestBank-Emergency-Routing-System)
