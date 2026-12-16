/* Map rendering, scenario controls and local API requests. */

// DOM helpers and map initialization.
const $ = id => document.getElementById(id);
const map = L.map('map', {
    preferCanvas: true
}).setView([31.95, 35.25], 8);
const tiles = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    attribution: '© OpenStreetMap contributors', maxZoom: 19
}).addTo(map);
// Fixed pane order prevents asynchronous road loads from covering results or points.
for (const [name, z] of Object.entries({
    roadsPane: 410,
    boundaryPane: 420,
    regionsPane: 430,
    servicePane: 435,
    routesPane: 440,
    closuresPane: 450,
    facilitiesPane: 460,
    originPane: 470
})) {
    map.createPane(name).style.zIndex = z;
}
map.getPane('roadsPane').style.pointerEvents = 'none';
map.getPane('servicePane').style.pointerEvents = 'none';

// Service-area rendering and classification state.
const serviceLayer = L.geoJSON(null, {
    pane: 'servicePane',
    interactive: false,
    style: f => ({
        stroke: false,
        fillColor: zoneColor(f.properties.zone),
        fillOpacity: .58
    })
}).addTo(map);
let activeTab = 'closest', serviceBreaks = [], serviceToken = 0, serviceBusy = false;
function zoneColor(k) {
    return k === serviceBreaks.length + 1 ? '#64748b' : k === serviceBreaks.length ? '#881337' : ['#15803d', '#84cc16', '#eab308', '#f97316', '#dc2626', '#be123c', '#9333ea', '#7c3aed'][k];
}
function zoneLabel(k) {
    return k === serviceBreaks.length + 1 ? 'Unreachable sampled roads' : k === serviceBreaks.length ? 'Over ' + serviceBreaks.at(-1) + ' min' : (k ? serviceBreaks[k - 1] + '–' : '0–') + serviceBreaks[k] + ' min';
}

// Closest-facility map layers and analysis state.
const routes = L.layerGroup().addTo(map);
const originLayer = L.layerGroup().addTo(map);
const colors = ['#087d70', '#2563eb', '#b77919'];
let boundary, origin = null, reference = false, results = [], generation = 0, busy = false;
L.control.scale({
    imperial: false
}).addTo(map);

// Incident selection and result reset helpers.
function message(s) {
    $('status').textContent = s;
}
function resetResults() {
    generation++;
    results = [];
    routes.clearLayers();
    $('results').querySelectorAll('.result,.empty').forEach(e => e.remove());
    const p = $('results').querySelector('p');
    if (p)
        p.hidden = false;
    $('export').disabled = true;
}
function setOrigin(p, ref = false) {
    resetResults();
    origin = p;
    reference = ref;
    originLayer.clearLayers();
    if (p)
        L.circleMarker(p, {
            pane: 'originPane',
            radius: 8,
            color: '#fff',
            weight: 3,
            fillColor: '#dc2626',
            fillOpacity: 1
        }).addTo(originLayer);
    $('origin').textContent = ref ? 'ArcMap reference case' : p ? p.map(x => x.toFixed(6)).join(', ') : 'Click a road on the map';
    $('run').disabled = busy || (!p && !ref);
}

// Map clicks and manual coordinate input.
map.on('click', e => {
    if (activeTab === 'closest') {
        setOrigin([e.latlng.lat, e.latlng.lng]);
        $('latitude').value = e.latlng.lat.toFixed(6);
        $('longitude').value = e.latlng.lng.toFixed(6);
    }
});
$('manualOrigin').onclick = () => {
    const lat = Number($('latitude').value), lon = Number($('longitude').value);
    if (!$('latitude').value.trim() || !$('longitude').value.trim() || !Number.isFinite(lat) || !Number.isFinite(lon) || lat < 30 || lat > 34 || lon < 33 || lon > 37) {
        message('Enter valid coordinates in the study region.');
        return;
    }
    if (boundary && !boundary.getBounds().contains([lat, lon])) {
        message('Outside study area bounds.');
        return;
    }
    setOrigin([lat, lon]);
    map.setView([lat, lon], 15);
    message('Incident selected. Exact boundary and road snap are checked during analysis.');
};
$('reference').onclick = () => {
    setOrigin(null, true);
    message('Reference network location selected.');
};
$('clear').onclick = () => {
    setOrigin(null);
    $('latitude').value = '';
    $('longitude').value = '';
    message('');
};
for (const id of ['mode', 'barriers', 'count'])
    $(id).onchange = resetResults;

