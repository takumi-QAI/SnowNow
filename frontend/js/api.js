/** app.py の API を呼ぶ。失敗したら、画面に出せる文を持った Error を投げる。 */

async function getJSON(path, params) {
  const url = params ? `${path}?${new URLSearchParams(params)}` : path;
  let response;
  try {
    response = await fetch(url);
  } catch {
    throw new Error('サーバーに、つながりません（app.py は、動いていますか）');
  }
  const data = await response.json().catch(() => ({ error: 'サーバーの返事を、読めませんでした' }));
  if (!response.ok || data.error) throw new Error(data.error || `エラーが起きました（${response.status}）`);
  return data;
}

/** 地点のリスト [{lat, lng}] を、API の形（経度,緯度;経度,緯度）にする。 */
const stopsText = (stops) => stops.map((p) => `${p.lng},${p.lat}`).join(';');

/**
 * settings は、上の帯で選んだ内容: { source, pref, date?, hour? }
 */
export const api = {
  snow: (settings) => getJSON('/api/v1/snow', settings),
  priority: (settings) => getJSON('/api/v1/plow-priority', settings),
  route: (settings, stops, plan) => getJSON('/api/v1/route', { ...settings, plan, stops: stopsText(stops) }),
  plows: () => getJSON('/api/v1/plows'),
  plans: () => getJSON('/api/v1/plans'),
};
