# SMC — Smart Money Concepts

Source material and definitions: `SOURCES.md` (entries SMC-1 to SMC-3).

SMC and ICT share a vocabulary and differ in emphasis. Where ICT is built around
liquidity sweeps and time, SMC is built around supply and demand zones and
whether they have been mitigated. This file writes the SMC read as rules.

Frames: direction from `1d` and `4h`, zones from `1h` and `15m`, entry on `15m`.

## SMC-1 — Market structure

- **input** — pivots with width 3 on the frame
- **test** — label each pivot against the previous same-type pivot: higher high =
  HH, higher low = HL, lower high = LH, lower low = LL. Trend is up when the last
  two labels are HH and HL, down when they are LH and LL, otherwise ranging.
- **output** — `structure.swings`, `structure.trend`, the connected swing path.

## SMC-2 — Supply and demand zones

- **input** — swings from SMC-1, candles
- **test** — a demand zone is the last down candle before an up move that closes
  above the previous swing high; its band is the candle's low to its open. A
  supply zone mirrors that at a swing low. A zone is discarded when its band is
  wider than 3.5 × ATR.
- **output** — `zone` drawings, module `orderblocks`, direction per zone.

## SMC-3 — Mitigation

- **input** — zones from SMC-2 and later candles
- **test** — a zone is `active` until price trades into its band; the first touch
  makes it `mitigated`, a close through it makes it `invalidated`. First return
  to an active zone is the valid entry; a mitigated zone is a weaker entry and is
  drawn dashed.
- **output** — `status` on each zone, and the ranking used to pick the entry.

## SMC-4 — Entry

- **test** — entry = the near edge of the nearest active zone in the direction of
  SMC-1's trend, within 4 ATR of price. Confirmation on the entry frame: a change
  of character (first close beyond the last opposing swing) inside the zone.
  Without the confirmation the plan is `pending`, not `ready`.
- **output** — `plan-entry`, plan state.

## SMC-5 — Stop, targets, invalidation

- **test** — stop = far edge of the zone ∓ 0.3 × ATR. TP1 = next opposing zone or
  liquidity level at least 1R away; TP2 = 2R. Invalidation = a close through the
  zone's far edge.
- **output** — `plan-stop`, `plan-tp1`, `plan-tp2`, `plan-invalidation`.

## SMC-6 — What makes an SMC read weak

- a zone that has already been mitigated twice,
- an entry against the `1d` trend,
- a zone more than 4 ATR from price.

Each one is stated in the reply, and the plan keeps its entry rather than
disappearing.

## What the reply says

`الاتجاه <up/down> من الهيكل. السعر راجع لمنطقة <طلب/عرض> <active/mitigated> بين
<from> و<to>. الدخول <entry> بعد تأكيد <CHoCH>، الاستوب <stop>، والهدف <tp1>.`