// Navigation and theme controls.
$('theme').onclick = () => document.body.classList.toggle('light');
$('about').onclick = () => $('info').showModal();
$('home').onclick = () => {
    if ($('info').open)
        $('info').close();
    $('map').scrollIntoView({
        behavior: 'smooth', block: 'center'
    });
    map.invalidateSize();
    if (boundary)
        map.fitBounds(boundary.getBounds());
    message('Study map overview restored.');
};
$('fit').onclick = () => {
    if (boundary)
        map.fitBounds(boundary.getBounds());
};
function textNode(s) {
    const el = document.createElement('span');
    el.textContent = s;
    return el;
}
// Load road geometry only for the current viewport, avoiding a massive browser payload.
const roadLayer = L.geoJSON(null, {
    pane: 'roadsPane',
    style: {
        color: '#526b80',
        weight: 2,
        opacity: .75
    },
    interactive: false
});
let roadRequest = 0, roadTimer, roadAbort;
async function refreshRoads() {
    const ticket = ++roadRequest;
    if (roadAbort)
        roadAbort.abort();
    roadLayer.clearLayers();
    if (!map.hasLayer(roadLayer)) {
        $('roadStatus').textContent = '';
        return;
    }
    const b = map.getBounds();
    if (map.getZoom() < 12 || b.getEast() - b.getWest() > .4 || b.getNorth() - b.getSouth() > .4) {
        $('roadStatus').textContent = 'Zoom in (12+) to see road network';
        return;
    }
    const bbox = [Math.max(33, b.getWest()), Math.max(30, b.getSouth()), Math.min(37, b.getEast()), Math.min(34, b.getNorth())];
    if (bbox[0] >= bbox[2] || bbox[1] >= bbox[3]) {
        $('roadStatus').textContent = 'Outside road coverage';
        return;
    }
    roadAbort = new AbortController();
    $('roadStatus').textContent = 'Loading roads…';
    try {
        const r = await fetch('/api/roads?bbox=' + bbox.join(','), {
            signal: roadAbort.signal
        });
        if (!r.ok)
            throw Error('Road layer unavailable');
        const d = await r.json();
        if (ticket !== roadRequest || !map.hasLayer(roadLayer))
            return;
        roadLayer.addData(d);
        $('roadStatus').textContent = d.features.length.toLocaleString() + ' road segments in view';
    }
    catch (e) {
        if (e.name !== 'AbortError' && ticket === roadRequest)
            $('roadStatus').textContent = e.message;
    }
}
function scheduleRoads() {
    clearTimeout(roadTimer);
    roadTimer = setTimeout(refreshRoads, 250);
}
map.on('moveend overlayadd overlayremove', scheduleRoads);

// Load study layers and register the layer control.
const closureColors = {
    Closed: '#dc2626',
    Delayed: '#d97706',
    Open: '#16a34a',
    Unknown: '#64748b'
};
fetch('/api/layers').then(r => {
    if (!r.ok)
        throw Error('Layer request failed');
    return r.json();
}).then(d => {
    boundary = L.geoJSON(d.boundary, {
        pane: 'boundaryPane', style: {
            color: '#435c68',
            weight: 2,
            fillOpacity: .03
        }
    }).addTo(map);
    const regions = L.geoJSON(d.regions, {
        pane: 'regionsPane',
        style: {
            color: '#627b88',
            weight: 1,
            dashArray: '4 4',
            fillOpacity: .025
        },
        onEachFeature: (f, l) => l.bindTooltip(textNode(f.properties.NAME_2))
    }).addTo(map);
    const facilities = L.geoJSON(d.facilities, {
        pointToLayer: (f, p) => L.circleMarker(p, {
            pane: 'facilitiesPane',
            radius: 5,
            color: 'white',
            weight: 1,
            fillColor: '#087d70',
            fillOpacity: 1
        }), onEachFeature: (f, l) => l.bindPopup(textNode(f.properties.Facility_N + ' — availability not verified'))
    }).addTo(map);
    const closures = L.geoJSON(d.closures, {
        pointToLayer: (f, p) => L.circleMarker(p, {
            pane: 'closuresPane',
            radius: 4,
            color: '#fff',
            weight: 1,
            fillColor: closureColors[f.properties.Access] || closureColors.Unknown,
            fillOpacity: .9
        }), onEachFeature: (f, l) => l.bindPopup(textNode('Historical record · ' + f.properties.Access + ' · Estimated status'))
    }).addTo(map);
    roadLayer.addTo(map);
    L.control.layers({
        'Local study map': L.layerGroup(), 'Online basemap': tiles
    }, {
        'Facilities': facilities,
        'Historical closures (2025)': closures,
        'Results': routes,
        'Service areas': serviceLayer,
        'Governorates': regions,
        'Boundary': boundary,
        'Road network': roadLayer
    }).addTo(map);
    map.fitBounds(boundary.getBounds());
    scheduleRoads();
}).catch(e => message(e.message));

