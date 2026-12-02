/** 積雪安全マップ（一般ユーザー・無料）: 地域のまとめと、積雪の多い所。 */
import { celsius, cm, dateTime, esc, stationFacts } from './format.js';
import { renderRankList } from './rank-list.js';

const $ = (id) => document.getElementById(id);

/** いちばん大きい（小さい）値と、その観測所の名前。 */
const extreme = (item, format) => (item ? `${format(item.value)}<small>${esc(item.name)}</small>` : '—');

const toRow = (s) => ({
  id: s.id, name: s.name, pref: s.pref, value: s.snow_depth_cm, unit: 'cm',
  level: s.level, label: s.level_label, sub: stationFacts(s),
});

/**
 * @param {object} data      /api/v1/snow の返事
 * @param {Function} onPick  リストの行を押したときに、観測所の番号を渡して呼ぶ
 */
export function renderSafety(data, onPick) {
  const o = data.overview;
  const region = data.pref === 'all' ? '全国' : data.pref;

  $('s-region').textContent = region;
  $('s-observed').textContent =
    `観測 ${dateTime(data.observed_at)}・観測所 ${o.station_count}か所（うち、積雪あり ${o.snowy_count}か所）`;
  $('s-level').textContent = o.level ? `危険度 ${o.level_label}` : 'データなし';
  $('s-level').dataset.level = o.level || '';
  $('s-depth').innerHTML = extreme(o.max_depth, cm);
  $('s-fall').innerHTML = extreme(o.max_snow6h, cm);
  $('s-temp').innerHTML = extreme(o.min_temp, celsius);

  const chips = [
    { text: `危険度が高い所 ${o.counts.high}か所`, alert: o.counts.high > 0 },
    { text: `急に増えている所 ${o.surge_count}か所`, alert: o.surge_count > 0 },
    { text: `凍りやすい所 ${o.freeze_count}か所`, alert: o.freeze_count > 0 },
  ];
  $('s-chips').innerHTML = chips.map((c) => `<li class="${c.alert ? 'alert' : ''}">${c.text}</li>`).join('');

  $('s-rank-scope').textContent = region;
  renderRankList($('s-ranking'), data.ranking.map(toRow), onPick);
  $('s-rank-empty').hidden = data.ranking.length > 0;

  // 選んだ地域に雪が無いときも、全国の様子が分かるようにする（雪のない地域から、出かける人のため）
  const showNational = data.pref !== 'all' && data.regions.length > 1 && data.national_ranking.length > 0;
  $('s-national-card').hidden = !showNational;
  if (showNational) renderRankList($('s-national'), data.national_ranking.map(toRow), onPick);
}
