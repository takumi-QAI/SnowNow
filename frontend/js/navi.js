/**
 * ナビ: 地図で地点を選び、道の危険度を計算する。
 * 料金プラン（無料・Pro・Max）で、できることが変わる。違いの中身は、app.py の plans.py に書いてある。
 *   無料 … 出発地と目的地だけ。手動で更新
 *   Pro  … 経由地・除雪車が通った道の反映・到着地の様子・到着予定を送る・自動更新・車両ごとの登録
 *   Max  … Pro の全部 ＋ 全車両の一覧・CSV
 */
import { api } from './api.js';
import { clock, esc } from './format.js';
import * as map from './map.js';
import { adviceHtml, bestOf, fleetRowsHtml, metaText, routeCardsHtml, segmentsCsv, shareText } from './navi-result.js';

const STORE_KEY = 'snownow.navi.v1';
const NEAR_STATION_KM = 15;      // 地点の説明に、観測所の名前を出すのは、この距離まで
const $ = (id) => document.getElementById(id);

const state = {
  plans: {},                                   // プランの設定（/api/v1/plans から）
  planId: 'free',
  freeStops: [],                               // 無料プランの地点（保存しない）
  vehicles: [{ name: '1号車', stops: [] }],     // Pro・Max: 車両ごとの地点（このブラウザーに保存）
  vehicleIndex: 0,
  result: null,                                // 最後の計算の結果
  busy: false,
  active: false,                               // ナビのタブが、開いているか
  timer: null,                                 // 自動更新のタイマー
  stations: [],                                // 観測所（地点の説明に、名前を出す）
  getSettings: () => ({}),
};

const plan = () => state.plans[state.planId];
const isFree = () => state.planId === 'free';
const vehicle = () => state.vehicles[state.vehicleIndex];
const stops = () => (isFree() ? state.freeStops : vehicle().stops);

// ---------- 保存（Pro・Max の車両とルート） ----------
function save() {
  try {
    localStorage.setItem(STORE_KEY, JSON.stringify({
      planId: state.planId, vehicles: state.vehicles, vehicleIndex: state.vehicleIndex,
    }));
  } catch { /* 保存できないブラウザーでも、そのまま使える */ }
}

function restore() {
  try {
    const saved = JSON.parse(localStorage.getItem(STORE_KEY) || '{}');
    if (state.plans[saved.planId]) state.planId = saved.planId;
    if (Array.isArray(saved.vehicles) && saved.vehicles.length) {
      state.vehicles = saved.vehicles;
      state.vehicleIndex = Math.min(saved.vehicleIndex || 0, saved.vehicles.length - 1);
    }
  } catch { /* 壊れた保存データは、使わない */ }
}

// ---------- 画面に出す ----------
function guide(text, warn = false) {
  $('navi-guide').textContent = text;
  $('navi-guide').classList.toggle('warn', warn);
}

function defaultGuide() {
  const count = stops().length;
  if (count === 0) return guide('地図をタップして、出発地を選んでください。');
  if (count === 1) return guide('次に、目的地を選んでください。');
  if (isFree()) return guide('「危険度を計算」を押してください。');
  guide('「危険度を計算」を押してください。地図をタップすると、行き先を足せます（最後の地点が、目的地）。');
}

/** 地点の近くの観測所の名前（目印の代わり）。近くに無ければ、空。 */
function nearStation(p) {
  let best = null;
  for (const s of state.stations) {
    const km = Math.hypot((s.lat - p.lat) * 111, (s.lon - p.lng) * 90);   // おおよその距離
    if (km <= NEAR_STATION_KM && (!best || km < best.km)) best = { km, name: s.name };
  }
  return best ? `観測所「${best.name}」の近く` : '';
}

function renderPlan() {
  const p = plan();
  $('plan-switch').innerHTML = Object.values(state.plans).map((x) => `
    <button type="button" role="radio" aria-checked="${x.id === p.id}" data-plan="${x.id}">
      ${x.recommended ? '<span class="recommend">おすすめ</span>' : ''}${esc(x.label)}<small>${esc(x.audience)}</small>
    </button>`).join('');
  $('plan-line').textContent = `${p.label}プラン（${p.price}）で、できること`;
  $('plan-features').innerHTML = p.features.map((f) => `<li>${esc(f)}</li>`).join('');
  $('vehicle-card').hidden = p.vehicles < 2;
  $('fleet-card').hidden = !p.fleet_view;
  $('vehicle').innerHTML = state.vehicles.map((v, i) =>
    `<option value="${i}"${i === state.vehicleIndex ? ' selected' : ''}>${esc(v.name)}（地点 ${v.stops.length}）</option>`).join('');
}

