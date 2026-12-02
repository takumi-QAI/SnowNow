/** 順位つきのリスト（積雪の多い所・先に除雪したい所）。行を押すと、地図がその観測所へ動く。 */
import { esc, levelChip } from './format.js';

/**
 * @param {HTMLElement} list   <ol class="rank">
 * @param {Array} rows         [{ id, name, pref, value, unit, level, label, sub, tag }]
 * @param {Function} onPick    行を押したときに、観測所の番号を渡して呼ぶ
 */
export function renderRankList(list, rows, onPick) {
  const top = Math.max(...rows.map((r) => r.value), 1);
  list.innerHTML = rows.map((r, i) => `
    <li><button type="button" class="rank-row" data-id="${esc(r.id)}">
      <span class="rank-no">${i + 1}</span>
      <span class="rank-name">${esc(r.name)}<small>${esc(r.pref)}</small></span>
      <span class="rank-value">${Math.round(r.value)}<small>${esc(r.unit)}</small></span>
      ${levelChip(r.level, r.label)}
      <span class="rank-bar"><span style="width:${Math.round((r.value / top) * 100)}%"></span></span>
      <span class="rank-sub">${esc(r.sub)}${r.tag ? ` <span class="tag">${esc(r.tag)}</span>` : ''}</span>
    </button></li>`).join('');
  for (const button of list.querySelectorAll('.rank-row')) {
    button.addEventListener('click', () => onPick(button.dataset.id));
  }
}
