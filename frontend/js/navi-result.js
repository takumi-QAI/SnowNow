/** ナビの結果を、画面に出す形（HTML・送る文・CSV）にする。計算や通信は、しない。 */
import { celsius, clock, cm, dateTime, esc, LEVEL_LABEL, levelChip } from './format.js';
import { stopName } from './map.js';

/** おすすめの道。 */
export const bestOf = (result) => result.routes.find((r) => r.recommended);

/** 所要時間（例 25分・4時間56分）。 */
function duration(minutes) {
  return minutes < 60 ? `${minutes}分` : `${Math.floor(minutes / 60)}時間${minutes % 60}分`;
}

const dangerChip = (level) => (level ? levelChip(level, `危険度 ${LEVEL_LABEL[level]}`) : '—');

/** 経由地があるとき: 行程（地点から次の地点まで）ごとの表。 */
function legsTable(route, stopCount) {
  if (route.legs.length < 2) return '';
  const rows = route.legs.map((leg) => `<tr>
      <td>${stopName(leg.index, stopCount)} → ${stopName(leg.index + 1, stopCount)}</td>
      <td>${leg.distance_km}km・${duration(leg.duration_min)}</td>
      <td>${dangerChip(leg.level)}</td>
    </tr>`).join('');
  return `<div class="table-wrap"><table>
    <thead><tr><th>行程</th><th>道のり</th><th>危険度</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}

export function adviceHtml(result) {
  return result.advice.map((text) => `<li>${esc(text)}</li>`).join('');
}

export function routeCardsHtml(result) {
  const compared = result.routes.length > 1;
  return result.routes.map((r) => `
    <div class="route-card${r.recommended ? ' best' : ''}">
      <p class="route-head">${esc(r.name)}
        ${r.recommended && compared ? '<span class="best-mark">おすすめ</span>' : ''}${dangerChip(r.level)}</p>
      <p class="route-facts">
        <span>${r.distance_km}km・${duration(r.duration_min)}</span>
        <span>危険度 平均${r.danger_avg}／最大${r.danger_max}</span>
        <span>いちばん急な坂 ${r.max_grade_pct}%</span>
        <span>積雪の区間 ${r.snow_km}km</span>
        ${r.plowed_km ? `<span>除雪車が通った区間 ${r.plowed_km}km</span>` : ''}
      </p>
      ${legsTable(r, result.stops.length)}
    </div>`).join('');
}

export function metaText(result) {
  const far = result.far_station
    ? `注意: 観測所が、最大${result.max_station_km}km 離れている区間があります。そこの危険度は、あてになりません。` : '';
  return `${far}積雪データ: 観測 ${dateTime(result.observed_at)}（${result.attribution}）`;
}

/** 到着先の人に送る文（出発した時刻と、着く予定の時刻）。 */
export function shareText(result, who) {
  const best = bestOf(result);
  const now = new Date();
  const arrival = new Date(now.getTime() + best.duration_min * 60 * 1000);
  return `【SnowNow】${who ? `${who}が、` : ''}${clock(now)}に出発しました。`
    + `到着は、${clock(arrival)}ごろの予定です（${best.distance_km}km・道の危険度は「${LEVEL_LABEL[best.level]}」）。`
    + '雪道では、遅れることがあります。';
}

/** CSV の1マス。カンマなどを含むときは "" で囲む。表計算ソフトが「式」と読む文字で始まる文は、' を付ける。 */
function csvCell(value) {
  let text = String(value);
  if (typeof value === 'string' && /^[=+\-@]/.test(text)) text = `'${text}`;
  return /[",\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

/** おすすめの道の、区間ごとの表（運行の記録用）。 */
export function segmentsCsv(result) {
  const head = ['番号', '行程', '出発からの距離(km)', '長さ(m)', '勾配(%)', '危険度', '段階',
    '積雪(cm)', '除雪車が通過', '近くの観測所', '観測所までの距離(km)'];
  const rows = bestOf(result).segments.map((s, i) => [
    i + 1, s.leg + 1, (s.start_m / 1000).toFixed(2), s.dist_m, s.grade_pct, s.danger, LEVEL_LABEL[s.level],
    s.snow_cm, s.plowed ? 'はい' : 'いいえ', s.station, s.station_km,
  ]);
  return [head, ...rows].map((row) => row.map(csvCell).join(',')).join('\r\n');
}

/** 全車両の一覧（Max プラン）の行。rows: [{ name, best?, goal?, note? }] */
export function fleetRowsHtml(rows) {
  return rows.map((row) => {
    if (!row.best) return `<tr><td>${esc(row.name)}</td><td colspan="4">${esc(row.note)}</td></tr>`;
    const goal = row.goal ? `${esc(row.goal.station)}: 積雪 ${cm(row.goal.snow_depth_cm)}・${celsius(row.goal.temp_c)}` : '—';
    return `<tr>
      <td>${esc(row.name)}</td>
      <td>${row.best.distance_km}km・${duration(row.best.duration_min)}</td>
      <td>${dangerChip(row.best.level)} 平均${row.best.danger_avg}</td>
      <td>${row.best.snow_km}km</td>
      <td>${goal}</td>
    </tr>`;
  }).join('');
}
