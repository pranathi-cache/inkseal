/* INKSEAL frontend — vanilla JS. Every number shown comes from the backend API. */
'use strict';
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const state = { config: null, embedFile: null, wmBlob: null, wmName: null, verifyFile: null,
  obsOrig: null, obsWm: null, cmpFile: null, ops: [], capacity: null, obsData: null, obsSel: null, charts: [] };

function h(tag, props = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (k === 'class') e.className = v; else if (k === 'text') e.textContent = v; else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v);
  }
  for (const c of kids.flat()) if (c != null) e.append(c.nodeType ? c : document.createTextNode(String(c)));
  return e;
}
const show = (e, on = true) => e.classList.toggle('hidden', !on);
const fmt = (v, d = 2) => (v === null || v === undefined || Number.isNaN(v)) ? '∞' : Number(v).toFixed(d);
const fmtBytes = n => n >= 1024 ? (n / 1024).toFixed(1) + ' KiB' : Math.round(n) + ' B';
const setErr = (id, msg) => { const e = $('#' + id); e.textContent = msg || ''; show(e, !!msg); };
const debounce = (fn, ms) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };

async function api(path, fd) {
  const r = await fetch(path, { method: 'POST', body: fd });
  let j; try { j = await r.json(); } catch { throw new Error('Unexpected server response (' + r.status + ').'); }
  if (!r.ok) throw new Error(j?.error?.message || 'Request failed (' + r.status + ').');
  return j;
}
async function uriToBlob(uri) { return (await fetch(uri)).blob(); }
function logOp(kind, detail) { state.ops.unshift({ kind, detail, t: new Date().toLocaleTimeString() }); renderOps(); }
function renderOps() {
  const ul = $('#dash-ops'); ul.replaceChildren();
  if (!state.ops.length) { ul.append(h('li', { class: 'empty', text: 'Nothing yet. Operations you run appear here; nothing is stored on the server.' })); return; }
  state.ops.slice(0, 8).forEach(o => ul.append(h('li', {}, h('span', {}, h('b', { text: o.kind }), ' · ', o.detail), h('span', { class: 'faint mono', text: o.t }))));
}

/* ------------------------------------------------------------- routing */
const PAGES = ['dashboard', 'embed', 'verify', 'observatory', 'compare', 'docs'];
function route() {
  const name = PAGES.includes(location.hash.slice(1)) ? location.hash.slice(1) : 'dashboard';
  PAGES.forEach(p => $('#page-' + p).classList.toggle('active', p === name));
  $$('[data-nav]').forEach(a => a.classList.toggle('active', a.dataset.nav === name));
  if (name === 'verify') refreshVerifyUi();
  if (name === 'compare') refreshCmpUi();
  window.scrollTo(0, 0);
}
window.addEventListener('hashchange', route);

/* ------------------------------------------------------------ helpers */
function bindDrop(drop, input, onFile, innerId) {
  const inner = $('#' + innerId);
  const original = inner.cloneNode(true);
  const set = f => {
    if (!f) return;
    const url = URL.createObjectURL(f);
    inner.replaceChildren(h('img', { src: url, alt: 'preview' }), h('div', { class: 'fname', text: `${f.name} · ${fmtBytes(f.size)}` }));
    onFile(f);
  };
  input.addEventListener('change', () => set(input.files[0]));
  ['dragenter', 'dragover'].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.add('over'); }));
  ['dragleave', 'drop'].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.remove('over'); }));
  drop.addEventListener('drop', e => { const f = e.dataTransfer.files[0]; if (f) { try { input.files = e.dataTransfer.files; } catch {} set(f); } });
  return { set, reset: () => inner.replaceChildren(...original.childNodes) };
}
function buildModes(container, name, selected) {
  container.replaceChildren();
  state.config.transform_modes.forEach(m => container.append(h('label', { class: 'mode' },
    h('input', Object.assign({ type: 'radio', name, value: m.id }, m.id === selected ? { checked: '' } : {})),
    h('div', {}, h('b', { text: m.name }), h('small', { text: m.description })))));
}
const getMode = name => ($(`input[name="${name}"]:checked`) || {}).value || 'checkerboard';
$$('.pwtoggle').forEach(b => b.addEventListener('click', () => {
  const i = $('#' + b.dataset.target); const t = i.type === 'password'; i.type = t ? 'text' : 'password'; b.textContent = t ? 'hide' : 'show';
}));

