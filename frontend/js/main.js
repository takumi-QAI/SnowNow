/**
 * SnowNow の画面の入口。上の帯（地域・データ）とタブを受け持ち、各タブの部品を呼ぶ。
 *   safety.js   積雪安全マップ（一般・無料）
 *   navi.js     ナビ（無料・Pro・Max）
 *   priority.js 除雪優先度（除雪業者・無料）
 *   plows.js    除雪車の位置（全タブ共通）
 *   map.js      地図
 */
import { api } from './api.js';
import { clock, dateTime } from './format.js';
import * as map from './map.js';
import { clearNaviResult, initNavi, setNaviActive, setNaviStations } from './navi.js';
import { startPlows } from './plows.js';
import { renderPriority } from './priority.js';
import { renderSafety } from './safety.js';

const SNOW_REFRESH_MS = 10 * 60 * 1000;   // 積雪は、10分ごとに、読み直す（気象庁のデータは、1時間ごと）
const PRIORITY_REFRESH_MS = 60 * 1000;    // 除雪優先度は、除雪車が動くので、1分ごと
const PREF_KEY = 'snownow.pref';
const HOME_PREF = '富山県';
const TOYAMA = 'toyama';
const WIDE_SCREEN = 960;                  // これ以上の幅では、地図が、横に並ぶ（style.css と同じ値）
const TABS = ['safety', 'navi', 'priority'];

const $ = (id) => document.getElementById(id);
const state = { tab: 'safety', snow: null, priority: null };

// ---------- 上の帯（地域・データ） ----------
/** いま選んでいる内容（API に、そのまま渡す）。 */
function settings() {
  const source = $('source').value;
  if (source !== TOYAMA) return { source, pref: $('pref').value };
  return { source, pref: HOME_PREF, date: $('date').value, hour: $('hour').value };
}

function setStatus(text, isError = false) {
  $('status').textContent = text;
  $('status').classList.toggle('error', isError);
}

/** 地域の選択肢を、データにある都道府県で、作り直す。 */
function fillRegions(snow) {
  const select = $('pref');
  const chosen = snow.source === TOYAMA ? HOME_PREF : select.value;
  const options = snow.regions.map((r) => new Option(`${r.name}${r.snowy ? `（積雪 ${r.snowy}か所）` : ''}`, r.name));
  select.replaceChildren(new Option('全国', 'all'), ...options);
  select.value = [...select.options].some((o) => o.value === chosen) ? chosen : 'all';
  select.disabled = snow.source === TOYAMA;
}

function showDateControls() {
  const past = $('source').value === TOYAMA;
  $('date-box').hidden = !past;
  $('hour-box').hidden = !past;
}

// ---------- データを読んで、出す ----------
const inRegion = (stations, pref) => (pref === 'all' ? stations : stations.filter((s) => s.pref === pref));

/** リストの行を押したとき: 地図を、その観測所へ動かす（スマホでは、地図が見える所まで、画面も動かす）。 */
function pickStation(id) {
  map.focusStation(id);
  if (window.innerWidth < WIDE_SCREEN) document.querySelector('.map-area').scrollIntoView({ block: 'center' });
}

function drawMap() {
  map.setLegend(state.tab);
  if (state.tab === 'priority' && state.priority) {
    map.drawStations(state.priority.points, { mode: 'priority' });
  } else if (state.snow) {
    map.drawStations(state.snow.stations, { dim: state.tab === 'navi' });
  }
}

async function loadPriority() {
  state.priority = await api.priority(settings());
  renderPriority(state.priority, pickStation);
}

/** 積雪データを読み直して、画面を作り直す。fit: 選んだ地域が見えるように、地図を動かすか。 */
async function load({ fit = false } = {}) {
  setStatus('読み込み中です（「過去の日」は、はじめは、20秒ほど、かかります）…');
  try {
    const snow = await api.snow(settings());
    state.snow = snow;
    fillRegions(snow);
    if (snow.available_dates) Object.assign($('date'), snow.available_dates);   // 選べる日の範囲（min・max）
    renderSafety(snow, pickStation);
    setNaviStations(snow.stations);
    if (state.tab === 'priority') await loadPriority();
    drawMap();
    if (fit) map.fitTo(inRegion(snow.stations, snow.pref));
    setStatus(`${snow.source_label}・観測 ${dateTime(snow.observed_at)}｜画面の更新 ${clock(new Date())}`);
  } catch (error) {
    setStatus(error.message, true);
  }
}

// ---------- タブ ----------
async function showTab(tab) {
  state.tab = tab;
  for (const button of document.querySelectorAll('.tabs [role="tab"]')) {
    button.setAttribute('aria-selected', String(button.dataset.tab === tab));
  }
  for (const view of document.querySelectorAll('[data-view]')) view.hidden = view.dataset.view !== tab;
  $('plow-card').hidden = tab === 'navi';
  setNaviActive(tab === 'navi');
  if (tab === 'priority') {
    try {
      await loadPriority();
    } catch (error) {
      setStatus(error.message, true);
    }
  }
  drawMap();
}

// ---------- はじめに ----------
/** アドレスの ?tab=navi&plan=pro&source=toyama&date=2026-02-01&hour=7&pref=富山県 を、最初の状態にする。 */
function applyUrl() {
  const q = new URLSearchParams(location.search);
  for (const id of ['source', 'date', 'hour']) if (q.has(id)) $(id).value = q.get(id);
  const pref = q.get('pref') || localStorage.getItem(PREF_KEY) || HOME_PREF;
  $('pref').replaceChildren(new Option(pref, pref));   // 本当の選択肢は、データが来てから作る
  return { tab: TABS.includes(q.get('tab')) ? q.get('tab') : 'safety', plan: q.get('plan') };
}

function bindEvents() {
  $('controls').addEventListener('submit', (event) => {
    event.preventDefault();
    load();
  });
  $('pref').addEventListener('change', () => {
    localStorage.setItem(PREF_KEY, $('pref').value);
    load({ fit: true });
  });
  for (const id of ['source', 'date', 'hour']) {
    $(id).addEventListener('change', () => {
      showDateControls();
      clearNaviResult();
      load({ fit: true });
    });
  }
  for (const button of document.querySelectorAll('.tabs [role="tab"]')) {
    button.addEventListener('click', () => showTab(button.dataset.tab));
  }
}

async function start() {
  $('hour').innerHTML = Array.from({ length: 24 }, (_, h) => `<option value="${h}"${h === 7 ? ' selected' : ''}>${h}時</option>`).join('');
  const first = applyUrl();
  showDateControls();
  map.initMap();
  bindEvents();
  startPlows();
  try {
    await initNavi({ getSettings: settings, startPlan: first.plan });
  } catch (error) {
    setStatus(error.message, true);
  }
  await load({ fit: true });
  await showTab(first.tab);
  setInterval(load, SNOW_REFRESH_MS);
  setInterval(() => state.tab === 'priority' && loadPriority().then(drawMap).catch(() => {}), PRIORITY_REFRESH_MS);
}

start();
