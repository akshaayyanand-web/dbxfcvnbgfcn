/* Sanctions+ frontend: search form, force-directed graph, entity table, report. */
const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => Array.from(document.querySelectorAll(selector));

const state = {
  payload: {nodes: [], edges: [], findings: [], ubos: []},
  report: null,
  filters: {bands: new Set(['red', 'orange', 'green']), type: '', flag: '', q: ''},
  sort: {key: 'risk_score', dir: -1},
  countries: [],
  riskRatingOptions: null,
};

/* ---------------- theme toggle ---------------- */
function applyTheme(theme) {
  const root = document.documentElement;
  if (theme === 'light' || theme === 'dark') root.setAttribute('data-theme', theme);
  else root.removeAttribute('data-theme');
  const btn = $('#theme-toggle');
  if (!btn) return;
  const effective = theme || (matchMedia('(prefers-color-scheme:dark)').matches ? 'dark' : 'light');
  const next = effective === 'dark' ? 'light' : 'dark';
  btn.querySelector('.theme-toggle-icon').textContent = effective === 'dark' ? '☀️' : '🌙';
  btn.querySelector('.theme-toggle-label').textContent = next === 'dark' ? 'Dark mode' : 'Light mode';
  btn.setAttribute('aria-label', `Switch to ${next} mode`);
  btn.title = `Switch to ${next} mode`;
}
applyTheme(document.documentElement.getAttribute('data-theme'));
$('#theme-toggle').addEventListener('click', () => {
  const current = document.documentElement.getAttribute('data-theme')
    || (matchMedia('(prefers-color-scheme:dark)').matches ? 'dark' : 'light');
  const next = current === 'dark' ? 'light' : 'dark';
  applyTheme(next);
  try { localStorage.setItem('sanctionsplus-theme', next); } catch (e) { /* ignore */ }
});

const canvas = $('#canvas'), ctx = canvas.getContext('2d');
let sim = {nodes: [], edges: []}, view = {x: 0, y: 0, k: 1};
let selected = null, highlight = new Set(), dragNode = null, panning = null, raf = null;

const css = (name) => getComputedStyle(document.body).getPropertyValue(name).trim();
const BAND_LABEL = {red: 'High risk', orange: 'Elevated risk', green: 'No flags found'};
const FLAG_LABEL = {
  sanctioned: 'sanctioned',
  sanction_linked: 'sanction-linked',
  pep: 'PEP',
  pep_associate: 'PEP associate',
  crime: 'crime',
  debarred: 'debarred',
  wanted: 'wanted',
  leak: 'leak',
};
const flagLabel = (flag) => FLAG_LABEL[flag] || flag.replace(/_/g, ' ');

const MARKING_LABEL = {black_list: 'Black list', grey_list: 'Grey list', sanctions_regime: 'Sanctioned'};
const CLASSIFICATION_LABEL = {
  unreviewed: 'Unreviewed', confirmed: 'Confirmed match', partial: 'Partial match',
  false: 'False match', no_match: 'No match',
};
// Bodies with a country-level sanctions programme (see
// reference.sanctioning_bodies) — rendered as one combined badge listing
// every body that applies, e.g. "SANCTIONED: UN, OFAC, EU".
function sanctionsBadge(bodies) {
  return bodies && bodies.length
    ? `<span class="sev marking-sanctions_regime">SANCTIONED: ${escapeHtml(bodies.join(', '))}</span>` : '';
}
// A FATF black/grey list finding gets its own marking, distinct from the
// generic high/medium severity pill, so "this jurisdiction is on the FATF
// black list" doesn't read the same as "this entity is sanctioned".
function findingClass(f) { return f.marking ? `marking-${f.marking}` : f.severity; }
function findingBadgeText(f) { return f.marking ? MARKING_LABEL[f.marking] : f.severity; }

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g,
    (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
}

/* ------------------------------------------------------------------ *
 * Reference data for the dropdowns
 * ------------------------------------------------------------------ */
async function loadReference() {
  const response = await fetch('/api/reference');
  const {countries, jurisdictions} = await response.json();
  state.countries = countries;
  fetch('/api/risk_rating/options').then((r) => r.json()).then((o) => {
    state.riskRatingOptions = o;
    renderRiskAssessmentTab();
  });

  const nationality = $('#nationality');
  countries.forEach((c) => nationality.add(new Option(`${c.name} (${c.code.toUpperCase()})`, c.code)));

  const jurisdiction = $('#jurisdiction');
  const groups = new Map();
  jurisdictions.forEach((j) => {
    const key = j.group === 'Country' ? 'Countries' : j.group;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(j);
  });
  for (const [label, items] of groups) {
    const optgroup = document.createElement('optgroup');
    optgroup.label = label;
    items.forEach((j) => optgroup.appendChild(new Option(`${j.name} (${j.code})`, j.code)));
    jurisdiction.appendChild(optgroup);
  }

  const year = $('#dob_year');
  const thisYear = new Date().getFullYear();
  for (let y = thisYear; y >= 1900; y--) year.add(new Option(String(y), String(y)));
}

function birthDateValue() {
  return $('#dob_year').value;
}

/* ------------------------------------------------------------------ *
 * Status chips + search
 * ------------------------------------------------------------------ */
fetch('/api/status').then((r) => r.json()).then((s) => {
  const chips = [['OpenSanctions', s.opensanctions], ['OpenCorporates', s.opencorporates]]
    .map(([label, on]) => `<span class="chip ${on ? 'on' : ''}">${label} ${on ? 'live' : 'off'}</span>`)
    .join('') + '<span class="chip on">Adverse media search</span>';
  $('#chips').innerHTML = chips + (s.demo_mode ? '<span class="chip demo">demo data</span>' : '');
});

function syncOptional() {
  const type = $('#entity_type').value;
  $$('[data-for]').forEach((block) => {
    block.style.display = (type === 'any' || block.dataset.for === type) ? '' : 'none';
  });
}
$('#entity_type').addEventListener('change', syncOptional);

/* ------------------------------------------------------------------ *
 * Presentation link — /app/?demo=1
 * Loads a baked-in, always-available result set (no live OpenSanctions/
 * OpenCorporates call) so a demo in front of an audience never depends on
 * a third-party API being up, fast, or unrate-limited at that moment.
 * Three examples, switchable with one click, no page reload:
 *   - Falcon Capital: a company with a full ownership network, a sanctioned
 *     shareholder, a nominee director and a shared registered address.
 *   - Rishi Sunak: a real public figure, shown only for the true, public,
 *     non-defamatory fact that a former head of government is a Politically
 *     Exposed Person — no adverse finding is invented for him.
 *   - Sanjay Ajay: an illustrative individual with a clean screening result
 *     and a filled-in client risk-rating worksheet example.
 * ------------------------------------------------------------------ */
const PRESETS = {
  falcon: {file: 'demo_payload_falcon.json', name: 'Falcon Capital', entityType: 'any', label: 'Falcon Capital — company network'},
  sunak: {file: 'demo_payload_sunak.json', name: 'Rishi Sunak', entityType: 'any', label: 'Rishi Sunak — PEP example'},
  sanjay: {file: 'demo_payload_sanjay.json', name: 'Sanjay Ajay', entityType: 'person', label: 'Sanjay Ajay — individual example', nationality: 'in', dobYear: '1980', jurisdiction: 'ae'},
};

async function loadPresentationDemo(presetKey) {
  const preset = PRESETS[presetKey] || PRESETS.falcon;
  $$('.example-btn').forEach((b) => b.classList.toggle('selected', b.dataset.preset === presetKey));
  $('#name').value = preset.name;
  $('#entity_type').value = preset.entityType;
  syncOptional();
  $('#nationality').value = preset.nationality || '';
  $('#dob_year').value = preset.dobYear || '';
  $('#jurisdiction').value = preset.jurisdiction || '';
  $('#status').textContent = 'loading example…';
  const response = await fetch(preset.file);
  const payload = await response.json();
  render(payload);
  const root = (payload.nodes || []).find((n) => n.is_root);
  if (root) await openReport(root.id);
  if (presetKey === 'sanjay') fillRiskAssessmentExample();
}

function renderExamplesPicker() {
  const nav = $('.nav-modules');
  if (!nav || $('#examples-picker')) return;
  const panel = document.createElement('div');
  panel.id = 'examples-picker';
  panel.className = 'sidebar-sources';
  panel.innerHTML = '<span class="sidebar-label">Presentation examples</span>' +
    Object.entries(PRESETS).map(([key, p]) =>
      `<button type="button" class="ghost small example-btn" data-preset="${key}" style="width:100%;margin:0 0 4px;text-align:left">${escapeHtml(p.label)}</button>`
    ).join('');
  nav.insertAdjacentElement('afterend', panel);
  $$('.example-btn').forEach((btn) => {
    btn.addEventListener('click', () => loadPresentationDemo(btn.dataset.preset));
  });
}

// Fills the standalone client risk-rating worksheet with a plausible,
// clean example (salaried, local bank transfer, no PEP/sanctions hit) and
// calculates it — this worksheet is always a manual, standalone entry, so
// pre-filling it here is just example data, same as any other demo field.
async function fillRiskAssessmentExample() {
  // renderRiskAssessmentTab() runs off a separate, unawaited fetch inside
  // loadReference() — wait for the worksheet fields to actually exist
  // rather than guessing a fixed delay, so a slow connection doesn't
  // silently produce an unfilled form during a live presentation.
  for (let i = 0; i < 100 && !$('#rr-nationality'); i++) {
    await new Promise((resolve) => setTimeout(resolve, 50));
  }
  showTab('risk');
  const setIfPresent = (id, value) => { const el = $('#' + id); if (el) el.value = value; };
  setIfPresent('rr-nationality', 'in');
  setIfPresent('rr-birth', 'in');
  setIfPresent('rr-residence', 'ae');
  setIfPresent('rr-work', 'ae');
  setIfPresent('rr-screen-name', 'Sanjay Ajay');
  setIfPresent('rr-screening', 'Screened, PEP not identified, not on relevant lists');
  setIfPresent('rr-employment-type', 'Salaried');
  setIfPresent('rr-employment-industry', 'Technology software and services');
  setIfPresent('rr-payment', 'Local Bank Transfer');
  setIfPresent('rr-funds', 'Employment (Salaried)');
  setIfPresent('rr-notes', 'Standard onboarding. Client is a salaried software professional; '
    + 'employment and source of funds verified via payslips and bank statements. No PEP or '
    + 'adverse-media screening hits. Rating and review interval follow the score above.');
  const calc = $('#rr-calculate');
  if (calc) calc.click();
}
$('#form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const params = new URLSearchParams();
  ['name', 'entity_type', 'nationality', 'reg_number', 'jurisdiction', 'hops']
    .forEach((id) => { const value = $('#' + id).value; if (value) params.set(id, value); });
  const dob = birthDateValue();
  if (dob) params.set('birth_date', dob);

  $('#go').disabled = true;
  $('#status').textContent = 'searching…';
  try {
    const response = await fetch('/api/search?' + params.toString());
    const payload = await response.json();
    if (payload.error) throw new Error(payload.error);
    render(payload);
    const depth = $('#deep-research').value;
    if (depth) {
      const fields = Object.fromEntries(params.entries());
      // Attach the scanned document only if this search is for the name it gave.
      const scan = state.lastScan;
      const file = scan && scan.name === fields.name ? scan.file : null;
      await startResearch({...fields, depth}, file);
    }
  } catch (error) {
    $('#errors').innerHTML = `<div class="err">${escapeHtml(error.message)}</div>`;
    $('#status').textContent = 'error';
  } finally {
    $('#go').disabled = false;
  }
});

/* ------------------------------------------------------------------ *
 * Tabs
 * ------------------------------------------------------------------ */
const TABS = ['graph', 'table', 'report', 'risk', 'workspace', 'connectors'];
function showTab(name) {
  TABS.forEach((tab) => {
    $('#tab-' + tab).setAttribute('aria-selected', String(tab === name));
    $('#pane-' + tab).classList.toggle('active', tab === name);
  });
  if (name === 'graph') resize();
  if (name === 'workspace') loadWorkspace();
  if (name === 'connectors') loadConnectors();
}
TABS.forEach((tab) => {
  $('#tab-' + tab).addEventListener('click', () => showTab(tab));
});

