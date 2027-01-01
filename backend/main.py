"""FastAPI application: data, analysis, chat, backtest, paper trading, UI."""
from __future__ import annotations

import os
import re
import traceback
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .backtest import engine as backtest_engine
from .backtest import store as journal
from .data import provider, symbols
from .engine import commands, intent_llm, ladder, narrator, orchestrator, selftest, strategies

APP_VERSION = "0.1.0"
FRONTEND_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend")

app = FastAPI(title="AI Trading Analyst", version=APP_VERSION,
              description="محلل تداول بالعربي: شارت حقيقي + محرك ICT/SMC + مساعد صوتي")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def _startup() -> None:
    journal.init()
    provider.seed_cache()


@app.get("/api/debug/sources")
def debug_sources() -> Dict[str, Any]:
    """Which upstream feeds answer from this host. Read-only diagnostics."""
    import httpx as _httpx
    tests = {
        "yahoo_q1": "https://query1.finance.yahoo.com/v8/finance/chart/GC=F?interval=15m&range=5d&events=div%2Csplits",
        "yahoo_q2": "https://query2.finance.yahoo.com/v8/finance/chart/GC=F?interval=15m&range=5d&events=div%2Csplits",
        "stooq": "https://stooq.com/q/d/l/?s=xauusd&i=d",
        "frankfurter": "https://api.frankfurter.app/latest?from=EUR&to=USD",
        "coingecko": "https://api.coingecko.com/api/v3/ping",
        "binance": "https://api.binance.com/api/v3/ping",
        "twelvedata": "https://api.twelvedata.com/time_series?symbol=XAU/USD&interval=15min&outputsize=5&apikey=demo",
    }
    out: Dict[str, Any] = {}
    for name, url in tests.items():
        try:
            r = _httpx.get(url, timeout=12.0, follow_redirects=True,
                           headers={"User-Agent": provider.UA, "Accept": "application/json,text/csv,*/*"})
            out[name] = {"status": r.status_code, "bytes": len(r.content),
                         "head": r.text[:60].replace(chr(10), " ")}
        except Exception as exc:  # noqa: BLE001
            out[name] = {"error": type(exc).__name__}
    return {"from": "render" if os.environ.get("RENDER") else "local", "tests": out}


def _err(message: str, status: int = 502) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": True, "message_ar": message})


@app.get("/api/health")
def health() -> Dict[str, Any]:
    return {"ok": True, "version": APP_VERSION, "provider": "Yahoo Finance",
            "demo_fallback": True, "modules": orchestrator.MODULES}


@app.get("/api/instruments")
def instruments() -> Dict[str, Any]:
    return {"instruments": symbols.INSTRUMENTS,
            "timeframes": [{"tf": k, "ar": v} for k, v in
                           [("1m", "١ دقيقة"), ("5m", "٥ دقايق"), ("15m", "١٥ دقيقة"), ("30m", "٣٠ دقيقة"),
                            ("1h", "ساعة"), ("4h", "٤ ساعات"), ("1d", "يومي"), ("1wk", "أسبوعي")]]}


@app.get("/api/candles")
def candles(symbol: str = Query("XAUUSD"), tf: str = Query("15m"), limit: int = Query(600, le=3000)):
    inst = symbols.get(symbol)
    try:
        got = provider.fetch(inst["symbol"], tf)
    except Exception as exc:  # noqa: BLE001
        return _err(str(exc))
    data = got["candles"][-limit:]
    last = data[-1] if data else None
    prev = data[-2] if len(data) > 1 else None
    change = (last["c"] - prev["c"]) / prev["c"] * 100 if last and prev and prev["c"] else None
    return {"symbol": inst["symbol"], "name_ar": inst["name_ar"], "tf": tf,
            "candles": data, "source": got["source"], "digits": inst["digits"],
            "price": last["c"] if last else None, "change_pct": change}


