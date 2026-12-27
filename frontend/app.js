/* INKSEAL frontend — vanilla JS. Every number shown comes from the backend API. */
'use strict';
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const state = { config: null, embedFile: null, wmBlob: null, wmName: null, verifyFile: null,
  obsOrig: null, obsWm: null, cmpFile: null, ops: [], capacity: null, obsData: null, obsSel: null };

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
  $$('[data-nav]').forEach(a => { const on = a.dataset.nav === name; a.classList.toggle('active', on); on ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current'); });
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
  drop.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); input.click(); } });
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
  const i = $('#' + b.dataset.target); const t = i.type === 'password'; i.type = t ? 'text' : 'password'; b.textContent = t ? 'hide' : 'show'; b.setAttribute('aria-pressed', String(t));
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
  const maxAbs = Math.max(...(o.skipDc ? flat.slice(1) : flat).map(Math.abs), 1e-9);
  const lo = Math.min(...flat), hi = Math.max(...flat);
  const mid = new Set((o.mid || []).map(c => c.join(',')));
  m.forEach((row, u) => { const tr = h('tr'); row.forEach((v, c) => {
    let bg;
    if (o.mode === 'seq') bg = seqColor(hi > lo ? (v - lo) / (hi - lo) : 0);
    else if (o.mode === 'log') bg = seqColor(Math.log1p(Math.abs(v)) / Math.log1p(maxAbs));
    else bg = divColor(Math.sign(v) * Math.sqrt(Math.abs(v)), Math.sqrt(maxAbs));
    const d = o.dec ?? (Math.abs(v) >= 100 ? 0 : 1);
    const td = h('td', { title: `(${u},${c}) = ${v}`, text: (o.signed && +v.toFixed(d) > 0 ? '+' : '') + Number(v).toFixed(d) });
    if (o.skipDc && !u && !c) { bg = [236, 236, 230]; td.classList.add('dc'); td.title += ' (DC, outside the colour scale)'; }
    td.style.background = rgbCss(bg); td.style.color = darkBg(bg) ? '#fff' : '#111';
    if (mid.has(u + ',' + c)) td.classList.add('mid');
    if (o.onClick) {
      Object.entries({ tabindex: u || c ? -1 : 0, role: 'button', 'aria-label': td.title }).forEach(([k, x]) => td.setAttribute(k, x));
      td.addEventListener('click', () => o.onClick(u, c));
      td.addEventListener('keydown', e => {
        const step = { ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowLeft: [0, -1], ArrowRight: [0, 1] }[e.key];
        if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); o.onClick(u, c); }
        else if (step) { e.preventDefault(); const n = table.rows[u + step[0]]?.cells[c + step[1]]; if (n) { td.tabIndex = -1; n.tabIndex = 0; n.focus(); o.onClick(u + step[0], c + step[1]); } }
      });
    }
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
  drawDocs(); renderOps(); renderConfig(); renderHistory(); route();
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
    renderEmbedResult(j); renderQuality(j.metrics, j.capacity); logOp('Embed', `${state.embedFile.name} · ${j.stats.transform_mode} · Δ${j.stats.embedding_strength} · ${fmt(j.metrics.psnr_db, 1)} dB`);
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
  const causes = { authfail: ['The password is wrong.', 'The encrypted payload was modified. AES-GCM cannot tell these two apart.'],
    extractfail: ['The transform mode or strength differs from the one used to embed.', 'The image was recompressed, resized, cropped or edited.', 'The image has no INKSEAL watermark.'] }[cls];
  if (causes && !['invalid_image', 'invalid_parameters', 'insufficient_capacity'].includes(j.status)) out.append(h('div', { class: 'card' }, h('h4', { text: 'Possible causes' }), h('ul', {}, causes.map(t => h('li', { text: t })))));
  out.append(h('p', { class: 'row' }, h('span', { class: 'pill', text: 'mode: ' + j.diagnostics.transform_mode }), h('span', { class: 'pill', text: 'Δ = ' + j.diagnostics.embedding_strength })));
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
  $('#obs-row').max = gr - 1; $('#obs-col').max = gc - 1; clampBlock();
  $('#obs-info').textContent = `${bmp.width}×${bmp.height}px · ${gr}×${gc} blocks`;
  drawObsCanvas(); if (state.obsWm) inspect();
}
function clampBlock() { ['#obs-row', '#obs-col'].forEach(s => { const e = $(s); e.value = Math.max(0, Math.min(+e.max || 0, Math.floor(+e.value || 0))); }); }
$$('[data-step]').forEach(b => b.addEventListener('click', () => {
  if (!state.obsBmp) return;
  const [dr, dc] = b.dataset.step.split(',').map(Number);
  $('#obs-row').value = +$('#obs-row').value + dr; $('#obs-col').value = +$('#obs-col').value + dc; clampBlock(); drawObsCanvas(); inspect();
}));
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
['obs-row', 'obs-col', 'obs-mode', 'obs-alpha'].forEach(id => $('#' + id).addEventListener('change', () => { clampBlock(); drawObsCanvas(); if (state.obsOrig && state.obsWm) inspect(); }));
$('#obs-go').addEventListener('click', inspect);

let inspectSeq = 0;
async function inspect() {
  if (!state.obsOrig || !state.obsWm) return;
  setErr('obs-err');
  const fd = new FormData(); fd.append('original', state.obsOrig); fd.append('watermarked', state.obsWm);
  fd.append('block_row', $('#obs-row').value); fd.append('block_col', $('#obs-col').value); fd.append('transform_mode', $('#obs-mode').value); fd.append('alpha', $('#obs-alpha').value);
  const seq = ++inspectSeq;
  try { const j = await api('/api/inspect', fd); if (seq !== inspectSeq) return; state.obsData = j; renderObservatory(j); }
  catch (e) { if (seq !== inspectSeq) return; show($('#obs-out'), false); setErr('obs-err', e.message); }
}
const KIND = { dct: 'DCT-II', dst: 'DST-II', hybrid: 'Hybrid (DCT rows · DST columns)' };
function renderObservatory(d) {
  show($('#obs-out'));
  $('#obs-title').textContent = `Block (${d.block_row}, ${d.block_col}): rows ${d.pixel_origin[0]}–${d.pixel_origin[0] + 7}, columns ${d.pixel_origin[1]}–${d.pixel_origin[1] + 7}`;
  const bits = d.coefficient_details.filter(x => x.embedded).map(x => x.stream_bit_index);
  $('#obs-flags').replaceChildren(
    h('span', { class: 'pill', text: 'transform: ' + KIND[d.block_transform] }),
    h('span', { class: 'pill ' + (d.eligible ? 'ok' : 'bad'), text: d.eligible ? 'eligible' : 'skipped (transparent)' }),
    h('span', { class: 'pill ' + (d.watermark_detected ? 'ok' : 'warn'), text: d.watermark_detected ? 'watermark header found' : 'no watermark header at these settings' }),
    h('span', { class: 'pill ' + (bits.length ? 'ok' : ''), text: bits.length ? `carries stream bits ${bits[0]}–${bits[bits.length - 1]}` : 'carries no payload' }));
  renderCoefTable(d);
  const mid = d.mid_frequency_coordinates, co = d.original_coefficients, cw = d.watermarked_coefficients;
  const delta = cw.map((row, u) => row.map((v, c) => v - co[u][c]));
  const coef = { mid, skipDc: true, signed: true };
  const groups = [
    ['Pixels', 'Luminance (Y) before and after embedding.', [
      ['Original block', 'Y, 0–255', d.original_block, { mode: 'seq', dec: 0 }],
      ['Watermarked block', 'Y, 0–255', d.watermarked_block, { mode: 'seq', dec: 0 }],
      ['Pixel difference', 'watermarked − original', d.difference_matrix, { dec: 0, signed: true }]]],
    [`Coefficients in the selected transform (${KIND[d.block_transform]})`, 'Green outlines mark the four QIM positions.', [
      ['Original c', 'forward transform of the original', co, coef],
      ['Watermarked c′', 'measured from the watermarked image', cw, coef],
      ['Change c′ − c', 'includes 8-bit rounding and clipping', delta, { mid, signed: true }]]],
    ['QIM reconstruction', `Positions carrying payload are set to their lattice targets (Δ = ${d.embedding_strength}), using the bits read back from the watermarked image.`, [
      ['QIM-modified matrix', 'original with target values', d.qim_modified_coefficients, coef],
      ['Reconstructed block', 'inverse transform, before 8-bit rounding', d.reconstructed_block, { mode: 'seq', dec: 1 }]]],
    ['The original block under each transform', 'For comparison. Only the selected transform is used for this block.', [
      ['DCT-II', 'orthonormal', d.dct_coefficients, coef], ['DST-II', 'orthonormal', d.dst_coefficients, coef],
      ['Hybrid', 'DCT rows, DST columns', d.hybrid_coefficients, coef]]]];
  const box = $('#obs-matrices'); box.replaceChildren();
  groups.forEach(([title, note, items]) => {
    const grid = h('div', { class: 'mx-grid' });
    items.forEach(([t, sub, m, o]) => {
      const table = h('table', { class: 'mx-t', 'aria-label': `${t}, ${sub}` });
      grid.append(h('figure', { class: 'card mx' }, h('figcaption', {}, h('b', { text: t }), h('span', { text: sub })), table));
      renderMatrix(table, m, Object.assign({}, o, { onClick: o.mid ? selectCell : null }));
    });
    box.append(h('h3', { class: 'group', text: title }), h('p', { class: 'small muted', text: note }), grid);
  });
  selectCell(...(state.obsSel || mid[0]));
  renderColour(d);
}
function renderCoefTable(d) {
  const head = ['Position', 'Original c', 'QIM target', 'Measured c′', 'Parity', 'Stream bit'];
  $('#obs-coefs').replaceChildren(h('tr', {}, head.map(t => h('th', { scope: 'col', text: t }))),
    ...d.coefficient_details.map(x => h('tr', { 'data-pos': `${x.row},${x.col}` },
      h('td', {}, h('button', { type: 'button', class: 'btn sm', onclick: () => selectCell(x.row, x.col) }, `(${x.row}, ${x.col})`)),
      h('td', { text: fmt(x.original_coefficient, 3) }), h('td', { text: x.embedded ? fmt(x.modified_coefficient, 3) : 'not set' }),
      h('td', { text: fmt(x.watermarked_coefficient, 3) }), h('td', { text: x.extracted_bit }),
      h('td', { text: x.embedded ? x.stream_bit_index : 'none' }))));
}
/* Number line of the QIM lattice around one coefficient. Even multiples of Δ read as 0, odd as 1. */
function lattice(info) {
  const NS = 'http://www.w3.org/2000/svg';
  const el = (tag, attrs, text) => { const e = document.createElementNS(NS, tag); Object.entries(attrs).forEach(([k, v]) => e.setAttribute(k, v)); if (text != null) e.textContent = text; return e; };
  const D = info.embedding_strength, c = info.original_coefficient, m = info.watermarked_coefficient;
  const k0 = Math.floor(Math.min(c, m) / D) - 1, k1 = Math.ceil(Math.max(c, m) / D) + 1;
  const x = v => 30 + (v / D - k0) / (k1 - k0) * 540;
  const svg = el('svg', { viewBox: '0 0 600 130', class: 'lattice', role: 'img', 'aria-label': `QIM lattice: original ${fmt(c, 2)}, measured ${fmt(m, 2)}, step ${D}` });
  svg.append(el('line', { x1: 10, y1: 65, x2: 590, y2: 65, stroke: '#BDBDB5' }));
  const step = Math.max(1, Math.ceil((k1 - k0) / 9));
  for (let k = k0; k <= k1; k++) {
    const odd = Math.abs(k % 2);
    svg.append(el('circle', { cx: x(k * D), cy: 65, r: 4, fill: odd ? '#14532D' : '#111' }));
    if ((k - k0) % step === 0) svg.append(el('text', { x: x(k * D), y: 84, 'text-anchor': 'middle' }, `${k}Δ · ${odd}`));
  }
  const mark = (v, y, label, colour) => svg.append(el('line', { x1: x(v), y1: 65, x2: x(v), y2: y, stroke: colour, 'stroke-width': 1.5 }),
    el('text', { x: Math.max(60, Math.min(540, x(v))), y: y < 65 ? y - 5 : y + 13, 'text-anchor': 'middle', fill: colour }, label));
  mark(c, 40, `original ${fmt(c, 2)}`, '#525252'); mark(m, 102, `measured ${fmt(m, 2)}`, '#C81E1E');
  return svg;
}
function selectCell(u, c) {
  state.obsSel = [u, c]; const d = state.obsData; if (!d) return;
  $$('#obs-matrices table').filter(t => t.querySelector('td[role]')).forEach(t => { $$('td.sel', t).forEach(x => { x.classList.remove('sel'); x.setAttribute('aria-pressed', 'false'); }); const td = t.rows[u]?.cells[c]; if (td) { td.classList.add('sel'); td.setAttribute('aria-pressed', 'true'); } });
  $$('#obs-coefs tr[data-pos]').forEach(r => r.classList.toggle('sel', r.dataset.pos === `${u},${c}`));
  const box = $('#obs-detail'); box.replaceChildren(h('h3', { text: `Coefficient (${u}, ${c})` }));
  const info = d.coefficient_details.find(x => x.row === u && x.col === c);
  let rows;
  if (info) {
    const D = info.embedding_strength, k = info.quantization_index;
    box.append(lattice(info), h('p', { class: 'eqline mono', text: `k = round(${fmt(info.watermarked_coefficient, 3)} / ${D}) = ${k}; bit = ${k} mod 2 = ${info.extracted_bit}` }),
      h('p', { class: 'small muted', text: info.embedded
        ? `This position carries stream bit ${info.stream_bit_index}. QIM moves c from ${fmt(info.original_coefficient, 3)} to the nearest multiple of Δ with matching parity, ${fmt(info.modified_coefficient, 3)}. Rounding to 8-bit pixels then shifts the measured value slightly.`
        : 'This is an embedding position, but it carries no payload bit here, so the parity shown has no meaning.' }));
    rows = [['Band', info.band], ['Change, measured − original', fmt(info.reconstruction_difference, 4)]];
  } else {
    rows = [['Role', u + c === 0 ? 'DC term, never a QIM target' : 'not a QIM position'],
      ['Original', fmt(d.original_coefficients[u][c], 4)], ['Watermarked', fmt(d.watermarked_coefficients[u][c], 4)],
      ['Change', fmt(d.watermarked_coefficients[u][c] - d.original_coefficients[u][c], 4)],
      ['DCT / DST / Hybrid', [d.dct_coefficients, d.dst_coefficients, d.hybrid_coefficients].map(m => fmt(m[u][c], 3)).join(' / ')]];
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
const cmpDrop = bindDrop($('#cmp-drop'), $('#cmp-file'), f => { state.cmpFile = f; $('#exp-btn').disabled = false; }, 'cmp-drop-inner');
function refreshCmpUi() { show($('#cmp-use-embed'), !!state.embedFile); if (!$('#c-owner').value) $('#c-owner').value = $('#f-owner').value; }
$('#cmp-use-embed').addEventListener('click', () => { if (state.embedFile) { cmpDrop.set(state.embedFile); $('#c-owner').value = $('#f-owner').value || $('#c-owner').value; } });
/* ----------------------------------------------------------- experiment */
const HKEY = 'inkseal.experiments';
const loadHistory = () => { try { return JSON.parse(localStorage.getItem(HKEY)) || []; } catch { return []; } };
function renderHistory() {
  const list = loadHistory();
  $('#dash-history').replaceChildren(...(list.length ? list.map(e => h('li', {}, h('span', {}, h('b', { class: 'mono', text: e.id }), ` ${e.size}, Δ ${e.alpha}. Authenticated: ${e.summary}`), h('span', { class: 'faint mono', text: new Date(e.at).toLocaleString() })))
    : [h('li', { class: 'empty', text: 'No experiments recorded yet.' })]));
  show($('#dash-clear'), !!list.length);
}
$('#dash-clear').addEventListener('click', () => { try { localStorage.removeItem(HKEY); } catch {} renderHistory(); });
function renderConfig() {
  const c = state.config; if (!c.encryption) return;
  const mode = c.transform_modes.find(m => m.id === c.default_mode);
  $('#dash-config').replaceChildren(...[['API', `${c.app} ${c.version}, responding at page load`], ['Default mode', mode.name], ['Δ default (range)', `${c.default_alpha} (${c.alpha_min}–${c.alpha_max})`],
    ['QIM positions', c.mid_frequency_coordinates.map(x => `(${x})`).join(' ')], ['Upload limit', fmtBytes(c.max_upload_bytes)], ['Encryption', `${c.encryption.cipher}, ${c.encryption.kdf}`]]
    .map(([k, v]) => h('tr', {}, h('th', { text: k }), h('td', { text: v }))));
}
function renderQuality(m, c) {
  $('#dash-quality').replaceChildren(h('div', { class: 'tiles' }, tile('PSNR', fmt(m.psnr_db), 'dB'), tile('SSIM', fmt(m.ssim, 5)), tile('MSE', fmt(m.mse, 4))),
    h('p', { class: 'small faint', text: `Last embed in this session, ${c.width}×${c.height}px.` }));
}
function download(name, type, text) {
  const url = URL.createObjectURL(new Blob([text], { type }));
  h('a', { href: url, download: name }).click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
}
$('#cmp-form').addEventListener('submit', async ev => {
  ev.preventDefault(); setErr('cmp-err');
  if (!state.cmpFile) return setErr('cmp-err', 'Choose an image first.');
  if (!$('#c-owner').value.trim()) return setErr('cmp-err', 'Owner name is required.');
  if ($('#c-pass').value.length < 8) return setErr('cmp-err', 'Password must be at least 8 characters.');
  const fd = new FormData(); fd.append('image', state.cmpFile); fd.append('owner_name', $('#c-owner').value.trim()); fd.append('password', $('#c-pass').value); fd.append('alpha', $('#c-alpha').value);
  $('#exp-btn').disabled = true; show($('#cmp-progress'));
  try { const j = await api('/api/experiment', fd); renderExperiment(j); logOp('Experiment', `${state.cmpFile.name} · Δ${j.configuration.embedding_strength}`); $('#exp-out').scrollIntoView(); }
  catch (e) { setErr('cmp-err', e.message); }
  finally { show($('#cmp-progress'), false); $('#exp-btn').disabled = false; }
});
function renderExperiment(j) {
  const names = Object.fromEntries(state.config.transform_modes.map(m => [m.id, m.name]));
  const cfg = j.configuration, rs = j.results, d = j.display, w = d.window;
  const ok = rs.filter(r => r.status === 'embedded');
  const html = (cls, markup) => { const e = h('div', { class: cls }); e.innerHTML = markup; return e; };   // report.js escapes all text
  const section = (title, ...kids) => h('section', { class: 'card xs' }, h('h4', { text: title }), ...kids);
  const fig = (src, caption) => h('figure', {}, h('img', { src, alt: caption }), h('figcaption', { text: caption }));
  const row = (first, key) => h('div', { class: 'thumbs' }, first, ok.map(r => fig(j.visuals.modes[r.mode][key], names[r.mode])));
  const crop = h('details', {}, h('summary', { text: `Magnified crop (${w.width}×${w.height} px at x ${w.left}, y ${w.top}; not the whole image), original and watermarked images` }));
  const maps = () => h('div', { class: 'maps' }, rs.map(r => {
    const m = j.visuals.modes[r.mode], x = r.difference;
    if (!m) return h('figure', { class: 'map' }, h('b', { text: names[r.mode] }), h('p', { class: 'small muted', text: 'No map: embedding failed.' }));
    return h('figure', { class: 'map' }, h('b', { text: names[r.mode] }),
      h('button', { type: 'button', 'aria-label': `Show magnified crop, ${names[r.mode]}`, onclick: () => { crop.open = true; crop.scrollIntoView({ block: 'nearest' }); } },
        h('img', { src: m.heatmap, alt: `Difference map, ${names[r.mode]}`, height: 150, width: '100%', style: 'object-fit:contain' })),
      h('figcaption', { text: `max ${fmt(x.max, 2)} · mean ${fmt(x.mean, 4)} · ${fmt(100 * x.changed_pixels / (j.image.width * j.image.height), 2)} % changed · rows ${x.bounding_box ? `${x.bounding_box.top}–${x.bounding_box.bottom - 1}` : 'none'}` }));
  }));
  const status = ok.length === rs.length ? 'All modes embedded' : ok.length ? `Partial: ${ok.length} of ${rs.length} modes embedded` : 'Failed: no mode embedded';
  const save = (ext, type, make) => h('button', { type: 'button', class: 'btn sm', onclick: () => download(`inkseal-${j.experiment_id}.${ext}`, type, make()) }, `Download ${ext.toUpperCase()}`);
  $('#exp-out').replaceChildren(h('div', {},
    section('Experiment summary', h('div', { class: 'facts' }, [['Experiment', j.experiment_id], ['Status', status], ['Image', `${j.image.width}×${j.image.height} ${j.image.kind}`], ['Payload', `${cfg.payload_bytes} B, Δ ${cfg.embedding_strength}`],
      ['Modes embedded', `${ok.length} of ${rs.length}`], ['Attack conditions', `${Math.max(...rs.map(r => r.conditions.filter(c => c.ran).length))} of ${rs[0].conditions.length} run`]].map(([k, v]) => h('div', {}, h('span', { text: k }), h('b', { text: v })))),
      ...rs.filter(r => r.error).map(r => h('p', { class: 'small err', text: `${names[r.mode]} embedding failed: ${r.error}` }))),
    section('Quality comparison', html('bars', Report.metricBars(rs, names))),
    section('Robustness comparison', html('scroll', Report.berTable(rs, names))),
    section('Visual comparison', ...(ok.length ? [
      h('p', { class: 'small muted', text: 'Each map shows where pixels differ between the original and the watermarked image (white: unchanged). It says nothing about robustness.' }),
      maps(),
      h('div', { class: 'scale' }, h('span', { text: '0' }), h('i'), h('span', { text: `≥ ${fmt(d.scale_max, 2)} levels, one linear scale for all modes (${d.clip_percentile}th percentile of changed pixels)` })),
      (crop.append(row(fig(j.visuals.original_detail, 'Original, crop'), 'detail'), row(fig(j.visuals.original, 'Original'), 'watermarked')), crop)
    ] : [h('p', { class: 'small muted', text: 'No watermarked image was produced, so there is nothing to compare.' })])),
    section('Findings', h('dl', { class: 'findings' }, Report.observations(j, names).flatMap(t => {
      const i = t.indexOf(': ');
      return [h('dt', { text: i > 0 ? t.slice(0, i) : 'Note' }), h('dd', { text: i > 0 ? t.slice(i + 2) : t })];
    }))),
    h('details', { class: 'card xs' }, h('summary', { text: 'Detailed data and exports' }),
      h('div', { class: 'row' }, save('json', 'application/json', () => Report.toJson(j, names)), save('csv', 'text/csv', () => Report.toCsv(j))),
      h('table', { class: 'xtable' }, [['Created', j.created_at], ['Image SHA-256', j.image.sha256], ['Payload SHA-256', cfg.payload_sha256], ['Bits with header', cfg.payload_bits_with_header], ['QIM positions', cfg.coefficients.map(c => `(${c})`).join(' ')],
        ['Held constant', cfg.held_constant.join(', ')], ['Software', Object.entries(j.software).map(x => x.join(' ')).join(', ')], ['Reproducibility', j.reproducibility]].map(([k, v]) => h('tr', {}, h('th', { text: k }), h('td', { text: String(v) })))))));
  const summary = rs.map(r => `${r.mode} ${r.conditions.filter(c => c.authenticated).length}/${r.conditions.filter(c => c.ran).length}`).join(', ');
  try { localStorage.setItem(HKEY, JSON.stringify([{ id: j.experiment_id, at: j.created_at, size: `${j.image.width}×${j.image.height}`, alpha: cfg.embedding_strength, summary }, ...loadHistory()].slice(0, 8))); } catch {}
  renderHistory();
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