// Request closest-facility results and render interactive cards.
$('run').onclick = async () => {
    if (busy)
        return;
    resetResults();
    const token = generation;
    busy = true;
    $('run').disabled = true;
    message('Calculating network costs…');
    try {
        const response = await fetch('/api/analyze', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({
                reference,
                lat: origin?.[0],
                lon: origin?.[1],
                mode: $('mode').value,
                count: Number($('count').value),
                barriers: $('barriers').checked
            })
        });
        const d = await response.json();
        if (token !== generation)
            return;
        if (!response.ok)
            throw Error(d.error || 'Analysis failed');
        originLayer.clearLayers();
        L.circleMarker(d.origin, {
            pane: 'originPane',
            radius: 8,
            color: '#fff',
            weight: 3,
            fillColor: '#dc2626',
            fillOpacity: 1
        }).addTo(originLayer);
        $('latitude').value = d.origin[0].toFixed(6);
        $('longitude').value = d.origin[1].toFixed(6);
        results = d.results;
        $('results').querySelector('p').hidden = results.length > 0;
        const bounds = L.latLngBounds([d.origin]);
        for (const r of results) {
            const color = colors[r.rank - 1];
            const layer = L.geoJSON(r.geometry, {
                pane: 'routesPane', style: {
                    color,
                    weight: 5,
                    opacity: .85
                }
            }).addTo(routes);
            if (layer.getBounds().isValid())
                bounds.extend(layer.getBounds());
            const card = document.createElement('div');
            card.className = 'result';
            card.style.setProperty('--route', color);
            const title = document.createElement('strong');
            title.textContent = `${r.rank}. ${r.name}`;
            const metric = document.createElement('b');
            metric.textContent = `${r.travel_min.toFixed(2)} min`;
            const metricLabel = document.createElement('small');
            metricLabel.textContent = 'Modeled full travel time · rank by selected criterion';
            const detail = document.createElement('small');
            detail.textContent = `${(r.length_m / 1000).toFixed(2)} km · Base ${r.base_min.toFixed(2)} · Traffic ${r.traffic_min.toFixed(2)} · Slope-adjusted ${r.slope_adjusted_min.toFixed(2)} · Added cost ${r.barrier_delay_min.toFixed(2)} min`;
            const actions = document.createElement('div');
            actions.className = 'result-actions';
            const view = document.createElement('button');
            view.textContent = 'View route';
            view.onclick = () => {
                for (const c of $('results').querySelectorAll('.result'))
                    c.classList.remove('selected');
                card.classList.add('selected');
                routes.eachLayer(l => l.setStyle({
                    opacity: l === layer ? 1 : .22, weight: l === layer ? 6 : 3
                }));
                if (layer.getBounds().isValid())
                    map.fitBounds(layer.getBounds(), {
                        padding: [35, 35], maxZoom: 15
                    });
            };
            const details = document.createElement('details');
            const summary = document.createElement('summary');
            summary.textContent = 'Analysis details';
            details.append(summary, detail);
            actions.append(view);
            card.append(title, metric, metricLabel, actions, details);
            $('results').append(card);
        }
        if (results.length)
            map.fitBounds(bounds, {
                padding: [35, 35], maxZoom: 15
            });
        $('export').disabled = !results.length;
        message(results.length ? `${results.length} modeled results · snap ${d.snap_m.toFixed(1)} m` : 'No reachable facilities in this model.');
    }
    catch (e) {
        if (token === generation)
            message(e.message);
    }
    finally {
        busy = false;
        $('run').disabled = !origin && !reference;
    }
};

