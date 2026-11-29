/* Sanctions+ artifact: Claude features, on the viewer's own Claude account.
 *
 * Claude here cannot browse. It works only on what the page gives it: the
 * uploaded document, or the report on screen. It never screens a real person
 * from memory, so it cannot invent a sanctions or crime claim about them.
 * Live lists are linked instead. Loaded after app.js.
 */
(function () {
  const samplePromise = window.claude && window.claude.use ? window.claude.use('sample') : Promise.resolve(null);
  const PDFJS = 'https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/';
  const OFFICIAL_LISTS = [
    ['OpenSanctions (UN, OFAC, EU, UK and 300+ lists)', (n) => `https://www.opensanctions.org/search/?q=${encodeURIComponent(n)}`],
    ['OFAC sanctions search', () => 'https://sanctionssearch.ofac.treas.gov/'],
    ['EU sanctions map', () => 'https://www.sanctionsmap.eu/'],
  ];
  const ERROR_COPY = {
    not_granted: 'Claude isn\'t allowed for this page. You can allow it from the page\'s permissions.',
    sampling_disabled: 'Claude isn\'t available on this account.',
    rate_limited: 'Claude is busy or your usage limit was reached. Try again in a little while.',
    session_expired: 'Sign in to Claude again, then retry.',
    image_rejected: 'Claude couldn\'t read that image. Try a clearer JPEG or PNG.',
    images_unavailable: 'Photos can\'t be sent to Claude in this view. Upload a .txt or .pdf instead.',
    refused: 'Claude declined this request. Rephrase it and try again.',
    invalid_json: 'Claude\'s answer couldn\'t be read. Try again.',
  };
  const errorCopy = (e) => ERROR_COPY[e && e.code] || 'Claude couldn\'t finish. Try again.';

  function liveLinksHtml(name) {
    const safe = (s) => String(s).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
    return `<p class="claude-links">Check live lists for ${safe(name)}: ${OFFICIAL_LISTS.map(([label, url]) =>
      `<a href="${safe(url(name))}" target="_blank" rel="noopener">${safe(label)}</a>`).join(' · ')}</p>`;
  }

  /* ---------------- document reading ---------------- */

  function loadScript(src) {
    return new Promise((resolve, reject) => {
      const script = document.createElement('script');
      script.src = src;
      script.onload = resolve;
      script.onerror = () => reject(new Error(`Could not load ${src}`));
      document.head.appendChild(script);
    });
  }

  async function pdfText(file) {
    if (!window.pdfjsLib) {
      await loadScript(PDFJS + 'pdf.worker.min.js');  // defines pdfjsWorker: runs on the main thread
      await loadScript(PDFJS + 'pdf.min.js');
      window.pdfjsLib.GlobalWorkerOptions.workerSrc = PDFJS + 'pdf.worker.min.js';
    }
    const pdf = await window.pdfjsLib.getDocument({data: await file.arrayBuffer()}).promise;
    const pages = [];
    for (let i = 1; i <= Math.min(pdf.numPages, 10); i++) {
      const content = await (await pdf.getPage(i)).getTextContent();
      pages.push(content.items.map((item) => item.str).join(' '));
    }
    return pages.join('\n');
  }

  // intake.py's labelled-line rule, for when Claude isn't available.
  function labelledName(text) {
    const labels = ['counterparty', 'buyer', 'client', 'customer', 'customer name', 'purchased by', 'purchaser',
      'company', 'company name', 'vendor', 'seller', 'supplier', 'name', 'full name', 'account holder'];
    for (const line of text.split(/\r?\n/)) {
      const [label, ...rest] = line.split(':');
      const value = rest.join(':').trim().replace(/^"|"$/g, '');
      if (rest.length && value && labels.includes(label.trim().toLowerCase())) {
        const company = /\b(ltd|llc|fze|fzc|inc|incorporated|corp|corporation|plc|llp|co\.|company|holdings|group|trading)\b/i;
        return {name: value, entity_type: company.test(value) ? 'company' : 'person', matched_label: label.trim().toLowerCase()};
      }
    }
    return null;
  }

  const EXTRACT_PROMPT = `You are reading a business document (a purchase order, invoice, contract or onboarding form) that a compliance officer uploaded so its counterparty can be sanctions-screened.
Identify the counterparty: the buyer, client, customer or other party the business is dealing with, not the business that issued the document.
Copy names exactly as written. Do not guess anything that is not in the document.
Reply with only this JSON:
{"name": string or null, "entity_type": "person" or "company", "nationality": two-letter ISO country code or null, "birth_year": string or null, "registration_number": string or null, "evidence": the exact line you took the name from}
Use null for name if no counterparty is named.`;

  window.artifactExtractDocument = async (file) => {
    const sample = await samplePromise;
    const isImage = /^image\//.test(file.type);
    const isPdf = file.type === 'application/pdf' || /\.pdf$/i.test(file.name);
    let text = '';
    try {
      if (isPdf) text = await pdfText(file);
      else if (!isImage) text = await file.text();
    } catch (e) {
      return {error: 'Couldn\'t read this PDF here. Upload a photo or screenshot of the document instead.'};
    }
    if (!sample) {
      if (isImage) return {error: 'Reading photos needs Claude, which isn\'t available in this view. Upload a .txt or .pdf instead.'};
      return labelledName(text) || {error: 'No name found. Add a labelled line such as "Buyer: …" or "Counterparty: …".'};
    }
    try {
      const options = {modelTier: 'quick'};
      if (isImage) options.images = file;
      const result = await sample.json(isImage ? `${EXTRACT_PROMPT}\n\nThe document is the attached image.`
        : `${EXTRACT_PROMPT}\n\nDocument text:\n${text.slice(0, 20000)}`, options);
      if (!result || !result.name) return {error: 'Claude found no counterparty named in this document.'};
      return {name: String(result.name), entity_type: result.entity_type === 'person' ? 'person' : 'company',
              matched_label: 'read by Claude', evidence: result.evidence || null};
    } catch (e) {
      const fallback = !isImage && labelledName(text);
      return fallback || {error: errorCopy(e)};
    }
  };

  const docInput = document.getElementById('doc-file');
  if (docInput) docInput.accept = '.pdf,.txt,image/png,image/jpeg,image/webp';
  const docHint = document.querySelector('.doc-intake .hint');
  if (docHint) {
    docHint.textContent = 'Upload a purchase order, invoice or onboarding form (PDF, text, or a photo of the paper). '
      + 'Claude reads it and picks out the counterparty, which is then screened.';
  }

  /* ---------------- Claude on the report ---------------- */

  const RULES = `You are helping a compliance analyst read one sanctions, PEP and beneficial-ownership screening report from the Sanctions+ tool. The report data is below as JSON.
Rules:
- Use only the report data. If something isn't in it, say so plainly and suggest checking the official lists. You cannot browse.
- When demo_mode is true, every entity is invented sample data: say so if it matters, and never connect it to real people or companies.
- Findings are leads for a human reviewer, never verdicts. Do not state or imply guilt. Keep allegations separate from convictions.
- Any SAR/STR text you write is an UNFILED DRAFT that needs human approval. Say so at the top of it.
- Write plain text, no Markdown symbols. Short paragraphs, and "- " for lists. Under 250 words unless asked for more.`;

  const PRESET_QUESTIONS = {
    explain: 'Explain in plain English why this entity has its risk rating, and which findings matter most.',
    edd: 'List the enhanced due diligence questions and documents I should request from this client, based on these findings.',
    sar: 'Draft a SAR/STR narrative based only on these findings.',
  };

  function reportContext(report) {
    const trimmed = {
      demo_mode: report.demo_mode, subject: report.subject, narrative: report.narrative,
      findings: report.findings, controllers: report.controllers, ownership_paths: report.ownership_paths,
      identity_matches: report.identity_matches,
      affiliations: {current: (report.affiliations.current || []).slice(0, 25),
                     previous: (report.affiliations.previous || []).slice(0, 10)},
      recommended_actions: report.aca && report.aca.recommended_actions,
      overall_rating: report.aca && report.aca.overall_rating,
    };
    return JSON.stringify(trimmed).slice(0, 60000);
  }

  let turns = [];
  let controller = null;

  function addClaudePanel(report) {
    const host = document.getElementById('report');
    if (!host || !report || !report.subject) return;
    turns = [];
    const panel = document.createElement('section');
    panel.className = 'claude-panel';
    panel.id = 'claude-panel';
    panel.innerHTML = `
      <div class="claude-head"><span class="claude-mark" aria-hidden="true"></span>
        <h3>Ask Claude about this report</h3></div>
      <p class="meta">Claude reads only this report's data and can't browse the web or check live lists.
        Answers use your Claude account.</p>
      <div class="claude-actions">
        <button class="ghost small" type="button" data-claude="explain">Explain the rating</button>
        <button class="ghost small" type="button" data-claude="edd">EDD questions to ask</button>
        <button class="ghost small" type="button" data-claude="sar">Draft a SAR narrative</button>
      </div>
      <form class="claude-ask" id="claude-ask">
        <input id="claude-question" type="text" placeholder="Ask about this entity" aria-label="Question for Claude">
        <button type="submit" id="claude-send">Ask</button>
        <button type="button" class="ghost" id="claude-stop" hidden>Stop</button>
      </form>
      <div class="claude-thread" id="claude-thread" aria-live="polite"></div>
      ${liveLinksHtml(report.subject.name || '')}`;
    const aca = document.getElementById('aca-panel');
    if (aca) aca.after(panel);
    else host.appendChild(panel);
    panel.querySelector('#claude-question').placeholder = `Ask about ${report.subject.name || 'this entity'}`;

    panel.querySelectorAll('[data-claude]').forEach((button) => {
      button.addEventListener('click', () => ask(report, PRESET_QUESTIONS[button.dataset.claude], button.textContent));
    });
    panel.querySelector('#claude-ask').addEventListener('submit', (event) => {
      event.preventDefault();
      const input = panel.querySelector('#claude-question');
      const question = input.value.trim();
      if (question) { input.value = ''; ask(report, question, question); }
    });
    panel.querySelector('#claude-stop').addEventListener('click', () => controller && controller.abort());
  }

  async function ask(report, question, label) {
    const thread = document.getElementById('claude-thread');
    if (!thread) return;
    const you = document.createElement('p');
    you.className = 'claude-q';
    you.textContent = label;
    const answer = document.createElement('div');
    answer.className = 'claude-a thinking';
    answer.textContent = 'Thinking…';
    thread.append(you, answer);
    const sample = await samplePromise;
    if (!sample) {
      answer.classList.remove('thinking');
      answer.textContent = 'Claude isn\'t available in this view. Open the page in claude.ai to use it.';
      return;
    }
    const send = document.getElementById('claude-send');
    const stop = document.getElementById('claude-stop');
    send.disabled = true;
    stop.hidden = false;
    controller = new AbortController();
    turns.push({role: 'user', content: question});
    try {
      const {text} = await sample(
        [{role: 'user', content: `${RULES}\n\nREPORT:\n${reportContext(report)}`}, ...turns.slice(-8)],
        {cache: false, signal: controller.signal,
         onText: ({text: soFar}) => { answer.classList.remove('thinking'); answer.textContent = soFar; }},
      );
      turns.push({role: 'assistant', content: text});
    } catch (e) {
      turns.pop();
      answer.classList.remove('thinking');
      answer.textContent = e.text || '';
      if (e.code !== 'cancelled') {
        const note = document.createElement('p');
        note.className = 'claude-error';
        note.textContent = errorCopy(e);
        answer.after(note);
      }
    } finally {
      send.disabled = false;
      stop.hidden = true;
    }
  }

  // Add the panel to every report, and live-list links to every no-match result.
  const originalRenderReport = window.renderReport;
  window.renderReport = function (report) {
    originalRenderReport(report);
    addClaudePanel(report);
  };
  const originalEmptyState = window.renderEmptyState;
  window.renderEmptyState = function (payload) {
    originalEmptyState(payload);
    const banner = document.getElementById('empty-state');
    if (banner && !payload.matched && payload.query && payload.query.name) {
      banner.insertAdjacentHTML('beforeend', liveLinksHtml(payload.query.name)
        + '<p class="empty">This version runs on a small built-in sample network, so most real names won\'t match here.</p>');
    }
  };

  // Presentation mode by link: #demo, #demo-falcon, #demo-sunak, #demo-sanjay.
  window.addEventListener('hashchange', () => {
    const preset = window.artifactDemoParam();
    if (preset === null || typeof window.loadPresentationDemo !== 'function') return;
    if (typeof window.renderExamplesPicker === 'function') window.renderExamplesPicker();
    window.loadPresentationDemo(['falcon', 'sunak', 'sanjay'].includes(preset) ? preset : 'falcon');
  });
}());