/* colour scales */
function lerp(a, b, t) { return a.map((x, i) => Math.round(x + (b[i] - x) * t)); }
const INK = [17, 17, 17], PAPER = [255, 255, 255], RED = [200, 30, 30], GREY = [58, 58, 58];
function divColor(v, maxAbs) { // grey (negative) - white - crimson (positive)
  const t = Math.max(-1, Math.min(1, maxAbs ? v / maxAbs : 0));
  return t < 0 ? lerp(PAPER, GREY, -t) : lerp(PAPER, RED, t);
}
function seqColor(t) { return lerp(PAPER, INK, Math.max(0, Math.min(1, t)) * .92); }
const rgbCss = c => `rgb(${c})`;
const darkBg = c => (0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]) < 140;
function renderMatrix(table, m, o = {}) {
  table.replaceChildren();
  const flat = m.flat();
  const maxAbs = Math.max(...flat.map(Math.abs), 1e-9);
  const lo = Math.min(...flat), hi = Math.max(...flat);
  const mid = new Set((o.mid || []).map(c => c.join(',')));
  m.forEach((row, u) => { const tr = h('tr'); row.forEach((v, c) => {
    let bg;
    if (o.mode === 'seq') bg = seqColor(hi > lo ? (v - lo) / (hi - lo) : 0);
    else if (o.mode === 'log') bg = seqColor(Math.log1p(Math.abs(v)) / Math.log1p(maxAbs));
    else bg = divColor(Math.sign(v) * Math.sqrt(Math.abs(v)), Math.sqrt(maxAbs));
    const d = o.dec ?? (Math.abs(v) >= 100 ? 0 : 1);
    const td = h('td', { title: `(${u},${c}) = ${v}`, text: Number(v).toFixed(d) });
    td.style.background = rgbCss(bg); td.style.color = darkBg(bg) ? '#fff' : '#111';
    if (mid.has(u + ',' + c)) td.classList.add('mid');
    if (o.onClick) td.addEventListener('click', () => o.onClick(u, c, td));
    tr.append(td); }); table.append(tr); });
}

/* ------------------------------------------------------------ startup */
async function init() {
  try {
    const [hr, cr] = await Promise.all([fetch('/api/health'), fetch('/api/config')]);
    const health = await hr.json(); state.config = await cr.json();
    $('#status').firstElementChild.className = 'dot ok';
    $('#status-text').textContent = `API ${health.version} · online`;
  } catch {
    $('#status').firstElementChild.className = 'dot bad'; $('#status-text').textContent = 'API unreachable';
    state.config = state.config || { transform_modes: [], default_alpha: 15, mid_frequency_coordinates: [[2, 3], [3, 2], [4, 1], [1, 4]] };
  }
  const c = state.config;
  buildModes($('#embed-modes'), 'embed-mode', c.default_mode); buildModes($('#verify-modes'), 'verify-mode', c.default_mode);
  const sel = $('#obs-mode'); c.transform_modes.forEach(m => sel.append(h('option', { value: m.id, text: m.name })));
  const dm = $('#dash-modes'); c.transform_modes.forEach(m => dm.append(h('div', { class: 'card', style: 'margin:0' }, h('h3', { text: m.name }), h('p', { class: 'muted small', text: m.description }))));
  drawDocs(); renderOps(); route();
}

/* ---------------------------------------------------------------- embed */
const embedDrop = bindDrop($('#embed-drop'), $('#embed-file'), f => { state.embedFile = f; $('#embed-btn').disabled = false; estimateCapacity(); }, 'embed-drop-inner');
$('#f-alpha').addEventListener('input', e => { $('#alpha-val').textContent = e.target.value; });
const metaFields = { owner_name: '#f-owner', email: '#f-email', organization: '#f-org', title: '#f-title', copyright: '#f-copyright', description: '#f-desc' };
function metaToForm(fd) { for (const [k, sel] of Object.entries(metaFields)) { const v = $(sel).value.trim(); if (v) fd.append(k, v); } }

const estimateCapacity = debounce(async () => {
  if (!state.embedFile) return;
  const fd = new FormData(); fd.append('image', state.embedFile);
  const o = $('#f-owner').value.trim();
  if (o) metaToForm(fd);
  const box = $('#embed-cap');
  try {
    const j = await api('/api/capacity', fd); const c = j.capacity; state.capacity = c;
    box.className = 'notice' + (c.fits === false ? ' bad' : ''); show(box);
    box.replaceChildren(h('div', {}, `${c.width}×${c.height}px · ${c.eligible_blocks} eligible blocks of ${c.geometric_blocks} (${c.skipped_blocks} skipped) · usable capacity `, h('b', { text: `${c.usable_capacity_bits} bits (${fmtBytes(c.usable_capacity_bytes)})` })));
    if (c.required_bits != null) {
      const pct = Math.min(100, c.utilisation_percent);
      box.append(h('div', { style: 'margin-top:8px' }, `Required: ${c.required_bits} bits (${c.required_payload_bytes} B payload + 4 B header) · remaining ${c.remaining_bits} bits · utilisation ${fmt(c.utilisation_percent, 2)} %`),
        h('div', { class: 'bar', style: 'margin-top:6px' }, h('i', { style: `width:${pct}%` })),
        h('div', { style: 'margin-top:6px', class: c.fits ? '' : 'err', text: c.fits ? 'Fits.' : 'Too large for this image — use a larger image or less metadata.' }));
    } else box.append(h('div', { class: 'small faint', style: 'margin-top:6px', text: `Enter an owner name for an exact estimate. Largest metadata that fits: ${c.max_metadata_bytes} bytes.` }));
    renderDashCapacity(c);
    $('#embed-btn').disabled = c.fits === false;
  } catch (e) { box.className = 'notice bad'; show(box); box.textContent = e.message; $('#embed-btn').disabled = true; }
}, 450);
Object.values(metaFields).forEach(s => $(s).addEventListener('input', estimateCapacity));

