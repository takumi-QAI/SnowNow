/** 地図（Leaflet）。観測所・除雪車・ナビの道と地点を、重ねて出す。 */
import { ago, celsius, cm, esc, LEVEL_LABEL } from './format.js';

const L = window.L;
const HOME = [36.65, 137.25];   // 最初に出す場所（富山県）
// 縮小の下限を 9 にしている（チームの決定 2026-11-21）:
// 国土地理院の標準地図は、ズーム 5〜8（日本全体が見える縮尺）では、出典のほかに、海岸線などの
// データの出所も書く決まりがある。その表示をしなくて済むよう、9 より縮小できなくした。
const MIN_ZOOM = 9;
const FIT = { padding: [30, 30], maxZoom: 11, animate: false };

const LEGENDS = {
  safety: '丸の数字は、積雪（cm）。色は、危険度',
  navi: '線の色は、道の危険度。紫のふちは、除雪車が通った道',
  priority: '丸の数字は、除雪優先度。紫のふちは、除雪車が通った所',
};
const PRIORITY_LABEL = { low: 'あとで', mid: '次に', high: 'すぐ' };

let map;
const layers = {};
const stationMarkers = new Map();   // 観測所の番号 → 地図のしるし

const cssColor = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const pin = (html, size) => L.divIcon({ className: '', html, iconSize: [size, size], iconAnchor: [size / 2, size / 2] });

export function initMap() {
  map = L.map('map', { minZoom: MIN_ZOOM, zoomAnimation: false, fadeAnimation: false, markerZoomAnimation: false })
    .setView(HOME, 10);
  L.tileLayer('https://cyberjapandata.gsi.go.jp/xyz/std/{z}/{x}/{y}.png', {
    attribution: '<a href="https://maps.gsi.go.jp/development/ichiran.html" target="_blank" rel="noopener">国土地理院</a>',
    maxZoom: 18,
  }).addTo(map);
  for (const name of ['stations', 'routes', 'stops', 'plows']) layers[name] = L.layerGroup().addTo(map);
  // 画面の並びが変わると、地図の大きさも変わるので、地図に知らせる
  new ResizeObserver(() => map.invalidateSize()).observe(document.getElementById('map'));
}

/** 地図の下の、色の説明。 */
export function setLegend(tab) {
  const labels = tab === 'priority' ? PRIORITY_LABEL : LEVEL_LABEL;
  const dot = (color, text, shape = '') => `<span><i style="background:${color}${shape}"></i>${text}</span>`;
  document.getElementById('legend').innerHTML = `<span>${LEGENDS[tab]}</span>`
    + ['low', 'mid', 'high'].map((level) => dot(cssColor(`--${level}`), labels[level])).join('')
    + dot(cssColor('--plow'), '除雪車', ';border-radius:3px');
}

// ---------- 観測所 ----------
function stationIcon(s, mode, dim) {
  const byPriority = mode === 'priority';
  const value = byPriority ? s.priority : s.snow_depth_cm;
  const classes = ['st', `st-${byPriority ? s.priority_level : s.level}`];
  if (!value) classes.push('st-zero');
  if (dim) classes.push('st-dim');
  if (byPriority && s.plowed) classes.push('st-plowed');
  return pin(`<div class="${classes.join(' ')}">${Math.round(value)}</div>`, 34);
}

function stationPopup(s, mode) {
  const rows = [
    `積雪 ${cm(s.snow_depth_cm)}`,
    `降った雪: 1時間 ${cm(s.snow1h_cm)}・6時間 ${cm(s.snow6h_cm)}`,
    `気温 ${celsius(s.temp_c)}`,
    `危険度 ${s.danger}（${s.level_label}）`,
  ];
  if (mode === 'priority') {
    rows.push(`除雪優先度 ${s.priority}（${s.priority_label}）`);
    rows.push(s.plowed ? `除雪車が、約${s.plowed_min_ago}分前に、近くを通過` : '直近3時間、近くを通った除雪車は、なし');
  }
  const missing = s.missing.length ? `<p class="small">データなし: ${esc(s.missing.join('・'))}（点に入れていません）</p>` : '';
  return `<p class="popup-title">${esc(s.name)} <small>${esc(s.pref)}</small></p>
    <ul class="popup-list">${rows.map((r) => `<li>${esc(r)}</li>`).join('')}</ul>
    <p class="small">危険度の内訳: ${esc(s.reasons.join('、'))}</p>${missing}`;
}

