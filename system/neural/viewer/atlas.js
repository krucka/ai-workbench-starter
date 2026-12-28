/* Data-driven 2D Neural Atlas and view-mode controller.
   Reads either live loopback /api/* endpoints (with auto-polling and visibility refresh)
   or a static offline window.__NEURAL_BUNDLE__. Works for the workbench Knowledge & Harvest
   Graph and for any project that adopts the neural graph structure. */
(function () {
  'use strict';

  const root = document.getElementById('neural-atlas');
  const head = root.querySelector('.atlas-head');
  const view = root.querySelector('.atlas-board');
  const notice = root.querySelector('.sr-only');
  const fresh = document.getElementById('fresh');
  const refreshBtn = document.getElementById('refresh');
  const targetSelect = document.getElementById('target-select');
  const metaBar = document.getElementById('meta-bar');
  const plate = (key) => (window.NeuralArt ? window.NeuralArt.plate(key) : '');

  const POLL_MS = 60000;
  const state = { target: 'workbench', path: ['map'], mode: 'atlas' };
  let targets = [];
  let snapshot = null;
  let data = {};
  let links = [];
  let totals = {};
  let valid = new Set();
  let pollTimer = 0;
  let lastOkAt = '';

  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const pretty = (s) => String(s || '').replaceAll('_', ' ').replace(/^./, (c) => c.toUpperCase());
  const fmt = (n) => Number(n || 0).toLocaleString('en-US');
  const sum = (list) => list.reduce((a, b) => a + b, 0);
  const total = (key) => sum(Object.values(totals).map((t) => t[key] || 0));

  const fileName = (id) => {
    const names = (snapshot && snapshot.module_names) || {};
    return Object.hasOwn(names, id) ? names[id] : pretty(id);
  };
  const noun = (k) => {
    const labels = (snapshot && snapshot.kind_labels) || {};
    return Object.hasOwn(labels, k) ? labels[k] : pretty(k);
  };
  const folders = () => (snapshot && snapshot.folders) || [];
  const inputs = () => [...((snapshot && snapshot.files) || []), ...folders()];
  const inputCounts = () => {
    const f = ((snapshot && snapshot.files) || []).length;
    const d = folders().length;
    return f + (f === 1 ? ' file' : ' files') + (d ? ' · ' + d + (d === 1 ? ' folder' : ' folders') : '');
  };
  const stats = () => (data ? fmt(total('items')) + ' items · ' + fmt(total('links')) + ' links' : 'Counts unavailable');

  const chev = (way = 1) =>
    '<svg aria-hidden="true" class="atlas-chev" width="13" height="14" viewBox="0 0 14 14" fill="none" stroke="currentColor" stroke-width="1.6"><path d="' +
    (way > 0 ? 'M5 3l4 4-4 4' : 'M9 3L5 7l4 4') + '" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  const go = (id, label, style = '', mark = true) =>
    '<button type="button" data-go="' + esc(id) + '" class="btn ' + style + '">' + esc(label) + (mark ? chev() : '') + '</button>';
  const art = (key) => '<div class="atlas-art"><svg aria-hidden="true" viewBox="0 0 160 108">' + plate(key) + '</svg></div>';
  const flag = (word, mode = 'wait') => '<span class="atlas-flag ' + esc(mode) + '">' + esc(word) + '</span>';
  const foot = (note, ...actions) => '<div class="atlas-foot"><div class="atlas-small">' + note + '</div>' + actions.join('') + '</div>';
  const headline = (what, note = '') => '<div class="atlas-headline"><h3>' + esc(what) + '</h3><div class="atlas-small">' + esc(note) + '</div></div>';
  const wired = (cl, content) => '<div class="atlas-canvas ' + cl + '"><svg class="atlas-wires" aria-hidden="true"></svg>' + content + '</div>';

  function pip(value, mode = 'a') {
    const a = 'var(--' + mode + ')', t = 'var(--t' + mode + ')';
    return '<span class="atlas-pip"><svg viewBox="0 0 60 60" fill="none" aria-hidden="true"><circle cx="30" cy="30" r="26" fill="' + t +
      '" stroke="' + a + '" stroke-width="1.5" ' + (mode === 'b' ? 'stroke-dasharray="4 4"' : '') + '/>' +
      [0, 1, 2, 3].map((i) => '<circle cx="30" cy="4" r="3.1" transform="rotate(' + (i * 90) + ' 30 30)" stroke="var(--paper)" fill="' + a + '"/>').join('') +
      '</svg>' + esc(value) + '</span>';
  }

  function phaseById(id) {
    return ((snapshot && snapshot.phases) || []).find((p) => p.id === id) || null;
  }

  function phaseProgress(phase) {
    if (!phase || !phase.steps || !phase.steps.length) return { label: 'Planned', mode: 'wait' };
    const built = phase.steps.filter((s) => s.status === 'built').length;
    const part = phase.steps.filter((s) => s.status === 'part').length;
    if (built === phase.steps.length) return { label: built + ' of ' + phase.steps.length + ' built', mode: 'built' };
    if (built > 0 || part > 0) return { label: built + ' of ' + phase.steps.length + ' built', mode: 'part' };
    if (phase.steps.some((s) => s.status === 'next')) return { label: 'Next up', mode: 'next' };
    return { label: 'Planned', mode: 'wait' };
  }

  function overallMilestone() {
    const phases = (snapshot && snapshot.phases) || [];
    const allSteps = phases.flatMap((p) => p.steps || []);
    if (!allSteps.length) return esc(stats());
    const built = allSteps.filter((s) => s.status === 'built').length;
    const next = allSteps.find((s) => s.status !== 'built');
    return built + ' of ' + allSteps.length + ' steps built' + (next ? ' · Next: <b>' + esc(next.title) + '</b>' : ' · All steps built');
  }

  function loadSnapshot(next) {
    snapshot = next;
    data = next.graph || {};
    links = [];
    totals = {};
    for (const [file, doc] of Object.entries(data)) {
      const t = { items: 0, claims: 0, links: 0, waiting: 0, citations: 0 };
      for (const [kind, g] of Object.entries(doc.groups || {})) {
        t.items += g.items || 0;
        t.claims += g.claims || 0;
        t.citations += g.citations || 0;
        t.waiting += sum(Object.values(g.waiting || {}));
        for (const [attr, to, key, n] of g.links || []) {
          links.push({ from: file + '/' + kind, attr, to: to + '/' + key, n });
          t.links += n;
        }
      }
      totals[file] = t;
    }

    valid = new Set(['map', 'model', 'graph', 'evidence', 'index', 'ask', 'plan', 'waits', 'harvest', ...inputs()]);
    for (const p of next.phases || []) valid.add('phase:' + p.id);
    for (const [file, doc] of Object.entries(data)) {
      for (const k of Object.keys(doc.groups || {})) valid.add(file + '/' + k);
    }
    state.path = state.path.filter((id) => valid.has(id));
    if (!state.path.length) state.path = ['map'];
  }

  function spot(id, label, key, info) {
    return '<div class="atlas-spot cursor-interaction" data-spot="' + esc(id) + '" style="grid-area:' + esc(id) + '">' +
      art(key) + go(id, label, id === 'graph' ? 'btn-primary' : '') +
      '<div class="atlas-info">' + info + '</div></div>';
  }

  function renderHarvestBanner() {
    const h = snapshot && snapshot.harvest;
    if (!h) return '';
    const tr = h.trust || {};
    const rep = Number(tr.validated_repeatedly || 0);
    const once = Number(tr.validated_once || 0);
    const unv = Number(tr.unverified || 0);
    const fail = Number(tr.failed || 0);
    const tot = Math.max(1, Number(h.total_lessons || (rep + once + unv + fail)));
    const bar =
      '<div class="atlas-trust-bar" aria-label="Lesson trust standing">' +
        (rep ? '<span class="t-rep" style="width:' + ((rep / tot) * 100).toFixed(1) + '%" title="Validated repeatedly: ' + rep + '"></span>' : '') +
        (once ? '<span class="t-once" style="width:' + ((once / tot) * 100).toFixed(1) + '%" title="Validated once: ' + once + '"></span>' : '') +
        (unv ? '<span class="t-unv" style="width:' + ((unv / tot) * 100).toFixed(1) + '%" title="Unverified: ' + unv + '"></span>' : '') +
        (fail ? '<span class="t-fail" style="width:' + ((fail / tot) * 100).toFixed(1) + '%" title="Failed: ' + fail + '"></span>' : '') +
      '</div>';
    const unfiledChip = h.unfiled_checked
      ? (h.unfiled_count > 0
          ? '<span class="atlas-pill warn">' + fmt(h.unfiled_count) + ' unfiled on main</span>'
          : '<span class="atlas-pill ok">0 unfiled on main</span>')
      : '<span class="atlas-pill">' + esc(h.unfiled_note || 'Unfiled check runs on main') + '</span>';
    const queueLine =
      'Policy: <b>' + esc(h.policy || 'bootstrap') + '</b> · ' +
      fmt(h.pending || 0) + ' pending · ' +
      fmt(h.needs_review || 0) + ' needs review · ' +
      fmt(h.absorbed || 0) + ' absorbed';
    const privLine = h.restricted_areas && h.restricted_areas.length
      ? ' · <span class="atlas-pill">' + h.restricted_areas.length + ' privacy-restricted area(s)</span>'
      : '';
    return (
      '<section class="atlas-harvest" aria-label="Knowledge and harvest summary">' +
        '<div class="atlas-harvest-top">' +
          '<div><strong>' + esc(h.label || 'Knowledge & Harvest Graph') + '</strong>' +
          '<div class="atlas-small">' + fmt(h.total_lessons || 0) + ' lessons · ' +
            fmt(rep) + ' validated repeatedly · ' + fmt(once) + ' validated once · ' +
            fmt(unv) + ' unverified' + (fail ? ' · ' + fmt(fail) + ' failed' : '') + '</div></div>' +
          '<div class="atlas-harvest-pills">' + unfiledChip + go('harvest', 'Harvest details', 'btn-sm') + '</div>' +
        '</div>' +
        bar +
        '<div class="atlas-small">' + queueLine + privLine + '</div>' +
      '</section>'
    );
  }

  function renderOpenPrsStrip() {
    const prs = snapshot && snapshot.open_prs;
    if (!prs || !prs.available) return '';
    const list = prs.pulls || [];
    if (!list.length) {
      return '<div class="atlas-prs"><span class="atlas-small">Open PRs: none targeting this graph</span></div>';
    }
    const items = list.map((p) => {
      const inputsTxt = (p.inputs && p.inputs.length) ? ' (' + p.inputs.map(fileName).join(', ') + ')' : '';
      return '<span class="atlas-pill' + (p.draft ? '' : ' ok') + '">PR #' + esc(p.number) + (p.draft ? ' draft' : '') + esc(inputsTxt) + '</span>';
    }).join('');
    return (
      '<div class="atlas-prs" aria-label="Open pull requests">' +
        '<span class="atlas-small">Open PRs (separate from built):</span> ' + items +
        (prs.partial ? ' <span class="atlas-pill warn">partial list</span>' : '') +
      '</div>'
    );
  }

  function viewMap() {
    const pIndex = phaseById('phase-2');
    const pAsk = phaseById('ask');
    const idxFlag = pIndex ? phaseProgress(pIndex) : { label: 'Phase 2 · Local', mode: 'wait' };
    const askFlag = pAsk
      ? phaseProgress(pAsk)
      : (snapshot.target === 'workbench' ? { label: 'Lexical + Graph live', mode: 'part' } : { label: 'Hybrid RAG', mode: 'wait' });
    const caution = snapshot.notice ? '<div class="atlas-notice">' + esc(snapshot.notice) + '</div>' : '';
    const sub = snapshot.subtitle ? '<p class="atlas-sub">' + esc(snapshot.subtitle) + '</p>' : '';
    return caution + sub +
      renderHarvestBanner() +
      wired(
        'atlas-flow',
        spot('model', 'Source data', 'model', flag(inputCounts(), 'built')) +
        spot('graph', 'Knowledge graph', 'graph', esc(stats())) +
        spot('evidence', 'Evidence', 'evidence', 'Records · files · logs') +
        spot('index', 'Meaning index', 'index', flag(idxFlag.label, idxFlag.mode)) +
        spot('ask', 'Ask', 'ask', flag(askFlag.label, askFlag.mode))
      ) +
      renderOpenPrsStrip() +
      foot(
        overallMilestone(),
        '<button type="button" class="btn btn-primary" data-mode="3d">3D Network' + chev() + '</button>',
        go('plan', 'Build plan')
      );
  }

  function viewHarvest() {
    const h = snapshot && snapshot.harvest;
    if (!h) return viewMap();
    const tr = h.trust || {};
    const unfiledRows = (h.unfiled_commits || []).map((c) =>
      '<div class="atlas-kind"><span><code>' + esc(c.pull_request) + '</code> (' + esc(c.commit) + ', ' + esc(c.merged) + ')</span>' +
      '<span class="atlas-tag">' + fmt(c.count) + ' unfiled lesson(s)</span></div>'
    ).join('');
    const recentRows = (h.recent_absorptions || []).map((r) =>
      '<div class="atlas-kind"><span><code>' + esc(r.destination) + '</code> (' + esc(r.operation) + ')</span>' +
      '<span class="atlas-tag">' + esc(r.at) + '</span></div>'
    ).join('');
    return headline('Harvest pipeline & lesson trust', 'Policy: ' + (h.policy || 'bootstrap') + ' · ' + fmt(h.total_lessons || 0) + ' total lessons') +
      renderHarvestBanner() +
      '<div class="atlas-small" style="margin:12px 0 4px">Trust breakdown</div>' +
      '<div class="atlas-kind"><span>Validated repeatedly</span><span class="atlas-tag">' + fmt(tr.validated_repeatedly || 0) + '</span></div>' +
      '<div class="atlas-kind"><span>Validated once</span><span class="atlas-tag">' + fmt(tr.validated_once || 0) + '</span></div>' +
      '<div class="atlas-kind"><span>Unverified</span><span class="atlas-tag">' + fmt(tr.unverified || 0) + '</span></div>' +
      '<div class="atlas-kind"><span>Failed</span><span class="atlas-tag">' + fmt(tr.failed || 0) + '</span></div>' +
      '<div class="atlas-small" style="margin:12px 0 4px">Unfiled merged lessons on main</div>' +
      (h.unfiled_checked
        ? (unfiledRows || '<p class="atlas-small">None: every merged Lesson: trailer on main is accounted for.</p>')
        : '<p class="atlas-small">' + esc(h.unfiled_note || 'Check out main to audit unfiled merged lessons.') + '</p>') +
      '<div class="atlas-small" style="margin:12px 0 4px">Recent absorptions</div>' +
      (recentRows || '<p class="atlas-small">No absorptions recorded in system/absorb/log.jsonl yet.</p>') +
      foot('Lessons enter knowledge/ only through system/loop.py; marks promote trust from real use.', go('graph', 'Knowledge graph'), go('map', 'Map home'));
  }

  function viewGraph() {
    const cards = inputs().map((id) => {
      const t = totals[id] || { items: 0, links: 0, waiting: 0 };
      const dom = ((snapshot.input_domains || {})[id]) || 'other';
      const domSpec = (snapshot.domains || {})[dom];
      const dot = domSpec ? '<span class="n3d-dot" style="background:' + domSpec.color + ';display:inline-block;margin-right:6px"></span>' : '';
      return '<div class="atlas-card cursor-interaction" data-go="' + esc(id) + '">' +
        pip(fmt(t.items)) +
        go(id, fileName(id)) +
        '<div class="atlas-info">' + dot + fmt(t.links) + ' links' + (t.waiting ? ' · ' + fmt(t.waiting) + ' waiting' : '') + '</div></div>';
    });
    if (total('waiting') > 0) {
      cards.push(
        '<div class="atlas-card cursor-interaction" data-go="waits">' +
          pip(fmt(total('waiting')), 'b') +
          go('waits', 'Waiting links') +
          '<div class="atlas-info">Unresolved references</div></div>'
      );
    }
    return headline(inputCounts(), stats() + ' · ' + fmt(total('claims')) + ' claims') +
      '<div class="atlas-grid">' + cards.join('') + '</div>' +
      foot(
        'Every input is compiled from git with lossless round-trip verification.',
        '<button type="button" class="btn btn-primary" data-mode="3d">3D Network' + chev() + '</button>',
        go('waits', 'Waiting links'),
        go('plan', 'Build plan')
      );
  }

  function viewSource(file) {
    const doc = data[file];
    if (!doc) return headline(fileName(file), 'No compiled rows');
    const groups = Object.entries(doc.groups || {}).sort((a, b) => (b[1].items || 0) - (a[1].items || 0));
    const maxItems = Math.max(1, ...groups.map(([, g]) => g.items || 0));
    const rows = groups.map(([kind, g]) => {
      const linkCount = sum((g.links || []).map((l) => l[3] || 0));
      const pct = Math.max(3, Math.round(((g.items || 0) / maxItems) * 100));
      return '<div class="atlas-line">' +
        go(file + '/' + kind, kind === 'file' ? 'Source root' : noun(kind)) +
        '<div class="atlas-ruler"><div style="width:' + pct + '%"></div></div>' +
        '<span>' + fmt(g.items) + '</span>' +
        '<span>' + fmt(g.claims) + ' cl.</span>' +
        '<span>' + fmt(linkCount) + ' lnk</span></div>';
    }).join('');
    return headline(fileName(file), fmt((totals[file] || {}).items) + ' items · ' + fmt((totals[file] || {}).claims) + ' claims · ' + fmt(doc.sources || 0) + ' sources') +
      '<div class="atlas-ledger">' + rows + '</div>' +
      foot('Select any item kind to inspect typed outgoing and incoming links.', go('graph', 'All inputs'));
  }

  function viewKind(full) {
    const [file, kind] = full.split('/');
    const g = data[file] && data[file].groups && data[file].groups[kind];
    if (!g) return headline(full, 'Not found');
    const outLinks = (g.links || []).map(([rel, toFile, toKind, n]) =>
      '<div class="atlas-kind"><span>→ <code>' + esc(rel) + '</code></span>' +
      go(toFile + '/' + toKind, fileName(toFile) + ' · ' + noun(toKind) + ' (' + fmt(n) + ')') + '</div>'
    ).join('');
    const inLinks = links.filter((l) => l.to === full).map((l) => {
      const [fromFile, fromKind] = l.from.split('/');
      return '<div class="atlas-kind"><span>← <code>' + esc(l.attr) + '</code></span>' +
        go(l.from, fileName(fromFile) + ' · ' + noun(fromKind) + ' (' + fmt(l.n) + ')') + '</div>';
    }).join('');
    const waits = Object.entries(g.waiting || {}).map(([target, n]) =>
      '<div class="atlas-kind"><span>Waiting for <code>' + esc(target) + '</code></span><span class="atlas-tag">' + fmt(n) + ' unresolved</span></div>'
    ).join('');
    return headline(fileName(file) + ' · ' + noun(kind), fmt(g.items) + ' items · ' + fmt(g.claims) + ' claims · ' + fmt(g.citations) + ' citations') +
      (outLinks ? '<div class="atlas-small" style="margin:8px 0 4px">Outgoing links</div>' + outLinks : '') +
      (inLinks ? '<div class="atlas-small" style="margin:12px 0 4px">Incoming links</div>' + inLinks : '') +
      (waits ? '<div class="atlas-small" style="margin:12px 0 4px">Waiting links</div>' + waits : '') +
      (!outLinks && !inLinks && !waits ? '<p class="atlas-small">No explicit links on this kind yet.</p>' : '') +
      foot('Counts reflect the compiled checkout.', '<button type="button" class="btn btn-primary" data-mode="3d" data-focus-kind="' + esc(full) + '">Inspect in 3D' + chev() + '</button>', go(file, fileName(file)));
  }

  function viewWaits() {
    const rows = [];
    for (const [file, doc] of Object.entries(data)) {
      for (const [kind, g] of Object.entries(doc.groups || {})) {
        for (const [target, n] of Object.entries(g.waiting || {})) {
          rows.push(
            '<div class="atlas-kind"><span>' + go(file + '/' + kind, fileName(file) + ' · ' + noun(kind)) +
            ' waits for <code>' + esc(target) + '</code></span><span class="atlas-tag">' + fmt(n) + '</span></div>'
          );
        }
      }
    }
    return headline('Waiting links', fmt(total('waiting')) + ' unresolved across all inputs') +
      (rows.length ? rows.join('') : '<p class="atlas-small">All cross-input references resolved cleanly.</p>') +
      foot('Unresolved references are never dropped silently; they settle automatically once their target input is compiled.', go('graph', 'Knowledge graph'));
  }

  function renderSteps(stepList) {
    return '<div class="atlas-list">' + stepList.map((s) => {
      const gateText = s.gated_on && s.gated_on.length ? 'Gated on ' + s.gated_on.join(', ') : null;
      const badge = gateText || (s.status === 'built' ? 'Built' : s.status === 'part' ? 'Briefed' : s.status === 'next' ? 'Next' : 'Planned');
      return '<div class="atlas-step ' + esc(s.status || 'wait') + '">' +
        '<span class="atlas-stop" aria-hidden="true"></span>' +
        '<div><strong>' + esc(s.title) + '</strong>' +
        (s.detail ? '<div class="atlas-small">' + esc(s.detail) + '</div>' : '') + '</div>' +
        flag(badge, s.status || 'wait') +
      '</div>';
    }).join('') + '</div>';
  }

  function viewPlan() {
    const phases = snapshot.phases || [];
    const items = phases.map((p) => {
      const prog = phaseProgress(p);
      return '<div class="atlas-step ' + esc(prog.mode) + '">' +
        '<span class="atlas-stop" aria-hidden="true"></span>' +
        '<div><strong>' + esc(p.title) + '</strong>' +
        (p.summary ? '<div class="atlas-small">' + esc(p.summary) + '</div>' : '') + '</div>' +
        go('phase:' + p.id, prog.label) + '</div>';
    }).join('');
    return headline('Build plan', 'Phased execution from git truth to Hybrid Graph RAG') +
      renderOpenPrsStrip() +
      '<div class="atlas-stage">' + art('plan') + '<div class="atlas-list">' + items + '</div></div>' +
      foot('A brief or open PR never marks a step built; steps turn built only when registered inputs compile or land on main.', go('graph', 'Knowledge graph'));
  }

  function viewPhase(phaseId) {
    const phase = phaseById(phaseId);
    if (!phase) return viewPlan();
    return headline(phase.title, phase.summary || '') +
      renderSteps(phase.steps || []) +
      foot('Keep the map current in every branch and PR (docs/neural-graph.md).', go('plan', 'All phases'));
  }

  function viewStation(which) {
    if (which === 'model') return viewGraph();
    if (which === 'evidence') {
      return headline('Evidence & local artifacts', 'Photos, documents, logs, and notes stay outside git unless tracked') +
        '<div class="atlas-stage">' + art('evidence') +
        '<div><p class="atlas-small">Phase 2 catalogs local files by SHA-256 content hash without uploading anything to external services. Raw notes, contacts, and private files stay out of the map and out of git.</p>' +
        '<p class="atlas-small">See <code>docs/neural-graph.md</code> for the privacy boundary (N4 and N6).</p></div></div>' +
        foot('Read-only boundary enforced by system/neural/engine.py.', go('plan', 'Build plan'));
    }
    if (which === 'index') {
      const p = phaseById('phase-2') || phaseById('project-graphs');
      return p ? viewPhase(p.id) : viewPlan();
    }
    if (which === 'ask') {
      const p = phaseById('ask');
      if (p) return viewPhase(p.id);
      return headline('Ask · Glass-Box Hybrid RAG', 'Exact-word search + graph traversal (+ semantic embeddings when configured)') +
        '<div class="atlas-stage">' + art('ask') +
        '<div><p class="atlas-small">Every statement cites its compiled source. Unanswered questions return "Not in the graph" instead of guessing. In 3D Network, press <code>G</code> or click <b>Ask</b> to watch retrieval channels light up live.</p></div></div>' +
        foot('Read-only queries through one door (rule N5).', '<button type="button" class="btn btn-primary" data-mode="3d" data-open-ask="1">Open Glass-Box Ask in 3D' + chev() + '</button>', go('plan', 'Build plan'));
    }
    return viewMap();
  }

  function drawWires() {
    const canvas = view.querySelector('.atlas-canvas.atlas-flow');
    if (!canvas) return;
    const svg = canvas.querySelector('.atlas-wires');
    const bb = canvas.getBoundingClientRect(), width = bb.width;
    if (!width) return;
    const narrow = width < 570;
    svg.setAttribute('viewBox', '0 0 ' + width + ' ' + bb.height);
    const rect = (el) => {
      const b = el.getBoundingClientRect();
      return { l: b.left - bb.left, r: b.right - bb.left, t: b.top - bb.top, b: b.bottom - bb.top, x: b.left - bb.left + b.width / 2, y: b.top - bb.top + b.height / 2 };
    };
    const at = (id, sel = '') => rect(canvas.querySelector('[data-spot="' + id + '"]' + sel));
    let ink = ['a', 'b'].map((c) => '<marker id="n-head-' + c + '" markerWidth="9" markerHeight="10" refX="8" refY="5" markerUnits="userSpaceOnUse" orient="auto"><path d="M1 1L8 5 1 9" stroke="var(--' + c + ')" fill="none" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></marker>').join('');
    const line = (d, c = 'a', dashed = false) => {
      ink += '<path d="' + d + '" fill="none" stroke="var(--' + c + ')" stroke-width="1.65" stroke-linecap="round" marker-end="url(#n-head-' + c + ')" ' + (dashed ? 'stroke-dasharray="4 5"' : '') + '/>';
    };
    const askBox = at('ask', ' .atlas-art');
    for (const [start, via, c, dir] of [['model', 'graph', 'a', -1], ['evidence', 'index', 'b', 1]]) {
      const from = at(start, ' .atlas-art'), to = at(via, ' .atlas-art');
      if (narrow) {
        line('M' + from.x + ' ' + (at(start).b + 5) + 'V' + (to.t - 6), c, c === 'b');
        const y = at(via).b + 6, endX = askBox.x + dir * 29;
        line('M' + to.x + ' ' + y + ' C' + to.x + ' ' + (y + 22) + ' ' + endX + ' ' + (askBox.t - 26) + ' ' + endX + ' ' + (askBox.t - 3), c, true);
      } else {
        line('M' + (from.r + 4) + ' ' + from.y + 'L' + (to.l - 5) + ' ' + to.y, c, c === 'b');
        const x = to.r + 4, y = to.y, tx = askBox.l - 4, ty = askBox.y + dir * 14, xm = (x + tx) / 2;
        line('M' + x + ' ' + y + ' C' + (xm + 12) + ' ' + y + ' ' + (xm - 12) + ' ' + ty + ' ' + tx + ' ' + ty, c, true);
      }
    }
    svg.innerHTML = ink;
  }

  function renderAtlas() {
    if (!snapshot) return;
    const cur = state.path[state.path.length - 1] || 'map';
    if (cur === 'map') {
      head.innerHTML = '<h1 id="atlas-title">' + esc(snapshot.title) + '</h1>';
    } else {
      head.innerHTML =
        '<button type="button" class="btn btn-home" data-nav="home">Map home</button>' +
        '<button type="button" class="btn" data-nav="back">' + chev(-1) + 'Back</button>' +
        '<span class="atlas-tag">' + esc(snapshot.title) + '</span>';
    }
    if (cur === 'map') view.innerHTML = viewMap();
    else if (cur === 'harvest') view.innerHTML = viewHarvest();
    else if (cur === 'graph') view.innerHTML = viewGraph();
    else if (cur === 'waits') view.innerHTML = viewWaits();
    else if (cur === 'plan') view.innerHTML = viewPlan();
    else if (cur.startsWith('phase:')) view.innerHTML = viewPhase(cur.slice(6));
    else if (['model', 'evidence', 'index', 'ask'].includes(cur)) view.innerHTML = viewStation(cur);
    else if (cur.includes('/')) view.innerHTML = viewKind(cur);
    else if (data[cur]) view.innerHTML = viewSource(cur);
    else view.innerHTML = viewMap();

    requestAnimationFrame(drawWires);
    notice.textContent = 'Viewing ' + cur;
  }

  function setMode(nextMode, focusKind, openAsk) {
    state.mode = nextMode === '3d' ? '3d' : 'atlas';
    document.body.classList.toggle('mode-3d', state.mode === '3d');
    root.hidden = state.mode === '3d';
    document.querySelectorAll('.mode-switch [data-mode]').forEach((b) => {
      b.setAttribute('aria-pressed', String(b.dataset.mode === state.mode));
    });
    if (window.location.hash !== (state.mode === '3d' ? '#3d' : '')) {
      try { history.replaceState(null, '', state.mode === '3d' ? '#3d' : window.location.pathname + window.location.search); } catch {}
    }
    if (window.Neural3D) {
      const expectedTarget = state.target;
      window.Neural3D.setActive(state.mode === '3d').then(() => {
        if (state.mode === '3d' && state.target === expectedTarget) {
          if (focusKind) window.Neural3D.setLevel(2, { focusId: focusKind });
          if (openAsk && typeof window.Neural3D.openAsk === 'function') window.Neural3D.openAsk();
        }
      });
    }
    if (state.mode === 'atlas') renderAtlas();
  }

  // ---- Data loading (offline bundle OR live /api/*) ----
  const staticBundle = window.__NEURAL_BUNDLE__ || null;

  async function fetchJson(url, opts) {
    const res = await fetch(url, Object.assign({ cache: 'no-store' }, opts || {}));
    const body = await res.json().catch(() => ({ ok: false, error: 'HTTP ' + res.status }));
    if (!res.ok) {
      const err = new Error((body && (body.message || body.error)) || ('HTTP ' + res.status));
      err.status = res.status;
      err.payload = body;
      throw err;
    }
    return body;
  }

  async function fetchTargets() {
    if (staticBundle && Array.isArray(staticBundle.targets)) return staticBundle.targets;
    const payload = await fetchJson('/api/targets');
    return payload.targets || [];
  }

  async function fetchStatus(targetId) {
    if (staticBundle && staticBundle.data && staticBundle.data[targetId]) return staticBundle.data[targetId].status;
    return fetchJson('/api/status?target=' + encodeURIComponent(targetId));
  }

  async function fetchGraph(targetId) {
    if (staticBundle && staticBundle.data && staticBundle.data[targetId]) return staticBundle.data[targetId].graph;
    return fetchJson('/api/graph?target=' + encodeURIComponent(targetId));
  }

  const liveServices = {
    isStatic: () => !!staticBundle,
    fetchGraph,
    fetchDiff: (targetId, mode) => staticBundle
      ? Promise.resolve(null)
      : fetchJson('/api/diff?target=' + encodeURIComponent(targetId) + '&mode=' + encodeURIComponent(mode || 'latest')),
    fetchLiveState: (targetId) => staticBundle
      ? Promise.resolve({ ok: true, available: false })
      : fetchJson('/api/live/state?target=' + encodeURIComponent(targetId)).catch(() => ({ ok: true, available: false })),
    fetchLive: (targetId) => staticBundle
      ? Promise.resolve({ ok: false, active: {} })
      : fetchJson('/api/live?target=' + encodeURIComponent(targetId)),
    fetchAskState: (targetId) => staticBundle
      ? Promise.resolve({ ok: true, available: false })
      : fetchJson('/api/ask/state?target=' + encodeURIComponent(targetId)).catch(() => ({ ok: true, available: false })),
    runAsk: (targetId, question, signal) => staticBundle
      ? Promise.reject(new Error('Ask requires the live loopback server.'))
      : fetchJson('/api/ask', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ target: targetId, question }),
          signal,
        }),
    fetchCandState: (targetId) => staticBundle
      ? Promise.resolve({ ok: true, any: false, can_decide: false })
      : fetchJson('/api/candidates/state?target=' + encodeURIComponent(targetId)).catch(() => ({ ok: true, any: false, can_decide: false })),
    fetchCandidates: (targetId) => staticBundle
      ? Promise.resolve({ ok: true, candidates: [] })
      : fetchJson('/api/candidates?target=' + encodeURIComponent(targetId)),
    decideCandidate: (targetId, candidateId, decision, note) => staticBundle
      ? Promise.reject(new Error('Decisions require the live loopback server. Nothing was saved.'))
      : fetchJson('/api/candidates/decision', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ target: targetId, candidate_id: candidateId, decision, note }),
        }),
  };

  function renderTargetSelect() {
    targetSelect.replaceChildren();
    for (const t of targets) {
      const opt = document.createElement('option');
      opt.value = t.id;
      opt.textContent = t.title;
      opt.selected = t.id === state.target;
      targetSelect.append(opt);
    }
  }

  let loadSeq = 0;
  async function loadTarget(targetId, quiet) {
    const seq = ++loadSeq;
    if (!quiet) {
      refreshBtn.disabled = true;
      fresh.removeAttribute('data-warn');
      fresh.textContent = 'Refreshing…';
    }
    try {
      const statusDoc = await fetchStatus(targetId);
      if (seq !== loadSeq) return;
      const preloadedNet = staticBundle && staticBundle.data && staticBundle.data[targetId]
        ? staticBundle.data[targetId].graph
        : null;
      state.target = statusDoc.target || targetId;
      loadSnapshot(statusDoc);
      lastOkAt = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
      document.title = statusDoc.title + ' · Neural Map';
      fresh.removeAttribute('data-warn');
      fresh.textContent = (statusDoc.revision || 'local') +
        (statusDoc.dirty ? ' (uncommitted edits)' : '') +
        ' · ' + stats() +
        (staticBundle ? ' · offline bundle' : ' · ' + lastOkAt);
      metaBar.innerHTML = '<b>' + esc(statusDoc.title) + '</b><span>' + esc(inputCounts()) + '</span><span>Read-only local projection · Git stays the truth</span>';
      if (window.Neural3D) {
        window.Neural3D.setLoader(fetchGraph);
        if (typeof window.Neural3D.setServices === 'function') window.Neural3D.setServices(liveServices);
        window.Neural3D.setSnapshot(statusDoc, preloadedNet);
      }
      if (state.mode === 'atlas') renderAtlas();
    } catch (err) {
      if (seq !== loadSeq) return;
      fresh.setAttribute('data-warn', '1');
      fresh.textContent = (lastOkAt ? 'Stale (last ok ' + lastOkAt + ') · ' : 'Could not load graph (') +
        (err && err.message ? err.message : 'error') + (lastOkAt ? '' : ')');
    } finally {
      if (seq === loadSeq) refreshBtn.disabled = false;
    }
  }

  function schedulePoll() {
    if (staticBundle) return;
    if (pollTimer) clearInterval(pollTimer);
    pollTimer = setInterval(() => {
      if (!document.hidden) loadTarget(state.target, true);
    }, POLL_MS);
  }

  document.addEventListener('visibilitychange', () => {
    if (!staticBundle && !document.hidden && snapshot) {
      loadTarget(state.target, true);
    }
  });

  document.addEventListener('click', (e) => {
    const modeBtn = e.target.closest('[data-mode]');
    if (modeBtn) {
      setMode(modeBtn.dataset.mode, modeBtn.dataset.focusKind || null, modeBtn.dataset.openAsk === '1');
      return;
    }
    const nav = e.target.closest('[data-nav]');
    if (nav) {
      if (nav.dataset.nav === 'home') state.path = ['map'];
      else if (nav.dataset.nav === 'back' && state.path.length > 1) state.path.pop();
      renderAtlas();
      return;
    }
    const goEl = e.target.closest('[data-go]');
    if (goEl && root.contains(goEl)) {
      const next = goEl.dataset.go;
      if (valid.has(next) && state.path[state.path.length - 1] !== next) {
        state.path.push(next);
        renderAtlas();
      }
    }
  });

  window.addEventListener('keydown', (e) => {
    if (state.mode === 'atlas' && e.key === 'Escape' && state.path.length > 1) {
      state.path.pop();
      renderAtlas();
    }
  });
  window.addEventListener('resize', () => { if (state.mode === 'atlas') drawWires(); });
  refreshBtn.addEventListener('click', () => loadTarget(state.target, false));
  targetSelect.addEventListener('change', () => {
    state.path = ['map'];
    loadTarget(targetSelect.value, false);
  });

  window.__neuralAtlas = {
    openAtlas(id) {
      if (valid.has(id)) {
        state.path = id === 'map' ? ['map'] : ['map', 'graph', id];
      } else {
        state.path = ['map', 'graph'];
      }
      setMode('atlas');
    },
    state: () => ({ target: state.target, mode: state.mode, path: [...state.path] }),
  };

  async function init() {
    try {
      targets = await fetchTargets();
      const params = new URLSearchParams(window.location.search);
      const requested = params.get('target');
      if (requested && targets.some((t) => t.id === requested)) state.target = requested;
      else if (targets.length) state.target = targets[0].id;
      renderTargetSelect();
      await loadTarget(state.target, false);
      schedulePoll();
      if (window.location.hash === '#3d') setMode('3d');
    } catch (err) {
      fresh.setAttribute('data-warn', '1');
      fresh.textContent = 'Failed to initialize neural map (' + (err && err.message ? err.message : 'error') + ')';
    }
  }

  init();
})();
