"""Academic accessibility model. Not an operational ambulance navigation system."""
from collections import defaultdict
from array import array
from contextlib import closing
from pathlib import Path
from dataclasses import dataclass
import heapq
import itertools
import json
import math
import sqlite3
from shapely import from_wkb, union_all
from shapely import force_2d
from shapely.geometry import Point, mapping
from shapely.ops import substring, transform
from shapely.strtree import STRtree
from pyproj import Transformer

# Read standard GeoPackage binary geometry without loading a GeoDataFrame.
def gpkg_geometry(blob):
    if blob is None:
        return None
    if blob[:2] != b'GP':
        raise ValueError('Invalid GeoPackage geometry')
    envelope = (blob[3] >> 1) & 7
    offset = 8 + (0, 32, 48, 48, 64)[envelope]
    return from_wkb(blob[offset:])


def connect(database):
    # Open the immutable source as read-only; keep SQLite's page cache small.
    db = sqlite3.connect(Path(database).resolve().as_uri() + '?mode=ro', uri=True)
    db.execute('PRAGMA cache_size = -2048')
    return db


class CompactGraph:
    """Directed arcs stored in typed arrays, with forward and reverse links."""

    def __init__(self, degree):
        self.degree = array('I', degree)
        self.head = array('i', [-1]) * len(degree)
        self.tail = array('i', [-1]) * len(degree)
        self.rev = array('i', [-1]) * len(degree)
        self.rev_tail = array('i', [-1]) * len(degree)
        self.src = array('i')
        self.dst = array('i')
        self.rid = array('q')
        self.p = array('d')
        self.q = array('d')
        self.weights = [array('d') for _ in range(4)]
        self.delay = array('d')
        self.sign = array('b')
        self.next = array('i')
        self.prev = array('i')

    def node(self):
        # Interior network positions are unique within each road.
        n = len(self.head)
        self.degree.append(0)
        for a in (self.head, self.tail, self.rev, self.rev_tail):
            a.append(-1)
        return n

    def add(self, a, b, rid, p, q, costs, delay=0.0, sign=0):
        i = len(self.src)
        for arr, val in ((self.src, a), (self.dst, b), (self.rid, rid),
                         (self.p, p), (self.q, q), (self.delay, delay), (self.sign, sign)):
            arr.append(val)
        for arr, val in zip(self.weights, costs):
            arr.append(val)
        self.next.append(-1)
        self.prev.append(-1)
        # Preserve insertion order for deterministic forward searches.
        for node, heads, tails, links in ((a, self.head, self.tail, self.next),
                                          (b, self.rev, self.rev_tail, self.prev)):
            if heads[node] == -1:
                heads[node] = i
            else:
                links[tails[node]] = i
            tails[node] = i

    def outgoing(self, node):
        i = self.head[node]
        while i != -1:
            yield i
            i = self.next[i]

    def incoming(self, node):
        i = self.rev[node]
        while i != -1:
            yield i
            i = self.prev[i]

    def legal(self, before, after, node):
        # Allow U-turns only at intersections, as in the original model.
        return (self.rid[before] != self.rid[after] or
                self.sign[before] == self.sign[after] or self.degree[node] >= 3)

    def weight(self, i, index):
        return self.weights[index][i] + (self.delay[i] if index == 3 else 0.0)


# A location along a road, expressed as a fraction of its length.
@dataclass(frozen=True)
class Location:
    road_id: int
    fraction: float
    distance_m: float = 0.0