function renderStops() {
  const list = stops();
  $('stops').innerHTML = list.map((p, i) => `
    <li>
      <span class="stop-pin">${map.stopMark(i, list.length)}</span>
      <span class="stop-text">${map.stopName(i, list.length)}
        <small>${esc(nearStation(p) || `北緯${p.lat.toFixed(4)}・東経${p.lng.toFixed(4)}`)}</small></span>
      <button type="button" class="icon-btn" data-remove="${i}" aria-label="${map.stopName(i, list.length)}を消す">×</button>
    </li>`).join('');
  $('navi-go').disabled = list.length < 2 || state.busy;
  if (state.active) map.drawStops(list);
}

function renderResult() {
  const r = state.result;
  $('navi-result').hidden = !r;
  if (!r) return;
  $('navi-advice').innerHTML = adviceHtml(r);
  $('navi-routes').innerHTML = routeCardsHtml(r);
  $('navi-meta').textContent = metaText(r);
  $('navi-share').hidden = !plan().arrival_notes;
  $('navi-csv').hidden = !plan().export_csv;
  if (state.active) map.drawRoutes(r.routes);
}

/** 自動更新の説明と、次の更新の予約（Pro・Max）。 */
function scheduleAuto() {
  clearTimeout(state.timer);
  const minutes = plan().auto_refresh_min;
  $('navi-auto').hidden = false;
  if (!minutes) {
    $('navi-auto').textContent = '無料プランは、手動で更新します（自動更新は、Pro プランから）。';
  } else if (!state.result || !state.active) {
    $('navi-auto').textContent = `計算すると、${minutes}分ごとに、自動で更新します。`;
  } else {
    const next = new Date(Date.now() + minutes * 60 * 1000);
    $('navi-auto').textContent = `${minutes}分ごとに、自動で更新します（最後の更新 ${clock(new Date())}・次は ${clock(next)}）。`;
    state.timer = setTimeout(compute, minutes * 60 * 1000);
  }
}

function renderAll() {
  renderPlan();
  renderStops();
  renderResult();
  scheduleAuto();
  defaultGuide();
}

// ---------- 操作 ----------
/** 地点やプランが変わったら、前の結果は、もう合わないので、消す。 */
function resetResult() {
  state.result = null;
  $('fleet-table').hidden = true;
  if (state.active) map.clearNavi();
  save();
  renderAll();
}

function addStop(latlng) {
  if (!state.active || state.busy) return;
  const limit = plan().max_stops;
  if (stops().length >= limit) {
    return guide(isFree() ? '無料プランは、出発地と目的地だけです。経由地の登録は、Pro プランで使えます。'
      : `地点は、${limit}か所までです。`, true);
  }
  stops().push({ lat: Number(latlng.lat.toFixed(5)), lng: Number(latlng.lng.toFixed(5)) });
  resetResult();
}

async function compute() {
  if (stops().length < 2 || state.busy) return;
  state.busy = true;
  $('navi-go').disabled = true;
  guide('計算中です（はじめての道は、10〜30秒ほど、かかります）…');
  try {
    state.result = await api.route(state.getSettings(), stops(), state.planId);
    renderResult();
    guide('計算できました。');
  } catch (error) {
    guide(error.message, true);
  } finally {
    state.busy = false;
    $('navi-go').disabled = stops().length < 2;
    scheduleAuto();
  }
}

/** 到着先の人に、到着予定を送る（スマホは「共有」、PCは、文をコピー）。 */
async function share() {
  const text = shareText(state.result, isFree() ? '' : vehicle().name);
  try {
    if (navigator.share) {
      await navigator.share({ text });
    } else {
      await navigator.clipboard.writeText(text);
      guide('到着予定の文を、コピーしました。メールなどに、貼り付けて送れます。');
    }
  } catch (error) {
    if (error.name !== 'AbortError') guide('送れませんでした。', true);
  }
}

function saveCsv() {
  const blob = new Blob([`﻿${segmentsCsv(state.result)}`], { type: 'text/csv' });   // ﻿: Excel で文字化けしないため
  const link = document.createElement('a');
  link.href = URL.createObjectURL(blob);
  link.download = `SnowNow_${vehicle().name}_${new Date().toISOString().slice(0, 16).replace(/[-:T]/g, '')}.csv`;
  link.click();
  URL.revokeObjectURL(link.href);
}