/** 観測所を、地図に出す。mode: 'danger'（積雪と危険度）| 'priority'（除雪優先度）。dim: 薄く出す。 */
export function drawStations(stations, { mode = 'danger', dim = false } = {}) {
  layers.stations.clearLayers();
  stationMarkers.clear();
  for (const s of stations) {
    const marker = L.marker([s.lat, s.lon], {
      icon: stationIcon(s, mode, dim),
      zIndexOffset: Math.round(mode === 'priority' ? s.priority : s.danger),   // 危ない所を、上に出す
    }).bindPopup(() => stationPopup(s, mode));
    marker.addTo(layers.stations);
    stationMarkers.set(s.id, marker);
  }
}

/** 点のリスト [{lat, lon}] が、全部入るように、地図を動かす。 */
export function fitTo(points) {
  if (points.length) map.fitBounds(L.latLngBounds(points.map((p) => [p.lat, p.lon])), FIT);
}

/** その観測所へ、地図を動かして、説明を開く。 */
export function focusStation(id) {
  const marker = stationMarkers.get(id);
  if (!marker) return;
  map.setView(marker.getLatLng(), Math.max(map.getZoom(), 11), { animate: false });
  marker.openPopup();
}

// ---------- 除雪車 ----------
export function drawPlows(vehicles) {
  layers.plows.clearLayers();
  for (const v of vehicles) {
    const color = cssColor(v.stale ? '--sub' : '--plow');
    if (v.trail.length > 1) {
      L.polyline(v.trail, { color, weight: 5, opacity: 0.75, dashArray: '1 9', lineCap: 'round' }).addTo(layers.plows);
    }
    const facts = [`${v.status_label}（最後の位置は、${ago(v.age_sec)}）`];
    if (v.speed_kmh != null) facts.push(`速さ 時速${v.speed_kmh}km`);
    facts.push(`通った跡 ${v.trail_km}km`);
    L.marker([v.lat, v.lon], { icon: pin(`<div class="plow-pin${v.stale ? ' stale' : ''}">除</div>`, 30), zIndexOffset: 2000 })
      .bindPopup(`<p class="popup-title">除雪車 ${esc(v.id)}</p>
        <ul class="popup-list">${facts.map((f) => `<li>${esc(f)}</li>`).join('')}</ul>`)
      .addTo(layers.plows);
  }
}

// ---------- ナビ（地点と道） ----------
/** 地点の呼び名（出発地・経由地1・…・目的地）。 */
export function stopName(index, count) {
  if (index === 0) return '出発地';
  return index === count - 1 ? '目的地' : `経由地${index}`;
}

/** 地点のしるしの文字（出・1・2・…・着）。 */
export function stopMark(index, count) {
  if (index === 0) return '出';
  return index === count - 1 ? '着' : String(index);
}

export function drawStops(stops) {
  layers.stops.clearLayers();
  stops.forEach((p, i) => {
    L.marker([p.lat, p.lng], { icon: pin(`<div class="stop-pin">${stopMark(i, stops.length)}</div>`, 30), zIndexOffset: 3000 })
      .bindTooltip(stopName(i, stops.length))
      .addTo(layers.stops);
  });
}

/** 道を、区間ごとに、危険度の色で出す。おすすめの道を太く、上に出す。 */
export function drawRoutes(routes) {
  layers.routes.clearLayers();
  const bounds = L.latLngBounds([]);
  const ordered = [...routes].sort((a, b) => a.recommended - b.recommended);
  for (const route of ordered) {
    for (const s of route.segments) {
      const line = [[s.lat1, s.lon1], [s.lat2, s.lon2]];
      bounds.extend(line);
      if (s.plowed) {
        L.polyline(line, { color: cssColor('--plow'), weight: route.recommended ? 13 : 9, opacity: 0.6 }).addTo(layers.routes);
      }
      L.polyline(line, {
        color: cssColor(`--${s.level}`), weight: route.recommended ? 7 : 4, opacity: route.recommended ? 1 : 0.65,
      }).bindTooltip(`${route.name}・危険度 ${s.danger}（${LEVEL_LABEL[s.level]}）・坂 ${s.grade_pct}%・`
        + `積雪 ${cm(s.snow_cm)}（${s.station}）${s.plowed ? '・除雪車が通過' : ''}`).addTo(layers.routes);
    }
  }
  if (bounds.isValid()) map.fitBounds(bounds, { ...FIT, maxZoom: 14 });
}

export function clearNavi() {
  layers.routes.clearLayers();
  layers.stops.clearLayers();
}

/** 地図をタップしたときに呼ぶ関数を、登録する（ナビで、地点を選ぶ）。 */
export function onMapClick(handler) {
  map.on('click', (event) => handler(event.latlng));
}

/** 地点を選んでいる間は、カーソルを十字にする。 */
export function setPicking(on) {
  document.getElementById('map').classList.toggle('picking', on);
}
