"""Academic accessibility model. Not an operational ambulance navigation system."""
from collections import defaultdict
from pathlib import Path
from dataclasses import dataclass
import heapq
import itertools
import json
import math
import sqlite3
import geopandas as gpd
from shapely import force_2d
from shapely.geometry import Point, mapping
from shapely.ops import substring, transform
from shapely.strtree import STRtree
from pyproj import Transformer

# A location along a road, expressed as a fraction of its length.
@dataclass(frozen=True)
class Location:
    road_id: int
    fraction: float
    distance_m: float = 0.0

# Load network data and provide directed routing and accessibility analysis.
class RoutingEngine:

    def __init__(self, database=None):
        # Read the source layers in the shared projected coordinate system.
        path = database or Path(__file__).with_name('WestBank_v2.gpkg')
        roads = gpd.read_file(path, layer='Roads_Final')
        self.hospitals = gpd.read_file(path, layer='All_Hospitals_2019_2026')
        self.closures = gpd.read_file(path, layer='All_Closures_2025')
        boundary = gpd.read_file(path, layer='West_Bank')
        assert all((x.crs.to_epsg() == 32636 for x in (roads, self.hospitals, self.closures, boundary)))
        self.area = boundary.geometry.union_all()
        # Use projected coordinates for analysis and WGS 84 for web display.
        self.to_xy = Transformer.from_crs(4326, 32636, always_xy=True)
        self.to_ll = Transformer.from_crs(32636, 4326, always_xy=True)
        self.roads = {}
        self.degree = defaultdict(int)
        # Preserve original road IDs, directional costs and exact XY endpoint connectivity.
        for r in roads.itertuples():
            line = force_2d(r.geometry)
            if line.geom_type == 'MultiLineString' and len(line.geoms) == 1:
                line = line.geoms[0]
            rid = int(r.Original_OID)
            costs = tuple((float(v) for v in (r.Shape_Length, r.Time_Min, r.Traffic_Time,
                r.FT_Time, r.TF_Time)))
            direction = str(r.oneway).upper()
            if rid in self.roads or line.geom_type != 'LineString' or (not all((math.isfinite(v) and v > 0 for v in costs))) or (direction not in {'B',
                'F', 'FT', 'T', 'TF', 'N'}):
                raise ValueError(f'Invalid road {rid}')
            ends = (tuple(line.coords[0]), tuple(line.coords[-1]))
            for n in ends:
                self.degree[n] += 1
            self.roads[rid] = (line, direction, costs, ends)
        self.ids = list(self.roads)
        # Build the spatial index used for nearest-road snapping.
        self.tree = STRtree([self.roads[i][0] for i in self.ids])
        self.facilities = defaultdict(list)
        self.unlocated = []
        self.events = defaultdict(list)
        self.unmatched = []
        # Use saved ArcMap network positions instead of relocating facilities and barriers.
        hospitals = {int(r.Original_OID): r for r in self.hospitals.itertuples()}
        with sqlite3.connect(path) as db:
            db.row_factory = sqlite3.Row
            for r in db.execute('SELECT * FROM ArcMap_Facilities'):
                fid = int(r['ObjectID'])
                rid = int(r['SourceOID'])
                pos = float(r['PosAlong'])
                if fid not in hospitals or rid not in self.roads or (not 0 <= pos <= 1) or (r['Status'] != 0) or (r['CurbApproach'] != 0):
                    raise ValueError(f'Invalid saved facility {fid}')
                if hospitals[fid].Emergency == 1:
                    self.facilities[rid].append((pos, fid, str(hospitals[fid].Facility_N)))
            # Load restriction barriers and added-cost barriers at their saved positions.
            for r in db.execute('SELECT * FROM ArcMap_Point_Barriers'):
                rid = int(r['SourceOID'])
                pos = float(r['PosAlong'])
                kind = r['BarrierType']
                delay = float(r['Attr_TravelTime'])
                if rid not in self.roads or not 0 <= pos <= 1 or kind not in (0, 2) or (r['FullEdge'] != 0) or (r['Status'] != 0) or (r['CurbApproach'] != 0) or (not math.isfinite(delay)) or (delay < 0):
                    raise ValueError('Invalid saved barrier')
                self.events[rid].append((pos, kind == 0, delay))

    def locate_xy(self, point):
        # Locate on the road shape rather than snapping to a junction.
        rid = self.ids[int(self.tree.nearest(point))]
        line = self.roads[rid][0]
        dist = line.distance(point)
        return Location(rid, line.project(point, normalized=True), dist) if dist <= 30 else None

    def locate(self, longitude, latitude):
        # Validate the exact study boundary before applying the 30 m tolerance.
        point = Point(*self.to_xy.transform(longitude, latitude))
        if not self.area.covers(point):
            raise ValueError('Outside study area')
        loc = self.locate_xy(point)
        if loc is None:
            raise ValueError('No road within 30 meters')
        return loc

    def _graph(self, incident, use_barriers):
        # Build directed graph arcs and split roads at network locations.
        adj = defaultdict(list)
        targets = defaultdict(list)
        start = None

        def add(a, b, rid, p, q, cost, delay=0.0, sign=0):
            adj[a].append((b, rid, p, q, cost, delay, sign))
        for rid, (line, direction, values, ends) in self.roads.items():
            length, base, traffic, ft, tf = values
            # Translate one-way codes into permitted travel directions.
            forward = direction not in {'N', 'TF', 'T'}
            backward = direction not in {'N', 'FT', 'F'}
            events = defaultdict(list)
            facilities = defaultdict(list)
            for p, closed, delay in self.events.get(rid, ()) if use_barriers else ():
                events[round(p, 10)].append((closed, delay))
            for p, fid, name in self.facilities.get(rid, ()):
                facilities[round(p, 10)].append((fid, name))
            ip = round(incident.fraction, 10) if rid == incident.road_id else None
            # Split each road at facilities, barriers and the incident position.
            cuts = sorted({0.0, 1.0, *events, *facilities, *([] if ip is None else [ip])})
            previous = None
            for p in cuts:
                outer = ends[0] if p == 0 else ends[1] if p == 1 else (rid, p)
                left = right = outer
                # Separate the two sides of a point barrier; closed barriers have no crossing arc.
                if p in events:
                    left = outer if p == 0 else (rid, p, 'left')
                    right = outer if p == 1 else (rid, p, 'right')
                    if not any((c for c, d in events[p])):
                        delay = sum((d for c, d in events[p]))
                        if forward:
                            add(left, right, rid, p, p, (0.0,) * 4, delay, 1)
                        if backward:
                            add(right, left, rid, p, p, (0.0,) * 4, delay, -1)
                    if p == ip:
                        raise ValueError('Incident coincides with a modeled barrier')
                else:
                    targets[outer].extend(facilities.get(p, ())) if p in facilities else None
                    if p == ip:
                        start = outer
                # Scale directional road costs by the fraction of the road traversed.
                if previous is not None:
                    oldp, oldnode = previous
                    delta = p - oldp
                    if forward:
                        add(oldnode, left, rid, oldp, p, tuple((v * delta for v in (length, base, traffic, ft))),
                            sign=1)
                    if backward:
                        add(left, oldnode, rid, p, oldp, tuple((v * delta for v in (length, base, traffic, tf))),
                            sign=-1)
                previous = (p, right)
        return (adj, targets, start)

    def solve(self, incident, count=3, mode='travel', use_barriers=True):
        """Find distinct facilities by impedance; return WGS84 route geometries."""
        if incident.road_id not in self.roads or not 0 <= incident.fraction <= 1 or count < 1:
            raise ValueError('Invalid network location or facility count')
        if use_barriers and self.unmatched:
            raise ValueError('Unmatched active barriers')
        index = {'length': 0, 'base': 1, 'traffic': 2, 'travel': 3}[mode]
        adj, targets, start = self._graph(incident, use_barriers)
        # Keep incoming road and direction to enforce intersection-only U-turns.
        initial = (start, None, 0)
        serial = itertools.count()
        queue = [(0.0, next(serial), initial)]
        best = {initial: 0.0}
        parent = {}
        found = set()
        results = []
        while queue and len(results) < count:
            cost, _, state = heapq.heappop(queue)
            if cost != best.get(state):
                continue
            node, incoming, sign = state
            for fid, name in targets.get(node, ()):
                if fid in found:
                    continue
                found.add(fid)
                # Reconstruct the selected route from its predecessor arcs.
                arcs = []
                s = state
                while s != initial:
                    s, arc = parent[s]
                    arcs.append(arc)
                arcs.reverse()
                # Accumulate each cost independently along the selected route.
                totals = [sum((a[4][i] for a in arcs)) for i in range(4)]
                delay = sum((a[5] for a in arcs))
                # Convert the traversed road pieces to WGS 84 for the frontend.
                geometry = [mapping(transform(self.to_ll.transform, substring(self.roads[rid][0], p, q, normalized=True))) for _,
                    rid, p, q, _, _, _ in arcs if p != q]
                results.append(dict(facility_id=fid, name=name, rank=len(results) + 1,
                    length_m=totals[0], base_min=totals[1], traffic_min=totals[2], slope_adjusted_min=totals[3],
                    barrier_delay_min=delay, travel_min=totals[3] + delay, impedance=cost,
                    geometry={'type': 'GeometryCollection', 'geometries': geometry}))
                if len(results) >= count:
                    break
            for arc in adj.get(node, ()):
                dest, rid, p, q, values, delay, newsign = arc
                if incoming == rid and sign != newsign and (self.degree.get(node, 0) < 3):
                    continue
                # Apply direct barrier delay only to the TravelTime impedance.
                newcost = cost + values[index] + (delay if index == 3 else 0.0)
                nxt = (dest, rid, newsign)
                if newcost < best.get(nxt, math.inf):
                    best[nxt] = newcost
                    parent[nxt] = (state, arc)
                    heapq.heappush(queue, (newcost, next(serial), nxt))
        return results

    def service_distances(self, mode='travel', use_barriers=True, incident=None):
        """Reverse multi-source search with directional costs and U-turn rules."""
        index = {'base': 1, 'traffic': 2, 'travel': 3}[mode]
        adj, targets, start = self._graph(incident or Location(-1, 0), use_barriers)
        # Reverse the directed arcs while preserving original travel costs.
        incoming = defaultdict(list)
        for node, arcs in adj.items():
            for dest, rid, p, q, values, delay, sign in arcs:
                incoming[dest].append((node, rid, sign, values[index] + (delay if index == 3 else 0.0)))
        serial = itertools.count()
        best = {}
        queue = []
        # Seed the search with all eligible facility nodes at zero cost.
        for node in targets:
            state = (node, None, 0)
            best[state] = 0.0
            heapq.heappush(queue, (0.0, next(serial), state))
        while queue:
            cost, _, state = heapq.heappop(queue)
            if cost != best.get(state):
                continue
            node, outgoing, sign = state
            for prev, rid, prevsign, weight in incoming.get(node, ()):
                if outgoing == rid and sign != prevsign and (self.degree.get(node, 0) < 3):
                    continue
                nxt = (prev, rid, prevsign)
                new = cost + weight
                if new < best.get(nxt, math.inf):
                    best[nxt] = new
                    heapq.heappush(queue, (new, next(serial), nxt))
        return (adj, targets, start, best)

    def service_area(self, breaks=(5, 10, 20, 30, 60), mode='travel', use_barriers=True):
        """Approximate road-sampled grid, not a continuous off-network surface."""
        from bisect import bisect_left
        from shapely.geometry import box
        from shapely import coverage_union_all, prepare
        adj, targets, _, best = self.service_distances(mode, use_barriers)
        index = {'base': 1, 'traffic': 2, 'travel': 3}[mode]
        # Use 250 m cells in the projected coordinate system.
        grid = 250.0
        cells = {}
        spans = {}
        for node, arcs in adj.items():
            for dest, rid, p, q, values, delay, sign in arcs:
                if p == q:
                    continue
                # Find the cheapest legal continuation from the end of this road piece.
                tail = 0.0 if dest in targets else min((best.get((dest, a[1], a[6]), math.inf) for a in adj.get(dest, ()) if not (a[1] == rid and a[6] != sign and (self.degree.get(dest, 0) < 3))),
                    default=math.inf)
                spans.setdefault((rid, min(p, q), max(p, q)), []).append((sign, values[index], tail))
        for rid, (line, direction, values, ends) in self.roads.items():
            if direction == 'N':
                spans.setdefault((rid, 0.0, 1.0), [])
        # Sample the road pieces, excluding points outside the study boundary.
        prepare(self.area)
        for (rid, p, q), options in spans.items():
            line = self.roads[rid][0]
            n = max(1, math.ceil(line.length * (q - p) / 125.0))
            for i in range(n):
                f = (i + 0.5) / n
                point = line.interpolate(p + (q - p) * f, normalized=True)
                if not self.area.covers(point):
                    continue
                cost = min((tail + weight * (1 - f if sign == 1 else f) for sign, weight, tail in options),
                    default=math.inf)
                # Keep the minimum sampled travel time for each grid cell.
                key = (math.floor(point.x / grid), math.floor(point.y / grid))
                cells[key] = min(cells.get(key, math.inf), cost)
        # Classify finite travel times and keep unreachable samples separate.
        groups = defaultdict(list)
        for (x, y), cost in cells.items():
            k = bisect_left(breaks, cost) if math.isfinite(cost) else len(breaks) + 1
            groups[k].append(box(x * grid, y * grid, (x + 1) * grid, (y + 1) * grid))
        features = []
        for k, polys in sorted(groups.items()):
            # Merge adjacent cells and clip them to the study boundary.
            geom = coverage_union_all(polys).intersection(self.area)
            if not geom.is_empty:
                features.append({'type': 'Feature', 'properties': {'zone': k, 'cells': len(polys)},
                    'geometry': mapping(transform(self.to_ll.transform, geom))})
        return {'type': 'FeatureCollection', 'features': features, 'breaks': list(breaks),
            'grid_m': grid, 'sample_spacing_m': 125, 'facility_count': sum((len(v) for v in targets.values())),
            'sampled_cells': len(cells)}
# Run the academic benchmark without modifying the database.
if __name__ == '__main__':
    engine = RoutingEngine()
    print('Roads:', len(engine.roads), 'Unlocated facilities:', engine.unlocated,
        'Unmatched barriers:', engine.unmatched)
    results = engine.solve(Location(5892, 0.630486))
    print(json.dumps([{k: v for k, v in r.items() if k != 'geometry'} for r in results],
        indent=2, ensure_ascii=False))