@app.get("/api/analyze")
def analyze(symbol: str = Query("XAUUSD"), tf: str = Query("15m"),
            modules: Optional[str] = Query(None, description="comma separated module keys"),
            frames: Optional[str] = Query(None, description="comma separated extra timeframes to draw"),
            allow_demo: bool = Query(True)):
    inst = symbols.get(symbol)
    enabled = [m.strip() for m in modules.split(",") if m.strip()] if modules else None
    extra_frames = [f.strip() for f in frames.split(",") if f.strip()] if frames else []
    try:
        data, source, warnings = provider.fetch_bundle(inst["symbol"], tf,
                                                       orchestrator.MTF_FRAMES + extra_frames,
                                                       allow_demo=allow_demo)
        result = orchestrator.analyze(inst["symbol"], inst["name_ar"], tf, data, source,
                                      enabled_modules=enabled)
        if extra_frames:
            result = _add_frames(result, inst, data, source, tf, extra_frames, enabled)
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        return _err(str(exc))
    result["warnings"] = warnings + result.get("warnings", [])
    result["summary_ar"] = narrator.summary(result)
    result["mtf_text_ar"] = narrator.mtf_text(result)
    result["label_ar"] = inst["label_ar"]
    result["source"] = source
    return result


def _add_frames(result: Dict[str, Any], inst: Dict[str, Any], data: Dict[str, Any],
                source: Dict[str, Any], tf: str, frames: List[str],
                enabled: Optional[List[str]]) -> Dict[str, Any]:
    """Draw the requested extra frames on the same chart, capped so it stays readable."""
    added: List[str] = []
    for frame in frames:
        if frame == tf or not data.get(frame):
            continue
        try:
            other = orchestrator.analyze(inst["symbol"], inst["name_ar"], frame, data, source,
                                         enabled_modules=enabled)
        except Exception:  # noqa: BLE001 - one thin frame must not kill the analysis
            continue
        picked = [d for d in other["drawings"] if d["module"] in ("orderblocks", "fvg", "liquidity", "sr")][:10]
        for d in picked:
            d["id"] = "%s@%s" % (d["id"], frame)
            d["from_frame"] = frame
        result["drawings"].extend(picked)
        added.append(frame)
    result["frames_drawn"] = [tf] + added
    # three frames of zones is three times the clutter: prune the merged set again
    result["drawings"] = orchestrator.finalize(result["drawings"], result["price"],
                                               int(result["candles"][-1]["t"]))
    return result


TF_RANK = {"1m": 1, "5m": 2, "15m": 3, "30m": 4, "1h": 5, "4h": 6, "1d": 7, "1wk": 8}


def _walk_frames(entry_tf: str, wanted: List[str]) -> List[str]:
    """Top-down, the way an ICT analyst reads: big frame first, entry last.

    One frame is not a walk. When he asks for a single low timeframe the walk
    still starts on the 4h, because that is where the bias comes from.
    """
    frames = [f for f in dict.fromkeys(list(wanted) + [entry_tf]) if f in TF_RANK]
    if not frames:
        frames = [entry_tf]
    top = max(frames, key=lambda f: TF_RANK[f])
    if TF_RANK[top] < TF_RANK["4h"]:
        frames.append("4h")
    frames = list(dict.fromkeys(frames))
    frames.sort(key=lambda f: TF_RANK[f], reverse=True)
    if entry_tf in frames:
        frames.remove(entry_tf)
    # three higher frames and then the entry: truncating after the entry was
    # appended used to cut the entry off the end of the walk entirely
    return frames[:3] + [entry_tf]


