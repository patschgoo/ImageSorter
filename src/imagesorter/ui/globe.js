"use strict";
// The globe on Places: the world as a ball you can turn, with a point wherever your photos and videos
// were taken, and pins for places you want to go (pins.py). Drawn on a canvas from the same Natural
// Earth outlines as the flat map (ui/world.json), a terrain picture (ui/terrain.jpg) and place names
// (ui/labels.json) that come with the app. Only close up, and only with opts.tiles (the online map of
// Settings), it asks a map service for map pieces; nothing of yours is sent with that.
//
// Used by the app window (people.js) and the phone page (m.js). It needs tr() and plural() of the page.
//
//   const globe = Globe.create(box, {
//     world: "/ui/world.json", labels: "/ui/labels.json", terrain: "/ui/terrain.jpg",
//     terrainSmall: "/ui/terrain-small.jpg",       // half the size, for phones (see terrainLayer)
//     tiles: { url: "https://…/{z}/{x}/{y}.png", credit, maxZoom } or null,   // the online map
//     thumb: (id) => url of a preview,
//     canEdit: true,                               // may set, change and remove pins
//     api: { find(q), near(lat, lon), addPin(pin), changePin(id, change), removePin(id) },   // promises
//     onOpen: ({ box, title, sub, count }) => {},  // show these photos in the library
//     onPins: (pins) => {},                        // the pins changed
//   });
//   globe.setData({ points, towns });  globe.setPins(pins);