// Export result attributes as CSV with spreadsheet formula protection.
$('export').onclick = () => {
    const cols = ['rank', 'facility_id', 'name', 'length_m', 'base_min', 'traffic_min', 'slope_adjusted_min', 'barrier_delay_min', 'travel_min'];
    const cell = v => '"' + String(v).replace(/^[=+@-]/, "'$&").replaceAll('"', '""') + '"';
    const csv = [cols.join(','), ...results.map(r => cols.map(k => cell(r[k])).join(','))].join('\n');
    const url = URL.createObjectURL(new Blob(['\ufeff', csv], {
        type: 'text/csv'
    }));
    const a = document.createElement('a');
    a.href = url;
    a.download = 'accessibility_results.csv';
    a.click();
    URL.revokeObjectURL(url);
};
// Keep analysis modes separate without changing existing closest-facility settings.
function switchTab(tab) {
    activeTab = tab;
    const isService = tab === 'service';
    $('closestPanel').hidden = isService;
    $('servicePanel').hidden = !isService;
    $('closestTab').setAttribute('aria-pressed', String(!isService));
    $('serviceTab').setAttribute('aria-pressed', String(isService));
    $('mapLegend').hidden = isService && serviceBreaks.length > 0;
    if (isService && serviceBreaks.length && !map.hasLayer(serviceLayer))
        serviceLayer.addTo(map);
    if (!isService && map.hasLayer(serviceLayer))
        map.removeLayer(serviceLayer);
    $('serviceLegend').hidden = !isService || !serviceBreaks.length;
    map.invalidateSize();
}
$('closestTab').onclick = () => switchTab('closest');
$('serviceTab').onclick = () => switchTab('service');

// Invalidate stale service-area results when settings change.
function clearService() {
    serviceToken++;
    serviceLayer.clearLayers();
    serviceBreaks = [];
    $('serviceLegend').hidden = true;
    $('mapLegend').hidden = false;
    $('serviceSummary').replaceChildren();
    $('serviceStatus').textContent = 'Settings changed. Generate service areas.';
}
$('breaks').onchange = clearService;
$('serviceMode').onchange = clearService;
$('serviceBarriers').onchange = clearService;

// Request service-area polygons and render the legend and summary.
$('serviceRun').onclick = async () => {
    if (serviceBusy)
        return;
    const breaks = Array.from($('breaks').querySelectorAll('input:checked'), x => Number(x.value)).sort((a, b) => a - b);
    if (!breaks.length) {
        $('serviceStatus').textContent = 'Select at least one time break.';
        return;
    }
    clearService();
    const token = serviceToken;
    serviceBusy = true;
    $('serviceRun').disabled = true;
    $('serviceStatus').textContent = 'Calculating travel-time zones across the network…';
    try {
        const response = await fetch('/api/service-area', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({
                breaks,
                mode: $('serviceMode').value,
                barriers: $('serviceBarriers').checked
            })
        });
        const d = await response.json();
        if (token !== serviceToken)
            return;
        if (!response.ok)
            throw Error(d.error || 'Service area failed');
        serviceBreaks = d.breaks;
        serviceLayer.addData(d);
        if (!map.hasLayer(serviceLayer))
            serviceLayer.addTo(map);
        const legend = $('serviceLegend');
        legend.replaceChildren();
        const heading = document.createElement('b');
        heading.textContent = 'Modeled travel time';
        legend.append(heading);
        for (let k = 0; k <= serviceBreaks.length + 1; k++) {
            const row = document.createElement('div');
            row.className = 'zone-row';
            const swatch = document.createElement('i');
            swatch.style.background = zoneColor(k);
            row.append(swatch, textNode(zoneLabel(k)));
            legend.append(row);
        }
        const note = document.createElement('small');
        note.textContent = 'Blank: no sampled road. 250 m grid; minimum sampled road time.';
        legend.append(note);
        legend.hidden = activeTab !== 'service';
        $('mapLegend').hidden = activeTab === 'service';
        if (activeTab !== 'service')
            map.removeLayer(serviceLayer);
        const summary = $('serviceSummary');
        for (const f of d.features) {
            const row = document.createElement('div');
            row.className = 'zone-row';
            const swatch = document.createElement('i');
            swatch.style.background = zoneColor(f.properties.zone);
            const n = document.createElement('strong');
            n.textContent = f.properties.cells.toLocaleString();
            row.append(swatch, textNode(zoneLabel(f.properties.zone)), n);
            summary.append(row);
        }
        $('serviceStatus').textContent = `${d.facility_count} modeled facilities · ${d.sampled_cells.toLocaleString()} sampled grid cells (250 m). Counts are cells, not population or exact area.`;
        if (boundary)
            map.fitBounds(boundary.getBounds());
    }
    catch (e) {
        if (token === serviceToken)
            $('serviceStatus').textContent = e.message;
    }
    finally {
        serviceBusy = false;
        $('serviceRun').disabled = false;
    }
};
map.on('overlayremove overlayadd', e => {
    if (e.layer === serviceLayer) {
        const visible = activeTab === 'service' && serviceBreaks.length > 0 && map.hasLayer(serviceLayer);
        $('serviceLegend').hidden = !visible;
        $('mapLegend').hidden = visible;
    }
});