function renderDashCapacity(c) {
  $('#dash-capacity').replaceChildren(h('div', { class: 'tiles' },
    tile('Eligible blocks', c.eligible_blocks), tile('Capacity', c.usable_capacity_bits, 'bits'),
    tile('Capacity', fmtBytes(c.usable_capacity_bytes)), tile('Max metadata', c.max_metadata_bytes, 'bytes')),
    h('p', { class: 'small faint', style: 'margin-top:10px', text: `From the most recently analysed image (${c.width}×${c.height}px).` }));
}
const tile = (k, v, u) => h('div', { class: 'tile' }, h('div', { class: 'k', text: k }), h('div', { class: 'v' }, String(v), u ? h('span', { class: 'u', text: ' ' + u }) : null));

$('#embed-form').addEventListener('submit', async ev => {
  ev.preventDefault(); setErr('embed-err');
  if (!state.embedFile) return setErr('embed-err', 'Choose an image first.');
  if (!$('#f-owner').value.trim()) return setErr('embed-err', 'Owner name is required.');
  if ($('#f-pass').value.length < 8) return setErr('embed-err', 'Password must be at least 8 characters.');
  const fd = new FormData();
  fd.append('image', state.embedFile); metaToForm(fd); fd.append('password', $('#f-pass').value);
  fd.append('transform_mode', getMode('embed-mode')); fd.append('alpha', $('#f-alpha').value);
  $('#embed-btn').disabled = true; show($('#embed-progress'));
  try {
    const j = await api('/api/embed', fd);
    state.wmBlob = await uriToBlob(j.watermarked_image);
    state.wmName = state.embedFile.name.replace(/\.[^.]+$/, '') + '_inkseal.png';
    state.lastEmbedCfg = { mode: j.stats.transform_mode, alpha: j.stats.embedding_strength };
    renderEmbedResult(j); logOp('Embed', `${state.embedFile.name} · ${j.stats.transform_mode} · Δ${j.stats.embedding_strength} · ${fmt(j.metrics.psnr_db, 1)} dB`);
  } catch (e) { setErr('embed-err', e.message); }
  finally { show($('#embed-progress'), false); $('#embed-btn').disabled = false; }
});

function renderEmbedResult(j) {
  show($('#embed-placeholder'), false); show($('#embed-result'));
  $('#r-orig').src = j.original_preview; $('#r-wm').src = j.watermarked_image; $('#r-heat').src = j.difference_heatmap;
  $('#r-heat-cap').textContent = `Absolute difference, amplified ×${fmt(j.heatmap_gain, 1)} (max change ${j.max_abs_difference.toFixed(1)} levels)`;
  const dl = $('#r-download'); dl.href = URL.createObjectURL(state.wmBlob); dl.download = state.wmName;
  const m = j.metrics, s = j.stats, c = j.capacity;
  $('#r-tiles').replaceChildren(tile('PSNR', fmt(m.psnr_db), 'dB'), tile('SSIM', fmt(m.ssim, 5)), tile('MSE', fmt(m.mse, 4)),
    tile('Capacity used', fmt(s.capacity_percent, 2), '%'), tile('Modified blocks', `${s.used_blocks}/${s.total_eligible_blocks}`),
    tile('Embedded bits', s.total_embedded_bits), tile('Max |Δpixel|', m.max_abs_pixel_difference), tile('Changed pixels', fmt(m.changed_pixel_percent, 1), '%'),
    tile('Time', fmt(j.processing_time_ms, 0), 'ms'));
  const kv = (t, rows) => { t.replaceChildren(...rows.map(([k, v]) => h('tr', {}, h('th', { text: k }), h('td', { text: String(v) })))); };
  kv($('#r-enc'), [['Cipher', j.encryption.cipher], ['KDF', `${j.encryption.kdf} × ${j.encryption.kdf_iterations.toLocaleString()}`], ['Key', j.encryption.key_bits + ' bits'],
    ['Salt / nonce / tag', `${j.encryption.salt_bytes} / ${j.encryption.nonce_bytes} / ${j.encryption.tag_bytes} B`], ['Payload', j.encryption.payload_bytes + ' B'], ['Layout', j.encryption.layout]]);
  kv($('#r-emb'), [['Transform mode', s.transform_mode], ['Strength Δ', s.embedding_strength], ['Coefficients', s.coefficient_coordinates.map(c => `(${c})`).join(' ')],
    ['Bits / block', s.coefficients_per_block], ['Unused blocks', s.unused_blocks], ['Saturation-clamped px', s.clamped_pixels], ['Read-back errors', s.bit_errors_after_embed],
    ['Image type', j.image_kind + (j.image_kind === 'bgra' ? ' (alpha preserved)' : '')]]);
  $('#spec-desc').textContent = j.spectrum.description;
  renderMatrix($('#spec-o'), j.spectrum.original, { mode: 'log', mid: j.spectrum.mid_frequency_coordinates });
  renderMatrix($('#spec-w'), j.spectrum.watermarked, { mode: 'log', mid: j.spectrum.mid_frequency_coordinates });
  $('#embed-result').scrollIntoView({ behavior: 'smooth', block: 'start' });
}
$('#r-to-verify').addEventListener('click', () => { state.verifyFile = null; useLastForVerify(); });
$('#r-to-obs').addEventListener('click', () => setTimeout(useLastForObs, 0));

