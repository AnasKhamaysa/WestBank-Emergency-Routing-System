"""Local historical accessibility API and web interface."""
from pathlib import Path
from functools import lru_cache
from threading import Lock
import json
import math
import geopandas as gpd
from flask import Flask, jsonify, request, send_from_directory
from routing_v2 import RoutingEngine, Location
# Application configuration and local database path.
ROOT = Path(__file__).resolve().parent
DB = ROOT / 'WestBank_v2.gpkg'
app = Flask(__name__, static_folder=None)
app.config['MAX_CONTENT_LENGTH'] = 4096
lock = Lock()

# Reuse the routing engine rather than rebuilding its spatial index for each request.
@lru_cache(maxsize=1)
def engine():
    return RoutingEngine(DB)

# Serve the frontend and explicitly allowed public assets.
@app.get('/')
def index():
    return send_from_directory(ROOT, 'index.html')

@app.get('/assets/<name>')
def assets(name):
    # Prevent arbitrary files, including the database, from being served.
    if name not in {'style.css', 'script.js'}:
        return ('', 404)
    return send_from_directory(ROOT, name)

# Prepare and cache the study layers as WGS 84 GeoJSON.
@lru_cache(maxsize=1)
def layers():
    # Expose only attributes required for the academic map.
    out = {}
    for key, layer, fields in [('boundary', 'West_Bank', ['NAME_1']),
        ('regions', 'West_Bank_Cities', ['NAME_2']), ('facilities', 'All_Hospitals_2019_2026', ['Facility_N', 'Governorat', 'Emergency']),
        ('closures', 'All_Closures_2025', ['name', 'Access', 'Delay_Min', 'Verified'])]:
        frame = gpd.read_file(DB, layer=layer).to_crs(4326)
        out[key] = json.loads(frame[fields + ['geometry']].to_json(drop_id=True))
    return out

@app.get('/api/layers')
def get_layers():
    return jsonify(layers())

# Read roads in the visible viewport using the spatial index.
def road_features(bounds):
    from pyproj import Transformer
    from shapely import force_2d
    bbox = Transformer.from_crs(4326, 32636, always_xy=True).transform_bounds(*bounds)
    frame = gpd.read_file(DB, layer='Roads_Final', bbox=bbox, columns=['fclass', 'name', 'Traffic_Pressure', 'Avg_Slope'])
    frame.geometry = force_2d(frame.geometry.array)
    return json.loads(frame.to_crs(4326).to_json(drop_id=True))

# Validate viewport bounds before querying road geometry.
@app.get('/api/roads')
def get_roads():
    try:
        bounds = tuple((float(x) for x in request.args['bbox'].split(',')))
        if len(bounds) != 4 or not all(map(math.isfinite, bounds)):
            raise ValueError('Invalid bounds')
        w, s, e, n = bounds
        if not (33 <= w < e <= 37 and 30 <= s < n <= 34) or e - w > 0.4 or n - s > 0.4:
            raise ValueError('Zoom in to display roads')
        return jsonify(road_features(bounds))
    except (ValueError, KeyError) as exc:
        return (jsonify(error=str(exc)), 400)

# Validate the request and run closest-facility analysis.
@app.post('/api/analyze')
def analyze():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return (jsonify(error='Invalid request'), 400)
    try:
        mode = data.get('mode', 'travel')
        count = data.get('count', 3)
        barriers = data.get('barriers', True)
        if mode not in ('travel', 'length', 'base', 'traffic') or type(count) is not int or (not 1 <= count <= 3) or (type(barriers) is not bool):
            raise ValueError('Invalid analysis settings')
        # Serialize expensive graph operations to limit peak memory.
        with lock:
            e = engine()
            # Use the saved ArcMap location for the reference case.
            if data.get('reference') is True:
                loc = Location(5892, 0.630486)
            else:
                lat, lon = (float(data['lat']), float(data['lon']))
                if not all(map(math.isfinite, (lat, lon))) or not (30 <= lat <= 34 and 33 <= lon <= 37):
                    raise ValueError('Outside study area')
                loc = e.locate(lon, lat)
            # Return the snapped network position alongside the results.
            point = e.roads[loc.road_id][0].interpolate(loc.fraction, normalized=True)
            lon, lat = e.to_ll.transform(point.x, point.y)
            results = e.solve(loc, count=count, mode=mode, use_barriers=barriers)
        return jsonify(results=results, origin=[lat, lon], snap_m=loc.distance_m)
    except (ValueError, KeyError, TypeError) as exc:
        return (jsonify(error=str(exc)), 400)

# Cache recent service-area scenarios for repeated requests.
@lru_cache(maxsize=4)
def cached_service_area(breaks, mode, barriers):
    return engine().service_area(breaks, mode, barriers)

# Validate time breaks, cost model and barrier settings.
@app.post('/api/service-area')
def service_area():
    data = request.get_json(silent=True)
    try:
        if not isinstance(data, dict):
            raise ValueError('Invalid request')
        breaks = data.get('breaks', [5, 10, 20, 30, 60])
        mode = data.get('mode', 'travel')
        barriers = data.get('barriers', True)
        if not isinstance(breaks, list) or not 1 <= len(breaks) <= 8 or any((type(x) is not int or not 1 <= x <= 120 for x in breaks)) or (mode not in ('base', 'traffic', 'travel')) or (type(barriers) is not bool):
            raise ValueError('Invalid service area settings')
        # Serialize expensive graph operations to limit peak memory.
        with lock:
            result = cached_service_area(tuple(sorted(set(breaks))), mode, barriers)
        return jsonify(result)
    except (ValueError, TypeError) as exc:
        return (jsonify(error=str(exc)), 400)
# Start the local development server.
if __name__ == '__main__':
    app.run(host='127.0.0.1', port=8000, debug=False)
