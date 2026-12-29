# CRT — Candle Range Theory

Source material and definitions: `SOURCES.md` (entries CRT-1 to CRT-3).

CRT treats one higher-timeframe candle as the range: its high and low are the
boundaries, its midpoint is equilibrium, and the stops beyond either extreme are
the liquidity the next candles reach for. The model is three candles on the
parent frame: range, manipulation, distribution.

Frames: parent `4h` (or `1d` for swing reads), entry `15m`. The entry frame must
be smaller than the parent and divide into it evenly.

## CRT-1 — The parent range

- **input** — closed candles on the parent frame
- **test** — the parent is the earliest closed candle whose high has not been
  taken by a later closed candle's wick and whose low has not been taken either.
  A candle still forming is never the parent. Once a parent has produced a
  completed setup, it is retired and the next untouched candle becomes the parent.
- **output** — `parent` with `t`, `high`, `low`, `mid = (high + low) / 2`.

## CRT-2 — The sweep

- **input** — parent range, later closed candles
- **test** — a candle whose high > parent high (or low < parent low) by any
  amount, including an equal touch, and which closes back inside the parent
  range. The wick counts, the close decides.
- **output** — `sweep` drawing at the wick extreme, with the side that was taken.

## CRT-3 — Confirmation

- **test** — the sweep candle must close back inside the parent range. A candle
  that closes outside is a breakout, not a sweep, and the parent is retired.
- **output** — setup state `confirmed` or `invalid`.

## CRT-4 — Entry

- **input** — the sweep, the entry frame candles
- **test** — entry on the 15m order block left by the sweep leg: the last candle
  against the reversal direction before the move back inside. If there is no such
  block, entry = parent midpoint (equilibrium). Both are drawn so he can see
  which one was used.
- **output** — `plan-entry`.

## CRT-5 — Stop and target

- **test** — stop = sweep extreme ∓ 0.3 × ATR(entry frame). Target = the opposite
  extreme of the parent range. A setup whose target is under 1.5R is marked weak.
- **output** — `plan-stop`, `plan-tp1`, `rr`.

## CRT-6 — Invalidation

- **test** — a close outside the parent range on the parent frame, or 24 parent
  candles without the target being reached.
- **output** — `plan-invalidation`.

## CRT-7 — One setup per parent

- **test** — a parent produces one trade. After the setup completes or is
  invalidated, the next untouched parent candle is used.
- **output** — the parent list, newest first.

## What the reply says

`الرينج على <parent frame> بين <low> و<high>. السعر كسر <side> بـwick ورجع يقفل
جوه الرينج، فالاتجاه بقى <direction>. الدخول من <entry>، الاستوب ورا الـsweep عند
<stop>، والهدف الطرف التاني من الرينج عند <target>.`
