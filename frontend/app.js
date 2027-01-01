/* AI Trading Analyst - front end
   Chart: TradingView Lightweight Charts (local build)
   Drawings: canvas overlay mapped through the chart's own time/price scales,
   so every rectangle and level comes from the engine JSON, not from guesses. */

const TFS = [
  ["1m", "١د"], ["5m", "٥د"], ["15m", "١٥د"], ["30m", "٣٠د"],
  ["1h", "ساعة"], ["4h", "٤س"], ["1d", "يومي"], ["1wk", "أسبوعي"],
];

const MODULES = [
  ["structure", "الهيكل", "#2ecc71"],
  ["orderblocks", "بلوكات", "#1f9d55"],
  ["fvg", "فجوات", "#2e86de"],
  ["liquidity", "سيولة", "#e74c3c"],
  ["ranges", "بريميوم", "#f39c12"],
  ["sessions", "جلسات", "#af7ac5"],
  ["sr", "دعم/مقاومة", "#e67e22"],
  ["indicators", "متوسطات", "#7f8c8d"],
  ["plan", "الخطة", "#4f8cff"],
  ["volume", "بروفايل الحجم", "#95a5a6"],
];

const state = {
  symbol: "XAUUSD",
  tf: "15m",
  instruments: [],
  analysis: null,
  hiddenModules: new Set(),
  hiddenDrawings: new Set(),
  voiceOn: true,
  convo: false,     // a spoken conversation is in progress: it listens again after it answers
  busy: false,
  lastAnalysisAt: 0,
};

let chart, candleSeries, volumeSeries, overlay, ctx, dpr = 1, redrawQueued = false;

/* ------------------------------------------------------- chart colours
   Ready themes plus his own picks for candles, background and grid. Saved on
   the device, so it survives a reload. */
const THEMES = {
  gold:  { name: "gold",  label: "ذهبي",  bg: "#0f1013", grid: "#1b1714", up: "#f3c98c", upWick: "#f8dfb6", down: "#8a5636", text: "#efe6d6" },
  dark:  { name: "dark",  label: "داكن",  bg: "#080b11", grid: "#151d2a", up: "#22ab74", down: "#e8564f", text: "#dfe7f3" },
  light: { name: "light", label: "فاتح",  bg: "#f7f9fd", grid: "#e3e9f3", up: "#0e9f6e", down: "#e02424", text: "#16203a" },
  navy:  { name: "navy",  label: "كحلي",  bg: "#0b1526", grid: "#17263f", up: "#38d39f", down: "#ff6b6b", text: "#e6eefc" },
  mono:  { name: "mono",  label: "رمادي", bg: "#101317", grid: "#1d2228", up: "#cfd8e0", down: "#7c8894", text: "#e9eef3" },
};
let theme = (() => {
  try {
    const saved = JSON.parse(localStorage.getItem("chartTheme") || "null");
    if (saved && saved.bg) return saved;
  } catch (e) {}
  return Object.assign({}, THEMES.gold);
})();

function applyTheme() {
  if (!chart) return;
  chart.applyOptions({
    layout: { background: { type: "solid", color: theme.bg }, textColor: theme.text },
    grid: { vertLines: { color: theme.grid }, horzLines: { color: theme.grid } },
    rightPriceScale: { borderColor: theme.grid },
    timeScale: { borderColor: theme.grid },
  });
  candleSeries.applyOptions({
    upColor: theme.up, downColor: theme.down,
    wickUpColor: theme.upWick || theme.up, wickDownColor: theme.down, borderVisible: false,
  });
  document.documentElement.style.setProperty("--chart-bg", theme.bg);
  document.body.classList.toggle("theme-light", theme.name === "light");
  scheduleRedraw();
}

function saveTheme() { try { localStorage.setItem("chartTheme", JSON.stringify(theme)); } catch (e) {} }

function buildThemePanel() {
  const presets = $("themePresets");
  const colors = $("themeColors");
  if (!presets || !colors) return;
  presets.innerHTML = "";
  Object.values(THEMES).forEach((t) => {
    const b = document.createElement("button");
    b.className = "theme-preset" + (theme.name === t.name ? " on" : "");
    b.innerHTML = '<span class="theme-swatch" style="background:' + t.bg + '"></span>' + t.label;
    b.onclick = () => { theme = Object.assign({}, t); saveTheme(); buildThemePanel(); applyTheme(); };
    presets.appendChild(b);
  });
  const rows = [["up", "شمعة صاعدة"], ["down", "شمعة هابطة"], ["bg", "الخلفية"], ["grid", "الشبكة"]];
  colors.innerHTML = "";
  rows.forEach(([key, label]) => {
    const row = document.createElement("label");
    row.className = "theme-row";
    row.textContent = label;
    const inp = document.createElement("input");
    inp.type = "color";
    inp.value = theme[key];
    inp.oninput = () => { theme[key] = inp.value; theme.name = "custom"; saveTheme(); applyTheme(); };
    row.appendChild(inp);
    colors.appendChild(row);
  });
}

/* ------------------------------------------------------- staged reveal
   He asked to watch the analysis being drawn, the way a human analyst draws
   on TradingView: one element at a time, a pen moving to it, one short Arabic
   line naming it. Nothing here changes what the engine decided; it only
   controls how much of it is on screen at a given moment. */
let reveal = null;
// his reference draws fast: the marks land in the first seconds and the chart
// that stays on screen is the finished one
const REVEAL_STEP_MS = 120;
const REVEAL_MAX_STEPS = 22;
const REVEAL_ORDER = { orderblocks: 1, fvg: 2, structure: 3, liquidity: 4, ranges: 5, sessions: 6, sr: 7, plan: 8 };
let tip = null;
let hitTags = [];   // tag boxes with the real price behind them, for tap-to-copy
let toastTimer = null;

function revealStateOf(d) {
  if (!reveal) return { vis: true, p: 1 };
  const idx = reveal.indexById.get(d.id);
  // a mark outside the step list is not part of the hand's path, but it is
  // still part of the chart: hiding it left frames with lines and no block
  if (idx == null) return { vis: true, p: 1 };
  if (idx < reveal.i) return { vis: true, p: 1 };
  if (idx > reveal.i) return { vis: false, p: 0 };
  return { vis: true, p: reveal.p };
}

function revealLine(d) {
  const f = (v) => (v == null ? "—" : Number(v).toFixed(state.analysis ? state.analysis.digits : 2));
  const range = d.price_from != null && d.price_to != null && d.price_from !== d.price_to
    ? ` بين ${f(Math.min(d.price_from, d.price_to))} و ${f(Math.max(d.price_from, d.price_to))}`
    : d.price_from != null ? ` عند ${f(d.price_from)}` : "";
  const short = {
    ob: "بلوك أوامر", mitigation: "بلوك تعويضي", breaker: "بريكـر", po: "منطقة اهتمام PO",
    fvg: "فجوة سعرية", ifvg: "فجوة معكوسة", bsl: "سيولة شرائية فوق", ssl: "سيولة بيعية تحت",
    sweep: "كنس سيولة", ote: "منطقة الدخول المثالية OTE", equilibrium: "التوازن ٥٠٪",
    bos: "كسر هيكل BOS", choch: "تغير طابع CHoCH", entry: "منطقة الدخول", stop: "الوقف",
    tp1: "الهدف الأول", tp2: "الهدف الثاني", support: "دعم", resistance: "مقاومة",
  }[d.subtype] || d.name_ar || "";
  return `${short}${range}`;
}

function clearDrawLog() {
  setCaption("");
  const log = $("drawLog");
  if (!log) return;
  log.innerHTML = "";
  log.hidden = true;
}

function setCaption(text) {
  // he asked for a chart with no words on it: the caption is off for good
  return;
  const cap = $("drawCaption");
  if (!cap) return;
  if (!text) { cap.hidden = true; cap.textContent = ""; return; }
  cap.textContent = text;
  cap.hidden = false;
}

function logDrawLine(text, isStart) {
  setCaption(text);
  if (state.voiceOn && !isStart) speakLine(text);
  const log = $("drawLog");
  if (!log || !text) return;
  log.hidden = false;
  const row = document.createElement("div");
  row.className = "draw-line" + (isStart ? " start" : "");
  const dot = document.createElement("span");
  dot.className = "dot";
  const body = document.createElement("span");
  body.textContent = text;
  row.appendChild(dot);
  row.appendChild(body);
  log.appendChild(row);
  log.scrollTop = log.scrollHeight;
}

// the value area of a volume profile is not on his chart, and the zones that
// stay are the three price is closest to: the ones it would react from
const VP_SUBTYPES = new Set(["vah", "poc", "val"]);
function zoneMid(d) {
  return d.price_from != null && d.price_to != null ? (d.price_from + d.price_to) / 2 : (d.price_from || 0);
}
// what is on the screen comes first: a zone the price never reaches inside the
// visible window is a name with no picture, however close it is on paper
function visibleEnvelope(candles) {
  const tail = (candles || []).slice(-80);
  if (!tail.length) return null;
  let lo = Infinity, hi = -Infinity;
  tail.forEach((c) => { if (c.l < lo) lo = c.l; if (c.h > hi) hi = c.h; });
  return { lo, hi };
}
function importantZoneIds(items, price, env) {
  const onScreen = (d) => {
    if (!env) return true;
    const lo = d.price_from != null ? Math.min(d.price_from, d.price_to ?? d.price_from) : null;
    const hi = d.price_from != null ? Math.max(d.price_from, d.price_to ?? d.price_from) : null;
    return lo != null && hi >= env.lo && lo <= env.hi;
  };
  const pool = items.filter((d) => d.kind === "zone" && !VP_SUBTYPES.has(d.subtype));
  // never leave a frame bare: with nothing inside the window, the nearest block
  // still goes on the chart
  const anyOnScreen = env ? pool.some(onScreen) : pool.length > 0;
  return new Set(pool
    .sort((x, y) => {
      if (!anyOnScreen) return Math.abs(zoneMid(x) - price) - Math.abs(zoneMid(y) - price);
      const ox = onScreen(x) ? 0 : 1, oy = onScreen(y) ? 0 : 1;
      // a block reads as a block; a gap is a sliver of a few points and reads
      // as a line, so the blocks get the first slots
      const bx = x.module === "orderblocks" ? 0 : 1, by = y.module === "orderblocks" ? 0 : 1;
      if (bx !== by) return bx - by;
      if (ox !== oy) return ox - oy;
      return Math.abs(zoneMid(x) - price) - Math.abs(zoneMid(y) - price);
    })
    .slice(0, 3).map((d) => d.id));
}

function revealItems(a) {
  const price = a.price;
  const keepZones = importantZoneIds(a.drawings, price, visibleEnvelope(a.candles));
  const items = a.drawings.filter((d) =>
    ["zone", "level", "label"].includes(d.kind) && !d.minor && !VP_SUBTYPES.has(d.subtype) &&
    (d.kind !== "zone" || keepZones.has(d.id)) &&
    !state.hiddenModules.has(d.module) && !state.hiddenDrawings.has(d.id));
  const mid = (d) => (d.price_from != null && d.price_to != null ? (d.price_from + d.price_to) / 2 : d.price_from);
  items.sort((x, y) => {
    const px = REVEAL_ORDER[x.module] || 9;
    const py = REVEAL_ORDER[y.module] || 9;
    if (px !== py) return px - py;
    return Math.abs(mid(x) - price) - Math.abs(mid(y) - price);
  });
  const cap = state.voiceOn ? 10 : REVEAL_MAX_STEPS;
  const out = items.slice(0, cap);
  // the reveal decides what ever becomes visible, so a zone that is not in it
  // is a zone the chart never shows: the nearest block always takes a slot
  if (!out.some((d) => d.kind === "zone")) {
    const zone = items.find((d) => d.kind === "zone");
    if (zone) {
      if (out.length >= cap && out.length > 1) out[out.length - 1] = zone;
      else out.push(zone);
    }
  }
  return out;
}

/* clean mode: the chart is the whole product while the analyst works */
function enterClean() {
  document.body.classList.add("clean");
  if (isPhone()) document.body.classList.add("chartfull");
  closeSheet();
  const h = $("cleanHandle");
  if (h) h.hidden = false;
  const t = $("talkBtn");
  if (t) t.hidden = true;
  setTimeout(() => { if (window.__resizeChart) window.__resizeChart(); }, 60);
  setTimeout(() => { if (window.__resizeChart) window.__resizeChart(); }, 320);
}

