/* Interactive 3D Neural Knowledge-Graph Explorer (WebGL + HiDPI Canvas2D fallback).
   Zero external dependencies. Supports:
   - 3-level semantic zoom (Sources -> Kinds -> Items), Detailed view, Auto-zoom
   - 4 layouts (Force, Galaxy, Layers, Spatial with ground compass rings & elevated strata)
   - Volumetric glowing WebGL ribbons + Canvas2D parity (static under prefers-reduced-motion)
   - Direct curved-wire picking, Edge Inspector, and relationship-type filtering
   - Collapsible click-to-solo mini domain legend
   - Diff ("What changed?") overlay across local git revisions or allowlisted open PRs
   - Auto-hidden Live pulse, Glass-Box Hybrid RAG Ask drawer, and Candidate Synapses overlays
   - Built-in ? Help guide with live counts and 1-click guided views */
(function () {
  'use strict';
  const C = window.Neural3DCore;
  const host = document.getElementById('neural-3d');
  if (!C || !host) return;

  const reducedMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  const fmt = (n) => Number(n || 0).toLocaleString('en-US');
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  const LIVE_POLL_MS = 15000;
  const MAX_RIBBONS = 240;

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
    rels: null,
    relQuery: '',
    showCross: true,
    showInternal: true,
    showHierarchy: true,
    showWaiting: true,
    showLabels: true,
    showPulses: !reducedMotion(),
    expandedKinds: new Set(),
    expandedItems: new Set(),
    selectedId: null,
    selectedEdgeKey: null,
    selectedCandArcKey: null,
    hoveredIdx: -1,
    hoveredEdgeIdx: -1,
    hoveredCandArcIdx: -1,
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
    lastEdgeSegs: [],
    lastCandSegs: [],
    hlNodes: null,
    hlEdges: null,
    pathNodeSet: null,
    pathEdgeSet: null,
    // 3D-1 legend
    legendCollapsed: window.innerWidth <= 640,
    // 3D-3 diff
    diffOn: false,
    diffData: null,
    diffView: null,
    // 3D-5 live pulse (opt-in, strictly off by default)
    liveAvailable: false,
    liveOn: false,
    liveData: null,
    liveView: null,
    liveTimer: 0,
    liveErr: '',
    // 3D-6 Glass-Box Ask
    askAvailable: false,
    askOpen: false,
    askMinimized: false,
    askLoading: false,
    askCtrl: null,
    askResponse: null,
    askView: null,
    askErr: '',
    askChannels: { graph: true, lexical: true, vector: true },
    // 3D-7 Candidate Synapses
    candAvailable: false,
    candOn: false,
    candData: null,
    candView: null,
    candErr: '',
    // interaction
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
    services: null,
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
        '<button type="button" class="n3d-chip n3d-detail" data-act="detail" aria-pressed="false" title="Toggle detailed view (V)">Detailed</button>' +
        '<button type="button" class="n3d-chip" data-act="autozoom" aria-pressed="false" title="Shift levels automatically as you zoom">Auto-zoom</button>' +
        '<div class="n3d-seg" role="group" aria-label="3D layout">' +
          '<button type="button" class="n3d-chip" data-lay="force" aria-pressed="true">Force</button>' +
          '<button type="button" class="n3d-chip" data-lay="galaxy" aria-pressed="false">Galaxy</button>' +
          '<button type="button" class="n3d-chip" data-lay="layers" aria-pressed="false">Layers</button>' +
          '<button type="button" class="n3d-chip" data-lay="spatial" aria-pressed="false" title="Place items by local spatial coordinates with elevated abstract layers">Spatial</button>' +
        '</div>' +
        '<button type="button" class="n3d-chip" data-act="diff" aria-pressed="false" title="Highlight additions and changes from the latest commit (C)">Diff</button>' +
        '<button type="button" class="n3d-chip" data-act="live" aria-pressed="false" hidden title="Opt-in read-only live telemetry pulse (L)">Live pulse</button>' +
        '<button type="button" class="n3d-chip n3d-ask-btn" data-act="ask" aria-pressed="false" hidden title="Open Glass-Box Hybrid RAG Ask drawer (G)">Ask</button>' +
        '<button type="button" class="n3d-chip n3d-cand-btn" data-act="candidates" aria-pressed="false" hidden title="Show proposed candidate synapses (K)">Candidates</button>' +
        '<div class="n3d-search-wrap">' +
          '<input type="search" class="n3d-search" placeholder="Search nodes or items…" aria-label="Search 3D network">' +
          '<div class="n3d-results" hidden></div>' +
        '</div>' +
        '<button type="button" class="n3d-chip" data-act="filters" aria-expanded="false">Filters</button>' +
        '<button type="button" class="n3d-chip" data-act="reset" title="Reset 3D camera (R)">Reset</button>' +
        '<button type="button" class="n3d-chip n3d-help-btn" data-act="help" aria-expanded="false" title="How to read and navigate the 3D network (? or H)">? Help</button>' +
      '</div>' +
      '<div class="n3d-subbars">' +
        '<div class="n3d-diff-badge" hidden role="status"></div>' +
        '<div class="n3d-ask-strip" hidden role="region" aria-label="Ask trace channels"></div>' +
        '<div class="n3d-cand-strip" hidden role="region" aria-label="Candidate synapses summary"></div>' +
      '</div>' +
      '<div class="n3d-legend" role="region" aria-label="Domain legend"></div>' +
      '<div class="n3d-filters" hidden role="region" aria-label="Graph filters"></div>' +
      '<div class="n3d-help" hidden role="complementary" aria-label="3D network guide"></div>' +
      '<div class="n3d-ask-drawer" hidden role="complementary" aria-label="Glass-Box Ask"></div>' +
      '<div class="n3d-banner" hidden role="status"></div>' +
      '<div class="n3d-inspector" role="complementary" hidden aria-label="Inspector"></div>' +
      '<div class="n3d-edge-tip" hidden role="tooltip"></div>' +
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
  const legendEl = host.querySelector('.n3d-legend');
  const diffBadgeEl = host.querySelector('.n3d-diff-badge');
  const askStripEl = host.querySelector('.n3d-ask-strip');
  const candStripEl = host.querySelector('.n3d-cand-strip');
  const askDrawerEl = host.querySelector('.n3d-ask-drawer');
  const bannerEl = host.querySelector('.n3d-banner');
  const inspectorEl = host.querySelector('.n3d-inspector');
  const edgeTipEl = host.querySelector('.n3d-edge-tip');
  const statusEl = host.querySelector('.n3d-status');
  const liveBtnEl = host.querySelector('[data-act="live"]');
  const askBtnEl = host.querySelector('[data-act="ask"]');
  const candBtnEl = host.querySelector('[data-act="candidates"]');

  // ---- WebGL setup (lines + volumetric glowing ribbons + point sprites) with Canvas2D fallback ----
  let gl = null;
  let glProg = null;
  let glEdgeBuf = null;
  let glRibbonBuf = null;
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

    const vsRibbon =
      'attribute vec3 aPos; attribute vec3 aTan; attribute vec2 aUv; attribute float aHalfW; attribute vec4 aCol;' +
      'uniform mat4 uMvp; uniform vec2 uRes; uniform float uDpr;' +
      'varying vec2 vUv; varying vec4 vCol;' +
      'void main(){' +
      ' vec4 p0 = uMvp * vec4(aPos, 1.0);' +
      ' vec4 dp = uMvp * vec4(aTan, 0.0);' +
      ' vec2 sTan = (dp.xy * p0.w - p0.xy * dp.w) * uRes;' +
      ' float len = length(sTan);' +
      ' vec2 perp = (len > 0.0001) ? vec2(-sTan.y, sTan.x) / len : vec2(0.0, 1.0);' +
      ' vec2 offNdc = perp * (aUv.y * aHalfW * uDpr * 2.0) / max(uRes, vec2(1.0));' +
      ' gl_Position = vec4(p0.xy + offNdc * p0.w, p0.z, p0.w);' +
      ' float fog = clamp(1.18 - max(25.0, p0.w) / 1400.0, 0.34, 1.0);' +
      ' vUv = aUv; vCol = vec4(aCol.rgb, aCol.a * fog); }';
    const fsRibbon =
      'precision mediump float; uniform float uTime; uniform float uAnimate;' +
      'varying vec2 vUv; varying vec4 vCol;' +
      'void main(){' +
      ' float across = abs(vUv.y);' +
      ' float core = exp(-across * across * 9.0);' +
      ' float halo = exp(-across * across * 2.3) * 0.56;' +
      ' float endFade = smoothstep(0.0, 0.06, vUv.x) * smoothstep(1.0, 0.94, vUv.x);' +
      ' float wave = 0.0;' +
      ' if (uAnimate > 0.5) { float ph = fract(vUv.x * 2.4 - uTime * 0.85); wave = exp(-pow((ph - 0.5) * 4.6, 2.0)) * 0.58; }' +
      ' vec3 col = mix(vCol.rgb, vec3(1.0, 0.98, 0.92), clamp(core * 0.55 + wave * core * 0.8, 0.0, 1.0));' +
      ' float alpha = clamp((core * 0.94 + halo + wave * (core * 0.5 + halo * 0.45)) * vCol.a * (0.45 + 0.55 * endFade), 0.0, 1.0);' +
      ' if (alpha < 0.01) discard;' +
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
    const ribbonP = link(vsRibbon, fsRibbon);
    if (!lineP || !pointP || !ribbonP) { gl = null; st.rendererKind = 'canvas2d'; return; }

    glProg = {
      line: {
        p: lineP,
        aPos: gl.getAttribLocation(lineP, 'aPos'), aCol: gl.getAttribLocation(lineP, 'aCol'),
        uMvp: gl.getUniformLocation(lineP, 'uMvp'), uFogStart: gl.getUniformLocation(lineP, 'uFogStart'), uFogEnd: gl.getUniformLocation(lineP, 'uFogEnd'),
      },
      ribbon: {
        p: ribbonP,
        aPos: gl.getAttribLocation(ribbonP, 'aPos'), aTan: gl.getAttribLocation(ribbonP, 'aTan'),
        aUv: gl.getAttribLocation(ribbonP, 'aUv'), aHalfW: gl.getAttribLocation(ribbonP, 'aHalfW'), aCol: gl.getAttribLocation(ribbonP, 'aCol'),
        uMvp: gl.getUniformLocation(ribbonP, 'uMvp'), uRes: gl.getUniformLocation(ribbonP, 'uRes'),
        uDpr: gl.getUniformLocation(ribbonP, 'uDpr'), uTime: gl.getUniformLocation(ribbonP, 'uTime'), uAnimate: gl.getUniformLocation(ribbonP, 'uAnimate'),
      },
      point: {
        p: pointP,
        aPos: gl.getAttribLocation(pointP, 'aPos'), aCol: gl.getAttribLocation(pointP, 'aCol'),
        aSize: gl.getAttribLocation(pointP, 'aSize'), aKind: gl.getAttribLocation(pointP, 'aKind'),
        uMvp: gl.getUniformLocation(pointP, 'uMvp'), uScale: gl.getUniformLocation(pointP, 'uScale'), uDpr: gl.getUniformLocation(pointP, 'uDpr'),
      },
    };
    glEdgeBuf = gl.createBuffer();
    glRibbonBuf = gl.createBuffer();
    glNodeBuf = gl.createBuffer();
    glPulseBuf = gl.createBuffer();
    st.rendererKind = 'webgl';
  }
  initWebGL();

  // ---- Minimal 4x4 matrix math ----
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

  function projectPoint(mvp, x, y, z, w, h) {
    const cx = mvp[0] * x + mvp[4] * y + mvp[8] * z + mvp[12];
    const cy = mvp[1] * x + mvp[5] * y + mvp[9] * z + mvp[13];
    const cw = mvp[3] * x + mvp[7] * y + mvp[11] * z + mvp[15];
    if (cw <= 1.2) return null;
    return [(cx / cw * 0.5 + 0.5) * w, (0.5 - cy / cw * 0.5) * h, cw];
  }

  // ---- Async data & state probes ----
  let netPromise = null;
  let netGen = 0;
  async function ensureNetwork(force) {
    if (!force && st.networkState === 'live' && st.network) return st.network;
    if (netPromise && !force) return netPromise;
    if (!st.loader) return st.network;
    if (force) { netGen++; netPromise = null; }
    const myGen = netGen, reqTarget = st.target;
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
      if (myGen === netGen) st.networkState = st.network ? 'stale' : 'unavailable';
      return st.network;
    })();
    netPromise = p;
    const res = await p;
    if (netPromise === p) netPromise = null;
    if (myGen === netGen) updateBanner();
    return res;
  }

  async function probeOptionalStates() {
    if (!st.services || st.services.isStatic()) {
      st.liveAvailable = false;
      st.askAvailable = false;
      st.candAvailable = false;
      syncToolbar();
      return;
    }
    const reqTarget = st.target;
    const [liveS, askS, candS] = await Promise.all([
      st.services.fetchLiveState(reqTarget),
      st.services.fetchAskState(reqTarget),
      st.services.fetchCandState(reqTarget),
    ]);
    if (reqTarget !== st.target) return;
    st.liveAvailable = !!(liveS && liveS.available);
    if (!st.liveAvailable && st.liveOn) stopLivePolling();
    st.askAvailable = !!(askS && askS.available);
    if (!st.askAvailable && st.askOpen) closeAskDrawer();
    st.candAvailable = !!(candS && candS.any);
    if (!st.candAvailable && st.candOn) { st.candOn = false; st.candData = null; st.candView = null; }
    syncToolbar();
  }

  // 3D-3 Diff loader
  async function toggleDiff(forceOn) {
    const next = forceOn !== undefined ? !!forceOn : !st.diffOn;
    st.diffOn = next;
    if (!next) {
      st.diffView = null;
      renderDiffBadge();
      syncToolbar();
      return;
    }
    if (!st.services || st.services.isStatic()) {
      st.diffData = null; st.diffView = null;
      updateBanner('Diff requires the live loopback server.');
      st.diffOn = false;
      syncToolbar();
      return;
    }
    const reqTarget = st.target;
    await ensureNetwork(false);
    if (!st.diffOn || reqTarget !== st.target) return;
    try {
      const doc = await st.services.fetchDiff(reqTarget, 'latest');
      if (!st.diffOn || reqTarget !== st.target) return;
      st.diffData = doc;
      recomputeOverlays();
    } catch {
      if (!st.diffOn || reqTarget !== st.target) return;
      st.diffData = null; st.diffView = null;
      updateBanner('Diff unavailable for this checkout.');
    }
    renderDiffBadge();
    syncToolbar();
  }

  function renderDiffBadge() {
    if (!st.diffOn || !st.diffData) { diffBadgeEl.hidden = true; return; }
    const rev = (st.diffData.base_rev ? st.diffData.base_rev + ' → ' : '') + (st.diffData.head_rev || 'HEAD');
    diffBadgeEl.textContent = 'Diff (' + rev + '): ' + C.formatDiffSummary(st.diffData);
    diffBadgeEl.hidden = false;
  }

  // 3D-5 Live pulse polling (strictly opt-in, stops when off/hidden/Atlas)
  async function pollLiveOnce() {
    if (!st.liveOn || !st.active || document.hidden || !st.services) return;
    try {
      const raw = await st.services.fetchLive(st.target);
      if (!st.liveOn) return;
      const parsed = C.parseLivePayload(raw);
      if (!parsed) {
        st.liveErr = 'Live telemetry unavailable';
        st.liveData = null; st.liveView = null;
      } else {
        st.liveErr = '';
        st.liveData = parsed;
        recomputeOverlays();
      }
    } catch {
      st.liveErr = 'Live telemetry unavailable';
      st.liveData = null; st.liveView = null;
    }
    updateBanner();
  }

  function stopLivePolling() {
    st.liveOn = false;
    st.liveErr = '';
    st.liveData = null;
    st.liveView = null;
    if (st.liveTimer) { clearInterval(st.liveTimer); st.liveTimer = 0; }
    syncToolbar();
    updateBanner();
  }

  async function toggleLivePulse() {
    if (!st.liveAvailable) return;
    if (st.liveOn) { stopLivePolling(); return; }
    st.liveOn = true;
    await ensureNetwork(false);
    syncToolbar();
    await pollLiveOnce();
    if (st.liveOn) {
      if (st.liveTimer) clearInterval(st.liveTimer);
      st.liveTimer = setInterval(pollLiveOnce, LIVE_POLL_MS);
    }
  }

  // 3D-6 Glass-Box Hybrid RAG Ask drawer (strictly transient, pure DOM textContent)
  function clearAskState() {
    if (st.askCtrl) { try { st.askCtrl.abort(); } catch {} st.askCtrl = null; }
    st.askLoading = false;
    st.askResponse = null;
    st.askView = null;
    st.askErr = '';
    renderAskStrip();
    if (st.askOpen) renderAskDrawer();
  }

  function closeAskDrawer() {
    st.askOpen = false;
    st.askMinimized = false;
    askDrawerEl.hidden = true;
    clearAskState();
    syncToolbar();
  }

  async function openAskDrawer() {
    if (!st.askAvailable && st.services && !st.services.isStatic()) {
      const askS = await st.services.fetchAskState(st.target);
      st.askAvailable = !!(askS && askS.available);
      syncToolbar();
    }
    if (!st.askAvailable) return;
    await ensureNetwork(false);
    st.askOpen = true;
    st.askMinimized = false;
    st.helpOpen = false;
    helpEl.hidden = true;
    askDrawerEl.hidden = false;
    renderAskDrawer();
    syncToolbar();
    const inp = askDrawerEl.querySelector('.n3d-ask-input');
    if (inp) inp.focus();
  }

  async function submitAsk(questionText) {
    const q = String(questionText || '').trim();
    if (!q || !st.services) return;
    if (st.askCtrl) { try { st.askCtrl.abort(); } catch {} }
    const ctrl = new AbortController();
    st.askCtrl = ctrl;
    st.askLoading = true;
    st.askErr = '';
    renderAskDrawer();
    try {
      const resp = await st.services.runAsk(st.target, q, ctrl.signal);
      if (st.askCtrl !== ctrl) return;
      st.askResponse = resp;
      recomputeOverlays();
    } catch (err) {
      if (ctrl.signal.aborted) return;
      st.askErr = (err && err.message) ? err.message : 'Ask request failed.';
      st.askResponse = null;
      st.askView = null;
    } finally {
      if (st.askCtrl === ctrl) {
        st.askCtrl = null;
        st.askLoading = false;
        renderAskDrawer();
        renderAskStrip();
      }
    }
  }

  function renderAskStrip() {
    if (!st.askView || (!st.askMinimized && st.askOpen)) { askStripEl.hidden = true; return; }
    askStripEl.replaceChildren();
    const mkBtn = (label, ch, cls) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'n3d-strip-chip ' + cls;
      b.setAttribute('aria-pressed', String(st.askChannels[ch]));
      b.textContent = label;
      b.addEventListener('click', () => { st.askChannels[ch] = !st.askChannels[ch]; renderAskStrip(); });
      return b;
    };
    askStripEl.append(
      mkBtn('Graph (' + st.askView.counts.graph + ')', 'graph', 'ch-graph'),
      mkBtn('Exact (' + st.askView.counts.lexical + ')', 'lexical', 'ch-lex'),
      mkBtn('Vector (' + st.askView.counts.vector + ')', 'vector', 'ch-vec'),
    );
    const openBtn = document.createElement('button');
    openBtn.type = 'button'; openBtn.className = 'n3d-strip-chip'; openBtn.textContent = 'Show Ask';
    openBtn.addEventListener('click', () => { st.askMinimized = false; st.askOpen = true; askDrawerEl.hidden = false; renderAskDrawer(); renderAskStrip(); });
    const clrBtn = document.createElement('button');
    clrBtn.type = 'button'; clrBtn.className = 'n3d-strip-chip'; clrBtn.textContent = 'Clear';
    clrBtn.addEventListener('click', closeAskDrawer);
    askStripEl.append(openBtn, clrBtn);
    askStripEl.hidden = false;
  }

  function renderAskDrawer() {
    if (!st.askOpen) { askDrawerEl.hidden = true; return; }
    const prevInput = askDrawerEl.querySelector('.n3d-ask-input');
    const draft = prevInput ? prevInput.value : '';
    askDrawerEl.replaceChildren();

    const head = document.createElement('div');
    head.className = 'n3d-ins-head';
    const titleWrap = document.createElement('div');
    titleWrap.className = 'n3d-ins-title';
    const h3 = document.createElement('h3'); h3.textContent = 'Glass-Box Ask';
    const sub = document.createElement('div'); sub.className = 'n3d-ins-sub'; sub.textContent = 'Transient · grounded citations & live 3D retrieval trace';
    titleWrap.append(h3, sub);
    const minBtn = document.createElement('button');
    minBtn.type = 'button'; minBtn.className = 'n3d-btn'; minBtn.textContent = 'Hide';
    minBtn.addEventListener('click', () => { st.askMinimized = true; st.askOpen = false; askDrawerEl.hidden = true; renderAskStrip(); syncToolbar(); });
    const closeBtn = document.createElement('button');
    closeBtn.type = 'button'; closeBtn.className = 'n3d-close'; closeBtn.textContent = '×'; closeBtn.setAttribute('aria-label', 'Close Ask');
    closeBtn.addEventListener('click', closeAskDrawer);
    head.append(titleWrap, minBtn, closeBtn);

    const form = document.createElement('form');
    form.className = 'n3d-ask-form';
    const inp = document.createElement('input');
    inp.type = 'search'; inp.className = 'n3d-ask-input'; inp.placeholder = 'Ask what this graph knows…';
    inp.value = draft; inp.setAttribute('aria-label', 'Ask question');
    const goBtn = document.createElement('button');
    goBtn.type = 'submit'; goBtn.className = 'n3d-btn n3d-btn-accent'; goBtn.disabled = st.askLoading;
    goBtn.textContent = st.askLoading ? '…' : 'Ask';
    form.append(inp, goBtn);
    form.addEventListener('submit', (e) => { e.preventDefault(); submitAsk(inp.value); });

    askDrawerEl.append(head, form);

    if (st.askErr) {
      const errBox = document.createElement('div');
      errBox.className = 'n3d-caution';
      errBox.textContent = st.askErr;
      askDrawerEl.append(errBox);
    }

    if (st.askResponse) {
      if (st.askResponse.notice && st.askView && st.askView.o1Applied) {
        const warn = document.createElement('div');
        warn.className = 'n3d-caution';
        warn.textContent = st.askResponse.notice;
        askDrawerEl.append(warn);
      }
      const ans = document.createElement('p');
      ans.className = 'n3d-hlead';
      ans.textContent = st.askResponse.answer || '';
      askDrawerEl.append(ans);

      if (st.askView) {
        const chRow = document.createElement('div');
        chRow.className = 'n3d-actions';
        for (const [label, ch, cls] of [
          ['Graph ' + st.askView.counts.graph, 'graph', 'ch-graph'],
          ['Exact ' + st.askView.counts.lexical, 'lexical', 'ch-lex'],
          ['Vector ' + st.askView.counts.vector, 'vector', 'ch-vec'],
        ]) {
          const b = document.createElement('button');
          b.type = 'button'; b.className = 'n3d-strip-chip ' + cls;
          b.setAttribute('aria-pressed', String(st.askChannels[ch]));
          b.textContent = label;
          b.addEventListener('click', () => { st.askChannels[ch] = !st.askChannels[ch]; renderAskDrawer(); });
          chRow.append(b);
        }
        askDrawerEl.append(chRow);
      }

      const cites = st.askResponse.citations || [];
      if (cites.length) {
        const sec = document.createElement('div');
        sec.className = 'n3d-sec';
        const h4 = document.createElement('h4'); h4.textContent = 'Citations (' + cites.length + ')';
        sec.append(h4);
        for (const c of cites) {
          const btn = document.createElement('button');
          btn.type = 'button'; btn.className = 'n3d-link';
          const badge = document.createElement('span');
          badge.className = 'n3d-cite-badge'; badge.textContent = '[' + c.n + ']';
          const txt = document.createElement('span'); txt.className = 'n3d-link-txt';
          const strong = document.createElement('strong'); strong.textContent = c.label || c.place;
          const small = document.createElement('small'); small.textContent = (c.scope || '') + ' · ' + (c.place || '') + (c.standing ? ' · ' + c.standing : '');
          txt.append(strong, small);
          btn.append(badge, txt);
          btn.addEventListener('click', async () => {
            if (!c.node_key) return;
            const nid = 'n:' + c.node_key;
            if (st.level !== 3) {
              st.expandedItems.add(nid);
              await setLevel(3, { keepCam: false, focusId: nid });
            } else {
              if (!st.graph.idToIdx.has(nid)) { st.expandedItems.add(nid); rebuildGraph(true); }
              selectNode(nid, true);
            }
          });
          sec.append(btn);
        }
        askDrawerEl.append(sec);
      }
    }
  }

  // 3D-7 Candidate Synapses
  async function toggleCandidates() {
    if (!st.candAvailable) return;
    st.candOn = !st.candOn;
    if (!st.candOn) {
      st.candData = null; st.candView = null; st.selectedCandArcKey = null;
      renderCandStrip();
      renderInspector();
      syncToolbar();
      return;
    }
    const reqTarget = st.target;
    await ensureNetwork(false);
    if (!st.candOn || reqTarget !== st.target) return;
    try {
      const raw = await st.services.fetchCandidates(reqTarget);
      if (!st.candOn || reqTarget !== st.target) return;
      st.candData = C.parseCandidatesPayload(raw);
      recomputeOverlays();
    } catch {
      if (!st.candOn || reqTarget !== st.target) return;
      st.candData = null; st.candView = null;
      updateBanner('Could not load candidates.');
    }
    renderCandStrip();
    syncToolbar();
  }

  function renderCandStrip() {
    if (!st.candOn || !st.candView) { candStripEl.hidden = true; return; }
    candStripEl.replaceChildren();
    const txt = document.createElement('span');
    txt.textContent = 'Candidates: ' + st.candView.total + ' proposed · ' + st.candView.arcs.length + ' dashed arc(s)';
    candStripEl.append(txt);
    candStripEl.hidden = false;
  }

  function recomputeOverlays() {
    st.diffView = st.diffOn && st.diffData && st.graph ? C.computeDiffState(st.graph, st.network, st.diffData) : null;
    st.liveView = st.liveOn && st.liveData && st.graph ? C.computeLiveOverlay(st.graph, st.network, st.liveData) : null;
    st.askView = st.askResponse && st.askResponse.trace && st.graph ? C.buildAskOverlay(st.graph, st.network, st.askResponse.trace) : null;
    st.candView = st.candOn && st.candData && st.graph ? C.buildCandidateOverlay(st.graph, st.network, st.candData) : null;
    renderDiffBadge();
    renderAskStrip();
    renderCandStrip();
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
      for (const k of allDomKeys) { if (!st.knownDomains.has(k)) st.domains.add(k); }
      for (const k of [...st.domains]) { if (!Object.hasOwn(reg.domains, k)) st.domains.delete(k); }
      if (!st.domains.size) st.domains = new Set(allDomKeys);
    }
    st.knownDomains = new Set(allDomKeys);

    st.graph = C.buildView(st.snapshot, st.network, {
      level: st.level,
      detail: st.detail,
      layout: st.layout,
      domains: st.domains,
      rels: st.rels,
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
    st.hoveredEdgeIdx = -1;
    st.lastTapNode = -1;
    if (st.selectedId && !st.graph.idToIdx.has(st.selectedId)) {
      st.selectedId = null;
      if (!st.selectedEdgeKey && !st.selectedCandArcKey) st.inspectorOpen = false;
    }
    if (st.selectedEdgeKey && !st.graph.edges.some((e) => e.key === st.selectedEdgeKey)) {
      st.selectedEdgeKey = null;
      if (!st.selectedId && !st.selectedCandArcKey) st.inspectorOpen = false;
    }
    if (st.traceFrom && st.traceTo) {
      if (st.graph.idToIdx.has(st.traceFrom) && st.graph.idToIdx.has(st.traceTo)) {
        st.tracePath = C.shortestPath(st.graph, st.traceFrom, st.traceTo);
      } else { st.traceFrom = null; st.traceTo = null; st.tracePath = null; }
    } else if (st.traceFrom && !st.graph.idToIdx.has(st.traceFrom)) {
      st.traceFrom = null; st.tracePath = null;
    } else {
      st.tracePath = null;
    }
    recomputeHighlights();
    recomputeOverlays();
    buildPulses();
    if (!preserveCam) fitCamera();
    syncToolbar();
    renderMiniLegend();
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
    const scale = st.layout === 'layers' ? 2.65 : st.layout === 'spatial' ? 2.4 : (st.level === 1 ? 2.55 : st.level === 2 ? 2.35 : 2.25);
    st.goal.tx = st.layout === 'layers' ? 10 : 0;
    st.goal.ty = st.layout === 'spatial' ? 18 : 0;
    st.goal.tz = 0;
    st.goal.dist = clamp(r * scale, 130, 680);
    st.goal.yaw = st.layout === 'layers' ? 0.14 : st.layout === 'galaxy' ? 0.6 : st.layout === 'spatial' ? 0.42 : 0.55;
    st.goal.pitch = st.layout === 'layers' ? 0.16 : st.layout === 'spatial' ? 0.52 : st.layout === 'galaxy' ? 0.48 : 0.28;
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
    if (lvl === 3 && st.networkState !== 'live') await ensureNetwork(false);
    if (myGen !== netGen) return;
    st.level = lvl;
    rebuildCurrent(keepCam);
    if (focusId && st.graph && st.graph.idToIdx.has(focusId)) selectNode(focusId, true);
  }

  function setDetail(on) { st.detail = !!on; rebuildGraph(true); }
  async function setLayout(lay) {
    if (!['force', 'galaxy', 'layers', 'spatial'].includes(lay)) return;
    const myGen = netGen;
    if (lay === 'spatial' && st.networkState !== 'live') await ensureNetwork(false);
    if (myGen !== netGen) return;
    st.layout = lay;
    rebuildGraph(false);
  }

  function selectNode(id, fly, { recordHistory = true } = {}) {
    if (!st.graph) return;
    st.selectedEdgeKey = null;
    st.selectedCandArcKey = null;
    if (id && st.traceFrom && id !== st.traceFrom) {
      if (recordHistory && st.selectedId && st.selectedId !== id) {
        st.history.push(st.selectedId);
        if (st.history.length > 24) st.history.shift();
      }
      const path = C.shortestPath(st.graph, st.traceFrom, id);
      st.traceTo = id; st.tracePath = path; st.selectedId = id; st.inspectorOpen = true;
      recomputeHighlights();
      renderInspector();
      if (fly) flyToNode(id);
      return;
    }
    if (recordHistory && st.selectedId && st.selectedId !== id) {
      st.history.push(st.selectedId);
      if (st.history.length > 24) st.history.shift();
    }
    st.selectedId = id;
    st.inspectorOpen = !!id;
    if (!id) { st.hopDepth = 0; st.traceFrom = null; st.traceTo = null; st.tracePath = null; }
    recomputeHighlights();
    renderInspector();
    if (id && fly) flyToNode(id);
  }

  function selectEdge(edgeIdx) {
    if (!st.graph || edgeIdx < 0 || edgeIdx >= st.graph.edges.length) return;
    st.selectedId = null;
    st.selectedCandArcKey = null;
    st.selectedEdgeKey = st.graph.edges[edgeIdx].key;
    st.inspectorOpen = true;
    recomputeHighlights();
    renderInspector();
  }

  function selectCandidateArc(arcKey) {
    st.selectedId = null;
    st.selectedEdgeKey = null;
    st.selectedCandArcKey = arcKey;
    st.inspectorOpen = !!arcKey;
    recomputeHighlights();
    renderInspector();
  }

  // ---- Rendering (WebGL + volumetric ribbons + HUD overlays + Canvas2D fallback) ----
  function resizeCanvases() {
    const rect = stage.getBoundingClientRect();
    const w = Math.max(1, Math.floor(rect.width)), h = Math.max(1, Math.floor(rect.height));
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    if (glCanvas.width !== Math.floor(w * dpr) || glCanvas.height !== Math.floor(h * dpr)) {
      glCanvas.width = Math.floor(w * dpr); glCanvas.height = Math.floor(h * dpr);
      hudCanvas.width = Math.floor(w * dpr); hudCanvas.height = Math.floor(h * dpr);
    }
    return { w, h, dpr };
  }

  function pushRibbon(arr, pts, halfW, r, g, b, a) {
    const segs = pts.length - 1;
    for (let s = 0; s < segs; s++) {
      const p0 = pts[s], p1 = pts[s + 1];
      const tx = p1[0] - p0[0], ty = p1[1] - p0[1], tz = p1[2] - p0[2];
      const u0 = s / segs, u1 = (s + 1) / segs;
      const v = (p, u, side) => arr.push(p[0], p[1], p[2], tx, ty, tz, u, side, halfW, r, g, b, a);
      v(p0, u0, -1); v(p0, u0, 1); v(p1, u1, -1);
      v(p1, u1, -1); v(p0, u0, 1); v(p1, u1, 1);
    }
  }

  function renderFrame(dt) {
    if (!st.active || !st.graph) return;
    const { w, h, dpr } = resizeCanvases();
    const smooth = reducedMotion() ? 1 : clamp(dt * 9, 0.08, 0.35);
    st.cam.yaw += (st.goal.yaw - st.cam.yaw) * smooth;
    st.cam.pitch += (st.goal.pitch - st.cam.pitch) * smooth;
    st.cam.dist += (st.goal.dist - st.cam.dist) * smooth;
    st.cam.tx += (st.goal.tx - st.cam.tx) * smooth;
    st.cam.ty += (st.goal.ty - st.cam.ty) * smooth;
    st.cam.tz += (st.goal.tz - st.cam.tz) * smooth;

    const kSpeed = dt * 1.4;
    if (st.keys.has('ArrowLeft') || st.keys.has('a')) st.goal.yaw -= kSpeed;
    if (st.keys.has('ArrowRight') || st.keys.has('d')) st.goal.yaw += kSpeed;
    if (st.keys.has('ArrowUp') || st.keys.has('w')) st.goal.pitch = clamp(st.goal.pitch + kSpeed * 0.7, -1.35, 1.35);
    if (st.keys.has('ArrowDown') || st.keys.has('s')) st.goal.pitch = clamp(st.goal.pitch - kSpeed * 0.7, -1.35, 1.35);

    if (st.morphT < 1) st.morphT = Math.min(1, st.morphT + dt * 3.1);
    if (!reducedMotion()) st.pulseClock += dt;

    if (st.autoZoom && st.graph && !st.drag) {
      const targetLvl = C.levelForDistance(st.cam.dist, st.level, !!(st.network && st.network.nodes && st.network.nodes.length));
      if (targetLvl !== st.level) setLevel(targetLvl, { keepCam: true });
    }

    const eye = cameraEye(st.cam);
    const proj = mat4Perspective(Math.PI / 4, w / h, 2, 4200);
    const view = mat4LookAt(eye[0], eye[1], eye[2], st.cam.tx, st.cam.ty, st.cam.tz);
    const mvp = mat4Mul(proj, view);

    const nodes = st.graph.nodes;
    const edges = st.graph.edges;
    const nPos = new Array(nodes.length);
    for (let i = 0; i < nodes.length; i++) {
      const p = nodePos(nodes[i]);
      nPos[i] = p;
      const pr = projectPoint(mvp, p[0], p[1], p[2], w, h);
      if (pr) {
        st.projX[i] = pr[0]; st.projY[i] = pr[1]; st.projZ[i] = pr[2];
        st.projR[i] = clamp((nodes[i].size * 185) / Math.max(25, pr[2]), 4, 34);
        st.projVis[i] = 1;
      } else {
        st.projVis[i] = 0;
      }
    }

    const selectedEdgeIdx = st.selectedEdgeKey ? edges.findIndex((e) => e.key === st.selectedEdgeKey) : -1;
    const hasFocus = !!(st.hlNodes || st.pathNodeSet || selectedEdgeIdx >= 0 || st.diffView || st.askView);
    const curveSegs = edges.length > 1500 ? 3 : edges.length > 400 ? 5 : 8;
    const lineData = [];
    const ribbonData = [];
    const edgeSegs2D = [];
    let ribbonCount = 0;

    for (let ei = 0; ei < edges.length; ei++) {
      const e = edges[ei];
      const a = nPos[e.src], b = nPos[e.dst];
      const ctrl = edgeControl(e, a[0], a[1], a[2], b[0], b[1], b[2], ei);
      const onPath = st.pathEdgeSet && st.pathEdgeSet.has(ei);
      const isSelEdge = ei === selectedEdgeIdx || ei === st.hoveredEdgeIdx;
      const onHl = st.hlEdges && st.hlEdges.has(ei);
      const diffSt = st.diffView && st.diffView.edgeStatus.get(ei);
      const askGraph = st.askView && st.askChannels.graph && st.askView.graphEdges.has(ei);
      const liveHit = st.liveView && st.liveView.activeEdges.has(ei);

      let rgb = e.waiting ? [240, 179, 94] : e.hierarchy ? [142, 175, 224] : nodes[e.src].rgb;
      let alpha = e.waiting ? 0.55 : e.hierarchy ? 0.16 : e.cross ? 0.34 : 0.24;
      let ribbonW = 0;

      if (onPath) { rgb = [255, 206, 112]; alpha = 0.96; ribbonW = 4.6; }
      else if (askGraph) { rgb = [238, 179, 92]; alpha = 0.94; ribbonW = 4.2; }
      else if (diffSt === 'added') { rgb = [82, 232, 168]; alpha = 0.92; ribbonW = 3.8; }
      else if (diffSt === 'affected') { rgb = [245, 184, 92]; alpha = 0.72; ribbonW = 2.6; }
      else if (isSelEdge) { rgb = [255, 222, 140]; alpha = 0.96; ribbonW = 4.2; }
      else if (liveHit) { rgb = [94, 234, 245]; alpha = 0.85; ribbonW = 3.0; }
      else if (onHl) { alpha = 0.78; ribbonW = 2.4; }
      else if (hasFocus) { alpha = 0.05; }

      const segs = ribbonW > 0 ? Math.max(curveSegs, 8) : curveSegs;
      const pts3 = [];
      const pts2 = [];
      for (let s = 0; s <= segs; s++) {
        const t = s / segs, u = 1 - t;
        const px = u * u * a[0] + 2 * u * t * ctrl[0] + t * t * b[0];
        const py = u * u * a[1] + 2 * u * t * ctrl[1] + t * t * b[1];
        const pz = u * u * a[2] + 2 * u * t * ctrl[2] + t * t * b[2];
        pts3.push([px, py, pz]);
        const pr = projectPoint(mvp, px, py, pz, w, h);
        pts2.push(pr ? [pr[0], pr[1]] : null);
      }
      if (alpha >= 0.12) edgeSegs2D.push({ ei, pts: pts2, rgb, alpha, ribbonW });

      const r = rgb[0] / 255, g = rgb[1] / 255, bl = rgb[2] / 255;
      if (ribbonW > 0 && ribbonCount < MAX_RIBBONS) {
        pushRibbon(ribbonData, pts3, ribbonW, r, g, bl, alpha);
        ribbonCount++;
      } else {
        for (let s = 0; s < segs; s++) {
          const p0 = pts3[s], p1 = pts3[s + 1];
          lineData.push(p0[0], p0[1], p0[2], r, g, bl, alpha, p1[0], p1[1], p1[2], r, g, bl, alpha);
        }
      }
    }
    st.lastEdgeSegs = edgeSegs2D;

    const nodeData = [];
    for (let i = 0; i < nodes.length; i++) {
      const n = nodes[i], p = nPos[i];
      const isSel = n.id === st.selectedId;
      const isHov = i === st.hoveredIdx;
      const onPath = st.pathNodeSet && st.pathNodeSet.has(i);
      const onHl = st.hlNodes && st.hlNodes.has(i);
      const diffSt = st.diffView && st.diffView.nodeStatus.get(i);
      const liveSt = st.liveView && st.liveView.activeNodes.get(i);
      const askG = st.askView && st.askChannels.graph && st.askView.graphNodes.has(i);
      const askL = st.askView && st.askChannels.lexical && st.askView.lexicalNodes.has(i);

      let rgb = n.rgb, alpha = 0.94, sz = n.size * 2.15, kind = n.tier === 'anchor' ? 1 : 0;
      if (isSel || onPath) { sz *= 1.4; kind = 1; alpha = 1; }
      else if (askG) { rgb = [242, 184, 96]; sz *= 1.32; kind = 1; alpha = 1; }
      else if (askL) { rgb = [102, 196, 255]; sz *= 1.28; kind = 1; alpha = 1; }
      else if (diffSt === 'added') { rgb = [82, 232, 168]; sz *= 1.32; kind = 1; alpha = 1; }
      else if (diffSt === 'changed') { rgb = [245, 184, 92]; sz *= 1.22; kind = 1; alpha = 1; }
      else if (liveSt) { rgb = [94, 234, 245]; sz *= 1.28; kind = 1; alpha = 1; }
      else if (isHov) { sz *= 1.22; alpha = 1; }
      else if (hasFocus && !onHl) { alpha = 0.16; }

      nodeData.push(p[0], p[1], p[2], rgb[0] / 255, rgb[1] / 255, rgb[2] / 255, alpha, sz, kind);
    }

    const pulseData = [];
    if (st.showPulses && !reducedMotion()) {
      for (const pl of st.pulses) {
        const e = edges[pl.edgeIdx];
        if (!e) continue;
        const a = nPos[e.src], b = nPos[e.dst];
        const ctrl = edgeControl(e, a[0], a[1], a[2], b[0], b[1], b[2], pl.edgeIdx);
        const isLive = st.liveView && st.liveView.activeEdges.has(pl.edgeIdx);
        const t = (pl.phase + st.pulseClock * pl.speed * (isLive ? 2.2 : 1)) % 1;
        const u = 1 - t;
        const px = u * u * a[0] + 2 * u * t * ctrl[0] + t * t * b[0];
        const py = u * u * a[1] + 2 * u * t * ctrl[1] + t * t * b[1];
        const pz = u * u * a[2] + 2 * u * t * ctrl[2] + t * t * b[2];
        const rgb = isLive ? [94, 234, 245] : e.waiting ? [240, 179, 94] : [255, 224, 168];
        const alpha = hasFocus && !(st.hlEdges && st.hlEdges.has(pl.edgeIdx)) && !isLive ? 0.1 : 0.9;
        pulseData.push(px, py, pz, rgb[0] / 255, rgb[1] / 255, rgb[2] / 255, alpha, isLive ? 4.2 : 2.8, 2);
      }
    }

    if (gl && glProg) {
      gl.viewport(0, 0, glCanvas.width, glCanvas.height);
      gl.clearColor(0, 0, 0, 0);
      gl.clear(gl.COLOR_BUFFER_BIT);
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.SRC_ALPHA, gl.ONE);

      // 1. Thin base lines
      if (lineData.length) {
        gl.useProgram(glProg.line.p);
        gl.uniformMatrix4fv(glProg.line.uMvp, false, mvp);
        gl.uniform1f(glProg.line.uFogStart, 200);
        gl.uniform1f(glProg.line.uFogEnd, 1450);
        gl.bindBuffer(gl.ARRAY_BUFFER, glEdgeBuf);
        gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(lineData), gl.DYNAMIC_DRAW);
        gl.enableVertexAttribArray(glProg.line.aPos);
        gl.enableVertexAttribArray(glProg.line.aCol);
        gl.vertexAttribPointer(glProg.line.aPos, 3, gl.FLOAT, false, 28, 0);
        gl.vertexAttribPointer(glProg.line.aCol, 4, gl.FLOAT, false, 28, 12);
        gl.drawArrays(gl.LINES, 0, lineData.length / 7);
        gl.disableVertexAttribArray(glProg.line.aPos);
        gl.disableVertexAttribArray(glProg.line.aCol);
      }
      // 2. Volumetric glowing ribbons (3D-1)
      if (ribbonData.length) {
        gl.useProgram(glProg.ribbon.p);
        gl.uniformMatrix4fv(glProg.ribbon.uMvp, false, mvp);
        gl.uniform2f(glProg.ribbon.uRes, glCanvas.width, glCanvas.height);
        gl.uniform1f(glProg.ribbon.uDpr, dpr);
        gl.uniform1f(glProg.ribbon.uTime, st.pulseClock);
        gl.uniform1f(glProg.ribbon.uAnimate, reducedMotion() ? 0.0 : 1.0);
        gl.bindBuffer(gl.ARRAY_BUFFER, glRibbonBuf);
        gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(ribbonData), gl.DYNAMIC_DRAW);
        const stride = 13 * 4;
        gl.enableVertexAttribArray(glProg.ribbon.aPos);
        gl.enableVertexAttribArray(glProg.ribbon.aTan);
        gl.enableVertexAttribArray(glProg.ribbon.aUv);
        gl.enableVertexAttribArray(glProg.ribbon.aHalfW);
        gl.enableVertexAttribArray(glProg.ribbon.aCol);
        gl.vertexAttribPointer(glProg.ribbon.aPos, 3, gl.FLOAT, false, stride, 0);
        gl.vertexAttribPointer(glProg.ribbon.aTan, 3, gl.FLOAT, false, stride, 12);
        gl.vertexAttribPointer(glProg.ribbon.aUv, 2, gl.FLOAT, false, stride, 24);
        gl.vertexAttribPointer(glProg.ribbon.aHalfW, 1, gl.FLOAT, false, stride, 32);
        gl.vertexAttribPointer(glProg.ribbon.aCol, 4, gl.FLOAT, false, stride, 36);
        gl.drawArrays(gl.TRIANGLES, 0, ribbonData.length / 13);
        gl.disableVertexAttribArray(glProg.ribbon.aPos);
        gl.disableVertexAttribArray(glProg.ribbon.aTan);
        gl.disableVertexAttribArray(glProg.ribbon.aUv);
        gl.disableVertexAttribArray(glProg.ribbon.aHalfW);
        gl.disableVertexAttribArray(glProg.ribbon.aCol);
      }
      // 3. Point sprites (nodes & pulses)
      gl.useProgram(glProg.point.p);
      gl.uniformMatrix4fv(glProg.point.uMvp, false, mvp);
      gl.uniform1f(glProg.point.uScale, 185);
      gl.uniform1f(glProg.point.uDpr, dpr);
      const drawPoints = (buf, arr) => {
        if (!arr.length) return;
        gl.bindBuffer(gl.ARRAY_BUFFER, buf);
        gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(arr), gl.DYNAMIC_DRAW);
        gl.enableVertexAttribArray(glProg.point.aPos);
        gl.enableVertexAttribArray(glProg.point.aCol);
        gl.enableVertexAttribArray(glProg.point.aSize);
        gl.enableVertexAttribArray(glProg.point.aKind);
        gl.vertexAttribPointer(glProg.point.aPos, 3, gl.FLOAT, false, 36, 0);
        gl.vertexAttribPointer(glProg.point.aCol, 4, gl.FLOAT, false, 36, 12);
        gl.vertexAttribPointer(glProg.point.aSize, 1, gl.FLOAT, false, 36, 28);
        gl.vertexAttribPointer(glProg.point.aKind, 1, gl.FLOAT, false, 36, 32);
        gl.drawArrays(gl.POINTS, 0, arr.length / 9);
        gl.disableVertexAttribArray(glProg.point.aPos);
        gl.disableVertexAttribArray(glProg.point.aCol);
        gl.disableVertexAttribArray(glProg.point.aSize);
        gl.disableVertexAttribArray(glProg.point.aKind);
      };
      drawPoints(glNodeBuf, nodeData);
      drawPoints(glPulseBuf, pulseData);
    } else {
      drawCanvas2DFallback(w, h, dpr, edgeSegs2D, nodes);
    }

    drawHud(w, h, dpr, mvp, nPos, nodes);
  }

  function drawCanvas2DFallback(w, h, dpr, edgeSegs2D, nodes) {
    const ctx = glCanvas.getContext('2d');
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    for (const seg of edgeSegs2D) {
      ctx.beginPath();
      let started = false;
      for (const pt of seg.pts) {
        if (!pt) { started = false; continue; }
        if (!started) { ctx.moveTo(pt[0], pt[1]); started = true; } else ctx.lineTo(pt[0], pt[1]);
      }
      ctx.strokeStyle = 'rgba(' + seg.rgb[0] + ',' + seg.rgb[1] + ',' + seg.rgb[2] + ',' + seg.alpha + ')';
      ctx.lineWidth = seg.ribbonW > 0 ? Math.max(2.4, seg.ribbonW * 0.85) : 1;
      ctx.stroke();
    }
    for (let i = 0; i < nodes.length; i++) {
      if (!st.projVis[i]) continue;
      const n = nodes[i], x = st.projX[i], y = st.projY[i], r = Math.max(3, st.projR[i] * 0.45);
      ctx.beginPath();
      ctx.arc(x, y, r, 0, Math.PI * 2);
      ctx.fillStyle = n.color;
      ctx.fill();
    }
  }

  function drawHud(w, h, dpr, mvp, nPos, nodes) {
    hudCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
    hudCtx.clearRect(0, 0, w, h);

    // 3D-4 Spatial ground-plane compass rings (N/E/S/W)
    if (st.graph.spatial && st.graph.spatial.active) {
      const rings = st.graph.spatial.rings || [50, 100, 200];
      const sc = st.graph.spatial.scale || 1;
      hudCtx.save();
      hudCtx.strokeStyle = 'rgba(243,239,231,0.12)';
      hudCtx.lineWidth = 1;
      for (const rr of rings) {
        const rad = rr * sc;
        hudCtx.beginPath();
        let moved = false;
        for (let k = 0; k <= 48; k++) {
          const a = (k / 48) * Math.PI * 2;
          const pt = projectPoint(mvp, Math.cos(a) * rad, 0, Math.sin(a) * rad, w, h);
          if (!pt) { moved = false; continue; }
          if (!moved) { hudCtx.moveTo(pt[0], pt[1]); moved = true; } else hudCtx.lineTo(pt[0], pt[1]);
        }
        hudCtx.stroke();
      }
      const outer = rings[rings.length - 1] * sc + 10;
      hudCtx.font = '600 11px system-ui, sans-serif';
      hudCtx.fillStyle = 'rgba(243,239,231,0.45)';
      hudCtx.textAlign = 'center';
      for (const [lbl, cx, cz] of [['N', 0, -outer], ['S', 0, outer], ['E', outer, 0], ['W', -outer, 0]]) {
        const pt = projectPoint(mvp, cx, 0, cz, w, h);
        if (pt) hudCtx.fillText(lbl, pt[0], pt[1]);
      }
      hudCtx.restore();
    }

    // 3D-4 / Caution dashed amber rings + 3D-5 Live pulse rings + 3D-6 RAG dual rings
    for (let i = 0; i < nodes.length; i++) {
      if (!st.projVis[i]) continue;
      const n = nodes[i], x = st.projX[i], y = st.projY[i], r = Math.max(7, st.projR[i] * 0.62);
      if (n.flags & 1) {
        hudCtx.save();
        hudCtx.setLineDash([4, 3]);
        hudCtx.strokeStyle = '#f5a623';
        hudCtx.lineWidth = 1.6;
        hudCtx.beginPath(); hudCtx.arc(x, y, r + 4, 0, Math.PI * 2); hudCtx.stroke();
        hudCtx.restore();
      }
      if (st.liveView && st.liveView.activeNodes.has(i)) {
        const info = st.liveView.activeNodes.get(i);
        const pulse = reducedMotion() ? 0 : (Math.sin(st.pulseClock * 3.5 + i) * 2.5);
        hudCtx.save();
        hudCtx.strokeStyle = 'rgba(94,234,245,0.88)';
        hudCtx.lineWidth = 1.8;
        hudCtx.beginPath(); hudCtx.arc(x, y, r + 5 + pulse, 0, Math.PI * 2); hudCtx.stroke();
        if (info.count > 1) {
          hudCtx.fillStyle = '#5eeaf5';
          hudCtx.font = '600 10px system-ui, sans-serif';
          hudCtx.textAlign = 'center';
          hudCtx.fillText(String(info.count), x, y - r - 8);
        }
        hudCtx.restore();
      }
      if (st.askView) {
        const hasG = st.askChannels.graph && st.askView.graphNodes.has(i);
        const hasL = st.askChannels.lexical && st.askView.lexicalNodes.has(i);
        if (hasG && hasL) {
          hudCtx.save();
          hudCtx.strokeStyle = '#66c4ff';
          hudCtx.lineWidth = 2;
          hudCtx.beginPath(); hudCtx.arc(x, y, r + 7, 0, Math.PI * 2); hudCtx.stroke();
          hudCtx.restore();
        }
      }
    }

    // 3D-6 Floating violet semantic-evidence diamond orbs + similarity arcs
    if (st.askView && st.askChannels.vector && st.askView.vectorOrbs.length) {
      hudCtx.save();
      for (const orb of st.askView.vectorOrbs) {
        const pt = projectPoint(mvp, orb.x, orb.y, orb.z, w, h);
        if (!pt) continue;
        hudCtx.strokeStyle = 'rgba(184,138,255,0.45)';
        hudCtx.lineWidth = 1.3;
        for (const [gi] of st.askView.graphNodes) {
          if (!st.projVis[gi]) continue;
          hudCtx.beginPath();
          hudCtx.moveTo(pt[0], pt[1]);
          hudCtx.quadraticCurveTo((pt[0] + st.projX[gi]) * 0.5, Math.min(pt[1], st.projY[gi]) - 28, st.projX[gi], st.projY[gi]);
          hudCtx.stroke();
        }
        hudCtx.fillStyle = '#b88aff';
        hudCtx.beginPath();
        hudCtx.moveTo(pt[0], pt[1] - 9);
        hudCtx.lineTo(pt[0] + 9, pt[1]);
        hudCtx.lineTo(pt[0], pt[1] + 9);
        hudCtx.lineTo(pt[0] - 9, pt[1]);
        hudCtx.closePath();
        hudCtx.fill();
        hudCtx.fillStyle = '#f3efe7';
        hudCtx.font = '500 11px system-ui, sans-serif';
        hudCtx.textAlign = 'center';
        hudCtx.fillText(orb.label, pt[0], pt[1] - 13);
      }
      hudCtx.restore();
    }

    // 3D-7 Dashed candidate synapses & collapsed internal halos
    const candSegs = [];
    if (st.candOn && st.candView) {
      hudCtx.save();
      hudCtx.setLineDash([7, 5]);
      if (!reducedMotion()) hudCtx.lineDashOffset = -(st.pulseClock * 24) % 12;
      for (let ci = 0; ci < st.candView.arcs.length; ci++) {
        const arc = st.candView.arcs[ci];
        const a = nPos[arc.src], b = nPos[arc.dst];
        if (!a || !b) continue;
        const ctrl = edgeControl({ cross: true, waiting: true }, a[0], a[1], a[2], b[0], b[1], b[2], ci + 3);
        const pts = [];
        for (let s = 0; s <= 10; s++) {
          const t = s / 10, u = 1 - t;
          const pt = projectPoint(mvp, u * u * a[0] + 2 * u * t * ctrl[0] + t * t * b[0], u * u * a[1] + 2 * u * t * ctrl[1] + t * t * b[1], u * u * a[2] + 2 * u * t * ctrl[2] + t * t * b[2], w, h);
          pts.push(pt ? [pt[0], pt[1]] : null);
        }
        candSegs.push({ arc, pts });
        const sel = arc.key === st.selectedCandArcKey || ci === st.hoveredCandArcIdx;
        hudCtx.strokeStyle = arc.anyCaution ? '#f5a623' : (sel ? '#ffffff' : '#ff85d0');
        hudCtx.lineWidth = sel ? 3.2 : 2.1;
        hudCtx.beginPath();
        let moved = false;
        for (const pt of pts) {
          if (!pt) { moved = false; continue; }
          if (!moved) { hudCtx.moveTo(pt[0], pt[1]); moved = true; } else hudCtx.lineTo(pt[0], pt[1]);
        }
        hudCtx.stroke();
      }
      for (const [ni, items] of st.candView.internalHalos.entries()) {
        if (!st.projVis[ni]) continue;
        hudCtx.strokeStyle = items.some((x) => x.caution_flag) ? '#f5a623' : '#ff85d0';
        hudCtx.lineWidth = 2;
        hudCtx.beginPath();
        hudCtx.arc(st.projX[ni], st.projY[ni], Math.max(10, st.projR[ni] * 0.8) + 6, 0, Math.PI * 2);
        hudCtx.stroke();
      }
      hudCtx.restore();
    }
    st.lastCandSegs = candSegs;

    // Labels
    if (!st.showLabels) return;
    const candidates = [];
    for (let i = 0; i < nodes.length; i++) {
      if (!st.projVis[i]) continue;
      const n = nodes[i];
      let prio = n.size * 2 - st.projZ[i] * 0.015;
      if (n.id === st.selectedId || i === st.hoveredIdx) prio += 1000;
      else if (st.pathNodeSet && st.pathNodeSet.has(i)) prio += 500;
      else if (st.askView && (st.askView.graphNodes.has(i) || st.askView.lexicalNodes.has(i))) prio += 420;
      else if (st.diffView && st.diffView.nodeStatus.has(i)) prio += 380;
      else if (st.hlNodes && st.hlNodes.has(i)) prio += 300;
      else if (st.level === 3 && nodes.length > 80) continue;
      candidates.push({ i, prio });
    }
    candidates.sort((a, b) => b.prio - a.prio);
    const placed = [];
    const maxLabels = st.level === 1 ? 36 : st.level === 2 ? 42 : 34;
    hudCtx.font = '500 11.5px system-ui, -apple-system, sans-serif';
    hudCtx.textAlign = 'center';
    for (const c of candidates) {
      if (placed.length >= maxLabels) break;
      const i = c.i, n = nodes[i], x = st.projX[i], y = st.projY[i] - st.projR[i] * 0.62 - 6;
      if (x < 24 || x > w - 24 || y < 56 || y > h - 36) continue;
      const tw = hudCtx.measureText(n.label).width + 10;
      const box = [x - tw / 2, y - 12, x + tw / 2, y + 4];
      if (placed.some((p) => !(box[2] < p[0] || box[0] > p[2] || box[3] < p[1] || box[1] > p[3]))) continue;
      placed.push(box);
      hudCtx.fillStyle = 'rgba(12,12,12,0.74)';
      hudCtx.fillRect(box[0], box[1], tw, 16);
      hudCtx.fillStyle = n.id === st.selectedId ? '#fff' : '#f3efe7';
      hudCtx.fillText(n.label, x, y);
    }
  }

  // ---- Picking (Nodes first, then Candidate Arcs, then Curved Edges) ----
  function pickNodeAt(x, y, touch) {
    if (!st.graph) return -1;
    const pad = touch ? 16 : 8;
    let best = -1, bestZ = Infinity;
    for (let i = 0; i < st.graph.nodes.length; i++) {
      if (!st.projVis[i]) continue;
      const rad = Math.max(7, st.projR[i] * 0.65) + pad;
      const dx = x - st.projX[i], dy = y - st.projY[i];
      if (dx * dx + dy * dy <= rad * rad && st.projZ[i] < bestZ) {
        bestZ = st.projZ[i]; best = i;
      }
    }
    return best;
  }

  function pickCandArcAt(x, y, touch) {
    if (!st.candOn || !st.lastCandSegs.length) return -1;
    const maxD2 = (touch ? 16 : 10) ** 2;
    let best = -1, bestD2 = maxD2;
    for (let ci = 0; ci < st.lastCandSegs.length; ci++) {
      const pts = st.lastCandSegs[ci].pts;
      for (let s = 0; s < pts.length - 1; s++) {
        if (!pts[s] || !pts[s + 1]) continue;
        const d2 = C.distToSegmentSq(x, y, pts[s][0], pts[s][1], pts[s + 1][0], pts[s + 1][1]);
        if (d2 < bestD2) { bestD2 = d2; best = ci; }
      }
    }
    return best;
  }

  function pickEdgeAt(x, y, touch) {
    if (!st.lastEdgeSegs.length) return -1;
    const maxD2 = (touch ? 16 : 9) ** 2;
    let best = -1, bestD2 = maxD2;
    for (const seg of st.lastEdgeSegs) {
      const pts = seg.pts;
      for (let s = 0; s < pts.length - 1; s++) {
        if (!pts[s] || !pts[s + 1]) continue;
        const d2 = C.distToSegmentSq(x, y, pts[s][0], pts[s][1], pts[s + 1][0], pts[s + 1][1]);
        if (d2 < bestD2) { bestD2 = d2; best = seg.ei; }
      }
    }
    return best;
  }

  // ---- Mini Domain Legend (3D-1) ----
  function renderMiniLegend() {
    if (!st.graph) { legendEl.hidden = true; return; }
    legendEl.hidden = false;
    const reg = currentRegistry();
    const counts = new Map();
    for (const n of st.graph.nodes) counts.set(n.domain, (counts.get(n.domain) || 0) + 1);
    const activeDoms = Object.keys(reg.domains).filter((k) => counts.has(k) || (st.domains && !st.domains.has(k)));
    if (st.legendCollapsed) {
      legendEl.innerHTML = '<button type="button" class="n3d-leg-toggle" data-leg="toggle">Domains (' + activeDoms.length + ')</button>';
      return;
    }
    const soloed = st.domains && st.domains.size < Object.keys(reg.domains).length;
    const rows = activeDoms.map((k) => {
      const d = reg.domains[k];
      const on = !st.domains || st.domains.has(k);
      return '<button type="button" class="n3d-leg-row" data-leg-dom="' + esc(k) + '" aria-pressed="' + on + '" title="Click to solo · Shift+click to toggle">' +
        '<span class="n3d-dot" style="background:' + d.color + '"></span>' +
        '<span>' + esc(d.label) + '</span>' +
        '<b>' + fmt(counts.get(k) || 0) + '</b></button>';
    }).join('');
    legendEl.innerHTML =
      '<div class="n3d-leg-head"><strong>Domains</strong>' +
        (soloed ? '<button type="button" class="n3d-leg-all" data-leg="all">All</button>' : '') +
        '<button type="button" class="n3d-leg-toggle" data-leg="toggle" aria-label="Collapse legend">–</button>' +
      '</div><div class="n3d-leg-list">' + rows + '</div>';
  }

  // ---- Filters, Inspector, Help, Status, Banner ----
  function syncToolbar() {
    host.querySelectorAll('[data-lvl]').forEach((b) => b.setAttribute('aria-pressed', String(Number(b.dataset.lvl) === st.level)));
    host.querySelectorAll('[data-lay]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.lay === st.layout)));
    host.querySelector('[data-act="detail"]').setAttribute('aria-pressed', String(st.detail));
    host.querySelector('[data-act="autozoom"]').setAttribute('aria-pressed', String(st.autoZoom));
    host.querySelector('[data-act="diff"]').setAttribute('aria-pressed', String(st.diffOn));
    host.querySelector('[data-act="filters"]').setAttribute('aria-expanded', String(st.filtersOpen));
    host.querySelector('[data-act="help"]').setAttribute('aria-expanded', String(st.helpOpen));
    liveBtnEl.hidden = !st.liveAvailable;
    liveBtnEl.setAttribute('aria-pressed', String(st.liveOn));
    askBtnEl.hidden = !st.askAvailable;
    askBtnEl.setAttribute('aria-pressed', String(st.askOpen || !!st.askView));
    candBtnEl.hidden = !st.candAvailable;
    candBtnEl.setAttribute('aria-pressed', String(st.candOn));
  }

  function renderFilters() {
    if (!st.filtersOpen) { filtersEl.hidden = true; return; }
    const reg = currentRegistry();
    const domBtns = Object.entries(reg.domains).map(([k, d]) => {
      const on = !st.domains || st.domains.has(k);
      return '<button type="button" class="n3d-dom" data-dom="' + esc(k) + '" aria-pressed="' + on + '">' +
        '<span class="n3d-dot" style="background:' + d.color + '"></span>' + esc(d.label) + '</button>';
    }).join('');
    const availRels = (st.graph && st.graph.availableRels) || [];
    const relQ = st.relQuery.trim().toLowerCase();
    const filteredRels = availRels.filter(([r]) => !relQ || r.toLowerCase().includes(relQ)).slice(0, 18);
    const relBtns = filteredRels.map(([r, cnt]) => {
      const on = st.rels && st.rels.has(r);
      return '<button type="button" class="n3d-dom" data-rel="' + esc(r) + '" aria-pressed="' + Boolean(on) + '">' +
        esc(r) + ' (' + fmt(cnt) + ')</button>';
    }).join('');
    filtersEl.innerHTML =
      '<div class="n3d-fsec"><strong>Domains</strong><div class="n3d-doms">' + domBtns + '</div></div>' +
      '<div class="n3d-fsec"><strong>Relationships' + (st.rels ? ' · ' + st.rels.size + ' selected' : '') + '</strong>' +
        '<div class="n3d-rel-tools">' +
          '<input type="search" class="n3d-rel-search" value="' + esc(st.relQuery) + '" placeholder="Filter relationships…">' +
          (st.rels ? '<button type="button" class="n3d-btn" data-act="clear-rels">All</button>' : '') +
        '</div>' +
        '<div class="n3d-doms">' + (relBtns || '<span class="n3d-nohit">No matching relationships</span>') + '</div></div>' +
      '<div class="n3d-fsec"><strong>Display</strong><div class="n3d-opts">' +
        '<label class="n3d-chk"><input type="checkbox" data-opt="showCross"' + (st.showCross ? ' checked' : '') + '> Cross-source links</label>' +
        '<label class="n3d-chk"><input type="checkbox" data-opt="showInternal"' + (st.showInternal ? ' checked' : '') + '> Internal links</label>' +
        '<label class="n3d-chk"><input type="checkbox" data-opt="showHierarchy"' + (st.showHierarchy ? ' checked' : '') + '> Parent/child links</label>' +
        '<label class="n3d-chk"><input type="checkbox" data-opt="showWaiting"' + (st.showWaiting ? ' checked' : '') + '> Waiting links</label>' +
        '<label class="n3d-chk"><input type="checkbox" data-opt="showLabels"' + (st.showLabels ? ' checked' : '') + '> Node labels</label>' +
        '<label class="n3d-chk"><input type="checkbox" data-opt="showPulses"' + (st.showPulses ? ' checked' : '') + '> Signal pulses</label>' +
      '</div></div>';
    filtersEl.hidden = false;
  }

  function renderInspector() {
    if (!st.inspectorOpen || !st.graph) { inspectorEl.hidden = true; return; }
    // 1. Candidate Arc Inspector (pure DOM textContent)
    if (st.selectedCandArcKey && st.candView) {
      const arc = st.candView.arcs.find((a) => a.key === st.selectedCandArcKey);
      if (!arc) { inspectorEl.hidden = true; return; }
      inspectorEl.replaceChildren();
      const head = document.createElement('div'); head.className = 'n3d-ins-head';
      const titleW = document.createElement('div'); titleW.className = 'n3d-ins-title';
      const h3 = document.createElement('h3'); h3.textContent = 'Proposed Candidate Synapses (' + arc.items.length + ')';
      const sub = document.createElement('div'); sub.className = 'n3d-ins-sub';
      sub.textContent = st.graph.nodes[arc.src].label + ' ↔ ' + st.graph.nodes[arc.dst].label;
      titleW.append(h3, sub);
      const cls = document.createElement('button'); cls.type = 'button'; cls.className = 'n3d-close'; cls.textContent = '×';
      cls.addEventListener('click', () => selectCandidateArc(null));
      head.append(titleW, cls);
      inspectorEl.append(head);

      if (arc.anyCaution) {
        const cbox = document.createElement('div'); cbox.className = 'n3d-caution';
        cbox.textContent = st.candView.notice || st.graph.meta.notice || 'Caution-flagged proposal: read-only here.';
        inspectorEl.append(cbox);
      }
      for (const item of arc.items) {
        const card = document.createElement('div'); card.className = 'n3d-sec';
        const h4 = document.createElement('h4'); h4.textContent = item.rel + ' · ' + item.status + ' (' + item.evidence_count + ' evidence)';
        const p = document.createElement('div'); p.className = 'n3d-hitem'; p.textContent = item.summary || item.candidate_id;
        card.append(h4, p);
        if (!item.caution_flag && st.candView.canDecide) {
          const act = document.createElement('div'); act.className = 'n3d-actions';
          for (const dec of ['accept', 'reject']) {
            const b = document.createElement('button');
            b.type = 'button'; b.className = 'n3d-btn' + (dec === 'accept' ? ' n3d-btn-accent' : '');
            b.textContent = dec === 'accept' ? 'Queue Accept' : 'Queue Reject';
            b.addEventListener('click', async () => {
              try {
                await st.services.decideCandidate(st.target, item.candidate_id, dec, '');
                const fresh = await st.services.fetchCandidates(st.target);
                st.candData = C.parseCandidatesPayload(fresh);
                recomputeOverlays();
                renderInspector();
              } catch (err) {
                updateBanner((err && err.message) ? err.message : 'Decision failed. Nothing was saved.');
              }
            });
            act.append(b);
          }
          card.append(act);
        }
        inspectorEl.append(card);
      }
      inspectorEl.hidden = false;
      return;
    }

    // 2. Edge Inspector (3D-1)
    if (st.selectedEdgeKey) {
      const edge = st.graph.edges.find((e) => e.key === st.selectedEdgeKey);
      if (!edge) { inspectorEl.hidden = true; return; }
      const srcN = st.graph.nodes[edge.src], dstN = st.graph.nodes[edge.dst];
      const caution = (srcN.flags & 1 || dstN.flags & 1) && st.graph.meta.notice
        ? '<div class="n3d-caution">' + esc(st.graph.meta.notice) + '</div>' : '';
      const breakdown = (edge.relBreakdown || [[edge.rel, edge.weight]]).map(([r, cnt]) =>
        '<div class="n3d-link"><span><code>' + esc(r) + '</code></span>' +
        '<span style="margin-left:auto">' + fmt(cnt) + '</span>' +
        '<button type="button" class="n3d-btn" data-filter-rel="' + esc(r) + '">Filter</button></div>'
      ).join('');
      inspectorEl.innerHTML =
        '<div class="n3d-ins-head"><div class="n3d-ins-title"><h3>' + esc(edge.rel) + '</h3>' +
          '<div class="n3d-ins-sub">' + (edge.hierarchy ? 'Hierarchy' : edge.waiting ? 'Waiting link' : edge.cross ? 'Cross-source pathway' : 'Internal pathway') + ' · weight ' + fmt(edge.weight) + '</div></div>' +
          '<button type="button" class="n3d-close" data-ins="close" aria-label="Close">×</button></div>' +
        caution +
        '<div class="n3d-sec"><h4>Endpoints</h4>' +
          '<button type="button" class="n3d-link" data-jump="' + esc(srcN.id) + '"><span class="n3d-dot" style="background:' + srcN.color + '"></span><span class="n3d-link-txt"><strong>From: ' + esc(srcN.label) + '</strong><small>' + esc(srcN.sub) + '</small></span></button>' +
          '<button type="button" class="n3d-link" data-jump="' + esc(dstN.id) + '"><span class="n3d-dot" style="background:' + dstN.color + '"></span><span class="n3d-link-txt"><strong>To: ' + esc(dstN.label) + '</strong><small>' + esc(dstN.sub) + '</small></span></button>' +
        '</div>' +
        '<div class="n3d-sec"><h4>Relationships</h4>' + breakdown + '</div>';
      inspectorEl.hidden = false;
      return;
    }

    // 3. Node Inspector
    if (!st.selectedId || !st.graph.idToIdx.has(st.selectedId)) { inspectorEl.hidden = true; return; }
    const idx = st.graph.idToIdx.get(st.selectedId);
    const n = st.graph.nodes[idx];
    const outE = st.graph.outAdj[idx].map((ei) => ({ e: st.graph.edges[ei], other: st.graph.nodes[st.graph.edges[ei].dst] }));
    const inE = st.graph.inAdj[idx].map((ei) => ({ e: st.graph.edges[ei], other: st.graph.nodes[st.graph.edges[ei].src] }));
    const deepUrl = C.detailUrlFor(n, st.network);
    const caution = (n.flags & 1) && st.graph.meta.notice ? '<div class="n3d-caution">' + esc(st.graph.meta.notice) + '</div>' : '';
    const coordNote = n.spatialCoord
      ? '<div class="n3d-ins-sub">Local coordinates: (' + n.spatialCoord.map((v) => v.toFixed(1)).join(', ') + ')</div>' : '';

    const linkList = (list, dir) => list.slice(0, 14).map((x) =>
      '<button type="button" class="n3d-link" data-jump="' + esc(x.other.id) + '">' +
        '<span class="n3d-dot" style="background:' + x.other.color + '"></span>' +
        '<span class="n3d-link-txt"><strong>' + esc(x.other.label) + '</strong><small>' + dir + ' ' + esc(x.e.rel) + (x.e.weight > 1 ? ' (' + fmt(x.e.weight) + ')' : '') + '</small></span></button>'
    ).join('') + (list.length > 14 ? '<div class="n3d-more">+' + (list.length - 14) + ' more</div>' : '');

    let pathHtml = '';
    if (st.tracePath && st.tracePath.nodes.length > 1) {
      pathHtml = '<div class="n3d-sec"><h4>Shortest path (' + (st.tracePath.nodes.length - 1) + ' hops)</h4>' +
        st.tracePath.nodes.map((ni, pIdx) => {
          const pn = st.graph.nodes[ni];
          const hop = pIdx > 0 ? '<div class="n3d-hop">↓ ' + esc(st.graph.edges[st.tracePath.edges[pIdx - 1].edgeIdx].rel) + '</div>' : '';
          return hop + '<button type="button" class="n3d-link" data-jump="' + esc(pn.id) + '"><span class="n3d-dot" style="background:' + pn.color + '"></span><span class="n3d-link-txt"><strong>' + esc(pn.label) + '</strong></span></button>';
        }).join('') + '</div>';
    }

    inspectorEl.innerHTML =
      '<div class="n3d-ins-head"><span class="n3d-dot" style="background:' + n.color + '"></span>' +
        '<div class="n3d-ins-title"><h3>' + esc(n.label) + '</h3><div class="n3d-ins-sub">' + esc(n.sub) + '</div>' + coordNote + '</div>' +
        '<button type="button" class="n3d-close" data-ins="close" aria-label="Close">×</button></div>' +
      caution +
      '<div class="n3d-metrics">' +
        '<div><b>' + fmt(n.items) + '</b><span>Items</span></div>' +
        '<div><b>' + fmt(n.claims) + '</b><span>Claims</span></div>' +
        '<div><b>' + fmt(outE.length + inE.length) + '</b><span>Links</span></div>' +
        '<div><b>' + fmt(n.waitingCount || 0) + '</b><span>Waiting</span></div>' +
      '</div>' +
      '<div class="n3d-actions">' +
        (n.tier === 'anchor' ? '<button type="button" class="n3d-btn n3d-btn-accent" data-ins="bloom">Bloom items</button>' : '') +
        (n.tier === 'item' ? '<button type="button" class="n3d-btn" data-ins="neighbors">Expand neighbors</button>' : '') +
        '<button type="button" class="n3d-btn" data-ins="hop">' + (st.hopDepth === 2 ? 'Show all' : st.hopDepth === 1 ? '2-hop focus' : '1-hop focus') + '</button>' +
        '<button type="button" class="n3d-btn" data-ins="trace">' + (st.traceFrom === n.id ? 'Pick destination…' : 'Trace path') + '</button>' +
        (deepUrl ? '<a class="n3d-btn n3d-btn-accent" href="' + esc(deepUrl) + '" target="_blank" rel="noopener">Open in app ↗</a>' : '') +
        '<button type="button" class="n3d-btn" data-ins="atlas">Open in 2D Atlas</button>' +
      '</div>' +
      pathHtml +
      (outE.length ? '<div class="n3d-sec"><h4>Outgoing (' + outE.length + ')</h4>' + linkList(outE, '→') + '</div>' : '') +
      (inE.length ? '<div class="n3d-sec"><h4>Incoming (' + inE.length + ')</h4>' + linkList(inE, '←') + '</div>' : '');
    inspectorEl.hidden = false;
  }

  function renderHelp() {
    if (!st.helpOpen) { helpEl.hidden = true; return; }
    const reg = currentRegistry();
    const nSources = st.snapshot ? ((st.snapshot.files || []).length + (st.snapshot.folders || []).length) : 0;
    const nItems = st.network && st.network.nodes ? st.network.nodes.length : 0;
    const domRows = Object.values(reg.domains).map((d) =>
      '<div class="n3d-hrow"><span class="n3d-dot" style="background:' + d.color + '"></span><div><strong>' + esc(d.label) + '</strong><span>' + esc(d.description || '') + '</span></div></div>'
    ).join('');
    helpEl.innerHTML =
      '<div class="n3d-ins-head"><div class="n3d-ins-title"><h3>3D Network Guide</h3><div class="n3d-ins-sub">' +
        fmt(nSources) + ' sources · ' + fmt(nItems) + ' compiled items</div></div>' +
        '<button type="button" class="n3d-close" data-act="help" aria-label="Close help">×</button></div>' +
      '<p class="n3d-hlead">Orbit with drag, pan with right-drag, zoom with scroll. Click any glowing orb to inspect its links, or click a curved wire directly to inspect and filter relationships.</p>' +
      '<div class="n3d-hsec"><h4>Visual Key</h4>' +
        '<div class="n3d-hrow"><span class="n3d-sym n3d-sym-orb"></span><div><strong>Glowing node</strong><span>Source, kind, or compiled item sized by weight/degree.</span></div></div>' +
        '<div class="n3d-hrow"><span class="n3d-sym n3d-sym-arc"></span><div><strong>Volumetric ribbon</strong><span>Selected pathway, shortest path, diff addition, or Ask graph hop.</span></div></div>' +
        '<div class="n3d-hrow"><span class="n3d-sym n3d-sym-ring"></span><div><strong>Dashed amber ring</strong><span>Caution-flagged or unlocated item; read its verbatim notice.</span></div></div>' +
      '</div>' +
      '<div class="n3d-hsec"><h4>Overlays & Shortcuts</h4>' +
        '<div class="n3d-hitem"><b>1 / 2 / 3</b> — Zoom levels · <b>V</b> Detailed · <b>C</b> Diff · <b>R</b> Reset · <b>? / H</b> Help</div>' +
        '<div class="n3d-hitem"><b>G</b> Glass-Box Ask (gold graph hops, blue exact-word, violet semantic orbs) · <b>L</b> Opt-in Live pulse · <b>K</b> Candidate synapses (dashed arcs)</div>' +
      '</div>' +
      '<div class="n3d-hsec"><h4>Domains</h4>' + domRows + '</div>';
    helpEl.hidden = false;
  }

  function renderStatus() {
    if (!st.graph) { statusEl.textContent = ''; return; }
    const relTag = st.rels ? ' · rel filter (' + st.rels.size + ')' : '';
    const spTag = st.graph.spatial && st.graph.spatial.active
      ? ' · spatial (' + (st.graph.spatial.hasPos ? st.graph.spatial.locatedCount + ' located' : 'schematic strata') + ')' : '';
    statusEl.textContent =
      st.graph.meta.modeLabel + ' · ' + fmt(st.graph.nodes.length) + ' nodes · ' + fmt(st.graph.edges.length) + ' edges' +
      spTag + relTag + ' · ' + st.rendererKind;
  }

  function updateBanner(customMsg) {
    let msg = customMsg || '';
    if (!msg && st.networkState === 'loading') msg = 'Loading live item network…';
    else if (!msg && st.liveErr) msg = st.liveErr;
    else if (!msg && st.graph && st.graph.spatial && st.graph.spatial.active && st.graph.meta.notice && st.graph.nodes.some((n) => (n.flags & 1))) {
      msg = st.graph.meta.notice;
    }
    bannerEl.textContent = msg;
    bannerEl.hidden = !msg;
  }

  // ---- Events ----
  host.addEventListener('click', async (e) => {
    const lvl = e.target.closest('[data-lvl]');
    if (lvl) { st.autoZoom = false; await setLevel(Number(lvl.dataset.lvl)); return; }
    const lay = e.target.closest('[data-lay]');
    if (lay) { await setLayout(lay.dataset.lay); return; }
    const act = e.target.closest('[data-act]');
    if (act) {
      const k = act.dataset.act;
      if (k === 'detail') setDetail(!st.detail);
      else if (k === 'autozoom') { st.autoZoom = !st.autoZoom; syncToolbar(); }
      else if (k === 'diff') await toggleDiff();
      else if (k === 'live') await toggleLivePulse();
      else if (k === 'ask') { if (st.askOpen) closeAskDrawer(); else await openAskDrawer(); }
      else if (k === 'candidates') await toggleCandidates();
      else if (k === 'filters') { st.filtersOpen = !st.filtersOpen; renderFilters(); syncToolbar(); }
      else if (k === 'clear-rels') { st.rels = null; rebuildGraph(true); }
      else if (k === 'reset') fitCamera();
      else if (k === 'help') { st.helpOpen = !st.helpOpen; if (st.helpOpen) { st.askOpen = false; askDrawerEl.hidden = true; } renderHelp(); syncToolbar(); }
      return;
    }
    const legBtn = e.target.closest('[data-leg]');
    if (legBtn) {
      if (legBtn.dataset.leg === 'toggle') { st.legendCollapsed = !st.legendCollapsed; renderMiniLegend(); }
      else if (legBtn.dataset.leg === 'all') { st.domains = new Set(Object.keys(currentRegistry().domains)); rebuildGraph(true); }
      return;
    }
    const legDom = e.target.closest('[data-leg-dom]');
    if (legDom) {
      st.domains = C.toggleDomainSolo(st.domains, Object.keys(currentRegistry().domains), legDom.dataset.legDom, e.shiftKey);
      rebuildGraph(true);
      return;
    }
    const domBtn = e.target.closest('[data-dom]');
    if (domBtn) {
      st.domains = C.toggleDomainSolo(st.domains, Object.keys(currentRegistry().domains), domBtn.dataset.dom, true);
      rebuildGraph(true);
      return;
    }
    const relBtn = e.target.closest('[data-rel]');
    if (relBtn) {
      const r = relBtn.dataset.rel;
      if (!st.rels) st.rels = new Set([r]);
      else if (st.rels.has(r)) { st.rels.delete(r); if (!st.rels.size) st.rels = null; }
      else st.rels.add(r);
      rebuildGraph(true);
      return;
    }
    const fRel = e.target.closest('[data-filter-rel]');
    if (fRel) { st.rels = new Set([fRel.dataset.filterRel]); rebuildGraph(true); return; }
    const jump = e.target.closest('[data-jump]');
    if (jump) { selectNode(jump.dataset.jump, true); return; }
    const ins = e.target.closest('[data-ins]');
    if (ins) {
      const k = ins.dataset.ins;
      if (k === 'close') { st.selectedId = null; st.selectedEdgeKey = null; st.selectedCandArcKey = null; st.inspectorOpen = false; recomputeHighlights(); renderInspector(); }
      else if (k === 'bloom' && st.selectedId && st.graph) {
        const node = st.graph.nodes[st.graph.idToIdx.get(st.selectedId)];
        if (node && node.kindKey) { st.expandedKinds.add(node.kindKey); rebuildGraph(true); }
      } else if (k === 'neighbors' && st.selectedId && st.network) {
        for (const nb of C.rawNeighborsOf(st.network, st.selectedId)) st.expandedItems.add(nb);
        rebuildGraph(true);
      } else if (k === 'hop') { st.hopDepth = (st.hopDepth + 1) % 3; recomputeHighlights(); renderInspector(); }
      else if (k === 'trace') {
        if (st.traceFrom === st.selectedId) { st.traceFrom = null; st.traceTo = null; st.tracePath = null; }
        else { st.traceFrom = st.selectedId; st.traceTo = null; st.tracePath = null; }
        recomputeHighlights(); renderInspector();
      } else if (k === 'atlas' && st.selectedId && st.graph && window.__neuralAtlas) {
        const node = st.graph.nodes[st.graph.idToIdx.get(st.selectedId)];
        if (node) window.__neuralAtlas.openAtlas(node.atlasId || 'graph');
      }
    }
  });

  host.addEventListener('change', (e) => {
    const opt = e.target.closest('[data-opt]');
    if (opt) { st[opt.dataset.opt] = !!opt.checked; rebuildGraph(true); }
  });

  host.addEventListener('input', (e) => {
    if (e.target.classList && e.target.classList.contains('n3d-rel-search')) {
      st.relQuery = e.target.value;
      renderFilters();
      const el = filtersEl.querySelector('.n3d-rel-search');
      if (el) { el.focus(); el.setSelectionRange(el.value.length, el.value.length); }
    }
  });

  searchInput.addEventListener('input', () => {
    const q = searchInput.value.trim();
    if (!q || !st.graph) { searchBox.hidden = true; return; }
    const hits = C.searchNodes(st.graph, st.network, q, 16);
    searchBox.replaceChildren();
    if (!hits.length) {
      const empty = document.createElement('div'); empty.className = 'n3d-nohit'; empty.textContent = 'No matches';
      searchBox.append(empty);
    } else {
      for (const h of hits) {
        const b = document.createElement('button'); b.type = 'button'; b.className = 'n3d-hit';
        const dot = document.createElement('span'); dot.className = 'n3d-dot'; dot.style.background = h.color;
        const txt = document.createElement('span'); txt.className = 'n3d-link-txt';
        const strong = document.createElement('strong'); strong.textContent = h.label;
        const small = document.createElement('small'); small.textContent = h.sub;
        txt.append(strong, small); b.append(dot, txt);
        b.addEventListener('click', async () => {
          searchBox.hidden = true; searchInput.value = '';
          if (h.requiresLevel3 && st.level !== 3) {
            st.expandedItems.add(h.id);
            await setLevel(3, { keepCam: false, focusId: h.id });
          } else {
            if (!st.graph.idToIdx.has(h.id)) { st.expandedItems.add(h.id); rebuildGraph(true); }
            selectNode(h.id, true);
          }
        });
        searchBox.append(b);
      }
    }
    searchBox.hidden = false;
  });

  // Pointer orbit, pan, zoom, and direct node / candidate-arc / curved-wire picking
  glCanvas.addEventListener('pointerdown', (e) => {
    glCanvas.setPointerCapture(e.pointerId);
    const rect = glCanvas.getBoundingClientRect();
    const x = e.clientX - rect.left, y = e.clientY - rect.top;
    st.pointers.set(e.pointerId, { x, y });
    if (st.pointers.size === 1) {
      st.drag = { mode: e.button === 2 || e.shiftKey ? 'pan' : 'orbit', sx: x, sy: y, lx: x, ly: y, moved: 0, touch: e.pointerType === 'touch' };
    } else if (st.pointers.size === 2) {
      const pts = [...st.pointers.values()];
      st.pinchDist = Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y);
      st.drag = null;
    }
  });
  glCanvas.addEventListener('contextmenu', (e) => e.preventDefault());
  glCanvas.addEventListener('pointermove', (e) => {
    const rect = glCanvas.getBoundingClientRect();
    const x = e.clientX - rect.left, y = e.clientY - rect.top;
    st.mouseX = x; st.mouseY = y; st.mouseIn = true;
    if (st.pointers.has(e.pointerId)) {
      st.pointers.set(e.pointerId, { x, y });
      if (st.pointers.size === 2) {
        const pts = [...st.pointers.values()];
        const d = Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y);
        if (st.pinchDist > 0) st.goal.dist = clamp(st.goal.dist * (st.pinchDist / Math.max(1, d)), 40, 1200);
        st.pinchDist = d;
        return;
      }
      if (st.drag) {
        const dx = x - st.drag.lx, dy = y - st.drag.ly;
        st.drag.lx = x; st.drag.ly = y; st.drag.moved += Math.hypot(dx, dy);
        if (st.drag.mode === 'orbit') {
          st.goal.yaw -= dx * 0.007;
          st.goal.pitch = clamp(st.goal.pitch + dy * 0.007, -1.42, 1.42);
        } else {
          const panScale = st.cam.dist * 0.0014;
          st.goal.tx -= (Math.cos(st.cam.yaw) * dx) * panScale;
          st.goal.tz += (Math.sin(st.cam.yaw) * dx) * panScale;
          st.goal.ty += dy * panScale;
        }
        edgeTipEl.hidden = true;
        return;
      }
    }
    const ni = pickNodeAt(x, y, false);
    st.hoveredIdx = ni;
    if (ni >= 0) {
      st.hoveredEdgeIdx = -1; st.hoveredCandArcIdx = -1; edgeTipEl.hidden = true;
      glCanvas.style.cursor = 'pointer';
    } else {
      const ci = pickCandArcAt(x, y, false);
      st.hoveredCandArcIdx = ci;
      if (ci >= 0) {
        st.hoveredEdgeIdx = -1;
        glCanvas.style.cursor = 'pointer';
        edgeTipEl.textContent = 'Proposed: ' + st.lastCandSegs[ci].arc.items[0].rel;
        edgeTipEl.style.left = Math.min(rect.width - 180, x + 14) + 'px';
        edgeTipEl.style.top = Math.max(52, y - 12) + 'px';
        edgeTipEl.hidden = false;
      } else {
        const ei = pickEdgeAt(x, y, false);
        st.hoveredEdgeIdx = ei;
        if (ei >= 0 && st.graph && st.graph.edges[ei]) {
          const ed = st.graph.edges[ei];
          glCanvas.style.cursor = 'pointer';
          edgeTipEl.textContent = st.graph.nodes[ed.src].label + ' → ' + st.graph.nodes[ed.dst].label + ' · ' + ed.rel;
          edgeTipEl.style.left = Math.min(rect.width - 220, x + 14) + 'px';
          edgeTipEl.style.top = Math.max(52, y - 12) + 'px';
          edgeTipEl.hidden = false;
        } else {
          glCanvas.style.cursor = 'grab';
          edgeTipEl.hidden = true;
        }
      }
    }
  });
  glCanvas.addEventListener('pointerup', (e) => {
    st.pointers.delete(e.pointerId);
    const drag = st.drag;
    st.drag = null;
    if (drag && drag.moved < 6) {
      const rect = glCanvas.getBoundingClientRect();
      const x = e.clientX - rect.left, y = e.clientY - rect.top;
      const ni = pickNodeAt(x, y, drag.touch);
      if (ni >= 0 && st.graph) {
        const now = performance.now();
        const node = st.graph.nodes[ni];
        if (now - st.lastTapTime < 350 && st.lastTapNode === ni && node.tier === 'anchor' && node.kindKey) {
          st.expandedKinds.add(node.kindKey); rebuildGraph(true);
        } else {
          selectNode(node.id, true);
        }
        st.lastTapTime = now; st.lastTapNode = ni;
        return;
      }
      const ci = pickCandArcAt(x, y, drag.touch);
      if (ci >= 0) { selectCandidateArc(st.lastCandSegs[ci].arc.key); return; }
      const ei = pickEdgeAt(x, y, drag.touch);
      if (ei >= 0) { selectEdge(ei); return; }
      selectNode(null, false);
    }
  });
  glCanvas.addEventListener('wheel', (e) => {
    e.preventDefault();
    st.goal.dist = clamp(st.goal.dist * (1 + Math.sign(e.deltaY) * 0.12), 40, 1200);
  }, { passive: false });

  window.addEventListener('keydown', (e) => {
    if (!st.active) return;
    if (e.target && (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA')) return;
    const k = e.key;
    if (k === '1' || k === '2' || k === '3') { st.autoZoom = false; setLevel(Number(k)); return; }
    if (k === 'v' || k === 'V') { setDetail(!st.detail); return; }
    if (k === 'c' || k === 'C') { toggleDiff(); return; }
    if ((k === 'l' || k === 'L') && st.liveAvailable) { toggleLivePulse(); return; }
    if ((k === 'g' || k === 'G') && st.askAvailable) { if (st.askOpen) closeAskDrawer(); else openAskDrawer(); return; }
    if ((k === 'k' || k === 'K') && st.candAvailable) { toggleCandidates(); return; }
    if (k === 'r' || k === 'R') { fitCamera(); return; }
    if (k === '?' || k === 'h' || k === 'H') { st.helpOpen = !st.helpOpen; renderHelp(); syncToolbar(); return; }
    if (k === 'Escape') {
      if (st.askOpen) closeAskDrawer();
      else if (st.helpOpen) { st.helpOpen = false; renderHelp(); syncToolbar(); }
      else if (st.filtersOpen) { st.filtersOpen = false; renderFilters(); syncToolbar(); }
      else selectNode(null, false);
      return;
    }
    st.keys.add(k);
  });
  window.addEventListener('keyup', (e) => st.keys.delete(e.key));
  window.addEventListener('pagehide', () => { clearAskState(); stopLivePolling(); });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
      if (st.liveTimer) { clearInterval(st.liveTimer); st.liveTimer = 0; }
    } else if (st.active) {
      probeOptionalStates();
      if (st.liveOn) { pollLiveOnce(); st.liveTimer = setInterval(pollLiveOnce, LIVE_POLL_MS); }
    }
  });
  window.addEventListener('focus', () => { if (st.active) probeOptionalStates(); });
  window.addEventListener('resize', () => {
    if (window.innerWidth <= 640 && !st.legendCollapsed) {
      st.legendCollapsed = true;
      renderMiniLegend();
    }
  });

  function tick(ts) {
    if (!st.active) { st.rafId = 0; return; }
    const dt = st.lastTime ? Math.min(0.05, (ts - st.lastTime) / 1000) : 0.016;
    st.lastTime = ts;
    renderFrame(dt);
    st.rafId = requestAnimationFrame(tick);
  }

  window.Neural3D = {
    setLoader(fn) { st.loader = fn; },
    setServices(svc) { st.services = svc; },
    openAsk() { return openAskDrawer(); },
    setSnapshot(snapshot, preloadedNet) {
      const targetChanged = st.target !== (snapshot && snapshot.target);
      st.target = (snapshot && snapshot.target) || 'workbench';
      st.snapshot = snapshot;
      netGen++;
      netPromise = null;
      if (targetChanged) {
        st.network = preloadedNet || null;
        st.networkState = preloadedNet ? 'live' : 'idle';
        st.domains = null; st.knownDomains.clear();
        st.rels = null; st.relQuery = '';
        st.expandedKinds.clear(); st.expandedItems.clear();
        st.selectedId = null; st.selectedEdgeKey = null; st.selectedCandArcKey = null;
        st.diffOn = false; st.diffData = null; st.diffView = null;
        stopLivePolling();
        closeAskDrawer();
        st.candOn = false; st.candData = null; st.candView = null;
      } else if (preloadedNet) {
        st.network = preloadedNet; st.networkState = 'live';
      } else {
        st.networkState = 'idle';
        if (!st.active) st.network = null;
      }
      if (st.active) {
        const myGen = netGen;
        const needsNetNow = !preloadedNet && (st.level === 3 || st.layout === 'spatial' || st.diffOn || st.liveOn || st.candOn || !!st.askView);
        if (needsNetNow) {
          ensureNetwork(false).then(() => {
            if (!st.active || myGen !== netGen) return;
            rebuildCurrent(!targetChanged);
            if (st.diffOn) toggleDiff(true);
          });
        } else {
          if (!preloadedNet) st.network = null;
          rebuildCurrent(!targetChanged);
        }
        probeOptionalStates();
      } else {
        st.graphDirty = true;
        st.resetCamOnRebuild = st.resetCamOnRebuild || targetChanged;
      }
    },
    async setActive(on) {
      st.active = !!on;
      host.hidden = !st.active;
      if (!st.active) {
        if (st.rafId) { cancelAnimationFrame(st.rafId); st.rafId = 0; }
        if (st.liveTimer) { clearInterval(st.liveTimer); st.liveTimer = 0; }
        return;
      }
      if (st.networkState !== 'live' && (st.level === 3 || st.layout === 'spatial' || st.diffOn)) await ensureNetwork(false);
      if (st.graphDirty || !st.graph) rebuildCurrent(!st.resetCamOnRebuild);
      probeOptionalStates();
      if (st.liveOn && !st.liveTimer) { pollLiveOnce(); st.liveTimer = setInterval(pollLiveOnce, LIVE_POLL_MS); }
      st.lastTime = 0;
      if (!st.rafId) st.rafId = requestAnimationFrame(tick);
    },
    setLevel,
    state: () => ({
      active: st.active,
      target: st.target,
      level: st.level,
      detail: st.detail,
      layout: st.layout,
      autoZoom: st.autoZoom,
      diffOn: st.diffOn,
      liveOn: st.liveOn,
      askAvailable: st.askAvailable,
      askOpen: st.askOpen,
      candAvailable: st.candAvailable,
      candOn: st.candOn,
      renderer: st.rendererKind,
      nodes: st.graph ? st.graph.nodes.length : 0,
      edges: st.graph ? st.graph.edges.length : 0,
    }),
  };
})();