def _ensure_marks(a: Dict[str, Any], is_entry: bool) -> Dict[str, Any]:
    """A frame in the walk must have at least one thing to point at.

    A frame that draws nothing is a step he cannot see, and the old walk simply
    dropped it. The ladder cannot drop a rung: when the prune leaves the frame
    empty, put its own swing levels back, because those are real prices from
    that frame's candles.
    """
    if a.get("drawings"):
        return a
    st = a.get("structure") or {}
    candles = a.get("candles") or []
    last_t = int(candles[-1]["t"]) if candles else 0
    digits = int(a.get("digits") or 2)
    marks: List[Dict[str, Any]] = []
    for key, sub, label, color in (("last_swing_high", "swing_high", "قمة", "#e74c3c"),
                                   ("last_swing_low", "swing_low", "قاع", "#2ecc71")):
        swing = st.get(key) or {}
        price = swing.get("price")
        if price is None:
            continue
        marks.append({
            "id": "fallback-%s-%s" % (sub, a.get("tf")),
            "kind": "level", "module": "structure", "subtype": sub,
            "direction": "bear" if sub == "swing_high" else "bull",
            "name_ar": "آخر %s على الفريم" % label, "name_en": sub, "tf": a.get("tf"),
            "t_from": int(swing.get("t") or last_t), "t_to": last_t,
            "price_from": round(float(price), digits), "price_to": round(float(price), digits),
            "status": "active", "color": color, "label": label,
            "reason_ar": "آخر %s مؤكدة على فريم %s، وهي المرجع اللي الهيكل بيتقاس منه" % (label, a.get("tf")),
        })
    a["drawings"] = marks
    return a


def _week_words(message: str) -> bool:
    """He asked about the new week: the answer has to carry the weekend gap."""
    text = (message or "")
    keys = ("الأسبوع الجديد", "الاسبوع الجديد", "بداية الأسبوع", "بدايه الاسبوع",
            "قبل بداية الأسبوع", "بداية الاسبوع", "الأسبوع القادم", "الاسبوع القادم")
    return any(k in text for k in keys)


def _entry_reply(r: Dict[str, Any]) -> str:
    """«وريني الدخول»: the trade lines only, no essay."""
    d = int(r.get("digits") or 2)

    def f(v: Any) -> str:
        if v is None:
            return "—"
        return ("{:,.%df}" % d).format(float(v))

    e = r.get("entry") or {}
    lines: List[str] = []
    if r.get("direction_ar"):
        lines.append("الاتجاه %s." % r["direction_ar"])
    if e.get("kind") == "zone" and e.get("from") is not None and e.get("to") is not None \
            and e["from"] != e["to"]:
        lines.append("منطقة الدخول (%s): بين %s و %s%s."
                     % (e.get("name_ar") or "منطقة", f(e["from"]), f(e["to"]),
                        " شرطية" if e.get("conditional") else ""))
    elif e.get("trigger") is not None or e.get("from") is not None:
        lines.append("الدخول: %s عند %s%s."
                     % (e.get("name_ar") or "مستوى", f(e.get("trigger") if e.get("trigger") is not None else e.get("from")),
                        " شرطي" if e.get("conditional") else ""))
    else:
        lines.append("مفيش منطقة دخول صالحة على الفريم ده دلوقتي.")
    inv = (r.get("invalidation") or {})
    if inv.get("price") is not None:
        lines.append("الإبطال: " + (inv.get("note_ar") or ""))
    tg = r.get("targets") or []
    if tg:
        lines.append("الأهداف: " + "، ".join(
            "%s عند %s" % (t.get("name_ar") or "سيولة", f(t.get("price"))) for t in tg) + ".")
    if r.get("rr"):
        lines.append("هدف/خطر %sR." % r["rr"])
    if r.get("setup_ar"):
        lines.append(r["setup_ar"])
    return "\n".join(lines)


