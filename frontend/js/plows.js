/** 除雪車: 位置を定期的に読み、地図と「除雪車」のカードに出す。 */
import { api } from './api.js';
import { ago, esc } from './format.js';
import { drawPlows } from './map.js';

// 画面が app.py に聞く間隔。kintone を読むのは、app.py が「20秒に1回まで」に、おさえている
const POLL_MS = 10 * 1000;

const box = () => document.getElementById('plow-box');

function vehicleRow(v) {
  const facts = [`最後の位置は、${ago(v.age_sec)}`];
  if (v.speed_kmh != null && !v.stale) facts.push(`時速${v.speed_kmh}km`);
  facts.push(`通った跡 ${v.trail_km}km`);
  if (v.num_sat != null) facts.push(`衛星 ${v.num_sat}個`);
  return `<div class="plow-row">
    <strong>${esc(v.id)}</strong>
    <span class="tag">${esc(v.status_label)}</span>
    <span class="small">${esc(facts.join('・'))}</span>
    ${v.stale ? '<span class="small warn-text">古い位置です。いまの位置とは、限りません。</span>' : ''}
  </div>`;
}

function render(data) {
  if (!data.configured) {
    box().innerHTML = `<p class="small">${esc(data.message)}</p>`;
    return;
  }
  const error = data.error ? `<p class="small warn-text">${esc(data.error)}（下は、最後に読めた位置です）</p>` : '';
  const rows = data.vehicles.length
    ? data.vehicles.map(vehicleRow).join('')
    : '<p class="small">除雪車の位置は、まだ届いていません。</p>';
  box().innerHTML = `${error}${rows}
    <p class="small">位置は、除雪車に載せた端末（Spresense のGPS と M5 AtomS3R）から、kintone を通って届きます。点線は、直近${data.trail_hours}時間に通った跡です。</p>`;
}

async function poll() {
  try {
    const data = await api.plows();
    drawPlows(data.vehicles);
    render(data);
  } catch (error) {
    box().innerHTML = `<p class="small warn-text">${esc(error.message)}</p>`;
  }
}

export function startPlows() {
  poll();
  setInterval(poll, POLL_MS);
}