# Load network data and provide directed routing and accessibility analysis.
class RoutingEngine:

    def __init__(self, database=None):
        # Stream only routing columns, retaining original IDs and exact coordinates.
        path = database or Path(__file__).with_name('WestBank_v2.gpkg')
        self.to_xy = Transformer.from_crs(4326, 32636, always_xy=True)
        self.to_ll = Transformer.from_crs(32636, 4326, always_xy=True)
        self.roads = {}
        self.degree = array('I')
        nodes = {}
        self.facilities = defaultdict(list)
        self.events = defaultdict(list)
        self.unlocated = []
        self.unmatched = []
        with closing(connect(path)) as db:
            crs = dict(db.execute('SELECT table_name, srs_id FROM gpkg_geometry_columns'))
            if any(crs[t] != 32636 for t in ('Roads_Final', 'West_Bank',
                      'All_Hospitals_2019_2026', 'All_Closures_2025')):
                raise ValueError('Unexpected source CRS')
            self.area = union_all([gpkg_geometry(r[0]) for r in db.execute('SELECT geom FROM West_Bank')])
            sql = '''SELECT Original_OID, geom, oneway, Shape_Length, Time_Min,
                            Traffic_Time, FT_Time, TF_Time FROM Roads_Final ORDER BY fid'''
            for rid, blob, direction, *values in db.execute(sql):
                line = force_2d(gpkg_geometry(blob))
                if line.geom_type == 'MultiLineString' and len(line.geoms) == 1:
                    line = line.geoms[0]
                costs = tuple(map(float, values))
                direction = str(direction).upper()
                if (rid in self.roads or line.geom_type != 'LineString' or
                    not all(math.isfinite(v) and v > 0 for v in costs) or
                    direction not in {'B', 'F', 'FT', 'T', 'TF', 'N'}):
                    raise ValueError(f'Invalid road {rid}')
                ends = []
                for xy in (tuple(line.coords[0]), tuple(line.coords[-1])):
                    if xy not in nodes:
                        nodes[xy] = len(self.degree)
                        self.degree.append(0)
                    n = nodes[xy]
                    self.degree[n] += 1
                    ends.append(n)
                self.roads[rid] = (line, direction, costs, tuple(ends))
            # Free coordinate keys before building the persistent spatial index.
            del nodes
            self.ids = list(self.roads)
            self.tree = STRtree([self.roads[i][0] for i in self.ids])
            hospitals = {r[0]: (r[1], r[2]) for r in db.execute(
                'SELECT Original_OID, Emergency, Facility_N FROM All_Hospitals_2019_2026')}
            db.row_factory = sqlite3.Row
            for r in db.execute('SELECT * FROM ArcMap_Facilities'):
                fid = int(r['ObjectID'])
                rid = int(r['SourceOID'])
                pos = float(r['PosAlong'])
                if fid not in hospitals or rid not in self.roads or (not 0 <= pos <= 1) or (r['Status'] != 0) or (r['CurbApproach'] != 0):
                    raise ValueError(f'Invalid saved facility {fid}')
                if hospitals[fid][0] == 1:
                    self.facilities[rid].append((pos, fid, str(hospitals[fid][1])))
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
        # Integer nodes and typed arc arrays avoid millions of Python tuples.
        graph = CompactGraph(self.degree)
        targets = defaultdict(list)
        start = None
        add = graph.add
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
                outer = ends[0] if p == 0 else ends[1] if p == 1 else graph.node()
                left = right = outer
                # Separate the two sides of a point barrier; closed barriers have no crossing arc.
                if p in events:
                    left = outer if p == 0 else graph.node()
                    right = outer if p == 1 else graph.node()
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
        return graph, targets, start

    def solve(self, incident, count=3, mode='travel', use_barriers=True):
        """Find distinct facilities by impedance; return WGS84 route geometries."""
        if incident.road_id not in self.roads or not 0 <= incident.fraction <= 1 or count < 1:
            raise ValueError('Invalid network location or facility count')
        if use_barriers and self.unmatched:
            raise ValueError('Unmatched active barriers')
        index = {'length': 0, 'base': 1, 'traffic': 2, 'travel': 3}[mode]
        g, targets, start = self._graph(incident, use_barriers)
        # A search state is the incoming directed arc. Its end node, road ID and
        # direction encode the same turn restrictions as the original state.
        best = array('d', [math.inf]) * len(g.src)
        parent = array('i', [-1]) * len(g.src)
        serial = itertools.count()
        queue = [(0.0, next(serial), -1)]
        found = set()
        results = []
        while queue and len(results) < count:
            cost, _, state = heapq.heappop(queue)
            if state != -1 and cost != best[state]:
                continue
            node = start if state == -1 else g.dst[state]
            for fid, name in targets.get(node, ()):
                if fid in found:
                    continue
                found.add(fid)
                arcs = []
                i = state
                while i != -1:
                    arcs.append(i)
                    i = parent[i]
                arcs.reverse()
                totals = [sum(w[i] for i in arcs) for w in g.weights]
                delay = sum(g.delay[i] for i in arcs)
                geometry = [mapping(transform(self.to_ll.transform, substring(
                    self.roads[g.rid[i]][0], g.p[i], g.q[i], normalized=True)))
                    for i in arcs if g.p[i] != g.q[i]]
                results.append(dict(facility_id=fid, name=name, rank=len(results)+1,
                    length_m=totals[0], base_min=totals[1], traffic_min=totals[2],
                    slope_adjusted_min=totals[3], barrier_delay_min=delay,
                    travel_min=totals[3]+delay, impedance=cost,
                    geometry={'type': 'GeometryCollection', 'geometries': geometry}))
                if len(results) >= count:
                    break
            for i in g.outgoing(node):
                if state != -1 and not g.legal(state, i, node):
                    continue
                new = cost + g.weight(i, index)
                if new < best[i]:
                    best[i] = new
                    parent[i] = state
                    heapq.heappush(queue, (new, next(serial), i))
        return results

    def service_distances(self, mode='travel', use_barriers=True, incident=None):
        """Reverse multi-source search over the same compact directed arcs."""
        index = {'base': 1, 'traffic': 2, 'travel': 3}[mode]
        g, targets, start = self._graph(incident or Location(-1, 0), use_barriers)
        best = array('d', [math.inf]) * len(g.src)
        serial = itertools.count()
        queue = []
        # Initialize each legal arrival arc at a hospital.
        for node in targets:
            for i in g.incoming(node):
                cost = g.weight(i, index)
                if cost < best[i]:
                    best[i] = cost
                    heapq.heappush(queue, (cost, next(serial), i))
        while queue:
            cost, _, state = heapq.heappop(queue)
            if cost != best[state]:
                continue
            node = g.src[state]
            for i in g.incoming(node):
                if not g.legal(i, state, node):
                    continue
                new = cost + g.weight(i, index)
                if new < best[i]:
                    best[i] = new
                    heapq.heappush(queue, (new, next(serial), i))
        return g, targets, start, best

    def service_area(self, breaks=(5, 10, 20, 30, 60), mode='travel', use_barriers=True):
        """Approximate road-sampled grid, not a continuous off-network surface."""
        from bisect import bisect_left
        from shapely.geometry import box
        from shapely import coverage_union_all, prepare
        g, targets, _, best = self.service_distances(mode, use_barriers)
        index = {'base': 1, 'traffic': 2, 'travel': 3}[mode]
        grid = 250.0
        cells = {}

        def options_for(i):
            dest = g.dst[i]
            tail = 0.0 if dest in targets else min(
                (best[j] for j in g.outgoing(dest) if g.legal(i, j, dest)),
                default=math.inf)
            return g.sign[i], g.weights[index][i], tail

        def spans():
            # Forward/backward arcs for a road piece are emitted consecutively.
            # Stream these pieces instead of making a second large dictionary.
            i = 0
            while i < len(g.src):
                if g.p[i] == g.q[i]:
                    i += 1
                    continue
                rid = g.rid[i]
                p, q = sorted((g.p[i], g.q[i]))
                options = [options_for(i)]
                i += 1
                if (i < len(g.src) and g.rid[i] == rid and
                    min(g.p[i], g.q[i]) == p and max(g.p[i], g.q[i]) == q):
                    options.append(options_for(i))
                    i += 1
                yield rid, p, q, options
            for rid, (_, direction, _, _) in self.roads.items():
                if direction == 'N':
                    yield rid, 0.0, 1.0, []

        # Sample exactly the same road pieces and keep their minimum cell cost.
        prepare(self.area)
        for rid, p, q, options in spans():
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
        del g, best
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