/* --------------------------------------------------------------- verify */
const verifyDrop = bindDrop($('#verify-drop'), $('#verify-file'), f => { state.verifyFile = f; $('#verify-btn').disabled = false; }, 'verify-drop-inner');
function refreshVerifyUi() { show($('#verify-use-last'), !!state.wmBlob); }
function useLastForVerify() {
  if (!state.wmBlob) return;
  const f = new File([state.wmBlob], state.wmName, { type: 'image/png' }); verifyDrop.set(f);
  if (state.lastEmbedCfg) { setMode('verify-mode', state.lastEmbedCfg.mode); $('#v-alpha').value = state.lastEmbedCfg.alpha; }
}
const setMode = (name, v) => { const r = $(`input[name="${name}"][value="${v}"]`); if (r) r.checked = true; };
$('#verify-use-last').addEventListener('click', useLastForVerify);

$('#verify-form').addEventListener('submit', async ev => {
  ev.preventDefault(); setErr('verify-err');
  if (!state.verifyFile) return setErr('verify-err', 'Choose an image first.');
  if (!$('#v-pass').value) return setErr('verify-err', 'Enter the password.');
  const fd = new FormData(); fd.append('image', state.verifyFile); fd.append('password', $('#v-pass').value);
  fd.append('transform_mode', getMode('verify-mode')); fd.append('alpha', $('#v-alpha').value);
  $('#verify-btn').disabled = true; show($('#verify-progress'));
  try { const j = await api('/api/verify', fd); renderVerdict(j); logOp('Verify', `${state.verifyFile.name} · ${j.status}`); }
  catch (e) { setErr('verify-err', e.message); }
  finally { show($('#verify-progress'), false); $('#verify-btn').disabled = false; }
});

function renderVerdict(j) {
  const out = $('#verify-out'); out.replaceChildren();
  const cls = j.status === 'verified' ? 'verified' : j.status === 'authentication_failed' ? 'authfail' : 'extractfail';
  const title = { verified: 'Verified', authentication_failed: 'Authentication failed', extraction_failed: 'Extraction failed',
    insufficient_capacity: 'Extraction failed — image too small', invalid_image: 'Extraction failed — invalid image', invalid_parameters: 'Extraction failed — invalid parameters' }[j.status] || j.status;
  const icon = { verified: '✓', authfail: '✕', extractfail: '!' }[cls];
  out.append(h('div', { class: 'verdict ' + cls }, h('div', { class: 'ic', text: icon }), h('div', {}, h('h3', { text: title }), h('div', { class: 'muted', text: j.message }))));
  if (j.authenticated && j.metadata) {
    const labels = { owner_name: 'Owner', email: 'Email', organization: 'Organisation', title: 'Title', description: 'Description', copyright: 'Copyright', created_at: 'Embedded at (UTC)' };
    out.append(h('div', { class: 'card' }, h('h4', { text: 'Authenticated owner information' }),
      h('table', { class: 'kv' }, Object.entries(j.metadata).map(([k, v]) => h('tr', {}, h('th', { text: labels[k] || k }), h('td', { text: String(v) }))))));
  }
  const hint = j.diagnostics.configuration_hint;
  if (hint) {
    out.append(h('div', { class: 'notice', style: 'margin-top:14px' }, `A plausible watermark header was found with mode “${hint.transform_mode}” and strength ${hint.embedding_strength}. `,
      h('button', { class: 'btn sm', type: 'button', onclick: () => { setMode('verify-mode', hint.transform_mode); $('#v-alpha').value = hint.embedding_strength; } }, 'Apply these settings')));
  }
  const d = j.diagnostics;
  const rows = [['Status code', j.status], ['Reason', d.reason], ['Mode / strength', `${d.transform_mode} / ${d.embedding_strength}`], ['Image', d.width ? `${d.width}×${d.height} ${d.image_kind}` : '—'],
    ['Eligible blocks', d.eligible_blocks], ['Usable capacity', d.usable_capacity_bits != null ? d.usable_capacity_bits + ' bits' : '—'], ['Declared payload', d.declared_payload_bytes != null ? d.declared_payload_bytes + ' B' : '—'],
    ['Bits extracted', d.extracted_bits ?? '—'], ['Time', fmt(d.processing_time_ms, 0) + ' ms']];
  out.append(h('div', { class: 'card' }, h('h4', { text: 'Extraction diagnostics' }), h('table', { class: 'kv' }, rows.map(([k, v]) => h('tr', {}, h('th', { text: k }), h('td', { text: String(v ?? '—') }))))));
  if (j.status === 'verified') out.append(h('div', { class: 'notice warn', style: 'margin-top:14px', text: 'Authentication shows the metadata was encrypted with this password and not modified. It does not prove legal ownership or that the rest of the image is unaltered.' }));
}

