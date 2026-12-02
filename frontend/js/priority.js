/** 除雪優先度マップ（除雪業者・無料）: 先に除雪したい所を、優先度の高い順に出す。 */
import { cm, dateTime, stationFacts } from './format.js';
import { renderRankList } from './rank-list.js';

const $ = (id) => document.getElementById(id);
const LIST_SIZE = 10;

const toRow = (s) => ({
  id: s.id, name: s.name, pref: s.pref, value: s.priority, unit: '点',
  level: s.priority_level, label: s.priority_label,
  sub: [`積雪 ${cm(s.snow_depth_cm)}`, stationFacts(s)].filter(Boolean).join('・'),
  tag: s.plowed ? `除雪車が、約${s.plowed_min_ago}分前に通過` : '',
});

function plowNote(data) {
  if (data.plows_used) return `除雪車の位置を、計算に入れています（直近3時間に通った所: ${data.plowed_count}か所）。`;
  if (data.source !== 'jma') return '「過去の日」のデータでは、いまの除雪車の位置は、使いません。';
  return '除雪車の位置は、まだ、つながっていません。つながると、通った所の優先度が下がります。';
}

/**
 * @param {object} data      /api/v1/plow-priority の返事
 * @param {Function} onPick  リストの行を押したときに、観測所の番号を渡して呼ぶ
 */
export function renderPriority(data, onPick) {
  const count = (level) => `${data.points.filter((s) => s.priority_level === level).length}か所`;
  $('p-region').textContent = data.pref === 'all' ? '全国' : data.pref;
  $('p-observed').textContent = `観測 ${dateTime(data.observed_at)}・観測所 ${data.count}か所`;
  $('p-high').textContent = count('high');
  $('p-mid').textContent = count('mid');
  $('p-low').textContent = count('low');
  $('p-plows').textContent = plowNote(data);

  const rows = data.points.filter((s) => s.priority > 0).slice(0, LIST_SIZE).map(toRow);
  renderRankList($('p-ranking'), rows, onPick);
  $('p-empty').hidden = rows.length > 0;
}
