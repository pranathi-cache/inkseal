/* Pure functions for the experiment report: charts, observations and exports. Tested under Node. */
'use strict';
(function (root) {
  const COLOURS = ['#111111', '#14532D', '#8A8A85'];
  const esc = v => String(v).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  /* Zero-based SVG bar chart per metric. Sizes are SVG attributes, so bars draw even without the stylesheet.
     A missing value is a dash with no bar, never zero. */
  function metricBars(results, names) {
    const list = [['PSNR (dB)', r => r.metrics?.psnr_db, 2], ['SSIM', r => r.metrics?.ssim, 5], ['MSE', r => r.metrics?.mse, 4], ['Capacity (bits)', r => r.capacity_bits, 0], ['Embed time (ms, one run)', r => r.embed_time_ms, 0]];
    const short = { checkerboard: 'Checkerboard', hybrid: 'Hybrid', dct: 'Pure DCT' };
    return list.map(([title, get, digits]) => {
      const max = Math.max(0, ...results.map(r => get(r) ?? 0));
      const bars = results.map((r, i) => {
        const v = get(r), has = v !== null && v !== undefined, x = 20 + i * 100;
        const tall = has && max ? +(82 * v / max).toFixed(1) : 0;
        const text = has ? v.toFixed(digits) : (r.status === 'embedded' && title === 'PSNR (dB)' ? '∞' : '—');
        return (has ? `<rect x="${x}" y="${100 - tall}" width="60" height="${tall}" fill="${COLOURS[i]}"><title>${esc(names[r.mode])}: ${text}</title></rect>` : '')
          + `<text x="${x + 30}" y="${has ? 95 - tall : 95}" text-anchor="middle" font-weight="600">${text}</text><text x="${x + 30}" y="116" text-anchor="middle">${esc(short[r.mode] || names[r.mode])}</text>`;
      }).join('');
      return `<div class="metric"><h4>${title}</h4><svg viewBox="0 0 300 122" width="100%" role="img" aria-label="${title} by mode" font-size="13" font-family="monospace">${bars}<line x1="8" x2="292" y1="100" y2="100" stroke="#BDBDB5"/></svg></div>`;
    }).join('');
  }
  /* One row per condition; each cell is a bar (0-55 %) with the exact BER and the outcome. */
  function berTable(results, names) {
    const cell = (c, i) => {
      if (!c.ran) return `<td class="na" title="${esc(c.note || 'Not run')}">not run</td>`;
      const tag = c.authenticated ? '<em class="ok">authenticated</em>' : c.extraction_status === 'extraction_failed' ? '<em class="ex">extract failed</em>' : '<em>auth failed</em>';
      if (c.bit_error_rate === null) return `<td class="na" title="${esc(c.note || 'BER unavailable')}">BER n/a ${tag}</td>`;
      const pct = 100 * c.bit_error_rate;
      return `<td data-ber="${c.bit_error_rate}"><div class="v"><span>${pct.toFixed(2)}%</span>${tag}</div><div class="track"><i style="width:${Math.min(100, pct / 55 * 100).toFixed(1)}%;background:${COLOURS[i]}"></i></div></td>`;
    };
    const notes = [...new Set(results.flatMap(r => r.conditions.map(c => c.note)).filter(Boolean))];
    return '<table class="ber"><caption>Bit error rate; bars run 0 to 55 %, and about 50 % is chance. n/a: BER unavailable · not run: hover for the reason</caption>'
      + `<tr><th>Condition</th>${results.map(r => `<th>${esc(names[r.mode])}</th>`).join('')}</tr>`
      + results[0].conditions.map((c, k) => `<tr><th>${esc(c.condition)}</th>${results.map((r, i) => cell(r.conditions[k], i)).join('')}</tr>`).join('')
      + '</table>' + notes.map(n => `<p class="small muted">${esc(n)}</p>`).join('');
  }
  /* Counting statements about this run only; no ranking. */
  function observations(j, names) {
    const out = j.results.filter(r => r.status !== 'embedded').map(r => `${names[r.mode]} could not embed: ${r.error}`);
    const ok = j.results.filter(r => r.status === 'embedded');
    if (!ok.length) return out.concat('No mode embedded, so there are no robustness results.');
    const ran = ok[0].conditions.map((c, k) => k).filter(k => ok.every(r => r.conditions[k].ran));
    const all = ran.filter(k => ok.every(r => r.conditions[k].authenticated));
    const none = ran.filter(k => ok.every(r => !r.conditions[k].authenticated));
    const mixed = ran.filter(k => !all.includes(k) && !none.includes(k));
    const list = ks => ks.map(k => ok[0].conditions[k].condition).join(', ') || 'none';
    out.push(`Authenticated in every embedded mode (${all.length} of ${ran.length} conditions run): ${list(all)}.`,
      `Authenticated in no mode (${none.length}): ${list(none)}.`, `Outcome differed between modes (${mixed.length}): ${list(mixed)}.`,
      'These describe one image, one random payload and one Δ. They do not show that any transform is better in general.');
    return out;
  }
  function toJson(j, names) {
    const { visuals, ...data } = j;
    return JSON.stringify({ ...data, observations: observations(j, names) }, null, 2);
  }
  function toCsv(j) {
    const head = ['experiment_id', 'image_sha256', 'alpha', 'payload_bytes', 'mode', 'embed_status', 'embed_error', 'psnr_db', 'ssim', 'mse', 'capacity_bits', 'embed_time_ms',
      'diff_max', 'diff_mean', 'diff_mean_changed', 'changed_pixels', 'condition', 'ran', 'bit_error_rate', 'extraction_status', 'authenticated', 'note'];
    const rows = j.results.flatMap(r => r.conditions.map(c => [j.experiment_id, j.image.sha256, j.configuration.embedding_strength, j.configuration.payload_bytes, r.mode, r.status, r.error,
      r.metrics?.psnr_db, r.metrics?.ssim, r.metrics?.mse, r.capacity_bits, r.embed_time_ms, r.difference?.max, r.difference?.mean, r.difference?.mean_of_changed, r.difference?.changed_pixels,
      c.condition, c.ran, c.bit_error_rate, c.extraction_status, c.authenticated, c.note]));
    return [head, ...rows].map(r => r.map(v => `"${String(v ?? '').replace(/"/g, '""')}"`).join(',')).join('\n');
  }
  const Report = { metricBars, berTable, observations, toJson, toCsv };
  if (typeof module !== 'undefined') module.exports = Report; else root.Report = Report;
})(this);