/* ------------------------------------------------------------------ *
 * Render a search result
 * ------------------------------------------------------------------ */
function render(payload) {
  state.payload = payload;
  state.report = null;
  selected = null;
  highlight = new Set();
  $('#errors').innerHTML = (payload.errors || [])
    .map((e) => `<div class="err"><b>${escapeHtml(e.source)}</b>: ${escapeHtml(e.message)}</div>`)
    .join('');
  $('#status').textContent = payload.matched
    ? `${payload.stats.node_count} entities · ${payload.stats.edge_count} relationships`
    : 'no match';
  renderEmptyState(payload);
  $('#report').innerHTML = '<p class="empty">Pick a name from the Table tab, or click a node on the graph.</p>';
  layout(payload);
  renderTable();
  renderSidebar(payload);
  showTab($('#tab-report').getAttribute('aria-selected') === 'true' ? 'table' : 'graph');
}

function renderEmptyState(payload) {
  const banner = $('#empty-state');
  if (payload.matched) { banner.style.display = 'none'; return; }
  const live = (payload.sources_used || []).filter((s) => s !== 'demo');
  banner.style.display = 'block';
  banner.innerHTML = live.length
    ? `<h3>No match for “${escapeHtml(payload.query.name || '')}”</h3>
       <p>Searched: ${escapeHtml(live.join(', '))}. Nothing in those sources matched this
       name with the identifiers given.</p>
       <p class="empty">Try removing an optional field (an exact birth date or jurisdiction
       will exclude a record that has the year only), or check the spelling used by the
       registry rather than the common transliteration.</p>`
    : `<h3>No sources configured</h3>
       <p>Add an API key to <code>.env</code> and restart the server to search live data.</p>`;

  const media = payload.adverse_media;
  if (media && media.manual_search) {
    banner.innerHTML += `<h3>Adverse media screening</h3>
      <div class="amber">
        <p>Structured keyword search — ${media.manual_search.keyword_count} AML/CFT terms
          joined with this name into one reproducible query.</p>
        <p>
          <a href="${escapeHtml(media.manual_search.url)}" target="_blank" rel="noopener">Open manual search →</a>
          &nbsp;·&nbsp;
          <a href="${escapeHtml(media.manual_search.general_url)}" target="_blank" rel="noopener">Know more about ${escapeHtml(payload.query.name || '')} →</a>
        </p>
      </div>`;
  }
}

/* ------------------------------------------------------------------ *
 * Table
 * ------------------------------------------------------------------ */
const EDGE_PHRASE = {
  owns: 'Owner of',
  shareholder_of: 'Shareholder in',
  directs: 'Director of',
  registered_at: 'Registered at',
  linked_to: 'Linked to',
};
const REVERSE_PHRASE = {
  owns: 'Owned by',
  shareholder_of: 'Shares held by',
  directs: 'Directed by',
  registered_at: 'Registered office of',
  linked_to: 'Linked to',
};

function nameOf(id) {
  const node = (state.payload.nodes || []).find((n) => n.id === id);
  return node ? node.name : '';
}

function relationshipOf(node) {
  if (node.is_root) return 'Search match';
  const edges = (state.payload.edges || []).filter((e) => e.type !== 'possibly_same_as');

  const outgoing = edges.filter((e) => e.source === node.id);
  if (outgoing.length) {
    // Group by relationship type so a nominee reads "Director of 8 entities"
    // rather than naming whichever company happened to come first.
    const byType = {};
    outgoing.forEach((e) => { (byType[e.type] = byType[e.type] || []).push(e); });
    return Object.entries(byType).map(([type, group]) => {
      const phrase = EDGE_PHRASE[type] || type.replace(/_/g, ' ');
      if (group.length === 1) {
        const share = group[0].share_pct ? ` (${group[0].share_pct}%)` : '';
        return `${phrase} ${nameOf(group[0].target)}${share}`;
      }
      return `${phrase} ${group.length} entities`;
    }).join(' · ');
  }

  const incoming = edges.filter((e) => e.target === node.id);
  if (incoming.length) {
    const first = incoming[0];
    const phrase = REVERSE_PHRASE[first.type] || first.type.replace(/_/g, ' ');
    return incoming.length === 1
      ? `${phrase} ${nameOf(first.source)}`
      : `${phrase} ${incoming.length} entities`;
  }
  return '—';
}

function visibleRows() {
  const {bands, type, flag, q} = state.filters;
  const query = q.trim().toLowerCase();
  return (state.payload.nodes || [])
    .filter((n) => bands.has(n.risk_band))
    .filter((n) => !type || n.type === type)
    .filter((n) => {
      if (!flag) return true;
      const flags = n.risk_flags || [];
      return flag === 'none' ? flags.length === 0 : flags.includes(flag);
    })
    .filter((n) => !query || (n.name || '').toLowerCase().includes(query))
    .map((n) => ({...n, role: relationshipOf(n)}))
    .sort((a, b) => {
      const {key, dir} = state.sort;
      const av = key === 'flags' ? (a.risk_flags || []).join() : (a[key] ?? '');
      const bv = key === 'flags' ? (b.risk_flags || []).join() : (b[key] ?? '');
      if (typeof av === 'number' && typeof bv === 'number') return (av - bv) * dir;
      return String(av).localeCompare(String(bv)) * dir;
    });
}

function renderTable() {
  const rows = visibleRows();
  $('#table-count').textContent =
    `${rows.length} of ${(state.payload.nodes || []).length} shown`;
  $('#table-body').innerHTML = rows.map((n) => `
    <tr>
      <td class="band ${n.risk_band}"></td>
      <td><button class="namebtn" data-node="${escapeHtml(n.id)}">${escapeHtml(n.name)}</button>
        ${n.is_root ? '<div class="empty" style="font-size:11px">search match</div>' : ''}</td>
      <td>${escapeHtml((n.type || '').replace(/^\w/, (c) => c.toUpperCase()))}</td>
      <td>${escapeHtml(n.role)}</td>
      <td>${escapeHtml(n.jurisdiction_label || n.country_label || n.jurisdiction || '')}</td>
      <td>${(n.risk_flags || []).map((f) =>
        `<span class="tag-flag ${f}">${escapeHtml(flagLabel(f))}</span>`).join('') || '<span class="empty">—</span>'}</td>
      <td class="num">${n.risk_score}</td>
    </tr>`).join('');
  $$('#table-body .namebtn').forEach((button) => {
    button.addEventListener('click', () => openReport(button.dataset.node));
  });
}

$$('.pill[data-band]').forEach((pill) => {
  pill.addEventListener('click', () => {
    const band = pill.dataset.band;
    const pressed = pill.getAttribute('aria-pressed') === 'true';
    pill.setAttribute('aria-pressed', String(!pressed));
    if (pressed) state.filters.bands.delete(band); else state.filters.bands.add(band);
    renderTable();
  });
});
$('#filter-type').addEventListener('change', (e) => { state.filters.type = e.target.value; renderTable(); });
$('#filter-flag').addEventListener('change', (e) => { state.filters.flag = e.target.value; renderTable(); });
$('#filter-q').addEventListener('input', (e) => { state.filters.q = e.target.value; renderTable(); });
$$('th[data-sort]').forEach((th) => {
  th.addEventListener('click', () => {
    const key = th.dataset.sort;
    state.sort = {key, dir: state.sort.key === key ? -state.sort.dir : (key === 'risk_score' ? -1 : 1)};
    $$('th[data-sort]').forEach((other) => other.removeAttribute('aria-sort'));
    th.setAttribute('aria-sort', state.sort.dir === 1 ? 'ascending' : 'descending');
    renderTable();
  });
});

/* ------------------------------------------------------------------ *
 * Report
 * ------------------------------------------------------------------ */
async function openReport(nodeId) {
  showTab('report');
  $('#report').innerHTML = '<p class="empty">Building report…</p>';
  const response = await fetch('/api/report', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({payload: state.payload, node_id: nodeId}),
  });
  const report = await response.json();
  if (report.error) {
    $('#report').innerHTML = `<p class="err">${escapeHtml(report.error)}</p>`;
    return;
  }
  state.report = report;
  renderReport(report);
  selected = nodeId;
  highlight = new Set([nodeId]);
  draw();
}

function affiliationTable(entries, emptyText) {
  if (!entries.length) return `<p class="empty">${emptyText}</p>`;
  return `<table><thead><tr>
      <th class="band"></th><th>Entity</th><th>Role</th><th>Stake</th>
      <th>Jurisdiction</th><th>Period</th></tr></thead><tbody>
    ${entries.map((a) => `<tr>
      <td class="band ${a.band}"></td>
      <td><button class="namebtn" data-node="${escapeHtml(a.id)}">${escapeHtml(a.name)}</button>
        ${(a.flags || []).map((f) => `<span class="tag-flag ${f}">${escapeHtml(flagLabel(f))}</span>`).join('')}</td>
      <td>${escapeHtml(a.detail_role || a.role)}</td>
      <td class="num">${escapeHtml(a.share || '—')}</td>
      <td>${escapeHtml(a.jurisdiction || '—')}</td>
      <td>${escapeHtml([a.start_date, a.end_date].filter(Boolean).join(' – ') || 'no dates recorded')}</td>
    </tr>`).join('')}</tbody></table>`;
}

const RATING_BAND_LABEL = {low: 'Low', medium: 'Medium', high: 'High'};

function countrySelect(id, label, defaultCode) {
  const opts = state.countries.map((c) =>
    `<option value="${escapeHtml(c.code)}" ${c.code === defaultCode ? 'selected' : ''}>${escapeHtml(c.name)}</option>`).join('');
  return `<label for="${id}">${escapeHtml(label)}</label>
    <select id="${id}"><option value="">Select…</option>${opts}</select>`;
}

function optionSelect(id, label, choices) {
  const opts = (choices || []).map((c) =>
    `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`).join('');
  return `<label for="${id}">${escapeHtml(label)}</label>
    <select id="${id}"><option value="">Select…</option>${opts}</select>`;
}

