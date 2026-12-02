/** 画面に出す文字を作る、小さな関数。 */

export const LEVEL_LABEL = { low: '低い', mid: '中', high: '高い' };

const ESCAPES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };

/** HTML に入れても安全な文字にする（外から来た文字は、必ず、これを通す）。 */
export const esc = (text) => String(text).replace(/[&<>"']/g, (c) => ESCAPES[c]);

/** 数字に単位を付ける。値が無ければ「—」（0 とは、区別する）。 */
export function withUnit(value, unit, digits = 0) {
  return value == null ? '—' : `${Number(value).toFixed(digits)}${unit}`;
}
export const cm = (value) => withUnit(value, 'cm');
export const celsius = (value) => withUnit(value, '℃', 1);

/** 時刻（例 15:03）。 */
export const clock = (date) => `${date.getHours()}:${String(date.getMinutes()).padStart(2, '0')}`;

/** 日時（例 12月2日 15:00）。 */
export function dateTime(iso) {
  const d = new Date(iso);
  return `${d.getMonth() + 1}月${d.getDate()}日 ${clock(d)}`;
}

/** 何秒前かを、読みやすくする（例 30秒前・5分前・2時間前）。 */
export function ago(seconds) {
  if (seconds < 60) return `${Math.round(seconds)}秒前`;
  if (seconds < 3600) return `${Math.round(seconds / 60)}分前`;
  if (seconds < 86400) return `${Math.round(seconds / 3600)}時間前`;
  return `${Math.round(seconds / 86400)}日前`;
}

/** 3段階のしるし（色と文字の両方で、伝える）。 */
export const levelChip = (level, label) => `<span class="lv lv-${level}">${esc(label)}</span>`;

/** 観測所の、ひとことの説明（例 6時間 +12cm・気温 -1.0℃・急に増えている）。 */
export function stationFacts(s) {
  const facts = [];
  if (s.snow6h_cm != null) facts.push(`6時間 +${cm(s.snow6h_cm)}`);
  if (s.temp_c != null) facts.push(`気温 ${celsius(s.temp_c)}`);
  if (s.surge) facts.push('急に増えている');
  if (s.freeze) facts.push('凍りやすい');
  return facts.join('・');
}