/** Max プラン: 全部の車両のルートを、順番に計算して、危険度の高い順に並べる。 */
async function computeFleet() {
  if (state.busy) return;
  state.busy = true;
  clearTimeout(state.timer);
  const rows = [];
  for (const [i, v] of state.vehicles.entries()) {
    if (v.stops.length < 2) {
      rows.push({ name: v.name, note: '地点が、まだ登録されていません' });
      continue;
    }
    guide(`全車両を計算中です（${i + 1}／${state.vehicles.length}台目）…`);
    try {
      const result = await api.route(state.getSettings(), v.stops, state.planId);
      rows.push({ name: v.name, best: bestOf(result), goal: result.arrival.at(-1) });
    } catch (error) {
      rows.push({ name: v.name, note: error.message });
    }
  }
  rows.sort((a, b) => (b.best?.danger_avg ?? -1) - (a.best?.danger_avg ?? -1));
  $('fleet-table').tBodies[0].innerHTML = fleetRowsHtml(rows);
  $('fleet-table').hidden = false;
  state.busy = false;
  guide('全車両を、計算しました。');
  scheduleAuto();
}

function addVehicle() {
  if (state.vehicles.length >= plan().vehicles) return guide(`車両は、${plan().vehicles}台までです。`, true);
  const name = window.prompt('車両の名前', `${state.vehicles.length + 1}号車`);
  if (!name || !name.trim()) return;
  state.vehicles.push({ name: name.trim().slice(0, 20), stops: [] });
  state.vehicleIndex = state.vehicles.length - 1;
  resetResult();
}

function removeVehicle() {
  if (state.vehicles.length < 2) return guide('車両は、1台は、残してください。', true);
  if (!window.confirm(`「${vehicle().name}」と、そのルートを、消しますか？`)) return;
  state.vehicles.splice(state.vehicleIndex, 1);
  state.vehicleIndex = 0;
  resetResult();
}

function bindEvents() {
  $('plan-switch').addEventListener('click', (event) => {
    const button = event.target.closest('[data-plan]');
    if (!button) return;
    state.planId = button.dataset.plan;
    resetResult();
  });
  $('stops').addEventListener('click', (event) => {
    const button = event.target.closest('[data-remove]');
    if (!button || state.busy) return;
    stops().splice(Number(button.dataset.remove), 1);
    resetResult();
  });
  $('vehicle').addEventListener('change', (event) => {
    state.vehicleIndex = Number(event.target.value);
    resetResult();
  });
  $('navi-clear').addEventListener('click', () => {
    stops().length = 0;
    resetResult();
  });
  $('navi-go').addEventListener('click', compute);
  $('navi-share').addEventListener('click', share);
  $('navi-csv').addEventListener('click', saveCsv);
  $('fleet-go').addEventListener('click', computeFleet);
  $('vehicle-add').addEventListener('click', addVehicle);
  $('vehicle-remove').addEventListener('click', removeVehicle);
  map.onMapClick(addStop);
}

// ---------- 外から呼ぶ ----------
/** はじめに1回。getSettings: 上の帯で選んだ内容を返す関数。startPlan: 最初に選ぶプラン（あれば）。 */
export async function initNavi({ getSettings, startPlan }) {
  state.getSettings = getSettings;
  const data = await api.plans();
  state.plans = Object.fromEntries(data.plans.map((p) => [p.id, p]));
  state.planId = data.default;
  restore();
  if (state.plans[startPlan]) state.planId = startPlan;
  bindEvents();
  renderAll();
}

/** ナビのタブを、開いた・閉じたとき。 */
export function setNaviActive(active) {
  state.active = active;
  map.setPicking(active);
  if (!active) {
    clearTimeout(state.timer);
    map.clearNavi();
    return;
  }
  renderStops();
  renderResult();
  scheduleAuto();
}

/** 観測所のデータが、新しくなったとき（地点の説明に出す、観測所の名前を直す）。 */
export function setNaviStations(stations) {
  state.stations = stations;
  if (Object.keys(state.plans).length) renderStops();
}

/** 上の帯で、データ（いま・過去の日）を変えたとき。前の結果は、もう合わないので、消す。 */
export function clearNaviResult() {
  if (Object.keys(state.plans).length && state.result) resetResult();
}
