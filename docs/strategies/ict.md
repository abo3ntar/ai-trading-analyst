# ICT — Inner Circle Trader

Source material and definitions: `SOURCES.md` (entries ICT-1 to ICT-5).

The engine already computes structure, order blocks, fair value gaps, liquidity
levels and premium/discount. This file fixes the order those facts are read in,
and the numbers that decide when the read is valid.

Frames: bias from `1d` (fallback `4h`), structure and zone from `4h` and `1h`,
entry on `15m`. All numbers are in ATR of the frame they are measured on.

## ICT-1 — Direction

- **input** — `mtf[1d].bias`, `mtf[4h].bias`, `mtf[15m].structure.trend`
- **test** — direction = `1d` bias when it is bullish or bearish; otherwise `4h`.
  If `4h` disagrees with `1d`, the plan is still produced but marked
  `conditional` and the reply says so.
- **output** — `direction`, `caution_ar`

## ICT-2 — Liquidity sweep

- **input** — last 40 closed candles, swing highs and lows (pivot width 3)
- **test** — a candle whose high > last swing high (or low < last swing low) and
  whose close is back inside that swing's range. Sweep counts only if it
  happened within the last 12 candles of the entry frame.
- **output** — `sweep` drawing (price + time of the wick), and the sweep extreme
  used later as the invalidation.

## ICT-3 — Displacement

- **input** — candles from the sweep onward
- **test** — within 3 candles of the sweep, a close beyond the opposite swing
  (BOS in the new direction) with body ≥ 0.5 × ATR(14).
- **output** — `bos` drawing; no displacement means the sweep is ignored.

## ICT-4 — Zone

- **input** — the displacement leg
- **test** — the last candle against the new direction before the displacement
  is the order block: `price_from` = its low, `price_to` = its high. A fair value
  gap exists when candle[i-1].high < candle[i+1].low (or the mirror), with the
  gap ≥ 0.12 × ATR.
- **output** — one order block and at most two gaps, newest first.

## ICT-5 — Entry

- **input** — the zone from ICT-4, the leg from the sweep to the displacement close
- **test** — entry = 50% of the order block. For a long, price must be below the
  50% of the leg (discount); for a short, above it (premium). If price is on the
  wrong half, the zone is not an entry and the plan becomes `watch`.
- **output** — `plan-entry` price.

## ICT-6 — Stop and invalidation

- **test** — stop = sweep extreme ∓ 0.3 × ATR. Invalidation = a candle close
  beyond the sweep extreme on the entry frame.
- **output** — `plan-stop`, `plan-invalidation`, `invalidation_ar`.

## ICT-7 — Targets

- **test** — TP1 = nearest opposing liquidity level (buy-side above for longs,
  sell-side below for shorts) that is at least 1.0R away; otherwise 2R. TP2 = 2R.
  A plan with TP1 < 1.5R is kept but marked weak, with the reason in the reply.
- **output** — `plan-tp1`, `plan-tp2`, `rr`.

## ICT-8 — Killzones

- **test** — London 07:00–10:00 UTC, New York AM 12:00–15:00 UTC. A setup that
  confirms outside both is still drawn, and the reply says it is outside a
  killzone.
- **output** — `killzone` note on the plan.

## ICT-9 — One read per chart

- **test** — one order block per frame is the entry; extra blocks are drawn only
  if they are within 4 ATR of price, at most four in total.
- **output** — the drawing set.

## What the reply says

`<direction> من <zone name> عند <entry>، الاستوب <stop> ورا الـsweep، والهدف الأول
<tp1> عند أقرب سيولة معاكسة. اللي يلغي القراءة إغلاق شمعة فوق/تحت <invalidation>.`