function renderRiskAssessmentTab() {
  const target = $('#risk-assessment');
  if (!state.riskRatingOptions) {
    target.innerHTML = '<p class="empty">Risk-rating data did not load — try refreshing the page.</p>';
    return;
  }
  const o = state.riskRatingOptions;
  target.innerHTML = `
    <h2>Client risk rating</h2>
    <p class="meta">A standalone worksheet — the same weighted rubric a real MLRO runs in a
      KYC risk-rating spreadsheet. It is not tied to any search, entity, or PEP/sanctions
      screening result: enter a client's details below and it scores exactly what you enter.</p>
    <p class="note">Source: ${escapeHtml(o.source)}.</p>
    <div class="rating-form">
      ${countrySelect('rr-nationality', 'Nationality')}
      ${countrySelect('rr-birth', 'Country of birth')}
      ${countrySelect('rr-residence', 'Country of residence')}
      ${countrySelect('rr-work', 'Business / work location')}
    </div>
    <label for="rr-screen-name">Full name to screen (optional)</label>
    <div class="screen-row">
      <input id="rr-screen-name" type="text" placeholder="Full name">
      <button class="ghost" id="rr-screen" type="button">Screen this name</button>
    </div>
    <details class="screen-details">
      <summary>More identifying details (optional) — the more you enter, the fewer
        false-positive namesakes a live search returns</summary>

      <p class="hint">Personal information</p>
      <div class="rating-form">
        <label for="sf-alias">Alias / other names</label>
        <input id="sf-alias" type="text" placeholder="Also known as">
        ${countrySelect('sf-nationality', 'Nationality')}
        <label for="sf-dob">Date of birth</label>
        <input id="sf-dob" type="date">
        <label for="sf-pob">Place of birth</label>
        <input id="sf-pob" type="text">
        <label for="sf-gender">Gender</label>
        <select id="sf-gender"><option value="">Select…</option>
          <option>Male</option><option>Female</option><option>Other</option></select>
        ${countrySelect('sf-residence', 'Country of residence')}
        <label for="sf-address">Current address</label>
        <input id="sf-address" type="text">
        <label for="sf-passport">Passport number</label>
        <input id="sf-passport" type="text">
        <label for="sf-national-id">National ID number</label>
        <input id="sf-national-id" type="text">
        <label for="sf-visa">Visa number (optional)</label>
        <input id="sf-visa" type="text">
      </div>

      <p class="hint">Employment information</p>
      <div class="rating-form">
        <label for="sf-occupation">Occupation</label>
        <input id="sf-occupation" type="text">
        <label for="sf-employer">Employer</label>
        <input id="sf-employer" type="text">
        <label for="sf-position">Position / title</label>
        <input id="sf-position" type="text">
        <label for="sf-industry">Industry</label>
        <input id="sf-industry" type="text">
      </div>

      <p class="hint">Business information (if applicable)</p>
      <div class="rating-form">
        <label for="sf-company-name">Company name</label>
        <input id="sf-company-name" type="text">
        <label for="sf-reg-number">Registration number</label>
        <input id="sf-reg-number" type="text">
        ${countrySelect('sf-reg-country', 'Country of registration')}
        <label for="sf-company-address">Company address</label>
        <input id="sf-company-address" type="text">
      </div>

      <p class="hint">Additional screening fields</p>
      <div class="rating-form">
        <label for="sf-email">Email address</label>
        <input id="sf-email" type="email">
        <label for="sf-phone">Phone number</label>
        <input id="sf-phone" type="tel">
        <label for="sf-website">Website</label>
        <input id="sf-website" type="text">
        <label for="sf-tax-id">Tax identification number</label>
        <input id="sf-tax-id" type="text">
        <label for="sf-associates">Known associates</label>
        <input id="sf-associates" type="text">
        <label for="sf-pep">Politically Exposed Person (PEP) indicator</label>
        <select id="sf-pep"><option value="">Unknown</option>
          <option value="Yes">Yes</option><option value="No">No</option></select>
        <label for="sf-sanctions-ref">Sanctions search reference</label>
        <input id="sf-sanctions-ref" type="text">
        <label for="sf-screen-notes">Additional notes</label>
        <textarea id="sf-screen-notes" rows="2"></textarea>
      </div>
    </details>
    <div id="rr-screen-result"></div>
    <div class="rating-form">
      ${optionSelect('rr-screening', 'Screening outcome', o.screening_outcome)}
      ${optionSelect('rr-employment-type', 'Employment type', o.employment_type)}
      ${optionSelect('rr-employment-industry', 'Employment industry', o.employment_industry)}
      ${optionSelect('rr-payment', 'Mode of payment', o.mode_of_payment)}
      ${optionSelect('rr-funds', 'Source of funds / wealth', o.source_of_funds)}
    </div>
    <div class="rating-form">
      <label for="rr-reference">Screening reference (optional)</label>
      <input id="rr-reference" type="text" placeholder="e.g. case or file number">
      <label for="rr-prepared-by">Prepared by (optional)</label>
      <input id="rr-prepared-by" type="text" placeholder="Analyst name">
      <label for="rr-review-status">Review status</label>
      <select id="rr-review-status">
        <option>Draft — pending review</option>
        <option>Under review</option>
        <option>Approved</option>
        <option>Rejected — requires rework</option>
      </select>
    </div>
    <label for="rr-notes">Compliance notes (optional)</label>
    <textarea id="rr-notes" rows="3" placeholder="Free-text notes for the compliance file"></textarea>
    <div class="actions">
      <button class="ghost" id="rr-calculate" type="button">Calculate rating</button>
      <button class="ghost" id="rr-download" type="button" disabled>Download PDF</button>
    </div>
    <div id="rr-result"></div>`;

  state.riskRatingInputs = null;
  $('#rr-screen').addEventListener('click', async () => {
    const name = $('#rr-screen-name').value.trim();
    if (!name) {
      $('#rr-screen-result').innerHTML = '<p class="err">Enter a name first.</p>';
      return;
    }
    $('#rr-screen-result').innerHTML = '<p class="empty">Screening…</p>';
    const details = {
      alias: $('#sf-alias').value.trim(),
      nationality: $('#sf-nationality').value,
      birth_date: $('#sf-dob').value,
      place_of_birth: $('#sf-pob').value.trim(),
      gender: $('#sf-gender').value,
      country_of_residence: $('#sf-residence').value,
      address: $('#sf-address').value.trim(),
      passport_number: $('#sf-passport').value.trim(),
      national_id_number: $('#sf-national-id').value.trim(),
      visa_number: $('#sf-visa').value.trim(),
      occupation: $('#sf-occupation').value.trim(),
      employer: $('#sf-employer').value.trim(),
      position: $('#sf-position').value.trim(),
      industry: $('#sf-industry').value.trim(),
      company_name: $('#sf-company-name').value.trim(),
      registration_number: $('#sf-reg-number').value.trim(),
      country_of_registration: $('#sf-reg-country').value,
      company_address: $('#sf-company-address').value.trim(),
      email: $('#sf-email').value.trim(),
      phone: $('#sf-phone').value.trim(),
      website: $('#sf-website').value.trim(),
      tax_id: $('#sf-tax-id').value.trim(),
      known_associates: $('#sf-associates').value.trim(),
      pep_indicator: $('#sf-pep').value,
      sanctions_reference: $('#sf-sanctions-ref').value.trim(),
      notes: $('#sf-screen-notes').value.trim(),
    };
    const response = await fetch('/api/screen', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({name, ...details}),
    });
    const result = await response.json();
    if (result.error) {
      $('#rr-screen-result').innerHTML = `<p class="err">${escapeHtml(result.error)}</p>`;
      return;
    }
    $('#rr-screening').value = result.outcome;
    state.lastScreen = {name, matches: result.matches || []};
    const matches = (result.matches || []).map((m, i) =>
      `<li>${escapeHtml(m.name)}${m.score != null ? ` (${Math.round(m.score * 100)}% match)` : ''}
        ${m.country ? ` — ${escapeHtml(m.country)}` : ''}
        ${m.fatf_marking ? `<span class="sev marking-${m.fatf_marking}">${escapeHtml(MARKING_LABEL[m.fatf_marking])}</span>` : ''}
        ${sanctionsBadge(m.sanctioning_bodies)}
        ${(m.flags || []).map((f) => `<span class="tag-flag ${f}">${escapeHtml(flagLabel(f))}</span>`).join('')}
        <button class="ghost small" type="button" data-goaml-match="${i}">goAML report</button>
      </li>`).join('');
    const suppliedDetails = Object.entries(result.screening_details || {});
    $('#rr-screen-result').innerHTML = `
      <p class="note">Set screening outcome to “${escapeHtml(result.outcome)}”
        ${result.demo_mode ? '(demo data — no live sanctions key configured)' : ''}.
        Adjust the dropdown below if you disagree.</p>
      ${matches ? `<ul class="screen-matches">${matches}</ul>`
                : '<p class="empty">No matches found.</p>'}
      ${suppliedDetails.length ? `<p class="note">Identifying details on this screening record: ${
        suppliedDetails.map(([k, v]) => `${escapeHtml(k.replace(/_/g, ' '))}: ${escapeHtml(v)}`).join(' · ')
      }</p>` : ''}`;
    $$('[data-goaml-match]').forEach((button) => button.addEventListener('click', () => {
      const match = state.lastScreen.matches[Number(button.dataset.goamlMatch)];
      generateMatchReport(button, state.lastScreen.name, match);
    }));
  });
  $('#rr-calculate').addEventListener('click', async () => {
    $('#rr-result').innerHTML = '<p class="empty">Calculating…</p>';
    const inputs = {
      nationality: $('#rr-nationality').value,
      country_of_birth: $('#rr-birth').value,
      country_of_residence: $('#rr-residence').value,
      business_work_location: $('#rr-work').value,
      screening_outcome: $('#rr-screening').value,
      employment_type: $('#rr-employment-type').value,
      employment_industry: $('#rr-employment-industry').value,
      mode_of_payment: $('#rr-payment').value,
      source_of_funds: $('#rr-funds').value,
      subject_name: $('#rr-screen-name').value.trim(),
      screening_reference: $('#rr-reference').value.trim(),
      prepared_by: $('#rr-prepared-by').value.trim(),
      review_status: $('#rr-review-status').value,
      compliance_notes: $('#rr-notes').value.trim(),
    };
    const response = await fetch('/api/risk_rating', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(inputs),
    });
    const result = await response.json();
    $('#rr-result').innerHTML = result.error
      ? `<p class="err">${escapeHtml(result.error)}</p>` : renderRiskRating(result);
    if (!result.error) {
      state.riskRatingInputs = inputs;
      $('#rr-download').disabled = false;
    }
  });
  $('#rr-download').addEventListener('click', async () => {
    const button = $('#rr-download');
    button.disabled = true;
    button.textContent = 'Building PDF…';
    try {
      const response = await fetch('/api/risk_rating.pdf', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(state.riskRatingInputs || {}),
      });
      if (!response.ok) throw new Error('The server could not build the PDF.');
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'SanctionsPlus_Client_Risk_Rating.pdf';
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 4000);
    } catch (error) {
      alert(error.message);
    } finally {
      button.disabled = false;
      button.textContent = 'Download PDF';
    }
  });
}

function renderRiskRating(result) {
  const rows = result.rows.map((r) => `<tr>
      <td>${escapeHtml(r.criterion)}</td>
      <td>${escapeHtml(r.selected || '—')}
        ${r.marking ? `<span class="sev marking-${r.marking}">${escapeHtml(MARKING_LABEL[r.marking])}</span>` : ''}
        ${sanctionsBadge(r.sanctioning_bodies)}</td>
      <td class="num">${r.score ?? '—'}</td>
      <td class="num">${r.weight ?? '—'}</td>
      <td class="num">${r.weighted_score ?? '—'}</td>
    </tr>`).join('');
  const bandChip = result.band
    ? `<span class="band-chip ${result.band === 'low' ? 'green' : result.band === 'medium' ? 'orange' : 'red'}">
        ${RATING_BAND_LABEL[result.band]} risk — ${result.score} / 100</span>`
    : '<p class="empty">Select every field to compute a score.</p>';
  const missing = result.missing.length
    ? `<p class="note">Not yet scored: ${escapeHtml(result.missing.join(', '))}.</p>` : '';
  return `${bandChip}${missing}
    <table><thead><tr><th>Criterion</th><th>Selected</th><th>Score</th><th>Weight</th><th>Weighted</th></tr></thead>
      <tbody>${rows}</tbody></table>`;
}

async function loadSatelliteView(address) {
  const target = $('#satellite-view');
  if (!target) return;
  try {
    const response = await fetch('/api/geocode', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({address}),
    });
    const result = await response.json();
    if (result.error) {
      target.innerHTML = `<p class="err">${escapeHtml(result.error)}</p>`;
      return;
    }
    if (!result.found) {
      target.innerHTML = '<p class="empty">Could not place this address on a map — ' +
        'free-zone and generic addresses often don’t geocode cleanly.</p>';
      return;
    }
    target.innerHTML = `
      <div class="satellite-frame">
        <img src="${escapeHtml(result.satellite_url)}" alt="Satellite view of ${escapeHtml(address)}"
             loading="lazy">
        <span class="satellite-pin"></span>
      </div>
      <p class="note">${escapeHtml(result.display_name)} ·
        <a href="${escapeHtml(result.osm_url)}" target="_blank" rel="noopener">Open in OpenStreetMap</a> ·
        satellite imagery: Esri, geocoding: OpenStreetMap — free, no API key.</p>`;
  } catch (error) {
    target.innerHTML = `<p class="err">${escapeHtml(error.message)}</p>`;
  }
}

// "Autonomous Compliance Agent" demo panel — every field below comes from
// report.aca (report.py: aca_briefing()), itself built deterministically from
// this entity's own already-screened data. No model call, no live action:
// the draft SAR/STR is explicitly unfiled, and nothing is ever frozen or
// blocked from here. Steps reveal in sequence purely for presentation.
const CIRCLED = '①②③④⑤⑥⑦⑧⑨⑩';