function exitClean() {
  document.body.classList.remove("clean");
  const h = $("cleanHandle");
  if (h) h.hidden = true;
  const t = $("talkBtn");
  if (t) t.hidden = true;
  setTimeout(() => { if (window.__resizeChart) window.__resizeChart(); }, 60);
}

function inClean() { return document.body.classList.contains("clean"); }

function startReveal(a, onDone) {
  if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) return false;
  const items = revealItems(a);
  if (!items.length) return false;
  const indexById = new Map();
  items.forEach((d, i) => indexById.set(d.id, i));
  reveal = { items, indexById, i: 0, p: 0, lastTs: null, onDone };
  tip = null;
  enterClean();
  clearDrawLog();
  logDrawLine("ماشي، هبدأ أحلل وأرسم قدامك…", true);
  logDrawLine(revealLine(items[0]));
  requestAnimationFrame(revealTick);
  return true;
}

function revealTick(ts) {
  if (!reveal) return;
  // the pen waits for the voice: a line is spoken, then the next element starts
  // drawing. Capped, so a stuck voice can never freeze the chart.
  if (state.voiceOn && isSpeaking()) {
    if (reveal.holdFrom == null) reveal.holdFrom = ts;
    if (ts - reveal.holdFrom < 4500) {
      reveal.lastTs = ts;
      requestAnimationFrame(revealTick);
      return;
    }
  }
  reveal.holdFrom = null;
  if (reveal.lastTs == null) reveal.lastTs = ts;
  const dt = Math.min(120, ts - reveal.lastTs);
  reveal.lastTs = ts;
  reveal.p += dt / REVEAL_STEP_MS;
  if (reveal.p >= 1) {
    reveal.i += 1;
    reveal.p = 0;
    if (reveal.i >= reveal.items.length) { finishReveal(); return; }
    logDrawLine(revealLine(reveal.items[reveal.i]));
  }
  scheduleRedraw();
  requestAnimationFrame(revealTick);
}

function finishReveal() {
  if (!reveal) return;
  const done = reveal.onDone;
  reveal = null;
  tip = null;
  setCaption("");
  scheduleRedraw();
  if (done) done();
}
let priceLines = [];

const $ = (id) => document.getElementById(id);

/* ------------------------------------------------------------------ boot */
async function boot() {
  const buildMeta = document.querySelector('meta[name=build]');
  const build = buildMeta ? buildMeta.content : "dev";
  if ($("buildTag")) $("buildTag").textContent = "نسخة " + build;
  buildTfRow();
  buildLayerChips();
  buildSuggestions();
  bindEvents();
  initChart();
  buildThemePanel();
  applyTheme();
  // on a phone the chart is the screen; the analyst is one tap away
  if (isPhone()) { document.body.classList.add("chartfull"); closeSheet(); }
  initUserDrawings();
  registerServiceWorker();
  startAutoRefresh();
  try {
    const res = await fetch("/api/instruments");
    const data = await res.json();
    state.instruments = data.instruments || [];
  } catch (e) {
    state.instruments = [{ symbol: "XAUUSD", name_ar: "الذهب", name_en: "Gold", kind: "metal" }];
  }
  renderSymbolMenu("");
  addMessage("bot", "أهلاً. أنا محلل الشارت بتاعك. الشارت شغال على بيانات سوق حقيقية، ولو المصدر وقع هقولك.\nاسألني: «حلل الذهب»، «قارن الفريمات»، «اعرض الفجوات»، «امسح الرسومات».\n"
    + (window.SpeechRecognition || window.webkitSpeechRecognition
        ? "دوس على المايك واتكلم عادي: أول ما تخلص كلامك هحلل وأرسم وأرد عليك بالصوت، وبعدها هرجع أسمعك لوحدي."
        : "المتصفح ده مش بيدعم الكلام، فاكتب طلبك عادي وكل حاجة تانية شغالة."));
  loadAnalysis();
}

/* ------------------------------------------------------------------ chart */
function initChart() {
  const host = $("chartHost");
  chart = LightweightCharts.createChart($("chart"), {
    layout: {
      background: { type: "solid", color: "transparent" },
      textColor: "#8b96a9",
      attributionLogo: false,   // his chart has no watermark in the corner
      fontFamily: "Cairo, Tajawal, Segoe UI, system-ui, sans-serif",
      fontSize: 11,
    },
    grid: {
      vertLines: { color: "rgba(30, 38, 53, .55)" },
      horzLines: { color: "rgba(30, 38, 53, .55)" },
    },
    rightPriceScale: { borderColor: "rgba(30,38,53,.9)", scaleMargins: { top: 0.08, bottom: 0.22 } },
    timeScale: { borderColor: "rgba(30,38,53,.9)", timeVisible: true, secondsVisible: false, rightOffset: 6 },
    crosshair: {
      mode: LightweightCharts.CrosshairMode.Normal,
      vertLine: { color: "rgba(120,150,200,.45)", width: 1, style: 2, labelBackgroundColor: "#1c2637" },
      horzLine: { color: "rgba(120,150,200,.45)", width: 1, style: 2, labelBackgroundColor: "#1c2637" },
    },
    handleScroll: { mouseWheel: true, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: false },
    handleScale: { axisPressedMouseMove: { time: true, price: true }, mouseWheel: true, pinch: true },
    autoSize: false,
  });

  candleSeries = chart.addCandlestickSeries({
    upColor: "#f3c98c", downColor: "#8a5636",
    borderUpColor: "#f3c98c", borderDownColor: "#8a5636",
    wickUpColor: "#f8dfb6", wickDownColor: "#8a5636",
    priceLineVisible: true, priceLineColor: "rgba(239,230,214,.35)", lastValueVisible: true,
  });

  // his reference carries no volume on it: candles and structure only
  volumeSeries = null;

  overlay = $("overlay");
  ctx = overlay.getContext("2d");

  const copyHost = $("chartHost");
  if (copyHost) copyHost.addEventListener("click", copyPriceAt);

  const resize = () => {
    const rect = host.getBoundingClientRect();
    if (rect.width < 2 || rect.height < 2) return;
    dpr = window.devicePixelRatio || 1;
    overlay.width = Math.max(1, Math.floor(rect.width * dpr));
    overlay.height = Math.max(1, Math.floor(rect.height * dpr));
    overlay.style.width = rect.width + "px";
    overlay.style.height = rect.height + "px";
    chart.applyOptions({ width: Math.floor(rect.width), height: Math.floor(rect.height) });
    scheduleRedraw();
  };
  window.__resizeChart = resize;
  new ResizeObserver(resize).observe(host);
  resize();
  setTimeout(resize, 120);
  setTimeout(resize, 600);
  window.addEventListener("load", resize);

  chart.timeScale().subscribeVisibleLogicalRangeChange(scheduleRedraw);
  chart.subscribeCrosshairMove(onCrosshair);
  window.addEventListener("resize", resize);
}

function scheduleRedraw() {
  if (redrawQueued) return;
  redrawQueued = true;
  requestAnimationFrame(() => { redrawQueued = false; drawOverlay(); });
}

function onCrosshair(param) {
  const legend = $("chartLegend");
  if (!state.analysis) return;
  if (!param || !param.time || !param.seriesData || !param.seriesData.get(candleSeries)) {
    legend.innerHTML = legendHtml(state.analysis.candles[state.analysis.candles.length - 1]);
    return;
  }
  const bar = param.seriesData.get(candleSeries);
  legend.innerHTML = legendHtml({
    o: bar.open, h: bar.high, l: bar.low, c: bar.close, t: param.time,
  });
}

function legendHtml(c) {
  if (!c) return "";
  const d = state.analysis ? state.analysis.digits : 2;
  const up = c.c >= c.o;
  const col = up ? theme.up : theme.down;
  const f = (v) => Number(v).toFixed(d);
  return `<span>O <b style="color:${col}">${f(c.o)}</b></span>
          <span>H <b style="color:${col}">${f(c.h)}</b></span>
          <span>L <b style="color:${col}">${f(c.l)}</b></span>
          <span>C <b style="color:${col}">${f(c.c)}</b></span>`;
}

