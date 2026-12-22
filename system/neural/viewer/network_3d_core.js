/* Pure, data-driven 3D neural knowledge-graph builder, layout engine, and path/search queries.
   Shared by the browser 3D view (window.Neural3DCore) and Node tests (module.exports).
   Zero hardcoded domain names: reads domains, labels, and seed kinds from the snapshot/network. */
(function (root) {
  'use strict';

  const DEFAULT_PALETTE = [
    '#77baff', '#6fd6b4', '#a995ff', '#e0a16b', '#ec8d8d', '#55cce8', '#d9cf6a',
  ];

  const pretty = (s) => String(s || '').replaceAll('_', ' ').replace(/^./, (c) => c.toUpperCase());

  function hash32(str) {
    let h = 2166136261 >>> 0;
    const s = String(str || '');
    for (let i = 0; i < s.length; i++) {
      h ^= s.charCodeAt(i);
      h = Math.imul(h, 16777619);
    }
    return h >>> 0;
  }

  function hexToRgb(hex) {
    const clean = /^#[0-9a-fA-F]{6}$/.test(hex || '') ? hex : '#c6bfb4';
    const v = parseInt(clean.slice(1), 16);
    return [(v >> 16) & 255, (v >> 8) & 255, v & 255];
  }

  function fibPoint(i, n, radius, seedOffset) {
    if (n <= 1) return [0, 0, 0];
    const ga = 2.399963229728653;
    const y = 1 - (2 * (i + 0.5)) / n;
    const r = Math.sqrt(Math.max(0, 1 - y * y));
    const theta = ga * i + (seedOffset || 0);
    return [Math.cos(theta) * r * radius, y * radius, Math.sin(theta) * r * radius];
  }

  // Derive domain colors, labels, layers, and angles purely from snapshot + network metadata.
  function makeRegistry(snapshot, networkData) {
    const rawDomains = Object.assign(
      {},
      (networkData && networkData.domains) || {},
      (snapshot && snapshot.domains) || {}
    );
    const inputDomains = Object.assign(
      {},
      (networkData && networkData.input_domains) || {},
      (snapshot && snapshot.input_domains) || {}
    );
    const moduleNames = Object.assign(
      {},
      (networkData && networkData.module_names) || {},
      (snapshot && snapshot.module_names) || {}
    );
    const kindLabels = Object.assign(
      {},
      (networkData && networkData.kind_labels) || {},
      (snapshot && snapshot.kind_labels) || {}
    );
    const seedKinds = new Set([
      ...((snapshot && snapshot.seed_kinds) || []),
      ...((networkData && networkData.seed_kinds) || []),
    ]);
    const contextKinds = new Set([
      ...((snapshot && snapshot.context_kinds) || []),
      ...((networkData && networkData.context_kinds) || []),
    ]);

    const domains = {};
    const rawKeys = Object.keys(rawDomains);
    rawKeys.forEach((k, idx) => {
      const spec = rawDomains[k] || {};
      domains[k] = {
        label: spec.label || pretty(k),
        description: spec.description || '',
        color: /^#[0-9a-fA-F]{6}$/.test(spec.color || '') ? spec.color : DEFAULT_PALETTE[idx % DEFAULT_PALETTE.length],
        layer: typeof spec.layer === 'number' ? spec.layer : Math.min(idx, 4),
        angle: typeof spec.angle === 'number' ? spec.angle : (idx / Math.max(rawKeys.length, 1)) * Math.PI * 2,
      };
    });

    // Auto-assign domains for inputs present in snapshot/network if not explicitly declared.
    const allInputs = new Set([
      ...Object.keys((snapshot && snapshot.graph) || {}),
      ...((networkData && networkData.inputs) || []),
    ]);
    let autoIdx = Object.keys(domains).filter((k) => k !== 'waiting' && k !== 'other').length;
    for (const inp of allInputs) {
      if (!Object.hasOwn(inputDomains, inp)) {
        inputDomains[inp] = Object.keys(rawDomains).length ? 'other' : inp;
      }
      const dom = inputDomains[inp];
      if (!Object.hasOwn(domains, dom) && dom !== 'waiting' && dom !== 'other') {
        domains[dom] = {
          label: moduleNames[inp] || pretty(dom),
          description: '',
          color: DEFAULT_PALETTE[autoIdx % DEFAULT_PALETTE.length],
          layer: Math.min(autoIdx, 4),
          angle: (autoIdx / Math.max(allInputs.size, 1)) * Math.PI * 2,
        };
        autoIdx++;
      }
    }

    if (!domains.waiting) {
      domains.waiting = {
        label: 'Waiting targets',
        description: 'References with no matching compiled record yet',
        color: '#f0b35e',
        layer: 5,
        angle: 0.5,
      };
    }
    if (!domains.other) {
      domains.other = {
        label: 'Other inputs',
        description: 'Inputs without a named domain group',
        color: '#c6bfb4',
        layer: 2,
        angle: 3.0,
      };
    }

    const domainOrder = Object.keys(domains).filter((k) => k !== 'waiting' && k !== 'other');
    const centerDomain = domainOrder[0] || 'other';

    return {
      domains,
      centerDomain,
      inputDomains,
      moduleNames,
      kindLabels,
      seedKinds,
      contextKinds,
      inputLabel: (id) => (Object.hasOwn(moduleNames, id) ? moduleNames[id] : pretty(id)),
      kindLabel: (k) => (Object.hasOwn(kindLabels, k) ? kindLabels[k] : pretty(k)),
      domainOf: (inp) => (Object.hasOwn(inputDomains, inp) && domains[inputDomains[inp]] ? inputDomains[inp] : 'other'),
      domainColor: (dom) => (domains[dom] ? domains[dom].color : domains.other.color),
    };
  }

  function defaultOptions(partial, reg) {
    const opts = Object.assign({
      level: 2,
      detail: false,
      layout: 'force',
      domains: null,
      showCross: true,
      showInternal: true,
      showHierarchy: true,
      showWaiting: true,
      expandedKinds: null,
      expandedItems: null,
    }, partial || {});
    if (!(opts.domains instanceof Set)) {
      opts.domains = opts.domains ? new Set(opts.domains) : new Set(Object.keys(reg.domains));
    }
    opts.expandedKinds = opts.expandedKinds instanceof Set ? opts.expandedKinds : new Set(opts.expandedKinds || []);
    opts.expandedItems = opts.expandedItems instanceof Set ? opts.expandedItems : new Set(opts.expandedItems || []);
    return opts;
  }

  function relaxForce3D(nodes, edges, reg, iterations) {
    const n = nodes.length;
    if (!n) return;
    const pos = new Float32Array(n * 3);
    const vel = new Float32Array(n * 3);
    const domainCenters = {};
    for (const [k, d] of Object.entries(reg.domains)) {
      const rad = k === reg.centerDomain ? 18 : k === 'waiting' ? 92 : 76;
      const y = k === 'waiting' ? 68 : (d.layer - 2) * 18;
      domainCenters[k] = [Math.cos(d.angle) * rad, y, Math.sin(d.angle) * rad];
    }

    const byDom = new Map();
    for (let i = 0; i < n; i++) {
      const dom = nodes[i].domain;
      if (!byDom.has(dom)) byDom.set(dom, []);
      byDom.get(dom).push(i);
    }
    for (const [dom, list] of byDom.entries()) {
      const c = domainCenters[dom] || [0, 0, 0];
      const spread = Math.min(44, 14 + Math.sqrt(list.length) * 9);
      for (let j = 0; j < list.length; j++) {
        const idx = list[j];
        const off = fibPoint(j, list.length, spread, (hash32(nodes[idx].id) % 628) / 100);
        pos[idx * 3] = c[0] + off[0];
        pos[idx * 3 + 1] = c[1] + off[1];
        pos[idx * 3 + 2] = c[2] + off[2];
      }
    }

    const repulse = n <= 25 ? 2800 : 1450;
    const springK = 0.016;
    const idealLen = n <= 25 ? 64 : 36;
    const domPull = 0.022;
    const centerPull = 0.004;
    const damp = 0.82;
    const steps = iterations || (n <= 30 ? 90 : 75);

    for (let it = 0; it < steps; it++) {
      const cool = 1 - (it / steps) * 0.65;
      for (let i = 0; i < n; i++) {
        const ix = pos[i * 3], iy = pos[i * 3 + 1], iz = pos[i * 3 + 2];
        for (let j = i + 1; j < n; j++) {
          const dx = ix - pos[j * 3];
          const dy = iy - pos[j * 3 + 1];
          const dz = iz - pos[j * 3 + 2];
          const d2 = dx * dx + dy * dy + dz * dz + 16;
          const inv = (repulse / d2) * (1 / Math.sqrt(d2));
          const fx = dx * inv, fy = dy * inv, fz = dz * inv;
          vel[i * 3] += fx; vel[i * 3 + 1] += fy; vel[i * 3 + 2] += fz;
          vel[j * 3] -= fx; vel[j * 3 + 1] -= fy; vel[j * 3 + 2] -= fz;
        }
      }
      for (let e = 0; e < edges.length; e++) {
        const ed = edges[e];
        const a = ed.src, b = ed.dst;
        if (a === b) continue;
        const dx = pos[b * 3] - pos[a * 3];
        const dy = pos[b * 3 + 1] - pos[a * 3 + 1];
        const dz = pos[b * 3 + 2] - pos[a * 3 + 2];
        const dist = Math.sqrt(dx * dx + dy * dy + dz * dz) || 0.001;
        const target = ed.cross ? idealLen * 1.35 : idealLen * 0.72;
        const weight = Math.min(2.6, 0.7 + Math.log2((ed.weight || 1) + 1) * 0.35);
        const f = ((dist - target) * springK * weight) / dist;
        const fx = dx * f, fy = dy * f, fz = dz * f;
        vel[a * 3] += fx; vel[a * 3 + 1] += fy; vel[a * 3 + 2] += fz;
        vel[b * 3] -= fx; vel[b * 3 + 1] -= fy; vel[b * 3 + 2] -= fz;
      }
      for (let i = 0; i < n; i++) {
        const c = domainCenters[nodes[i].domain] || [0, 0, 0];
        vel[i * 3] += (c[0] - pos[i * 3]) * domPull - pos[i * 3] * centerPull;
        vel[i * 3 + 1] += (c[1] - pos[i * 3 + 1]) * domPull - pos[i * 3 + 1] * centerPull;
        vel[i * 3 + 2] += (c[2] - pos[i * 3 + 2]) * domPull - pos[i * 3 + 2] * centerPull;
        vel[i * 3] *= damp; vel[i * 3 + 1] *= damp; vel[i * 3 + 2] *= damp;
        const mag = Math.hypot(vel[i * 3], vel[i * 3 + 1], vel[i * 3 + 2]);
        if (mag > 0.001) {
          const s = Math.min(mag, 14 * cool) / mag;
          pos[i * 3] += vel[i * 3] * s;
          pos[i * 3 + 1] += vel[i * 3 + 1] * s;
          pos[i * 3 + 2] += vel[i * 3 + 2] * s;
        }
      }
    }

    let cx = 0, cy = 0, cz = 0;
    for (let i = 0; i < n; i++) { cx += pos[i * 3]; cy += pos[i * 3 + 1]; cz += pos[i * 3 + 2]; }
    cx /= n; cy /= n; cz /= n;
    for (let i = 0; i < n; i++) {
      nodes[i].x = pos[i * 3] - cx;
      nodes[i].y = pos[i * 3 + 1] - cy;
      nodes[i].z = pos[i * 3 + 2] - cz;
    }
  }

  function applyGalaxyLayout(nodes, reg) {
    const byDom = new Map();
    for (const node of nodes) {
      if (!byDom.has(node.domain)) byDom.set(node.domain, []);
      byDom.get(node.domain).push(node);
    }
    for (const [dom, list] of byDom.entries()) {
      const spec = reg.domains[dom] || reg.domains.other;
      const isCenter = dom === reg.centerDomain;
      const ringR = isCenter ? 26 : dom === 'waiting' ? 24 : 94;
      const baseY = dom === 'waiting' ? 90 : isCenter ? 0 : (spec.layer - 2) * 20;
      const cx = isCenter || dom === 'waiting' ? 0 : Math.cos(spec.angle) * ringR;
      const cz = isCenter || dom === 'waiting' ? 0 : Math.sin(spec.angle) * ringR;
      const localR = isCenter ? 32 : Math.min(42, 12 + Math.sqrt(list.length) * 8);
      for (let i = 0; i < list.length; i++) {
        const off = fibPoint(i, list.length, localR, spec.angle);
        list[i].x = cx + off[0];
        list[i].y = baseY + off[1] * 0.72;
        list[i].z = cz + off[2];
      }
    }
  }

  function applyLayerLayout(nodes, reg) {
    const byLayer = new Map();
    for (const node of nodes) {
      const layer = (reg.domains[node.domain] || reg.domains.other).layer;
      if (!byLayer.has(layer)) byLayer.set(layer, []);
      byLayer.get(layer).push(node);
    }
    const layers = [...byLayer.keys()].sort((a, b) => a - b);
    const mid = (layers.length - 1) / 2;
    layers.forEach((layer, li) => {
      const list = byLayer.get(layer);
      list.sort((a, b) => (a.input || '').localeCompare(b.input || '') || b.items - a.items || a.id.localeCompare(b.id));
      const x = (li - mid) * 64;
      const cols = Math.max(1, Math.ceil(Math.sqrt(list.length)));
      const rows = Math.ceil(list.length / cols);
      const spacingY = Math.min(28, 175 / Math.max(rows, 1));
      const spacingZ = Math.min(34, 210 / Math.max(cols, 1));
      for (let i = 0; i < list.length; i++) {
        const r = Math.floor(i / cols), c = i % cols;
        const arc = ((r - (rows - 1) / 2) / Math.max(rows, 1)) * 12;
        list[i].x = x + Math.cos(c * 0.7) * 5;
        list[i].y = ((rows - 1) / 2 - r) * spacingY;
        list[i].z = (c - (cols - 1) / 2) * spacingZ + arc * 0.25;
      }
    });
  }

  function layoutMacroNodes(nodes, edges, mode, reg) {
    if (mode === 'galaxy') applyGalaxyLayout(nodes, reg);
    else if (mode === 'layers') applyLayerLayout(nodes, reg);
    else relaxForce3D(nodes, edges, reg);
  }

  function buildLevel1(snapshot, reg, opts) {
    const graph = snapshot && snapshot.graph;
    if (!graph) return emptyGraph(1, opts, reg);
    const nodes = [];
    const indexById = new Map();
    let totalWaiting = 0;
    const waitByInput = new Map();

    for (const [file, doc] of Object.entries(graph)) {
      const dom = reg.domainOf(file);
      let items = 0, claims = 0, cites = 0, waits = 0, hasContext = false;
      const kindsList = Object.keys(doc.groups || {});
      for (const [kind, g] of Object.entries(doc.groups || {})) {
        if (reg.contextKinds.has(kind)) hasContext = true;
        items += g.items || 0;
        claims += g.claims || 0;
        cites += g.citations || 0;
        for (const n of Object.values(g.waiting || {})) waits += n;
      }
      totalWaiting += waits;
      if (waits) waitByInput.set(file, waits);
      if (!opts.domains.has(dom)) continue;
      indexById.set(file, nodes.length);
      const col = reg.domainColor(dom);
      nodes.push({
        id: file,
        tier: 'source',
        input: file,
        kind: null,
        domain: dom,
        color: col,
        rgb: hexToRgb(col),
        label: reg.inputLabel(file),
        sub: kindsList.length + ' kinds · ' + items.toLocaleString('en-US') + ' items',
        items,
        claims,
        citations: cites,
        sources: doc.sources || 0,
        waitingCount: waits,
        atlasId: file,
        size: 8.5 + Math.log2(items + 2) * 1.45,
        flags: hasContext ? 1 : 0,
        x: 0, y: 0, z: 0,
      });
    }

    if (opts.showWaiting && totalWaiting > 0 && opts.domains.has('waiting')) {
      indexById.set('waiting', nodes.length);
      const col = reg.domainColor('waiting');
      nodes.push({
        id: 'waiting',
        tier: 'waiting',
        input: 'waiting',
        kind: 'waiting',
        domain: 'waiting',
        color: col,
        rgb: hexToRgb(col),
        label: 'Waiting targets',
        sub: totalWaiting + ' unresolved links',
        items: totalWaiting,
        claims: 0,
        citations: 0,
        sources: 0,
        waitingCount: totalWaiting,
        atlasId: 'waits',
        size: 9 + Math.log2(totalWaiting + 2) * 1.3,
        flags: 0,
        x: 0, y: 0, z: 0,
      });
    }

    const pairMap = new Map();
    for (const [file, doc] of Object.entries(graph)) {
      const src = indexById.get(file);
      if (src === undefined) continue;
      for (const g of Object.values(doc.groups || {})) {
        for (const [rel, toFile, , count] of g.links || []) {
          const dst = indexById.get(toFile);
          if (dst === undefined) continue;
          const cross = src !== dst;
          if (cross && !opts.showCross) continue;
          if (!cross && (!opts.showInternal || !opts.detail)) continue;
          const key = src + '->' + dst;
          let entry = pairMap.get(key);
          if (!entry) {
            entry = { src, dst, weight: 0, cross, rels: new Map() };
            pairMap.set(key, entry);
          }
          entry.weight += count;
          entry.rels.set(rel, (entry.rels.get(rel) || 0) + count);
        }
      }
    }

    const edges = [];
    for (const e of pairMap.values()) {
      const topRels = [...e.rels.entries()].sort((a, b) => b[1] - a[1]);
      edges.push({
        src: e.src,
        dst: e.dst,
        rel: topRels.length === 1 ? topRels[0][0] : topRels.slice(0, 2).map((r) => r[0]).join(', ') + (topRels.length > 2 ? ' +' + (topRels.length - 2) : ''),
        relBreakdown: topRels,
        weight: e.weight,
        cross: e.cross,
        waiting: false,
        hierarchy: false,
      });
    }

    if (indexById.has('waiting')) {
      const wIdx = indexById.get('waiting');
      for (const [file, count] of waitByInput.entries()) {
        const src = indexById.get(file);
        if (src === undefined) continue;
        edges.push({
          src, dst: wIdx, rel: 'waiting', relBreakdown: [['waiting', count]],
          weight: count, cross: true, waiting: true, hierarchy: false,
        });
      }
    }

    layoutMacroNodes(nodes, edges, opts.layout, reg);
    return finalizeGraph(1, opts, nodes, edges, reg, {
      modeLabel: 'Level 1 · Sources',
      notice: snapshot.notice || null,
      sourceMode: 'live-status',
    });
  }

  function buildLevel2(snapshot, reg, opts) {
    const graph = snapshot && snapshot.graph;
    if (!graph) return emptyGraph(2, opts, reg);
    const nodes = [];
    const indexById = new Map();
    const waitingTargets = new Map();

    for (const [file, doc] of Object.entries(graph)) {
      const dom = reg.domainOf(file);
      if (!opts.domains.has(dom)) continue;
      for (const [kind, g] of Object.entries(doc.groups || {})) {
        const id = file + '/' + kind;
        let waits = 0;
        for (const [target, n] of Object.entries(g.waiting || {})) {
          waits += n;
          waitingTargets.set(target, (waitingTargets.get(target) || 0) + n);
        }
        indexById.set(id, nodes.length);
        const col = reg.domainColor(dom);
        nodes.push({
          id,
          tier: 'kind',
          input: file,
          kind,
          domain: dom,
          color: col,
          rgb: hexToRgb(col),
          label: kind === 'file' ? reg.inputLabel(file) + ' (source)' : reg.kindLabel(kind),
          sub: reg.inputLabel(file) + ' · ' + (g.items || 0).toLocaleString('en-US') + ' items',
          items: g.items || 0,
          claims: g.claims || 0,
          citations: g.citations || 0,
          sources: kind === 'file' ? (doc.sources || 0) : 0,
          waitingCount: waits,
          atlasId: id,
          size: 4.8 + Math.log2((g.items || 0) + 2) * 1.25,
          flags: reg.contextKinds.has(kind) ? 1 : 0,
          x: 0, y: 0, z: 0,
        });
      }
    }

    if (opts.showWaiting && opts.domains.has('waiting')) {
      for (const [target, count] of waitingTargets.entries()) {
        const id = 'waiting/' + target;
        indexById.set(id, nodes.length);
        const col = reg.domainColor('waiting');
        nodes.push({
          id,
          tier: 'waiting',
          input: 'waiting',
          kind: target,
          domain: 'waiting',
          color: col,
          rgb: hexToRgb(col),
          label: 'Waiting: ' + pretty(target),
          sub: count + ' unresolved',
          items: count,
          claims: 0,
          citations: 0,
          sources: 0,
          waitingCount: count,
          atlasId: 'waits',
          size: 5.5 + Math.log2(count + 2) * 1.1,
          flags: 0,
          x: 0, y: 0, z: 0,
        });
      }
    }

    const edges = [];
    for (const [file, doc] of Object.entries(graph)) {
      for (const [kind, g] of Object.entries(doc.groups || {})) {
        const src = indexById.get(file + '/' + kind);
        if (src === undefined) continue;
        if (opts.detail) {
          for (const [rel, toFile, toKind, count] of g.links || []) {
            const dst = indexById.get(toFile + '/' + toKind);
            if (dst === undefined) continue;
            const cross = file !== toFile;
            if (cross && !opts.showCross) continue;
            if (!cross && !opts.showInternal) continue;
            edges.push({
              src, dst, rel, relBreakdown: [[rel, count]],
              weight: count, cross, waiting: false, hierarchy: false,
            });
          }
        } else {
          const bundled = new Map();
          for (const [rel, toFile, toKind, count] of g.links || []) {
            const dst = indexById.get(toFile + '/' + toKind);
            if (dst === undefined) continue;
            const cross = file !== toFile;
            if (cross && !opts.showCross) continue;
            if (!cross && !opts.showInternal) continue;
            let b = bundled.get(dst);
            if (!b) {
              b = { src, dst, weight: 0, cross, rels: new Map() };
              bundled.set(dst, b);
            }
            b.weight += count;
            b.rels.set(rel, (b.rels.get(rel) || 0) + count);
          }
          for (const b of bundled.values()) {
            const top = [...b.rels.entries()].sort((a, z) => z[1] - a[1]);
            edges.push({
              src: b.src, dst: b.dst,
              rel: top.length === 1 ? top[0][0] : top[0][0] + ' +' + (top.length - 1),
              relBreakdown: top, weight: b.weight, cross: b.cross,
              waiting: false, hierarchy: false,
            });
          }
        }
        if (opts.showWaiting && opts.domains.has('waiting')) {
          for (const [target, count] of Object.entries(g.waiting || {})) {
            const dst = indexById.get('waiting/' + target);
            if (dst === undefined) continue;
            edges.push({
              src, dst, rel: 'waiting:' + target, relBreakdown: [[target, count]],
              weight: count, cross: true, waiting: true, hierarchy: false,
            });
          }
        }
      }
    }

    layoutMacroNodes(nodes, edges, opts.layout, reg);
    return finalizeGraph(2, opts, nodes, edges, reg, {
      modeLabel: opts.detail ? 'Level 2 · All typed pathways' : 'Level 2 · Schema kinds',
      notice: snapshot.notice || null,
      sourceMode: 'live-status',
    });
  }

  function buildLevel3(snapshot, networkData, reg, opts) {
    if (!networkData || !Array.isArray(networkData.nodes) || !networkData.nodes.length) {
      return buildLevel2(snapshot, reg, opts);
    }

    const rawInputs = networkData.inputs;
    const rawKinds = networkData.kinds;
    const rawRels = networkData.rels;
    const rawNodes = networkData.nodes;
    const rawEdges = networkData.edges;
    const rawWaits = networkData.waiting || [];

    const kindKeys = rawKinds.map(([fi, k]) => rawInputs[fi] + '/' + k);
    const kindCounts = new Int32Array(rawKinds.length);
    for (let i = 0; i < rawNodes.length; i++) kindCounts[rawNodes[i][1]]++;

    const centroidNodes = rawKinds.map(([fi, k], ki) => {
      const inp = rawInputs[fi];
      return {
        id: kindKeys[ki],
        input: inp,
        kind: k,
        domain: reg.domainOf(inp),
        items: kindCounts[ki],
        x: 0, y: 0, z: 0,
      };
    });
    const centroidEdgeMap = new Map();
    for (let i = 0; i < rawEdges.length; i++) {
      const [s, d] = rawEdges[i];
      const ks = rawNodes[s][1], kd = rawNodes[d][1];
      if (ks === kd) continue;
      const key = ks + ':' + kd;
      let e = centroidEdgeMap.get(key);
      if (!e) { e = { src: ks, dst: kd, weight: 0, cross: rawKinds[ks][0] !== rawKinds[kd][0] }; centroidEdgeMap.set(key, e); }
      e.weight++;
    }
    layoutMacroNodes(centroidNodes, [...centroidEdgeMap.values()], opts.layout, reg);
    const lobeSpreadScale = opts.detail ? 1.55 : 1.28;
    for (const c of centroidNodes) {
      c.x *= lobeSpreadScale;
      c.y *= lobeSpreadScale;
      c.z *= lobeSpreadScale;
    }

    const rawVisible = new Uint8Array(rawNodes.length);
    const activeExpandedKinds = new Set(opts.expandedKinds);
    if (!opts.detail && activeExpandedKinds.size === 0) {
      for (const k of kindKeys) {
        if (reg.seedKinds.has(k)) activeExpandedKinds.add(k);
      }
      if (activeExpandedKinds.size === 0 || rawNodes.length <= 120) {
        for (const k of kindKeys) activeExpandedKinds.add(k);
      }
    }

    const rawIdByIdx = rawNodes.map((n) => 'n:' + n[0]);
    for (let i = 0; i < rawNodes.length; i++) {
      const ki = rawNodes[i][1];
      const inp = rawInputs[rawKinds[ki][0]];
      if (!opts.domains.has(reg.domainOf(inp))) continue;
      if (opts.detail || activeExpandedKinds.has(kindKeys[ki]) || opts.expandedItems.has(rawIdByIdx[i])) {
        rawVisible[i] = 1;
      }
    }

    const nodes = [];
    const rawToOut = new Int32Array(rawNodes.length).fill(-1);
    const kindAnchorOut = new Int32Array(rawKinds.length).fill(-1);

    const visibleByKind = Array.from({ length: rawKinds.length }, () => []);
    for (let i = 0; i < rawNodes.length; i++) {
      if (rawVisible[i]) visibleByKind[rawNodes[i][1]].push(i);
    }

    const pullX = new Float32Array(rawNodes.length);
    const pullY = new Float32Array(rawNodes.length);
    const pullZ = new Float32Array(rawNodes.length);
    const pullN = new Int32Array(rawNodes.length);
    for (let i = 0; i < rawEdges.length; i++) {
      const [s, d] = rawEdges[i];
      const ks = rawNodes[s][1], kd = rawNodes[d][1];
      if (ks === kd) continue;
      if (rawVisible[s]) {
        pullX[s] += centroidNodes[kd].x - centroidNodes[ks].x;
        pullY[s] += centroidNodes[kd].y - centroidNodes[ks].y;
        pullZ[s] += centroidNodes[kd].z - centroidNodes[ks].z;
        pullN[s]++;
      }
      if (rawVisible[d]) {
        pullX[d] += centroidNodes[ks].x - centroidNodes[kd].x;
        pullY[d] += centroidNodes[ks].y - centroidNodes[kd].y;
        pullZ[d] += centroidNodes[ks].z - centroidNodes[kd].z;
        pullN[d]++;
      }
    }

    const degreeCount = new Int32Array(rawNodes.length);
    for (let i = 0; i < rawEdges.length; i++) {
      degreeCount[rawEdges[i][0]]++;
      degreeCount[rawEdges[i][1]]++;
    }

    for (let ki = 0; ki < rawKinds.length; ki++) {
      const [fi, kind] = rawKinds[ki];
      const inp = rawInputs[fi];
      const dom = reg.domainOf(inp);
      if (!opts.domains.has(dom)) continue;
      const col = reg.domainColor(dom);
      const rgb = hexToRgb(col);
      const center = centroidNodes[ki];
      const list = visibleByKind[ki];

      if (list.length > 0) {
        const lobeR = Math.min(46, 5 + Math.pow(list.length, 0.42) * 3.8);
        for (let j = 0; j < list.length; j++) {
          const ri = list[j];
          const [hash16, , label, claims, cites, flags] = rawNodes[ri];
          const off = fibPoint(j, list.length, lobeR * (0.45 + 0.55 * ((j % 7) / 6)), (hash32(hash16) % 628) / 100);
          let px = center.x + off[0], py = center.y + off[1], pz = center.z + off[2];
          if (pullN[ri] > 0) {
            const vx = pullX[ri] / pullN[ri], vy = pullY[ri] / pullN[ri], vz = pullZ[ri] / pullN[ri];
            const len = Math.hypot(vx, vy, vz) || 1;
            const shift = Math.min(lobeR * 0.42, 12);
            px += (vx / len) * shift; py += (vy / len) * shift; pz += (vz / len) * shift;
          }
          rawToOut[ri] = nodes.length;
          nodes.push({
            id: rawIdByIdx[ri],
            rawIdx: ri,
            tier: 'item',
            input: inp,
            kind,
            kindKey: kindKeys[ki],
            domain: dom,
            color: col,
            rgb,
            label,
            sub: reg.inputLabel(inp) + ' · ' + reg.kindLabel(kind),
            items: 1,
            claims,
            citations: cites,
            sources: 0,
            waitingCount: 0,
            atlasId: inp + '/' + kind,
            size: Math.min(7.5, 2.5 + Math.log2(degreeCount[ri] + 1) * 0.95),
            flags,
            x: px, y: py, z: pz,
          });
        }
      }

      if (!opts.detail && list.length < kindCounts[ki]) {
        kindAnchorOut[ki] = nodes.length;
        const hiddenCount = kindCounts[ki] - list.length;
        nodes.push({
          id: 'k:' + kindKeys[ki],
          tier: 'anchor',
          input: inp,
          kind,
          kindKey: kindKeys[ki],
          domain: dom,
          color: col,
          rgb,
          label: reg.kindLabel(kind) + ' (' + hiddenCount + ')',
          sub: reg.inputLabel(inp) + ' · double-click to bloom items',
          items: hiddenCount,
          claims: 0,
          citations: 0,
          sources: 0,
          waitingCount: 0,
          atlasId: inp + '/' + kind,
          size: 5.2 + Math.log2(hiddenCount + 2) * 1.1,
          flags: reg.contextKinds.has(kind) ? 1 : 0,
          x: center.x, y: center.y, z: center.z,
        });
      }
    }

    const waitNodeByTarget = new Map();
    if (opts.showWaiting && opts.domains.has('waiting') && rawWaits.length > 0) {
      const waitTotals = new Map();
      for (const [, target] of rawWaits) waitTotals.set(target, (waitTotals.get(target) || 0) + 1);
      const targets = [...waitTotals.entries()];
      const col = reg.domainColor('waiting');
      for (let i = 0; i < targets.length; i++) {
        const [target, count] = targets[i];
        const idx = nodes.length;
        waitNodeByTarget.set(target, idx);
        const angle = (i / Math.max(targets.length, 1)) * Math.PI * 2;
        const r = targets.length > 1 ? 26 : 0;
        nodes.push({
          id: 'waiting/' + target,
          tier: 'waiting',
          input: 'waiting',
          kind: target,
          domain: 'waiting',
          color: col,
          rgb: hexToRgb(col),
          label: 'Waiting: ' + pretty(target),
          sub: count + ' unresolved',
          items: count,
          claims: 0,
          citations: 0,
          sources: 0,
          waitingCount: count,
          atlasId: 'waits',
          size: 6 + Math.log2(count + 2),
          flags: 0,
          x: opts.layout === 'layers' ? 205 : Math.cos(angle) * r,
          y: opts.layout === 'layers' ? (i - (targets.length - 1) / 2) * 28 : 132,
          z: opts.layout === 'layers' ? (i - (targets.length - 1) / 2) * 14 : Math.sin(angle) * r,
        });
      }
    }

    const edges = [];
    const anchorBundles = new Map();
    for (let i = 0; i < rawEdges.length; i++) {
      const [s, d, rIdx, code] = rawEdges[i];
      const hierarchy = code === 1;
      if (hierarchy && !opts.showHierarchy) continue;
      const ks = rawNodes[s][1], kd = rawNodes[d][1];
      const cross = rawKinds[ks][0] !== rawKinds[kd][0];
      if (!hierarchy) {
        if (cross && !opts.showCross) continue;
        if (!cross && !opts.showInternal) continue;
      }
      const os = rawToOut[s] >= 0 ? rawToOut[s] : kindAnchorOut[ks];
      const od = rawToOut[d] >= 0 ? rawToOut[d] : kindAnchorOut[kd];
      if (os < 0 || od < 0 || os === od) continue;
      const rel = rawRels[rIdx];
      if (rawToOut[s] >= 0 && rawToOut[d] >= 0) {
        edges.push({
          src: os, dst: od, rel, relBreakdown: [[rel, 1]],
          weight: 1, cross, waiting: false, hierarchy,
        });
      } else {
        const key = os + ':' + od + ':' + (hierarchy ? 1 : 0);
        let b = anchorBundles.get(key);
        if (!b) {
          b = { src: os, dst: od, weight: 0, cross, hierarchy, rels: new Map() };
          anchorBundles.set(key, b);
        }
        b.weight++;
        b.rels.set(rel, (b.rels.get(rel) || 0) + 1);
      }
    }
    for (const b of anchorBundles.values()) {
      const top = [...b.rels.entries()].sort((a, z) => z[1] - a[1]);
      edges.push({
        src: b.src, dst: b.dst,
        rel: top.length === 1 ? top[0][0] : top[0][0] + ' +' + (top.length - 1),
        relBreakdown: top, weight: b.weight, cross: b.cross,
        waiting: false, hierarchy: b.hierarchy,
      });
    }

    for (const [ri, target, why] of rawWaits) {
      const dst = waitNodeByTarget.get(target);
      if (dst === undefined) continue;
      const os = rawToOut[ri] >= 0 ? rawToOut[ri] : kindAnchorOut[rawNodes[ri][1]];
      if (os < 0) continue;
      nodes[os].waitingCount = (nodes[os].waitingCount || 0) + 1;
      edges.push({
        src: os, dst, rel: 'waiting:' + target + (why === 1 ? ' (multiple)' : ''),
        relBreakdown: [[target, 1]], weight: 1, cross: true, waiting: true, hierarchy: false,
      });
    }

    return finalizeGraph(3, opts, nodes, edges, reg, {
      modeLabel: opts.detail ? 'Level 3 · All items' : 'Level 3 · Focused items',
      notice: networkData.notice || (snapshot && snapshot.notice) || null,
      sourceMode: 'live-network',
      totalRawNodes: rawNodes.length,
      totalRawEdges: rawEdges.length,
      expandedKinds: [...activeExpandedKinds],
      expandedKindsCount: activeExpandedKinds.size,
    });
  }

  function emptyGraph(level, opts, reg) {
    return finalizeGraph(level, opts, [], [], reg, { modeLabel: 'No graph data', notice: null, sourceMode: 'none' });
  }

  function finalizeGraph(level, opts, nodes, edges, reg, meta) {
    const idToIdx = new Map();
    const outAdj = Array.from({ length: nodes.length }, () => []);
    const inAdj = Array.from({ length: nodes.length }, () => []);
    for (let i = 0; i < nodes.length; i++) idToIdx.set(nodes[i].id, i);
    for (let i = 0; i < edges.length; i++) {
      outAdj[edges[i].src].push(i);
      inAdj[edges[i].dst].push(i);
    }
    let radius = 80;
    for (let i = 0; i < nodes.length; i++) {
      const d = Math.hypot(nodes[i].x, nodes[i].y, nodes[i].z);
      if (d > radius) radius = d;
    }
    return {
      level,
      detail: !!opts.detail,
      layout: opts.layout,
      nodes,
      edges,
      idToIdx,
      outAdj,
      inAdj,
      radius,
      registry: reg,
      meta,
    };
  }

  function buildView(snapshot, networkData, partialOpts) {
    const reg = makeRegistry(snapshot, networkData);
    const opts = defaultOptions(partialOpts, reg);
    if (opts.level === 1) return buildLevel1(snapshot, reg, opts);
    if (opts.level === 3 && networkData && networkData.nodes && networkData.nodes.length) {
      return buildLevel3(snapshot, networkData, reg, opts);
    }
    return buildLevel2(snapshot, reg, opts);
  }

  function neighborhood(graph, focusId, maxHops) {
    const start = graph.idToIdx.get(focusId);
    const nodeDist = new Map();
    const activeEdges = new Set();
    if (start === undefined) return { nodeDist, activeEdges };
    const limit = maxHops == null ? 1 : maxHops;
    nodeDist.set(start, 0);
    const queue = [start];
    let head = 0;
    while (head < queue.length) {
      const u = queue[head++];
      const d = nodeDist.get(u);
      if (d >= limit) continue;
      for (const ei of graph.outAdj[u]) {
        const v = graph.edges[ei].dst;
        activeEdges.add(ei);
        if (!nodeDist.has(v)) { nodeDist.set(v, d + 1); queue.push(v); }
      }
      for (const ei of graph.inAdj[u]) {
        const v = graph.edges[ei].src;
        activeEdges.add(ei);
        if (!nodeDist.has(v)) { nodeDist.set(v, d + 1); queue.push(v); }
      }
    }
    if (limit > 0) {
      for (let ei = 0; ei < graph.edges.length; ei++) {
        const e = graph.edges[ei];
        if (nodeDist.has(e.src) && nodeDist.has(e.dst)) {
          if (Math.min(nodeDist.get(e.src), nodeDist.get(e.dst)) < limit) activeEdges.add(ei);
        }
      }
    }
    return { nodeDist, activeEdges };
  }

  function shortestPath(graph, startId, endId) {
    const s = graph.idToIdx.get(startId);
    const t = graph.idToIdx.get(endId);
    if (s === undefined || t === undefined) return null;
    if (s === t) return { directed: true, nodes: [s], edges: [] };

    function bfs(directedOnly) {
      const prevNode = new Int32Array(graph.nodes.length).fill(-1);
      const prevEdge = new Int32Array(graph.nodes.length).fill(-1);
      const prevDir = new Int8Array(graph.nodes.length);
      prevNode[s] = s;
      const q = [s];
      let head = 0;
      while (head < q.length) {
        const u = q[head++];
        if (u === t) break;
        for (const ei of graph.outAdj[u]) {
          const v = graph.edges[ei].dst;
          if (prevNode[v] === -1) {
            prevNode[v] = u; prevEdge[v] = ei; prevDir[v] = 1; q.push(v);
          }
        }
        if (!directedOnly) {
          for (const ei of graph.inAdj[u]) {
            const v = graph.edges[ei].src;
            if (prevNode[v] === -1) {
              prevNode[v] = u; prevEdge[v] = ei; prevDir[v] = -1; q.push(v);
            }
          }
        }
      }
      if (prevNode[t] === -1) return null;
      const nodes = [];
      const edges = [];
      for (let cur = t; cur !== s; cur = prevNode[cur]) {
        nodes.push(cur);
        edges.push({ edgeIdx: prevEdge[cur], forward: prevDir[cur] === 1 });
      }
      nodes.push(s);
      nodes.reverse();
      edges.reverse();
      return { directed: directedOnly, nodes, edges };
    }

    return bfs(true) || bfs(false);
  }

  function rawNeighborsOf(networkData, itemId) {
    if (!networkData || !itemId || !itemId.startsWith('n:')) return [];
    const hash = itemId.slice(2);
    const idx = networkData.nodes.findIndex((n) => n[0] === hash);
    if (idx < 0) return [];
    const out = new Set();
    for (const [s, d] of networkData.edges) {
      if (s === idx) out.add('n:' + networkData.nodes[d][0]);
      else if (d === idx) out.add('n:' + networkData.nodes[s][0]);
    }
    return [...out];
  }

  function searchNodes(graph, networkData, query, limit) {
    const q = String(query || '').trim().toLowerCase();
    if (!q || !graph) return [];
    const reg = graph.registry || makeRegistry(null, networkData);
    const cap = limit || 24;
    const hits = [];
    const seen = new Set();

    function scoreText(text, bonus) {
      const low = String(text || '').toLowerCase();
      if (!low) return 0;
      if (low === q) return 120 + bonus;
      if (low.startsWith(q)) return 90 + bonus;
      if (low.includes(q)) return 60 + bonus;
      return 0;
    }

    for (let i = 0; i < graph.nodes.length; i++) {
      const n = graph.nodes[i];
      const domLabel = reg.domains[n.domain] ? reg.domains[n.domain].label : '';
      const s = Math.max(
        scoreText(n.label, 20),
        scoreText(n.kind, 10),
        scoreText(n.input, 8),
        scoreText(n.sub, 0),
        scoreText(domLabel, 4)
      );
      if (s > 0) {
        seen.add(n.id);
        hits.push({
          id: n.id, label: n.label, sub: n.sub, domain: n.domain, color: n.color,
          inView: true, score: s + Math.min(10, Math.log2((n.items || 1) + 1)),
        });
      }
    }

    if (networkData && Array.isArray(networkData.nodes)) {
      const inputs = networkData.inputs, kinds = networkData.kinds;
      for (let i = 0; i < networkData.nodes.length; i++) {
        const row = networkData.nodes[i];
        const id = 'n:' + row[0];
        if (seen.has(id)) continue;
        const [fi, k] = kinds[row[1]];
        const inp = inputs[fi];
        const s = Math.max(scoreText(row[2], 18), scoreText(k, 4));
        if (s > 0) {
          const dom = reg.domainOf(inp);
          hits.push({
            id, label: row[2], sub: reg.inputLabel(inp) + ' · ' + reg.kindLabel(k),
            domain: dom, color: reg.domainColor(dom), inView: false, requiresLevel3: true, score: s - 2,
          });
          if (hits.length >= cap * 6) break;
        }
      }
    }

    hits.sort((a, b) => b.score - a.score || a.label.localeCompare(b.label));
    return hits.slice(0, cap);
  }

  function levelForDistance(distance, currentLevel, hasItems) {
    if (currentLevel === 1) {
      if (distance < 130 && hasItems) return 3;
      if (distance < 255) return 2;
      return 1;
    }
    if (currentLevel === 2) {
      if (distance > 305) return 1;
      if (distance < 125 && hasItems) return 3;
      return 2;
    }
    if (distance > 315) return 1;
    if (distance > 165) return 2;
    return hasItems ? 3 : 2;
  }

  const api = {
    DEFAULT_PALETTE,
    makeRegistry,
    hexToRgb,
    buildView,
    neighborhood,
    shortestPath,
    rawNeighborsOf,
    searchNodes,
    levelForDistance,
  };

  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.Neural3DCore = api;
})(typeof globalThis !== 'undefined' ? globalThis : window);
