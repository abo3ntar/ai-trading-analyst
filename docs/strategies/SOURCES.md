# Sources behind the strategy rules

Collected 2026-12-29. Each entry says what was taken from the source and which
rule ids it supports. These are teaching materials published by trading
educators and tool vendors, not primary exchange documents; where two sources
disagree the rule file records the choice that was made.

## ICT

**ICT-1 — LiquidityScan, "Every ICT Concept Explained: The Complete List"**
https://liquidityscan.io/blog/every-ict-concept-explained-the-complete-list
The six families (liquidity, market structure, PD arrays, time, entry models,
bias), and the working definitions of BSL/SSL, sweeps, BOS/CHoCH, FVG, order
blocks, premium/discount, killzones. Used for ICT-1, ICT-2, ICT-4, ICT-7, ICT-8.

**ICT-2 — Fillbo, "ICT trading and smart money concepts (SMC), explained"**
https://www.fillbo.com/learn/smc
The sequence: direction from structure, mark liquidity, wait for the sweep,
require displacement, enter on the return into the zone, time it inside a
killzone. Used for the order of ICT-1 to ICT-5.

**ICT-3 — KoraFX, "ICT Trading Methodology: Order Blocks, Liquidity & Market
Structure"** https://korafx.com/en/blog/ict-trading-methodology-explained
Order block definition as the last opposite candle before displacement; the
requirement that the block follow a liquidity event. Used for ICT-3 and ICT-4.

**ICT-4 — SMC X, "ICT Concepts Glossary"**
https://www.smartmoneytrader.co/blog/ict-concepts-glossary
Optimal trade entry as the 0.618–0.79 retracement of the displacement leg, and
premium/discount split at the 50% of that leg. Used for ICT-5.

**ICT-5 — Chronic Trading, "ICT Glossary"**
https://chronic-trading.github.io/ict-glossary/
Killzone windows (London 07:00–10:00 UTC, New York AM 12:00–15:00 UTC) and the
invalidation convention of a close beyond the sweep extreme. Used for ICT-6 and
ICT-8.

## SMC

**SMC-1 — Fillbo, "ICT trading and smart money concepts (SMC), explained"**
https://www.fillbo.com/learn/smc
Where SMC and ICT differ: SMC organises around supply and demand zones and
mitigation rather than around time. Used for SMC-1 and SMC-3.

**SMC-2 — TradingFinder, "Supply and Demand in Forex — ICT Smart Money S&D"**
https://tradingfinder.com/education/forex/smc-supply-demand/
Zone construction from the last opposite candle before an impulse, and the
one-return rule (first return valid, later returns weaker). Used for SMC-2, SMC-3,
SMC-4.

**SMC-3 — Moecap, "Smart Money Concept (SMC) Trading" (PDF)**
https://moecapital.com/fx/Smart_Money_Concept_SMC_Tradi_Vekariya,_Dixit.pdf
BOS/CHoCH, mitigated/unmitigated zones, flipping zones, order blocks. Used for
SMC-1 and SMC-4.

## CRT

**CRT-1 — LuxAlgo Library, "Candle Range Theory"**
https://www.luxalgo.com/library/concept/candle-range-theory/
The three-candle model: candle 1 sets the range, candle 2 trades beyond one
extreme and closes back inside, candle 3 delivers to the opposite extreme. Also
the note that CRT is taught rather than published, so details vary by teacher.
Used for CRT-1, CRT-2, CRT-3.

**CRT-2 — CRT Terminal, "CRT Trading Strategy: Rules, Entries, Trade Management"**
https://crtterminal.com/learn/crt-trading-strategy
The mechanical version used here: timeframe pairs (4h parent / 15m entry), the
parent as the earliest untouched closed candle, wick counts and close decides,
entry on the order block left at the sweep, stop beyond the sweep, target the far
side of the parent, one setup per parent. Used for CRT-1 to CRT-7.

**CRT-3 — Quantum Algo, "Candle Range Theory (CRT): Setup, Rules & Examples"**
https://www.quantum-algo.com/blog/guides/candle-range-theory-crt/
Cross-check on the confirmation rule and on retiring a parent after one setup.

## Where the sources disagree, and what the rulebook does

- **Order block body vs wick.** Some teachers use the full candle, some the body
  only. `ict.md` uses the full candle band (low to high) because that is what the
  engine already draws and what he has been reading on the chart.
- **Sweep tolerance.** Some require a close back inside on the same candle, some
  allow up to three candles. `ict.md` requires the close on the sweep candle;
  `crt.md` requires it on the sweep candle too, which is the stricter reading.
- **Whether CRT needs an order block at all.** CRT Terminal enters on the block;
  other teachers enter at the parent midpoint. `crt.md` uses the block when it
  exists and the midpoint when it does not, and draws which one was used.