/* --------------------------------------------------------------- drawings */
function drawOverlay() {
  if (!ctx || !state.analysis) return;
  const w = overlay.width / dpr;
  const h = overlay.height / dpr;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);

  const a = state.analysis;
  const timeScale = chart.timeScale();
  const lastT = a.candles.length ? a.candles[a.candles.length - 1].t : null;

  let axisW = 62;
  try { axisW = chart.priceScale("right").width() || 62; } catch (e) { axisW = 62; }
  const rightEdge = Math.max(40, w - axisW - 2);

  const xOf = (t) => {
    if (t == null) return null;
    const x = timeScale.timeToCoordinate(t);
    return x == null ? null : x;
  };
  const yOf = (p) => candleSeries.priceToCoordinate(p);

  const lastX = xOf(lastT);
  const extendTo = Math.min(rightEdge, (lastX == null ? rightEdge : lastX) + 70);
  // A mark with no end time used to run to the viewport edge, so it stretched
  // when the chart was zoomed or scrolled. Anchor it to a fixed number of bars
  // instead: bars x barSpacing is the same distance at every zoom level.
  let barPx = 8;
  try { barPx = timeScale.options().barSpacing || 8; } catch (e) { barPx = 8; }
  const anchoredEnd = (x1, bars) => Math.min(rightEdge, x1 + Math.max(24, bars * barPx));
  // a live mark ends just past the last candle; a dead one ends on the candle
  // that killed it. Nothing runs to the viewport edge any more.
  const liveEnd = Math.min(rightEdge, (lastX == null ? rightEdge : lastX) + 40);
  const zoneEnd = (d, x1) => {
    const t = d.invalidated_at || d.filled_at || d.t_to;
    const x = t ? xOf(t) : null;
    if (x != null) return Math.max(x1 + 4, Math.min(x, liveEnd));
    return Math.min(liveEnd, anchoredEnd(x1, 40));
  };

  // label collision boxes, so the right side of the chart stays readable
  const boxes = [];
  hitTags = [];
  // the reference keeps its few labels spread across structure, never stacked at
  // the current price. Two labels may sit in the price neighbourhood; the rest
  // belong in the panel.
  const priceY = yOf(a.price);
  const bandTop = priceY == null ? null : priceY - h * 0.10;
  const bandBottom = priceY == null ? null : priceY + h * 0.10;
  let nearPriceLabels = 0;
  const nearPrice = (y) => bandTop != null && y >= bandTop && y <= bandBottom;
  const free = (x, y, tw, th) => {
    for (const b of boxes) {
      if (x < b.x + b.w + 2 && x + tw + 2 > b.x && y < b.y + b.h + 1 && y + th + 1 > b.y) return false;
    }
    boxes.push({ x, y, w: tw, h: th });
    return true;
  };

  const DEAD = ["invalidated", "filled", "inverted"];
  const visible = a.drawings.filter((d) => !state.hiddenModules.has(d.module) && !state.hiddenDrawings.has(d.id));
  // live zones first; a few of the newest dead ones stay on the chart, faded,
  // so a fresh symbol is never an empty screen
  const live = visible.filter((d) => !DEAD.includes(d.status));
  const dead = visible.filter((d) => DEAD.includes(d.status)).slice(0, 7);
  // his reference is candles, one block and a few levels: no swing line
  const shown = live.concat(dead).filter((d) => d.kind !== "zigzag" && !VP_SUBTYPES.has(d.subtype));
  const keepZones = importantZoneIds(shown, a.price, visibleEnvelope(a.candles));
  const zones = shown.filter((d) => d.kind === "zone" && keepZones.has(d.id)).sort((x, y) => moduleRank(x) - moduleRank(y));
  const allLines = shown.filter((d) => d.kind === "level" || d.kind === "trendline");
  // four to six horizontal levels near price plus the trade's own lines
  const planLines = allLines.filter((d) => d.module === "plan");
  const isBreak = (d) => d.subtype === "bos" || d.subtype === "choch";
  const near = (d) => Math.abs((d.price_from || 0) - a.price);
  // the breaks come first: they are the thing he reads the chart for, and a cap
  // that fills up with levels was dropping every BOS label
  // every break on the frame is drawn, not the three nearest the price: the
  // reference chart is covered in them and that is what he reads
  const refBreaks = allLines.filter((d) => d.module !== "plan" && isBreak(d)).sort((x, y) => (x.t_from || 0) - (y.t_from || 0));
  const refLevels = allLines.filter((d) => d.module !== "plan" && !isBreak(d)).sort((x, y) => near(x) - near(y)).slice(0, 2);
  const refLines = refBreaks.concat(refLevels);
  const lines = planLines.concat(refLines).sort((x, y) => moduleRank(x) - moduleRank(y));
  const labels = shown.filter((d) => d.kind === "label" && d.subtype !== "sweep" && !d.minor).slice(-3)
    .concat(shown.filter((d) => d.kind === "label" && d.subtype === "sweep").slice(-2));
  // the waves inside the swings come last: a quiet grey name that yields to
  // every confirmed break and every price on the chart
  const minorLabels = shown.filter((d) => d.kind === "label" && d.minor);

  shown.filter((d) => d.kind === "zigzag").forEach((d) => {
    const rs = revealStateOf(d);
    if (!rs.vis) return;
    const pts = d.points || [];
    if (pts.length < 2) return;
    const coords = pts.map((p) => ({ x: xOf(p.t), y: yOf(p.price), label: p.label }))
      .filter((p) => p.x != null && p.y != null);
    if (coords.length < 2) return;
    const stroke = markupColor(d);
    // one connected path through every swing, the way a hand draws structure:
    // a dot on each pivot, a line from each pivot to the next
    ctx.strokeStyle = rgba(stroke, 0.75);
    ctx.lineWidth = 1.1;
    ctx.beginPath();
    coords.forEach((p, i) => (i ? ctx.lineTo(p.x, p.y) : ctx.moveTo(p.x, p.y)));
    ctx.stroke();
    ctx.fillStyle = rgba(stroke, 0.9);
    coords.forEach((p) => {
      ctx.beginPath();
      ctx.arc(p.x, p.y, 1.9, 0, Math.PI * 2);
      ctx.fill();
    });
    // the last leg carries on to the right edge, the way the reference's
    // diagonals run across the chart instead of stopping at the last swing
    const last = coords[coords.length - 1];
    const prev = coords[coords.length - 2];
    if (last.x < rightEdge - 6 && last.x !== prev.x) {
      const slope = (last.y - prev.y) / (last.x - prev.x);
      ctx.setLineDash([2, 4]);
      ctx.strokeStyle = rgba(stroke, 0.22);
      ctx.beginPath();
      ctx.moveTo(last.x, last.y);
      ctx.lineTo(rightEdge, last.y + slope * (rightEdge - last.x));
      ctx.stroke();
      ctx.setLineDash([]);
    }
    // labels only when there is room: zoomed out they collapse to nothing
    const roomy = coords.length > 1 && (coords[coords.length - 1].x - coords[0].x) / coords.length > 16;
    if (!roomy) return;
    ctx.font = "600 9px Cairo, system-ui, sans-serif";
    ctx.fillStyle = rgba(stroke, 0.85);
    ctx.textAlign = "center";
    coords.forEach((p, i) => {
      const lbl = p.label || "";
      if (!lbl || lbl.length > 2) return;
      // a swing outside the window leaves a half letter at the edge: skip it
      if (p.x < 10 || p.x > rightEdge - 10) return;
      const up = i % 2 === 0;
      ctx.fillText(lbl, Math.max(8, Math.min(p.x, rightEdge - 8)), p.y + (up ? -6 : 11));
    });
  });

  zones.forEach((d) => {
    const rs = revealStateOf(d);
    if (!rs.vis) return;
    const y1 = yOf(d.price_to);
    const y2 = yOf(d.price_from);
    if (y1 == null || y2 == null) return;
    let x1 = xOf(d.t_from);
    if (x1 == null) x1 = 0;
    let x2 = zoneEnd(d, x1);
    if (x2 <= x1) x2 = Math.min(liveEnd, x1 + 24);
    if (x1 > rightEdge) return;
    x1 = Math.max(0, x1);
    if (rs.p < 1) {
      x2 = x1 + Math.max(5, (x2 - x1) * rs.p);
      tip = { x: x2, y: Math.min(y1, y2), c: d.color };
    }
    const top = Math.min(y1, y2);
    const height = Math.max(2, Math.abs(y2 - y1));
    const isDead = DEAD.includes(d.status);
    const faded = isDead || d.status === "mitigated" || d.status === "partial";
    const soft = d.module === "sessions" ? 0.5 : 1;
    const stroke = markupColor(d);
    // the trade zone is the one block that gets a little colour, the way his
    // reference highlights the zone that matters: a soft amber wash, still thin
    const isEntryZone = d.module === "plan" && (d.subtype === "entry" || d.subtype === "ote");
    // a block has to read as a block: the reference shades its zones clearly,
    // and a 4% wash on a dark chart is nothing at all
    ctx.fillStyle = isEntryZone ? rgba("#c6ab7d", 0.16) : rgba(stroke, (faded ? 0.06 : 0.11) * soft);
    ctx.strokeStyle = isEntryZone ? rgba("#c6ab7d", 0.6) : rgba(stroke, (faded ? 0.26 : 0.5) * soft);
    ctx.lineWidth = 1;
    ctx.setLineDash(["active", "confirmed"].includes(d.status) ? [] : [4, 3]);
    roundRect(ctx, x1, top, Math.max(3, x2 - x1), height, 3);
    ctx.fill();
    ctx.stroke();
    ctx.setLineDash([]);
    const tag = (() => {
      // his question was «فين المقاومة دي؟»: every mark carries its price on the
      // chart, not only in the panel
      // the reference names its zones by side, whatever kind of block it is
      const base = d.module === "orderblocks"
        ? (d.direction === "bear" ? "Strong High" : "Weak Low")
        : shortName(d);
      if (!base) return "";
      const lo = Math.min(d.price_from ?? 0, d.price_to ?? d.price_from ?? 0);
      const hi = Math.max(d.price_from ?? 0, d.price_to ?? d.price_from ?? 0);
      const edge = d.direction === "bear" ? hi : lo;
      return base + " " + Number(edge).toFixed(a.digits);
    })();
    const zy = top + height / 2;
    // the reference writes its zone name at the zone's right edge, level with
    // the middle of the block, and every block carries one
    if (tag && height >= 9) {
      ctx.font = "600 9px Cairo, system-ui, sans-serif";
      const tw = ctx.measureText(tag).width + 6;
      const ty = Math.min(Math.max(zy - 6, 0), h - 12);
      const tx = Math.max(x1 + 2, x2 - tw - 2);
      if (free(tx, ty, tw, 12)) {
        ctx.fillStyle = rgba(stroke, 0.85);
        ctx.textAlign = "left";
        ctx.fillText(tag, tx + 3, ty + 9);
        hitTags.push({ x: tx, y: ty, w: tw, h: 12, price: d.price_from, to: d.price_to, digits: a.digits });
      }
    }
  });

  lines.forEach((d) => {
    const rs = revealStateOf(d);
    if (!rs.vis) return;
    if (d.kind === "trendline") {
      const isBrk0 = d.subtype === "bos" || d.subtype === "choch";
      let x1 = xOf(d.p1.t);
      const y1 = yOf(d.p1.price);
      const x2 = xOf(d.p2.t), y2 = yOf(d.p2.price);
      // the swing a break is named after can sit before the candles on screen:
      // the level still runs in from the left edge instead of vanishing
      if (x1 == null && isBrk0 && x2 != null) x1 = 0;
      // a break whose candles have scrolled out of the window is still a fact
      // about this chart: it runs in as a full-width level rather than vanish
      if (isBrk0 && (x1 == null || x2 == null) && y1 != null) {
        ctx.strokeStyle = rgba(markupColor(d), 0.45);
        ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(0, y1); ctx.lineTo(rightEdge, y1); ctx.stroke();
        if (d.label && d.price_from != null) {
          ctx.font = "600 9px Cairo, system-ui, sans-serif";
          ctx.fillStyle = rgba(markupColor(d), 0.8);
          ctx.textAlign = "right";
          ctx.fillText(d.label + " " + Number(d.price_from).toFixed(a.digits), rightEdge - 6, y1 - 4);
        }
        return;
      }
      if ([x1, y1, x2, y2].some((v) => v == null) || x2 === x1) return;
      // a break is one short diagonal from the swing to the candle that broke it;
      // only a trend line carries on to the right edge
      const isBreak = d.subtype === "bos" || d.subtype === "choch";
      const slope = (y2 - y1) / (x2 - x1);
      const yEnd = isBreak ? y2 : y2 + slope * (rightEdge - x2);
      const xEnd = isBreak ? x2 : rightEdge;
      ctx.strokeStyle = rgba(markupColor(d), isBreak ? 0.75 : 0.5);
      ctx.lineWidth = 1;
      // a hand draws the line: it runs from the broken level towards the candle
      // that broke it, and the name lands when the stroke arrives
      const p = rs.p == null ? 1 : rs.p;
      const tx = x1 + (xEnd - x1) * p;
      const ty = y1 + (yEnd - y1) * p;
      ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(tx, ty); ctx.stroke();
      if (isBreak && d.label) {
        // a break that has scrolled off the left edge leaves a stranded label at
        // the margin: no line visible, no name either
        if (x2 < 30 || x2 > rightEdge + 4) return;
        // the name sits above the line, clear of the candles
        const mx = (x1 + x2) / 2, my = (y1 + y2) / 2;
        const above = y2 <= y1;
        ctx.font = "600 9px Cairo, system-ui, sans-serif";
        ctx.fillStyle = rgba(markupColor(d), 0.85);
        ctx.textAlign = "center";
        // the break labels are the one thing his reference puts on every wave:
        // they are placed even when they sit close to a swing letter
        const breakTag = d.price_to != null ? d.label + " " + Number(d.price_to).toFixed(a.digits) : d.label;
        // breaks at neighbouring prices would stack their names on one line:
        // the second one steps down until it has room of its own
        const tw = ctx.measureText(breakTag).width;
        const lx = Math.max(30, Math.min(mx, rightEdge - 40));
        let ly = my + (above ? -6 : 13);
        for (let k = 0; k < 8 && !free(lx - tw / 2, ly - 8, tw, 11); k += 1) ly += 11;
        ctx.fillText(breakTag, lx, ly);
      }
      return;
    }
    const y = yOf(d.price_from);
    if (y == null || y < 0 || y > h) return;
    // reference levels (PDH/PDL, BSL/SSL, EQ) run the full width the way his do;
    // a break keeps its own span, it is a story about two candles
    const fullWidth = ["pdh", "pdl", "bsl", "ssl", "equilibrium", "vah", "poc", "val"].includes(d.subtype);
    let x1 = fullWidth ? 0 : xOf(d.t_from);
    if (x1 == null) x1 = 0;
    x1 = Math.max(0, Math.min(x1, rightEdge - 4));
    // a line with an explicit end stops there (a BOS/CHoCH covers the swing it
    // broke and the candle that broke it); only reference levels run to the edge
    let x2 = (d.t_to && !fullWidth) ? xOf(d.t_to) : rightEdge;
    if (x2 == null) x2 = rightEdge;
    x2 = Math.max(x1 + 8, Math.min(x2, rightEdge));
    if (rs.p < 1) {
      x2 = x1 + Math.max(5, (x2 - x1) * rs.p);
      tip = { x: x2, y, c: d.color };
    }
    const stroke = markupColor(d);
    // the trade block: the entry line and the invalidation bound the risk, and
    // that band is the one shape on the chart that gets a wash of colour, the
    // way his reference highlights the zone that matters
    if (d.module === "plan" && d.subtype === "entry") {
      const inv = shown.find((x) => x.module === "plan" && x.subtype === "invalidation");
      const yi = inv ? yOf(inv.price_from) : null;
      if (yi != null) {
        ctx.fillStyle = rgba("#c6ab7d", 0.09);
        ctx.fillRect(x1, Math.min(y, yi), Math.max(0, rightEdge - x1), Math.abs(yi - y));
      }
    }
    const dashed = !["active", "confirmed"].includes(d.status);
    ctx.strokeStyle = rgba(stroke, 0.65);
    ctx.lineWidth = 1;
    ctx.setLineDash(dashed ? [4, 3] : []);
    ctx.beginPath(); ctx.moveTo(x1, y); ctx.lineTo(x2, y); ctx.stroke();
    ctx.setLineDash([]);
    const base = d.label || shortName(d);
    const tag = base && d.price_from != null
      ? base + " " + Number(d.price_from).toFixed(a.digits)
      : base;
    if (tag) {
      if (nearPrice(y) && nearPriceLabels >= 2) return;
      ctx.font = "600 9.5px Cairo, system-ui, sans-serif";
      const tw = ctx.measureText(tag).width + 4;
      // a reference level runs the whole width, so its name goes to the left
      // margin clear of the tool rail, away from the price axis
      const bx = fullWidth ? 44 : Math.max(0, x2 - tw);
      if (free(bx, y - 6, tw, 11)) {
        if (nearPrice(y)) nearPriceLabels += 1;
        ctx.fillStyle = rgba(stroke, 0.85);
        ctx.textAlign = "left";
        ctx.fillText(tag, bx, y - 2);
        hitTags.push({ x: bx, y: y - 6.5, w: tw, h: 13, price: d.price_from, to: d.price_to, digits: a.digits });
      }
    }
  });

  labels.forEach((d) => {
    const rs = revealStateOf(d);
    if (!rs.vis || rs.p < 0.75) return;
    const y = yOf(d.price_from);
    if (y == null) return;
    // no tag on this chart without its number: a label with no price is not
    // drawn at all, and one whose candle has scrolled off the edge is a
    // stranded name with nothing under it
    if (d.price_from == null) return;
    let x = xOf(d.t_from);
    if (x == null || x < 20 || x > rightEdge - 12) return;
    const base = d.label || shortName(d);
    if (!base) return;
    const text = base + " " + Number(d.price_from).toFixed(a.digits);
    // a break already tagged by its line does not get a second name at the
    // same price
    if (hitTags.some((t2) => t2.price != null && Math.abs(t2.price - d.price_from) < 1e-9)) return;
    if (nearPrice(y) && nearPriceLabels >= 2) return;
    ctx.font = "700 10px Cairo, system-ui, sans-serif";
    const tw = ctx.measureText(text).width + 4;
    const up = d.direction === "bull";
    const bx = Math.max(0, Math.min(x - tw / 2, rightEdge - tw));
    const by = up ? y - 15 : y + 3;
    if (!free(bx, by, tw, 11)) return;
    if (nearPrice(y)) nearPriceLabels += 1;
    ctx.fillStyle = rgba(markupColor(d), 0.95);
    ctx.textAlign = "center";
    ctx.fillText(text, bx + tw / 2, by + 8);
    hitTags.push({ x: bx, y: by, w: tw, h: 13, price: d.price_from, to: d.price_to, digits: a.digits });
  });

  if (!state.hiddenModules.has("structure")) {
    ctx.font = "500 8px Cairo, system-ui, sans-serif";
    ctx.textAlign = "center";
    minorLabels.forEach((d) => {
      // the wave names are context, not a step of the reveal: they are already
      // on the chart while the pen is still drawing the confirmed marks
      const x = xOf(d.t_from), y = yOf(d.price_from);
      if (x == null || y == null || x < 12 || x > rightEdge - 12) return;
      const text = d.label || "";
      if (!text) return;
      const tw = ctx.measureText(text).width + 3;
      const up = d.direction === "bull";
      const by = up ? y - 12 : y + 3;
      if (!free(x - tw / 2, by, tw, 9)) return;
      // the reference's internal labels are tiny but coloured, not grey
      ctx.fillStyle = rgba(d.color || markupInk(), 0.6);
      ctx.fillText(text, x, by + 7);
    });
  }


  if (false && reveal && tip) {  // no pen: his reference draws the mark, not the hand
    // the pen: where the analyst's hand is right now
    const cx = Math.max(4, Math.min(tip.x, rightEdge));
    const cy = Math.max(8, Math.min(tip.y, h - 8));
    const ink = markupInk();
    ctx.beginPath();
    ctx.arc(cx, cy, 12, 0, Math.PI * 2);
    ctx.fillStyle = rgba(ink, 0.12);
    ctx.fill();
    ctx.beginPath();
    ctx.arc(cx, cy, 10, 0, Math.PI * 2);
    ctx.strokeStyle = rgba(ink, 0.55);
    ctx.lineWidth = 1.4;
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(cx, cy, 4.4, 0, Math.PI * 2);
    ctx.fillStyle = rgba(ink, 0.95);
    ctx.fill();
    ctx.strokeStyle = rgba(ink, 0.8);
    ctx.lineWidth = 1.6;
    ctx.beginPath();
    ctx.moveTo(cx + 5, cy - 5);
    ctx.lineTo(cx + 16, cy - 16);
    ctx.stroke();
  }

  window.__priceTags = hitTags;

  if (userShow) drawUserLayer(xOf, yOf, rightEdge);

  priceLines.forEach((pl) => { try { candleSeries.removePriceLine(pl); } catch (e) {} });
  priceLines = [];
  const keyLevels = visible.filter((d) => d.kind === "level" && ["pdh", "pdl"].includes(d.subtype));
  const usedPrices = [];
  keyLevels.slice(0, 4).forEach((d) => {
    if (usedPrices.some((p) => Math.abs(p - d.price_from) < 1e-9)) return;
    usedPrices.push(d.price_from);
    const line = candleSeries.createPriceLine({
      price: d.price_from, color: rgba(markupInk(), 0.45), lineWidth: 1, lineStyle: 3,
      axisLabelVisible: true, title: d.label || "",
    });
    priceLines.push(line);
  });
}

