/* Interactive 3D Neural Knowledge-Graph Explorer (WebGL + HiDPI Canvas2D fallback).
   Zero external dependencies. Supports 3-level semantic zoom (Sources -> Kinds -> Items),
   Detailed view toggle, Auto-zoom, 3D layouts (Force / Galaxy / Layers), directional signal
   pulses, shortest-path tracing, live search, filters, and a built-in ? Help guide drawer. */
(function () {
  'use strict';
  const C = window.Neural3DCore;
  const host = document.getElementById('neural-3d');
  if (!C || !host) return;

  const reducedMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  const fmt = (n) => Number(n || 0).toLocaleString('en-US');

  const st = {
    active: false,
    target: 'workbench',
    snapshot: null,
    network: null,
    networkState: 'idle',
    level: 2,
    detail: false,
    autoZoom: false,
    layout: 'force',
    domains: null,
    knownDomains: new Set(),
    showCross: true,
    showInternal: true,
    showHierarchy: true,
    showWaiting: true,
    showLabels: true,
    showPulses: !reducedMotion(),
    expandedKinds: new Set(),
    expandedItems: new Set(),
    selectedId: null,
    hoveredIdx: -1,
    hopDepth: 0,
    traceFrom: null,
    traceTo: null,
    tracePath: null,
    history: [],
    graph: null,
    graphDirty: false,
    resetCamOnRebuild: false,
    prevPos: new Map(),
    morphT: 1,
    cam: { yaw: 0.55, pitch: 0.28, dist: 245, tx: 0, ty: 0, tz: 0 },
    goal: { yaw: 0.55, pitch: 0.28, dist: 245, tx: 0, ty: 0, tz: 0 },
    projX: new Float32Array(0),
    projY: new Float32Array(0),
    projZ: new Float32Array(0),
    projR: new Float32Array(0),
    projVis: new Uint8Array(0),
    hlNodes: null,
    hlEdges: null,
    pathNodeSet: null,
    pathEdgeSet: null,
    keys: new Set(),
    pointers: new Map(),
    drag: null,
    pinchDist: 0,
    lastTapTime: 0,
    lastTapNode: -1,
    mouseX: 0,
    mouseY: 0,
    mouseIn: false,
    rafId: 0,
    lastTime: 0,
    pulseClock: 0,
    pulses: [],
    rendererKind: 'init',
    filtersOpen: false,
    helpOpen: false,
    inspectorOpen: false,
    loader: null,
  };

  host.innerHTML =
    '<div class="n3d-stage">' +
      '<canvas class="n3d-gl" aria-label="3D neural knowledge graph canvas"></canvas>' +
      '<canvas class="n3d-hud" aria-hidden="true"></canvas>' +
      '<div class="n3d-bar" role="toolbar" aria-label="3D network controls">' +
        '<div class="n3d-seg" role="group" aria-label="Zoom level">' +
          '<button type="button" class="n3d-chip" data-lvl="1" aria-pressed="false" title="Level 1: data sources">1 · Sources</button>' +
          '<button type="button" class="n3d-chip" data-lvl="2" aria-pressed="true" title="Level 2: schema kinds">2 · Kinds</button>' +
          '<button type="button" class="n3d-chip" data-lvl="3" aria-pressed="false" title="Level 3: individual items">3 · Items</button>' +
        '</div>' +
        '<button type="button" class="n3d-chip n3d-detail" data-act="detail" aria-pressed="false" title="Toggle detailed view (V): expand all pathways or all individual items">Detailed view</button>' +
        '<button type="button" class="n3d-chip" data-act="autozoom" aria-pressed="false" title="Automatically shift levels as you zoom in and out">Auto-zoom</button>' +
        '<div class="n3d-seg" role="group" aria-label="3D layout">' +
          '<button type="button" class="n3d-chip" data-lay="force" aria-pressed="true">Force</button>' +
          '<button type="button" class="n3d-chip" data-lay="galaxy" aria-pressed="false">Galaxy</button>' +
          '<button type="button" class="n3d-chip" data-lay="layers" aria-pressed="false">Layers</button>' +
        '</div>' +
        '<div class="n3d-search-wrap">' +
          '<input type="search" class="n3d-search" placeholder="Search sources, kinds, or items…" aria-label="Search 3D network">' +
          '<div class="n3d-results" hidden></div>' +
        '</div>' +
        '<button type="button" class="n3d-chip" data-act="filters" aria-expanded="false">Filters</button>' +
        '<button type="button" class="n3d-chip" data-act="reset" title="Reset 3D camera (R)">Reset</button>' +
        '<button type="button" class="n3d-chip n3d-help-btn" data-act="help" aria-expanded="false" title="How to read and navigate the 3D network (? or H)">? Help</button>' +
      '</div>' +
      '<div class="n3d-filters" hidden role="region" aria-label="Graph filters"></div>' +
      '<div class="n3d-help" hidden role="complementary" aria-label="3D network guide"></div>' +
      '<div class="n3d-banner" hidden role="status"></div>' +
      '<div class="n3d-inspector" role="complementary" hidden aria-label="Node inspector"></div>' +
      '<div class="n3d-status" role="status"></div>' +
    '</div>';

  const stage = host.querySelector('.n3d-stage');
  const glCanvas = host.querySelector('.n3d-gl');
  const hudCanvas = host.querySelector('.n3d-hud');
  const hudCtx = hudCanvas.getContext('2d');
  const searchInput = host.querySelector('.n3d-search');
  const searchBox = host.querySelector('.n3d-results');
  const filtersEl = host.querySelector('.n3d-filters');
  const helpEl = host.querySelector('.n3d-help');
  const bannerEl = host.querySelector('.n3d-banner');
  const inspectorEl = host.querySelector('.n3d-inspector');
  const statusEl = host.querySelector('.n3d-status');

  // ---- WebGL setup with clean Canvas2D fallback ----
  let gl = null;
  let glProg = null;
  let glEdgeBuf = null;
  let glNodeBuf = null;
  let glPulseBuf = null;

  function initWebGL() {
    try {
      gl = glCanvas.getContext('webgl', { antialias: true, alpha: true, powerPreference: 'high-performance' })
        || glCanvas.getContext('experimental-webgl', { antialias: true, alpha: true });
    } catch { gl = null; }
    if (!gl) { st.rendererKind = 'canvas2d'; return; }

    const vsLine =
      'attribute vec3 aPos; attribute vec4 aCol; uniform mat4 uMvp; uniform float uFogStart; uniform float uFogEnd;' +
      'varying vec4 vCol;' +
      'void main(){ vec4 p = uMvp * vec4(aPos, 1.0); gl_Position = p;' +
      ' float fog = clamp((uFogEnd - p.w) / max(1.0, uFogEnd - uFogStart), 0.14, 1.0);' +
      ' vCol = vec4(aCol.rgb, aCol.a * fog); }';
    const fsLine = 'precision mediump float; varying vec4 vCol; void main(){ gl_FragColor = vCol; }';
    const vsPoint =
      'attribute vec3 aPos; attribute vec4 aCol; attribute float aSize; attribute float aKind;' +
      'uniform mat4 uMvp; uniform float uScale; uniform float uDpr;' +
      'varying vec4 vCol; varying float vKind;' +
      'void main(){ vec4 p = uMvp * vec4(aPos, 1.0); gl_Position = p;' +
      ' float depth = max(25.0, p.w);' +
      ' float maxSz = (aKind > 1.5) ? 14.0 * uDpr : 64.0 * uDpr;' +
      ' gl_PointSize = clamp((aSize * uScale * uDpr) / depth, 3.0 * uDpr, maxSz);' +
      ' float fog = clamp(1.12 - depth / 1100.0, 0.25, 1.0);' +
      ' vCol = vec4(aCol.rgb, aCol.a * fog); vKind = aKind; }';
    const fsPoint =
      'precision mediump float; varying vec4 vCol; varying float vKind;' +
      'void main(){ vec2 d = gl_PointCoord - vec2(0.5); float r = length(d) * 2.0;' +
      ' if (r > 1.0) discard;' +
      ' float core = smoothstep(0.42, 0.08, r);' +
      ' float halo = exp(-r * r * 3.8) * 0.58;' +
      ' float ring = (vKind > 0.5) ? smoothstep(0.08, 0.0, abs(r - 0.72)) * 0.85 : 0.0;' +
      ' float pulse = (vKind > 1.5) ? exp(-r * r * 5.2) : 0.0;' +
      ' vec3 col = mix(vCol.rgb, vec3(1.0, 0.99, 0.96), core * 0.62 + pulse * 0.5);' +
      ' float alpha = clamp((core * 0.95 + halo + ring + pulse) * vCol.a, 0.0, 1.0);' +
      ' gl_FragColor = vec4(col, alpha); }';

    const compile = (type, src) => {
      const sh = gl.createShader(type);
      gl.shaderSource(sh, src); gl.compileShader(sh);
      return gl.getShaderParameter(sh, gl.COMPILE_STATUS) ? sh : null;
    };
    const link = (vsrc, fsrc) => {
      const vs = compile(gl.VERTEX_SHADER, vsrc), fs = compile(gl.FRAGMENT_SHADER, fsrc);
      if (!vs || !fs) return null;
      const p = gl.createProgram();
      gl.attachShader(p, vs); gl.attachShader(p, fs); gl.linkProgram(p);
      return gl.getProgramParameter(p, gl.LINK_STATUS) ? p : null;
    };
    const lineP = link(vsLine, fsLine);
    const pointP = link(vsPoint, fsPoint);
    if (!lineP || !pointP) { gl = null; st.rendererKind = 'canvas2d'; return; }

    glProg = {
      line: {
        p: lineP,
        aPos: gl.getAttribLocation(lineP, 'aPos'),
        aCol: gl.getAttribLocation(lineP, 'aCol'),
        uMvp: gl.getUniformLocation(lineP, 'uMvp'),
        uFogStart: gl.getUniformLocation(lineP, 'uFogStart'),
        uFogEnd: gl.getUniformLocation(lineP, 'uFogEnd'),
      },
      point: {
        p: pointP,
        aPos: gl.getAttribLocation(pointP, 'aPos'),
        aCol: gl.getAttribLocation(pointP, 'aCol'),
        aSize: gl.getAttribLocation(pointP, 'aSize'),
        aKind: gl.getAttribLocation(pointP, 'aKind'),
        uMvp: gl.getUniformLocation(pointP, 'uMvp'),
        uScale: gl.getUniformLocation(pointP, 'uScale'),
        uDpr: gl.getUniformLocation(pointP, 'uDpr'),
      },
    };
    glEdgeBuf = gl.createBuffer();
    glNodeBuf = gl.createBuffer();
    glPulseBuf = gl.createBuffer();
    st.rendererKind = 'webgl';
  }
  initWebGL();

  function mat4Perspective(fovRad, aspect, near, far) {
    const f = 1 / Math.tan(fovRad / 2), nf = 1 / (near - far);
    return new Float32Array([f / aspect, 0, 0, 0, 0, f, 0, 0, 0, 0, (far + near) * nf, -1, 0, 0, 2 * far * near * nf, 0]);
  }
  function mat4LookAt(ex, ey, ez, tx, ty, tz) {
    let zx = ex - tx, zy = ey - ty, zz = ez - tz;
    let len = Math.hypot(zx, zy, zz) || 1;
    zx /= len; zy /= len; zz /= len;
    let xx = zz, xy = 0, xz = -zx;
    len = Math.hypot(xx, xy, xz);
    if (len < 1e-5) { xx = 1; xz = 0; } else { xx /= len; xz /= len; }
    const yx = zy * xz - zz * xy, yy = zz * xx - zx * xz, yz = zx * xy - zy * xx;
    return new Float32Array([
      xx, yx, zx, 0, xy, yy, zy, 0, xz, yz, zz, 0,
      -(xx * ex + xy * ey + xz * ez), -(yx * ex + yy * ey + yz * ez), -(zx * ex + zy * ey + zz * ez), 1,
    ]);
  }
  function mat4Mul(a, b) {
    const out = new Float32Array(16);
    for (let c = 0; c < 4; c++) {
      for (let r = 0; r < 4; r++) {
        out[c * 4 + r] = a[r] * b[c * 4] + a[4 + r] * b[c * 4 + 1] + a[8 + r] * b[c * 4 + 2] + a[12 + r] * b[c * 4 + 3];
      }
    }
    return out;
  }
  function cameraEye(c) {
    const cp = Math.cos(c.pitch);
    return [c.tx + Math.sin(c.yaw) * cp * c.dist, c.ty + Math.sin(c.pitch) * c.dist, c.tz + Math.cos(c.yaw) * cp * c.dist];
  }

  let netPromise = null;
  let netGen = 0;
  async function ensureNetwork(force) {
    if (!force && st.networkState === 'live' && st.network) return st.network;
    if (netPromise && !force) return netPromise;
    if (!st.loader) return st.network;
    if (force) {
      netGen++;
      netPromise = null;
    }
    const myGen = netGen;
    const reqTarget = st.target;
    st.networkState = 'loading';
    updateBanner();
    const p = (async () => {
      try {
        const net = await st.loader(reqTarget);
        if (myGen !== netGen) return st.network;
        if (net && Array.isArray(net.nodes)) {
          st.network = net;
          st.networkState = 'live';
          return st.network;
        }
      } catch {
        if (myGen !== netGen) return st.network;
      }
      if (myGen === netGen) {
        st.networkState = st.network ? 'live' : 'unavailable';
      }
      return st.network;
    })();
    netPromise = p;
    const result = await p;
    if (netPromise === p) netPromise = null;
    if (myGen === netGen) updateBanner();
    return result;
  }

  function currentRegistry() {
    return (st.graph && st.graph.registry) || C.makeRegistry(st.snapshot, st.network);
  }

  function rebuildGraph(preserveCam) {
    if (!st.snapshot) return;
    st.prevPos.clear();
    if (st.graph) {
      for (const n of st.graph.nodes) st.prevPos.set(n.id, [n.x, n.y, n.z]);
    }
    const reg = C.makeRegistry(st.snapshot, st.network);
    const allDomKeys = Object.keys(reg.domains);
    if (!st.domains) {
      st.domains = new Set(allDomKeys);
    } else {
      for (const k of allDomKeys) {
        if (!st.knownDomains.has(k)) st.domains.add(k);
      }
      for (const k of [...st.domains]) {
        if (!Object.hasOwn(reg.domains, k)) st.domains.delete(k);
      }
      if (!st.domains.size) st.domains = new Set(allDomKeys);
    }
    st.knownDomains = new Set(allDomKeys);
    st.graph = C.buildView(st.snapshot, st.network, {
      level: st.level,
      detail: st.detail,
      layout: st.layout,
      domains: st.domains,
      showCross: st.showCross,
      showInternal: st.showInternal,
      showHierarchy: st.showHierarchy,
      showWaiting: st.showWaiting,
      expandedKinds: st.expandedKinds,
      expandedItems: st.expandedItems,
    });
    st.graphDirty = false;
    st.resetCamOnRebuild = false;
    st.morphT = (st.prevPos.size && !reducedMotion()) ? 0 : 1;

    const n = st.graph.nodes.length;
    st.projX = new Float32Array(n);
    st.projY = new Float32Array(n);
    st.projZ = new Float32Array(n);
    st.projR = new Float32Array(n);
    st.projVis = new Uint8Array(n);
    st.hoveredIdx = -1;
    st.lastTapNode = -1;
    if (st.selectedId && !st.graph.idToIdx.has(st.selectedId)) {
      st.selectedId = null;
      st.inspectorOpen = false;
    }
    if (st.traceFrom && st.traceTo) {
      if (st.graph.idToIdx.has(st.traceFrom) && st.graph.idToIdx.has(st.traceTo)) {
        st.tracePath = C.shortestPath(st.graph, st.traceFrom, st.traceTo);
      } else {
        st.traceFrom = null; st.traceTo = null; st.tracePath = null;
      }
    } else if (st.traceFrom && !st.graph.idToIdx.has(st.traceFrom)) {
      st.traceFrom = null; st.tracePath = null;
    } else {
      st.tracePath = null;
    }
    recomputeHighlights();
    buildPulses();
    if (!preserveCam) fitCamera();
    syncToolbar();
    if (st.filtersOpen) renderFilters();
    if (st.helpOpen) renderHelp();
    renderInspector();
    renderStatus();
    updateBanner();
  }

  function rebuildCurrent(preserveCam) {
    let fallbackMsg = '';
    if (st.level === 3 && (!st.network || !st.network.nodes || !st.network.nodes.length)) {
      st.level = 2;
      fallbackMsg = 'No individual items available for Level 3 — showing Level 2 schema kinds.';
    }
    rebuildGraph(preserveCam);
    if (fallbackMsg) updateBanner(fallbackMsg);
  }

  function recomputeHighlights() {
    st.hlNodes = null; st.hlEdges = null; st.pathNodeSet = null; st.pathEdgeSet = null;
    if (!st.graph) return;
    if (st.tracePath && st.tracePath.nodes.length) {
      st.pathNodeSet = new Set(st.tracePath.nodes);
      st.pathEdgeSet = new Set(st.tracePath.edges.map((e) => e.edgeIdx));
    }
    if (st.selectedId && st.graph.idToIdx.has(st.selectedId)) {
      const nb = C.neighborhood(st.graph, st.selectedId, st.hopDepth > 0 ? st.hopDepth : 1);
      st.hlNodes = nb.nodeDist;
      st.hlEdges = nb.activeEdges;
    }
  }

  function buildPulses() {
    st.pulses = [];
    if (!st.graph || !st.graph.edges.length) return;
    const edges = st.graph.edges;
    const cap = edges.length > 1500 ? 280 : Math.min(220, edges.length * 2);
    const ranked = edges.map((e, idx) => ({ idx, score: (e.cross ? 3 : 1) + (e.waiting ? 4 : 0) + Math.log2((e.weight || 1) + 1) }));
    ranked.sort((a, b) => b.score - a.score);
    const chosen = ranked.slice(0, Math.min(cap, ranked.length));
    for (let i = 0; i < chosen.length; i++) {
      const ei = chosen[i].idx;
      st.pulses.push({
        edgeIdx: ei,
        phase: (i * 0.6180339887) % 1,
        speed: (edges[ei].waiting ? 0.24 : 0.16) + ((i % 7) * 0.025),
      });
    }
  }

  function fitCamera() {
    const r = st.graph ? Math.max(95, st.graph.radius) : 140;
    const scale = st.layout === 'layers' ? 2.65 : (st.level === 1 ? 2.55 : st.level === 2 ? 2.35 : 2.25);
    st.goal.tx = st.layout === 'layers' ? 10 : 0;
    st.goal.ty = 0; st.goal.tz = 0;
    st.goal.dist = clamp(r * scale, 130, 680);
    st.goal.yaw = st.layout === 'layers' ? 0.14 : st.layout === 'galaxy' ? 0.6 : 0.55;
    st.goal.pitch = st.layout === 'layers' ? 0.16 : st.layout === 'galaxy' ? 0.48 : 0.28;
    if (reducedMotion()) Object.assign(st.cam, st.goal);
  }

  function flyToNode(id, zoomDist) {
    if (!st.graph) return;
    const idx = st.graph.idToIdx.get(id);
    if (idx === undefined) return;
    const n = st.graph.nodes[idx];
    st.goal.tx = n.x; st.goal.ty = n.y; st.goal.tz = n.z;
    st.goal.dist = zoomDist || (st.level === 1 ? 150 : st.level === 2 ? 120 : 88);
    if (reducedMotion()) Object.assign(st.cam, st.goal);
  }

  function nodePos(n) {
    if (st.morphT >= 1) return [n.x, n.y, n.z];
    const prev = st.prevPos.get(n.id);
    if (!prev) return [n.x, n.y, n.z];
    const t = st.morphT * st.morphT * (3 - 2 * st.morphT);
    return [prev[0] + (n.x - prev[0]) * t, prev[1] + (n.y - prev[1]) * t, prev[2] + (n.z - prev[2]) * t];
  }

  function edgeControl(e, ax, ay, az, bx, by, bz, edgeIdx) {
    const mx = (ax + bx) * 0.5, my = (ay + by) * 0.5, mz = (az + bz) * 0.5;
    const dx = bx - ax, dy = by - ay, dz = bz - az;
    const len = Math.hypot(dx, dy, dz) || 1;
    const lift = Math.min(34, len * (e.waiting ? 0.26 : e.cross ? 0.17 : 0.11));
    const fan = ((edgeIdx % 5) - 2) * (e.cross ? 2.6 : 1.8);
    let px = -dz, pz = dx;
    const plen = Math.hypot(px, pz) || 1;
    px /= plen; pz /= plen;
    const radialLen = Math.hypot(mx, my, mz) || 1;
    return [
      mx + (mx / radialLen) * lift * 0.55 + px * fan,
      my + lift * 0.65 + (my / radialLen) * lift * 0.35,
      mz + (mz / radialLen) * lift * 0.55 + pz * fan,
    ];
  }

  async function setLevel(lvl, { keepCam = false, focusId = null } = {}) {
    lvl = Number(lvl);
    const myGen = netGen;
    if (lvl === 3 && !st.network) await ensureNetwork(false);
    if (myGen !== netGen) return;
    st.level = lvl;
    rebuildCurrent(keepCam);
    if (focusId && st.graph && st.graph.idToIdx.has(focusId)) selectNode(focusId, true);
  }

  function setDetail(on) { st.detail = !!on; rebuildGraph(true); }
  function setLayout(lay) { if (['force', 'galaxy', 'layers'].includes(lay)) { st.layout = lay; rebuildGraph(false); } }

  function selectNode(id, fly, { recordHistory = true } = {}) {
    if (!st.graph) return;
    if (id && st.traceFrom && id !== st.traceFrom) {
      if (recordHistory && st.selectedId && st.selectedId !== id) {
        st.history.push(st.selectedId);
        if (st.history.length > 24) st.history.shift();
      }
      const path = C.shortestPath(st.graph, st.traceFrom, id);
      st.traceTo = id; st.tracePath = path; st.selectedId = id; st.inspectorOpen = true;
      recomputeHighlights();
      if (fly) flyToNode(id);
      renderInspector();
      updateBanner(path
        ? 'Path traced: ' + (path.nodes.length - 1) + ((path.nodes.length - 1) === 1 ? ' hop (' : ' hops (') + (path.directed ? 'directed' : 'connected') + ')'
        : 'No path between those nodes in the current filter.');
      return;
    }
    if (recordHistory && st.selectedId && st.selectedId !== id && id) {
      st.history.push(st.selectedId);
      if (st.history.length > 24) st.history.shift();
    }
    st.selectedId = id || null;
    st.inspectorOpen = !!st.selectedId;
    if (!st.selectedId) { st.traceFrom = null; st.traceTo = null; st.tracePath = null; st.hopDepth = 0; }
    recomputeHighlights();
    if (fly && st.selectedId) flyToNode(st.selectedId);
    renderInspector();
    renderStatus();
  }

  function preserveSeededKinds() {
    if (st.graph && st.graph.meta && st.graph.meta.expandedKinds) {
      for (const k of st.graph.meta.expandedKinds) st.expandedKinds.add(k);
    }
  }

  async function jumpToSearchHit(hit) {
    searchBox.hidden = true;
    searchInput.value = '';
    if (hit.requiresLevel3) {
      const myGen = netGen;
      if (!st.network) await ensureNetwork(false);
      if (myGen !== netGen || !st.network || !st.network.nodes || !st.network.nodes.length) return;
      preserveSeededKinds();
      st.level = 3;
      st.expandedItems.add(hit.id);
      for (const nb of C.rawNeighborsOf(st.network, hit.id).slice(0, 32)) st.expandedItems.add(nb);
      rebuildGraph(true);
    }
    selectNode(hit.id, true);
  }

  let edgeVerts = new Float32Array(0);
  let nodeVerts = new Float32Array(0);
  let pulseVerts = new Float32Array(0);

  function renderFrame(now) {
    if (!st.active) { st.rafId = 0; return; }
    st.rafId = requestAnimationFrame(renderFrame);
    const dt = st.lastTime ? Math.min(0.05, (now - st.lastTime) / 1000) : 0.016;
    st.lastTime = now;

    const orbitSpd = 1.65 * dt;
    if (st.keys.has('arrowleft') || st.keys.has('a')) st.goal.yaw -= orbitSpd;
    if (st.keys.has('arrowright') || st.keys.has('d')) st.goal.yaw += orbitSpd;
    if (st.keys.has('arrowup') || st.keys.has('w')) st.goal.pitch = clamp(st.goal.pitch + orbitSpd * 0.75, -1.35, 1.35);
    if (st.keys.has('arrowdown') || st.keys.has('s')) st.goal.pitch = clamp(st.goal.pitch - orbitSpd * 0.75, -1.35, 1.35);
    if (st.keys.has('e') || st.keys.has('=')) st.goal.dist = clamp(st.goal.dist * (1 - 1.5 * dt), 28, 780);
    if (st.keys.has('q') || st.keys.has('-')) st.goal.dist = clamp(st.goal.dist * (1 + 1.5 * dt), 28, 780);

    const ease = reducedMotion() ? 1 : 1 - Math.exp(-10 * dt);
    st.cam.yaw += (st.goal.yaw - st.cam.yaw) * ease;
    st.cam.pitch += (st.goal.pitch - st.cam.pitch) * ease;
    st.cam.dist += (st.goal.dist - st.cam.dist) * ease;
    st.cam.tx += (st.goal.tx - st.cam.tx) * ease;
    st.cam.ty += (st.goal.ty - st.cam.ty) * ease;
    st.cam.tz += (st.goal.tz - st.cam.tz) * ease;
    if (st.morphT < 1) st.morphT = Math.min(1, st.morphT + dt * 2.4);
    if (st.showPulses && !reducedMotion()) st.pulseClock += dt;

    if (st.autoZoom && st.graph && !st.drag) {
      const want = C.levelForDistance(st.cam.dist, st.level, !!(st.network && st.network.nodes && st.network.nodes.length));
      if (want !== st.level) { st.level = want; rebuildGraph(true); }
    }

    const rect = stage.getBoundingClientRect();
    const w = Math.max(1, Math.floor(rect.width)), h = Math.max(1, Math.floor(rect.height));
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    if (glCanvas.width !== Math.floor(w * dpr) || glCanvas.height !== Math.floor(h * dpr)) {
      glCanvas.width = Math.floor(w * dpr); glCanvas.height = Math.floor(h * dpr);
      hudCanvas.width = Math.floor(w * dpr); hudCanvas.height = Math.floor(h * dpr);
    }

    const g = st.graph;
    hudCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
    hudCtx.clearRect(0, 0, w, h);
    if (!g || !g.nodes.length) {
      if (gl) { gl.viewport(0, 0, glCanvas.width, glCanvas.height); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT); }
      return;
    }

    const eye = cameraEye(st.cam);
    const fov = 46 * Math.PI / 180;
    const mvp = mat4Mul(mat4Perspective(fov, w / h, 4, 2400), mat4LookAt(eye[0], eye[1], eye[2], st.cam.tx, st.cam.ty, st.cam.tz));
    const focalScale = (h * 0.5) / Math.tan(fov / 2);

    const nodes = g.nodes, edges = g.edges;
    const posCache = new Float32Array(nodes.length * 3);
    for (let i = 0; i < nodes.length; i++) {
      const p = nodePos(nodes[i]);
      posCache[i * 3] = p[0]; posCache[i * 3 + 1] = p[1]; posCache[i * 3 + 2] = p[2];
      const cx = mvp[0] * p[0] + mvp[4] * p[1] + mvp[8] * p[2] + mvp[12];
      const cy = mvp[1] * p[0] + mvp[5] * p[1] + mvp[9] * p[2] + mvp[13];
      const cw = mvp[3] * p[0] + mvp[7] * p[1] + mvp[11] * p[2] + mvp[15];
      if (cw > 6) {
        st.projX[i] = (cx / cw * 0.5 + 0.5) * w;
        st.projY[i] = (0.5 - cy / cw * 0.5) * h;
        st.projZ[i] = cw;
        st.projR[i] = clamp((nodes[i].size * focalScale) / cw, 2.5, 36);
        st.projVis[i] = (st.projX[i] >= -40 && st.projX[i] <= w + 40 && st.projY[i] >= -40 && st.projY[i] <= h + 40) ? 1 : 0;
      } else {
        st.projVis[i] = 0; st.projZ[i] = 99999;
      }
    }

    const selIdx = st.selectedId ? g.idToIdx.get(st.selectedId) : -1;
    const hasFilter = !!(st.hlNodes || st.pathNodeSet);
    const isolateOnly = st.hopDepth > 0 && st.hlNodes;
    const segs = edges.length > 2200 ? 2 : edges.length > 500 ? 3 : 6;

    if (gl && glProg) drawWebGL(mvp, focalScale, dpr, nodes, edges, posCache, segs, selIdx, hasFilter, isolateOnly);
    else drawCanvas2DFallback(nodes, edges, selIdx, hasFilter, isolateOnly);
    drawOverlay(w, h, nodes, edges, posCache, selIdx, hasFilter, isolateOnly, mvp);
  }

  function drawWebGL(mvp, focalScale, dpr, nodes, edges, posCache, segs, selIdx, hasFilter, isolateOnly) {
    gl.viewport(0, 0, glCanvas.width, glCanvas.height);
    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT);
    gl.disable(gl.DEPTH_TEST);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);

    const neededEdgeFloats = edges.length * segs * 2 * 7;
    if (edgeVerts.length < neededEdgeFloats) edgeVerts = new Float32Array(neededEdgeFloats);
    let eo = 0;
    for (let i = 0; i < edges.length; i++) {
      const e = edges[i];
      if (isolateOnly && !st.hlEdges.has(i) && !(st.pathEdgeSet && st.pathEdgeSet.has(i))) continue;
      const inPath = st.pathEdgeSet && st.pathEdgeSet.has(i);
      const inHl = st.hlEdges && st.hlEdges.has(i);
      let alpha = e.waiting ? 0.52 : e.hierarchy ? 0.16 : e.cross ? 0.34 : 0.22;
      if (edges.length > 1800) alpha *= 0.65;
      if (inPath) alpha = 0.96;
      else if (inHl) alpha = 0.78;
      else if (hasFilter) alpha *= 0.22;
      if (alpha < 0.025) continue;

      const s = e.src, d = e.dst;
      const ax = posCache[s * 3], ay = posCache[s * 3 + 1], az = posCache[s * 3 + 2];
      const bx = posCache[d * 3], by = posCache[d * 3 + 1], bz = posCache[d * 3 + 2];
      const ctrl = edgeControl(e, ax, ay, az, bx, by, bz, i);
      const srgb = inPath ? [240, 185, 110] : e.waiting ? [240, 179, 94] : nodes[s].rgb;
      const drgb = inPath ? [255, 224, 165] : e.waiting ? [240, 179, 94] : nodes[d].rgb;
      const sr = srgb[0] / 255, sg = srgb[1] / 255, sb = srgb[2] / 255;
      const dr = drgb[0] / 255, dg = drgb[1] / 255, db = drgb[2] / 255;

      let px = ax, py = ay, pz = az;
      for (let k = 1; k <= segs; k++) {
        const t = k / segs, u = 1 - t, t0 = (k - 1) / segs;
        const nx = u * u * ax + 2 * u * t * ctrl[0] + t * t * bx;
        const ny = u * u * ay + 2 * u * t * ctrl[1] + t * t * by;
        const nz = u * u * az + 2 * u * t * ctrl[2] + t * t * bz;
        edgeVerts[eo++] = px; edgeVerts[eo++] = py; edgeVerts[eo++] = pz;
        edgeVerts[eo++] = sr + (dr - sr) * t0; edgeVerts[eo++] = sg + (dg - sg) * t0; edgeVerts[eo++] = sb + (db - sb) * t0; edgeVerts[eo++] = alpha;
        edgeVerts[eo++] = nx; edgeVerts[eo++] = ny; edgeVerts[eo++] = nz;
        edgeVerts[eo++] = sr + (dr - sr) * t; edgeVerts[eo++] = sg + (dg - sg) * t; edgeVerts[eo++] = sb + (db - sb) * t; edgeVerts[eo++] = alpha;
        px = nx; py = ny; pz = nz;
      }
    }
    if (eo > 0) {
      const lp = glProg.line;
      gl.useProgram(lp.p);
      gl.uniformMatrix4fv(lp.uMvp, false, mvp);
      gl.uniform1f(lp.uFogStart, st.cam.dist * 0.45);
      gl.uniform1f(lp.uFogEnd, st.cam.dist * 3.1 + 260);
      gl.bindBuffer(gl.ARRAY_BUFFER, glEdgeBuf);
      gl.bufferData(gl.ARRAY_BUFFER, edgeVerts.subarray(0, eo), gl.DYNAMIC_DRAW);
      gl.enableVertexAttribArray(lp.aPos); gl.enableVertexAttribArray(lp.aCol);
      gl.vertexAttribPointer(lp.aPos, 3, gl.FLOAT, false, 28, 0);
      gl.vertexAttribPointer(lp.aCol, 4, gl.FLOAT, false, 28, 12);
      gl.drawArrays(gl.LINES, 0, eo / 7);
      gl.disableVertexAttribArray(lp.aPos); gl.disableVertexAttribArray(lp.aCol);
    }

    const neededNodeFloats = nodes.length * 9;
    if (nodeVerts.length < neededNodeFloats) nodeVerts = new Float32Array(neededNodeFloats);
    let no = 0;
    for (let i = 0; i < nodes.length; i++) {
      const n = nodes[i];
      const inPath = st.pathNodeSet && st.pathNodeSet.has(i);
      const inHl = st.hlNodes && st.hlNodes.has(i);
      if (isolateOnly && !inHl && !inPath) continue;
      const isSel = i === selIdx, isHov = i === st.hoveredIdx;
      const alpha = (hasFilter && !inHl && !inPath && !isSel && !isHov) ? 0.16 : 0.92;
      const rgb = inPath ? [255, 200, 120] : n.rgb;
      let sz = n.size * 2.25;
      if (isSel) sz *= 1.55; else if (isHov || inPath) sz *= 1.32;
      const kindFlag = (isSel || isHov || inPath || n.tier === 'anchor' || n.tier === 'waiting') ? 1.0 : 0.0;
      nodeVerts[no++] = posCache[i * 3]; nodeVerts[no++] = posCache[i * 3 + 1]; nodeVerts[no++] = posCache[i * 3 + 2];
      nodeVerts[no++] = rgb[0] / 255; nodeVerts[no++] = rgb[1] / 255; nodeVerts[no++] = rgb[2] / 255;
      nodeVerts[no++] = alpha; nodeVerts[no++] = sz; nodeVerts[no++] = kindFlag;
    }

    const pp = glProg.point;
    gl.useProgram(pp.p);
    gl.uniformMatrix4fv(pp.uMvp, false, mvp);
    gl.uniform1f(pp.uScale, focalScale);
    gl.uniform1f(pp.uDpr, dpr);
    if (no > 0) {
      gl.bindBuffer(gl.ARRAY_BUFFER, glNodeBuf);
      gl.bufferData(gl.ARRAY_BUFFER, nodeVerts.subarray(0, no), gl.DYNAMIC_DRAW);
      gl.enableVertexAttribArray(pp.aPos); gl.enableVertexAttribArray(pp.aCol);
      gl.enableVertexAttribArray(pp.aSize); gl.enableVertexAttribArray(pp.aKind);
      gl.vertexAttribPointer(pp.aPos, 3, gl.FLOAT, false, 36, 0);
      gl.vertexAttribPointer(pp.aCol, 4, gl.FLOAT, false, 36, 12);
      gl.vertexAttribPointer(pp.aSize, 1, gl.FLOAT, false, 36, 28);
      gl.vertexAttribPointer(pp.aKind, 1, gl.FLOAT, false, 36, 32);
      gl.drawArrays(gl.POINTS, 0, no / 9);
    }

    if (st.showPulses && !reducedMotion()) {
      const activeList = [];
      if (st.tracePath && st.tracePath.edges.length) {
        for (let k = 0; k < st.tracePath.edges.length; k++) {
          const step = st.tracePath.edges[k];
          activeList.push({ edgeIdx: step.edgeIdx, phase: (k * 0.25) % 1, speed: 0.45, forward: step.forward, bright: true });
          activeList.push({ edgeIdx: step.edgeIdx, phase: (k * 0.25 + 0.5) % 1, speed: 0.45, forward: step.forward, bright: true });
        }
      } else if (st.hlEdges && st.hlEdges.size) {
        let count = 0;
        for (const ei of st.hlEdges) {
          if (count++ > 140) break;
          activeList.push({ edgeIdx: ei, phase: (count * 0.37) % 1, speed: 0.34, forward: true, bright: true });
        }
      } else {
        for (const p of st.pulses) activeList.push({ edgeIdx: p.edgeIdx, phase: p.phase, speed: p.speed, forward: true, bright: false });
      }
      const needP = activeList.length * 9;
      if (pulseVerts.length < needP) pulseVerts = new Float32Array(needP);
      let po = 0;
      for (const p of activeList) {
        const e = edges[p.edgeIdx];
        if (!e) continue;
        const s = e.src, d = e.dst;
        const ax = posCache[s * 3], ay = posCache[s * 3 + 1], az = posCache[s * 3 + 2];
        const bx = posCache[d * 3], by = posCache[d * 3 + 1], bz = posCache[d * 3 + 2];
        const ctrl = edgeControl(e, ax, ay, az, bx, by, bz, p.edgeIdx);
        let t = (p.phase + st.pulseClock * p.speed) % 1;
        if (p.forward === false) t = 1 - t;
        const u = 1 - t;
        const rgb = p.bright ? [255, 212, 145] : e.waiting ? [255, 194, 102] : nodes[s].rgb;
        pulseVerts[po++] = u * u * ax + 2 * u * t * ctrl[0] + t * t * bx;
        pulseVerts[po++] = u * u * ay + 2 * u * t * ctrl[1] + t * t * by;
        pulseVerts[po++] = u * u * az + 2 * u * t * ctrl[2] + t * t * bz;
        pulseVerts[po++] = rgb[0] / 255; pulseVerts[po++] = rgb[1] / 255; pulseVerts[po++] = rgb[2] / 255;
        pulseVerts[po++] = p.bright ? 0.92 : 0.72; pulseVerts[po++] = p.bright ? 3.8 : 3.1; pulseVerts[po++] = 2.0;
      }
      if (po > 0) {
        gl.blendFunc(gl.SRC_ALPHA, gl.ONE);
        gl.bindBuffer(gl.ARRAY_BUFFER, glPulseBuf);
        gl.bufferData(gl.ARRAY_BUFFER, pulseVerts.subarray(0, po), gl.DYNAMIC_DRAW);
        gl.vertexAttribPointer(pp.aPos, 3, gl.FLOAT, false, 36, 0);
        gl.vertexAttribPointer(pp.aCol, 4, gl.FLOAT, false, 36, 12);
        gl.vertexAttribPointer(pp.aSize, 1, gl.FLOAT, false, 36, 28);
        gl.vertexAttribPointer(pp.aKind, 1, gl.FLOAT, false, 36, 32);
        gl.drawArrays(gl.POINTS, 0, po / 9);
      }
    }
    gl.disableVertexAttribArray(pp.aPos); gl.disableVertexAttribArray(pp.aCol);
    gl.disableVertexAttribArray(pp.aSize); gl.disableVertexAttribArray(pp.aKind);
  }

  function drawCanvas2DFallback(nodes, edges, selIdx, hasFilter, isolateOnly) {
    hudCtx.lineWidth = 1;
    for (let i = 0; i < edges.length; i++) {
      const e = edges[i];
      if (!st.projVis[e.src] && !st.projVis[e.dst]) continue;
      if (isolateOnly && !st.hlEdges.has(i) && !(st.pathEdgeSet && st.pathEdgeSet.has(i))) continue;
      const inPath = st.pathEdgeSet && st.pathEdgeSet.has(i);
      const inHl = st.hlEdges && st.hlEdges.has(i);
      let a = e.waiting ? 0.55 : e.cross ? 0.34 : 0.2;
      if (inPath) a = 0.95; else if (inHl) a = 0.75; else if (hasFilter) a = 0.06;
      hudCtx.strokeStyle = inPath ? 'rgba(240,185,110,' + a + ')' : 'rgba(' + nodes[e.src].rgb.join(',') + ',' + a + ')';
      hudCtx.beginPath(); hudCtx.moveTo(st.projX[e.src], st.projY[e.src]); hudCtx.lineTo(st.projX[e.dst], st.projY[e.dst]); hudCtx.stroke();
    }
    for (let i = 0; i < nodes.length; i++) {
      if (!st.projVis[i]) continue;
      const n = nodes[i];
      const inPath = st.pathNodeSet && st.pathNodeSet.has(i);
      const inHl = st.hlNodes && st.hlNodes.has(i);
      if (isolateOnly && !inHl && !inPath) continue;
      const a = (!hasFilter || inHl || inPath || i === selIdx || i === st.hoveredIdx) ? 0.95 : 0.18;
      hudCtx.fillStyle = inPath ? 'rgba(255,205,130,' + a + ')' : 'rgba(' + n.rgb.join(',') + ',' + a + ')';
      hudCtx.beginPath(); hudCtx.arc(st.projX[i], st.projY[i], Math.max(2.2, st.projR[i] * 0.52), 0, Math.PI * 2); hudCtx.fill();
    }
  }

  function roundRect(ctx, x, y, w, h, r) {
    ctx.beginPath(); ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x, y + h, r); ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
  }

  function drawOverlay(w, h, nodes, edges, posCache, selIdx, hasFilter, isolateOnly, mvp) {
    if (selIdx >= 0 && st.projVis[selIdx]) {
      hudCtx.strokeStyle = '#f3efe7'; hudCtx.lineWidth = 1.6;
      hudCtx.beginPath(); hudCtx.arc(st.projX[selIdx], st.projY[selIdx], Math.max(10, st.projR[selIdx] * 0.8 + 5), 0, Math.PI * 2); hudCtx.stroke();
    }

    if (st.showLabels && (st.pathEdgeSet || (selIdx >= 0 && st.hlEdges))) {
      const edgeSet = st.pathEdgeSet || st.hlEdges;
      const placed = [];
      let shown = 0;
      hudCtx.font = '500 11px ui-monospace, Consolas, monospace';
      hudCtx.textAlign = 'center'; hudCtx.textBaseline = 'middle';
      for (const ei of edgeSet) {
        if (shown >= 18) break;
        const e = edges[ei];
        if (!e || (!st.pathEdgeSet && e.src !== selIdx && e.dst !== selIdx)) continue;
        const ax = posCache[e.src * 3], ay = posCache[e.src * 3 + 1], az = posCache[e.src * 3 + 2];
        const bx = posCache[e.dst * 3], by = posCache[e.dst * 3 + 1], bz = posCache[e.dst * 3 + 2];
        const ctrl = edgeControl(e, ax, ay, az, bx, by, bz, ei);
        const mx = 0.25 * ax + 0.5 * ctrl[0] + 0.25 * bx, my = 0.25 * ay + 0.5 * ctrl[1] + 0.25 * by, mz = 0.25 * az + 0.5 * ctrl[2] + 0.25 * bz;
        const cx = mvp[0] * mx + mvp[4] * my + mvp[8] * mz + mvp[12];
        const cy = mvp[1] * mx + mvp[5] * my + mvp[9] * mz + mvp[13];
        const cw = mvp[3] * mx + mvp[7] * my + mvp[11] * mz + mvp[15];
        if (cw <= 8) continue;
        const sx = (cx / cw * 0.5 + 0.5) * w, sy = (0.5 - cy / cw * 0.5) * h;
        if (sx < 40 || sx > w - 40 || sy < 56 || sy > h - 42) continue;
        const txt = e.rel + (e.weight > 1 ? ' ×' + e.weight : '');
        const tw = hudCtx.measureText(txt).width + 10;
        if (placed.some((b) => Math.abs(b.x - sx) < (b.w + tw) * 0.52 && Math.abs(b.y - sy) < 18)) continue;
        placed.push({ x: sx, y: sy, w: tw });
        hudCtx.fillStyle = st.pathEdgeSet ? 'rgba(34,25,14,0.88)' : 'rgba(16,16,15,0.82)';
        hudCtx.strokeStyle = st.pathEdgeSet ? 'rgba(224,161,107,0.75)' : 'rgba(243,239,231,0.22)';
        hudCtx.lineWidth = 1;
        roundRect(hudCtx, sx - tw / 2, sy - 9, tw, 18, 5); hudCtx.fill(); hudCtx.stroke();
        hudCtx.fillStyle = st.pathEdgeSet ? '#f6d19e' : '#c6bfb4';
        hudCtx.fillText(txt, sx, sy + 0.5);
        shown++;
      }
    }

    if (st.showLabels) {
      const candidates = [];
      for (let i = 0; i < nodes.length; i++) {
        if (!st.projVis[i]) continue;
        const inPath = st.pathNodeSet && st.pathNodeSet.has(i);
        const inHl = st.hlNodes && st.hlNodes.has(i);
        if (isolateOnly && !inHl && !inPath) continue;
        if (hasFilter && !inHl && !inPath && i !== selIdx && i !== st.hoveredIdx) continue;
        let prio = nodes[i].size * 10 - st.projZ[i] * 0.08;
        if (nodes[i].tier === 'item' && !/ \d+$/.test(nodes[i].label)) prio += 140;
        if (i === selIdx) prio += 10000;
        else if (i === st.hoveredIdx) prio += 9000;
        else if (inPath) prio += 5000;
        else if (inHl) prio += 2000;
        else if (nodes[i].tier === 'source' || nodes[i].tier === 'anchor' || nodes[i].tier === 'waiting') prio += 400;
        candidates.push({ i, prio });
      }
      candidates.sort((a, b) => b.prio - a.prio);
      const maxLabels = w < 560 ? 22 : (st.level === 1 ? 26 : st.level === 2 ? 42 : 34);
      const boxes = [];
      hudCtx.textAlign = 'center'; hudCtx.textBaseline = 'top';
      let drawn = 0;
      for (const c of candidates) {
        if (drawn >= maxLabels) break;
        const i = c.i, n = nodes[i];
        const sx = st.projX[i], sy = st.projY[i] + Math.max(7, st.projR[i] * 0.55) + 4;
        if (sx < 36 || sx > w - 36 || sy < 52 || sy > h - 44) continue;
        const hi = i === selIdx || i === st.hoveredIdx || (st.pathNodeSet && st.pathNodeSet.has(i));
        hudCtx.font = (hi ? '600 12px ' : '500 11.5px ') + 'system-ui, sans-serif';
        const label = n.label.length > 26 && !hi ? n.label.slice(0, 25) + '…' : n.label;
        const tw = hudCtx.measureText(label).width + 12;
        if (!hi && boxes.some((b) => Math.abs(b.x - sx) < (b.w + tw) * 0.52 && Math.abs(b.y - sy) < 20)) continue;
        boxes.push({ x: sx, y: sy, w: tw });
        hudCtx.fillStyle = hi ? 'rgba(20,19,17,0.92)' : 'rgba(14,14,13,0.74)';
        roundRect(hudCtx, sx - tw / 2, sy - 2, tw, 18, 6); hudCtx.fill();
        if (hi) { hudCtx.strokeStyle = n.color; hudCtx.lineWidth = 1.1; hudCtx.stroke(); }
        hudCtx.fillStyle = hi ? '#f3efe7' : 'rgba(243,239,231,0.88)';
        hudCtx.fillText(label, sx, sy + 1);
        drawn++;
      }
    }

    if (st.hoveredIdx >= 0 && st.mouseIn && st.hoveredIdx !== selIdx && w >= 600) {
      const n = nodes[st.hoveredIdx];
      const line1 = n.label;
      const line2 = n.sub + ' · ' + (st.graph.outAdj[st.hoveredIdx].length + st.graph.inAdj[st.hoveredIdx].length) + ' connections';
      hudCtx.font = '600 12.5px system-ui, sans-serif';
      const w1 = hudCtx.measureText(line1).width;
      hudCtx.font = '400 11.5px system-ui, sans-serif';
      const bw = Math.max(w1, hudCtx.measureText(line2).width) + 24;
      const bx = clamp(st.mouseX + 14, 12, w - bw - 12), by = clamp(st.mouseY - 52, 56, h - 76);
      hudCtx.fillStyle = 'rgba(18,18,17,0.94)'; hudCtx.strokeStyle = n.color; hudCtx.lineWidth = 1;
      roundRect(hudCtx, bx, by, bw, 44, 8); hudCtx.fill(); hudCtx.stroke();
      hudCtx.textAlign = 'left'; hudCtx.textBaseline = 'top';
      hudCtx.fillStyle = '#f3efe7'; hudCtx.font = '600 12.5px system-ui, sans-serif'; hudCtx.fillText(line1, bx + 11, by + 7);
      hudCtx.fillStyle = '#c6bfb4'; hudCtx.font = '400 11.5px system-ui, sans-serif'; hudCtx.fillText(line2, bx + 11, by + 24);
    }
  }

  function pickAt(x, y, touch) {
    if (!st.graph) return -1;
    const nodes = st.graph.nodes, isolateOnly = st.hopDepth > 0 && st.hlNodes, pad = touch ? 20 : 12;
    let best = -1, bestDepth = Infinity;
    for (let i = 0; i < nodes.length; i++) {
      if (!st.projVis[i]) continue;
      if (isolateOnly && !st.hlNodes.has(i) && !(st.pathNodeSet && st.pathNodeSet.has(i))) continue;
      const r = Math.max(8, st.projR[i] * 0.65) + pad;
      const dx = st.projX[i] - x, dy = st.projY[i] - y;
      if (dx * dx + dy * dy <= r * r && st.projZ[i] < bestDepth) { bestDepth = st.projZ[i]; best = i; }
    }
    return best;
  }

  function panBy(dx, dy) {
    const scale = st.cam.dist * 0.00145;
    const cy = Math.cos(st.cam.yaw), sy = Math.sin(st.cam.yaw), sp = Math.sin(st.cam.pitch), cp = Math.cos(st.cam.pitch);
    st.goal.tx -= (cy * dx - sy * sp * dy) * scale;
    st.goal.ty += (cp * dy) * scale;
    st.goal.tz -= (-sy * dx - cy * sp * dy) * scale;
  }

  glCanvas.addEventListener('contextmenu', (e) => e.preventDefault());
  glCanvas.addEventListener('pointerdown', (e) => {
    glCanvas.setPointerCapture(e.pointerId);
    const rect = glCanvas.getBoundingClientRect();
    const x = e.clientX - rect.left, y = e.clientY - rect.top;
    st.pointers.set(e.pointerId, { x, y });
    if (st.pointers.size === 1) {
      st.drag = { mode: (e.button === 2 || e.button === 1 || e.shiftKey) ? 'pan' : 'orbit', sx: x, sy: y, lx: x, ly: y, moved: false, touch: e.pointerType === 'touch' };
    } else if (st.pointers.size === 2) {
      const pts = [...st.pointers.values()];
      st.pinchDist = Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y);
      st.drag = { mode: 'pinch', lx: (pts[0].x + pts[1].x) / 2, ly: (pts[0].y + pts[1].y) / 2, moved: true, touch: true };
    }
  });
  glCanvas.addEventListener('pointermove', (e) => {
    const rect = glCanvas.getBoundingClientRect();
    const x = e.clientX - rect.left, y = e.clientY - rect.top;
    st.mouseX = x; st.mouseY = y; st.mouseIn = true;
    if (st.pointers.has(e.pointerId)) st.pointers.set(e.pointerId, { x, y });
    if (st.pointers.size === 2 && st.drag && st.drag.mode === 'pinch') {
      const pts = [...st.pointers.values()];
      const d = Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y);
      if (st.pinchDist > 10 && d > 10) st.goal.dist = clamp(st.goal.dist * (st.pinchDist / d), 28, 780);
      const mx = (pts[0].x + pts[1].x) / 2, my = (pts[0].y + pts[1].y) / 2;
      panBy(mx - st.drag.lx, my - st.drag.ly);
      st.pinchDist = d; st.drag.lx = mx; st.drag.ly = my;
      return;
    }
    if (st.drag && st.pointers.size === 1) {
      const dx = x - st.drag.lx, dy = y - st.drag.ly;
      if (Math.hypot(x - st.drag.sx, y - st.drag.sy) > 5) st.drag.moved = true;
      if (st.drag.mode === 'orbit') {
        st.goal.yaw -= dx * 0.0072;
        st.goal.pitch = clamp(st.goal.pitch + dy * 0.0068, -1.38, 1.38);
      } else { panBy(dx, dy); }
      st.drag.lx = x; st.drag.ly = y;
      return;
    }
    if (e.pointerType !== 'touch') {
      const hit = pickAt(x, y, false);
      st.hoveredIdx = hit;
      glCanvas.style.cursor = hit >= 0 ? 'pointer' : 'grab';
    }
  });
  glCanvas.addEventListener('pointerup', (e) => {
    const rect = glCanvas.getBoundingClientRect();
    const x = e.clientX - rect.left, y = e.clientY - rect.top;
    const wasDrag = st.drag;
    st.pointers.delete(e.pointerId);
    if (!st.pointers.size) st.drag = null;
    if (wasDrag && !wasDrag.moved) {
      const idx = pickAt(x, y, wasDrag.touch);
      if (idx >= 0) {
        const node = st.graph.nodes[idx];
        const now = performance.now();
        const isDbl = idx === st.lastTapNode && now - st.lastTapTime < 380;
        st.lastTapNode = idx; st.lastTapTime = now;
        if (isDbl) handleDoubleActivate(node);
        else selectNode(node.id, false);
      } else if (!st.traceFrom) {
        selectNode(null, false);
      }
    }
  });
  glCanvas.addEventListener('pointercancel', (e) => { st.pointers.delete(e.pointerId); if (!st.pointers.size) st.drag = null; });
  glCanvas.addEventListener('pointerleave', () => { st.mouseIn = false; st.hoveredIdx = -1; });
  glCanvas.addEventListener('wheel', (e) => {
    e.preventDefault();
    st.goal.dist = clamp(st.goal.dist * Math.exp(e.deltaY * 0.00115), 28, 780);
  }, { passive: false });

  async function handleDoubleActivate(node) {
    if (node.tier === 'source') {
      await setLevel(2, { keepCam: true });
      if (!st.graph) return;
      const firstKind = st.graph.nodes.find((n) => n.input === node.input && n.kind !== 'file') || st.graph.nodes.find((n) => n.input === node.input);
      if (firstKind) selectNode(firstKind.id, true);
    } else if (node.tier === 'anchor') {
      preserveSeededKinds();
      st.expandedKinds.add(node.kindKey);
      rebuildGraph(true);
      if (!st.graph) return;
      const first = st.graph.nodes.find((n) => n.kindKey === node.kindKey && n.tier === 'item');
      if (first) selectNode(first.id, true);
    } else if (node.tier === 'kind') {
      const myGen = netGen;
      preserveSeededKinds();
      st.expandedKinds.add(node.id);
      await setLevel(3, { keepCam: false });
      if (myGen !== netGen || !st.graph) return;
      const first = st.graph.nodes.find((n) => n.kindKey === node.id && n.tier === 'item');
      if (first) selectNode(first.id, true);
    } else {
      flyToNode(node.id, 66);
    }
  }

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  function syncToolbar() {
    host.querySelectorAll('[data-lvl]').forEach((b) => b.setAttribute('aria-pressed', String(Number(b.dataset.lvl) === st.level)));
    host.querySelectorAll('[data-lay]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.lay === st.layout)));
    const detBtn = host.querySelector('[data-act="detail"]');
    detBtn.setAttribute('aria-pressed', String(st.detail));
    detBtn.textContent = st.detail ? 'Detailed view: On' : 'Detailed view';
    host.querySelector('[data-act="autozoom"]').setAttribute('aria-pressed', String(st.autoZoom));
    host.querySelector('[data-act="filters"]').setAttribute('aria-expanded', String(st.filtersOpen));
    filtersEl.hidden = !st.filtersOpen;
    const helpBtn = host.querySelector('[data-act="help"]');
    helpBtn.setAttribute('aria-expanded', String(st.helpOpen));
    helpBtn.setAttribute('aria-pressed', String(st.helpOpen));
    helpEl.hidden = !st.helpOpen;
  }

  function renderHelp() {
    const reg = currentRegistry();
    const domEntries = Object.entries(reg.domains).filter(([k]) => k !== 'other');
    const domRows = domEntries.map(([, d]) =>
      '<div class="n3d-hrow">' +
        '<span class="n3d-dot" style="background:' + d.color + '"></span>' +
        '<div><strong>' + esc(d.label) + '</strong><span>' + esc(d.description || 'Domain group') + '</span></div>' +
      '</div>'
    ).join('');
    const layerOrder = [...domEntries].sort((a, b) => a[1].layer - b[1].layer).map(([, d]) => d.label).join(' → ');
    const srcCount = Object.keys((st.snapshot && st.snapshot.graph) || {}).length;
    const kindCount = Object.values((st.snapshot && st.snapshot.graph) || {}).reduce((a, d) => a + Object.keys(d.groups || {}).length, 0);
    const noticeLine = (st.snapshot && st.snapshot.notice)
      ? '<div class="n3d-caution">' + esc(st.snapshot.notice) + '</div>'
      : '';

    helpEl.innerHTML =
      '<div class="n3d-ins-head">' +
        '<div class="n3d-ins-title"><h3>Reading the 3D neural network</h3><div class="n3d-ins-sub">What every dot, wire, spark and control means</div></div>' +
        '<button type="button" class="n3d-close" data-help="close" aria-label="Close help">×</button>' +
      '</div>' +
      '<p class="n3d-hlead">This is the compiled knowledge graph for <strong>' + esc((st.snapshot && st.snapshot.title) || 'this target') + '</strong>. Every glowing dot is a compiled source, type, or item, and every curved wire is a real link between records.</p>' +
      '<div class="n3d-hsec">' +
        '<h4>Try these views</h4>' +
        '<div class="n3d-tours">' +
          '<button type="button" class="n3d-tour" data-tour="hub"><strong>See the busiest hub</strong><small>Level 2 · Detailed view · highlights the most connected kind and its pathways</small></button>' +
          '<button type="button" class="n3d-tour" data-tour="pipeline"><strong>Read the layer pipeline</strong><small>Level 3 · Detailed view · Layers · all items arranged left to right by domain</small></button>' +
          '<button type="button" class="n3d-tour" data-tour="focused"><strong>Browse focused items</strong><small>Level 3 · Focused · key items plus ringed hubs you can double-click to bloom</small></button>' +
        '</div>' +
      '</div>' +
      '<div class="n3d-hsec">' +
        '<h4>Visual key</h4>' +
        '<div class="n3d-hrow"><span class="n3d-sym n3d-sym-orb"></span><div><strong>Glowing dot = Node</strong><span>A data source (L1), item kind (L2), or individual item (L3). Bigger means more items or connections.</span></div></div>' +
        '<div class="n3d-hrow"><span class="n3d-sym n3d-sym-arc"></span><div><strong>Curved wire = Relationship</strong><span>Connects two records by a named link. Fainter wires in L3 show parent-child containment.</span></div></div>' +
        '<div class="n3d-hrow"><span class="n3d-sym n3d-sym-spark"></span><div><strong>Moving spark = Direction</strong><span>Flows from the source holding the reference toward the target it points to. Pauses under reduced motion.</span></div></div>' +
        '<div class="n3d-hrow"><span class="n3d-sym n3d-sym-ring"></span><div><strong>Ringed dot = Special hub</strong><span>Amber rings are unresolved Waiting targets. In Focused L3, ringed dots are collapsed groups — double-click to bloom.</span></div></div>' +
      '</div>' +
      '<div class="n3d-hsec"><h4>Colors (domains)</h4>' + domRows + '</div>' +
      '<div class="n3d-hsec">' +
        '<h4>3 zoom levels & Detailed view</h4>' +
        '<div class="n3d-hitem"><strong>1 · Sources</strong> — Big picture of all ' + fmt(srcCount) + ' compiled inputs. Detailed view adds within-source loops.</div>' +
        '<div class="n3d-hitem"><strong>2 · Kinds</strong> — All ' + fmt(kindCount) + ' schema kinds. Detailed view unbundles every typed pathway.</div>' +
        '<div class="n3d-hitem"><strong>3 · Items</strong> — Individual records. Detailed view On lights up every item and link at once.</div>' +
        '<div class="n3d-hitem"><strong>Auto-zoom</strong> — Scrolling in or out shifts smoothly between Levels 1, 2, and 3.</div>' +
      '</div>' +
      '<div class="n3d-hsec">' +
        '<h4>3 layouts</h4>' +
        '<div class="n3d-hitem"><strong>Force</strong> — Pulls heavily connected hubs toward the center.</div>' +
        '<div class="n3d-hitem"><strong>Galaxy</strong> — Separates each domain into its own 3D orbital cluster.</div>' +
        '<div class="n3d-hitem"><strong>Layers</strong> — Flows left-to-right: ' + esc(layerOrder) + '.</div>' +
      '</div>' +
      '<div class="n3d-hsec">' +
        '<h4>Navigation & shortcuts</h4>' +
        '<div class="n3d-hitem"><strong>Move</strong> — Drag to orbit · Right-drag or Shift-drag to pan · Scroll or pinch to zoom · Click to inspect · Double-click to drill in or bloom.</div>' +
        '<div class="n3d-hitem"><strong>Shortcuts</strong> — <code>WASD</code>/Arrows orbit · <code>Q</code>/<code>E</code> zoom · <code>1</code> <code>2</code> <code>3</code> levels · <code>V</code> Detailed view · <code>/</code> search · <code>R</code> reset · <code>?</code> or <code>H</code> help · <code>Esc</code> close.</div>' +
      '</div>' +
      '<div class="n3d-hsec"><h4>Privacy & truth</h4>' + noticeLine +
        '<div class="n3d-hitem">Read-only local projection with opaque 16-hex node keys and no private contacts, secrets, or raw source bodies. Git remains the source of truth.</div>' +
      '</div>';
  }

  function setHelp(open) {
    st.helpOpen = !!open;
    if (st.helpOpen) {
      if (window.innerWidth <= 640) st.filtersOpen = false;
      renderHelp();
    }
    syncToolbar();
  }

  async function runTour(which) {
    const myGen = netGen;
    const reg = currentRegistry();
    st.autoZoom = false;
    st.domains = new Set(Object.keys(reg.domains));
    st.showCross = true; st.showInternal = true; st.showHierarchy = true; st.showWaiting = true;
    st.hopDepth = 0; st.traceFrom = null; st.traceTo = null; st.tracePath = null;
    if (window.innerWidth <= 640) st.helpOpen = false;
    if (st.filtersOpen) renderFilters();
    if (which === 'hub') {
      st.layout = 'force'; st.detail = true;
      await setLevel(2);
      if (myGen !== netGen || !st.graph) return;
      let bestId = null, bestDeg = -1;
      for (let i = 0; i < st.graph.nodes.length; i++) {
        const n = st.graph.nodes[i];
        if (n.kind === 'file' || n.tier === 'waiting') continue;
        const deg = st.graph.outAdj[i].length + st.graph.inAdj[i].length;
        if (deg > bestDeg) { bestDeg = deg; bestId = n.id; }
      }
      if (!bestId && st.graph.nodes[0]) bestId = st.graph.nodes[0].id;
      if (bestId) selectNode(bestId, true);
    } else if (which === 'pipeline') {
      st.layout = 'layers'; st.detail = true;
      selectNode(null, false);
      await setLevel(3);
      if (myGen !== netGen) return;
      fitCamera();
    } else if (which === 'focused') {
      st.layout = 'force'; st.detail = false;
      st.expandedKinds.clear(); st.expandedItems.clear();
      selectNode(null, false);
      await setLevel(3);
      if (myGen !== netGen) return;
      fitCamera();
    }
    syncToolbar();
  }

  function renderFilters() {
    const reg = currentRegistry();
    const domHtml = Object.entries(reg.domains).filter(([k]) => k !== 'other').map(([k, d]) =>
      '<button type="button" class="n3d-dom" data-dom="' + esc(k) + '" aria-pressed="' + st.domains.has(k) + '">' +
        '<span class="n3d-dot" style="background:' + d.color + '"></span>' + esc(d.label) +
      '</button>'
    ).join('');
    const check = (key, label, on) =>
      '<label class="n3d-chk"><input type="checkbox" data-opt="' + key + '"' + (on ? ' checked' : '') + '> ' + label + '</label>';
    filtersEl.innerHTML =
      '<div class="n3d-fsec"><strong>Domains</strong><div class="n3d-doms">' + domHtml + '</div></div>' +
      '<div class="n3d-fsec"><strong>Relationships & overlays</strong><div class="n3d-opts">' +
        check('showCross', 'Cross-source links', st.showCross) +
        check('showInternal', 'Within-source links', st.showInternal) +
        check('showHierarchy', 'Hierarchy (part of)', st.showHierarchy) +
        check('showWaiting', 'Waiting links', st.showWaiting) +
        check('showLabels', 'Labels', st.showLabels) +
        check('showPulses', 'Signal pulses', st.showPulses) +
      '</div></div>';
  }

  function updateBanner(msg) {
    let text = msg || '';
    if (!text) {
      if (st.traceFrom && !st.tracePath) {
        const fromNode = st.graph && st.graph.nodes[st.graph.idToIdx.get(st.traceFrom)];
        text = 'Tracing from ' + (fromNode ? fromNode.label : 'selection') + ' — click any second node (Esc to cancel)';
      } else if (st.networkState === 'loading') {
        text = 'Loading live item network…';
      }
    }
    bannerEl.textContent = text;
    bannerEl.hidden = !text;
  }

  function renderStatus() {
    if (!st.graph) { statusEl.textContent = 'Waiting for graph snapshot…'; return; }
    const g = st.graph;
    const totalW = g.edges.reduce((a, e) => a + (e.weight || 1), 0);
    statusEl.textContent =
      g.meta.modeLabel + ' · ' + fmt(g.nodes.length) + ' nodes · ' + fmt(g.edges.length) +
      ' pathways (' + fmt(totalW) + ' links) · Drag orbit · Scroll zoom · Click inspect';
  }

  function renderInspector() {
    if (!st.inspectorOpen || !st.selectedId || !st.graph || !st.graph.idToIdx.has(st.selectedId)) {
      inspectorEl.hidden = true;
      return;
    }
    const g = st.graph, idx = g.idToIdx.get(st.selectedId), n = g.nodes[idx];
    const outEdges = g.outAdj[idx].map((ei) => g.edges[ei]);
    const inEdges = g.inAdj[idx].map((ei) => g.edges[ei]);
    const outSum = outEdges.reduce((a, e) => a + (e.weight || 1), 0);
    const inSum = inEdges.reduce((a, e) => a + (e.weight || 1), 0);

    const actions = [];
    if (st.history.length) actions.push('<button type="button" class="n3d-btn" data-ins="back">← Back</button>');
    actions.push('<button type="button" class="n3d-btn" data-ins="focus">Fly here</button>');
    const isoLabel = st.hopDepth === 0 ? 'Isolate: Off' : st.hopDepth === 1 ? 'Isolate: 1-hop' : 'Isolate: 2-hop';
    actions.push('<button type="button" class="n3d-btn" data-ins="isolate" aria-pressed="' + (st.hopDepth > 0) + '">' + isoLabel + '</button>');
    actions.push('<button type="button" class="n3d-btn" data-ins="trace" aria-pressed="' + (!!st.traceFrom) + '">' + (st.traceFrom ? 'Cancel trace' : 'Trace path') + '</button>');
    if (n.tier === 'source') actions.push('<button type="button" class="n3d-btn n3d-btn-accent" data-ins="drill-kinds">Zoom to kinds</button>');
    else if (n.tier === 'kind') actions.push('<button type="button" class="n3d-btn n3d-btn-accent" data-ins="bloom-kind">Bloom items (L3)</button>');
    else if (n.tier === 'anchor') actions.push('<button type="button" class="n3d-btn n3d-btn-accent" data-ins="bloom-anchor">Bloom items</button>');
    else if (n.tier === 'item' && !st.detail) actions.push('<button type="button" class="n3d-btn n3d-btn-accent" data-ins="expand-item">Expand neighbors</button>');
    if (n.atlasId) actions.push('<button type="button" class="n3d-btn" data-ins="atlas">Open in 2D Atlas</button>');

    let cautionHtml = '';
    if ((n.flags & 1) && g.meta.notice) {
      cautionHtml = '<div class="n3d-caution">' + esc(g.meta.notice) + '</div>';
    }

    let pathHtml = '';
    if (st.tracePath && st.tracePath.nodes.length > 1) {
      const steps = st.tracePath.nodes.map((ni, pos) => {
        const pn = g.nodes[ni];
        const edgeRow = pos < st.tracePath.edges.length
          ? '<div class="n3d-hop">' + (st.tracePath.edges[pos].forward ? '↓ ' : '↑ ') + '<code>' + esc(g.edges[st.tracePath.edges[pos].edgeIdx].rel) + '</code></div>'
          : '';
        return '<button type="button" class="n3d-link" data-jump="' + esc(pn.id) + '">' +
          '<span class="n3d-dot" style="background:' + pn.color + '"></span><strong>' + esc(pn.label) + '</strong></button>' + edgeRow;
      }).join('');
      const hops = st.tracePath.nodes.length - 1;
      pathHtml = '<div class="n3d-sec"><h4>Traced path · ' + hops + (hops === 1 ? ' hop' : ' hops') + '</h4>' + steps + '</div>';
    }

    const edgeList = (list, isOut) => {
      if (!list.length) return '';
      const sorted = [...list].sort((a, b) => (b.weight || 1) - (a.weight || 1));
      const rows = sorted.slice(0, 40).map((e) => {
        const other = g.nodes[isOut ? e.dst : e.src];
        return '<button type="button" class="n3d-link" data-jump="' + esc(other.id) + '">' +
          '<span class="n3d-dot" style="background:' + other.color + '"></span>' +
          '<span class="n3d-link-txt"><strong>' + esc(other.label) + '</strong><small>' +
          (isOut ? '→ ' : '← ') + '<code>' + esc(e.rel) + '</code>' + (e.weight > 1 ? ' · ' + fmt(e.weight) : '') +
          '</small></span></button>';
      }).join('');
      const more = sorted.length > 40 ? '<div class="n3d-more">+' + (sorted.length - 40) + ' more connections</div>' : '';
      return '<div class="n3d-sec"><h4>' + (isOut ? 'Outgoing (' + fmt(outSum) + ')' : 'Incoming (' + fmt(inSum) + ')') + '</h4>' + rows + more + '</div>';
    };

    inspectorEl.innerHTML =
      '<div class="n3d-ins-head">' +
        '<span class="n3d-dot" style="background:' + n.color + '"></span>' +
        '<div class="n3d-ins-title"><h3>' + esc(n.label) + '</h3><div class="n3d-ins-sub">' + esc(n.sub) + '</div></div>' +
        '<button type="button" class="n3d-close" data-ins="close" aria-label="Close inspector">×</button>' +
      '</div>' +
      cautionHtml +
      '<div class="n3d-metrics">' +
        '<div><b>' + fmt(n.items) + '</b><span>Items</span></div>' +
        '<div><b>' + fmt(n.claims) + '</b><span>Claims</span></div>' +
        '<div><b>' + fmt(outSum + inSum) + '</b><span>Links</span></div>' +
        '<div><b>' + fmt(n.citations) + '</b><span>Citations</span></div>' +
      '</div>' +
      '<div class="n3d-actions">' + actions.join('') + '</div>' +
      pathHtml + edgeList(outEdges, true) + edgeList(inEdges, false) +
      (!outEdges.length && !inEdges.length ? '<div class="n3d-more">No active links in the current filter.</div>' : '');
    inspectorEl.hidden = false;
  }

  host.addEventListener('click', async (e) => {
    const lvl = e.target.closest('[data-lvl]');
    if (lvl) { st.autoZoom = false; await setLevel(Number(lvl.dataset.lvl)); return; }
    const lay = e.target.closest('[data-lay]');
    if (lay) { setLayout(lay.dataset.lay); return; }
    const act = e.target.closest('[data-act]');
    if (act) {
      const k = act.dataset.act;
      if (k === 'detail') setDetail(!st.detail);
      else if (k === 'autozoom') { st.autoZoom = !st.autoZoom; syncToolbar(); }
      else if (k === 'filters') {
        st.filtersOpen = !st.filtersOpen;
        if (st.filtersOpen) { if (window.innerWidth <= 640) st.helpOpen = false; renderFilters(); }
        syncToolbar();
      } else if (k === 'help') setHelp(!st.helpOpen);
      else if (k === 'reset') { st.hopDepth = 0; st.traceFrom = null; st.traceTo = null; st.tracePath = null; selectNode(null, false); fitCamera(); }
      return;
    }
    if (e.target.closest('[data-help="close"]')) { setHelp(false); return; }
    const tour = e.target.closest('[data-tour]');
    if (tour) { await runTour(tour.dataset.tour); return; }
    const dom = e.target.closest('[data-dom]');
    if (dom) {
      const k = dom.dataset.dom;
      if (st.domains.has(k) && st.domains.size > 1) st.domains.delete(k);
      else st.domains.add(k);
      renderFilters(); rebuildGraph(true); return;
    }
    const jump = e.target.closest('[data-jump]');
    if (jump) { selectNode(jump.dataset.jump, true); return; }
    const ins = e.target.closest('[data-ins]');
    if (ins) {
      const k = ins.dataset.ins;
      const cur = st.selectedId && st.graph ? st.graph.nodes[st.graph.idToIdx.get(st.selectedId)] : null;
      if (k === 'close') selectNode(null, false);
      else if (k === 'back') {
        st.traceFrom = null; st.traceTo = null; st.tracePath = null; updateBanner();
        let prev = st.history.pop();
        while (prev && st.graph && (!st.graph.idToIdx.has(prev) || prev === st.selectedId)) prev = st.history.pop();
        if (prev) selectNode(prev, true, { recordHistory: false });
      } else if (k === 'focus' && cur) flyToNode(cur.id);
      else if (k === 'isolate') { st.hopDepth = (st.hopDepth + 1) % 3; recomputeHighlights(); renderInspector(); }
      else if (k === 'trace' && cur) {
        if (st.traceFrom) { st.traceFrom = null; st.traceTo = null; st.tracePath = null; }
        else { st.traceFrom = cur.id; st.traceTo = null; st.tracePath = null; }
        recomputeHighlights(); renderInspector(); updateBanner();
      } else if ((k === 'drill-kinds' || k === 'bloom-kind' || k === 'bloom-anchor') && cur) {
        await handleDoubleActivate(cur);
      } else if (k === 'expand-item' && cur && st.network) {
        preserveSeededKinds();
        st.expandedItems.add(cur.id);
        for (const nb of C.rawNeighborsOf(st.network, cur.id)) st.expandedItems.add(nb);
        rebuildGraph(true); selectNode(cur.id, false);
      } else if (k === 'atlas' && cur && cur.atlasId) {
        if (window.__neuralAtlas) window.__neuralAtlas.openAtlas(cur.atlasId);
      }
      return;
    }
    const hitBtn = e.target.closest('[data-hit]');
    if (hitBtn && hitBtn._hitData) await jumpToSearchHit(hitBtn._hitData);
  });

  filtersEl.addEventListener('change', (e) => {
    const opt = e.target.dataset && e.target.dataset.opt;
    if (!opt) return;
    st[opt] = !!e.target.checked;
    if (opt === 'showLabels' || opt === 'showPulses') { renderStatus(); return; }
    rebuildGraph(true);
  });

  searchInput.addEventListener('input', () => {
    const q = searchInput.value.trim();
    if (!q || !st.graph) { searchBox.hidden = true; return; }
    const hits = C.searchNodes(st.graph, st.network, q, 14);
    if (!hits.length) { searchBox.innerHTML = '<div class="n3d-nohit">No matching nodes</div>'; searchBox.hidden = false; return; }
    searchBox.replaceChildren();
    for (const h of hits) {
      const b = document.createElement('button');
      b.type = 'button'; b.className = 'n3d-hit'; b.dataset.hit = h.id; b._hitData = h;
      b.innerHTML = '<span class="n3d-dot" style="background:' + h.color + '"></span>' +
        '<span class="n3d-link-txt"><strong>' + esc(h.label) + '</strong><small>' + esc(h.sub) + '</small></span>';
      searchBox.append(b);
    }
    searchBox.hidden = false;
  });
  searchInput.addEventListener('keydown', async (e) => {
    if (e.key === 'Enter') {
      const first = searchBox.querySelector('.n3d-hit');
      if (first && first._hitData) { e.preventDefault(); await jumpToSearchHit(first._hitData); }
    } else if (e.key === 'Escape') { searchBox.hidden = true; searchInput.blur(); }
  });
  document.addEventListener('click', (e) => {
    if (!e.target.closest('.n3d-search-wrap')) searchBox.hidden = true;
    if (st.filtersOpen && !e.target.closest('.n3d-filters') && !e.target.closest('[data-act="filters"]')) {
      st.filtersOpen = false; syncToolbar();
    }
  });
  window.addEventListener('keydown', (e) => {
    if (!st.active) return;
    const typing = e.target.closest && e.target.closest('input,textarea,select');
    if (e.key === '/' && !typing) { e.preventDefault(); searchInput.focus(); return; }
    if (typing) return;
    const k = e.key.toLowerCase();
    if (k === 'escape') {
      if (st.helpOpen) setHelp(false);
      else if (st.traceFrom || st.tracePath) { st.traceFrom = null; st.traceTo = null; st.tracePath = null; recomputeHighlights(); renderInspector(); updateBanner(); }
      else if (st.selectedId) selectNode(null, false);
      else if (st.filtersOpen) { st.filtersOpen = false; syncToolbar(); }
      return;
    }
    if ((e.key === '?' || k === 'h') && !e.ctrlKey && !e.metaKey) { e.preventDefault(); setHelp(!st.helpOpen); return; }
    if (k === '1' || k === '2' || k === '3') { st.autoZoom = false; setLevel(Number(k)); return; }
    if (k === 'v' && !e.ctrlKey && !e.metaKey) { setDetail(!st.detail); return; }
    if (k === 'r' && !e.ctrlKey && !e.metaKey) { fitCamera(); return; }
    st.keys.add(k);
  });
  window.addEventListener('keyup', (e) => st.keys.delete(e.key.toLowerCase()));

  const api = {
    setLoader(fn) { st.loader = fn; },
    setSnapshot(next, preloadedNetwork) {
      const targetChanged = !st.snapshot || next.target !== st.snapshot.target;
      st.snapshot = next;
      st.target = next.target || 'workbench';
      st.graphDirty = true;
      st.resetCamOnRebuild = st.resetCamOnRebuild || targetChanged || !st.graph;
      searchBox.hidden = true;
      if (targetChanged) {
        st.graph = null;
        st.domains = null;
        st.knownDomains = new Set();
        st.expandedKinds.clear();
        st.expandedItems.clear();
        st.selectedId = null;
        st.inspectorOpen = false;
        st.history = [];
        st.traceFrom = null; st.traceTo = null; st.tracePath = null;
        st.hopDepth = 0;
        searchInput.value = '';
      }
      netGen++;
      netPromise = null;
      if (preloadedNetwork) {
        st.network = preloadedNetwork;
        st.networkState = 'live';
      } else {
        st.network = null;
        st.networkState = 'idle';
      }
      if (st.active) {
        const myGen = netGen;
        const keepCam = !st.resetCamOnRebuild && !!st.graph;
        if (st.level === 3 && !st.network) {
          ensureNetwork(false).then(() => {
            if (!st.active || myGen !== netGen) return;
            if (st.level === 3 || st.graphDirty) rebuildCurrent(keepCam);
            else renderStatus();
          });
        } else {
          rebuildCurrent(keepCam);
          if (st.networkState === 'idle') {
            ensureNetwork(false).then(() => {
              if (!st.active || myGen !== netGen) return;
              if (st.level === 3 && (!st.graph || st.graph.level !== 3 || st.graphDirty)) {
                rebuildCurrent(true);
              } else {
                renderStatus();
              }
            });
          }
        }
      }
    },
    async setActive(on) {
      st.active = !!on;
      host.hidden = !st.active;
      if (st.active) {
        const myGen = netGen;
        const needsRebuild = !st.graph || st.graphDirty;
        const keepCam = !st.resetCamOnRebuild && !!st.graph;
        if (needsRebuild && st.snapshot && (st.level !== 3 || st.network)) {
          rebuildCurrent(keepCam);
        } else if (st.graph && !st.graphDirty) {
          syncToolbar();
          renderStatus();
        }
        if (!st.rafId) { st.lastTime = 0; st.rafId = requestAnimationFrame(renderFrame); }
        if (st.networkState === 'idle' || st.networkState === 'loading') {
          await ensureNetwork(false);
          if (!st.active || myGen !== netGen) return;
          if (st.level === 3 || (st.graphDirty && st.snapshot)) {
            rebuildCurrent(!st.resetCamOnRebuild && !!st.graph);
          } else {
            renderStatus();
          }
        } else if (st.graphDirty && st.snapshot) {
          rebuildCurrent(!st.resetCamOnRebuild && !!st.graph);
        }
      } else if (st.rafId) {
        cancelAnimationFrame(st.rafId); st.rafId = 0; st.keys.clear();
      }
    },
    state() {
      return {
        active: st.active,
        target: st.target,
        level: st.level,
        detail: st.detail,
        autoZoom: st.autoZoom,
        layout: st.layout,
        renderer: st.rendererKind,
        nodes: st.graph ? st.graph.nodes.length : 0,
        edges: st.graph ? st.graph.edges.length : 0,
        selected: st.selectedId,
        tracedHops: st.tracePath ? st.tracePath.nodes.length - 1 : 0,
        helpOpen: st.helpOpen,
      };
    },
    setLevel, setDetail, setLayout, selectNode, fitCamera, setHelp,
  };

  window.Neural3D = api;
  window.__neural3d = api;
})();
