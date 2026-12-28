/* Pure, data-driven 3D neural knowledge-graph builder, layout engine, and overlay core.
   Shared by the browser 3D view (window.Neural3DCore) and Node tests (module.exports).
   Zero hardcoded domain names and zero external dependencies. Supports:
   - 3D-1: relationship-type filtering, stable edge keys, legend solo logic, curve picking math
   - 3D-2: safe deep-link URL expansion for scene-bound (FLAG_SCENE = 4) items
   - 3D-3: Diff / "What changed?" overlay across Levels 1-3 (item & input-only scopes)
   - 3D-4: 4th layout — Spatial coordinates (with elevated abstract strata & v1 fallback)
   - 3D-5: opt-in Live Telemetry Pulse overlay bubbling across Levels 1-3
   - 3D-6: Glass-Box Hybrid RAG 3-channel overlay (graph hops, lexical hits, semantic orbs)
   - 3D-7: Candidate Synapses overlay (dashed arcs + collapsed internal halos, closed-by-default caution) */
(function (root) {
  'use strict';

  const DEFAULT_PALETTE = [
    '#77baff', '#6fd6b4', '#a995ff', '#e0a16b', '#ec8d8d', '#55cce8', '#d9cf6a',
  ];
  const HEX16_RE = /^[0-9a-f]{16}$/;
  const HEX24_RE = /^[0-9a-f]{24}$/;
  const SAFE_DETAIL_RE = /^(?:\/(?!\/)[A-Za-z0-9_./#?=&%-]*|https?:\/\/(?:127\.0\.0\.1|localhost)(?::\d{1,5})?\/[A-Za-z0-9_./#?=&%-]*)\{key\}[A-Za-z0-9_./#?=&%-]*$/;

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

  function edgeKey(edge, nodes) {
    const sId = nodes && nodes[edge.src] ? nodes[edge.src].id : String(edge.src);
    const dId = nodes && nodes[edge.dst] ? nodes[edge.dst].id : String(edge.dst);
    return sId + '|' + dId + '|' + (edge.rel || '') + '|' + (edge.hierarchy ? '1' : '0');
  }

  function relAllowed(relSet, relName) {
    return !relSet || relSet.size === 0 || relSet.has(relName);
  }

  function sortRelCounts(map) {
    return [...map.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  }

  function toggleDomainSolo(currentSet, allDomains, clickedDom, multiSelect) {
    const all = [...allDomains];
    const cur = currentSet instanceof Set ? new Set(currentSet) : new Set(all);
    if (multiSelect) {
      if (cur.has(clickedDom)) {
        if (cur.size > 1) cur.delete(clickedDom);
      } else {
        cur.add(clickedDom);
      }
      return cur;
    }
    if (cur.size === 1 && cur.has(clickedDom)) return new Set(all);
    return new Set([clickedDom]);
  }

  function distToSegmentSq(px, py, x1, y1, x2, y2) {
    const dx = x2 - x1;
    const dy = y2 - y1;
    const lenSq = dx * dx + dy * dy;
    if (lenSq <= 1e-6) return (px - x1) * (px - x1) + (py - y1) * (py - y1);
    const t = Math.max(0, Math.min(1, ((px - x1) * dx + (py - y1) * dy) / lenSq));
    const cx = x1 + t * dx;
    const cy = y1 + t * dy;
    return (px - cx) * (px - cx) + (py - cy) * (py - cy);
  }

  function nodeKey16(id) {
    const s = String(id || '');
    const raw = s.startsWith('n:') ? s.slice(2) : s;
    return /^[0-9a-f]{16}(?:[0-9a-f]{8})?$/.test(raw) ? raw.slice(0, 16) : null;
  }

  function detailUrlFor(node, networkData) {
    if (!node || node.tier !== 'item' || !(node.flags & 4)) return null;
    const tpl = networkData && networkData.detail_url_template;
    if (typeof tpl !== 'string' || !SAFE_DETAIL_RE.test(tpl)) return null;
    const raw = node.id.startsWith('n:') ? node.id.slice(2) : node.id;
    if (!/^[0-9a-f]{16,24}$/.test(raw)) return null;
    return tpl.replace('{key}', raw);
  }

  // ---- Domain registry ----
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
      rels: null,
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
    if (opts.rels && !(opts.rels instanceof Set)) opts.rels = new Set(opts.rels);
    if (opts.rels && opts.rels.size === 0) opts.rels = null;
    opts.expandedKinds = opts.expandedKinds instanceof Set ? opts.expandedKinds : new Set(opts.expandedKinds || []);
    opts.expandedItems = opts.expandedItems instanceof Set ? opts.expandedItems : new Set(opts.expandedItems || []);
    return opts;
  }

  // ---- Layouts: Force, Galaxy, Layers, Spatial (3D-4) ----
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

  function isValidPos(p) {
    return Array.isArray(p) && p.length === 3
      && typeof p[0] === 'number' && Number.isFinite(p[0])
      && typeof p[1] === 'number' && Number.isFinite(p[1])
      && typeof p[2] === 'number' && Number.isFinite(p[2]);
  }

  function hasSpatialPos(networkData) {
    if (!networkData || !Array.isArray(networkData.pos) || !Array.isArray(networkData.nodes)) return false;
    if (networkData.pos.length !== networkData.nodes.length) return false;
    return networkData.pos.some(isValidPos);
  }

  function computeSpatialFrame(networkData) {
    if (!hasSpatialPos(networkData)) {
      return {
        hasPos: false, originX: 0, originY: 0, originZ: 0, scale: 1, zScale: 1,
        groundTopY: 22, rings: [50, 100, 200], toViewer: (pt) => [pt[0], pt[2], -pt[1]],
      };
    }
    const rawPos = networkData.pos;
    const rawNodes = networkData.nodes;
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity, minZ = Infinity, maxZ = -Infinity;
    for (let i = 0; i < rawPos.length; i++) {
      const p = rawPos[i];
      if (!isValidPos(p) || (rawNodes[i][5] & 2)) continue;
      if (p[0] < minX) minX = p[0];
      if (p[0] > maxX) maxX = p[0];
      if (p[1] < minY) minY = p[1];
      if (p[1] > maxY) maxY = p[1];
      if (p[2] < minZ) minZ = p[2];
      if (p[2] > maxZ) maxZ = p[2];
    }
    if (!Number.isFinite(minX)) {
      for (let i = 0; i < rawPos.length; i++) {
        const p = rawPos[i];
        if (!isValidPos(p)) continue;
        if (p[0] < minX) minX = p[0];
        if (p[0] > maxX) maxX = p[0];
        if (p[1] < minY) minY = p[1];
        if (p[1] > maxY) maxY = p[1];
        if (p[2] < minZ) minZ = p[2];
        if (p[2] > maxZ) maxZ = p[2];
      }
    }
    const originX = 0.5 * (minX + maxX);
    const originY = 0.5 * (minY + maxY);
    const originZ = (minZ <= 20 && maxZ >= -20) ? 0 : 0.5 * (minZ + maxZ);
    const spanXY = Math.max(20, Math.hypot(maxX - minX, maxY - minY) * 0.5);
    const scale = Math.max(0.16, Math.min(2.4, 185 / spanXY));
    const toViewer = (pt) => [(pt[0] - originX) * scale, (pt[2] - originZ) * scale, -(pt[1] - originY) * scale];
    let maxPhysY = 0;
    for (let i = 0; i < rawPos.length; i++) {
      if (isValidPos(rawPos[i])) {
        const vy = toViewer(rawPos[i])[1];
        if (vy > maxPhysY) maxPhysY = vy;
      }
    }
    const rings = spanXY <= 80 ? [25, 50, 100] : spanXY <= 180 ? [50, 100, 200] : [100, 250, 500];
    return {
      hasPos: true, originX, originY, originZ, scale, zScale: scale,
      groundTopY: Math.max(22, maxPhysY + 14), rings, toViewer,
    };
  }

  function propagateSpatialAnchors(count, initialXZ, adj, rounds) {
    const anchors = initialXZ.slice();
    const steps = rounds || 5;
    for (let r = 0; r < steps; r++) {
      let changed = false;
      const next = anchors.slice();
      for (let i = 0; i < count; i++) {
        if (anchors[i] !== null) continue;
        const nbs = adj[i];
        if (!nbs || !nbs.length) continue;
        let sx = 0, sz = 0, wSum = 0;
        for (const nb of nbs) {
          const idx = typeof nb === 'number' ? nb : nb.idx;
          const w = typeof nb === 'number' ? 1 : (nb.w || 1);
          const a = anchors[idx];
          if (a !== null) { sx += a[0] * w; sz += a[1] * w; wSum += w; }
        }
        if (wSum > 0) { next[i] = [sx / wSum, sz / wSum]; changed = true; }
      }
      for (let i = 0; i < count; i++) anchors[i] = next[i];
      if (!changed) break;
    }
    return anchors;
  }

  function aggregateSpatialCentroids(networkData) {
    const frame = computeSpatialFrame(networkData);
    const byInput = new Map();
    const byKind = new Map();
    if (!frame.hasPos) return { frame, byInput, byKind };
    const accInput = new Map();
    const accKind = new Map();
    const add = (map, key, p) => {
      let a = map.get(key);
      if (!a) { a = { x: 0, y: 0, z: 0, n: 0 }; map.set(key, a); }
      a.x += p[0]; a.y += p[1]; a.z += p[2]; a.n++;
    };
    for (let i = 0; i < networkData.nodes.length; i++) {
      const p = networkData.pos[i];
      if (!isValidPos(p)) continue;
      const [fi, kind] = networkData.kinds[networkData.nodes[i][1]];
      const inp = networkData.inputs[fi];
      add(accInput, inp, p);
      add(accKind, inp + '/' + kind, p);
    }
    for (const [k, a] of accInput.entries()) byInput.set(k, [a.x / a.n, a.y / a.n, a.z / a.n]);
    for (const [k, a] of accKind.entries()) byKind.set(k, [a.x / a.n, a.y / a.n, a.z / a.n]);
    return { frame, byInput, byKind };
  }

  function applySpatialLayout(nodes, edges, networkData, reg, tier) {
    const agg = aggregateSpatialCentroids(networkData);
    const frame = agg.frame;
    const initialXZ = new Array(nodes.length).fill(null);
    const abstractIndices = [];
    let locatedCount = 0;

    for (let i = 0; i < nodes.length; i++) {
      const n = nodes[i];
      let rawPt = null;
      if (frame.hasPos) {
        if (tier === 'item' && n.tier === 'item' && n.rawIdx != null) {
          const p = networkData.pos[n.rawIdx];
          if (isValidPos(p)) rawPt = p;
        } else if (tier === 'item' && n.tier === 'anchor') {
          rawPt = agg.byKind.get(n.kindKey) || null;
        } else if (tier === 'source' && n.input !== 'waiting') {
          rawPt = agg.byInput.get(n.input) || null;
        } else if (tier === 'kind' && n.input !== 'waiting') {
          rawPt = agg.byKind.get(n.id) || null;
        }
      }
      if (rawPt) {
        const v = frame.toViewer(rawPt);
        n.x = v[0]; n.y = v[1]; n.z = v[2];
        n.spatialLocated = true;
        n.spatialCoord = rawPt;
        initialXZ[i] = [v[0], v[2]];
        locatedCount++;
      } else {
        n.spatialLocated = false;
        n.spatialCoord = null;
        abstractIndices.push(i);
      }
    }

    if (!frame.hasPos) {
      // Graceful fallback when no pos coordinates exist: place layer-0/center nodes on the ground plane.
      const groundIdx = [];
      const stillAbstract = [];
      for (const i of abstractIndices) {
        const spec = reg.domains[nodes[i].domain] || reg.domains.other;
        if (spec.layer === 0 || nodes[i].domain === reg.centerDomain) groundIdx.push(i);
        else stillAbstract.push(i);
      }
      for (let k = 0; k < groundIdx.length; k++) {
        const n = nodes[groundIdx[k]];
        const ang = 2.399963229728653 * k;
        const r = groundIdx.length === 1 ? 0 : Math.min(72, 16 + Math.sqrt(groundIdx.length) * 14) * Math.sqrt((k + 0.5) / groundIdx.length);
        n.x = Math.cos(ang) * r; n.y = 0; n.z = Math.sin(ang) * r;
        initialXZ[groundIdx[k]] = [n.x, n.z];
      }
      abstractIndices.length = 0;
      abstractIndices.push(...stillAbstract);
    }

    const adj = Array.from({ length: nodes.length }, () => []);
    for (const e of edges) {
      if (e.src === e.dst) continue;
      const w = Math.max(1, e.weight || 1);
      adj[e.src].push({ idx: e.dst, w });
      adj[e.dst].push({ idx: e.src, w });
    }
    const anchors = propagateSpatialAnchors(nodes.length, initialXZ, adj, 5);
    const buckets = new Map();
    for (const i of abstractIndices) {
      const n = nodes[i];
      const spec = reg.domains[n.domain] || reg.domains.other;
      const sy = frame.groundTopY + (n.domain === 'waiting' ? 88 : Math.max(1, spec.layer) * 20);
      const a = anchors[i];
      const ax = a ? a[0] : (n.domain === 'waiting' ? 0 : Math.cos(spec.angle) * 76);
      const az = a ? a[1] : (n.domain === 'waiting' ? 0 : Math.sin(spec.angle) * 76);
      const bKey = Math.round(ax / 4) + ':' + Math.round(az / 4) + ':' + Math.round(sy);
      if (!buckets.has(bKey)) buckets.set(bKey, { ax, az, sy, list: [] });
      buckets.get(bKey).list.push(i);
    }
    for (const b of buckets.values()) {
      const list = b.list;
      const spread = list.length === 1 ? 0 : Math.min(26, 4 + Math.sqrt(list.length) * 3.2);
      for (let k = 0; k < list.length; k++) {
        const n = nodes[list[k]];
        const ang = 2.399963229728653 * k + (hash32(n.id) % 628) / 100;
        const r = spread * Math.sqrt((k + 0.5) / list.length);
        n.x = b.ax + Math.cos(ang) * r;
        n.y = b.sy + ((k % 5) - 2) * 1.1;
        n.z = b.az + Math.sin(ang) * r;
      }
    }

    return {
      active: true,
      hasPos: frame.hasPos,
      scale: frame.scale,
      groundTopY: frame.groundTopY,
      rings: frame.rings,
      locatedCount,
      abstractCount: nodes.length - locatedCount,
    };
  }

  function layoutMacroNodes(nodes, edges, mode, reg, networkData, tier) {
    if (mode === 'spatial') return applySpatialLayout(nodes, edges, networkData, reg, tier || 'kind');
    if (mode === 'galaxy') applyGalaxyLayout(nodes, reg);
    else if (mode === 'layers') applyLayerLayout(nodes, reg);
    else relaxForce3D(nodes, edges, reg);
    return { active: false, hasPos: hasSpatialPos(networkData) };
  }

  // ---- Level builders (1: Sources, 2: Kinds, 3: Items) ----
  function buildLevel1(snapshot, networkData, reg, opts) {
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
        id: file, tier: 'source', input: file, kind: null, domain: dom,
        color: col, rgb: hexToRgb(col), label: reg.inputLabel(file),
        sub: kindsList.length + ' kinds · ' + items.toLocaleString('en-US') + ' items',
        items, claims, citations: cites, sources: doc.sources || 0, waitingCount: waits,
        atlasId: file, size: 8.5 + Math.log2(items + 2) * 1.45, flags: hasContext ? 1 : 0,
        x: 0, y: 0, z: 0,
      });
    }

    if (opts.showWaiting && totalWaiting > 0 && opts.domains.has('waiting')) {
      indexById.set('waiting', nodes.length);
      const col = reg.domainColor('waiting');
      nodes.push({
        id: 'waiting', tier: 'waiting', input: 'waiting', kind: 'waiting', domain: 'waiting',
        color: col, rgb: hexToRgb(col), label: 'Waiting targets', sub: totalWaiting + ' unresolved links',
        items: totalWaiting, claims: 0, citations: 0, sources: 0, waitingCount: totalWaiting,
        atlasId: 'waits', size: 9 + Math.log2(totalWaiting + 2) * 1.3, flags: 0, x: 0, y: 0, z: 0,
      });
    }

    const relTotals = new Map();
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
          relTotals.set(rel, (relTotals.get(rel) || 0) + count);
          if (!relAllowed(opts.rels, rel)) continue;
          const key = src + '->' + dst;
          let entry = pairMap.get(key);
          if (!entry) { entry = { src, dst, weight: 0, cross, rels: new Map() }; pairMap.set(key, entry); }
          entry.weight += count;
          entry.rels.set(rel, (entry.rels.get(rel) || 0) + count);
        }
      }
    }

    const edges = [];
    for (const e of pairMap.values()) {
      const topRels = [...e.rels.entries()].sort((a, b) => b[1] - a[1]);
      edges.push({
        src: e.src, dst: e.dst,
        rel: topRels.length === 1 ? topRels[0][0] : topRels.slice(0, 2).map((r) => r[0]).join(', ') + (topRels.length > 2 ? ' +' + (topRels.length - 2) : ''),
        relBreakdown: topRels, weight: e.weight, cross: e.cross, waiting: false, hierarchy: false,
      });
    }
    if (indexById.has('waiting') && relAllowed(opts.rels, 'waiting')) {
      const wIdx = indexById.get('waiting');
      for (const [file, count] of waitByInput.entries()) {
        const src = indexById.get(file);
        if (src === undefined) continue;
        relTotals.set('waiting', (relTotals.get('waiting') || 0) + count);
        edges.push({
          src, dst: wIdx, rel: 'waiting', relBreakdown: [['waiting', count]],
          weight: count, cross: true, waiting: true, hierarchy: false,
        });
      }
    }

    const spatial = layoutMacroNodes(nodes, edges, opts.layout, reg, networkData, 'source');
    return finalizeGraph(1, opts, nodes, edges, reg, {
      modeLabel: 'Level 1 · Sources',
      notice: snapshot.notice || null,
      sourceMode: 'live-status',
      availableRels: sortRelCounts(relTotals),
      spatial,
    });
  }

  function buildLevel2(snapshot, networkData, reg, opts) {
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
          id, tier: 'kind', input: file, kind, domain: dom,
          color: col, rgb: hexToRgb(col),
          label: kind === 'file' ? reg.inputLabel(file) + ' (source)' : reg.kindLabel(kind),
          sub: reg.inputLabel(file) + ' · ' + (g.items || 0).toLocaleString('en-US') + ' items',
          items: g.items || 0, claims: g.claims || 0, citations: g.citations || 0,
          sources: kind === 'file' ? (doc.sources || 0) : 0, waitingCount: waits,
          atlasId: id, size: 4.8 + Math.log2((g.items || 0) + 2) * 1.25,
          flags: reg.contextKinds.has(kind) ? 1 : 0, x: 0, y: 0, z: 0,
        });
      }
    }

    if (opts.showWaiting && opts.domains.has('waiting')) {
      for (const [target, count] of waitingTargets.entries()) {
        const id = 'waiting/' + target;
        indexById.set(id, nodes.length);
        const col = reg.domainColor('waiting');
        nodes.push({
          id, tier: 'waiting', input: 'waiting', kind: target, domain: 'waiting',
          color: col, rgb: hexToRgb(col), label: 'Waiting: ' + pretty(target), sub: count + ' unresolved',
          items: count, claims: 0, citations: 0, sources: 0, waitingCount: count,
          atlasId: 'waits', size: 5.5 + Math.log2(count + 2) * 1.1, flags: 0, x: 0, y: 0, z: 0,
        });
      }
    }

    const relTotals = new Map();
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
            relTotals.set(rel, (relTotals.get(rel) || 0) + count);
            if (!relAllowed(opts.rels, rel)) continue;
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
            relTotals.set(rel, (relTotals.get(rel) || 0) + count);
            if (!relAllowed(opts.rels, rel)) continue;
            let b = bundled.get(dst);
            if (!b) { b = { src, dst, weight: 0, cross, rels: new Map() }; bundled.set(dst, b); }
            b.weight += count;
            b.rels.set(rel, (b.rels.get(rel) || 0) + count);
          }
          for (const b of bundled.values()) {
            const top = [...b.rels.entries()].sort((a, z) => z[1] - a[1]);
            edges.push({
              src: b.src, dst: b.dst,
              rel: top.length === 1 ? top[0][0] : top[0][0] + ' +' + (top.length - 1),
              relBreakdown: top, weight: b.weight, cross: b.cross, waiting: false, hierarchy: false,
            });
          }
        }
        if (opts.showWaiting && opts.domains.has('waiting')) {
          for (const [target, count] of Object.entries(g.waiting || {})) {
            const dst = indexById.get('waiting/' + target);
            if (dst === undefined) continue;
            const rName = 'waiting:' + target;
            relTotals.set(rName, (relTotals.get(rName) || 0) + count);
            if (!relAllowed(opts.rels, rName)) continue;
            edges.push({
              src, dst, rel: rName, relBreakdown: [[target, count]],
              weight: count, cross: true, waiting: true, hierarchy: false,
            });
          }
        }
      }
    }

    const spatial = layoutMacroNodes(nodes, edges, opts.layout, reg, networkData, 'kind');
    return finalizeGraph(2, opts, nodes, edges, reg, {
      modeLabel: opts.detail ? 'Level 2 · All typed pathways' : 'Level 2 · Schema kinds',
      notice: snapshot.notice || null,
      sourceMode: 'live-status',
      availableRels: sortRelCounts(relTotals),
      spatial,
    });
  }

  function buildLevel3(snapshot, networkData, reg, opts) {
    if (!networkData || !Array.isArray(networkData.nodes) || !networkData.nodes.length) {
      return buildLevel2(snapshot, networkData, reg, opts);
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
      return { id: kindKeys[ki], input: inp, kind: k, domain: reg.domainOf(inp), items: kindCounts[ki], x: 0, y: 0, z: 0 };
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
    if (opts.layout !== 'spatial') {
      layoutMacroNodes(centroidNodes, [...centroidEdgeMap.values()], opts.layout, reg, networkData, 'kind');
      const lobeSpreadScale = opts.detail ? 1.55 : 1.28;
      for (const c of centroidNodes) { c.x *= lobeSpreadScale; c.y *= lobeSpreadScale; c.z *= lobeSpreadScale; }
    }

    const rawVisible = new Uint8Array(rawNodes.length);
    const activeExpandedKinds = new Set(opts.expandedKinds);
    if (!opts.detail && activeExpandedKinds.size === 0) {
      for (const k of kindKeys) { if (reg.seedKinds.has(k)) activeExpandedKinds.add(k); }
      if (activeExpandedKinds.size === 0 || rawNodes.length <= 140) {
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
    for (let i = 0; i < rawNodes.length; i++) { if (rawVisible[i]) visibleByKind[rawNodes[i][1]].push(i); }

    const pullX = new Float32Array(rawNodes.length);
    const pullY = new Float32Array(rawNodes.length);
    const pullZ = new Float32Array(rawNodes.length);
    const pullN = new Int32Array(rawNodes.length);
    if (opts.layout !== 'spatial') {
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
    }

    const degreeCount = new Int32Array(rawNodes.length);
    for (let i = 0; i < rawEdges.length; i++) { degreeCount[rawEdges[i][0]]++; degreeCount[rawEdges[i][1]]++; }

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
            id: rawIdByIdx[ri], rawIdx: ri, tier: 'item', input: inp, kind, kindKey: kindKeys[ki],
            domain: dom, color: col, rgb, label, sub: reg.inputLabel(inp) + ' · ' + reg.kindLabel(kind),
            items: 1, claims, citations: cites, sources: 0, waitingCount: 0, atlasId: inp + '/' + kind,
            size: Math.min(7.5, 2.5 + Math.log2(degreeCount[ri] + 1) * 0.95), flags, x: px, y: py, z: pz,
          });
        }
      }

      if (!opts.detail && list.length < kindCounts[ki]) {
        kindAnchorOut[ki] = nodes.length;
        const hiddenCount = kindCounts[ki] - list.length;
        nodes.push({
          id: 'k:' + kindKeys[ki], tier: 'anchor', input: inp, kind, kindKey: kindKeys[ki],
          domain: dom, color: col, rgb, label: reg.kindLabel(kind) + ' (' + hiddenCount + ')',
          sub: reg.inputLabel(inp) + ' · double-click to bloom items', items: hiddenCount,
          claims: 0, citations: 0, sources: 0, waitingCount: 0, atlasId: inp + '/' + kind,
          size: 5.2 + Math.log2(hiddenCount + 2) * 1.1, flags: reg.contextKinds.has(kind) ? 1 : 0,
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
          id: 'waiting/' + target, tier: 'waiting', input: 'waiting', kind: target, domain: 'waiting',
          color: col, rgb: hexToRgb(col), label: 'Waiting: ' + pretty(target), sub: count + ' unresolved',
          items: count, claims: 0, citations: 0, sources: 0, waitingCount: count, atlasId: 'waits',
          size: 6 + Math.log2(count + 2), flags: 0,
          x: opts.layout === 'layers' ? 205 : Math.cos(angle) * r,
          y: opts.layout === 'layers' ? (i - (targets.length - 1) / 2) * 28 : 132,
          z: opts.layout === 'layers' ? (i - (targets.length - 1) / 2) * 14 : Math.sin(angle) * r,
        });
      }
    }

    const relTotals = new Map();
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
      relTotals.set(rel, (relTotals.get(rel) || 0) + 1);
      if (!relAllowed(opts.rels, rel)) continue;
      if (rawToOut[s] >= 0 && rawToOut[d] >= 0) {
        edges.push({ src: os, dst: od, rel, relBreakdown: [[rel, 1]], weight: 1, cross, waiting: false, hierarchy });
      } else {
        const key = os + ':' + od + ':' + (hierarchy ? 1 : 0);
        let b = anchorBundles.get(key);
        if (!b) { b = { src: os, dst: od, weight: 0, cross, hierarchy, rels: new Map() }; anchorBundles.set(key, b); }
        b.weight++;
        b.rels.set(rel, (b.rels.get(rel) || 0) + 1);
      }
    }
    for (const b of anchorBundles.values()) {
      const top = [...b.rels.entries()].sort((a, z) => z[1] - a[1]);
      edges.push({
        src: b.src, dst: b.dst,
        rel: top.length === 1 ? top[0][0] : top[0][0] + ' +' + (top.length - 1),
        relBreakdown: top, weight: b.weight, cross: b.cross, waiting: false, hierarchy: b.hierarchy,
      });
    }

    for (const [ri, target, why] of rawWaits) {
      const dst = waitNodeByTarget.get(target);
      if (dst === undefined) continue;
      const os = rawToOut[ri] >= 0 ? rawToOut[ri] : kindAnchorOut[rawNodes[ri][1]];
      if (os < 0) continue;
      const rName = 'waiting:' + target;
      relTotals.set(rName, (relTotals.get(rName) || 0) + 1);
      if (!relAllowed(opts.rels, rName)) continue;
      nodes[os].waitingCount = (nodes[os].waitingCount || 0) + 1;
      edges.push({
        src: os, dst, rel: rName + (why === 1 ? ' (multiple)' : ''),
        relBreakdown: [[target, 1]], weight: 1, cross: true, waiting: true, hierarchy: false,
      });
    }

    const spatial = opts.layout === 'spatial'
      ? applySpatialLayout(nodes, edges, networkData, reg, 'item')
      : { active: false, hasPos: hasSpatialPos(networkData) };

    return finalizeGraph(3, opts, nodes, edges, reg, {
      modeLabel: opts.detail ? 'Level 3 · All items' : 'Level 3 · Focused items',
      notice: networkData.notice || (snapshot && snapshot.notice) || null,
      sourceMode: 'live-network',
      totalRawNodes: rawNodes.length,
      totalRawEdges: rawEdges.length,
      expandedKinds: [...activeExpandedKinds],
      expandedKindsCount: activeExpandedKinds.size,
      availableRels: sortRelCounts(relTotals),
      spatial,
    });
  }

  function emptyGraph(level, opts, reg) {
    return finalizeGraph(level, opts, [], [], reg, {
      modeLabel: 'No graph data', notice: null, sourceMode: 'none', availableRels: [], spatial: { active: false, hasPos: false },
    });
  }

  function finalizeGraph(level, opts, nodes, edges, reg, meta) {
    const idToIdx = new Map();
    const outAdj = Array.from({ length: nodes.length }, () => []);
    const inAdj = Array.from({ length: nodes.length }, () => []);
    for (let i = 0; i < nodes.length; i++) idToIdx.set(nodes[i].id, i);
    for (let i = 0; i < edges.length; i++) {
      edges[i].key = edgeKey(edges[i], nodes);
      outAdj[edges[i].src].push(i);
      inAdj[edges[i].dst].push(i);
    }
    let radius = 80;
    for (let i = 0; i < nodes.length; i++) {
      const d = Math.hypot(nodes[i].x, nodes[i].y, nodes[i].z);
      if (d > radius) radius = d;
    }
    return {
      level, detail: !!opts.detail, layout: opts.layout, nodes, edges,
      idToIdx, outAdj, inAdj, radius, registry: reg,
      availableRels: (meta && meta.availableRels) || [],
      spatial: (meta && meta.spatial) || { active: false, hasPos: false },
      meta,
    };
  }

  function buildView(snapshot, networkData, partialOpts) {
    const reg = makeRegistry(snapshot, networkData);
    const opts = defaultOptions(partialOpts, reg);
    if (opts.level === 1) return buildLevel1(snapshot, networkData, reg, opts);
    if (opts.level === 3 && networkData && networkData.nodes && networkData.nodes.length) {
      return buildLevel3(snapshot, networkData, reg, opts);
    }
    return buildLevel2(snapshot, networkData, reg, opts);
  }

  // ---- Graph queries ----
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
        if (nodeDist.has(e.src) && nodeDist.has(e.dst) && Math.min(nodeDist.get(e.src), nodeDist.get(e.dst)) < limit) {
          activeEdges.add(ei);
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
          if (prevNode[v] === -1) { prevNode[v] = u; prevEdge[v] = ei; prevDir[v] = 1; q.push(v); }
        }
        if (!directedOnly) {
          for (const ei of graph.inAdj[u]) {
            const v = graph.edges[ei].src;
            if (prevNode[v] === -1) { prevNode[v] = u; prevEdge[v] = ei; prevDir[v] = -1; q.push(v); }
          }
        }
      }
      if (prevNode[t] === -1) return null;
      const nodes = [], edges = [];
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
      const s = Math.max(scoreText(n.label, 20), scoreText(n.kind, 10), scoreText(n.input, 8), scoreText(n.sub, 0), scoreText(domLabel, 4));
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
    if (currentLevel === 1) return distance < 130 && hasItems ? 3 : distance < 255 ? 2 : 1;
    if (currentLevel === 2) return distance > 305 ? 1 : distance < 125 && hasItems ? 3 : 2;
    return distance > 315 ? 1 : distance > 165 ? 2 : hasItems ? 3 : 2;
  }

  // ---- 3D-3: Diff overlay ----
  function formatDiffSummary(diffData, opts) {
    if (!diffData || diffData.ok !== true) return '';
    const prNumber = opts && opts.prNumber ? Number(opts.prNumber) : (diffData.pr || null);
    if (diffData.scope === 'input-only') {
      const n = Array.isArray(diffData.changed_inputs) ? diffData.changed_inputs.length : 0;
      const noun = n === 1 ? 'affected source' : 'affected sources';
      return prNumber ? n + ' ' + noun + ' · item-level diff deferred until merge' : n + ' ' + noun + ' · input-only diff';
    }
    const added = Array.isArray(diffData.added_nodes) ? diffData.added_nodes.length : 0;
    const modified = Array.isArray(diffData.changed_nodes) ? diffData.changed_nodes.length : 0;
    const removed = Number(diffData.removed_count || 0);
    return '+' + added + ' added · ~' + modified + ' modified · -' + removed + ' removed';
  }

  function computeDiffState(graph, networkData, diffData) {
    if (!graph || !diffData || diffData.ok !== true) return null;
    const scope = diffData.scope === 'input-only' ? 'input-only' : 'item';
    const changedInputs = new Set(Array.isArray(diffData.changed_inputs) ? diffData.changed_inputs : []);
    const addedSet = new Set(scope === 'item' && Array.isArray(diffData.added_nodes) ? diffData.added_nodes : []);
    const changedSet = new Set(scope === 'item' && Array.isArray(diffData.changed_nodes) ? diffData.changed_nodes : []);
    const rawAddedEdges = scope === 'item' && Array.isArray(diffData.added_edges) ? diffData.added_edges : [];

    const hasNetwork = !!(networkData && Array.isArray(networkData.nodes) && networkData.nodes.length);
    const addedByInput = new Map(), changedByInput = new Map();
    const addedByKind = new Map(), changedByKind = new Map();
    const keyInfo = new Map();
    const addedL1Pairs = new Set(), addedL2Pairs = new Set(), addedL3Exact = new Set(), addedL3Buckets = new Set();

    if (scope === 'item' && hasNetwork) {
      for (let i = 0; i < networkData.nodes.length; i++) {
        const nkey = networkData.nodes[i][0];
        const [fi, kind] = networkData.kinds[networkData.nodes[i][1]];
        const inp = networkData.inputs[fi];
        const kindKey = inp + '/' + kind;
        keyInfo.set(nkey, { input: inp, kind, kindKey });
        if (addedSet.has(nkey)) {
          addedByInput.set(inp, (addedByInput.get(inp) || 0) + 1);
          addedByKind.set(kindKey, (addedByKind.get(kindKey) || 0) + 1);
        } else if (changedSet.has(nkey)) {
          changedByInput.set(inp, (changedByInput.get(inp) || 0) + 1);
          changedByKind.set(kindKey, (changedByKind.get(kindKey) || 0) + 1);
        }
      }
      for (const row of rawAddedEdges) {
        if (!Array.isArray(row) || row.length !== 4) continue;
        const [sk, dk, rel, code] = row;
        const tag = code ? 'h' : 'e';
        addedL3Exact.add(sk + '->' + dk + '|' + rel + '|' + tag);
        const sInfo = keyInfo.get(sk), dInfo = keyInfo.get(dk);
        if (sInfo && dInfo) {
          addedL1Pairs.add(sInfo.input + '->' + dInfo.input);
          addedL2Pairs.add(sInfo.kindKey + '->' + dInfo.kindKey);
          for (const sb of ['n:' + sk, 'k:' + sInfo.kindKey]) {
            for (const db of ['n:' + dk, 'k:' + dInfo.kindKey]) addedL3Buckets.add(sb + '->' + db + '|' + tag);
          }
        }
      }
    }

    const nodeStatus = new Map(), nodeCounts = new Map();
    for (let i = 0; i < graph.nodes.length; i++) {
      const n = graph.nodes[i];
      let status = null;
      if (graph.level === 1 && n.tier === 'source') {
        if (scope === 'item' && hasNetwork) {
          const a = addedByInput.get(n.input) || 0, c = changedByInput.get(n.input) || 0;
          if (a > 0) { status = 'added'; nodeCounts.set(i, { added: a, changed: c }); }
          else if (c > 0 || changedInputs.has(n.input)) { status = 'changed'; nodeCounts.set(i, { added: 0, changed: c }); }
        } else if (changedInputs.has(n.input)) status = 'changed';
      } else if (graph.level === 2 && n.tier === 'kind') {
        if (scope === 'item' && hasNetwork) {
          const a = addedByKind.get(n.id) || 0, c = changedByKind.get(n.id) || 0;
          if (a > 0) { status = 'added'; nodeCounts.set(i, { added: a, changed: c }); }
          else if (c > 0) { status = 'changed'; nodeCounts.set(i, { added: 0, changed: c }); }
        } else if (changedInputs.has(n.input)) status = 'changed';
      } else if (graph.level === 3) {
        if (n.tier === 'item') {
          const key = nodeKey16(n.id);
          if (scope === 'item') {
            if (addedSet.has(key)) status = 'added';
            else if (changedSet.has(key)) status = 'changed';
          } else if (changedInputs.has(n.input)) status = 'changed';
        } else if (n.tier === 'anchor') {
          if (scope === 'item' && hasNetwork) {
            const a = addedByKind.get(n.kindKey) || 0, c = changedByKind.get(n.kindKey) || 0;
            if (a > 0) { status = 'added'; nodeCounts.set(i, { added: a, changed: c }); }
            else if (c > 0) { status = 'changed'; nodeCounts.set(i, { added: 0, changed: c }); }
          } else if (changedInputs.has(n.input)) status = 'changed';
        }
      }
      if (status) nodeStatus.set(i, status);
    }

    const edgeStatus = new Map();
    for (let i = 0; i < graph.edges.length; i++) {
      const e = graph.edges[i];
      const a = graph.nodes[e.src], b = graph.nodes[e.dst];
      if (!a || !b) continue;
      if (scope === 'input-only') {
        if (changedInputs.has(a.input) || changedInputs.has(b.input)) edgeStatus.set(i, 'affected');
      } else if (graph.level === 1 && addedL1Pairs.has(a.input + '->' + b.input)) {
        edgeStatus.set(i, 'added');
      } else if (graph.level === 2 && addedL2Pairs.has(a.id + '->' + b.id)) {
        edgeStatus.set(i, 'added');
      } else if (graph.level === 3) {
        const tag = e.hierarchy ? 'h' : 'e';
        if (a.tier === 'item' && b.tier === 'item' && addedL3Exact.has(a.id.slice(2) + '->' + b.id.slice(2) + '|' + e.rel + '|' + tag)) {
          edgeStatus.set(i, 'added');
        } else if (addedL3Buckets.has(a.id + '->' + b.id + '|' + tag)) {
          edgeStatus.set(i, 'added');
        }
      }
    }

    return {
      scope, baseRev: diffData.base_rev || null, headRev: diffData.head_rev || null,
      changedInputs: [...changedInputs], nodeStatus, edgeStatus, nodeCounts,
      addedTotal: addedSet.size, changedTotal: changedSet.size, removedCount: Number(diffData.removed_count || 0),
    };
  }

  // ---- 3D-5: Opt-in Live Telemetry Pulse overlay ----
  function parseLivePayload(payload) {
    if (!payload || payload.ok !== true || !payload.active || typeof payload.active !== 'object') return null;
    const active = new Map();
    for (const [k, v] of Object.entries(payload.active)) {
      if (!HEX16_RE.test(k) || !v || typeof v !== 'object' || !v.on) continue;
      const lvl = typeof v.level === 'number' && Number.isFinite(v.level) ? Math.max(0, Math.min(1, v.level)) : 1;
      active.set(k, { on: true, level: lvl, kind: String(v.kind || 'signal') });
    }
    return { at: payload.at || '', active };
  }

  function computeLiveOverlay(graph, networkData, parsedLive) {
    const activeNodes = new Map();
    const activeEdges = new Set();
    if (!graph || !parsedLive || !parsedLive.active || !parsedLive.active.size) {
      return { activeNodes, activeEdges, totalActive: 0 };
    }
    const byInput = new Map(), byKind = new Map();
    if (networkData && Array.isArray(networkData.nodes)) {
      for (let i = 0; i < networkData.nodes.length; i++) {
        const key = networkData.nodes[i][0];
        const info = parsedLive.active.get(key);
        if (!info) continue;
        const [fi, kind] = networkData.kinds[networkData.nodes[i][1]];
        const inp = networkData.inputs[fi];
        byInput.set(inp, (byInput.get(inp) || 0) + 1);
        byKind.set(inp + '/' + kind, (byKind.get(inp + '/' + kind) || 0) + 1);
      }
    }
    for (let i = 0; i < graph.nodes.length; i++) {
      const n = graph.nodes[i];
      if (graph.level === 1 && n.tier === 'source') {
        const c = byInput.get(n.input) || 0;
        if (c > 0) activeNodes.set(i, { count: c, level: 1, kind: 'group' });
      } else if (graph.level === 2 && n.tier === 'kind') {
        const c = byKind.get(n.id) || 0;
        if (c > 0) activeNodes.set(i, { count: c, level: 1, kind: n.kind });
      } else if (graph.level === 3) {
        if (n.tier === 'item') {
          const info = parsedLive.active.get(nodeKey16(n.id));
          if (info) activeNodes.set(i, { count: 1, level: info.level, kind: info.kind });
        } else if (n.tier === 'anchor') {
          const c = byKind.get(n.kindKey) || 0;
          if (c > 0) activeNodes.set(i, { count: c, level: 1, kind: n.kind });
        }
      }
    }
    for (let ei = 0; ei < graph.edges.length; ei++) {
      const e = graph.edges[ei];
      if (activeNodes.has(e.src) || activeNodes.has(e.dst)) activeEdges.add(ei);
    }
    return { activeNodes, activeEdges, totalActive: parsedLive.active.size };
  }

  // ---- 3D-6: Glass-Box Hybrid RAG overlay ----
  function validateAskTrace(trace) {
    if (!trace || typeof trace !== 'object') return null;
    const graphHits = Array.isArray(trace.graph_hits)
      ? trace.graph_hits.filter((h) => h && HEX16_RE.test(h.node_key || '')).slice(0, 64)
      : [];
    const lexicalHits = Array.isArray(trace.lexical_hits)
      ? trace.lexical_hits.filter((h) => h && HEX16_RE.test(h.key || '')).slice(0, 60)
      : [];
    const vectorHits = Array.isArray(trace.vector_hits)
      ? trace.vector_hits.filter((h) => h && HEX16_RE.test(h.source_key || '')).slice(0, 60)
      : [];
    return { graph_hits: graphHits, lexical_hits: lexicalHits, vector_hits: vectorHits, o1_applied: !!trace.o1_applied };
  }

  function _resolveKeyToVisible(graph, networkData, hex16) {
    if (!graph || !HEX16_RE.test(hex16 || '')) return -1;
    if (graph.level === 3) {
      const direct = graph.idToIdx.get('n:' + hex16);
      if (direct !== undefined) return direct;
    }
    if (networkData && Array.isArray(networkData.nodes)) {
      const raw = networkData.nodes.find((r) => r[0] === hex16);
      if (raw) {
        const [fi, kind] = networkData.kinds[raw[1]];
        const inp = networkData.inputs[fi];
        if (graph.level === 1) return graph.idToIdx.get(inp) ?? -1;
        if (graph.level === 2) return graph.idToIdx.get(inp + '/' + kind) ?? -1;
        return graph.idToIdx.get('k:' + inp + '/' + kind) ?? -1;
      }
    }
    return -1;
  }

  function buildAskOverlay(graph, networkData, rawTrace) {
    const trace = validateAskTrace(rawTrace);
    if (!graph || !trace) return null;
    const graphNodes = new Map();
    const lexicalNodes = new Map();
    const graphEdges = new Set();

    for (const h of trace.graph_hits) {
      const idx = _resolveKeyToVisible(graph, networkData, h.node_key);
      if (idx >= 0) {
        const prev = graphNodes.get(idx);
        const hop = Math.max(0, Math.min(3, Number(h.hop || 0)));
        if (prev === undefined || hop < prev) graphNodes.set(idx, hop);
      }
    }
    for (const h of trace.lexical_hits) {
      const idx = _resolveKeyToVisible(graph, networkData, h.key);
      if (idx >= 0) {
        const prev = lexicalNodes.get(idx);
        const rank = Math.max(1, Number(h.rank || 1));
        if (prev === undefined || rank < prev) lexicalNodes.set(idx, rank);
      }
    }
    for (let ei = 0; ei < graph.edges.length; ei++) {
      const e = graph.edges[ei];
      if (graphNodes.has(e.src) && graphNodes.has(e.dst)) graphEdges.add(ei);
    }

    // Group semantic vector hits into floating violet evidence orbs above the graph.
    const byGroup = new Map();
    for (const v of trace.vector_hits) {
      const g = String(v.group || 'evidence');
      if (!byGroup.has(g)) byGroup.set(g, { group: g, hits: [], maxSim: 0 });
      const entry = byGroup.get(g);
      const sim = typeof v.similarity === 'number' && Number.isFinite(v.similarity) ? Math.max(0, Math.min(1, v.similarity)) : 0.5;
      entry.hits.push({ source_key: v.source_key, similarity: sim });
      if (sim > entry.maxSim) entry.maxSim = sim;
    }
    const groups = [...byGroup.values()];
    const vectorOrbs = groups.map((g, gi) => {
      const ang = (gi / Math.max(groups.length, 1)) * Math.PI * 2 + 0.4;
      const rad = groups.length > 1 ? 62 : 0;
      const y = (graph.spatial && graph.spatial.active ? graph.spatial.groundTopY + 95 : graph.radius * 0.65 + 42);
      return {
        id: 'vec:' + g.group,
        group: g.group,
        label: pretty(g.group) + ' (' + g.hits.length + ')',
        maxSim: g.maxSim,
        count: g.hits.length,
        x: Math.cos(ang) * rad,
        y,
        z: Math.sin(ang) * rad,
      };
    });

    return {
      graphNodes,
      lexicalNodes,
      graphEdges,
      vectorOrbs,
      o1Applied: trace.o1_applied,
      counts: { graph: graphNodes.size, lexical: lexicalNodes.size, vector: trace.vector_hits.length },
    };
  }

  // ---- 3D-7: Candidate Synapses overlay ----
  function parseCandidatesPayload(payload) {
    if (!payload || payload.ok !== true || !Array.isArray(payload.candidates)) return null;
    const items = [];
    for (const c of payload.candidates) {
      if (!c || !HEX24_RE.test(c.candidate_id || '') || !HEX16_RE.test(c.src_key || '') || !HEX16_RE.test(c.dst_key || '')) continue;
      items.push({
        candidate_id: c.candidate_id,
        src_key: c.src_key,
        dst_key: c.dst_key,
        rel: String(c.rel || 'related'),
        evidence_count: Number(c.evidence_count || 0),
        caution_flag: c.caution_flag !== false,
        status: String(c.status || 'pending'),
        summary: String(c.summary || ''),
      });
    }
    return {
      revision: payload.revision || 'local',
      notice: payload.notice || null,
      can_decide: !!payload.can_decide,
      candidates: items,
    };
  }

  function buildCandidateOverlay(graph, networkData, parsedPayload) {
    if (!graph || !parsedPayload || !parsedPayload.candidates.length) return null;
    const arcMap = new Map();
    const internalHalos = new Map();
    for (const c of parsedPayload.candidates) {
      const si = _resolveKeyToVisible(graph, networkData, c.src_key);
      const di = _resolveKeyToVisible(graph, networkData, c.dst_key);
      if (si < 0 || di < 0) continue;
      if (si === di) {
        if (!internalHalos.has(si)) internalHalos.set(si, []);
        internalHalos.get(si).push(c);
        continue;
      }
      const key = Math.min(si, di) + '<->' + Math.max(si, di);
      let entry = arcMap.get(key);
      if (!entry) entry = { key, src: si, dst: di, items: [], anyCaution: false };
      entry.items.push(c);
      if (c.caution_flag) entry.anyCaution = true;
      arcMap.set(key, entry);
    }
    return {
      arcs: [...arcMap.values()],
      internalHalos,
      total: parsedPayload.candidates.length,
      canDecide: parsedPayload.can_decide,
      notice: parsedPayload.notice,
    };
  }

  const api = {
    DEFAULT_PALETTE,
    makeRegistry,
    hexToRgb,
    edgeKey,
    relAllowed,
    sortRelCounts,
    toggleDomainSolo,
    distToSegmentSq,
    nodeKey16,
    detailUrlFor,
    hasSpatialPos,
    computeSpatialFrame,
    propagateSpatialAnchors,
    buildView,
    neighborhood,
    shortestPath,
    rawNeighborsOf,
    searchNodes,
    levelForDistance,
    formatDiffSummary,
    computeDiffState,
    parseLivePayload,
    computeLiveOverlay,
    validateAskTrace,
    buildAskOverlay,
    parseCandidatesPayload,
    buildCandidateOverlay,
  };

  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.Neural3DCore = api;
})(typeof globalThis !== 'undefined' ? globalThis : window);