/* ---------------------------------------------------------- observatory */
bindObsFile($('#obs-orig'), 'obsOrig'); bindObsFile($('#obs-wm'), 'obsWm');
function bindObsFile(input, key) { input.addEventListener('change', () => { state[key] = input.files[0] || null; loadObsCanvas(); }); }
function useLastForObs() {
  if (!state.wmBlob || !state.embedFile) return setErr('obs-err', 'Embed an image first, or upload both images.');
  setErr('obs-err'); state.obsOrig = state.embedFile; state.obsWm = new File([state.wmBlob], state.wmName, { type: 'image/png' });
  if (state.lastEmbedCfg) { $('#obs-mode').value = state.lastEmbedCfg.mode; $('#obs-alpha').value = state.lastEmbedCfg.alpha; }
  loadObsCanvas();
}
$('#obs-use-last').addEventListener('click', useLastForObs);
async function loadObsCanvas() {
  $('#obs-go').disabled = !(state.obsOrig && state.obsWm);
  if (!state.obsOrig) return;
  const bmp = await createImageBitmap(state.obsOrig); state.obsBmp = bmp;
  const cv = $('#obs-canvas'); const scale = Math.min(1, 560 / bmp.width); state.obsScale = scale;
  cv.width = Math.round(bmp.width * scale); cv.height = Math.round(bmp.height * scale);
  show($('#obs-canvas-wrap')); show($('#obs-canvas-hint'), false);
  const gr = Math.floor(bmp.height / 8), gc = Math.floor(bmp.width / 8);
  $('#obs-row').max = gr - 1; $('#obs-col').max = gc - 1;
  $('#obs-info').textContent = `${bmp.width}×${bmp.height}px · ${gr}×${gc} blocks`;
  drawObsCanvas(); if (state.obsWm) inspect();
}
function drawObsCanvas() {
  const cv = $('#obs-canvas'), ctx = cv.getContext('2d'); if (!state.obsBmp) return;
  ctx.drawImage(state.obsBmp, 0, 0, cv.width, cv.height);
  const r = +$('#obs-row').value, c = +$('#obs-col').value, s = 8 * state.obsScale;
  ctx.strokeStyle = '#C81E1E'; ctx.lineWidth = 2; ctx.strokeRect(c * s - 1, r * s - 1, s + 2, s + 2);
  ctx.strokeStyle = 'rgba(255,255,255,.95)'; ctx.lineWidth = 1; ctx.strokeRect(c * s - 4, r * s - 4, s + 8, s + 8);
}
$('#obs-canvas').addEventListener('click', e => {
  const cv = e.currentTarget, rect = cv.getBoundingClientRect(), k = cv.width / rect.width;
  const x = (e.clientX - rect.left) * k, y = (e.clientY - rect.top) * k, s = 8 * state.obsScale;
  $('#obs-col').value = Math.min(+$('#obs-col').max, Math.floor(x / s)); $('#obs-row').value = Math.min(+$('#obs-row').max, Math.floor(y / s)); drawObsCanvas(); inspect();
});
['obs-row', 'obs-col', 'obs-mode', 'obs-alpha'].forEach(id => $('#' + id).addEventListener('change', () => { drawObsCanvas(); if (state.obsOrig && state.obsWm) inspect(); }));
$('#obs-go').addEventListener('click', inspect);