function sourceLink(url, label) {
  if (!/^https?:\/\//i.test(url || '')) return '';
  return `<a href="${escapeHtml(url)}" target="_blank" rel="noopener">${escapeHtml(label || url)}</a>`;
}

function reviewState(review) {
  if (!review) return '<span class="review-state pending">Pending your review</span>';
  const who = review.reviewer || 'unnamed reviewer';
  return `<span class="review-state ${escapeHtml(review.decision)}">${review.decision === 'confirmed' ? 'Confirmed' : 'Dismissed'}
    by ${escapeHtml(who)}, ${escapeHtml(formatDubai(review.decided_at))}</span>`;
}

function researchSteps(research) {
  const resolution = research.subject_resolution || {};
  const namesakes = resolution.namesakes_excluded || [];
  const identity = `<p><b>${escapeHtml(resolution.matched_identity || 'No confident match')}</b>
      · confidence ${escapeHtml(String(resolution.confidence))}</p>
    ${research.summary ? `<p>${escapeHtml(research.summary)}</p>` : ''}
    ${namesakes.length ? `<p>Namesakes ruled out:</p><ul>${namesakes.map((n) =>
      `<li>${escapeHtml(n.name)}: ${escapeHtml(n.reason)}</li>`).join('')}</ul>` : ''}`;

  const items = research.items || [];
  const evidence = `<label class="research-reviewer">Reviewer
      <input id="research-reviewer" type="text" value="${escapeHtml(reviewerName())}" placeholder="Your name"></label>
    ${items.length ? `<ul class="research-items">${items.map((item) => `
      <li class="research-item ${escapeHtml((item.review || {}).decision || 'pending')}">
        <div><b>${escapeHtml(item.title)}</b>
          ${item.severity ? `<span class="sev ${escapeHtml(item.severity)}">${escapeHtml(item.severity)} if confirmed</span>` : ''}</div>
        <div>${escapeHtml(item.detail || '')} ${sourceLink(item.url, 'source')}</div>
        <div class="research-actions">${reviewState(item.review)}
          <button class="ghost small" type="button" data-review="confirmed" data-key="${escapeHtml(item.key)}">Confirm</button>
          <button class="ghost small" type="button" data-review="dismissed" data-key="${escapeHtml(item.key)}">Dismiss</button>
        </div>
      </li>`).join('')}</ul>` : '<p class="empty">No sanctions, PEP or adverse-media findings were reported.</p>'}
    <p class="note">Only findings you confirm change the score and appear in documents.
      ${research.entity_count} entities and ${research.relationship_count} relationships from the research
      are already merged into the graph, each with its source.</p>
    <details><summary>${(research.sources || []).length} sources opened,
      ${(research.research_log || []).length} queries run</summary>
      <ul>${(research.sources || []).map((s) => `<li>${sourceLink(s.url, s.title || s.url)}
        <span class="empty">${escapeHtml(s.accessed_at || '')}</span></li>`).join('')}</ul>
      <p class="note">Queries: ${escapeHtml((research.research_log || []).map((q) =>
        typeof q === 'string' ? q : q.query).join(' · '))}</p>
      ${(research.limitations || []).length ? `<p class="note">Limitations: ${escapeHtml(research.limitations.join('; '))}</p>` : ''}
    </details>`;

  const timeline = (research.adverse_timeline || []).length
    ? `<ol class="research-timeline">${research.adverse_timeline.map((item) => `
        <li class="${escapeHtml((item.review || {}).decision || 'pending')}"><b>${escapeHtml(item.date || 'undated')}</b>
          ${escapeHtml(item.title)} ${sourceLink(item.url, 'source')} · ${reviewState(item.review)}</li>`).join('')}</ol>`
    : '<p class="empty">No adverse media reported.</p>';

  return [
    {label: 'Claude research: identity reasoning', body: identity},
    {label: 'Claude research: evidence to review', body: evidence},
    {label: 'Adverse-media timeline', body: timeline},
  ];
}

function acaHtml(report) {
  const aca = report.aca;
  const steps = [
    {label: 'Entity resolution', body: escapeHtml(aca.entity_resolution)},
    {label: 'Contextual risk reasoning', body: escapeHtml(report.subject.band_reason || '')},
  ];
  if (aca.research) steps.push(...researchSteps(aca.research));
  steps.push(
    {label: 'Evidence reviewed', body: `<ul>${aca.risk_factors.map((f) => `<li>${escapeHtml(f)}</li>`).join('')}</ul>`},
  );
  if (aca.draft_sar) {
    steps.push({
      label: 'Draft SAR / STR narrative (unfiled draft, needs human approval)',
      body: `<div class="aca-sar">${escapeHtml(aca.draft_sar).replace(/\n/g, '<br>')}</div>`,
    });
  }
  steps.push({
    label: `Recommended action — rating: ${escapeHtml(aca.overall_rating)}`,
    body: `<ul>${aca.recommended_actions.map((a) => `<li>${escapeHtml(a)}</li>`).join('')}</ul>`,
  });
  steps.push({
    label: 'Audit trail (explainable, for regulator review)',
    body: `<ol>${aca.audit_trail.map((e) => `<li><b>${escapeHtml(e.step)}:</b> ${escapeHtml(e.detail)}</li>`).join('')}</ol>`,
  });
  steps.forEach((step, i) => { step.label = `${CIRCLED[i] || `${i + 1}.`} ${step.label}`; });
  return `<div class="aca-panel" id="aca-panel">
    <div class="aca-head">
      <span class="aca-badge">ACA</span>
      <div>
        <h3>Autonomous Compliance Agent — draft analysis</h3>
        <p class="meta">Illustrative automated workflow. Every step below is computed from
          this entity's own screening result — nothing here is generated by a model, and no
          filing, freeze or block has actually been executed.</p>
      </div>
    </div>
    <div class="aca-steps">
      ${steps.map((s, i) => `<div class="aca-step" style="transition-delay:${i * 220}ms">
        <div class="aca-step-label">${s.label}</div>
        <div class="aca-step-body">${s.body}</div>
      </div>`).join('')}
    </div>
  </div>`;
}

function revealACASteps() {
  const panel = $('#aca-panel');
  if (!panel) return;
  requestAnimationFrame(() => {
    $$('#aca-panel .aca-step').forEach((el) => el.classList.add('show'));
  });
}

function renderReport(report) {
  const s = report.subject;
  const facts = [
    ['Type', (s.type || '').replace(/^\w/, (c) => c.toUpperCase())],
    ['Nationality / country', s.country_label],
    ['Date of birth', s.birth_date],
    ['Jurisdiction', s.jurisdiction_label],
    ['Registration number', s.reg_number],
    ['Status', s.status],
    ['Risk flags', (s.flags || []).join(', ')],
    ['Risk score', `${s.risk_score} / 100`],
    ['Sources', (s.sources || []).join(', ')],
  ].filter(([, value]) => value);

  const media = report.media;

  $('#report').innerHTML = `
    <h2>${escapeHtml(s.name)}</h2>
    <p class="meta">Beneficial ownership &amp; risk report · generated ${escapeHtml(report.generated_at)}
      ${report.demo_mode ? ' · <b>sample data, not a real record</b>' : ''}</p>
    <span class="band-chip ${s.risk_band}">${BAND_LABEL[s.risk_band] || s.risk_band}</span>
    ${(s.notes || []).length ? `<div class="notes">${s.notes.map((n) =>
      `<p class="${/weak match/i.test(n) ? 'warn' : 'note'}">${escapeHtml(n)}</p>`).join('')}</div>` : ''}
    <div class="action-groups">
      <div class="action-group">
        <button class="primary" id="download-pdf" type="button">Download PDF</button>
        <button class="primary" id="download-all" type="button">Download All (.zip)</button>
        <input id="analyst-comments" type="text" placeholder="Analyst comments (optional)"
          class="reason-input" title="Included in the PDF's Risk Assessment section">
      </div>
      <div class="action-group">
        <span class="action-label">Documents</span>
        <button class="ghost small" id="download-edd" type="button">EDD checklist</button>
        <button class="ghost small" id="download-mou" type="button">MOU draft</button>
        <input id="goaml-reason" type="text" list="goaml-reason-list"
          placeholder="Reason for reporting (optional)" class="reason-input">
        <datalist id="goaml-reason-list"></datalist>
        <button class="ghost small" id="download-goaml" type="button">goAML export</button>
      </div>
      <div class="action-group">
        <span class="action-label">Workspace</span>
        <button class="ghost small" id="save-case" type="button">Save as case</button>
        <button class="ghost small" id="add-watch-btn" type="button">Add to watchlist</button>
      </div>
      <button class="link-back" id="back-to-table" type="button">← Back to table</button>
    </div>
    <p>${escapeHtml(s.band_reason)}</p>

    <h3>Identifying details</h3>
    <dl class="facts">${facts.map(([k, v]) =>
      `<dt>${escapeHtml(k)}</dt><dd>${escapeHtml(String(v))}</dd>`).join('')}</dl>
    ${(s.source_urls || []).length ? `<dl class="facts">${s.source_urls.map((u) =>
      `<dt>Source</dt><dd><a href="${escapeHtml(u)}" target="_blank" rel="noopener">${escapeHtml(u)}</a></dd>`
    ).join('')}</dl>` : ''}

    ${s.type === 'address' ? `<h3>Location</h3>
      <div id="satellite-view"><p class="empty">Looking up location…</p></div>` : ''}

    ${dossierHtml(report)}

    <h3>Assessment</h3>
    ${(report.narrative || []).map((p) => `<p>${escapeHtml(p)}</p>`).join('')}

    ${(report.findings || []).length ? `<h3>Findings</h3>${report.findings.map((f) => `
      <div class="finding ${findingClass(f)}">
        <div class="t"><span class="sev ${findingClass(f)}">${escapeHtml(findingBadgeText(f))}</span>${escapeHtml(f.title)}</div>
        <div class="d">${escapeHtml(f.detail)}</div>
      </div>`).join('')}` : ''}

    <h3>Current affiliations</h3>
    ${affiliationTable(report.affiliations.current, 'No current controlling roles in this network.')}
    <h3>Previous affiliations</h3>
    ${affiliationTable(report.affiliations.previous, 'None recorded as ended.')}
    <p class="note">${escapeHtml(report.end_date_note)}</p>

    ${(report.controllers || []).length ? `<h3>Controlled by</h3>
      ${report.controllers.map((c) => `<p>
        <button class="namebtn" data-node="${escapeHtml(c.id)}">${escapeHtml(c.name)}</button>
        — ${escapeHtml(c.role)}${c.share ? ` (${escapeHtml(c.share)})` : ''}</p>`).join('')}` : ''}

    ${(report.ownership_paths || []).length ? `<h3>Ownership route</h3>
      ${report.ownership_paths.map((p) =>
        `<p>${escapeHtml((p.path || []).join(' → '))}</p>`).join('')}` : ''}

    ${media && media.manual_search ? adverseMediaPanel(s.name, media) : ''}

    ${report.aca ? acaHtml(report) : ''}

    <p class="disclaimer">${escapeHtml(report.disclaimer)}</p>`;
  if (report.aca) revealACASteps();

  $('#download-pdf').addEventListener('click', downloadPdf);
  $('#download-all').addEventListener('click', (event) => downloadDocument(
    event.currentTarget, '/api/download_all.zip', subjectFilename('Investigation_Package', 'zip'),
    {analyst_comments: $('#analyst-comments').value.trim()}, 'Building package…'));
  $('#back-to-table').addEventListener('click', () => showTab('table'));
  $('#download-edd').addEventListener('click', (event) => downloadDocument(
    event.currentTarget, '/api/edd.pdf', subjectFilename('EDD', 'pdf'), {}, 'Building…'));
  $('#download-mou').addEventListener('click', (event) => {
    const role = confirm('OK = pre-fill as Purchaser. Cancel = pre-fill as Seller.')
      ? 'purchaser' : 'seller';
    downloadDocument(event.currentTarget, '/api/mou.pdf', subjectFilename('MOU', 'pdf'), {role}, 'Building…');
  });
  loadReasonOptions();
  $('#download-goaml').addEventListener('click', (event) => {
    const raw = $('#goaml-reason').value.trim();
    const code = raw.split(' — ')[0].trim();
    const reportType = confirm('OK = Suspicious Transaction Report (STR). Cancel = Suspicious Activity Report (SAR).')
      ? 'STR' : 'SAR';
    downloadDocument(event.currentTarget, '/api/goaml.xml', subjectFilename('goAML', 'xml'), {
      reason: raw, reason_code: code, report_type: reportType,
    }, 'Building…');
  });
  $('#save-case').addEventListener('click', async (event) => {
    const name = prompt('Name this case:', s.name);
    if (!name) return;
    const button = event.currentTarget;
    button.disabled = true;
    try {
      const response = await fetch('/api/cases', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({payload: state.payload, node_id: s.id, name}),
      });
      if (!response.ok) throw new Error('Could not save the case.');
      button.textContent = 'Saved';
      setTimeout(() => { button.textContent = 'Save as case'; button.disabled = false; }, 1500);
    } catch (error) {
      alert(error.message);
      button.disabled = false;
    }
  });
  $('#add-watch-btn').addEventListener('click', async (event) => {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      const response = await fetch('/api/watchlist', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({name: s.name, entity_type: s.type}),
      });
      if (!response.ok) throw new Error('Could not add to the watchlist.');
      button.textContent = 'Added';
      setTimeout(() => { button.textContent = 'Add to watchlist'; button.disabled = false; }, 1500);
    } catch (error) {
      alert(error.message);
      button.disabled = false;
    }
  });
  $$('#report .namebtn').forEach((button) => {
    button.addEventListener('click', () => openReport(button.dataset.node));
  });
  if (s.type === 'address') loadSatelliteView(s.name);
  const saveReviewButton = $('#am-save-review');
  if (saveReviewButton) {
    saveReviewButton.addEventListener('click', () => saveAdverseMediaReview(s.name, report.media));
  }
  const deepButton = $('#am-deep-research');
  if (deepButton) {
    deepButton.addEventListener('click', async () => {
      deepButton.disabled = true;
      try {
        await startResearch({
          name: s.name, entity_type: ['person', 'company'].includes(s.type) ? s.type : 'any',
          nationality: s.type === 'person' ? s.country : '', reg_number: s.reg_number || '',
          birth_date: s.birth_date || '', country: s.country || '',
        });
        deepButton.textContent = 'Queued for Claude';
      } catch (error) {
        alert(error.message);
        deepButton.disabled = false;
      }
    });
  }
  const research = (report.aca || {}).research;
  $$('#report [data-review]').forEach((button) => {
    button.addEventListener('click', () => reviewResearchItem(research.job_id, button.dataset.key, button.dataset.review));
  });
}

