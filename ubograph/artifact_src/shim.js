/* Sanctions+ artifact: a stand-in for the Python server.
 *
 * The artifact runs the app's own frontend (app.js) inside claude.ai, where
 * there is no server to call. This file answers the frontend's /api/* requests
 * from data.json, which build_artifact.py precomputes by running the real
 * search, report and scoring code over the built-in sample network. Features
 * that need the server (PDF downloads, saved cases, the laptop research
 * worker) answer "not available" and are hidden by overrides.css.
 * Loaded before app.js.
 */
(function () {
  const realFetch = window.fetch.bind(window);
  const dataReady = realFetch('data.json').then((r) => r.json());
  const REVIEWS_KEY = 'sanctionsplus-artifact-reviews';

  // Dialogs never show inside the viewer; surface messages as a toast instead.
  window.alert = (message) => {
    const toast = document.createElement('div');
    toast.className = 'artifact-toast';
    toast.setAttribute('role', 'status');
    toast.textContent = String(message);
    document.body.appendChild(toast);
    setTimeout(() => toast.remove(), 5000);
  };

  // Presentation mode: the artifact link carries #demo (or #demo-falcon,
  // #demo-sunak, #demo-sanjay) instead of the app's ?demo= query string.
  window.artifactDemoParam = () => {
    const hash = decodeURIComponent(location.hash.slice(1));
    if (hash === 'demo') return '1';
    if (hash.startsWith('demo-')) return hash.slice(5);
    return null;
  };

  const json = (body, status = 200) => new Response(JSON.stringify(body), {
    status, headers: {'Content-Type': 'application/json'},
  });
  const clone = (value) => JSON.parse(JSON.stringify(value));
  const key = (name) => (name || '').toLowerCase().replace(/[^\p{L}\p{N}\s]/gu, ' ').split(/\s+/).filter(Boolean).join(' ');

  function readReviews() {
    try { return JSON.parse(localStorage.getItem(REVIEWS_KEY) || '{}'); } catch (e) { return {}; }
  }
  function writeReviews(reviews) {
    try { localStorage.setItem(REVIEWS_KEY, JSON.stringify(reviews)); } catch (e) { /* not kept */ }
  }

  // schema.normalise_name: lowercase, drop punctuation, legal-form suffixes and titles.
  function normalise(name, type, data) {
    let text = (name || '').replace(/\b(?:[A-Za-z]\.){2,}/g, (m) => m.replace(/\./g, ''));
    let tokens = text.toLowerCase().replace(/[^\p{L}\p{N}\s]/gu, ' ').split(/\s+/).filter(Boolean);
    const drop = new Set(type === 'person' ? data.person_titles : data.company_suffixes);
    const titles = new Set(data.person_titles);
    while (tokens.length && drop.has(tokens[tokens.length - 1])) tokens.pop();
    while (tokens.length && titles.has(tokens[0])) tokens.shift();
    return tokens.join(' ');
  }

  // rapidfuzz token_sort_ratio: indel similarity of the sorted tokens, 0-100.
  function tokenSortRatio(a, b) {
    a = a.split(' ').sort().join(' ');
    b = b.split(' ').sort().join(' ');
    if (!a.length && !b.length) return 100;
    const prev = new Array(b.length + 1).fill(0);
    for (let i = 1; i <= a.length; i++) {
      let diag = 0;
      for (let j = 1; j <= b.length; j++) {
        const keep = prev[j];
        prev[j] = a[i - 1] === b[j - 1] ? diag + 1 : Math.max(prev[j], prev[j - 1]);
        diag = keep;
      }
    }
    return (200 * prev[b.length]) / (a.length + b.length);
  }

  function manualSearch(name, nationality, data) {
    const query = `"${name.trim()}"${nationality ? ` "${nationality.trim()}"` : ''} ${data.keywords.clause}`;
    return {
      query,
      url: 'https://www.google.com/search?' + new URLSearchParams({q: query}),
      keyword_count: data.keywords.count,
      general_url: 'https://www.google.com/search?' + new URLSearchParams({q: `"${name.trim()}"`}),
    };
  }

  function attachReview(media, name) {
    const saved = readReviews()[key(name)];
    if (media && saved) {
      media.overall_decision = saved.overall_decision;
      media.review = saved.review;
    }
    return media;
  }

  const MATCH_THRESHOLD = 72;  // search.DEMO_MATCH_THRESHOLD

  function search(params, data) {
    const name = (params.get('name') || '').trim();
    if (!name) return json({error: 'A name is required.'}, 400);
    const type = params.get('entity_type') || 'any';
    const query = {
      name, entity_type: type, nationality: params.get('nationality') || null,
      birth_date: params.get('birth_date') || null, reg_number: params.get('reg_number') || null,
      jurisdiction: params.get('jurisdiction') || null, scope: 'default',
    };
    let matchKey = data.payloads[key(name)] ? key(name) : null;
    if (matchKey && ['person', 'company'].includes(type)) {
      const root = data.payloads[matchKey].nodes.find((n) => n.is_root);
      if (root && root.type !== type) matchKey = null;
    }
    if (!matchKey) {
      let best = 0;
      for (const [candidate, payload] of Object.entries(data.payloads)) {
        const root = payload.nodes.find((n) => n.is_root);
        if (!root || (['person', 'company'].includes(type) && root.type !== type)) continue;
        const score = tokenSortRatio(normalise(name, root.type, data), normalise(payload.query.name, root.type, data));
        if (score >= MATCH_THRESHOLD && score > best) { best = score; matchKey = candidate; }
      }
    }
    if (!matchKey) {
      return json({
        nodes: [], edges: [], roots: [], findings: [], ubos: [],
        stats: {node_count: 0, edge_count: 0, possible_matches: 0},
        query, sources_used: ['the built-in sample network'], errors: [], demo_mode: true, matched: false,
        adverse_media: attachReview({manual_search: manualSearch(name, query.nationality, data)}, name),
      });
    }
    const payload = clone(data.payloads[matchKey]);
    payload._artifact_key = matchKey;
    payload.query = query;
    payload.adverse_media = attachReview(
      {...payload.adverse_media, manual_search: manualSearch(name, query.nationality, data)}, name);
    return json(payload);
  }

  function report(body, data) {
    const {payload, node_id: nodeId} = body || {};
    if (!payload || !nodeId) return json({error: 'payload and node_id are required.'}, 400);
    let digest = data.report_index[`${payload._artifact_key || key((payload.query || {}).name)}|${nodeId}`];
    if (!digest) {
      const fallback = Object.keys(data.report_index).find((k) => k.endsWith(`|${nodeId}`));
      digest = fallback && data.report_index[fallback];
    }
    if (!digest) return json({error: 'That entity is not in the current result set.'}, 404);
    const result = clone(data.reports[digest]);
    result.query = payload.query || {};
    result.media = attachReview(clone(payload.adverse_media || null), result.subject.name);
    return json(result);
  }

  // risk_rating.rate(), ported line for line.
  function rate(body, data) {
    const countryRow = (criterion, code) => {
      const info = code ? data.countries[code] : null;
      return {criterion, selected: info ? info.name : null, score: info ? info.score : null,
              marking: info ? info.marking : null, sanctioning_bodies: info ? info.bodies : []};
    };
    const lookup = (table, label) => (label && label in data.rubric[table] ? data.rubric[table][label] : null);
    const rows = [
      countryRow("Customer's Nationality", body.nationality),
      countryRow('Country of Birth', body.country_of_birth),
      countryRow('Country of Residence', body.country_of_residence),
      countryRow('Business / Work Location', body.business_work_location),
      {criterion: 'Screening', selected: body.screening_outcome, score: lookup('screening_outcome', body.screening_outcome)},
      {criterion: 'Employment Type', selected: body.employment_type, score: lookup('employment_type', body.employment_type)},
      {criterion: 'Employment Industry', selected: body.employment_industry, score: lookup('employment_industry', body.employment_industry)},
      {criterion: 'Mode of Payment', selected: body.mode_of_payment, score: lookup('mode_of_payment', body.mode_of_payment)},
      {criterion: 'Source of Funds / Wealth', selected: body.source_of_funds, score: lookup('source_of_funds', body.source_of_funds)},
    ];
    const weightKeys = ['nationality', 'country_of_birth', 'country_of_residence', 'business_work_location',
      'screening', 'employment_type', 'employment_industry', 'mode_of_payment', 'source_of_funds'];
    rows.forEach((row, i) => {
      row.weight = data.weights[weightKeys[i]] ?? null;
      row.weighted_score = row.score != null && row.weight != null ? Math.round(row.score * row.weight * 1e4) / 1e4 : null;
    });
    const known = rows.filter((r) => r.weighted_score != null);
    const missing = rows.filter((r) => r.weighted_score == null).map((r) => r.criterion);
    const total = known.length ? Math.round(known.reduce((s, r) => s + r.weighted_score, 0) * 100) / 10 : null;
    const band = total == null ? null : total <= 25 ? 'low' : total <= 50 ? 'medium' : 'high';
    let reasoning = 'Not enough fields are complete yet to explain the score.';
    if (known.length && band) {
      const label = {low: 'Low', medium: 'Medium', high: 'High'}[band];
      const drivers = [...known].sort((a, b) => b.weighted_score - a.weighted_score).slice(0, 3)
        .filter((r) => r.weighted_score > 0).map((r) => `${r.criterion} (${r.selected})`).join(', ');
      reasoning = drivers ? `Overall rating ${label}, driven primarily by: ${drivers}.`
        : `Overall rating ${label} — no single factor scored above zero.`;
    }
    return json({
      rows, score: total, band, complete: !missing.length, missing, source: data.rubric_source,
      risk_matrix: [{band: 'low', label: 'Low', range: '0 – 25'}, {band: 'medium', label: 'Medium', range: '26 – 50'},
                    {band: 'high', label: 'High', range: '51 – 100'}],
      reasoning, mitigation: data.mitigation[band] || [],
      subject_name: body.subject_name || null, screening_reference: body.screening_reference || null,
      compliance_notes: (body.compliance_notes || '').trim() || null, prepared_by: (body.prepared_by || '').trim() || null,
      review_status: body.review_status || 'Draft — pending review',
    });
  }

  // search.screen_name in sample mode, with risk_rating.screening_outcome_for.
  function screen(body, data) {
    const name = (body.name || '').trim();
    if (!name) return json({error: 'A name is required.'}, 400);
    const type = body.entity_type || 'any';
    const matches = data.screen
      .filter((e) => !['person', 'company'].includes(type) || e.type === type)
      .map((e) => ({e, score: Math.max(...[e.name, ...e.aliases].map((c) =>
        tokenSortRatio(normalise(name, e.type, data), normalise(c, e.type, data))))}))
      .filter((m) => m.score >= MATCH_THRESHOLD).sort((a, b) => b.score - a.score).slice(0, 5)
      .map(({e}) => ({name: e.name, score: null, flags: e.flags, country: e.country,
                      fatf_marking: e.fatf_marking, sanctioning_bodies: e.sanctioning_bodies}));
    const flags = new Set(matches.flatMap((m) => m.flags));
    const has = (list) => list.some((f) => flags.has(f));
    const outcome = has(['sanctioned', 'crime', 'wanted', 'sanction_linked', 'debarred']) ? 'On relevant  lists'
      : has(['pep', 'pep_associate']) ? 'PEP identified'
        : flags.has('leak') ? 'Negative News' : 'Screened, PEP not identified, not on relevant lists';
    const details = {...body};
    delete details.name; delete details.entity_type;
    return json({outcome, matches, demo_mode: true, screening_details: details});
  }

  function saveReview(body) {
    const name = (body.name || '').trim();
    if (!name) return json({error: 'name is required'}, 400);
    const classifications = body.classifications || [];
    const overall = body.overall_decision || classifications[0] || 'unreviewed';
    const reviews = readReviews();
    reviews[key(name)] = {
      overall_decision: overall,
      review: {classification: classifications[0] || 'unreviewed', rationale: body.rationale || '',
               screened_by: body.screened_by || '', case_ref: body.case_ref || '',
               reviewed_at: Date.now() / 1000},
    };
    writeReviews(reviews);
    return json({id: 1, overall_decision: overall});
  }

  async function handle(path, method, init, url) {
    const data = await dataReady;
    const body = () => (init && typeof init.body === 'string' ? JSON.parse(init.body) : {});
    if (path === '/api/status') return json(data.status);
    if (path === '/api/reference') return json(data.reference);
    if (path === '/api/risk_rating/options') return json(data.risk_options);
    if (path === '/api/risk_rating') return rate(body(), data);
    if (path === '/api/search') return search(url.searchParams, data);
    if (path === '/api/report') return report(body(), data);
    if (path === '/api/screen') return screen(body(), data);
    if (path === '/api/adverse_media/review') {
      if (method === 'POST') return saveReview(body());
      return json(readReviews()[key(url.searchParams.get('name'))] || {});
    }
    if (path === '/api/extract_document') {
      const file = init && init.body instanceof FormData ? init.body.get('file') : null;
      if (!file) return json({error: 'No file uploaded.'}, 400);
      const reader = window.artifactExtractDocument;
      const result = reader ? await reader(file) : {error: 'Document reading is still loading. Try again.'};
      return json(result, result.error ? 422 : 200);
    }
    if (path === '/api/reasons') return json({source: '', reasons: []});
    if (path === '/api/geocode') return json({found: false});
    if (path === '/api/activity') return json({activity: []});
    if (path === '/api/research/status') return json({enabled: false, online: false, queued: 0, researching: 0});
    return json({error: 'This needs the full Sanctions+ app and is not available in the Claude artifact.'}, 501);
  }

  window.fetch = (input, init = {}) => {
    const raw = typeof input === 'string' ? input : input.url;
    const url = new URL(raw, location.href);
    if (url.origin === location.origin && url.pathname.startsWith('/api/')) {
      return handle(url.pathname, (init.method || 'GET').toUpperCase(), init, url);
    }
    return realFetch(input, init);
  };
}());