def _breaks_visible(a: Dict[str, Any]) -> Dict[str, Any]:
    """A break whose swing sits outside the loaded window must still be readable.

    The engine draws a break as a diagonal from the broken swing to the candle
    that broke it. When that swing is older than the candles on screen the line
    lands off-canvas and the label disappears with it, which is exactly the
    «مش شايف BOS على الموجات» complaint. In that case the break is drawn as a
    horizontal line at the broken level, from the left edge of the window to the
    breaking candle, which is how it is read on a chart anyway.
    """
    candles = a.get("candles") or []
    if not candles:
        return a
    t0 = int(candles[0]["t"])
    for d in a.get("drawings") or []:
        if d.get("subtype") not in ("bos", "choch"):
            continue
        t_from = d.get("t_from")
        if d.get("kind") != "trendline" or t_from is None or int(t_from) >= t0:
            continue
        level = (d.get("p1") or {}).get("price", d.get("price_from"))
        d["kind"] = "level"
        d["t_from"] = t0
        d["price_from"] = level
        d["price_to"] = level
        d["reason_ar"] = (d.get("reason_ar") or "") + " (الموجة اللي اتكسرت قبل المدى المعروض، فالخط مرسوم عند المستوى المكسور)"
    return a


def _walk_prune(a: Dict[str, Any], is_entry: bool) -> Dict[str, Any]:
    """One frame, one story, at the depth that frame deserves.

    The higher frames carry the whole story of that frame, not a highlight: the
    swing path with every HH/HL/LH/LL, every break it can fit (up and down), the
    strong blocks and gaps, the liquidity, the volume profile and the support
    and resistance with their prices. The entry frame keeps the full engine
    output, because that is where the trade is.
    """
    if is_entry:
        # the entry frame is where he acts: it carries the whole set, already
        # de-duplicated by finalize, instead of a handful of highlights
        return a
    price = a.get("price") or 0
    tf = a.get("tf") or ""
    drawings = a.get("drawings") or []
    mid = lambda d: ((d.get("price_from") or 0) + (d.get("price_to") or d.get("price_from") or 0)) / 2
    keep: List[Dict[str, Any]] = []

    def pick(subtypes: List[str], newest: bool = False, n: int = 1) -> None:
        cand = [d for d in drawings if d.get("subtype") in subtypes and d not in keep]
        if not cand:
            return
        if newest:
            cand.sort(key=lambda d: d.get("t_from") or 0, reverse=True)
        else:
            cand.sort(key=lambda d: abs(mid(d) - price))
        keep.extend(cand[:n])

    # the swing path is structure, not decoration: it is what carries the
    # HH/HL/LH/LL labels on every leg
    pick(["zigzag"])
    # every break the frame can fit, newest first, both directions
    brk = [d for d in drawings if d.get("module") == "structure"
           and d.get("kind") in ("level", "trendline") and d.get("subtype") in ("bos", "choch")]
    brk.sort(key=lambda d: (d.get("t_to") or d.get("t_from") or 0), reverse=True)
    # he asked for every break on the frame, not a highlight: the frame is a
    # structure map, and a map that hides half its turns is a wrong map
    keep.extend(brk)
    # a breaker or a mitigation block is still "the strong block" on that frame
    pick(["ob", "breaker", "mitigation"], n=2 if tf == "1h" else 1)
    pick(["po"])
    pick(["fvg", "ifvg"], n=2 if tf == "1h" else 1)
    pick(["bsl", "ssl"])
    pick(["sweep"], n=2 if tf == "1h" else 1)
    # support and resistance with their prices are the levels he asked about
    pick(["support", "resistance"], n=2)
    pick(["equilibrium"])
    pick(["vah", "poc", "val"], n=3)
    a["drawings"] = keep
    return a


class ChatIn(BaseModel):
    message: str
    symbol: str = "XAUUSD"
    tf: str = "15m"