async function saveAdverseMediaReview(name, media) {
  const button = $('#am-save-review');
  const classification = $('#am-classification').value;
  button.disabled = true;
  button.textContent = 'Saving…';
  try {
    const response = await fetch('/api/adverse_media/review', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        name,
        query: media.manual_search ? media.manual_search.query : '',
        classifications: [classification],
        screened_by: $('#am-screened-by').value.trim(),
        case_ref: $('#am-case-ref').value.trim(),
        rationale: $('#am-rationale').value.trim(),
      }),
    });
    if (!response.ok) throw new Error('Could not save the decision.');
    const saved = await response.json();
    media.overall_decision = saved.overall_decision;
    button.textContent = 'Saved';
    setTimeout(() => { button.textContent = 'Save decision'; button.disabled = false; }, 1500);
  } catch (error) {
    alert(error.message);
    button.textContent = 'Save decision';
    button.disabled = false;
  }
}

function dossierHtml(report) {
  const d = report.dossier;
  if (!d) {
    return report.dossier_error
      ? `<h3>Source detail</h3><p class="empty">${escapeHtml(report.dossier_error)}</p>`
      : '';
  }
  const lists = (d.datasets || []).map((x) =>
    x.url ? `<a href="${escapeHtml(x.url)}" target="_blank" rel="noopener">${escapeHtml(x.title)}</a>`
          : escapeHtml(x.title)).join(' · ');

  const merged = d.record_count > 1
    ? `<p class="note">Combined from ${d.record_count} source records
       (${(d.record_ids || []).map((i) => `<code>${escapeHtml(i)}</code>`).join(', ')}).
       Values appearing on more than one list are stated once.</p>`
    : '';

  const groups = (d.groups || []).map((g) => `
    <h3>${escapeHtml(g.title)}</h3>
    <dl class="facts">${g.rows.map((r) => `
      <dt>${escapeHtml(r.label)}</dt>
      <dd>${r.values.map((v) => escapeHtml(v)).join('<br>')}</dd>`).join('')}</dl>`).join('');

  const sanctions = (d.sanctions || []).map((s) => `
    <div class="sanction">
      <div class="t">${escapeHtml(s.program || s.authority || 'Sanction record')}</div>
      <dl class="facts">
        ${s.authority ? `<dt>Authority</dt><dd>${escapeHtml(s.authority)}</dd>` : ''}
        ${s.reason ? `<dt>Reason</dt><dd class="prose">${escapeHtml(s.reason)}</dd>` : ''}
        ${(s.provisions || []).length ? `<dt>Provisions</dt><dd>${s.provisions.map(escapeHtml).join('<br>')}</dd>` : ''}
        ${s.status ? `<dt>Status</dt><dd>${escapeHtml(s.status)}</dd>` : ''}
        ${s.listing_date ? `<dt>Listed</dt><dd>${escapeHtml(s.listing_date)}</dd>` : ''}
        ${s.start_date ? `<dt>Start date</dt><dd>${escapeHtml(s.start_date)}</dd>` : ''}
        ${s.end_date ? `<dt>End date</dt><dd>${escapeHtml(s.end_date)}</dd>` : ''}
        ${s.authority_id ? `<dt>Authority ref.</dt><dd>${escapeHtml(s.authority_id)}</dd>` : ''}
        ${s.unsc_id ? `<dt>UNSC ID</dt><dd>${escapeHtml(s.unsc_id)}</dd>` : ''}
        ${(s.datasets || []).length ? `<dt>List</dt><dd>${s.datasets.map((x) => escapeHtml(x.title)).join('<br>')}</dd>` : ''}
        ${s.source_url ? `<dt>Source</dt><dd><a href="${escapeHtml(s.source_url)}" target="_blank" rel="noopener">${escapeHtml(s.source_url)}</a></dd>` : ''}
      </dl>
    </div>`).join('');

  const relationships = (d.relationships || []).map((r) => `
    <tr><td>${escapeHtml(r.kind)}</td><td>${escapeHtml(r.role || '—')}</td>
    <td>${escapeHtml(r.name)}</td>
    <td>${escapeHtml([r.start_date, r.end_date].filter(Boolean).join(' – ') || '—')}</td></tr>`).join('');

  return `
    <h3>Source detail</h3>
    <p><b>Listed on:</b> ${lists || '<span class="empty">no dataset recorded</span>'}</p>
    ${merged}
    ${d.last_change ? `<p class="note">Source last changed ${escapeHtml(d.last_change)}
      · first seen ${escapeHtml(d.first_seen || 'unknown')}
      ${d.url ? `· <a href="${escapeHtml(d.url)}" target="_blank" rel="noopener">view on OpenSanctions</a>` : ''}</p>` : ''}
    ${groups}
    ${sanctions ? `<h3>Sanction records</h3>${sanctions}` : ''}
    ${relationships ? `<h3>Recorded relationships</h3>
      <table><thead><tr><th>Type</th><th>Role</th><th>Party</th><th>Period</th></tr></thead>
      <tbody>${relationships}</tbody></table>` : ''}`;
}

function adverseMediaPanel(name, media) {
  const manual = media.manual_search;
  const review = media.review || {};
  const current = review.classification || 'unreviewed';
  return `<h3>Adverse media screening</h3>
    <div class="amber">
      <p>Structured keyword search — ${manual.keyword_count} AML/CFT terms
        (money laundering, terrorist financing, proliferation financing, corruption,
        legal/regulatory proceedings) joined with the subject's name into one
        reproducible query. No AI or third-party service is called — you run the
        search yourself and record what you find.</p>
      <p>
        <a href="${escapeHtml(manual.url)}" target="_blank" rel="noopener">Open manual search →</a>
        &nbsp;·&nbsp;
        <a href="${escapeHtml(manual.general_url)}" target="_blank" rel="noopener">Know more about ${escapeHtml(name)} →</a>
        &nbsp;·&nbsp;
        <button class="ghost small" id="am-deep-research" type="button"
          title="Queue a cited web research job for the Claude session on your laptop">Deep research by Claude</button>
      </p>

      <label for="am-classification">Your classification</label>
      <select id="am-classification">
        ${Object.entries(CLASSIFICATION_LABEL).map(([value, label]) =>
          `<option value="${value}" ${current === value ? 'selected' : ''}>${escapeHtml(label)}</option>`
        ).join('')}
      </select>
      <label>Screened by <input id="am-screened-by" type="text" value="${escapeHtml(review.screened_by || '')}" placeholder="Name or employee ID"></label>
      <label>Case / reference no. <input id="am-case-ref" type="text" value="${escapeHtml(review.case_ref || '')}" placeholder="Internal reference"></label>
      <label>Rationale <input id="am-rationale" type="text" value="${escapeHtml(review.rationale || '')}" placeholder="Compliance notes"></label>
      <button class="ghost small" id="am-save-review" type="button">Save decision</button>
      ${review.reviewed_at ? `<p class="empty">Last saved ${escapeHtml(formatDubai(review.reviewed_at))}</p>` : ''}
    </div>`;
}

async function downloadPdf() {
  const button = $('#download-pdf');
  button.disabled = true;
  button.textContent = 'Building PDF…';
  try {
    const response = await fetch('/api/report.pdf', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        payload: state.payload,
        node_id: state.report.subject.id,
        ...(state.riskRatingInputs || {}),
        include_risk_rating: !!state.riskRatingInputs,
        analyst_comments: $('#analyst-comments').value.trim(),
      }),
    });
    if (!response.ok) throw new Error('The server could not build the PDF.');
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `SanctionsPlus_${(state.report.subject.name || 'report').replace(/[^A-Za-z0-9]+/g, '_')}.pdf`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 4000);
  } catch (error) {
    alert(error.message);
  } finally {
    button.disabled = false;
    button.textContent = 'Download PDF';
  }
}

async function downloadDocument(button, url, filename, extraBody, busyText) {
  const original = button.textContent;
  button.disabled = true;
  button.textContent = busyText;
  try {
    const response = await fetch(url, {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({payload: state.payload, node_id: state.report.subject.id, ...extraBody}),
    });
    if (!response.ok) {
      const problem = await response.json().catch(() => ({}));
      throw new Error(problem.error || 'The server could not build that file.');
    }
    const blob = await response.blob();
    const objectUrl = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = objectUrl;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(objectUrl), 4000);
  } catch (error) {
    alert(error.message);
  } finally {
    button.disabled = false;
    button.textContent = original;
  }
}

async function generateMatchReport(button, name, match) {
  const reportType = confirm(
    'OK = Confirmed Name Match Report (CNMR) — this is the same entity.\n'
    + 'Cancel = Partial Name Match Report (PNMR) — similar but not confirmed.'
  ) ? 'CNMR' : 'PNMR';
  const original = button.textContent;
  button.disabled = true;
  button.textContent = 'Building…';
  try {
    const response = await fetch('/api/goaml_match.xml', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({name, match, report_type: reportType}),
    });
    if (!response.ok) {
      const problem = await response.json().catch(() => ({}));
      throw new Error(problem.error || 'The server could not build that file.');
    }
    const blob = await response.blob();
    const objectUrl = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = objectUrl;
    link.download = `SanctionsPlus_${reportType}_${name.replace(/[^A-Za-z0-9]+/g, '_')}.xml`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(objectUrl), 4000);
  } catch (error) {
    alert(error.message);
  } finally {
    button.disabled = false;
    button.textContent = original;
  }
}