const Globe = (() => {
  const RAD = Math.PI / 180, TAU = Math.PI * 2;
  const ZOOM_MIN = 0.75, ZOOM_MAX = 4000;
  const NEAR_KM = 50;                    // "your photos from nearby" of a pin
  const TOLS = [0.008, 0.002, 0.0005, 0];   // how coarse each level of the outlines is (1 = the globe's radius)
  const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
  const wrap = (lon) => ((lon + 540) % 360) - 180;
  const T = (s) => (typeof tr === "function" ? tr(s) : s);
  const N = (s) => (typeof nm === "function" ? nm(s) : s);   // a name: shown as it is (i18n.js)
  const country = (s) => (typeof countryName === "function" ? countryName(s) : s);   // in the language in use
  const count = (n, word, many) => (typeof plural === "function" ? plural(n, word, many) : `${n} ${n === 1 ? word : many || word + "s"}`);

  function el(tag, attrs = {}, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v === null || v === undefined || v === false) continue;
      if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
      else if (k === "class") e.className = v;
      else e.setAttribute(k, v === true ? "" : (k === "aria-label" || k === "placeholder" || k === "title") ? T(String(v)) : v);
    }
    for (const kid of kids.flat(Infinity)) if (kid !== null && kid !== undefined && kid !== false) e.append(typeof kid === "string" ? T(kid) : kid);
    return e;
  }
  const svg = (d, extra = "") => {
    const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("aria-hidden", "true");
    s.innerHTML = d.split("|").map((p) => `<path d="${p}"/>`).join("") + extra;
    return s;
  };
  const ICON = {
    plus: () => svg("M12 5v14|M5 12h14"),
    minus: () => svg("M5 12h14"),
    home: () => svg("M3 12h18|M12 3c3 3.2 3 14.8 0 18|M12 3c-3 3.2-3 14.8 0 18", '<circle cx="12" cy="12" r="9"/>'),
    pin: () => svg("M12 21s-6.5-6.1-6.5-11.2a6.5 6.5 0 0 1 13 0C18.5 14.9 12 21 12 21z", '<circle cx="12" cy="9.8" r="2.4"/>'),
    close: () => svg("M6 6l12 12|M18 6 6 18"),
    search: () => svg("m20 20-3.5-3.5", '<circle cx="11" cy="11" r="7"/>'),
  };

  function vec(lat, lon) {
    const c = Math.cos(lat * RAD);
    return [c * Math.cos(lon * RAD), c * Math.sin(lon * RAD), Math.sin(lat * RAD)];
  }

  // -- the outlines, as points on a ball, in a few levels of detail --------------------------------
  const worlds = new Map();
  function loadWorld(url) {
    if (!worlds.has(url)) {
      const p = fetch(url).then((r) => { if (!r.ok) throw new Error(`Error ${r.status}`); return r.json(); }).then(buildWorld);
      p.catch(() => worlds.delete(url));
      worlds.set(url, p);
    }
    return worlds.get(url);
  }

  function thin(v, tol) {
    if (!tol) return v;
    const n = v.length / 3, out = [], t2 = tol * tol;
    let lx = 0, ly = 0, lz = 0;
    for (let i = 0; i < n; i++) {
      const x = v[i * 3], y = v[i * 3 + 1], z = v[i * 3 + 2];
      if (i === 0 || i === n - 1 || (x - lx) ** 2 + (y - ly) ** 2 + (z - lz) ** 2 >= t2) { out.push(x, y, z); lx = x; ly = y; lz = z; }
    }
    return out.length >= 12 ? new Float32Array(out) : null;      // too small to see at this level
  }

  function buildWorld(raw) {
    const line = (enc) => {
      const n = enc.length / 2, v = new Float32Array(n * 3);
      let lon = 0, lat = 0, sx = 0, sy = 0, sz = 0;
      for (let i = 0; i < n; i++) {
        if (i === 0) { lon = enc[0]; lat = enc[1]; } else { lon += enc[i * 2]; lat += enc[i * 2 + 1]; }
        const p = vec(lat / 100, lon / 100);
        v[i * 3] = p[0]; v[i * 3 + 1] = p[1]; v[i * 3 + 2] = p[2];
        sx += p[0]; sy += p[1]; sz += p[2];
      }
      const len = Math.hypot(sx, sy, sz) || 1;
      const c = [sx / len, sy / len, sz / len];
      let min = 1;
      for (let i = 0; i < n; i++) min = Math.min(min, v[i * 3] * c[0] + v[i * 3 + 1] * c[1] + v[i * 3 + 2] * c[2]);
      return { c, rad: Math.acos(clamp(min, -1, 1)), lods: TOLS.map((t) => thin(v, t)) };
    };
    const grid = [];
    for (let lon = -180; lon < 180; lon += 30) {
      const v = [];
      for (let lat = -80; lat <= 80; lat += 2) v.push(...vec(lat, lon));
      grid.push(new Float32Array(v));
    }
    for (let lat = -60; lat <= 60; lat += 30) {
      const v = [];
      for (let lon = -180; lon <= 180; lon += 3) v.push(...vec(lat, lon));
      grid.push(new Float32Array(v));
    }
    return { land: raw.land.map(line), borders: raw.borders.map(line), grid };
  }

  // Names for the globe: countries and cities with the zoom each is named from (Natural Earth), and towns (GeoNames).
  const labelSets = new Map();
  function loadLabels(url) {
    if (!labelSets.has(url)) {
      const p = fetch(url).then((r) => { if (!r.ok) throw new Error(`Error ${r.status}`); return r.json(); }).then((raw) => ({
        countries: raw.countries.map((c) => ({ en: c[0], de: c[1], p: vec(c[2], c[3]), from: c[4], to: c[5] })),
        cities: raw.cities.map((t) => ({ en: t[0], de: t[1], p: vec(t[2], t[3]), from: t[4] - 0.6 * t[5], cc: t[7] })),
        towns: raw.towns.map((t) => ({ name: t[0], p: vec(t[1], t[2]), pop: t[3], cc: t[4] })),
      }));
      p.catch(() => labelSets.delete(url));
      labelSets.set(url, p);
    }
    return labelSets.get(url);
  }

  const STARS = (() => {
    let s = 7;
    const rnd = () => (s = (s * 16807) % 2147483647) / 2147483647;
    return Array.from({ length: 150 }, () => ({ x: rnd(), y: rnd(), r: 0.4 + rnd() * 1.1, a: 0.25 + rnd() * 0.75 }));
  })();

  function roundRect(g, x, y, w, hh, r) {
    g.beginPath();
    g.moveTo(x + r, y);
    g.arcTo(x + w, y, x + w, y + hh, r);
    g.arcTo(x + w, y + hh, x, y + hh, r);
    g.arcTo(x, y + hh, x, y, r);
    g.arcTo(x, y, x + w, y, r);
    g.closePath();
  }

  // Terrain: a picture of the land with shaded relief (ui/terrain.jpg, baked from public-domain NASA
  // pictures), wrapped around the ball by a small WebGL program on its own canvas under the drawing.
  // Without WebGL, or until the picture is there, the land is drawn plain.
  // The full picture is 8192 x 4096: 2.7 MB to load and about 180 MB of graphics memory once on the
  // ball. Phones, small tablets and devices with little memory get the 4096 x 2048 copy instead
  // (1 MB, a quarter of the memory). On a phone screen the ball looks the same; close up, where the
  // finer picture would show, the online map takes over.
  function lightDevice(gl) {
    const short = Math.min(screen.width || 0, screen.height || 0) || Infinity;
    return short <= 820 || (navigator.deviceMemory || 8) <= 4 || gl.getParameter(gl.MAX_TEXTURE_SIZE) < 8192;
  }
  const VERT = "attribute vec2 a; void main() { gl_Position = vec4(a, 0.0, 1.0); }";
  const FRAG = `precision highp float;
    uniform sampler2D tex; uniform vec2 c; uniform float r; uniform mat3 m; uniform float dim; uniform vec3 plain; uniform float fade;
    void main() {
      vec2 p = (gl_FragCoord.xy - c) / r;
      float d = dot(p, p);
      if (d > 1.0) discard;
      vec3 w = m * vec3(p, sqrt(1.0 - d));
      vec2 uv = vec2(atan(w.y, w.x) / 6.283185307 + 0.5, 0.5 - asin(clamp(w.z, -1.0, 1.0)) / 3.141592654);
      gl_FragColor = vec4(mix(texture2D(tex, uv).rgb * dim, plain, fade), 1.0);
    }`;
  function terrainLayer(canvas, url, small, ready) {
    const gl = canvas.getContext("webgl", { antialias: false, alpha: true, premultipliedAlpha: false });
    if (!gl || gl.getShaderPrecisionFormat(gl.FRAGMENT_SHADER, gl.HIGH_FLOAT).precision < 20) return null;
    const shader = (type, src) => { const sh = gl.createShader(type); gl.shaderSource(sh, src); gl.compileShader(sh); return sh; };
    const prog = gl.createProgram();
    gl.attachShader(prog, shader(gl.VERTEX_SHADER, VERT)); gl.attachShader(prog, shader(gl.FRAGMENT_SHADER, FRAG));
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) return null;
    gl.useProgram(prog);
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
    const a = gl.getAttribLocation(prog, "a");
    gl.enableVertexAttribArray(a); gl.vertexAttribPointer(a, 2, gl.FLOAT, false, 0, 0);
    const U = Object.fromEntries(["c", "r", "m", "dim", "plain", "fade"].map((k) => [k, gl.getUniformLocation(prog, k)]));
    const layer = { ok: false, lost: false };
    const img = new Image();
    img.onload = () => {
      const max = gl.getParameter(gl.MAX_TEXTURE_SIZE);
      let src = img;
      if (img.naturalWidth > max) {                 // an old phone: a smaller copy
        src = document.createElement("canvas"); src.width = max; src.height = max / 2;
        src.getContext("2d").drawImage(img, 0, 0, max, max / 2);
      }
      gl.bindTexture(gl.TEXTURE_2D, gl.createTexture());
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB, gl.RGB, gl.UNSIGNED_BYTE, src);
      gl.generateMipmap(gl.TEXTURE_2D);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.REPEAT);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      layer.ok = true; layer.width = Math.min(img.naturalWidth, max);
      ready();
    };
    img.src = small && lightDevice(gl) ? small : url;
    layer.free = () => { const x = gl.getExtension("WEBGL_lose_context"); if (x) x.loseContext(); };
    canvas.addEventListener("webglcontextlost", (e) => { e.preventDefault(); layer.lost = true; ready(); });
    // m: the rows turn the world to the screen, so its transpose (the columns given here) turns back.
    layer.draw = (w, h, cx, cy, r, rows, dim, flat, fade) => {
      if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
      gl.viewport(0, 0, w, h);
      gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT);
      gl.uniform2f(U.c, cx, h - cy); gl.uniform1f(U.r, r); gl.uniform1f(U.dim, dim); gl.uniform3f(U.plain, flat[0], flat[1], flat[2]); gl.uniform1f(U.fade, fade);
      gl.uniformMatrix3fv(U.m, false, rows);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    };
    return layer;
  }

  function create(box, opts) {
    const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const S = {
      lat: 24, lon: 10, zoom: 1, W: 0, H: 0, R: 1, cx: 0, cy: 0, base: 0,
      world: null, failed: false, sites: [], towns: [], pins: [], levels: new Map(), items: [],
      labels: null, sel: null, hover: null, draft: null, pinMode: false, card: null,
      images: new Map(), anim: null, vel: null, spin: !reduced, touched: false,
      ptrs: new Map(), drag: null, pinch: null, raf: 0, last: 0, dead: false, theme: null, colors: null, placed: false,
    };
    let m0 = 0, m1 = 0, m3 = 0, m4 = 0, m5 = 0, m6 = 0, m7 = 0, m8 = 0;     // this frame's turn of the ball

    // -- what is on the page ------------------------------------------------------------------
    box.classList.add("globe-box");
    const canvas = el("canvas", { tabindex: "0", role: "application",
      "aria-label": "Globe of your photos. Drag to turn it; click a point to see the photos from there." });
    const input = el("input", { type: "search", id: `globe-find-${Math.random().toString(36).slice(2, 7)}`, placeholder: "Find a place…",
      "aria-label": "Find a place", autocomplete: "off", spellcheck: "false", enterkeyhint: "search" });
    const results = el("div", { class: "globe-results", role: "listbox", hidden: true });
    const find = el("form", { class: "globe-find", role: "search", onsubmit: (e) => { e.preventDefault(); const b = results.querySelector("button"); if (b) b.click(); } },
      ICON.search(), input, results);
    const pinBtn = el("button", { type: "button", class: "globe-tool wide", "aria-pressed": "false", onclick: () => setPinMode(!S.pinMode) },
      ICON.pin(), el("span", {}, "Pin a place"));
    const tools = el("div", { class: "globe-tools" },
      el("button", { type: "button", class: "globe-tool", "aria-label": "Zoom in", onclick: () => zoomBy(1.8) }, ICON.plus()),
      el("button", { type: "button", class: "globe-tool", "aria-label": "Zoom out", onclick: () => zoomBy(1 / 1.8) }, ICON.minus()),
      el("button", { type: "button", class: "globe-tool", "aria-label": "Show the whole globe", title: "Show the whole globe", onclick: () => home(true) }, ICON.home()));
    const hint = el("div", { class: "globe-hint", role: "status", hidden: true });
    const card = el("section", { class: "globe-card", "aria-live": "polite", hidden: true });
    const note = el("div", { class: "globe-note" }, opts.terrain ? "Map: Natural Earth, NASA · places: GeoNames" : "Map: Natural Earth · places: GeoNames");
    const under = el("canvas", { class: "globe-terrain", "aria-hidden": "true" });
    S.credit = note.textContent;
    const terrain = opts.terrain ? terrainLayer(under, opts.terrain, opts.terrainSmall, () => invalidate()) : null;
    box.append(under, canvas, el("div", { class: "globe-top" }, opts.api && opts.api.find ? find : null, opts.canEdit ? pinBtn : null), tools, hint, card, note);
    const g = canvas.getContext("2d");

    // -- your photos: every GPS point as it is; points that would overlap on the screen share one mark ---
    // A point may stand for several photos at one spot: p[5] of them, with more ids in p[6] (places.points).
    function setData({ points, towns }) {
      const cells = new Map();
      for (const p of points || []) {
        const key = `${p[0].toFixed(5)},${p[1].toFixed(5)}`, n = p[5] || 1;
        let s = cells.get(key);
        if (!s) { s = { lat: 0, lon: 0, n: 0, v: 0, ids: [], s: 90, nn: -90, w: 180, e: -180 }; cells.set(key, s); }
        s.lat += p[0] * n; s.lon += p[1] * n; s.n += n; if (p[4]) s.v += n;
        if (s.ids.length < 8) s.ids.push(p[2]);
        for (const id of p[6] || []) if (s.ids.length < 8) s.ids.push(id);
        s.s = Math.min(s.s, p[0]); s.nn = Math.max(s.nn, p[0]); s.w = Math.min(s.w, p[1]); s.e = Math.max(s.e, p[1]);
      }
      S.sites = [...cells.values()].map((s) => { s.lat /= s.n; s.lon /= s.n; s.p = vec(s.lat, s.lon); return s; }).sort((a, b) => b.n - a.n);
      S.towns = towns || [];
      S.levels.clear();
      if (!S.placed && S.sites.length) { S.placed = true; home(false); }
      invalidate();
    }

    function clustersAt(level) {
      let list = S.levels.get(level);
      if (list) return list;
      const zoom = 2 ** (level / 2), bubbles = zoom >= 2.8;
      const r = (bubbles ? 62 : 42) / (S.base * zoom), r2 = r * r;
      const hash = new Map();
      list = [];
      for (const s of S.sites) {
        const ix = Math.floor(s.p[0] / r), iy = Math.floor(s.p[1] / r), iz = Math.floor(s.p[2] / r);
        let best = null, bd = r2;
        for (let a = ix - 1; a <= ix + 1; a++) for (let b = iy - 1; b <= iy + 1; b++) for (let c = iz - 1; c <= iz + 1; c++) {
          const bucket = hash.get(`${a},${b},${c}`);
          if (!bucket) continue;
          for (const cl of bucket) {
            const d = (cl.seed[0] - s.p[0]) ** 2 + (cl.seed[1] - s.p[1]) ** 2 + (cl.seed[2] - s.p[2]) ** 2;
            if (d < bd) { bd = d; best = cl; }
          }
        }
        if (!best) {
          best = { seed: s.p, x: 0, y: 0, z: 0, count: 0, videos: 0, spots: 0, ids: [], s: 90, n: -90, w: 180, e: -180, bubbles };
          const key = `${ix},${iy},${iz}`;
          if (!hash.has(key)) hash.set(key, []);
          hash.get(key).push(best);
          list.push(best);
        }
        best.x += s.p[0] * s.n; best.y += s.p[1] * s.n; best.z += s.p[2] * s.n;
        best.count += s.n; best.videos += s.v; best.spots++;
        for (const id of s.ids) if (best.ids.length < 8) best.ids.push(id);
        best.s = Math.min(best.s, s.s); best.n = Math.max(best.n, s.nn); best.w = Math.min(best.w, s.w); best.e = Math.max(best.e, s.e);
      }
      for (const c of list) {
        const len = Math.hypot(c.x, c.y, c.z) || 1;
        c.p = [c.x / len, c.y / len, c.z / len];
        c.lat = Math.asin(clamp(c.p[2], -1, 1)) / RAD; c.lon = Math.atan2(c.p[1], c.p[0]) / RAD;
      }
      list.sort((a, b) => a.count - b.count);
      S.levels.set(level, list);
      return list;
    }

    function nearby(lat, lon, km = NEAR_KM) {
      const p = vec(lat, lon), min = Math.cos(km / 6371);
      const out = { count: 0, videos: 0, ids: [], s: 90, n: -90, w: 180, e: -180 };
      for (const s of S.sites) {
        if (s.p[0] * p[0] + s.p[1] * p[1] + s.p[2] * p[2] < min) continue;
        out.count += s.n; out.videos += s.v;
        for (const id of s.ids) if (out.ids.length < 8) out.ids.push(id);
        out.s = Math.min(out.s, s.s); out.n = Math.max(out.n, s.nn); out.w = Math.min(out.w, s.w); out.e = Math.max(out.e, s.e);
      }
      return out;
    }

    function townNear(lat, lon) {
      let best = null, bd = Infinity;
      for (const t of S.towns) {
        const d = (t.lat - lat) ** 2 + ((t.lon - lon) * Math.cos(lat * RAD)) ** 2;
        if (d < bd) { bd = d; best = t; }
      }
      return best;
    }

    // -- where things are on the screen --------------------------------------------------------
    function size() {
      const W = box.clientWidth, H = box.clientHeight;
      if (!W || !H) return false;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      if (canvas.width !== Math.round(W * dpr) || canvas.height !== Math.round(H * dpr)) { canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr); }
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      S.W = W; S.H = H;
      const base = Math.round(Math.min(W, H) * 0.43 / 20) * 20 || 20;
      if (base !== S.base) { S.base = base; S.levels.clear(); }
      S.R = S.base * S.zoom; S.cx = W / 2; S.cy = H / 2;
      box.classList.toggle("narrow", W < 560);
      return true;
    }

    function turn() {
      const sl = Math.sin(S.lon * RAD), cl = Math.cos(S.lon * RAD), sp = Math.sin(S.lat * RAD), cp = Math.cos(S.lat * RAD);
      m0 = -sl; m1 = cl; m3 = -sp * cl; m4 = -sp * sl; m5 = cp; m6 = cp * cl; m7 = cp * sl; m8 = sp;
    }
    // A point of the ball on the screen: [x, y, how much it faces you (under 0: on the far side)].
    function screen(p) {
      return [S.cx + S.R * (m0 * p[0] + m1 * p[1]), S.cy - S.R * (m3 * p[0] + m4 * p[1] + m5 * p[2]), m6 * p[0] + m7 * p[1] + m8 * p[2]];
    }
    function unproject(sx, sy) {
      const x = (sx - S.cx) / S.R, y = (S.cy - sy) / S.R, d = x * x + y * y;
      if (d > 1) return null;
      const z = Math.sqrt(1 - d);
      turn();
      const X = m0 * x + m3 * y + m6 * z, Y = m1 * x + m4 * y + m7 * z, Z = m5 * y + m8 * z;
      return { lat: Math.asin(clamp(Z, -1, 1)) / RAD, lon: Math.atan2(Y, X) / RAD };
    }

    // -- the online map --------------------------------------------------------------------------
    // Close up, the bundled terrain has nothing more to show. With the online map on (Settings) and
    // internet, finer map pieces (256 px tiles of a web map, opts.tiles.url with {s} {z} {x} {y}) are
    // drawn over it: streets, rivers, terrain. They are asked for by the browser, with no referrer.
    // Without internet nothing is asked again for a while, and the globe looks as it does offline.
    // A map service of one's own that never answers (gone, or a typo) gives way to the usual one (opts.tiles.backup).
    const TILE = opts.tiles && opts.tiles.url ? { url: opts.tiles.url, max: opts.tiles.maxZoom || 17, credit: opts.tiles.credit || "",
      backup: opts.tiles.backup || null, worked: false, cache: new Map(), pending: 0, fails: 0, down: 0, tick: 0 } : null;
    const tileKey = (z, x, y) => `${z}/${x}/${y}`;
    function tile(z, x, y, ask) {
      const key = tileKey(z, x, y);
      let t = TILE.cache.get(key);
      if (t) { t.used = TILE.tick; return t; }
      if (!ask || TILE.pending >= 24 || navigator.onLine === false || Date.now() < TILE.down) return null;
      const img = new Image();
      img.referrerPolicy = "no-referrer"; img.decoding = "async";
      t = { img, ok: false, bad: false, used: TILE.tick };
      TILE.pending++;
      img.onload = () => { t.ok = true; TILE.pending--; TILE.fails = 0; TILE.worked = true; invalidate(); };
      img.onerror = () => {
        t.bad = true; TILE.pending--;
        if (TILE.fails + 1 >= 4 && !TILE.worked && TILE.backup && navigator.onLine !== false) {
          const b = TILE.backup;                       // online, but this service never answered: the usual one
          Object.assign(TILE, { url: b.url, max: b.maxZoom || 17, credit: b.credit || "", backup: null, fails: 0 });
          TILE.cache.clear(); S.online = null; invalidate(); return;     // S.online: the credit line is written anew
        }
        if (++TILE.fails >= 4) {                       // no internet, or the map service is away: try again in a while
          TILE.fails = 0; TILE.down = Date.now() + 30000;
          setTimeout(() => { for (const [k, v] of TILE.cache) if (v.bad) TILE.cache.delete(k); invalidate(); }, 30500);
        }
        invalidate();
      };
      img.src = TILE.url.replace("{s}", "abc"[(x + y) % 3]).replace("{z}", z).replace("{x}", x).replace("{y}", y);
      TILE.cache.set(key, t);
      if (TILE.cache.size > 420) {
        for (const [k, v] of TILE.cache) { if (v.used < TILE.tick - 1 && v !== t) TILE.cache.delete(k); if (TILE.cache.size <= 300) break; }
      }
      return t;
    }
    // Draws the map pieces in view; S.tiles: how much of the view they now make up (0: none, 1: all of it).
    function tiles(C) {
      S.tiles = 0;
      if (!TILE) return;
      const { W, H, R, cx, cy } = S;
      const zf = Math.log2(TAU * R * Math.max(Math.cos(S.lat * RAD), 0.2) / 256);     // the zoom a web map has at this size
      const alpha = clamp((zf - 6.2) / 0.8, 0, 1);
      if (alpha <= 0 || Math.abs(S.lat) > 84) return;
      TILE.tick++;
      const z = clamp(Math.ceil(zf - 0.35), 0, TILE.max), n = 2 ** z;
      const ext = Math.asin(Math.min(1, Math.hypot(W, H) / 2 / R)) / RAD;
      const north = Math.min(85, S.lat + ext), south = Math.max(-85, S.lat - ext);
      const half = Math.min(180, ext / Math.max(0.05, Math.cos(Math.max(Math.abs(north), Math.abs(south)) * RAD)));
      const row = (lat) => (1 - Math.asinh(Math.tan(lat * RAD)) / Math.PI) / 2 * n;
      const latOf = (y) => Math.atan(Math.sinh(Math.PI * (1 - 2 * y / n))) / RAD;
      const x0 = Math.floor((S.lon - half + 180) / 360 * n), x1 = Math.floor((S.lon + half + 180) / 360 * n);
      const y0 = clamp(Math.floor(row(north)), 0, n - 1), y1 = clamp(Math.floor(row(south)), 0, n - 1);
      if ((x1 - x0 + 1) * (y1 - y0 + 1) > 120) return;
      const dpr = canvas.width / W, parts = z < 9 ? 4 : z < 12 ? 2 : 1, ask = !S.anim;
      const dark = clamp((1 - (parseFloat(C.dim) || 1)) * 1.4, 0, 0.5);
      let all = 0, there = 0;
      g.save();
      g.beginPath(); g.arc(cx, cy, R, 0, TAU); g.clip();
      g.imageSmoothingQuality = "high";
      for (let xx = x0; xx <= x1; xx++) for (let y = y0; y <= y1; y++) {
        const x = ((xx % n) + n) % n;
        all++;
        const t = tile(z, x, y, ask);
        let img = t && t.ok ? t.img : null, k = 1, px = x, py = y;
        // Not there yet: the part of a coarser piece that covers it, if that one is.
        for (let pz = z - 1; !img && pz >= Math.max(0, z - 5); pz--) {
          px >>= 1; py >>= 1; k *= 2;
          const up = TILE.cache.get(tileKey(pz, px, py));
          if (up && up.ok) { up.used = TILE.tick; img = up.img; }
        }
        if (!img) continue;
        there += k === 1 ? 1 : 0.5;
        const side = img.naturalWidth / k / parts, ox = (x - px * k) * img.naturalWidth / k, oy = (y - py * k) * img.naturalWidth / k;
        for (let i = 0; i < parts; i++) for (let j = 0; j < parts; j++) {
          // A piece of a piece is so small on the ball that it is drawn as a straight-sided patch.
          const west = (xx + i / parts) / n * 360 - 180, east = (xx + (i + 1) / parts) / n * 360 - 180;
          const top = latOf(y + j / parts), bottom = latOf(y + (j + 1) / parts);
          const a = screen(vec(top, west)), b = screen(vec(top, east)), c = screen(vec(bottom, west));
          if (a[2] < 0.02 || b[2] < 0.02 || c[2] < 0.02) continue;
          const more = side * (1 + 0.7 / Math.max(8, Math.abs(b[0] - a[0])));        // a hair over the seam
          g.setTransform(dpr * (b[0] - a[0]) / side, dpr * (b[1] - a[1]) / side, dpr * (c[0] - a[0]) / side, dpr * (c[1] - a[1]) / side, dpr * a[0], dpr * a[1]);
          g.globalAlpha = alpha;
          g.drawImage(img, ox + i * side, oy + j * side, side, side, 0, 0, more, more);
          if (dark) { g.globalAlpha = alpha * dark; g.fillStyle = "#000"; g.fillRect(0, 0, side, side); }
        }
      }
      g.restore();
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      S.tiles = all ? alpha * there / all : 0;
    }

    // -- drawing -----------------------------------------------------------------------------------
    function colors() {
      const theme = document.documentElement.dataset.theme || "";
      if (S.colors && S.theme === theme) return S.colors;
      const cs = getComputedStyle(box), v = (n) => cs.getPropertyValue(n).trim();
      S.theme = theme;
      S.colors = Object.fromEntries(["sea-a", "sea-b", "sea-c", "land", "coast", "border", "grid", "glow", "glow-off", "shade", "shine", "rim", "star",
        "name", "name-halo", "country", "dim", "t-name", "t-halo", "t-country", "t-coast", "t-border", "t-shade", "point", "point-ring", "point-text", "pin", "pin-ring", "frame", "empty", "label-bg", "label-text"].map((k) => [k, v(`--globe-${k}`)]));
      return S.colors;
    }

    function poly(v) {
      const n = v.length / 3, { cx, cy, R } = S;
      let start = -1;
      for (let i = 0; i < n; i++) if (m6 * v[i * 3] + m7 * v[i * 3 + 1] + m8 * v[i * 3 + 2] > 0) { start = i; break; }
      if (start < 0) return;
      let px = 0, py = 0, pz = 0, vis = true, out = 0;
      for (let k = 0; k <= n; k++) {
        const i = ((start + k) % n) * 3, X = v[i], Y = v[i + 1], Z = v[i + 2];
        const x = m0 * X + m1 * Y, y = m3 * X + m4 * Y + m5 * Z, z = m6 * X + m7 * Y + m8 * Z;
        if (k === 0) g.moveTo(cx + R * x, cy - R * y);
        else if (z > 0) {
          if (!vis) {                    // back from the far side: along the edge of the ball to here
            const t = pz / (pz - z), a = Math.atan2(-(py + t * (y - py)), px + t * (x - px));
            let d = a - out;
            while (d > Math.PI) d -= TAU;
            while (d < -Math.PI) d += TAU;
            g.arc(cx, cy, R, out, a, d < 0);
            vis = true;
          }
          g.lineTo(cx + R * x, cy - R * y);
        } else if (vis) {
          const t = pz / (pz - z);
          out = Math.atan2(-(py + t * (y - py)), px + t * (x - px));
          g.lineTo(cx + R * Math.cos(out), cy + R * Math.sin(out));
          vis = false;
        }
        px = x; py = y; pz = z;
      }
      g.closePath();
    }

    function line(v) {
      const n = v.length / 3, { cx, cy, R } = S;
      let px = 0, py = 0, pz = -1;
      for (let k = 0; k < n; k++) {
        const i = k * 3, X = v[i], Y = v[i + 1], Z = v[i + 2];
        const x = m0 * X + m1 * Y, y = m3 * X + m4 * Y + m5 * Z, z = m6 * X + m7 * Y + m8 * Z;
        if (z > 0) {
          if (k === 0) g.moveTo(cx + R * x, cy - R * y);
          else if (pz <= 0) { const t = pz / (pz - z); g.moveTo(cx + R * (px + t * (x - px)), cy - R * (py + t * (y - py))); g.lineTo(cx + R * x, cy - R * y); }
          else g.lineTo(cx + R * x, cy - R * y);
        } else if (k > 0 && pz > 0) { const t = pz / (pz - z); g.lineTo(cx + R * (px + t * (x - px)), cy - R * (py + t * (y - py))); }
        px = x; py = y; pz = z;
      }
    }

    function image(id) {
      let img = S.images.get(id);
      if (!img) {
        if (S.images.size > 400) S.images.clear();
        img = new Image();
        img.onload = invalidate;
        img.src = opts.thumb(id);
        S.images.set(id, img);
      }
      return img;
    }

    function drawPin(x, y, k, C, strong) {
      const r = 9 * k, top = y - 23 * k;
      g.save();
      g.shadowColor = "rgba(0,0,0,.45)"; g.shadowBlur = 6; g.shadowOffsetY = 2;
      g.beginPath();
      g.moveTo(x, y);
      g.bezierCurveTo(x - 3 * k, y - 8 * k, x - r, top + 6 * k, x - r, top);
      g.arc(x, top, r, Math.PI, 0);
      g.bezierCurveTo(x + r, top + 6 * k, x + 3 * k, y - 8 * k, x, y);
      g.closePath();
      g.fillStyle = C.pin; g.fill();
      g.restore();
      g.lineWidth = strong ? 2.5 : 1.5; g.strokeStyle = C["pin-ring"]; g.stroke();
      g.beginPath(); g.arc(x, top, 3.2 * k, 0, TAU); g.fillStyle = C["pin-ring"]; g.fill();
    }

    function label(text, x, y, C) {
      g.font = "600 12px system-ui, 'Segoe UI', sans-serif";
      const w = Math.min(g.measureText(text).width, 160) + 14;
      g.fillStyle = C["label-bg"];
      roundRect(g, x - w / 2, y, w, 22, 11); g.fill();
      g.fillStyle = C["label-text"]; g.textAlign = "center"; g.textBaseline = "middle";
      g.fillText(text, x, y + 11.5, 160);
      g.textAlign = "left";
    }

    // Country and place names, chosen the way a map chooses them: Natural Earth says from which zoom each
    // country and city is named (capitals and world cities first), and close up the smaller towns of the
    // GeoNames list follow, biggest first. Names never overlap, and step aside for your photos and pins.
    function names(C) {
      const { W, H } = S, L = S.labels, taken = [], marks = [];
      for (const it of S.items) { taken.push([it.x - it.r, it.y - it.r, it.x + it.r, it.y + it.r]); marks.push({ x: it.x, y: it.y, r: it.r, named: false }); }
      const free = (b) => { for (const t of taken) if (b[0] < t[2] && b[2] > t[0] && b[1] < t[3] && b[3] > t[1]) return false; return true; };
      const german = typeof UI === "object" && UI.lang === "de";
      const n = Math.log2(TAU * S.R / 256);        // the zoom of a flat web map that shows the world this big
      const ink = S.relief ? C["t-name"] : C.name, halo = S.relief ? C["t-halo"] : C["name-halo"];   // S.fade: the land is plain again, the same colours still read well
      g.textBaseline = "middle"; g.lineJoin = "round"; g.textAlign = "left";

      // The country in the middle of the view is the one you are looking at: close up, its places come first.
      let home = null;
      if (n >= 4.6) {
        let best = 0.9975;
        for (const t of L.cities) {
          const d = m6 * t.p[0] + m7 * t.p[1] + m8 * t.p[2];
          if (d > best) { best = d; home = t.cc; }
        }
      }
      let placed = 0;
      const place = (name, p, big) => {
        const z = m6 * p[0] + m7 * p[1] + m8 * p[2];
        if (z < 0.25) return;
        const [x, y] = screen(p);
        if (x < 0 || y < 0 || x > W || y > H) return;
        g.font = big ? "600 13px system-ui, 'Segoe UI', sans-serif" : "500 12px system-ui, 'Segoe UI', sans-serif";
        const w = g.measureText(name).width;
        const under = marks.find((k) => (k.x - x) ** 2 + (k.y - y) ** 2 < k.r * k.r);
        let spots;
        if (under) {                               // one of your photo points is on it: its name goes beside the point
          if (under.named || !big) return;
          spots = [[under.x + under.r + 11, under.y], [under.x - under.r - 11 - w, under.y], [under.x - w / 2, under.y + under.r + 15]];
        } else {
          if (!free([x - 5, y - 5, x + 5, y + 5])) return;
          spots = [[x + 7, y], [x - 7 - w, y], [x - w / 2, y - 14], [x - w / 2, y + 14]];
        }
        for (const [tx, ty] of spots) {
          const b = [tx - 9, ty - 13, tx + w + 9, ty + 13];
          if (b[0] < 0 || b[2] > W || !free(b)) continue;
          taken.push(b); placed++;
          g.globalAlpha = clamp((z - 0.25) / 0.2, 0, 1);
          g.fillStyle = ink;
          if (under) under.named = true;
          else { taken.push([x - 5, y - 5, x + 5, y + 5]); g.beginPath(); g.arc(x, y, big ? 2.6 : 2, 0, TAU); g.fill(); }
          g.lineWidth = 3; g.strokeStyle = halo; g.strokeText(name, tx, ty + 0.5);
          g.fillText(name, tx, ty + 0.5);
          return;
        }
      };
      const cities = (from, to) => {
        for (const t of L.cities) {
          if (t.from > to || placed >= 46) break;
          if (t.from <= from || (home && t.cc !== home && t.from > to - 0.9)) continue;
          place(german ? t.de : t.en, t.p, t.from <= n - 1.6);
        }
      };
      cities(-9, n - 1.4);                         // the cities everyone knows, before anything else
      g.font = "600 11px system-ui, 'Segoe UI', sans-serif"; g.textAlign = "center"; g.fillStyle = S.relief ? C["t-country"] : C.country;
      g.strokeStyle = halo; g.lineWidth = 2.5;
      if ("letterSpacing" in g) g.letterSpacing = "1.2px";
      for (const c of L.countries) {
        if (c.from > n - 0.4) break;
        if (n > c.to + 1.5) continue;
        const [x, y, z] = screen(c.p);
        if (z < 0.3 || x < 0 || y < 0 || x > W || y > H) continue;
        const text = (german ? c.de : c.en).toUpperCase(), w = g.measureText(text).width / 2 + 8;
        if (text.length > 18 && n < 4.5) continue;
        for (const dy of [0, -17, 17, -32, 32]) {
          const b = [x - w, y + dy - 11, x + w, y + dy + 11];
          if (!free(b)) continue;
          taken.push(b);
          g.globalAlpha = clamp((z - 0.3) / 0.25, 0, 1) * clamp((c.to + 1.5 - n) / 0.8, 0, 1);
          if (S.relief) g.strokeText(text, x, y + dy);
          g.fillText(text, x, y + dy);
          break;
        }
      }
      if ("letterSpacing" in g) g.letterSpacing = "0px";
      g.textAlign = "left";
      cities(n - 1.4, n - 0.25);
      if (n >= 7) {
        const min = 90000 / 2 ** (n - 7);
        for (const t of L.towns) {
          if (t.pop < min || placed >= 46) break;
          if (home && t.cc !== home && t.pop < min * 2.5) continue;
          place(t.name, t.p, false);
        }
      }
      g.globalAlpha = 1;
    }

    function draw() {
      if (!size()) return;
      const { W, H, R, cx, cy } = S, C = colors();
      turn();
      g.clearRect(0, 0, W, H);
      if (C.star) {
        g.fillStyle = C.star;
        for (const s of STARS) {
          const x = (((s.x - S.lon / 720) % 1) + 1) % 1 * W, y = (((s.y + S.lat / 900) % 1) + 1) % 1 * H;
          if ((x - cx) ** 2 + (y - cy) ** 2 < R * R) continue;           // behind the globe
          g.globalAlpha = s.a;
          g.beginPath(); g.arc(x, y, s.r, 0, TAU); g.fill();
        }
        g.globalAlpha = 1;
      }
      const far = R > Math.max(W, H) * 3;        // so close that the edge of the ball is far off the screen
      if (!far) {
        const glow = g.createRadialGradient(cx, cy, R * 0.97, cx, cy, R * 1.2);
        glow.addColorStop(0, C.glow); glow.addColorStop(1, C["glow-off"]);
        g.fillStyle = glow; g.beginPath(); g.arc(cx, cy, R * 1.2, 0, TAU); g.moveTo(cx + R, cy); g.arc(cx, cy, R, 0, TAU); g.fill("evenodd");
      }
      const sea = g.createRadialGradient(cx - R * 0.35, cy - R * 0.4, 0, cx, cy, R * 1.05);
      sea.addColorStop(0, C["sea-a"]); sea.addColorStop(0.55, C["sea-b"]); sea.addColorStop(1, C["sea-c"]);
      // With terrain the land is the picture underneath, and only the sea is painted here, around the land.
      const relief = !!(terrain && terrain.ok && !terrain.lost && S.world);
      S.relief = relief;
      if (relief) {
        const dpr = canvas.width / W;
        // The picture is only so sharp: before its pixels would show, it gives way to the plain land.
        const texel = TAU * R / terrain.width, hex = /^#([0-9a-f]{6})$/i.exec(C.land);
        const flat = hex ? [0, 2, 4].map((i) => parseInt(hex[1].slice(i, i + 2), 16) / 255) : [0.5, 0.5, 0.5];
        S.fade = clamp((texel - 4) / 5, 0, 1);
        terrain.draw(canvas.width, canvas.height, cx * dpr, cy * dpr, R * dpr, [m0, m1, 0, m3, m4, m5, m6, m7, m8], parseFloat(C.dim) || 1, flat, S.fade);
      } else {
        if (terrain && under.width) { under.width = 0; }
        g.fillStyle = sea; g.beginPath(); g.arc(cx, cy, R, 0, TAU); g.fill();
      }

      if (S.world) {
        g.lineJoin = "round";
        if (!relief) {
          g.beginPath();
          for (const v of S.world.grid) line(v);
          g.strokeStyle = C.grid; g.lineWidth = 1; g.stroke();
        }
        let lod = TOLS.length - 1;
        for (let i = 0; i < TOLS.length; i++) if (TOLS[i] * R <= 2.2) { lod = i; break; }
        const view = Math.asin(Math.min(1, Math.hypot(W, H) / 2 / R));
        const seen = (ring) => {
          const d = m6 * ring.c[0] + m7 * ring.c[1] + m8 * ring.c[2];
          if (d < -Math.sin(Math.min(ring.rad, Math.PI / 2))) return false;
          return view >= 1.5 || Math.acos(clamp(d, -1, 1)) - ring.rad <= view;
        };
        g.beginPath();
        for (const ring of S.world.land) { const v = ring.lods[lod]; if (v && seen(ring)) poly(v); }
        if (relief) {
          g.moveTo(cx + R, cy); g.arc(cx, cy, R, 0, TAU); g.closePath();
          g.fillStyle = sea; g.fill("evenodd");
          g.strokeStyle = C["t-coast"]; g.lineWidth = 1; g.stroke();
        } else {
          g.fillStyle = C.land; g.fill("evenodd");
          g.strokeStyle = C.coast; g.lineWidth = 1; g.stroke();
        }
        tiles(C);
        const online = S.tiles >= 0.5;
        if (online !== S.online) { S.online = online; note.textContent = online && TILE.credit ? T(TILE.credit) : S.credit; }
        if (S.zoom >= 1.5 && !online) {
          g.beginPath();
          for (const ring of S.world.borders) { const v = ring.lods[lod]; if (v && seen(ring)) line(v); }
          g.strokeStyle = relief ? C["t-border"] : C.border; g.lineWidth = relief ? 1.2 : 1; g.stroke();
        }
      }
      if (!far) {
        const shade = g.createRadialGradient(cx - R * 0.4, cy - R * 0.45, 0, cx - R * 0.1, cy - R * 0.1, R * 1.25);
        shade.addColorStop(0, relief ? "rgba(0,0,0,0)" : C.shine); shade.addColorStop(relief ? 0.6 : 0.45, "rgba(0,0,0,0)"); shade.addColorStop(1, relief ? C["t-shade"] : C.shade);
        g.fillStyle = shade; g.beginPath(); g.arc(cx, cy, R, 0, TAU); g.fill();
        const rim = g.createRadialGradient(cx, cy, R * 0.86, cx, cy, R);
        rim.addColorStop(0, "rgba(0,0,0,0)"); rim.addColorStop(1, C.rim);
        g.fillStyle = rim; g.beginPath(); g.arc(cx, cy, R, 0, TAU); g.fill();
      }

      if (S.labels && !S.online) names(C);       // the online map has its own names

      // Your photos.
      S.items = [];
      const level = clamp(Math.round(Math.log2(S.zoom) * 2), 0, 24);
      for (const c of clustersAt(level)) {
        const [x, y, z] = screen(c.p);
        if (z < 0.04 || x < -40 || y < -40 || x > W + 40 || y > H + 40) continue;
        const a = clamp((z - 0.04) / 0.22, 0, 1), sel = S.sel && S.sel.cluster === c, hov = S.hover && S.hover.c === c;
        g.globalAlpha = a;
        if (c.bubbles) {
          const d = Math.min(56, 40 + Math.log2(c.count) * 2.6) + (hov ? 4 : 0), r = d / 2;
          g.save();
          g.shadowColor = "rgba(0,0,0,.5)"; g.shadowBlur = 10; g.shadowOffsetY = 3;
          g.beginPath(); g.arc(x, y, r + 2.5, 0, TAU); g.fillStyle = sel ? C.point : C.frame; g.fill();
          g.restore();
          const img = image(c.ids[0]);
          g.save();
          g.beginPath(); g.arc(x, y, r, 0, TAU); g.clip();
          if (img.complete && img.naturalWidth) {
            const k = Math.max(d / img.naturalWidth, d / img.naturalHeight);
            g.drawImage(img, x - img.naturalWidth * k / 2, y - img.naturalHeight * k / 2, img.naturalWidth * k, img.naturalHeight * k);
          } else { g.fillStyle = C.empty; g.fillRect(x - r, y - r, d, d); }
          g.restore();
          if (c.count > 1) {
            const text = c.count > 999 ? `${Math.round(c.count / 100) / 10}k` : String(c.count);
            g.font = "600 12px system-ui, 'Segoe UI', sans-serif";
            const tw = g.measureText(text).width + 12;
            g.fillStyle = C.point; roundRect(g, x + r * 0.72 - tw / 2, y - r - 7, tw, 20, 10); g.fill();
            g.fillStyle = C["point-text"]; g.textBaseline = "middle"; g.textAlign = "center";
            g.fillText(text, x + r * 0.72, y - r + 3.5); g.textAlign = "left";
          }
          S.items.push({ c, x, y, r: r + 4 });
        } else {
          const r = Math.min(17, 4.5 + Math.log2(c.count + 1) * 1.55) * (0.8 + 0.2 * z) + (hov ? 1.5 : 0);
          g.beginPath(); g.arc(x, y, r * 1.75, 0, TAU);
          g.fillStyle = C.point; g.globalAlpha = a * (sel ? 0.4 : 0.2); g.fill();
          g.globalAlpha = a;
          g.beginPath(); g.arc(x, y, r, 0, TAU); g.fillStyle = C.point; g.fill();
          g.lineWidth = sel ? 2.5 : 1.25; g.strokeStyle = C["point-ring"]; g.stroke();
          if (r >= 11.5) {
            g.font = "700 11px system-ui, 'Segoe UI', sans-serif"; g.fillStyle = C["point-text"]; g.textAlign = "center"; g.textBaseline = "middle";
            g.fillText(c.count > 999 ? `${Math.round(c.count / 100) / 10}k` : String(c.count), x, y + 0.5); g.textAlign = "left";
          }
          S.items.push({ c, x, y, r: Math.max(r + 5, 14) });
        }
      }
      g.globalAlpha = 1;
      if (S.sel && S.sel.p && !S.sel.pin) {
        const [x, y, z] = screen(S.sel.p);
        if (z > 0.04) { g.beginPath(); g.arc(x, y, 36, 0, TAU); g.strokeStyle = C["point-ring"]; g.globalAlpha = 0.9; g.lineWidth = 2; g.setLineDash([4, 5]); g.stroke(); g.setLineDash([]); g.globalAlpha = 1; }
      }

      // Your pins, and the one being set.
      const drawn = [];
      for (const pin of S.pins) {
        if (!pin.p) pin.p = vec(pin.lat, pin.lon);
        const [x, y, z] = screen(pin.p);
        if (z < 0.04 || x < -40 || y < -10 || x > W + 40 || y > H + 60) continue;
        drawn.push({ pin, x, y, z });
      }
      drawn.sort((a, b) => a.y - b.y);
      for (const d of drawn) {
        const sel = S.sel && S.sel.pin === d.pin.id, hov = S.hover && S.hover.pin === d.pin;
        g.globalAlpha = clamp((d.z - 0.04) / 0.22, 0, 1);
        drawPin(d.x, d.y, sel || hov ? 1.2 : 1, C, sel);
        if (sel || hov || S.zoom >= 1.7) label(d.pin.name, d.x, d.y + 5, C);
        S.items.push({ pin: d.pin, x: d.x, y: d.y - 14, r: 17 });
      }
      g.globalAlpha = 1;
      if (S.draft) {
        const [x, y, z] = screen(vec(S.draft.lat, S.draft.lon));
        if (z > 0.04) drawPin(x, y, 1.25, C, true);
      }
    }

    // -- moving ----------------------------------------------------------------------------------
    function invalidate() {
      if (!S.raf && !S.dead) S.raf = requestAnimationFrame(frame);
    }
    function frame(ts) {
      S.raf = 0;
      if (S.dead) return;
      if (!box.isConnected) { destroy(); return; }
      // Hidden (another tab of the phone page): stop until the ResizeObserver sees it again.
      if (!box.clientWidth || !box.clientHeight) { S.last = 0; return; }
      const dt = Math.min(ts - (S.last || ts), 64);
      S.last = ts;
      let more = false;
      if (S.anim) {
        const a = S.anim, t = clamp((ts - (a.t0 || (a.t0 = ts))) / a.ms, 0, 1), e = t < 0.5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2;
        S.lat = a.lat0 + (a.lat1 - a.lat0) * e;
        S.lon = wrap(a.lon0 + a.dlon * e);
        S.zoom = Math.exp(a.z0 + (a.z1 - a.z0) * e) * (1 - a.dip * Math.sin(Math.PI * t));
        if (t >= 1) S.anim = null; else more = true;
      } else if (S.vel) {
        S.lon = wrap(S.lon + S.vel[0] * dt); S.lat = clamp(S.lat + S.vel[1] * dt, -85, 85);
        const k = Math.exp(-dt / 320);
        S.vel[0] *= k; S.vel[1] *= k;
        if (Math.hypot(S.vel[0], S.vel[1]) < 0.002) S.vel = null; else more = true;
      } else if (S.spin && !S.touched && !document.hidden) {
        S.lon = wrap(S.lon + dt * 0.0035);
        more = true;
      }
      draw();
      if (more) invalidate(); else S.last = 0;
    }

    function fly(lat, lon, zoom, ms = 900) {
      S.touched = true; S.vel = null;
      zoom = clamp(zoom || S.zoom, ZOOM_MIN, ZOOM_MAX);
      if (S.card && S.W < 560) lat -= S.H * 0.25 / (S.base * zoom) / RAD;      // keep it clear of the card
      lat = clamp(lat, -85, 85);
      const dlon = wrap(lon - S.lon), far = Math.hypot(dlon * Math.cos(lat * RAD), lat - S.lat);
      if (reduced || !S.W) { S.lat = lat; S.lon = wrap(lon); S.zoom = zoom; S.anim = null; invalidate(); return; }
      S.anim = { t0: 0, ms: ms + Math.min(700, far * 8), lat0: S.lat, lat1: lat, lon0: S.lon, dlon, z0: Math.log(S.zoom), z1: Math.log(zoom),
        dip: Math.min(0.45, far / 200) * (Math.min(S.zoom, zoom) > 1 ? 1 : 0.3) };
      invalidate();
    }

    // The whole globe, turned to where most of your photos are.
    function home(animated) {
      const top = S.sites.length ? clustersAt(0).reduce((a, b) => (b.count > a.count ? b : a)) : null;
      const lat = top ? clamp(top.lat * 0.6, -40, 40) : 24, lon = top ? top.lon : 10;
      closeCard();
      if (animated) { fly(lat, lon, 1); return; }
      S.lat = lat; S.lon = wrap(lon - (reduced ? 0 : 50)); S.zoom = 1;
      if (!reduced) { S.anim = { t0: 0, ms: 1800, lat0: S.lat, lat1: lat, lon0: S.lon, dlon: 50, z0: Math.log(0.86), z1: 0, dip: 0 }; }
      invalidate();
    }

    function zoomBy(f, x, y) {
      S.touched = true; S.anim = null;
      const before = x === undefined ? null : unproject(x, y);
      S.zoom = clamp(S.zoom * f, ZOOM_MIN, ZOOM_MAX);
      S.R = S.base * S.zoom;
      const after = before && unproject(x, y);
      if (before && after) { S.lon = wrap(S.lon + before.lon - after.lon); S.lat = clamp(S.lat + before.lat - after.lat, -85, 85); }
      invalidate();
    }

    const pos = (e) => { const r = canvas.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
    function hit(x, y) {
      for (let i = S.items.length - 1; i >= 0; i--) {
        const it = S.items[i];
        if ((it.x - x) ** 2 + (it.y - y) ** 2 <= it.r * it.r) return it;
      }
      return null;
    }

    canvas.addEventListener("pointerdown", (e) => {
      canvas.setPointerCapture(e.pointerId);
      S.ptrs.set(e.pointerId, pos(e));
      S.touched = true; S.anim = null; S.vel = null;
      if (S.ptrs.size === 1) {
        const [x, y] = pos(e);
        S.drag = { x, y, lat: S.lat, lon: S.lon, moved: false, t: performance.now(), lx: x, ly: y, v: [0, 0] };
      } else if (S.ptrs.size === 2) {
        const [a, b] = [...S.ptrs.values()];
        S.pinch = { d: Math.hypot(a[0] - b[0], a[1] - b[1]) || 1, zoom: S.zoom };
        if (S.drag) S.drag.moved = true;
      }
    });
    canvas.addEventListener("pointermove", (e) => {
      const [x, y] = pos(e);
      if (!S.ptrs.has(e.pointerId)) {
        const h = S.pinMode ? null : hit(x, y);
        if ((h && (h.c || h.pin)) !== (S.hover && (S.hover.c || S.hover.pin))) { S.hover = h; invalidate(); }
        canvas.style.cursor = S.pinMode ? "crosshair" : h ? "pointer" : "";
        return;
      }
      S.ptrs.set(e.pointerId, [x, y]);
      if (S.pinch && S.ptrs.size === 2) {
        const [a, b] = [...S.ptrs.values()];
        S.zoom = clamp(S.pinch.zoom * Math.hypot(a[0] - b[0], a[1] - b[1]) / S.pinch.d, ZOOM_MIN, ZOOM_MAX);
        invalidate();
      } else if (S.drag && S.ptrs.size === 1) {
        const d = S.drag, dx = x - d.x, dy = y - d.y;
        if (Math.abs(dx) + Math.abs(dy) > 5) { d.moved = true; canvas.classList.add("dragging"); }
        if (!d.moved) return;
        const perLon = 1 / (S.R * Math.max(0.35, Math.cos(S.lat * RAD)) * RAD), perLat = 1 / (S.R * RAD);
        S.lon = wrap(d.lon - dx * perLon); S.lat = clamp(d.lat + dy * perLat, -85, 85);
        const now = performance.now(), dt = Math.max(1, now - d.t);
        d.v = [d.v[0] * 0.5 - (x - d.lx) * perLon / dt * 0.5, d.v[1] * 0.5 + (y - d.ly) * perLat / dt * 0.5];
        d.t = now; d.lx = x; d.ly = y;
        invalidate();
      }
    });
    const up = (e) => {
      if (!S.ptrs.has(e.pointerId)) return;
      S.ptrs.delete(e.pointerId);
      if (S.ptrs.size < 2) S.pinch = null;
      if (S.ptrs.size) return;
      canvas.classList.remove("dragging");
      const d = S.drag;
      S.drag = null;
      if (!d) return;
      if (!d.moved && e.type === "pointerup") tap(...pos(e));
      else if (d.moved && !reduced && performance.now() - d.t < 80 && Math.hypot(d.v[0], d.v[1]) > 0.01) { S.vel = d.v; invalidate(); }
    };
    canvas.addEventListener("pointerup", up);
    canvas.addEventListener("pointercancel", up);
    canvas.addEventListener("pointerleave", () => { if (S.hover) { S.hover = null; invalidate(); } });
    canvas.addEventListener("wheel", (e) => { e.preventDefault(); zoomBy(Math.exp(-clamp(e.deltaY, -120, 120) * 0.0022), ...pos(e)); }, { passive: false });
    canvas.addEventListener("dblclick", (e) => { const at = unproject(...pos(e)); if (at && !S.pinMode) fly(at.lat, at.lon, S.zoom * 2, 500); });
    canvas.addEventListener("keydown", (e) => {
      const step = 18 / S.zoom;
      const keys = { ArrowLeft: [0, -step], ArrowRight: [0, step], ArrowUp: [step, 0], ArrowDown: [-step, 0] };
      if (keys[e.key]) { e.preventDefault(); S.touched = true; S.anim = null; S.lat = clamp(S.lat + keys[e.key][0], -85, 85); S.lon = wrap(S.lon + keys[e.key][1]); invalidate(); }
      else if (e.key === "+" || e.key === "=") zoomBy(1.5);
      else if (e.key === "-") zoomBy(1 / 1.5);
      else if (e.key === "Escape") { if (S.pinMode) setPinMode(false); else closeCard(); }
    });

    function tap(x, y) {
      if (S.pinMode) {
        const at = unproject(x, y);
        if (at) pinForm({ lat: at.lat, lon: at.lon });
        return;
      }
      const h = hit(x, y);
      if (h && h.pin) showPin(h.pin);
      else if (h && h.c) showCluster(h.c);
      else if (S.card !== "form") closeCard();
    }

    // -- the card: what is at the point you picked ---------------------------------------------------
    function closeCard() {
      card.hidden = true; card.replaceChildren();
      S.card = null; S.sel = null; S.draft = null;
      invalidate();
    }
    function openCard(kind, ...kids) {
      S.card = kind;
      card.replaceChildren(el("button", { type: "button", class: "globe-x", "aria-label": "Close", onclick: () => { if (kind === "form") setPinMode(false); closeCard(); } }, ICON.close()), ...kids.flat(Infinity).filter((k) => k !== null && k !== undefined && k !== false));
      card.hidden = false;
    }
    const coords = (lat, lon) => `${Math.abs(lat).toFixed(5)}° ${lat >= 0 ? "N" : "S"}, ${Math.abs(lon).toFixed(5)}° ${lon >= 0 ? (typeof UI === "object" && UI.lang === "de" ? "O" : "E") : "W"}`;
    const howMany = (c) => [c.count - c.videos ? count(c.count - c.videos, "photo") : null, c.videos ? count(c.videos, "video") : null].filter(Boolean).join(" · ");
    function strip(c, open) {
      const shown = c.ids.slice(0, c.count > 5 ? 4 : 5);
      return el("button", { type: "button", class: "globe-strip", onclick: open, "aria-label": "Show all" },
        shown.map((id) => el("img", { src: opts.thumb(id), alt: "", loading: "lazy" })),
        c.count > shown.length ? el("span", { class: "more" }, `+${(c.count - shown.length).toLocaleString(typeof UI === "object" ? UI.locale : undefined)}`) : null);
    }
    function areaOf(c, title, sub) {
      const pad = 0.002;
      return { box: [c.s - pad, c.w - pad, c.n + pad, c.e + pad].map((n) => n.toFixed(5)).join(","), title, sub, count: c.count };
    }

    function showCluster(c) {
      const town = townNear(c.lat, c.lon);
      const title = town ? `Near ${N(town.name)}` : "This area";
      const span = Math.max(c.n - c.s, (c.e - c.w) * Math.cos(c.lat * RAD), 0.00002) * RAD;
      const open = () => opts.onOpen && opts.onOpen(areaOf(c, title, `${count(c.count, "photo")} on the map${town ? " · " + N(town.country) : ""}`));
      S.sel = { cluster: c, p: c.p }; S.draft = null;
      openCard("cluster",
        el("h3", {}, title),
        el("p", { class: "sub" }, [town && N(town.country), howMany(c)].filter(Boolean).join(" · ")),
        c.spots === 1
          ? el("p", { class: "globe-coords" }, document.createTextNode(coords(c.lat, c.lon)))
          : el("p", { class: "globe-coords" }, `${count(c.spots, "GPS point")} grouped at this zoom`),
        strip(c, open),
        el("div", { class: "globe-actions" },
          el("button", { type: "button", class: "btn primary", onclick: open }, "Show all"),
          c.spots > 1 ? el("button", { type: "button", class: "btn", onclick: () => { closeCard(); fly(c.lat, c.lon, Math.min(S.W, S.H) * 0.5 / (S.base * span), 700); } }, "Zoom in") : null,
          opts.canEdit ? el("button", { type: "button", class: "btn", onclick: () => pinForm({ lat: c.lat, lon: c.lon, name: town ? town.name : "" }) }, "Pin this place") : null));
      fly(c.lat, c.lon, Math.max(S.zoom, Math.min(S.zoom * 1.6, 3)));
    }

    function showPin(pin, move = true) {
      const near = nearby(pin.lat, pin.lon);
      const title = `Near ${N(pin.name)}`;
      const open = () => opts.onOpen && opts.onOpen(areaOf(near, title, `${count(near.count, "photo")} on the map`));
      S.sel = { pin: pin.id, p: pin.p || vec(pin.lat, pin.lon) }; S.draft = null;
      const where = [pin.city && pin.city !== pin.name ? pin.city : null, country(pin.country)].filter(Boolean).join(", ");
      openCard("pin",
        el("p", { class: "globe-kicker" }, ICON.pin(), "You want to go here"),
        el("h3", {}, document.createTextNode(pin.name)),
        where ? el("p", { class: "sub" }, document.createTextNode(where)) : null,
        el("p", { class: "globe-coords" }, document.createTextNode(coords(pin.lat, pin.lon))),
        pin.note ? el("p", { class: "globe-notetext" }, document.createTextNode(pin.note)) : null,
        el("div", { class: "globe-near" },
          el("h4", {}, "Your photos from nearby"),
          near.count
            ? [el("p", { class: "sub" }, `${howMany(near)} within ${NEAR_KM} km`), strip(near, open)]
            : el("p", { class: "sub" }, "Nothing of yours from around here yet.")),
        el("div", { class: "globe-actions" },
          near.count ? el("button", { type: "button", class: "btn primary", onclick: open }, "Show them") : null,
          opts.canEdit ? el("button", { type: "button", class: "btn", onclick: () => pinForm({ pin }) }, "Edit") : null,
          opts.canEdit ? el("button", { type: "button", class: "btn danger", onclick: () => removePin(pin) }, "Remove") : null));
      if (move) fly(pin.lat, pin.lon, Math.max(S.zoom, 2.4));
    }

    function showFound(place) {
      S.sel = null; S.draft = null;
      openCard("found",
        el("h3", {}, document.createTextNode(place.name)),
        place.sub ? el("p", { class: "sub" }, N(place.sub)) : null,
        el("div", { class: "globe-actions" },
          opts.canEdit ? el("button", { type: "button", class: "btn primary", onclick: () => pinForm({ lat: place.lat, lon: place.lon, name: place.name }) }, "Pin this place") : null));
      fly(place.lat, place.lon, Math.max(S.zoom, place.level === "country" ? 2.2 : 5));
    }

    // -- pins: set, change, remove ----------------------------------------------------------------
    function setPinMode(on) {
      S.pinMode = !!on && !!opts.canEdit;
      pinBtn.setAttribute("aria-pressed", String(S.pinMode));
      box.classList.toggle("pinning", S.pinMode);
      hint.hidden = !S.pinMode;
      hint.textContent = S.pinMode ? T(matchMedia("(pointer: coarse)").matches ? "Tap the globe where you want to go." : "Click the globe where you want to go.") : "";
      if (S.pinMode) { S.touched = true; S.hover = null; if (S.card) closeCard(); }
      canvas.style.cursor = S.pinMode ? "crosshair" : "";
      invalidate();
    }

    function pinForm({ pin, lat, lon, name }) {
      const at = pin || { lat, lon };
      const uid = Math.random().toString(36).slice(2, 7);
      const nameIn = el("input", { type: "text", id: `globe-pin-name-${uid}`, maxlength: "80", autocomplete: "off", value: pin ? pin.name : name || "" });
      const noteIn = el("textarea", { id: `globe-pin-note-${uid}`, rows: "3", maxlength: "2000", placeholder: "What do you want to do there? When is a good time?" });
      noteIn.value = pin ? pin.note || "" : "";
      const where = el("p", { class: "sub" }, pin ? [pin.city, country(pin.country)].filter(Boolean).join(", ") : "");
      const error = el("p", { class: "globe-error", role: "alert" });
      const save = el("button", { type: "submit", class: "btn primary" }, "Save");
      S.sel = pin ? { pin: pin.id, p: pin.p } : null;
      S.draft = pin ? null : { lat: at.lat, lon: at.lon };
      hint.hidden = true;
      openCard("form",
        el("h3", {}, pin ? "Edit pin" : "New pin"), where,
        el("form", { class: "globe-form", onsubmit: async (e) => {
          e.preventDefault();
          save.disabled = true; error.textContent = "";
          try {
            const body = { name: nameIn.value.trim(), note: noteIn.value };
            const r = pin ? await opts.api.changePin(pin.id, body) : await opts.api.addPin({ lat: at.lat, lon: at.lon, ...body });
            setPins(r.pins);
            if (opts.onPins) opts.onPins(r.pins);
            setPinMode(false);
            showPin(S.pins.find((p) => p.id === r.pin.id) || r.pin, false);
          } catch (err) { error.textContent = T(err.message); save.disabled = false; }
        } },
          el("label", { for: nameIn.id }, "Name"), nameIn,
          el("label", { for: noteIn.id }, "Note"), noteIn, error,
          el("div", { class: "globe-actions" }, save,
            el("button", { type: "button", class: "btn", onclick: () => { setPinMode(false); if (pin) showPin(pin, false); else closeCard(); } }, "Cancel"))));
      if (!pin) {
        fly(at.lat, at.lon, Math.max(S.zoom, 1.6), 600);
        if (opts.api.near) opts.api.near(at.lat, at.lon).then((n) => {
          if (!where.isConnected) return;
          where.textContent = [n.city || n.area, country(n.country)].filter(Boolean).join(", ") || T("Open sea");
          if (!nameIn.value && (n.name || n.country)) { nameIn.value = n.name || country(n.country); if (document.activeElement === nameIn) nameIn.select(); }
        }).catch(() => {});
      }
      if (!matchMedia("(pointer: coarse)").matches) { nameIn.focus(); nameIn.select(); }
    }

    async function removePin(pin) {
      try {
        const r = await opts.api.removePin(pin.id);
        setPins(r.pins);
        if (opts.onPins) opts.onPins(r.pins);
        closeCard();
      } catch (err) { hint.hidden = false; hint.textContent = T(err.message); setTimeout(() => { if (!S.pinMode) hint.hidden = true; }, 4000); }
    }

    function setPins(pins) {
      S.pins = (pins || []).map((p) => ({ ...p, p: vec(p.lat, p.lon) }));
      invalidate();
    }

    // -- find a place by its name -------------------------------------------------------------------
    let findTimer = 0, findGen = 0;
    input.addEventListener("input", () => {
      clearTimeout(findTimer);
      const q = input.value.trim(), gen = ++findGen;
      if (q.length < 2) { results.hidden = true; return; }
      findTimer = setTimeout(async () => {
        let found = [];
        try { found = (await opts.api.find(q)).filter((p) => typeof p.lat === "number"); } catch { /* shown as none */ }
        if (gen !== findGen) return;
        results.replaceChildren(...(found.length ? found.map((p) => el("button", { type: "button", role: "option", onclick: () => { results.hidden = true; input.value = ""; input.blur(); showFound(p); } },
          el("strong", {}, document.createTextNode(p.name)), p.sub ? el("small", {}, N(p.sub)) : null)) : [el("p", { class: "sub" }, "No place of that name.")]));
        results.hidden = false;
      }, 180);
    });
    input.addEventListener("keydown", (e) => { if (e.key === "Escape") { results.hidden = true; input.blur(); } });
    input.addEventListener("blur", () => setTimeout(() => { if (!find.contains(document.activeElement)) results.hidden = true; }, 150));

    // -- start ---------------------------------------------------------------------------------------
    const ro = new ResizeObserver(invalidate);
    ro.observe(box);
    const themes = new MutationObserver(() => { S.colors = null; invalidate(); });
    themes.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    const shown = () => { if (!document.hidden) invalidate(); };
    document.addEventListener("visibilitychange", shown);
    if (opts.labels) loadLabels(opts.labels).then((l) => { S.labels = l; invalidate(); }, () => {});
    loadWorld(opts.world || "/ui/world.json").then((w) => { S.world = w; invalidate(); }, () => { note.textContent = T("The map outlines could not be loaded."); });
    invalidate();

    function destroy() {
      S.dead = true;
      if (terrain) { terrain.lost = true; terrain.free(); }
      cancelAnimationFrame(S.raf);
      ro.disconnect(); themes.disconnect();
      document.removeEventListener("visibilitychange", shown);
    }

    return {
      setData, setPins, destroy,
      flyTo: fly,
      startPin: () => setPinMode(true),
      showPin: (id) => { const pin = S.pins.find((p) => p.id === id); if (pin) { setPinMode(false); showPin(pin); } },
      view: () => ({ lat: S.lat, lon: S.lon, zoom: S.zoom }),
      setView: (v) => { S.lat = v.lat; S.lon = v.lon; S.zoom = v.zoom; S.anim = null; S.touched = true; S.placed = true; invalidate(); },
    };
  }

  return { create };
})();
