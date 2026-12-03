/* Asamblea — el área delimitada dibujada en un mapa (3-dic-2026, docs/30 fase 6). Usa el mismo Leaflet y los mismos mosaicos de OpenStreetMap que «Dirección con mapa» (static/js/gw-map.js).
   Cada toque en el mapa agrega un punto; con 3 o más queda el área (polígono). Sin dibujo vale el círculo de centro y radio de siempre, que aquí solo se muestra.
   API: AsMap.open(host, geo, onChange) · AsMap.value() → [[lat, lng], …] · AsMap.undo() · AsMap.clear() · AsMap.center(lat, lng) · AsMap.circle(lat, lng, radio)
   Si el mapa no carga (sin internet), el área se sigue pudiendo definir con centro y radio: nada se bloquea. */
(function (root) {
  'use strict';
  var map = null, L = null, pts = [], markers = [], shape = null, ring = null, notify = null;

  function redraw() {
    if (!map) return;
    markers.forEach(function (m) { map.removeLayer(m); }); markers = [];
    if (shape) { map.removeLayer(shape); shape = null; }
    pts.forEach(function (p) { markers.push(L.circleMarker(p, { radius: 6, weight: 2 }).addTo(map)); });
    if (pts.length >= 3) shape = L.polygon(pts, { weight: 3, fillOpacity: 0.18 }).addTo(map);
    else if (pts.length === 2) shape = L.polyline(pts, { weight: 3, dashArray: '6 6' }).addTo(map);
    if (ring) ring.setStyle({ opacity: pts.length >= 3 ? 0.25 : 0.9, fillOpacity: pts.length >= 3 ? 0 : 0.12 });
    if (notify) notify(pts.length);
  }
  function circle(lat, lng, radius) {
    if (!map) return;
    if (ring) { map.removeLayer(ring); ring = null; }
    if (lat == null || lng == null || isNaN(lat) || isNaN(lng)) return;
    ring = L.circle([lat, lng], { radius: Math.max(20, Number(radius) || 150), weight: 2, dashArray: '4 6' }).addTo(map);
    redraw();
  }
  function open(host, geo, onChange) {
    notify = onChange || null;
    pts = ((geo && geo.polygon) || []).map(function (p) { return [Number(p[0]), Number(p[1])]; });
    if (map) { redraw(); return Promise.resolve(true); }
    if (!root.GWMap || !root.GWMap.loadLeaflet) return Promise.resolve(false);
    return root.GWMap.loadLeaflet().then(function (lib) {
      L = lib;
      var has = geo && geo.lat != null && geo.lng != null;
      map = L.map(host, { scrollWheelZoom: false }).setView(pts.length ? pts[0] : has ? [geo.lat, geo.lng] : [4.6097, -74.0817], pts.length || has ? 18 : 6);
      L.tileLayer(root.GWMap.TILE_URL, { maxZoom: 19, attribution: '© OpenStreetMap' }).addTo(map);
      map.on('click', function (e) {
        if (pts.length >= 40) return;
        pts.push([Math.round(e.latlng.lat * 1e6) / 1e6, Math.round(e.latlng.lng * 1e6) / 1e6]); redraw();
      });
      if (has) circle(geo.lat, geo.lng, geo.radius_m);
      redraw();
      if (pts.length >= 3) map.fitBounds(L.latLngBounds(pts).pad(0.4));
      setTimeout(function () { map.invalidateSize(); }, 200);
      return true;
    }).catch(function () { return false; });
  }
  root.AsMap = {
    open: open, circle: circle,
    value: function () { return pts.length >= 3 ? pts.slice() : []; },
    count: function () { return pts.length; },
    undo: function () { pts.pop(); redraw(); },
    clear: function () { pts = []; redraw(); },
    center: function (lat, lng) { if (map) map.setView([lat, lng], 18); },
    resize: function () { if (map) map.invalidateSize(); }
  };
})(window);