let reasonOptionsLoaded = false;
async function loadReasonOptions() {
  const list = $('#goaml-reason-list');
  if (!list) return;
  if (reasonOptionsLoaded) return;
  try {
    const response = await fetch('/api/reasons');
    const data = await response.json();
    list.innerHTML = (data.reasons || [])
      .map((r) => `<option value="${escapeHtml(r.code)} — ${escapeHtml(r.description)}">`).join('');
    reasonOptionsLoaded = true;
  } catch {
    // Optional convenience — goAML export still works without it.
  }
}

function subjectFilename(suffix, ext) {
  const name = (state.report.subject.name || 'entity').replace(/[^A-Za-z0-9]+/g, '_');
  return `SanctionsPlus_${suffix}_${name}.${ext}`;
}

/* ------------------------------------------------------------------ *
 * Sidebar: findings + UBOs
 * ------------------------------------------------------------------ */
function renderSidebar(payload) {
  const parts = [];
  parts.push(`<div class="section"><h4>Red flags</h4>` + (
    (payload.findings || []).length
      ? payload.findings.map((f, i) => `<div class="finding ${findingClass(f)}" data-finding="${i}">
          <div class="t"><span class="sev ${findingClass(f)}">${escapeHtml(findingBadgeText(f))}</span>${escapeHtml(f.title)}</div>
          <div class="d">${escapeHtml(f.detail)}</div></div>`).join('')
      : '<p class="empty">Nothing flagged in this subgraph.</p>') + '</div>');

  parts.push(`<div class="section"><h4>Candidate UBOs</h4>` + (
    (payload.ubos || []).length
      ? payload.ubos.map((u) => `<div class="ubo" data-node="${escapeHtml(u.id)}">
          <div class="n">${escapeHtml(u.name || '')}
            ${(u.risk_flags || []).map((f) => `<span class="tag-flag ${f}">${escapeHtml(flagLabel(f))}</span>`).join('')}</div>
          <div class="p">${u.tiers} tier${u.tiers === 1 ? '' : 's'} up ·
            ${escapeHtml((u.path || []).join(' → '))}</div></div>`).join('')
      : '<p class="empty">No natural person reachable through ownership edges. That absence is itself worth noting.</p>')
    + '</div>');

  $('#right').innerHTML = parts.join('');
  $$('#right [data-finding]').forEach((el) => {
    el.addEventListener('click', () => {
      const finding = payload.findings[+el.dataset.finding];
      highlight = new Set(finding.nodes || []);
      showTab('graph');
      draw();
    });
  });
  $$('#right [data-node]').forEach((el) => {
    el.addEventListener('click', () => openReport(el.dataset.node));
  });
}

/* ------------------------------------------------------------------ *
 * Force-directed graph
 * ------------------------------------------------------------------ */
const GOLDEN_ANGLE = 2.399963;

function assignParallelOffsets() {
  // Two entities are sometimes linked more than once (e.g. both an ownership
  // and a directorship record) — without an offset those edges would be drawn
  // exactly on top of each other and look like one.
  const groups = {};
  sim.edges.forEach((e) => {
    const key = [e.source, e.target].sort().join('|');
    (groups[key] = groups[key] || []).push(e);
  });
  Object.values(groups).forEach((group) => {
    group.forEach((e, i) => {
      e.curve = group.length > 1 ? (i - (group.length - 1) / 2) * 20 : 0;
    });
  });
}

function layout(payload) {
  const degree = {};
  payload.edges.forEach((e) => {
    degree[e.source] = (degree[e.source] || 0) + 1;
    degree[e.target] = (degree[e.target] || 0) + 1;
  });
  const width = canvas.clientWidth || 800, height = canvas.clientHeight || 600;
  // A golden-angle spiral spaces the starting positions evenly, so the
  // simulation settles into a clean layout in fewer steps than a naive
  // cos(i)/sin(i) spiral, which bunches nodes unevenly.
  sim.nodes = payload.nodes.map((n, i) => {
    const angle = i * GOLDEN_ANGLE, radius = 16 * Math.sqrt(i);
    return {
      ...n,
      x: width / 2 + Math.cos(angle) * radius,
      y: height / 2 + Math.sin(angle) * radius,
      vx: 0, vy: 0,
      r: 6 + Math.min(12, Math.sqrt(degree[n.id] || 1) * 3.2) + (n.is_root ? 3 : 0),
    };
  });
  const index = Object.fromEntries(sim.nodes.map((n) => [n.id, n]));
  sim.edges = payload.edges
    .map((e) => ({...e, s: index[e.source], t: index[e.target]}))
    .filter((e) => e.s && e.t);
  assignParallelOffsets();
  view = {x: 0, y: 0, k: 1};
  tick(260, fitView);
}

function fitView() {
  if (!sim.nodes.length) return;
  const pad = 64;
  const width = canvas.clientWidth, height = canvas.clientHeight;
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  sim.nodes.forEach((n) => {
    minX = Math.min(minX, n.x - n.r);
    minY = Math.min(minY, n.y - n.r);
    maxX = Math.max(maxX, n.x + n.r);
    maxY = Math.max(maxY, n.y + n.r);
  });
  const spanX = Math.max(1, maxX - minX), spanY = Math.max(1, maxY - minY);
  const k = Math.max(0.2, Math.min(2.2,
    Math.min((width - pad * 2) / spanX, (height - pad * 2) / spanY)));
  const cx = (minX + maxX) / 2, cy = (minY + maxY) / 2;
  view = {k, x: width / 2 - cx * k, y: height / 2 - cy * k};
  draw();
}

function zoomBy(factor) {
  const width = canvas.clientWidth, height = canvas.clientHeight;
  const cx = width / 2, cy = height / 2;
  view.x = cx - (cx - view.x) * factor;
  view.y = cy - (cy - view.y) * factor;
  view.k = Math.max(0.15, Math.min(4, view.k * factor));
  draw();
}
$('#zoom-in').addEventListener('click', () => zoomBy(1.25));
$('#zoom-out').addEventListener('click', () => zoomBy(0.8));
$('#zoom-fit').addEventListener('click', fitView);

function tick(steps, onDone) {
  cancelAnimationFrame(raf);
  let remaining = steps;
  const step = () => {
    for (let pass = 0; pass < 2; pass++) physics();
    draw();
    if (--remaining > 0) raf = requestAnimationFrame(step);
    else if (onDone) onDone();
  };
  step();
}

function physics() {
  const width = canvas.clientWidth, height = canvas.clientHeight;
  const nodes = sim.nodes;
  for (let i = 0; i < nodes.length; i++) {
    const a = nodes[i];
    for (let j = i + 1; j < nodes.length; j++) {
      const b = nodes[j];
      const dx = b.x - a.x, dy = b.y - a.y;
      const dist2 = dx * dx + dy * dy || 0.01;
      if (dist2 > 115600) continue;
      const dist = Math.sqrt(dist2), force = 3000 / dist2;
      const fx = (dx / dist) * force, fy = (dy / dist) * force;
      a.vx -= fx; a.vy -= fy; b.vx += fx; b.vy += fy;
      // A harder push once two nodes actually overlap, so labels never end
      // up stacked directly on top of each other.
      const minSep = a.r + b.r + 26;
      if (dist < minSep) {
        const push = (minSep - dist) * 0.05;
        const ux = dx / dist, uy = dy / dist;
        a.vx -= ux * push; a.vy -= uy * push;
        b.vx += ux * push; b.vy += uy * push;
      }
    }
  }
  sim.edges.forEach((e) => {
    const dx = e.t.x - e.s.x, dy = e.t.y - e.s.y;
    const dist = Math.hypot(dx, dy) || 0.01;
    const force = (dist - 130) * 0.012;
    const fx = (dx / dist) * force, fy = (dy / dist) * force;
    e.s.vx += fx; e.s.vy += fy; e.t.vx -= fx; e.t.vy -= fy;
  });
  sim.nodes.forEach((n) => {
    n.vx += (width / 2 - n.x) * 0.0016;
    n.vy += (height / 2 - n.y) * 0.0016;
    if (n === dragNode) { n.vx = n.vy = 0; return; }
    n.vx *= 0.85; n.vy *= 0.85;
    n.x += Math.max(-12, Math.min(12, n.vx));
    n.y += Math.max(-12, Math.min(12, n.vy));
  });
}

function resize() {
  const ratio = window.devicePixelRatio || 1;
  canvas.width = canvas.clientWidth * ratio;
  canvas.height = canvas.clientHeight * ratio;
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  draw();
}
window.addEventListener('resize', resize);

function draw() {
  const width = canvas.clientWidth, height = canvas.clientHeight;
  const ratio = window.devicePixelRatio || 1;
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  ctx.clearRect(0, 0, width, height);
  ctx.save();
  ctx.translate(view.x, view.y);
  ctx.scale(view.k, view.k);

  const dim = highlight.size > 0;
  sim.edges.forEach((e) => {
    const lit = !dim || (highlight.has(e.source) && highlight.has(e.target));
    ctx.globalAlpha = lit ? 1 : 0.12;
    ctx.strokeStyle = e.asserted ? css('--edge') : css('--link');
    ctx.lineWidth = e.asserted ? (e.share_pct ? 1.2 + e.share_pct / 60 : 1.3) : 1.4;
    ctx.setLineDash(e.asserted ? [] : [5, 4]);
    ctx.beginPath();
    ctx.moveTo(e.s.x, e.s.y);
    let controlX = e.s.x, controlY = e.s.y;
    if (e.curve) {
      const mx = (e.s.x + e.t.x) / 2, my = (e.s.y + e.t.y) / 2;
      const dx = e.t.x - e.s.x, dy = e.t.y - e.s.y;
      const len = Math.hypot(dx, dy) || 1;
      controlX = mx + (-dy / len) * e.curve;
      controlY = my + (dx / len) * e.curve;
      ctx.quadraticCurveTo(controlX, controlY, e.t.x, e.t.y);
    } else {
      ctx.lineTo(e.t.x, e.t.y);
    }
    ctx.stroke();
    if (e.asserted) arrow(controlX, controlY, e.t);
    ctx.setLineDash([]);
  });

  // Labels sit above nodes in their own pass, so a big node's text is never
  // painted over by a later, smaller node drawn on top of it.
  const labels = [];
  sim.nodes.forEach((n) => {
    const lit = !dim || highlight.has(n.id);
    ctx.globalAlpha = lit ? 1 : 0.16;
    ctx.beginPath();
    if (n.type === 'company') {
      ctx.rect(n.x - n.r, n.y - n.r, n.r * 2, n.r * 2);
    } else if (n.type === 'address') {
      ctx.moveTo(n.x, n.y - n.r); ctx.lineTo(n.x + n.r, n.y);
      ctx.lineTo(n.x, n.y + n.r); ctx.lineTo(n.x - n.r, n.y); ctx.closePath();
    } else {
      ctx.arc(n.x, n.y, n.r, 0, Math.PI * 2);
    }
    ctx.fillStyle = css('--' + (n.risk_band || 'green'));
    ctx.fill();
    if (n.id === selected || n.is_root) {
      ctx.strokeStyle = css('--ink');
      ctx.lineWidth = n.id === selected ? 2.5 : 1.5;
      ctx.stroke();
    }
    if (n.r > 9 || lit || view.k > 1.4) labels.push(n);
  });

  ctx.globalAlpha = 1;
  ctx.font = '12px ' + css('--sans');
  ctx.textAlign = 'center';
  labels.forEach((n) => {
    const label = (n.name || '').length > 26 ? n.name.slice(0, 24) + '…' : (n.name || '');
    const y = n.y + n.r + 13;
    // A halo in the page background colour keeps labels legible over edges
    // and other nodes, instead of plain text that disappears into clutter.
    ctx.lineWidth = 3;
    ctx.strokeStyle = css('--bg');
    ctx.strokeText(label, n.x, y);
    ctx.fillStyle = css('--ink');
    ctx.fillText(label, n.x, y);
  });
  ctx.restore();
}

function arrow(fromX, fromY, to) {
  const angle = Math.atan2(to.y - fromY, to.x - fromX);
  const tipX = to.x - Math.cos(angle) * (to.r + 3);
  const tipY = to.y - Math.sin(angle) * (to.r + 3);
  ctx.beginPath();
  ctx.moveTo(tipX, tipY);
  ctx.lineTo(tipX - Math.cos(angle - 0.4) * 7, tipY - Math.sin(angle - 0.4) * 7);
  ctx.lineTo(tipX - Math.cos(angle + 0.4) * 7, tipY - Math.sin(angle + 0.4) * 7);
  ctx.closePath();
  ctx.fillStyle = ctx.strokeStyle;
  ctx.fill();
}