async function inspect() {
  if (!state.obsOrig || !state.obsWm) return;
  setErr('obs-err');
  const fd = new FormData(); fd.append('original', state.obsOrig); fd.append('watermarked', state.obsWm);
  fd.append('block_row', $('#obs-row').value); fd.append('block_col', $('#obs-col').value); fd.append('transform_mode', $('#obs-mode').value); fd.append('alpha', $('#obs-alpha').value);
  try { state.obsData = await api('/api/inspect', fd); renderObservatory(state.obsData); } catch (e) { setErr('obs-err', e.message); }
}
const KIND = { dct: 'DCT-II', dst: 'DST-II', hybrid: 'Hybrid (DCT rows · DST columns)' };
function renderObservatory(d) {
  show($('#obs-out'));
  $('#obs-title').textContent = `Block (${d.block_row}, ${d.block_col}) — pixels (${d.pixel_origin[1]}…${d.pixel_origin[1] + 7}, ${d.pixel_origin[0]}…${d.pixel_origin[0] + 7})`;
  const flags = $('#obs-flags'); flags.replaceChildren(
    h('span', { class: 'pill', text: 'mode transform: ' + KIND[d.block_transform] }),
    h('span', { class: 'pill ' + (d.eligible ? 'ok' : 'bad'), text: d.eligible ? 'eligible' : 'skipped (transparent)' }),
    h('span', { class: 'pill ' + (d.watermark_detected ? 'ok' : 'warn'), text: d.watermark_detected ? 'watermark header found' : 'no watermark header' }),
    h('span', { class: 'pill ' + (d.used_for_payload ? 'ok' : ''), text: d.used_for_payload ? `carries payload bits ${d.coefficient_details[0].stream_bit_index}–${d.coefficient_details[d.coefficient_details.length - 1].stream_bit_index ?? '…'}` : 'not used for payload' }));
  const mid = d.mid_frequency_coordinates;
  const defs = [
    ['Original block (Y)', 'luminance, 0–255', d.original_block, { mode: 'seq', dec: 0 }],
    ['DCT coefficients', 'orthonormal DCT-II of the original', d.dct_coefficients, { mid }],
    ['DST coefficients', 'orthonormal DST-II of the original', d.dst_coefficients, { mid }],
    ['Hybrid coefficients', 'DCT on rows, DST on columns', d.hybrid_coefficients, { mid }],
    ['QIM-modified matrix', `selected mode (${KIND[d.block_transform]}): embedded positions snapped to the lattice, Δ=${d.embedding_strength}`, d.qim_modified_coefficients, { mid }],
    ['Reconstructed block', 'inverse transform of the QIM matrix (before 8-bit rounding)', d.reconstructed_block, { mode: 'seq', dec: 1 }],
    ['Difference matrix', 'watermarked − original pixels', d.difference_matrix, { dec: 0 }],
    ['Watermarked coefficients', 'actual coefficients read back from the watermarked image', d.watermarked_coefficients, { mid }]];
  const grid = $('#obs-matrices'); grid.replaceChildren();
  defs.forEach(([t, sub, m, o], i) => {
    const table = h('table', { class: 'mx-t' });
    grid.append(h('div', { class: 'card mx', style: 'margin:0' }, h('h4', { text: `${i + 1}. ${t}` }), h('div', { class: 'sub', text: sub }), table));
    renderMatrix(table, m, Object.assign({}, o, { onClick: (u, c) => selectCell(u, c) }));
  });
  state.obsSel ? selectCell(...state.obsSel) : selectCell(...mid[0]);
  renderColour(d);
}
function selectCell(u, c) {
  state.obsSel = [u, c]; const d = state.obsData; if (!d) return;
  $$('#obs-matrices table').forEach(t => { $$('td.sel', t).forEach(x => x.classList.remove('sel')); const td = t.rows[u]?.cells[c]; if (td) td.classList.add('sel'); });
  const box = $('#obs-detail'); box.replaceChildren();
  const info = d.coefficient_details.find(x => x.row === u && x.col === c);
  const band = info ? info.band : (u + c === 0 ? 'dc' : u + c <= 2 ? 'low' : u + c <= 6 ? 'mid' : 'high');
  const rows = [];
  if (info) {
    rows.push(['Coefficient', `(${u}, ${c}) · ${info.band}-frequency · embedding position`], ['Original coefficient', fmt(info.original_coefficient, 4)],
      ['Embedded bit', info.embedded ? info.embedded_bit : 'none (block carries no payload here)'], ['Embedding strength Δ', info.embedding_strength],
      ['Quantization index k (watermarked)', info.quantization_index], ['Modified coefficient c′ (QIM target)', fmt(info.modified_coefficient, 4)],
      ['Watermarked coefficient (measured)', fmt(info.watermarked_coefficient, 4)], ['Extracted bit round(c′/Δ) mod 2', info.extracted_bit],
      ['Reconstruction difference (measured − original)', fmt(info.reconstruction_difference, 4)]);
    if (info.embedded) rows.splice(2, 0, ['Stream bit index', info.stream_bit_index]);
  } else {
    rows.push(['Coefficient', `(${u}, ${c}) · ${band}${band === 'dc' ? ' (never modified)' : ''} · not an embedding position`], ['Original (selected mode)', fmt(d.original_coefficients[u][c], 4)],
      ['DCT / DST / Hybrid', `${fmt(d.dct_coefficients[u][c], 3)} / ${fmt(d.dst_coefficients[u][c], 3)} / ${fmt(d.hybrid_coefficients[u][c], 3)}`],
      ['Watermarked (measured)', fmt(d.watermarked_coefficients[u][c], 4)], ['Change', fmt(d.watermarked_coefficients[u][c] - d.original_coefficients[u][c], 4)]);
  }
  box.append(h('table', { class: 'kv' }, rows.map(([k, v]) => h('tr', {}, h('th', { text: k }), h('td', { text: String(v) })))));
}
function renderColour(d) {
  const box = $('#obs-colour'); box.replaceChildren();
  if (!d.original_colour) { box.append(h('p', { class: 'muted small', text: 'Grayscale image: Y is the pixel value; no colour conversion is applied.' })); return; }
  const sw = (data) => { const g = h('div', { class: 'swatches' }); data.rgb.flat().forEach(p => g.append(h('i', { style: `background:rgb(${p[0]},${p[1]},${p[2]})`, title: `RGB ${p}` }))); return g; };
  box.append(h('div', { class: 'row', style: 'align-items:flex-start;gap:20px' }, h('div', {}, sw(d.original_colour), h('div', { class: 'small muted', text: 'original RGB' })), h('div', {}, sw(d.watermarked_colour), h('div', { class: 'small muted', text: 'watermarked RGB' }))));
  const o = d.original_colour, w = d.watermarked_colour;
  box.append(h('table', { class: 'kv', style: 'margin-top:12px' },
    h('tr', {}, h('th', { text: 'Pixel (0,0) RGB' }), h('td', { text: `${o.rgb[0][0]} → ${w.rgb[0][0]}` })),
    h('tr', {}, h('th', { text: 'Pixel (0,0) YCrCb' }), h('td', { text: `${o.ycrcb[0][0]} → ${w.ycrcb[0][0]}` })),
    h('tr', {}, h('th', { text: 'Embedding channel' }), h('td', { text: 'Y (luminance) only; Cr/Cb carried over' }))));
}

