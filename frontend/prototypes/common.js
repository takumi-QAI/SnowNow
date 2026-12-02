/**
 * 画面デザインの案（試作）で、共通に使う部品。データは、本物（app.py の API）を読む。
 * 案1・2・3・5 が、この試作。案4 は、採用した今の画面（/ の index.html）。
 * 例: /prototypes/design2.html?source=toyama&date=2026-02-01&hour=7
 */
export const LEVEL = {
  low: { label: '低い', color: '#23833a', ink: '#fff' },
  mid: { label: '中', color: '#f0b400', ink: '#3d2c00' },
  high: { label: '高い', color: '#cf2027', ink: '#fff' },
};

/** 積雪データを読む。地域は、アドレスの pref（無ければ、富山県）。 */
export async function loadSnow() {
  const query = new URLSearchParams(location.search);
  if (!query.has('pref')) query.set('pref', '富山県');
  const data = await (await fetch(`/api/v1/snow?${query}`)).json();
  if (data.error) throw new Error(data.error);
  data.local = data.stations.filter((s) => s.pref === data.pref);   // 選んだ地域の観測所
  return data;
}

/** 日時（例 2月1日 7時）。 */
export function when(iso) {
  const d = new Date(iso);
  return `${d.getMonth() + 1}月${d.getDate()}日 ${d.getHours()}時`;
}

/** HTML に入れても安全な文字にする。 */
export const esc = (text) => String(text).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

/** 値が無ければ「—」。 */
export const show = (value, unit) => (value == null ? '—' : `${value}${unit}`);

/** 読めなかったときは、理由を、画面に出す。 */
export function start(render) {
  loadSnow().then(render).catch((error) => {
    document.body.innerHTML = `<p style="padding:24px">${esc(error.message)}</p>`;
  });
}