function toWorld(event) {
  const rect = canvas.getBoundingClientRect();
  return {
    x: (event.clientX - rect.left - view.x) / view.k,
    y: (event.clientY - rect.top - view.y) / view.k,
  };
}
const nodeAt = (point) =>
  sim.nodes.find((n) => Math.hypot(n.x - point.x, n.y - point.y) <= n.r + 4);

canvas.addEventListener('mousedown', (event) => {
  const node = nodeAt(toWorld(event));
  if (node) dragNode = node;
  else panning = {x: event.clientX - view.x, y: event.clientY - view.y};
  canvas.classList.add('dragging');
  canvas.style.cursor = '';  // let the .dragging class's grabbing cursor take over
});
const tooltip = $('#graph-tooltip');
function showTooltip(node, event) {
  if (!node) { tooltip.hidden = true; return; }
  const wrapRect = canvas.parentElement.getBoundingClientRect();
  tooltip.hidden = false;
  tooltip.style.left = `${event.clientX - wrapRect.left}px`;
  tooltip.style.top = `${event.clientY - wrapRect.top - 12}px`;
  tooltip.innerHTML = `<b>${escapeHtml(node.name || '')}</b>${escapeHtml(BAND_LABEL[node.risk_band] || '')}`;
}
canvas.addEventListener('mousemove', (event) => {
  const point = toWorld(event);
  if (dragNode) { dragNode.x = point.x; dragNode.y = point.y; tick(30); showTooltip(null); return; }
  if (panning) { view.x = event.clientX - panning.x; view.y = event.clientY - panning.y; draw(); return; }
  const node = nodeAt(point);
  canvas.style.cursor = node ? 'pointer' : 'grab';
  showTooltip(node, event);
});
canvas.addEventListener('mouseleave', () => showTooltip(null));
window.addEventListener('mouseup', () => {
  if (dragNode) tick(60);
  dragNode = null;
  panning = null;
  canvas.classList.remove('dragging');
});
canvas.addEventListener('click', (event) => {
  const node = nodeAt(toWorld(event));
  if (node) openReport(node.id);
  else { highlight = new Set(); selected = null; draw(); }
});
canvas.addEventListener('wheel', (event) => {
  event.preventDefault();
  const factor = event.deltaY < 0 ? 1.12 : 0.89;
  const rect = canvas.getBoundingClientRect();
  const mx = event.clientX - rect.left, my = event.clientY - rect.top;
  view.x = mx - (mx - view.x) * factor;
  view.y = my - (my - view.y) * factor;
  view.k = Math.max(0.25, Math.min(3.5, view.k * factor));
  draw();
}, {passive: false});

/* ------------------------------------------------------------------ *
 * Workspace: cases, watchlist, batch screening, activity log
 * ------------------------------------------------------------------ */
// Every timestamp this platform displays reads in UAE/Dubai time (UTC+4),
// regardless of the viewer's own browser timezone — a fixed IANA zone rather
// than a manual +4 offset so it also gets the "GST" abbreviation right.
const DUBAI_TZ = 'Asia/Dubai';
function formatDubai(unixSeconds) {
  return new Intl.DateTimeFormat('en-GB', {
    timeZone: DUBAI_TZ, day: '2-digit', month: 'short', year: 'numeric',
    hour: '2-digit', minute: '2-digit', hour12: false, timeZoneName: 'short',
  }).format(new Date(unixSeconds * 1000));
}

function timeAgo(unixSeconds) {
  const diff = Date.now() / 1000 - unixSeconds;
  if (diff < 60) return 'just now';
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
  return formatDubai(unixSeconds);
}

async function loadWorkspace() {
  renderCasesList();
  renderWatchlist();
  renderActivity();
}

async function renderCasesList() {
  const target = $('#cases-list');
  const response = await fetch('/api/cases');
  const {cases} = await response.json();
  if (!cases.length) { target.innerHTML = '<p class="empty">No cases saved yet.</p>'; return; }
  target.innerHTML = `<table><thead><tr><th>Name</th><th>Entity</th><th>Saved</th><th>Notes</th><th></th></tr></thead>
    <tbody>${cases.map((c) => `<tr>
      <td>${escapeHtml(c.name)}</td>
      <td>${escapeHtml(c.node_name || '')}</td>
      <td>${timeAgo(c.updated_at)}</td>
      <td><input type="text" class="case-notes" data-id="${c.id}" value="${escapeHtml(c.notes || '')}"
                 placeholder="Add a note…"></td>
      <td>
        <button class="ghost small" data-open-case="${c.id}" data-node="${escapeHtml(c.node_id)}" type="button">Open</button>
        <button class="ghost small" data-delete-case="${c.id}" type="button">Delete</button>
      </td>
    </tr>`).join('')}</tbody></table>`;

  $$('#cases-list [data-open-case]').forEach((button) => {
    button.addEventListener('click', async () => {
      const caseData = await (await fetch(`/api/cases/${button.dataset.openCase}`)).json();
      if (caseData.error) { alert(caseData.error); return; }
      state.payload = caseData.payload;
      layout(caseData.payload);
      renderTable();
      renderSidebar(caseData.payload);
      openReport(caseData.node_id);
    });
  });
  $$('#cases-list [data-delete-case]').forEach((button) => {
    button.addEventListener('click', async () => {
      if (!confirm('Delete this case?')) return;
      await fetch(`/api/cases/${button.dataset.deleteCase}`, {method: 'DELETE'});
      renderCasesList();
    });
  });
  $$('#cases-list .case-notes').forEach((input) => {
    input.addEventListener('change', () => {
      fetch(`/api/cases/${input.dataset.id}/notes`, {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({notes: input.value}),
      });
    });
  });
}

async function renderWatchlist() {
  const target = $('#watchlist-list');
  const response = await fetch('/api/watchlist');
  const {watches} = await response.json();
  if (!watches.length) { target.innerHTML = '<p class="empty">Nothing on the watchlist yet.</p>'; return; }
  target.innerHTML = `<table><thead><tr><th>Name</th><th>Last checked</th><th>Band</th><th>Flags</th><th></th></tr></thead>
    <tbody>${watches.map((w) => `<tr>
      <td>${escapeHtml(w.name)}</td>
      <td>${w.last_checked_at ? timeAgo(w.last_checked_at) : 'never'}</td>
      <td>${w.last_band ? `<span class="band-chip ${w.last_band}" style="font-size:10px;padding:3px 8px">${escapeHtml(w.last_band)}</span>` : '—'}</td>
      <td>${(w.last_flags || []).map((f) => `<span class="tag-flag ${f}">${escapeHtml(flagLabel(f))}</span>`).join('') || '—'}</td>
      <td>
        <button class="ghost small" data-check-watch="${w.id}" type="button">Check now</button>
        <button class="ghost small" data-remove-watch="${w.id}" type="button">Remove</button>
      </td>
    </tr>`).join('')}</tbody></table>`;

  $$('#watchlist-list [data-check-watch]').forEach((button) => {
    button.addEventListener('click', async () => {
      button.disabled = true; button.textContent = 'Checking…';
      const result = await (await fetch(`/api/watchlist/${button.dataset.checkWatch}/check`, {method: 'POST'})).json();
      if (result.new_flags && result.new_flags.length) {
        alert(`New flag(s) for ${result.name}: ${result.new_flags.join(', ')}`);
      }
      renderWatchlist();
    });
  });
  $$('#watchlist-list [data-remove-watch]').forEach((button) => {
    button.addEventListener('click', async () => {
      await fetch(`/api/watchlist/${button.dataset.removeWatch}`, {method: 'DELETE'});
      renderWatchlist();
    });
  });
}

async function renderActivity() {
  const target = $('#activity-list');
  const response = await fetch('/api/activity');
  const {activity} = await response.json();
  if (!activity.length) { target.innerHTML = '<p class="empty">Nothing logged yet.</p>'; return; }
  target.innerHTML = `<table><thead><tr><th>When</th><th>Action</th><th>Detail</th></tr></thead>
    <tbody>${activity.map((a) => `<tr>
      <td>${timeAgo(a.at)}</td>
      <td>${escapeHtml(a.action.replace(/_/g, ' '))}</td>
      <td>${escapeHtml(a.detail || '')}</td>
    </tr>`).join('')}</tbody></table>`;
}

$('#watch-add').addEventListener('click', async () => {
  const input = $('#watch-name');
  const name = input.value.trim();
  if (!name) return;
  await fetch('/api/watchlist', {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({name}),
  });
  input.value = '';
  renderWatchlist();
});

$('#watch-check-all').addEventListener('click', async (event) => {
  const button = event.currentTarget;
  button.disabled = true;
  button.textContent = 'Checking…';
  const {results} = await (await fetch('/api/watchlist/check_all', {method: 'POST'})).json();
  const alerts = results.filter((r) => r.new_flags && r.new_flags.length);
  button.disabled = false;
  button.textContent = 'Check all now';
  if (alerts.length) {
    alert(alerts.map((r) => `${r.name}: new flag(s) ${r.new_flags.join(', ')}`).join('\n'));
  }
  renderWatchlist();
});

/* ------------------------------------------------------------------ *
 * Claude research worker — the app queues jobs; a Claude Code session on
 * the laptop (CLAUDE.md, worker.py) researches them and posts a cited
 * result, which the server merges into the same graph and report.
 * ------------------------------------------------------------------ */
const RESEARCH_STATUS_LABEL = {
  queued: 'Queued, waiting for the Claude researcher',
  researching: 'Claude is researching',
  completed: 'Research done',
  failed: 'Research failed',
};
let researchPoll = null;

function reviewerName() {
  try { return localStorage.getItem('sanctionsplus-reviewer') || ''; } catch (e) { return ''; }
}
function saveReviewerName(name) {
  try { localStorage.setItem('sanctionsplus-reviewer', name); } catch (e) { /* ignore */ }
}

async function refreshResearcherPill() {
  try {
    const status = await (await fetch('/api/research/status')).json();
    const pill = $('#researcher-pill');
    pill.classList.toggle('online', !!status.online);
    pill.textContent = !status.enabled ? 'Claude researcher off'
      : status.online ? 'Claude researcher online' : 'Claude researcher offline';
    pill.title = `${status.queued || 0} queued, ${status.researching || 0} in progress`
      + (status.last_seen ? ` · last seen ${formatDubai(status.last_seen)}` : '');
  } catch (e) { /* the next poll will try again */ }
}

async function startResearch(fields, file) {
  const form = new FormData();
  Object.entries(fields).forEach(([key, value]) => { if (value) form.append(key, value); });
  if (file) form.append('file', file);
  const response = await fetch('/api/research', {method: 'POST', body: form});
  const job = await response.json();
  if (!response.ok) throw new Error(job.error || 'Could not queue the research job.');
  trackResearch(job.id);
  refreshResearcherPill();
  return job;
}

function showResearchStatus(job) {
  const box = $('#research-status');
  box.hidden = false;
  box.className = `research-status ${job.status}`;
  box.innerHTML = `<b>Claude research #${job.id}</b> · ${escapeHtml(job.subject.name)} (${escapeHtml(job.depth)})
    <div class="research-step">${escapeHtml(RESEARCH_STATUS_LABEL[job.status] || job.status)}${
      job.status === 'completed' ? ` · ${job.item_count || 0} finding(s) to review` : ''}</div>
    ${job.status === 'failed' ? `<div class="err-text">${escapeHtml(job.error || '')}</div>
      <button class="ghost small" id="research-retry" type="button">Retry</button>` : ''}
    ${job.status === 'completed' ? '<button class="ghost small" id="research-open" type="button">Open result</button>' : ''}`;
  const retry = $('#research-retry');
  if (retry) retry.addEventListener('click', async () => {
    await fetch(`/api/research/${job.id}/retry`, {method: 'POST'});
    trackResearch(job.id);
  });
  const open = $('#research-open');
  if (open) open.addEventListener('click', () => loadResearchPayload(job.id));
}