/* ----------------------------------------------------------- comparison */
const cmpDrop = bindDrop($('#cmp-drop'), $('#cmp-file'), f => { state.cmpFile = f; $('#cmp-btn').disabled = false; }, 'cmp-drop-inner');
function refreshCmpUi() { show($('#cmp-use-embed'), !!state.embedFile); if (!$('#c-owner').value) $('#c-owner').value = $('#f-owner').value; }
$('#cmp-use-embed').addEventListener('click', () => { if (state.embedFile) { cmpDrop.set(state.embedFile); $('#c-owner').value = $('#f-owner').value || $('#c-owner').value; } });
$('#cmp-form').addEventListener('submit', async ev => {
  ev.preventDefault(); setErr('cmp-err');
  if (!state.cmpFile) return setErr('cmp-err', 'Choose an image first.');
  if (!$('#c-owner').value.trim()) return setErr('cmp-err', 'Owner name is required.');
  if ($('#c-pass').value.length < 8) return setErr('cmp-err', 'Password must be at least 8 characters.');
  const fd = new FormData(); fd.append('image', state.cmpFile); fd.append('owner_name', $('#c-owner').value.trim()); fd.append('password', $('#c-pass').value); fd.append('alpha', $('#c-alpha').value);
  $('#cmp-btn').disabled = true; show($('#cmp-progress'));
  try { const j = await api('/api/compare', fd); renderCompare(j); logOp('Compare', `${state.cmpFile.name} · Δ${j.alpha}`); }
  catch (e) { setErr('cmp-err', e.message); } finally { show($('#cmp-progress'), false); $('#cmp-btn').disabled = false; }
});
function renderCompare(j) {
  const out = $('#cmp-out'); out.replaceChildren();
  const names = Object.fromEntries(state.config.transform_modes.map(m => [m.id, m.name]));
  const order = ['dct', 'checkerboard', 'hybrid']; const rs = order.map(id => j.results.find(r => r.mode === id)).filter(Boolean);
  const best = (f, max) => { const v = rs.map(f); const t = max ? Math.max(...v) : Math.min(...v); return v.map(x => x === t); };
  const cols = [['PSNR (dB)', r => r.metrics.psnr_db, 2, true], ['SSIM', r => r.metrics.ssim, 5, true], ['Capacity (bits)', r => r.capacity_bits, 0, null],
    ['Embed time (ms)', r => r.embed_time_ms, 0, false], ['Max |Δpixel|', r => r.metrics.max_abs_pixel_difference, 0, false]];
  const table = h('table', { class: 'kv cmp' }, h('tr', {}, h('th', { text: 'Mode' }), cols.map(c => h('th', { text: c[0] })), h('th', { text: 'Extraction' }), h('th', { text: 'Authenticated' })));
  const marks = cols.map(c => c[3] === null ? rs.map(() => false) : best(c[1], c[3]));
  rs.forEach((r, i) => table.append(h('tr', {}, h('td', { text: names[r.mode] }), cols.map((c, k) => h('td', { class: marks[k][i] ? 'best' : '', text: fmt(c[1](r), c[2]) })),
    h('td', {}, h('span', { class: 'pill ' + (r.extraction_status === 'verified' ? 'ok' : 'bad'), text: r.extraction_status })), h('td', { text: r.authenticated ? 'yes' : 'no' }))));
  out.append(h('div', { class: 'card' }, h('h4', { text: `Results · Δ = ${j.alpha} · identical encrypted payload bits` }), table,
    h('p', { class: 'small faint', style: 'margin:10px 0 0', text: 'Highlighted = best value on this single image for that metric. Differences may be small and image-dependent; this is not evidence that one mode is superior in general.' })));
  const charts = h('div', { class: 'grid g3', style: 'margin-top:18px' });
  const cvs = ['PSNR (dB)', 'SSIM', 'Embed time (ms)'].map(t => h('div', { class: 'card', style: 'margin:0' }, h('h4', { text: t }), h('canvas', { class: 'chart' })));
  charts.append(...cvs); out.append(charts);
  state.charts.forEach(c => c.destroy()); state.charts = [];
  if (window.Chart) {
    Chart.defaults.color = '#525252'; Chart.defaults.borderColor = '#E5E5E0'; Chart.defaults.font.family = '"IBM Plex Mono", monospace';
    [[r => r.metrics.psnr_db], [r => r.metrics.ssim], [r => r.embed_time_ms]].forEach(([f], i) => {
      const data = rs.map(f);
      const lo = i === 1 ? Math.max(0, Math.min(...data) - 0.01) : (i === 0 ? Math.min(...data) - 3 : 0);
      state.charts.push(new Chart(cvs[i].querySelector('canvas'), { type: 'bar', data: { labels: rs.map(r => names[r.mode].replace(' DCT-DST', '')), datasets: [{ data, backgroundColor: ['#111111', '#14532D', '#A3A39E'], borderRadius: 0 }] },
        options: { plugins: { legend: { display: false } }, scales: { y: { min: lo, ticks: { maxTicksLimit: 5 } } }, animation: false } }));
    });
  } else cvs.forEach(c => c.append(h('p', { class: 'small faint', text: 'Chart.js could not be loaded (offline?). Values are in the table above.' })));
  const imgs = h('div', { class: 'card' }, h('h4', { text: 'Visual differences (amplified so the largest change maps to full scale)' }),
    h('div', { class: 'imgs2' }, h('figure', {}, h('img', { src: j.original_preview, alt: 'original' }), h('figcaption', { text: 'Original' })),
      rs.map(r => h('figure', {}, h('img', { src: r.difference_heatmap, alt: 'difference ' + r.mode }), h('figcaption', { text: `${names[r.mode]} — ×${fmt(r.heatmap_gain, 1)}, max ${fmt(r.max_abs_difference, 1)}` })))));
  out.append(imgs);
}