const MARKUP = "#d8e0ee";
const MARKUP_LIGHT = "#2b3550";

/* a hand analyst's ink: a few quiet tones, never a colour wheel. Structure is
   cool grey, supply and demand a soft gold, gaps a faded blue, liquidity grey.
   Entry and invalidation keep a hint of blue and clay so the trade reads last. */
const MUTED = {
  structure: "#b7c2d2", orderblocks: "#c6ab7d", ranges: "#c6ab7d", fvg: "#8fa8c2",
  liquidity: "#98a3b0", sessions: "#98a3b0", sr: "#9aa6b4", plan: "#b9c4d4",
};
const MUTED_LIGHT = {
  structure: "#2b3550", orderblocks: "#6b5636", ranges: "#6b5636", fvg: "#33506e",
  liquidity: "#3f4a58", sessions: "#3f4a58", sr: "#3a4553", plan: "#2b3550",
};

/* the markup has to read on both themes: light ink on the dark chart, dark ink
   on the light one, or the labels vanish into the background */
function markupInk() {
  return document.body.classList.contains("theme-light") ? MARKUP_LIGHT : MARKUP;
}

function markupColor(d) {
  const light = document.body.classList.contains("theme-light");
  // the reference colours its zones by side: a supply block overhead is red,
  // the demand block under price is blue
  if (d && d.module === "orderblocks") {
    return d.direction === "bull" ? (light ? "#1f4f86" : "#2962ff") : (light ? "#8a2f2a" : "#f23645");
  }
  if (d && d.subtype === "entry") return light ? "#1f4f86" : "#8fb3e0";
  if (d && (d.subtype === "stop" || d.subtype === "invalidation")) return light ? "#8a2f2a" : "#c98b84";
  if (d && (d.subtype === "tp1" || d.subtype === "tp2")) return light ? "#1f6a4c" : "#86b39b";
  const map = light ? MUTED_LIGHT : MUTED;
  return (map && map[d && d.module]) || markupInk();
}

/* structure first, then the zones, then liquidity, then the trade on top */
const MODULE_ORDER = ["structure", "orderblocks", "fvg", "ranges", "liquidity", "sessions", "sr", "plan"];
function moduleRank(d) {
  const i = MODULE_ORDER.indexOf(d && d.module);
  return i < 0 ? 50 : i;
}

function shortName(d) {
  const map = {
    ob: "OB", mitigation: "MB", breaker: "BRK", fvg: "FVG", ifvg: "IFVG",
    bsl: "BSL", ssl: "SSL", eqh: "EQH", eql: "EQL", sweep: "SWEEP",
    ote: "OTE", equilibrium: "EQ", support: "دعم", resistance: "مقاومة",
  };
  if (d.label) return d.label;
  if (map[d.subtype]) return map[d.subtype];
  return d.name_en ? d.name_en.split(" ")[0].toUpperCase() : "";
}