def _apply_model_intent(parsed: Dict[str, Any], body: "ChatIn") -> Dict[str, Any]:
    """Let the free-model chain steer the order when it answers and validates."""
    llm = intent_llm.understand(body.message)
    if not llm.get("intent"):
        parsed["intent_source"] = "rules"
        parsed["model_note_ar"] = llm.get("note_ar")
        st = intent_llm.status()["providers"]
        parsed["model_configured"] = any(p.get("configured") for p in st.values())
        tried = llm.get("tried") or []
        if any(str(t).endswith(":cap") for t in tried):
            parsed["model_reason_ar"] = "الحد اليومي خلص"
        elif any(":http" in str(t) or ":error" in str(t) for t in tried):
            parsed["model_reason_ar"] = "الخدمة مش بترد"
        return parsed
    action = llm["intent"]
    parsed["intent_source"] = llm.get("provider") or "model"
    if action in ("clear", "hide"):
        parsed["intent"] = action
    elif action == "explain":
        parsed["intent"] = "explain"
    elif action in ("signal", "compare", "show_module"):
        parsed["intent"] = action
    if llm.get("frames"):
        parsed["frames"] = llm["frames"]
        parsed["tf"] = llm["frames"][0]
        parsed["tf_changed"] = llm["frames"][0] != body.tf
    if llm.get("modules"):
        parsed["modules"] = llm["modules"]
        parsed["module"] = llm["modules"][0]
    sym = llm.get("symbol")
    if sym and sym in symbols.BY_SYMBOL:
        parsed["symbol"] = sym
        parsed["symbol_changed"] = sym != body.symbol
    if llm.get("understood_ar"):
        said = re.sub(r"^\s*فهمت\s*[:،]?\s*", "", llm["understood_ar"]).strip()
        parsed["understood_ar"] = "فهمت: " + said
    return parsed


# ---------------------------------------------------------------- voice out
# The device voice is a lottery: Chrome on desktop often ships no Arabic voice
# at all, and the phones differ. A free Microsoft Edge voice speaks Egyptian
# Arabic properly and needs no key, so the server does the talking and the
# browser only plays the file. If this fails, the page falls back to its own
# speechSynthesis, and then to text.
TTS_VOICE = os.environ.get("TTS_VOICE", "ar-EG-SalmaNeural")
TTS_FALLBACK_VOICE = os.environ.get("TTS_FALLBACK_VOICE", "ar-SA-ZariyahNeural")
TTS_DIR = os.path.join(os.environ.get("DATA_DIR", "/tmp/ai-trading-analyst"), "tts")