/* ----------------------------------------------------------------- docs */
function drawDocs() {
  const NS = 'http://www.w3.org/2000/svg', g = $('#doc-grid'); if (!g) return;
  const mid = new Set(state.config.mid_frequency_coordinates.map(c => c.join(',')));
  for (let u = 0; u < 8; u++) for (let v = 0; v < 8; v++) {
    const band = u + v === 0 ? 'dc' : u + v <= 2 ? 'low' : u + v <= 6 ? 'mid' : 'high';
    const fill = { dc: '#C81E1E', low: '#111111', mid: '#BDBDB5', high: '#F7F7F5' }[band];
    const r = document.createElementNS(NS, 'rect'); r.setAttribute('x', 10 + v * 22); r.setAttribute('y', 8 + u * 22); r.setAttribute('width', 20); r.setAttribute('height', 20); r.setAttribute('rx', 3); r.setAttribute('fill', fill);
    r.setAttribute('stroke', mid.has(u + ',' + v) ? '#14532D' : '#E5E5E0'); r.setAttribute('stroke-width', mid.has(u + ',' + v) ? 2.5 : 1); g.append(r);
  }
  [['DC (0,0): block mean, never modified', '#C81E1E'], ['low: u+v ≤ 2', '#111111'], ['mid: 3…6 (green outline = embedding positions)', '#BDBDB5'], ['high: u+v ≥ 7', '#F7F7F5']].forEach(([t, c], i) => {
    const sq = document.createElementNS(NS, 'rect'); sq.setAttribute('x', 200); sq.setAttribute('y', 14 + i * 24); sq.setAttribute('width', 12); sq.setAttribute('height', 12); sq.setAttribute('fill', c); g.append(sq);
    const tx = document.createElementNS(NS, 'text'); tx.setAttribute('x', 218); tx.setAttribute('y', 24 + i * 24); tx.setAttribute('font-size', 9); tx.setAttribute('fill', '#525252'); tx.setAttribute('font-family', 'IBM Plex Mono, monospace'); tx.textContent = t; g.append(tx);
  });
  const q = $('#doc-qim');
  for (let k = -4; k <= 4; k++) {
    const x = 320 + k * 60, odd = Math.abs(k) % 2 === 1;
    const c = document.createElementNS(NS, 'circle'); c.setAttribute('cx', x); c.setAttribute('cy', 45); c.setAttribute('r', 8); c.setAttribute('fill', odd ? '#14532D' : '#111111'); q.append(c);
    const t = document.createElementNS(NS, 'text'); t.setAttribute('x', x); t.setAttribute('y', 72); t.setAttribute('text-anchor', 'middle'); t.setAttribute('fill', '#525252'); t.textContent = `${k}Δ`; q.append(t);
    const b = document.createElementNS(NS, 'text'); b.setAttribute('x', x); b.setAttribute('y', 28); b.setAttribute('text-anchor', 'middle'); b.setAttribute('fill', odd ? '#14532D' : '#111111'); b.textContent = 'bit ' + (odd ? 1 : 0); q.append(b);
  }
}
$$('[data-jump]').forEach(a => a.addEventListener('click', e => { e.preventDefault(); const t = document.getElementById(a.dataset.jump); if (t) t.scrollIntoView({ behavior: 'smooth' }); }));

init();