function trackResearch(jobId) {
  clearInterval(researchPoll);
  const tick = async () => {
    try {
      const job = await (await fetch(`/api/research/${jobId}`)).json();
      if (job.error) { clearInterval(researchPoll); return; }
      showResearchStatus(job);
      if (job.status === 'completed' || job.status === 'failed') {
        clearInterval(researchPoll);
        if (job.status === 'completed') await loadResearchPayload(jobId);
      }
    } catch (e) { /* keep polling */ }
  };
  tick();
  researchPoll = setInterval(tick, 4000);
}

async function loadResearchPayload(jobId, nodeId) {
  const response = await fetch(`/api/research/${jobId}/payload`);
  const payload = await response.json();
  if (!response.ok) { alert(payload.error || 'Could not load the research result.'); return; }
  if (payload.query && payload.query.name) $('#name').value = payload.query.name;
  render(payload);
  const target = nodeId || (payload.research && payload.research.subject_id);
  if (target && payload.nodes.some((n) => n.id === target)) await openReport(target);
}

async function reviewResearchItem(jobId, itemKey, decision) {
  const input = $('#research-reviewer');
  const reviewer = input ? input.value.trim() : '';
  if (!reviewer) { alert('Enter your name as the reviewer first.'); if (input) input.focus(); return; }
  saveReviewerName(reviewer);
  const response = await fetch(`/api/research/${jobId}/review`, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({item_key: itemKey, decision, reviewer}),
  });
  if (!response.ok) { alert((await response.json()).error || 'Could not save the decision.'); return; }
  await loadResearchPayload(jobId, state.report && state.report.subject.id);
}

async function loadConnectors() {
  const target = $('#connectors');
  try {
    const [config, status, list] = await Promise.all([
      fetch('/api/research/settings').then((r) => r.json()),
      fetch('/api/research/status').then((r) => r.json()),
      fetch('/api/research').then((r) => r.json()),
    ]);
    const token = config.can_manage_token ? await fetch('/api/research/token').then((r) => r.json()) : null;
    const s = config.settings;
    target.innerHTML = `
      <section class="ws-section">
        <h3>Claude researcher</h3>
        <p class="note"><span class="researcher-pill ${status.online ? 'online' : ''}">${
          !status.enabled ? 'Off: no worker token' : status.online ? 'Online' : 'Offline'}</span>
          ${status.last_seen ? `Last seen ${escapeHtml(formatDubai(status.last_seen))}.` : 'Not seen yet.'}
          ${status.queued} queued, ${status.researching} in progress.</p>
        <p class="note">Daily use: start the site, open Claude Code in the <code>sanctions-plus</code>
          folder, and say <b>start the screener</b>. Jobs queued for more than 24 hours fail with
          "Researcher offline".</p>
      </section>

      <section class="ws-section">
        <h3>Research settings</h3>
        <div class="conn-grid">
          <label for="conn-depth">Research depth</label>
          <select id="conn-depth">${config.depths.map((d) =>
            `<option value="${d}" ${s.depth === d ? 'selected' : ''}>${d}</option>`).join('')}</select>
          <label for="conn-languages">Languages (comma separated)</label>
          <input id="conn-languages" type="text" value="${escapeHtml(s.languages.join(', '))}">
          <label for="conn-max">Maximum sources per job</label>
          <input id="conn-max" type="number" min="5" max="200" value="${s.max_sources}">
          <label for="conn-years">Search news back (years)</label>
          <input id="conn-years" type="number" min="1" max="30" value="${s.news_years}">
        </div>
        <p class="note">Sources Claude may use:</p>
        <div class="conn-sources">${config.source_options.map((o) => `<label class="conn-source">
          <input type="checkbox" data-source="${o.key}" ${s.sources.includes(o.key) ? 'checked' : ''}>
          ${escapeHtml(o.label)}</label>`).join('')}</div>
        <button class="ghost" id="conn-save" type="button">Save settings</button>
        <span class="empty" id="conn-saved"></span>
      </section>

      <section class="ws-section">
        <h3>Worker token</h3>
        ${token ? `<p class="note">worker.py reads this from <code>ubograph/.env</code>. Regenerating it
            locks out any worker still using the old one.</p>
          <div class="ws-form"><input id="conn-token" type="password" readonly value="${escapeHtml(token.token || '')}">
            <button class="ghost" id="conn-token-show" type="button">Show</button>
            ${config.on_render ? '' : '<button class="ghost" id="conn-token-new" type="button">Regenerate</button>'}</div>`
          : `<p class="note">${config.token_configured ? 'Set. ' : 'Not set. '}For safety the token can only be
            viewed on the machine running the app${config.on_render ? '; on Render, set WORKER_TOKEN in the dashboard' : ''}.</p>`}
      </section>

      <section class="ws-section">
        <h3>Research queue</h3>
        ${list.jobs.length ? `<table><thead><tr><th>#</th><th>Subject</th><th>Depth</th><th>Status</th>
          <th>Queued</th><th>Note</th><th></th></tr></thead><tbody>${list.jobs.map((j) => `<tr>
            <td>${j.id}</td><td>${escapeHtml(j.subject.name)}</td><td>${escapeHtml(j.depth)}</td>
            <td><span class="job-status ${escapeHtml(j.status)}">${escapeHtml(j.status)}</span></td>
            <td>${escapeHtml(formatDubai(j.created_at))}</td>
            <td>${escapeHtml(j.error || (j.status === 'completed' ? `${j.item_count || 0} finding(s)` : ''))}</td>
            <td>${j.status === 'failed' ? `<button class="ghost small" data-retry="${j.id}" type="button">Retry</button>` : ''}
              ${j.status === 'completed' ? `<button class="ghost small" data-open="${j.id}" type="button">Open</button>` : ''}</td>
          </tr>`).join('')}</tbody></table>` : '<p class="empty">No research jobs yet.</p>'}
      </section>

      <section class="ws-section">
        <h3>Research rules</h3>
        <ul>${config.rules.map((r) => `<li>${escapeHtml(r)}</li>`).join('')}</ul>
      </section>`;

    $('#conn-save').addEventListener('click', async () => {
      const body = {
        depth: $('#conn-depth').value,
        languages: $('#conn-languages').value.split(',').map((l) => l.trim()).filter(Boolean),
        max_sources: $('#conn-max').value,
        news_years: $('#conn-years').value,
        sources: $$('[data-source]').filter((c) => c.checked).map((c) => c.dataset.source),
      };
      const response = await fetch('/api/research/settings', {
        method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
      });
      const saved = await response.json();
      $('#conn-saved').textContent = response.ok ? 'Saved.' : saved.error;
    });
    const show = $('#conn-token-show');
    if (show) show.addEventListener('click', () => {
      const field = $('#conn-token');
      field.type = field.type === 'password' ? 'text' : 'password';
      show.textContent = field.type === 'password' ? 'Show' : 'Hide';
    });
    const regenerate = $('#conn-token-new');
    if (regenerate) regenerate.addEventListener('click', async () => {
      if (!confirm('Regenerate the worker token? A running worker will need restarting.')) return;
      await fetch('/api/research/token/regenerate', {method: 'POST'});
      loadConnectors();
    });
    $$('[data-retry]').forEach((b) => b.addEventListener('click', async () => {
      await fetch(`/api/research/${b.dataset.retry}/retry`, {method: 'POST'});
      loadConnectors();
    }));
    $$('[data-open]').forEach((b) => b.addEventListener('click', () => loadResearchPayload(+b.dataset.open)));
  } catch (error) {
    target.innerHTML = `<p class="err">Could not load connector settings: ${escapeHtml(error.message)}</p>`;
  }
}

refreshResearcherPill();
setInterval(refreshResearcherPill, 15000);

/* ------------------------------------------------------------------ *
 * Document intake — upload a purchase/onboarding document instead of
 * typing a name. intake.py pulls a labelled counterparty line out of the
 * file (no AI call); the steps below just animate quickly over that real,
 * near-instant extraction so it reads as a live scan rather than a blink.
 * ------------------------------------------------------------------ */
const DOC_SCAN_STEPS = [
  'Reading document…',
  'Extracting counterparty details…',
  'Cross-referencing against sanctions &amp; PEP sources…',
  'Preparing screening request…',
];

async function runDocScan() {
  const fileInput = $('#doc-file');
  if (!fileInput.files.length) { alert('Choose a document first.'); return; }

  const overlay = $('#doc-scan-overlay');
  const stepsEl = $('#doc-scan-steps');
  stepsEl.innerHTML = DOC_SCAN_STEPS.map((label, i) =>
    `<div class="doc-scan-step" data-i="${i}">${label}</div>`).join('');
  overlay.hidden = false;

  const formData = new FormData();
  formData.append('file', fileInput.files[0]);
  const requestPromise = fetch('/api/extract_document', {method: 'POST', body: formData})
    .then((r) => r.json())
    .catch(() => ({error: 'Could not reach the server.'}));

  for (let i = 0; i < DOC_SCAN_STEPS.length; i++) {
    await new Promise((resolve) => setTimeout(resolve, 260));
    const el = stepsEl.querySelector(`[data-i="${i}"]`);
    if (el) el.classList.add('done');
  }
  const result = await requestPromise;
  overlay.hidden = true;

  if (result.error) {
    $('#errors').innerHTML = `<div class="err"><b>Document scan</b>: ${escapeHtml(result.error)}</div>`;
    return;
  }
  state.lastScan = {name: result.name, file: fileInput.files[0]};
  $('#name').value = result.name;
  $('#entity_type').value = result.entity_type || 'any';
  syncOptional();
  $('#form').dispatchEvent(new Event('submit'));
}
$('#doc-scan').addEventListener('click', runDocScan);

$('#batch-run').addEventListener('click', async (event) => {
  const fileInput = $('#batch-file');
  if (!fileInput.files.length) { alert('Choose a CSV or text file first.'); return; }
  const button = event.currentTarget;
  button.disabled = true;
  button.textContent = 'Screening…';
  $('#batch-result').innerHTML = '<p class="empty">Screening…</p>';
  try {
    const formData = new FormData();
    formData.append('file', fileInput.files[0]);
    const response = await fetch('/api/batch_screen', {method: 'POST', body: formData});
    const data = await response.json();
    if (data.error) throw new Error(data.error);
    $('#batch-result').innerHTML = `
      <table><thead><tr><th>Name</th><th>Matched</th><th>Type</th><th>Band</th><th>Flags</th></tr></thead>
        <tbody>${data.results.map((r) => `<tr>
          <td>${escapeHtml(r.name)}</td>
          <td>${r.error ? `<span class="err">${escapeHtml(r.error)}</span>`
              : r.matched ? escapeHtml(r.matched_name) : 'no match'}</td>
          <td>${escapeHtml(r.type || '—')}</td>
          <td>${r.risk_band ? `<span class="band-chip ${r.risk_band}" style="font-size:10px;padding:3px 8px">${escapeHtml(r.risk_band)}</span>` : '—'}</td>
          <td>${(r.flags || []).map((f) => `<span class="tag-flag ${f}">${escapeHtml(flagLabel(f))}</span>`).join('') || '—'}</td>
        </tr>`).join('')}</tbody></table>
      <p class="note"><a href="/api/batch_screen.csv?${data.results.map((r) => `name=${encodeURIComponent(r.name)}`).join('&')}&entity_type=any"
        target="_blank" rel="noopener">Download results as CSV</a></p>`;
  } catch (error) {
    $('#batch-result').innerHTML = `<p class="err">${escapeHtml(error.message)}</p>`;
  } finally {
    button.disabled = false;
    button.textContent = 'Screen file';
  }
});

/* ------------------------------------------------------------------ */
syncOptional();
resize();
loadReference()
  .catch(() => { /* dropdowns stay empty; the search still works */ })
  .finally(() => {
    const demoParam = new URLSearchParams(location.search).get('demo');
    if (demoParam !== null) {
      renderExamplesPicker();
      loadPresentationDemo(PRESETS[demoParam] ? demoParam : 'falcon');
    } else {
      $('#form').dispatchEvent(new Event('submit'));
    }
  });