@app.get("/api/tts")
def tts(text: str = Query(..., min_length=1, max_length=400)) -> Any:
    """Arabic speech for one short line. Cached on disk by the text itself."""
    import hashlib

    clean = re.sub(r"[*#_]", "", text).strip()
    if not clean:
        raise HTTPException(status_code=400, detail="empty")
    key = hashlib.sha1((TTS_VOICE + "|" + clean).encode("utf-8")).hexdigest()[:24]
    os.makedirs(TTS_DIR, exist_ok=True)
    path = os.path.join(TTS_DIR, key + ".mp3")
    if not os.path.exists(path) or os.path.getsize(path) < 512:
        try:
            import asyncio

            import edge_tts

            async def _save(voice: str, out: str) -> None:
                await edge_tts.Communicate(clean, voice).save(out)

            try:
                asyncio.run(_save(TTS_VOICE, path))
            except Exception:
                asyncio.run(_save(TTS_FALLBACK_VOICE, path))
        except Exception:
            raise HTTPException(status_code=503, detail="tts unavailable")
    return FileResponse(path, media_type="audio/mpeg",
                        headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/intent/status")
def intent_status() -> Dict[str, Any]:
    """Which free providers are configured and how much of today's cap is used."""
    return intent_llm.status()


class IntentIn(BaseModel):
    message: str


@app.post("/api/intent")
def intent_preview(body: IntentIn) -> Dict[str, Any]:
    """Read a sentence without touching the chart: what did the layer understand?"""
    llm = intent_llm.understand(body.message)
    rules = commands.parse(body.message, "XAUUSD", "15m")
    return {"model": llm, "rules": {"intent": rules.get("intent"), "frames": rules.get("frames"),
                                    "modules": rules.get("modules"), "symbol": rules.get("symbol"),
                                    "understood_ar": rules.get("understood_ar")}}


@app.get("/api/modules")
def modules_check(symbol: str = Query("XAUUSD"), tf: str = Query("15m")) -> Any:
    """Every analysis module answering for itself, with its rule and its numbers."""
    inst = symbols.get(symbol)
    try:
        data, source, warnings = provider.fetch_bundle(inst["symbol"], tf, orchestrator.MTF_FRAMES)
        a = orchestrator.analyze(inst["symbol"], inst["name_ar"], tf, data, source)
    except Exception as exc:  # noqa: BLE001
        return _err(str(exc))
    out = selftest.run(a)
    out["source"] = source
    out["warnings"] = warnings + (a.get("warnings") or [])
    return out


@app.post("/api/chat")
def chat(body: ChatIn) -> Any:
    inst = symbols.get(body.symbol)
    parsed = commands.parse(body.message, inst["symbol"], body.tf)
    # a sentence he says on purpose («وريني الدخول»، «كمّل»، «افحص الوحدات») is not
    # up for a model to reinterpret: the model may steer the layer order, never
    # turn a direct request into a different one
    rules_intent = parsed["intent"]
    parsed = _apply_model_intent(parsed, body)
    if rules_intent in ("show_entry", "continue", "modules", "clear", "empty"):
        parsed["intent"] = rules_intent
    target_symbol = symbols.get(parsed["symbol"])
    tf = parsed["tf"]

    # which strategy did he name? The model may name one; his own words are the
    # fallback. A name we do not have is answered honestly, never swapped.
    named = strategies.detect(body.message)
    asked = (parsed.get("strategy") or "").strip()
    if asked:
        res = strategies.resolve(asked)
        if res["known"]:
            named = res["strategy"]
        elif not named:
            return {"reply_ar": strategies.unknown_reply(res), "intent": "strategy_unknown",
                    "strategy": None, "strategy_known": False, "symbol": target_symbol["symbol"],
                    "tf": tf, "action": {"type": "none", "symbol": target_symbol["symbol"], "tf": tf}}
    if not named:
        unknown = strategies.detect_unknown(body.message)
        if unknown:
            res = strategies.resolve(unknown)
            return {"reply_ar": strategies.unknown_reply(res), "intent": "strategy_unknown",
                    "strategy": None, "strategy_known": False, "symbol": target_symbol["symbol"],
                    "tf": tf, "action": {"type": "none", "symbol": target_symbol["symbol"], "tf": tf}}
    if named:
        parsed["strategy"] = named["key"]
        parsed["modules"] = list(dict.fromkeys((parsed.get("modules") or []) + named["modules"]))

    if parsed["intent"] == "empty":
        return {"reply_ar": "اكتب أو قول طلبك: «حلل الذهب»، «قارن الفريمات»، «امسح الرسومات».",
                "intent": "empty", "symbol": inst["symbol"], "tf": tf}

    if parsed["intent"] == "clear":
        return {"reply_ar": parsed["reply_ar"], "intent": "clear", "symbol": inst["symbol"],
                "tf": tf, "action": {"type": "clear"}}

    wanted_frames = parsed.get("frames") or [tf]
    intent = parsed["intent"]
    # The ladder is the product: 4h says which way, 1h says where, 15m says when.
    # A request that names one frame gets that frame; everything else walks the
    # three, always in that order, always ending on the entry frame.
    named_frames = [f for f in wanted_frames if f in TF_RANK]
    explicit_frames = bool(parsed.get("frames"))
    ladder_mode = (len(named_frames) >= 2) or (
        intent in ("analyze", "compare", "continue", "show_entry") and not explicit_frames)
    if ladder_mode:
        tf = "15m"
    elif named_frames:
        tf = min(named_frames, key=lambda f: TF_RANK[f])
    parsed["tf"] = tf
    walk_frames = list(ladder.LADDER) if ladder_mode else _walk_frames(tf, wanted_frames)
    try:
        data, source, warnings = provider.fetch_bundle(target_symbol["symbol"], tf,
                                                       orchestrator.MTF_FRAMES + walk_frames)
        # "hide the gaps" is the frame without the gaps, not the gaps alone
        mods_req = parsed.get("modules") or None
        if intent == "hide" and mods_req:
            drop = set(mods_req)
            mods_req = [m for m in orchestrator.MODULES if m not in drop]
        result = orchestrator.analyze(target_symbol["symbol"], target_symbol["name_ar"], tf, data, source,
                                      enabled_modules=mods_req)
        if len(wanted_frames) > 1:
            result = _add_frames(result, target_symbol, data, source, tf, wanted_frames, mods_req)
    except Exception as exc:  # noqa: BLE001
        traceback.print_exc()
        return _err("مش قادر أجيب بيانات %s دلوقتي: %s" % (target_symbol["name_ar"], exc))

    walk: List[Dict[str, Any]] = []
    per_frame: Dict[str, Dict[str, Any]] = {}
    try:
        for f in walk_frames:
            if f == tf:
                sub = result
            else:
                if TF_RANK.get(f, 0) > TF_RANK.get(tf, 0):
                    # higher frames answer direction and location: structure, the
                    # blocks and gaps, liquidity, premium/discount, sessions, and
                    # support/resistance with their prices
                    mods = ["structure", "orderblocks", "fvg", "liquidity", "ranges", "sessions", "sr"]
                else:
                    # the entry frame always runs the full engine: a walk that
                    # loses its order blocks because a model named one module
                    # would have nothing to point at
                    mods = None
                sub = orchestrator.analyze(target_symbol["symbol"], target_symbol["name_ar"], f, data, source,
                                           enabled_modules=mods)
            _walk_prune(sub, f == tf)
            _ensure_marks(sub, f == tf)
            _breaks_visible(sub)
            per_frame[f] = sub
            walk.append({"tf": f, "tf_ar": narrator.tf_ar(f), "is_entry": f == tf,
                         "narration_ar": narrator.frame_line(sub, is_entry=(f == tf)),
                         "analysis": sub})
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        walk = []
    if walk and not any(step.get("is_entry") for step in walk):
        # never ship a walk that cannot land: the entry frame is the whole point
        print("[walk] BUG: no entry step for tf=%s frames=%s" % (tf, wanted_frames), flush=True)
        walk = []

    result["warnings"] = warnings + result.get("warnings", [])
    result["label_ar"] = target_symbol["label_ar"]
    result["source"] = source
    result["strategy"] = (named or {}).get("key")
    result["strategy_ar"] = (named or {}).get("name_ar")

    # the one report the ladder exists to produce
    report: Optional[Dict[str, Any]] = None
    if ladder_mode:
        try:
            report = ladder.build({f: per_frame[f] for f in ladder.LADDER if f in per_frame},
                                  entry_tf=tf, week_context=_week_words(body.message))
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            report = None
        if report and report.get("ok"):
            result["report"] = report
        else:
            report = None

    intent = parsed["intent"]
    # «وريني الدخول» is a question about the read that is already on the chart:
    # walking the three frames again would make him sit through a rerun to hear
    # numbers he asked for in one line
    if intent == "show_entry" and walk:
        walk = [step for step in walk if step.get("is_entry")] or walk
    if report and intent in ("analyze", "compare"):
        reply = report["text_ar"]
    elif report and intent == "continue":
        reply = "ماشي، بكمّل من نفس التحليل.\n" + report["text_ar"]
    elif report and intent == "show_entry":
        reply = _entry_reply(report)
    elif intent == "modules":
        test = selftest.run(result)
        result["modules_test"] = test
        reply = selftest.text(test)
    elif intent == "signal":
        reply = narrator.signal_text(result.get("signal") or {}, result)
    elif intent == "compare":
        reply = narrator.mtf_text(result)
    elif intent == "explain":
        reply = narrator.explain_drawing(result, parsed["drawing_id"]) if parsed.get("drawing_id") else narrator.explain_all(result)
    elif intent == "show_module":
        reply = narrator.zones_text(result, parsed["module"] or "orderblocks")
    else:
        reply = narrator.summary(result)

    # a silent downgrade is a lie by omission: say the model is out, in his language,
    # and say the read itself is still the real engine
    if parsed.get("intent_source") == "rules" and parsed.get("model_configured"):
        note = ("الموديل الذكي مش متاح دلوقتي (%s) — فهمت طلبك بالقواعد الثابتة، "
                "والتحليل والرسومات زي ما هي." % (parsed.get("model_reason_ar") or "الخدمة واقفة أو الحد اليومي خلص"))
        reply = note + "\n" + reply

    if len(wanted_frames) > 1 and parsed.get("understood_ar"):
        reply = parsed["understood_ar"] + "\n" + reply
    result["summary_ar"] = reply
    return {
        "reply_ar": reply,
        "understood_ar": parsed.get("understood_ar"),
        "intent": intent,
        "symbol": target_symbol["symbol"],
        "tf": tf,
        "module": parsed.get("module"),
        "intent_source": parsed.get("intent_source"),
        "walk": walk,
        "report": report,
        "why_ar": "" if report else narrator.why_text(walk, result),
        "analysis": result,
        "action": {"type": "render", "symbol": target_symbol["symbol"], "tf": tf},
    }


class BacktestIn(BaseModel):
    symbol: str = "XAUUSD"
    tf: str = "15m"
    rr: float = 2.0
    entry_window: int = 20
    spread: float = 0.0


@app.post("/api/backtest")
def backtest(body: BacktestIn) -> Any:
    inst = symbols.get(body.symbol)
    try:
        got = provider.fetch(inst["symbol"], body.tf)
        result = backtest_engine.run(got["candles"], body.tf, rr=body.rr,
                                     entry_window=body.entry_window, spread=body.spread)
    except Exception as exc:  # noqa: BLE001
        return _err(str(exc))
    result["symbol"] = inst["symbol"]
    result["source"] = got["source"]
    return result


class TradeIn(BaseModel):
    symbol: str = "XAUUSD"
    tf: str = "15m"
    direction: str = "buy"
    entry: float
    stop: float
    target: float
    lots: float = 0.01
    note: str = ""


class CloseIn(BaseModel):
    id: int
    exit_price: float


@app.get("/api/paper/trades")
def paper_trades() -> Dict[str, Any]:
    return {"trades": journal.list_trades(), "stats": journal.stats()}


@app.post("/api/paper/open")
def paper_open(body: TradeIn) -> Any:
    try:
        return {"trade": journal.open_trade(body.symbol, body.tf, body.direction, body.entry,
                                            body.stop, body.target, body.lots, body.note)}
    except Exception as exc:  # noqa: BLE001
        return _err(str(exc), 400)


@app.post("/api/paper/close")
def paper_close(body: CloseIn) -> Any:
    try:
        return {"trade": journal.close_trade(body.id, body.exit_price)}
    except Exception as exc:  # noqa: BLE001
        return _err(str(exc), 400)


def _build_id() -> str:
    commit = os.environ.get("RENDER_GIT_COMMIT") or os.environ.get("BUILD_ID")
    if commit:
        return commit[:7]
    try:  # the bundle's own timestamp always changes on a deploy
        return str(int(os.path.getmtime(os.path.join(FRONTEND_DIR, "app.js"))))
    except OSError:
        return APP_VERSION


BUILD = _build_id()


@app.get("/", include_in_schema=False)
def index() -> Any:
    """The shell is stamped with this build so a deploy can never be served from cache."""
    path = os.path.join(FRONTEND_DIR, "index.html")
    try:
        with open(path, "r", encoding="utf-8") as fh:
            html = fh.read().replace("{{BUILD}}", BUILD)
    except OSError:
        raise HTTPException(status_code=500, detail="index.html missing")
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


if os.path.isdir(FRONTEND_DIR):
    app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