function rgba(hex, alpha) {
  if (!hex) return `rgba(120,150,200,${alpha})`;
  const h = hex.replace("#", "");
  const v = h.length === 3 ? h.split("").map((c) => c + c).join("") : h;
  const n = parseInt(v, 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${alpha})`;
}

function roundRect(c, x, y, w, h, r) {
  const rr = Math.min(r, Math.abs(w) / 2, Math.abs(h) / 2);
  c.beginPath();
  c.moveTo(x + rr, y);
  c.arcTo(x + w, y, x + w, y + h, rr);
  c.arcTo(x + w, y + h, x, y + h, rr);
  c.arcTo(x, y + h, x, y, rr);
  c.arcTo(x, y, x + w, y, rr);
  c.closePath();
}

/* ------------------------------------------------------------------- data */
async function loadAnalysis(opts = {}) {
  if (state.busy) return;
  state.busy = true;
  setLoading(true, opts.loadingText || "بحلل الشارت…");
  try {
    const url = `/api/analyze?symbol=${encodeURIComponent(state.symbol)}&tf=${encodeURIComponent(state.tf)}`;
    const res = await fetch(url);
    const data = await res.json();
    if (!res.ok || data.error) throw new Error(data.message_ar || "فشل التحليل");
    applyAnalysis(data);
    if (opts.speak && state.voiceOn && data.summary_ar) speak(data.summary_ar);
  } catch (err) {
    addMessage("sys", "مش قادر أجيب البيانات دلوقتي: " + err.message);
    showBanner("تعذر تحميل بيانات السوق. جرّب تحديث الصفحة أو غيّر الفريم.", true);
  } finally {
    state.busy = false;
    setLoading(false);
  }
}

/* the reference reads because it shows a handful of big candles, not the whole
   history squeezed onto a phone. 50 bars is the window; "ملء" still shows all. */
const VISIBLE_BARS = 50;
// a break is the thing he reads first, so the window stretches back far enough
// to keep the newest ones on screen. It never squeezes the chart into a comb:
// 120 bars is the widest the window is allowed to go.
const MAX_WINDOW_BARS = 400;
function fitWindow(n) {
  try {
    let from = Math.max(0, n - VISIBLE_BARS);
    const a = state.analysis;
    const candles = (a && a.candles) || [];
    const items = (a && a.drawings) || [];
    const breaks = items
      .filter((d) => (d.kind === "trendline" || d.kind === "label") && (d.subtype === "bos" || d.subtype === "choch") && d.t_from)
      .slice(-8);
    breaks.forEach((d) => {
      const i = candles.findIndex((c) => c.t === d.t_from);
      if (i >= 0) from = Math.min(from, Math.max(0, i - 6));
    });
    from = Math.max(from, n - MAX_WINDOW_BARS);
    chart.timeScale().setVisibleLogicalRange({ from: from - 0.5, to: n + 1.5 });
  } catch (e) { chart.timeScale().fitContent(); }
}

function applyAnalysis(a, opts) {
  opts = opts || {};
  state.analysis = a;
  state.lastAnalysisAt = Date.now();
  const candles = a.candles.map((c) => ({ time: c.t, open: c.o, high: c.h, low: c.l, close: c.c }));
  candleSeries.setData(candles);
  const hasVolume = !!volumeSeries && a.candles.some((c) => (c.v || 0) > 0);
  if (hasVolume) {
    volumeSeries.setData(a.candles.map((c) => ({
      time: c.t, value: c.v,
      color: c.c >= c.o ? rgba(theme.up, 0.35) : rgba(theme.down, 0.35),
    })));
  } else if (volumeSeries) {
    volumeSeries.setData([]);
  }
  candleSeries.setMarkers([]);
  if (!opts.keepView) fitWindow(a.candles.length);
  renderQuote(a);
  renderMtf(a);
  renderMtfSentence(a);
  renderReport(a.report || null);
  renderPlan(a);
  renderSource(a.source);
  renderFreshness(a);
  renderSymbolMenu($("symSearch") ? $("symSearch").value : "");
  updateTfRow();
  $("symName").textContent = a.display_ar;
  $("symCode").textContent = a.symbol;
  $("chartLegend").innerHTML = legendHtml(a.candles[a.candles.length - 1]);
  // the canvas is sized from layout: re-measure once the new data has settled
  if (window.__resizeChart) { window.__resizeChart(); setTimeout(window.__resizeChart, 80); setTimeout(window.__resizeChart, 400); }
  scheduleRedraw();
}

function renderPlan(a) {
  const card = $("planCard");
  // the connected report already carries the entry, the invalidation and the
  // targets: a second card saying «مفيش صفقة» next to it would read as a
  // contradiction, so the plan card steps aside when the report is on screen
  if (a.report) { card.hidden = true; return; }
  const p = a.signal || {};
  const d = a.digits;
  const f = (v) => (v == null ? "—" : Number(v).toFixed(d));
  if (p.state === "ready" || p.state === "pending") {
    card.className = "plan-card ready";
    card.innerHTML = `
      <div class="pc-head"><span>${p.state === "ready" ? "خطة" : "خطة معلّقة"} ${p.direction_ar} · ${a.display_ar}</span>
        <span class="pc-badge">${Number(p.rr).toFixed(2)}R</span></div>
      <div class="pc-rows"><span>دخول <b>${f(p.entry)}</b></span><span>استوب <b>${f(p.stop)}</b></span>
        <span>هدف ١ <b>${f(p.tp1)}</b></span><span>هدف ٢ <b>${f(p.tp2)}</b></span></div>
      <div class="pc-why">${p.state === "ready" ? (p.caution_ar || p.why_ar) : "السعر لسه مجاش للدخول — استنى يرجع للمنطقة."}</div>
      ${p.invalidation ? `<div class="pc-invalid">إلغاء القراءة: ${p.invalidation.note_ar}</div>` : ""}
      ${p.provisional ? `<div class="pc-prov">مبدئي: ${p.provisional_ar || "بيتحدث مع كل شمعة مقفولة."}</div>` : ""}
      <div class="pc-actions">
        <button class="primary" id="planSave">سجّل الصفقة (ورقي)</button>
        <button id="planAsk">ليه؟</button>
      </div>`;
    const save = $("planSave");
    save.onclick = async () => {
      save.disabled = true;
      try {
        const res = await fetch("/api/paper/open", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ symbol: a.symbol, tf: a.tf, direction: p.direction,
                                 entry: p.entry, stop: p.stop, target: p.tp1, lots: 0.01,
                                 note: "من الخطة على " + a.tf }),
        });
        const data = await res.json();
        if (!res.ok || data.error) throw new Error(data.message_ar || "مشكلة");
        save.textContent = "اتسجلت ✓";
        addMessage("user", "سجّل الصفقة");
        addMessage("bot", `اتسجلت صفقة ${p.direction_ar} ورقية على ${a.display_ar}: دخول ${f(p.entry)}، استوب ${f(p.stop)}، هدف ${f(p.tp1)}. مش فلوس حقيقية.`);
        scrollChat(true);
      } catch (e) {
        save.disabled = false;
        save.textContent = "مش قدرت أسجلها";
      }
    };
    $("planAsk").onclick = () => runCommand("ليه الخطة دي؟");
  } else if (p.state === "watch") {
    card.className = "plan-card watch";
    card.innerHTML = `
      <div class="pc-head"><span>مراقبة · ${a.display_ar}</span><span class="pc-badge">مش دخول</span></div>
      <div class="pc-why">${p.reason_ar || ""}</div>
      <div class="pc-actions"><button id="planAsk">اشرحلي</button></div>`;
    $("planAsk").onclick = () => runCommand("ليه مفيش صفقة؟");
  } else {
    card.className = "plan-card none";
    card.innerHTML = `<div class="pc-head"><span>مفيش صفقة</span><span class="pc-badge">امتناع</span></div>
      <div class="pc-why">${p.reason_ar || "التحليل مش بيسمح بصفقة دلوقتي."}</div>`;
  }
  card.hidden = false;
}

function renderReport(r) {
  const card = $("reportCard");
  if (!card) return;
  if (!r || !r.ok) { card.hidden = true; return; }
  const d = r.digits != null ? r.digits : 2;
  const f = (v) => (v == null ? "—" : Number(v).toFixed(d));
  const dir = r.direction === "buy" ? "buy" : r.direction === "sell" ? "sell" : "none";
  const biasRows = (r.bias || []).map((b) => {
    const cls = b.bias === "bullish" ? "bull" : b.bias === "bearish" ? "bear" : "flat";
    return `<span class="rc-chip ${cls}">${b.tf_ar} <b>${b.bias_ar}</b></span>`;
  }).join("");
  const e = r.entry || {};
  const zone = e.kind === "zone" && e.from != null && e.to != null && e.from !== e.to
    ? `${f(e.from)} – ${f(e.to)}` : f(e.trigger != null ? e.trigger : e.from);
  const tg = (r.targets || []).map((t, i) =>
    `<div class="rc-kv"><span>هدف ${i + 1}</span><b>${f(t.price)}</b></div>`).join("");
  const list = (arr, cls) => (arr && arr.length)
    ? `<ul class="rc-list ${cls || ""}">${arr.map((x) => `<li>${x}</li>`).join("")}</ul>` : "";
  card.className = "report-card " + dir;
  card.innerHTML = `
    <div class="rc-head">
      <span class="rc-title">التقرير النهائي · ${r.display_ar || ""}</span>
      <span class="rc-dir ${dir}">${r.direction_ar || "لا اتجاه"}</span>
    </div>
    <div class="rc-bias">${biasRows}</div>
    <div class="rc-setup">${r.setup_ar || ""}</div>
    <div class="rc-grid">
      <div class="rc-kv"><span>منطقة الدخول${e.conditional ? " (شرطية)" : ""}</span><b>${zone}</b></div>
      <div class="rc-kv"><span>الإبطال</span><b>${f((r.invalidation || {}).price)}</b></div>
      ${tg}
      ${r.rr ? `<div class="rc-kv"><span>هدف/خطر</span><b>${Number(r.rr).toFixed(2)}R</b></div>` : ""}
    </div>
    ${list(r.reasons, "why")}
    ${list(r.conflicts, "warn")}
    ${list(r.uncertainty, "soft")}
  `;
  card.hidden = false;
}

function renderQuote(a) {
  const d = a.digits;
  $("price").textContent = Number(a.price).toFixed(d);
  const prev = a.candles.length > 1 ? a.candles[a.candles.length - 2].c : a.price;
  const pct = prev ? ((a.price - prev) / prev) * 100 : 0;
  const el = $("change");
  el.textContent = (pct >= 0 ? "+" : "") + pct.toFixed(2) + "%";
  el.className = "chg " + (pct >= 0 ? "up" : "down");
}

function renderMtfSentence(a) {
  const el = $("mtfSentence");
  if (!el) return;
  const rows = (a.mtf || []).filter((r) => r.bias && r.bias !== "unknown");
  const bull = rows.filter((r) => r.bias === "bullish").map((r) => r.tf_ar);
  const bear = rows.filter((r) => r.bias === "bearish").map((r) => r.tf_ar);
  if (!rows.length) { el.textContent = ""; return; }
  if (bull.length && bear.length) {
    el.innerHTML = `<b>تعارض:</b> ${bull.join("، ")} صاعد، و${bear.join("، ")} هابط — يعني مفيش اتجاه واحد على كل الفريمات، والأفضل تستنى تأكيد بدل ما تدخل في نص الحيطة.`;
  } else if (bull.length) {
    el.innerHTML = `<b>متفق:</b> كل الفريمات صاعدة (${bull.join("، ")}) — الاتجاه واحد على الكل.`;
  } else {
    el.innerHTML = `<b>متفق:</b> كل الفريمات هابطة (${bear.join("، ")}) — الاتجاه واحد على الكل.`;
  }
}

function renderMtf(a) {
  const bar = $("mtfBar");
  bar.innerHTML = "";
  (a.mtf || []).forEach((row) => {
    const el = document.createElement("div");
    el.className = "mtf-chip " + (row.bias || "unknown");
    el.innerHTML = `<span class="t">${row.tf_ar}</span><span class="v">${row.bias_ar}</span>`;
    el.title = row.note || "";
    bar.appendChild(el);
  });
}

function renderFreshness(a) {
  const el = $("freshness");
  if (!el || !a) return;
  const b = a.basis || {};
  const last = b.last_closed_t || (a.candles && a.candles.length ? a.candles[a.candles.length - 1].t : null);
  const fmt = (t) => {
    if (!t) return "—";
    const d = new Date(t * 1000);
    return d.toLocaleString("ar-EG", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
  };
  const price = Number(a.price).toFixed(a.digits);
  const delay = last ? Math.max(0, Math.round(Date.now() / 1000 - last)) : null;
  const delayTxt = delay == null ? "" : delay < 3600 ? ` · متأخر ${Math.round(delay / 60)} د` : ` · متأخر ${Math.round(delay / 3600)} س`;
  el.textContent = `آخر شمعة مقفولة ${fmt(last)} · السعر ${price}${delayTxt}`;
  el.title = (b.rule_ar || "") + " — " + (a.source && a.source.kind === "live" ? "بيانات حقيقية" : "بيانات متأخرة أو تجريبية");
}

function renderSource(src) {
  const pill = $("sourcePill");
  const text = $("sourceText");
  pill.className = "status-pill " + (src.kind === "live" ? "live" : src.kind === "demo" ? "demo" : "stale");
  const when = src.as_of ? new Date(src.as_of * 1000).toLocaleTimeString("ar-EG", { hour: "2-digit", minute: "2-digit" }) : "—";
  text.textContent = src.kind === "live" ? "بيانات حقيقية" : src.kind === "demo" ? "بيانات تجريبية" : "آخر تحديث " + when;
  pill.title = src.note || "";
  if (src.kind === "live") {
    showBanner(null);
  } else {
    const short = src.kind === "demo"
      ? "بيانات تجريبية - مش أسعار سوق حقيقية"
      : `بيانات محفوظة من آخر تحديث ناجح (${when}) - المصدر مش راد دلوقتي`;
    showBanner(short + (src.kind === "demo" && src.note ? "" : ""), src.kind === "demo");
  }
}

function showToast(text) {
  const el = $("toast");
  if (!el) return;
  el.textContent = text;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, 1800);
}

function copyPriceAt(ev) {
  if (inClean()) { exitClean(); return; }
  if (!hitTags.length) return;
  const el = $("chartHost") || overlay;
  if (!el) return;
  const r = el.getBoundingClientRect();
  const x = ev.clientX - r.left;
  const y = ev.clientY - r.top;
  const hit = hitTags.slice().reverse().find((t) => x >= t.x - 2 && x <= t.x + t.w + 2 && y >= t.y - 2 && y <= t.y + t.h + 2);
  if (!hit) return;
  const d = hit.digits == null ? 2 : hit.digits;
  const text = hit.to != null && Number(hit.to) !== Number(hit.price)
    ? `${Number(hit.price).toFixed(d)} - ${Number(hit.to).toFixed(d)}`
    : Number(hit.price).toFixed(d);
  const done = () => showToast("اتنسخ السعر: " + text);
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(done).catch(() => showToast("السعر: " + text));
  } else {
    showToast("السعر: " + text);
  }
}

function showBanner(text, demo) {
  const el = $("sourceBanner");
  if (!text) { el.hidden = true; return; }
  el.hidden = false;
  el.textContent = text;
  el.className = "source-banner" + (demo ? " demo" : "");
}

function setLoading(on, text) {
  const el = $("loading");
  el.hidden = !on;
  if (text) $("loadingText").textContent = text;
}

/* --------------------------------------------------------------------- UI */
function buildTfRow() {
  const row = $("tfRow");
  row.innerHTML = "";
  TFS.forEach(([tf, label]) => {
    const b = document.createElement("button");
    b.className = "tf-btn" + (tf === state.tf ? " active" : "");
    b.dataset.tf = tf;
    b.textContent = label;
    b.onclick = () => {
      if (state.tf === tf && state.analysis) { runCommand(askText()); return; }
      state.tf = tf;
      updateTfRow();
      runCommand(askText());
    };
    row.appendChild(b);
  });
}

function updateTfRow() {
  [...$("tfRow").children].forEach((b) => b.classList.toggle("active", b.dataset.tf === state.tf));
}

function buildLayerChips() {
  const wrap = $("layerButtons");
  wrap.innerHTML = "";
  MODULES.forEach(([key, label, color]) => {
    const b = document.createElement("button");
    b.className = "layer-chip on";
    b.dataset.module = key;
    b.innerHTML = `<span class="swatch" style="background:${color}"></span>${label}`;
    b.onclick = () => {
      const showing = state.hiddenModules.has(key);
      if (showing) state.hiddenModules.delete(key);
      else state.hiddenModules.add(key);
      b.classList.toggle("on", !state.hiddenModules.has(key));
      b.classList.toggle("off", state.hiddenModules.has(key));
      scheduleRedraw();
      addMessage("user", (showing ? "اعرض " : "اخفي ") + label);
      addMessage("bot", describeModule(key, showing));
      scrollChat(true);
    };
    wrap.appendChild(b);
  });
  const mine = document.createElement("button");
  mine.className = "layer-chip on mine";
  mine.innerHTML = `<span class="swatch"></span>رسوماتي`;
  mine.onclick = () => {
    userShow = !userShow;
    mine.classList.toggle("on", userShow);
    mine.classList.toggle("off", !userShow);
    scheduleRedraw();
  };
  wrap.appendChild(mine);
}

function renderSymbolMenu(filter) {
  const list = $("symList");
  const q = (filter || "").trim().toLowerCase();
  list.innerHTML = "";
  state.instruments
    .filter((i) => !q || i.symbol.toLowerCase().includes(q) || (i.name_ar || "").includes(q) || (i.name_en || "").toLowerCase().includes(q))
    .forEach((i) => {
      const b = document.createElement("button");
      b.className = "sym-item";
      b.setAttribute("role", "option");
      b.setAttribute("aria-selected", String(i.symbol === state.symbol));
      b.innerHTML = `<span><span class="k">${i.name_ar}</span> <span class="c">${i.name_en}</span></span>
                     <span class="badge">${i.symbol}</span>`;
      b.onclick = () => {
        state.symbol = i.symbol;
        $("symName").textContent = i.name_ar;
        $("symCode").textContent = i.symbol;
        closeSymbolMenu();
        runCommand(askText());
      };
      list.appendChild(b);
    });
}

function openSymbolMenu() {
  $("symMenu").hidden = false;
  $("symBtn").setAttribute("aria-expanded", "true");
  $("symSearch").value = "";
  renderSymbolMenu("");
  setTimeout(() => $("symSearch").focus(), 30);
}
function closeSymbolMenu() {
  $("symMenu").hidden = true;
  $("symBtn").setAttribute("aria-expanded", "false");
}

function buildSuggestions() {
  const items = ["جرّب مثال على الذهب", "إيه الخطة؟", "قارن الفريمات", "اعرض الفجوات", "اعرض السيولة", "امسح الرسومات"];
  const wrap = $("suggestions");
  wrap.innerHTML = "";
  items.forEach((t) => {
    const b = document.createElement("button");
    b.className = "sugg";
    b.type = "button";
    b.textContent = t;
    b.onclick = () => sendChat(t === "جرّب مثال على الذهب" ? askText() : t);
    wrap.appendChild(b);
  });
  const mine = document.createElement("button");
  mine.className = "layer-chip on mine";
  mine.innerHTML = `<span class="swatch"></span>رسوماتي`;
  mine.onclick = () => {
    userShow = !userShow;
    mine.classList.toggle("on", userShow);
    mine.classList.toggle("off", !userShow);
    scheduleRedraw();
  };
  wrap.appendChild(mine);
}

function addMessage(kind, text, meta) {
  const el = document.createElement("div");
  el.className = "msg " + kind;
  el.textContent = text;
  if (meta) {
    const m = document.createElement("span");
    m.className = "meta";
    m.textContent = meta;
    el.appendChild(m);
  }
  $("chat").appendChild(el);
  $("chat").scrollTop = $("chat").scrollHeight;
  return el;
}

function bindEvents() {
  const cleanBtn = $("cleanHandle");
  if (cleanBtn) cleanBtn.onclick = (e) => { e.stopPropagation(); exitClean(); };
  const talk = $("talkBtn");
  if (talk) talk.onclick = (e) => {
    e.stopPropagation();
    if (listening) { try { recognition.stop(); } catch (err) {} return; }
    state.convo = true;
    startListening();
  };
  $("symBtn").onclick = () => ($("symMenu").hidden ? openSymbolMenu() : closeSymbolMenu());
  $("symSearch").oninput = (e) => renderSymbolMenu(e.target.value);
  document.addEventListener("click", (e) => {
    if (!$("symbolPicker").contains(e.target)) closeSymbolMenu();
  });

  const input = $("chatInput");
  if (input) input.addEventListener("input", () => { if (reveal) finishReveal(); });
  $("composer").onsubmit = (e) => {
    e.preventDefault();
    const value = $("chatInput").value.trim();
    if (!value) return;
    $("chatInput").value = "";
    sendChat(value);
  };

  $("btnAnalyze").onclick = () => runCommand(askText());
  $("btnClear").onclick = () => { addMessage("user", "امسح الرسومات"); clearDrawings(true); addMessage("bot", "مسحت الرسومات. قولي «حلل» لو عايز ترجعها."); scrollChat(true); };
  $("btnFit").onclick = () => { chart.timeScale().fitContent(); scheduleRedraw(); };

  $("panelToggle").onclick = () => {
    if ($("assistant").classList.contains("open")) closeSheet(); else openSheet();
  };
  $("assistantFab").onclick = openSheet;
  $("btnExpand").onclick = () => {
    const on = document.body.classList.toggle("chartfull");
    $("btnExpand").setAttribute("aria-pressed", String(on));
    $("btnExpand").title = on ? "رجّع الشريط" : "الشارت بكامل الشاشة";
    if (on) closeSheet();
    setTimeout(() => { if (window.__resizeChart) window.__resizeChart(); }, 80);
  };
  const themeBtn = $("btnTheme");
  if (themeBtn) {
    themeBtn.onclick = () => {
      const p = $("themePanel");
      p.hidden = !p.hidden;
      themeBtn.setAttribute("aria-expanded", String(!p.hidden));
    };
  }
  const reset = $("themeReset");
  if (reset) reset.onclick = () => { theme = Object.assign({}, THEMES.gold); saveTheme(); buildThemePanel(); applyTheme(); };
  $("btnClosePanel").onclick = closeSheet;
  $("btnVoice").onclick = () => {
    state.voiceOn = !state.voiceOn;
    $("btnVoice").setAttribute("aria-pressed", String(state.voiceOn));
    $("assistantSub").textContent = state.voiceOn ? "الصوت شغال" : "الصوت مقفول";
    if (!state.voiceOn && window.speechSynthesis) window.speechSynthesis.cancel();
  };
  $("micBtn").onclick = () => {
    // one tap opens the conversation: after this he talks and the analysis runs
    // on its own, and it listens again after it answers
    state.convo = true;
    startListening();
  };

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { closeSymbolMenu(); $("assistant").classList.remove("open"); }
  });
}

function clearDrawings(silent) {
  state.hiddenDrawings = new Set(state.analysis ? state.analysis.drawings.map((d) => d.id) : []);
  scheduleRedraw();
  if (!silent) addMessage("sys", "مسحت الرسومات من الشارت.");
}

/* ------------------------------------------------------------------- chat */
/* One path for everything that produces an analysis: the button, the
   suggestions, a typed line, a symbol or timeframe change. The panel always
   shows what was asked and what was answered, and the spoken text is exactly
   the text that lands in the panel. */

const TF_AR = { "1m": "دقيقة", "5m": "٥ دقايق", "15m": "ربع ساعة", "30m": "نص ساعة",
                "1h": "الساعة", "4h": "٤ ساعات", "1d": "اليومي", "1wk": "الأسبوعي" };

function symLabel() {
  const i = state.instruments.find((x) => x.symbol === state.symbol);
  return i ? i.name_ar : state.symbol;
}

function askText() {
  return `حلل ${symLabel()} على فريم ${TF_AR[state.tf] || state.tf}`;
}

function isPhone() { return window.matchMedia("(max-width: 980px)").matches; }

function openSheet() {
  $("assistant").classList.add("open");
  document.body.classList.add("sheet-open");
  scrollChat(true);
}

function closeSheet() {
  $("assistant").classList.remove("open");
  document.body.classList.remove("sheet-open");
  if (window.__resizeChart) setTimeout(window.__resizeChart, 240);
}

function scrollChat(force) {
  const chat = $("chat");
  requestAnimationFrame(() => { chat.scrollTop = chat.scrollHeight; });
  if (force) setTimeout(() => { chat.scrollTop = chat.scrollHeight; }, 60);
}

function describeModule(key, showing) {
  const a = state.analysis;
  const label = (MODULES.find((m) => m[0] === key) || [key, key])[1];
  if (!a) return showing ? `بوريك طبقة ${label}.` : `خبيت طبقة ${label}.`;
  const items = a.drawings.filter((d) => d.module === key);
  if (!showing) return `خبيت طبقة ${label} من الشارت.`;
  if (!items.length) return `مفيش ${label} على فريم ${TF_AR[a.tf] || a.tf} دلوقتي.`;
  const d = a.digits;
  const first = items.slice(0, 2).map((x) => `${x.name_ar} ${Number(x.price_from).toFixed(d)}-${Number(x.price_to).toFixed(d)}`);
  return `${label} على ${TF_AR[a.tf] || a.tf}: ${items.length} عنصر. ${first.join("، ")}${items.length > 2 ? " وغيرها." : ""}`;
}

async function runCommand(text) {
  if (!text || !text.trim()) return;
  finishReveal();
  addMessage("user", text);
  if (/رسوماتي|رسوماتى/.test(text) && /امسح|شيل|نضف/.test(text)) {
    const before = userDrawings.length;
    userDrawings = userDrawings.filter((d) => d.sym && d.sym !== state.symbol);
    udSave();
    scheduleRedraw();
    addMessage("bot", `مسحت ${before - userDrawings.length} رسمة من رسوماتك على ${symLabel()}. رسومات المحرك زي ما هي.`);
    scrollChat(true);
    return;
  }
  scrollChat(true);
  if (state.busy) {
    addMessage("sys", "في طلب شغال دلوقتي، استنى ثانية وابعت تاني.");
    scrollChat(true);
    return;
  }
  const typing = addMessage("bot typing", "");
  scrollChat(true);
  state.busy = true;
  try {
    const res = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: text, symbol: state.symbol, tf: state.tf }),
    });
    const data = await res.json();
    typing.remove();
    if (!res.ok || data.error) throw new Error(data.message_ar || "مشكلة في الخادم");

    if (data.symbol && data.symbol !== state.symbol) state.symbol = data.symbol;
    if (data.tf && data.tf !== state.tf) state.tf = data.tf;
    updateTfRow();

    const reply = data.reply_ar || "تمام";

    if (data.intent === "clear") {
      clearDrawings(true);
      addMessage("bot", reply);
      scrollChat(true);
      if (state.voiceOn) speak(reply);
      return;
    }
    if (data.walk && data.walk.length > 1) {
      state.hiddenDrawings = new Set();
      runWalk(data.walk, reply, data.why_ar);
      return;
    }
    if (data.analysis) {
      state.hiddenDrawings = new Set();
      applyAnalysis(data.analysis);
      const staged = startReveal(data.analysis, () => {
        addMessage("bot", reply);
        scrollChat(true);
        // the verdict is spoken only after the pen has stopped: voice and drawing
        // are one performance, not two
        if (state.voiceOn) speak(reply);
        else resumeListening();
      });
      if (staged) {
        if (state.voiceOn) speak("ماشي، هبدأ أحلل");
        if (isPhone()) setTimeout(closeSheet, 700);
        return;
      }
    }
    clearDrawLog();
    addMessage("bot", reply);
    scrollChat(true);
    if (state.voiceOn) speak(reply);
    // on a phone the sheet covers the chart: give him the answer, then get out of the way
    if (isPhone() && data.analysis) setTimeout(closeSheet, 900);
  } catch (err) {
    typing.remove();
    addMessage("sys", "مشكلة: " + err.message);
    scrollChat(true);
  } finally {
    state.busy = false;
  }
}

function sendChat(text) { return runCommand(text); }

/* the top-down walk: big frame first, then down, entry last */
const wait = (ms) => new Promise((r) => setTimeout(r, ms));

function revealStep(a) {
  return new Promise((resolve) => {
    const started = startReveal(a, () => resolve());
    if (!started) resolve();
  });
}

function speakWait(text) {
  return new Promise((resolve) => {
    if (!state.voiceOn) { setTimeout(resolve, 1200); return; }
    let done = false;
    const finish = () => { if (!done) { done = true; resolve(); } };
    try { speak(text, { onend: finish }); } catch (e) { finish(); }
    setTimeout(finish, 16000);
  });
}

async function runWalk(steps, finalReply, why) {
  enterClean();
  clearDrawLog();
  for (const step of steps) {
    if (step.tf && step.tf !== state.tf) { state.tf = step.tf; updateTfRow(); }
    applyAnalysis(step.analysis);
    await wait(650);
    await revealStep(step.analysis);
    // a frame he cannot see is a frame he cannot read: hold it long enough to
    // register before the chart moves down
    await wait(3200);
    await speakWait(step.narration_ar);
    addMessage("bot", step.narration_ar);
    await wait(350);
  }
  if (why) addMessage("bot", why);
  if (finalReply) {
    addMessage("bot", finalReply);
    scrollChat(true);
    if (state.voiceOn) speak(finalReply);
  }
  state.busy = false;
}

/* ------------------------------------------------------------------ voice */
let recognition = null;
let listening = false;

function startListening(auto) {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) {
    state.convo = false;
    addMessage("sys", "المتصفح ده مابيدعمش الكلام. اكتب طلبك عادي، وكل حاجة تانية شغالة.");
    return;
  }
  if (listening) { recognition.stop(); return; }
  // talking over it: his voice wins over the speaker
  stopTts();
  recognition = new SR();
  recognition.lang = "ar-EG";
  recognition.interimResults = false;
  recognition.maxAlternatives = 1;
  recognition.onstart = () => {
    listening = true;
    $("micBtn").classList.add("rec");
    setTalking("rec");
  };
  recognition.onerror = (e) => {
    listening = false;
    $("micBtn").classList.remove("rec");
    setTalking(null);
    const why = e.error === "not-allowed" || e.error === "service-not-allowed"
      ? "لازم تسمح بالمايك مرة واحدة"
      : e.error === "no-speech" ? "مسمعتش حاجة" : "التعرف على الكلام مش متاح دلوقتي";
    $("assistantSub").textContent = why;
    // a broken speech layer must never take the app with it: text still works
    if (e.error === "not-allowed" || e.error === "service-not-allowed" || e.error === "network") {
      state.convo = false;
    }
  };
  recognition.onend = () => {
    listening = false;
    $("micBtn").classList.remove("rec");
    setTalking(null);
    if (!state.busy) $("assistantSub").textContent = "جاهز";
    resumeListening();
  };
  recognition.onresult = (ev) => {
    const text = ev.results[0][0].transcript;
    if (!text) return;
    state.convo = true;
    addMessage("user", text);
    scrollChat(true);
    sendChat(text);
  };
  try { recognition.start(); } catch (e) { listening = false; setTalking(null); }
}

/* Voice: the old one sounded tired and nasal. Prefer a female Egyptian voice,
   then any Egyptian voice, then the most natural-sounding Arabic voice the
   device has, and slow it down a touch so it reads calmly. */
const VOICE_PREFS = ["laila", "salma", "zeina", "hoda", "amany", "mariam", "nora", "shakir", "hala", "sana"];

function pickArabicVoice() {
  const voices = window.speechSynthesis ? window.speechSynthesis.getVoices() : [];
  const ar = voices.filter((v) => v.lang && v.lang.toLowerCase().startsWith("ar"));
  if (!ar.length) return null;
  const score = (v) => {
    const name = (v.name || "").toLowerCase();
    const lang = (v.lang || "").toLowerCase();
    let n = 0;
    const pref = VOICE_PREFS.findIndex((p) => name.includes(p));
    if (pref >= 0) n += 40 - pref;
    if (lang === "ar-eg") n += 20;
    else if (lang.startsWith("ar-sa") || lang.startsWith("ar-ae")) n += 8;
    if (/female|woman|هدى|ليلى|سلمى/.test(name)) n += 6;
    if (/maged|male/.test(name)) n -= 12;
    if (v.localService) n += 2;
    return n;
  };
  return ar.slice().sort((a, b) => score(b) - score(a))[0];
}

/* Voice out. The server speaks Egyptian Arabic with a free Microsoft Edge
   voice, so the page does not depend on the device shipping an Arabic voice
   (Chrome on desktop usually ships none). A device voice is the fallback and
   text the last resort: nothing here can throw into the analysis path. */
let ttsAudio = null;
let ttsSeq = 0;

function stopTts() {
  ttsSeq += 1;
  if (ttsAudio) { try { ttsAudio.pause(); } catch (e) {} ttsAudio = null; }
  if (window.speechSynthesis) { try { window.speechSynthesis.cancel(); } catch (e) {} }
  setTalking(null);
}

function isSpeaking() {
  return (ttsAudio && !ttsAudio.paused) ||
    !!(window.speechSynthesis && window.speechSynthesis.speaking);
}

function speakServer(text, onDone) {
  const clean = (text || "").replace(/[*#_]/g, "").replace(/\n+/g, ". ").trim().slice(0, 380);
  if (!clean) { if (onDone) onDone(); return; }
  const seq = ++ttsSeq;
  fetch("/api/tts?text=" + encodeURIComponent(clean)).then((r) => {
    if (!r.ok) throw new Error("tts " + r.status);
    return r.blob();
  }).then((blob) => {
    if (seq !== ttsSeq) return;
    const audio = new Audio(URL.createObjectURL(blob));
    ttsAudio = audio;
    audio.onplay = () => setTalking("speaking");
    audio.onended = () => { if (seq === ttsSeq) { setTalking(null); ttsAudio = null; if (onDone) onDone(); } };
    audio.onerror = () => { if (seq === ttsSeq) { setTalking(null); ttsAudio = null; speakDevice(clean, onDone); } };
    audio.play().catch(() => { if (seq === ttsSeq) { setTalking(null); ttsAudio = null; speakDevice(clean, onDone); } });
  }).catch(() => { if (seq === ttsSeq) speakDevice(clean, onDone); });
}

function speakDevice(clean, onDone) {
  if (!window.speechSynthesis) { if (onDone) onDone(); return; }
  const utter = new SpeechSynthesisUtterance(clean);
  utter.lang = "ar-EG";
  const voice = pickArabicVoice();
  if (voice) { utter.voice = voice; utter.lang = voice.lang || "ar-EG"; }
  utter.rate = 0.98;
  utter.onstart = () => setTalking("speaking");
  utter.onend = () => { setTalking(null); if (onDone) onDone(); };
  utter.onerror = () => { setTalking(null); if (onDone) onDone(); };
  try { window.speechSynthesis.speak(utter); } catch (e) { setTalking(null); if (onDone) onDone(); }
}

/* In a conversation the voice reads the same short lines the pen draws, and
   never queues behind itself: if a line is still being spoken, the newer one
   wins the screen instead of the speaker. */
function speakLine(text) {
  if (isSpeaking()) return;
  speakServer(text, null);
}

function setTalking(kind) {
  const b = $("talkBtn");
  if (!b) return;
  b.classList.toggle("rec", kind === "rec");
  b.classList.toggle("speaking", kind === "speaking");
  if (kind === "rec") $("assistantSub").textContent = "بسمعك…";
  else if (kind === "speaking") $("assistantSub").textContent = "بتكلم…";
  else if (!state.busy) $("assistantSub").textContent = "جاهز";
}

function voiceSupported() {
  return !!(window.SpeechRecognition || window.webkitSpeechRecognition);
}

/* after it finishes a sentence, it goes back to listening on its own */
function resumeListening() {
  if (!state.convo || state.busy || listening) return;
  if (!voiceSupported()) return;
  setTimeout(() => { if (state.convo && !listening && !state.busy) startListening(true); }, 350);
}

function speak(text, opts) {
  stopTts();
  speakServer(text, () => { if (opts && opts.onend) opts.onend(); resumeListening(); });
}
if (window.speechSynthesis) {
  window.speechSynthesis.onvoiceschanged = () => { pickArabicVoice(); };
}

/* --------------------------------------------------- his own drawings ---- */
/* Tools he drives by hand. They live in localStorage, are drawn in their own
   colour, and are never sent to the analysis engine - the engine cannot read
   them, so they can never be mistaken for its own output. */

const UD_KEY = "ata.userDrawings.v1";
const UD_COLOR = "#ffd166";
const UD_SELECT = "#4f8cff";
let userDrawings = [];
let userTool = null;
let userShow = true;
let udDraft = null;
let udSelectedId = null;
let udDrag = null;

function udLoad() {
  try { userDrawings = JSON.parse(localStorage.getItem(UD_KEY) || "[]"); }
  catch (e) { userDrawings = []; }
  if (!Array.isArray(userDrawings)) userDrawings = [];
}

function udSave() {
  try { localStorage.setItem(UD_KEY, JSON.stringify(userDrawings)); } catch (e) {}
}

function udMine() {
  return userDrawings.filter((d) => !d.sym || d.sym === state.symbol);
}

function contractSize(sym) {
  if (sym === "XAUUSD") return 100;      // 100 oz per lot
  if (sym === "XAGUSD") return 5000;
  if (["US100", "US30", "SPX500"].includes(sym)) return 1;
  return 100000;                          // FX: 100k units
}

function moneyFor(sym, price, distance, lots) {
  let v = distance * contractSize(sym) * lots;
  if (sym === "USDJPY" || sym === "USDCAD") v = v / price;   // quote is not USD
  return v;
}

function initUserDrawings() {
  udLoad();
  buildDrawRail();
  overlay.addEventListener("pointerdown", udPointerDown);
  overlay.addEventListener("pointermove", udPointerMove);
  overlay.addEventListener("pointerup", udPointerUp);
  window.addEventListener("keydown", (e) => {
    if ((e.key === "Delete" || e.key === "Backspace") && udSelectedId) {
      userDrawings = userDrawings.filter((d) => d.id !== udSelectedId);
      udSelectedId = null; udSave(); scheduleRedraw();
    }
    if (e.key === "Escape") { setTool(null); udSelectedId = null; scheduleRedraw(); }
  });
  setTool(null);
}

function udPrompt(label, def, cb) {
  const host = $("chartHost");
  const box = document.createElement("div");
  box.className = "ud-prompt";
  box.innerHTML = `<label>${label}</label><input type="text" inputmode="decimal" /><button type="button">تم</button>`;
  host.appendChild(box);
  const input = box.querySelector("input");
  input.value = def;
  const done = (ok) => { const v = input.value; box.remove(); if (ok) cb(v); };
  box.querySelector("button").onclick = () => done(true);
  input.onkeydown = (e) => {
    if (e.key === "Enter") { e.preventDefault(); done(true); }
    if (e.key === "Escape") { e.preventDefault(); done(false); }
  };
  setTimeout(() => { input.focus(); input.select(); }, 20);
}

function setTool(t) {
  userTool = t;
  if (t !== "select") udSelectedId = null;
  overlay.style.pointerEvents = t ? "auto" : "none";
  overlay.style.cursor = t === "select" ? "default" : (t ? "crosshair" : "default");
  [...$("drawRail").querySelectorAll("button")].forEach((b) => {
    b.classList.toggle("on", !!t && b.dataset.tool === t);
  });
  scheduleRedraw();
}

function buildDrawRail() {
  $("drawRail").addEventListener("click", (ev) => {
    const btn = ev.target.closest("button");
    if (!btn) return;
    const t = btn.dataset.tool;
    if (t === "delete") {
      if (udSelectedId) {
        userDrawings = userDrawings.filter((d) => d.id !== udSelectedId);
        udSelectedId = null;
        udSave();
        scheduleRedraw();
      } else {
        addMessage("sys", "اختار رسمة الأول (أداة المؤشر) أو اكتب «امسح رسوماتي».");
        scrollChat(true);
      }
      return;
    }
    setTool(userTool === t ? null : t);
  });
}

function udHit(x, y, xOf, yOf) {
  const list = udMine();
  for (let i = list.length - 1; i >= 0; i--) {
    const d = list[i];
    const x1 = xOf(d.t1), y1 = yOf(d.p1);
    if (x1 == null || y1 == null) continue;
    if (d.type === "hline" && Math.abs(y - y1) < 7) return d;
    if (d.type === "text") {
      if (Math.abs(x - x1) < 60 && Math.abs(y - y1) < 14) return d;
      continue;
    }
    const x2 = xOf(d.t2), y2 = yOf(d.p2);
    if (x2 == null || y2 == null) continue;
    if (d.type === "rect") {
      const near = Math.abs(x - x1) < 7 || Math.abs(x - x2) < 7 || Math.abs(y - y1) < 7 || Math.abs(y - y2) < 7;
      const inside = x > Math.min(x1, x2) && x < Math.max(x1, x2) && y > Math.min(y1, y2) && y < Math.max(y1, y2);
      if (near || inside) return d;
    } else if (d.type === "trend" || d.type === "pos") {
      const dx = x2 - x1, dy = y2 - y1;
      const len = Math.hypot(dx, dy) || 1;
      const dist = Math.abs(dy * x - dx * y + x2 * y1 - y2 * x1) / len;
      if (dist < 8) return d;
      if (d.type === "pos") {
        const risk = Math.abs(d.p2 - d.p1);
        const target = d.p1 + (d.p2 < d.p1 ? 2 : -2) * risk;
        const yt = yOf(target);
        if (yt != null && Math.abs(y - yt) < 7) return d;
      }
    } else if (d.type === "fib") {
      for (const lvl of [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1]) {
        const yl = yOf(d.p1 + (d.p2 - d.p1) * lvl);
        if (yl != null && Math.abs(y - yl) < 6 && x > Math.min(x1, x2) - 40) return d;
      }
    }
  }
  return null;
}

function udCoords(ev) {
  const r = overlay.getBoundingClientRect();
  const x = ev.clientX - r.left;
  const y = ev.clientY - r.top;
  const t = chart.timeScale().coordinateToTime(x);
  const p = candleSeries.coordinateToPrice(y);
  return { x, y, t, p };
}

function udPointerDown(ev) {
  if (!userTool) return;
  ev.preventDefault();
  const c = udCoords(ev);
  if (c.t == null || c.p == null) return;

  if (userTool === "select") {
    const xOf = (t) => chart.timeScale().timeToCoordinate(t);
    const yOf = (p) => candleSeries.priceToCoordinate(p);
    const hit = udHit(c.x, c.y, xOf, yOf);
    udSelectedId = hit ? hit.id : null;
    if (hit) udDrag = { id: hit.id, x: c.x, y: c.y, t: c.t, p: c.p, orig: JSON.parse(JSON.stringify(hit)) };
    scheduleRedraw();
    return;
  }

  if (userTool === "text") {
    udPrompt("اكتب الملاحظة", "ملاحظة", (text) => {
      if (text) {
        userDrawings.push({ id: "ud" + Date.now(), type: "text", sym: state.symbol,
                            t1: c.t, p1: c.p, text: String(text).slice(0, 60), color: UD_COLOR });
        udSave();
      }
      setTool(null);
      scheduleRedraw();
    });
    return;
  }

  udDraft = { id: "ud" + Date.now(), type: userTool, sym: state.symbol,
              t1: c.t, p1: c.p, t2: c.t, p2: c.p, color: UD_COLOR };
  scheduleRedraw();
}

function udPointerMove(ev) {
  if (udDrag) {
    const c = udCoords(ev);
    const d = userDrawings.find((x) => x.id === udDrag.id);
    if (!d || c.t == null || c.p == null) return;
    const dt = c.t - udDrag.t;
    const dp = c.p - udDrag.p;
    d.t1 = udDrag.orig.t1 + dt; d.p1 = udDrag.orig.p1 + dp;
    if (d.t2 != null) { d.t2 = udDrag.orig.t2 + dt; d.p2 = udDrag.orig.p2 + dp; }
    scheduleRedraw();
    return;
  }
  if (!udDraft) return;
  const c = udCoords(ev);
  if (c.t == null || c.p == null) return;
  udDraft.t2 = c.t;
  udDraft.p2 = c.p;
  scheduleRedraw();
}

function udPointerUp(ev) {
  if (udDrag) { udSave(); udDrag = null; return; }
  if (!udDraft) return;
  const d = udDraft;
  udDraft = null;
  const xOf = (t) => chart.timeScale().timeToCoordinate(t);
  const yOf = (p) => candleSeries.priceToCoordinate(p);
  const x1 = xOf(d.t1), y1 = yOf(d.p1), x2 = xOf(d.t2), y2 = yOf(d.p2);
  const moved = (x1 != null && x2 != null) ? Math.hypot(x2 - x1, (y2 || 0) - (y1 || 0)) : 0;
  if (d.type !== "hline" && moved < 6) { scheduleRedraw(); setTool(null); return; }
  const finish = (lots) => {
    d.lots = isFinite(lots) && lots > 0 ? lots : 0.01;
    userDrawings.push(d);
    udSave();
    setTool(null);
    scheduleRedraw();
  };
  if (d.type === "pos") {
    udPrompt("اللوت", "0.01", (v) => finish(parseFloat(v)));
  } else {
    finish(0.01);
  }
}

function drawUserLayer(xOf, yOf, rightEdge) {
  const list = udMine();
  ctx.save();
  ctx.font = "600 10px Cairo, system-ui, sans-serif";
  list.forEach((d) => {
    const sel = d.id === udSelectedId;
    const col = sel ? UD_SELECT : UD_COLOR;
    const x1 = xOf(d.t1), y1 = yOf(d.p1);
    if (y1 == null) return;
    ctx.strokeStyle = col;
    ctx.fillStyle = rgba(col, 0.12);
    ctx.lineWidth = sel ? 2 : 1.3;
    ctx.setLineDash([]);

    if (d.type === "hline") {
      ctx.beginPath(); ctx.moveTo(0, y1); ctx.lineTo(rightEdge, y1); ctx.stroke();
      udTag(rightEdge, y1, (d.p1).toFixed(state.analysis ? state.analysis.digits : 2), col);
    } else if (d.type === "text") {
      const x = x1 == null ? 40 : x1;
      ctx.font = "600 11px Cairo, system-ui, sans-serif";
      const tw = ctx.measureText(d.text).width + 12;
      ctx.fillStyle = rgba(col, 0.18); roundRect(ctx, x, y1 - 10, tw, 18, 5); ctx.fill();
      ctx.strokeStyle = col; ctx.stroke();
      ctx.fillStyle = col; ctx.textAlign = "left";
      ctx.fillText(d.text, x + 6, y1 + 3);
    } else {
      const x2 = xOf(d.t2), y2 = yOf(d.p2);
      if (x2 == null || y2 == null) return;
      if (d.type === "rect") {
        ctx.fillStyle = rgba(col, 0.10);
        ctx.beginPath();
        ctx.rect(Math.min(x1, x2), Math.min(y1, y2), Math.abs(x2 - x1), Math.abs(y2 - y1));
        ctx.fill(); ctx.stroke();
      } else if (d.type === "trend") {
        ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2);
        const slope = (y2 - y1) / ((x2 - x1) || 1);
        ctx.lineTo(rightEdge, y2 + slope * (rightEdge - x2));
        ctx.stroke();
      } else if (d.type === "fib") {
        const dg = state.analysis ? state.analysis.digits : 2;
        [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1].forEach((lvl) => {
          const price = d.p1 + (d.p2 - d.p1) * lvl;
          const y = yOf(price);
          if (y == null) return;
          ctx.strokeStyle = rgba(col, lvl === 0.618 ? 0.95 : 0.5);
          ctx.setLineDash(lvl === 0 ? [] : [4, 3]);
          ctx.beginPath(); ctx.moveTo(Math.min(x1, x2), y); ctx.lineTo(rightEdge, y); ctx.stroke();
          ctx.setLineDash([]);
          ctx.fillStyle = rgba(col, 0.95); ctx.textAlign = "right";
          ctx.fillText(`${(lvl * 100).toFixed(1)}%  ${price.toFixed(dg)}`, rightEdge - 4, y - 3);
        });
      } else if (d.type === "pos") {
        const dg = state.analysis ? state.analysis.digits : 2;
        const buy = d.p2 < d.p1;
        const risk = Math.abs(d.p1 - d.p2);
        const target = d.p1 + (buy ? 2 : -2) * risk;
        const yt = yOf(target), ye = yOf(d.p1), ys = yOf(d.p2);
        const xl = Math.min(x1, x2);
        if (ye != null && ys != null && yt != null) {
          ctx.fillStyle = rgba(markupInk(), 0.06);
          ctx.fillRect(xl, Math.min(ye, ys), Math.max(40, rightEdge - xl), Math.abs(ys - ye));
          ctx.fillStyle = rgba(markupInk(), 0.10);
          ctx.fillRect(xl, Math.min(ye, yt), Math.max(40, rightEdge - xl), Math.abs(yt - ye));
          [[d.p1, "دخول", markupInk(), []], [d.p2, "استوب", markupInk(), [4, 3]], [target, "هدف", markupInk(), [1, 3]]].forEach(([price, label, c2, dash]) => {
            const y = yOf(price);
            if (y == null) return;
            ctx.strokeStyle = c2; ctx.lineWidth = 1.4; ctx.setLineDash(dash);
            ctx.beginPath(); ctx.moveTo(xl, y); ctx.lineTo(rightEdge, y); ctx.stroke();
            ctx.fillStyle = c2; ctx.textAlign = "right";
            // every line keeps its own number, even the ones he drew by hand
            ctx.fillText(`${label} ${Number(price).toFixed(dg)}`, rightEdge - 4, y - 3);
          });
          ctx.setLineDash([]);
          const lots = d.lots || 0.01;
          const riskMoney = moneyFor(state.symbol, d.p1, risk, lots);
          const rewardMoney = moneyFor(state.symbol, d.p1, Math.abs(target - d.p1), lots);
          const info = `${buy ? "شراء" : "بيع"} ${lots} لوت · مخاطرة ${riskMoney.toFixed(2)}$ · ربح ${rewardMoney.toFixed(2)}$`;
          ctx.font = "700 11px Cairo, system-ui, sans-serif";
          const tw = ctx.measureText(info).width + 12;
          const by = Math.min(ye, ys, yt) - 22;
          ctx.fillStyle = "rgba(13,17,25,.92)"; roundRect(ctx, xl, by, tw, 18, 5); ctx.fill();
          ctx.strokeStyle = rgba(col, 0.6); ctx.stroke();
          ctx.fillStyle = col; ctx.textAlign = "left";
          ctx.fillText(info, xl + 6, by + 13);
          ctx.font = "600 10px Cairo, system-ui, sans-serif";
        }
      }
    }
  });
  ctx.restore();

  function udTag(x, y, text, col) {
    ctx.font = "600 10px Cairo, system-ui, sans-serif";
    const tw = ctx.measureText(text).width + 8;
    ctx.fillStyle = rgba(col, 0.18); roundRect(ctx, x - tw, y - 8, tw, 15, 4); ctx.fill();
    ctx.strokeStyle = rgba(col, 0.6); ctx.stroke();
    ctx.fillStyle = col; ctx.textAlign = "center";
    ctx.fillText(text, x - tw / 2, y + 3);
  }
}

/* -------------------------------------------------------------------- pwa */
let refreshTimer = null;

function startAutoRefresh() {
  if (refreshTimer) clearInterval(refreshTimer);
  refreshTimer = setInterval(quietRefresh, 90000);
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") quietRefresh();
  });
}

async function quietRefresh() {
  if (state.busy || document.visibilityState !== "visible" || !state.analysis) return;
  try {
    const res = await fetch(`/api/analyze?symbol=${encodeURIComponent(state.symbol)}&tf=${encodeURIComponent(state.tf)}`);
    const data = await res.json();
    if (data && !data.error) {
      applyAnalysis(data, { keepView: true });
      $("assistantSub").textContent = "آخر تحديث " + new Date().toLocaleTimeString("ar-EG", { hour: "2-digit", minute: "2-digit" });
    }
  } catch (e) { /* a failed refresh leaves the last good chart in place */ }
}

function registerServiceWorker() {
  if (!("serviceWorker" in navigator)) return;
  navigator.serviceWorker.register("/sw.js").catch(() => {});
  // a new bundle takes over -> reload once so he never runs yesterday's code
  let reloading = false;
  navigator.serviceWorker.addEventListener("controllerchange", () => {
    if (reloading) return;
    reloading = true;
    location.reload();
  });
}

window.addEventListener("load", () => {
  if (window.speechSynthesis) window.speechSynthesis.getVoices();
});

boot();

/* a debug hook, only on ?debug=1: the chart state is module-scoped, so a probe
   needs one door into it to answer why a drawing is not on screen */
if (new URLSearchParams(location.search).get("debug") === "1") {
  window.__dbg = () => {
    const a = state.analysis || {};
    const ds = a.drawings || [];
    const byKind = {};
    ds.forEach((d) => { const k = d.kind + "/" + (d.subtype || "-") + "/" + (d.module || "-"); byKind[k] = (byKind[k] || 0) + 1; });
    return {
      tf: a.tf, drawings: ds.length, byKind,
      hiddenModules: Array.from(state.hiddenModules || []),
      hiddenDrawings: (state.hiddenDrawings && state.hiddenDrawings.size) || 0,
      lastCandle: ((a.candles || []).slice(-1)[0] || {}).t,
      breaks: ds.filter((d) => d.subtype === "bos" || d.subtype === "choch").slice(-4)
        .map((d) => ({ kind: d.kind, minor: !!d.minor, status: d.status, t_from: d.t_from, t_to: d.t_to, price: d.price_from })),
    };
  };
}
