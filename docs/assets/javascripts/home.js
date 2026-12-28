// The ring of the home page: one tick per rule, grouped by agent. Scrolling moves it through the
// five steps of a review, then each tick lands on its bar in the agents mosaic.
(() => {
  const home = document.querySelector(".home");
  if (!home) return;

  for (const button of home.querySelectorAll("[data-copy]")) {
    const label = button.querySelector("span"), before = label.textContent;
    button.addEventListener("click", async () => {
      try { await navigator.clipboard.writeText(button.dataset.copy); } catch { return; }
      label.textContent = button.dataset.done;
      setTimeout(() => (label.textContent = before), 1600);
    });
  }

  const $ = (s) => home.querySelector(s);
  const story = $(".story"), stage = $(".stage"), canvas = $("canvas"), mosaic = $(".mosaic");
  const steps = [...home.querySelectorAll(".step")];
  const lines = [...home.querySelectorAll(".file [data-rule]")];
  const ctx = canvas.getContext("2d");
  const calm = matchMedia("(prefers-reduced-motion: reduce)");
  const TAU = Math.PI * 2, GAP = 0.055;
  const LENGTH = { critical: 1, high: 0.74, medium: 0.5, low: 0.32, info: 0.2 };
  // In the order of the arcs around the ring.
  const ORDER = ["security", "dependency", "code_quality", "performance", "type_safety", "metrics", "architecture", "api_contract", "data_privacy", "qa_synthesis"];
  const SKIPPED = "api_contract"; // left out by the plan of the example
  const SCORE = 66;

  const clamp = (v, a = 0, b = 1) => Math.min(b, Math.max(a, v));
  const smooth = (v) => ((v = clamp(v)), v * v * (3 - 2 * v));
  const mix = (a, b, t) => a + (b - a) * t;
  const rgb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
  const blend = (a, b, t) => a.map((v, i) => mix(v, b[i], t));
  const css = (c, alpha = 1) => `rgba(${c.map(Math.round)},${alpha})`;

  let W, H, X, Y, R, narrow, dark, ticks, arcs, floods;

  // One state per step of a tick: angle, inner radius, outer radius (of R), color, opacity.
  function states(id, own, fg, len, a, score, on) {
    const skipped = id === SKIPPED, first = id === "security";
    const found = { data_privacy: "#d0508f", qa_synthesis: "#8d86a3", architecture: "#6f86ff" }[id];
    return [
      { a, i: 1, o: 1.06 + len * 0.26, c: own, w: 1 },
      skipped ? { a, i: 1, o: 1.03, c: fg, w: 0.3 } : { a, i: 1, o: 1.06 + len * 0.26, c: own, w: 1 },
      first ? { a, i: 0.97, o: 1.1 + len * 0.42, c: rgb("#ffffff"), w: 1 } : { a, i: 1.06, o: 1.1, c: rgb("#2a0700"), w: 0.5 },
      { a, i: 1, o: 1.05 + len * 0.2, c: found ? rgb(found) : own, w: skipped ? 0.15 : 1 },
      { a: score, i: 1, o: on ? 1.24 : 1.07, c: rgb("#2d2100"), w: on ? 1 : 0.4 },
    ];
  }

  let born, shown = -1;
  function build() {
    const style = getComputedStyle(home);
    const color = (name) => rgb(style.getPropertyValue(name).trim());
    shown = -1;
    dark = document.body.dataset.mdColorScheme === "slate";
    const ink = rgb("#17131f"), light = rgb("#edecf4"), ground = dark ? ink : light, fg = dark ? light : ink;
    // Background and text of each step: plan and hero on the page color, then one flood per step.
    floods = [[ground, fg], [ground, fg], [rgb("#ff4b2b"), rgb("#2a0700")], [rgb("#17131f"), light], [rgb("#ffc928"), rgb("#2d2100")]];
    const tiles = ORDER.map((id) => [id, [...mosaic.querySelectorAll(`.${id} .bars a`)]]);
    const total = tiles.reduce((n, [, bars]) => n + bars.length, 0);
    const slot = (TAU - GAP * tiles.length) / total;
    let angle = -Math.PI / 2 - (slot * tiles[0][1].length) / 2, k = 0;
    ticks = []; arcs = [];
    for (const [id, bars] of tiles) {
      const own = color(`--${id}`), inside = color(`--${id}-in`), from = angle;
      for (const bar of bars) {
        const len = LENGTH[bar.className], score = -Math.PI / 2 + (k / total) * TAU;
        ticks.push({
          bar: bar.firstChild, id: bar.dataset.id, order: k / total, inside, slot,
          at: states(id, own, fg, len, angle + slot / 2, score, k / total < SCORE / 100),
        });
        angle += slot; k++;
      }
      arcs.push({ id, a: (from + angle) / 2, name: mosaic.querySelector(`.${id} h3`).textContent });
      angle += GAP;
    }
    size();
  }

  function size() {
    const dpr = Math.min(devicePixelRatio || 1, 2);
    W = innerWidth; H = stage.offsetHeight; narrow = W <= 900;
    canvas.style.height = `${H}px`;
    canvas.width = W * dpr; canvas.height = H * dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    R = narrow ? Math.min(W * 0.36, H * 0.155) : Math.min(H * 0.335, W * 0.2);
    X = narrow ? W / 2 : W * 0.72;
    Y = narrow ? H * 0.27 : H * 0.53;
    stage.style.setProperty("--x", `${X}px`);
    stage.style.setProperty("--y", `${Y}px`);
    stage.style.setProperty("--r", `${R}px`);
    stage.style.setProperty("--code", `${R * (narrow ? 0.06 : 0.048)}px`);
    const box = mosaic.getBoundingClientRect();
    for (const t of ticks) {
      const b = t.bar.getBoundingClientRect();
      t.to = { x: b.left + b.width / 2 - box.left, y: b.top - box.top, w: b.width, h: b.height };
    }
    draw();
  }

  // 0 to 4: where the reader is among the steps. Each step holds, then hands over quickly.
  function progress() {
    const eye = innerHeight * 0.55;
    // On a phone the text sits at the bottom of its step, under the ring.
    const centers = steps.map((s) => { const b = s.getBoundingClientRect(); return narrow ? b.bottom - H * 0.45 : b.top + b.height / 2; });
    let i = centers.findLastIndex((c) => c <= eye);
    if (i < 0) return 0;
    if (i >= centers.length - 1) return centers.length - 1;
    const f = (eye - centers[i]) / (centers[i + 1] - centers[i]);
    return i + smooth((f - 0.28) / 0.44);
  }

  function draw(now = performance.now()) {
    born ??= now;
    let s = progress();
    const box = mosaic.getBoundingClientRect(), top = stage.getBoundingClientRect().top;
    let fly = clamp((H * 0.98 - box.top) / (H * 0.8)), grow = clamp((now - born) / 1500);
    let turn = (((now - born) * 0.00005) % TAU) * (1 - clamp(s * 1.4));
    if (calm.matches) { s = Math.round(s); fly = fly > 0.4 ? 1 : 0; grow = 1; turn = 0; }

    // Smaller for the names around the ring, larger on a phone to read the code.
    const zoom = narrow ? 1 + 0.22 * clamp(1 - Math.abs(s - 3) * 2) : 1 - 0.2 * smooth(1.4 - Math.abs(s - 1) * 1.6);
    paint(s, zoom, top > -H + 40); // then the header lies on the stage
    ctx.clearRect(0, 0, W, H);
    home.classList.toggle("flying", fly < 1);
    if (fly >= 1) return;
    const cy = Y + top, r = R * zoom;
    for (const t of ticks) drawTick(t, s, fly, grow, turn, box, cy, r);
    ctx.setTransform(canvas.width / W, 0, 0, canvas.height / H, 0, 0);
    drawNames(clamp(1 - Math.abs(s - 1) * 2.2), cy, r);
    drawBeams(smooth((s - 2.55) / 0.45) * (1 - smooth((s - 3.15) / 0.35)), cy, r);
  }

  // The colors and sizes the page takes from the step.
  function paint(s, zoom, over) {
    const i = Math.min(3, Math.floor(s)), f = s - i;
    const back = blend(floods[i][0], floods[i + 1][0], f), text = blend(floods[i][1], floods[i + 1][1], smooth((f - 0.3) / 0.4));
    if (s !== shown) {
      shown = s;
      stage.style.setProperty("--flood", css(back));
      stage.style.setProperty("--flood-ink", css(text));
      stage.style.setProperty("--file", 1 - 0.75 * clamp(1 - Math.abs(s - 2) * 1.6) - smooth((s - 3.3) / 0.4));
      stage.style.setProperty("--final", smooth((s - 3.6) / 0.4));
    }
    stage.style.setProperty("--zoom", zoom);
    if (narrow) steps.forEach((step, n) => (step.style.opacity = clamp(1.6 - Math.abs(s - n) * 2.4)));
    const bar = document.documentElement.style;
    if (over) { bar.setProperty("--bar", css(back)); bar.setProperty("--bar-ink", css(text)); }
    else { bar.removeProperty("--bar"); bar.removeProperty("--bar-ink"); }
  }

  function drawTick(t, s, fly, grow, turn, box, cy, r) {
    const i = Math.min(3, Math.floor(s)), p = t.at[i], q = t.at[i + 1];
    const e = smooth((s - i) * 1.35 - t.order * 0.35); // the change runs around the ring
    const a = mix(p.a, q.a, e) + turn;
    const born1 = 1 - Math.pow(1 - clamp(grow * 2.2 - t.order * 1.2), 4);
    const r0 = mix(p.i, q.i, e) * r, r1 = mix(r0, mix(p.o, q.o, e) * r, born1);
    let c = blend(p.c, q.c, e), alpha = mix(p.w, q.w, e) * born1;
    const m = (r0 + r1) / 2;
    let x = X + Math.cos(a) * m, y = cy + Math.sin(a) * m;
    let len = r1 - r0, wide = Math.max(1.5, t.slot * r * 0.56), rot = a + Math.PI / 2;
    if (fly > 0) {
      const g = smooth(fly * 1.5 - t.order * 0.5), up = Math.round(rot / Math.PI) * Math.PI;
      x = mix(x, box.left + t.to.x, g);
      y = mix(y, box.top + t.to.y + t.to.h / 2, g) - Math.sin(g * Math.PI) * H * 0.06;
      len = mix(len, t.to.h, g); wide = mix(wide, t.to.w, g); rot = mix(rot, up, g);
      c = blend(c, t.inside, g); alpha = mix(alpha, 1, g);
    }
    if (y < -200 || y > H + 200 || alpha <= 0) return;
    ctx.setTransform(canvas.width / W, 0, 0, canvas.height / H, 0, 0);
    ctx.translate(x, y); ctx.rotate(rot);
    ctx.fillStyle = css(c, alpha);
    ctx.fillRect(-wide / 2, -len / 2, wide, len);
  }

  // The plan names the agents it chose.
  function drawNames(alpha, cy, r) {
    if (alpha <= 0 || narrow) return;
    ctx.font = `650 ${Math.max(13, R * 0.05)}px Archivo`;
    ctx.textBaseline = "middle";
    for (const arc of arcs) {
      const cos = Math.cos(arc.a), off = arc.id === SKIPPED, wide = ctx.measureText(arc.name).width;
      // The part of the name on the left of its point.
      const [align, before] = cos > 0.25 ? ["left", 0] : cos < -0.25 ? ["right", wide] : ["center", wide / 2];
      ctx.fillStyle = css(floods[1][1], alpha * (off ? 0.5 : 1));
      ctx.textAlign = align;
      const x = Math.min(X + cos * r * 1.42, W - 24 - (before ? 0 : wide)), y = cy + Math.sin(arc.a) * r * 1.42;
      ctx.fillText(arc.name, x, y);
      if (off) ctx.fillRect(x - before, y, wide, 1.5);
    }
  }

  // The checks point at the lines.
  function drawBeams(hit, cy, r) {
    lines.forEach((line, n) => {
      const h = smooth(hit * 2.2 - n * 0.3);
      line.style.setProperty("--hit", h);
      line.classList.toggle("on", h > 0.5);
      if (h <= 0) return;
      const t = ticks.find((k) => k.id === line.dataset.rule), a = t.at[3].a, b = line.getBoundingClientRect();
      const x0 = X + Math.cos(a) * r * 0.98, y0 = cy + Math.sin(a) * r * 0.98;
      const x1 = b.right, y1 = b.top + b.height / 2, reach = 2 * Math.hypot(r, r);
      ctx.strokeStyle = line.dataset.rule === "SEC-006" ? "#ffc928" : "#ff4b2b";
      ctx.lineWidth = 2; ctx.setLineDash([reach * h, reach]); ctx.beginPath(); ctx.moveTo(x0, y0);
      ctx.bezierCurveTo(mix(x0, X, 0.6), mix(y0, y1, 0.5), Math.max(x1, X) + r * 0.45, y1, x1 + 3, y1); ctx.stroke(); ctx.setLineDash([]);
    });
  }

  const pitch = (tile, text) => (tile.querySelector("[data-pitch]").textContent = text);
  for (const tile of mosaic.children) {
    const before = tile.querySelector("[data-pitch]").textContent;
    for (const bar of tile.querySelectorAll(".bars a")) {
      const text = bar.title;
      bar.removeAttribute("title"); // shown in the tile instead
      bar.addEventListener("pointerenter", () => pitch(tile, text));
    }
    tile.querySelector(".bars").addEventListener("pointerleave", () => pitch(tile, before));
  }

  build();
  let asked = 0;
  const frame = (now) => {
    asked = 0; draw(now);
    // Only the first screen moves by itself; the rest follows the scroll.
    if (!calm.matches && scrollY < innerHeight && !document.hidden) ask();
  };
  const ask = () => { asked ||= requestAnimationFrame(frame); };
  addEventListener("scroll", ask, { passive: true });
  document.addEventListener("visibilitychange", ask);
  let last = innerWidth;
  // A phone's address bar changes the height on scroll: only a new width redraws the layout.
  addEventListener("resize", () => { if (innerWidth !== last || !narrow) { last = innerWidth; size(); ask(); } });
  document.fonts.ready.then(() => { size(); ask(); });
  new MutationObserver(build).observe(document.body, { attributes: true, attributeFilter: ["data-md-color-scheme"] });
  ask();
})();
