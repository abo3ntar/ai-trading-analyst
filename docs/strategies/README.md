# Strategy rulebook

The app analyses with named strategies, not with improvised prose. Each strategy
lives in one file here, written as rules the engine executes, and one module in
`backend/engine/strategies/` that implements them.

| Strategy | File | Engine module | Status |
| --- | --- | --- | --- |
| ICT (Inner Circle Trader) | `ict.md` | `engine/strategies/ict.py` | rules defined |
| SMC (Smart Money Concepts) | `smc.md` | `engine/strategies/smc.py` | rules defined |
| CRT (Candle Range Theory) | `crt.md` | `engine/strategies/crt.py` | rules defined |
| fourth strategy, name not confirmed | reserved | reserved | not built |

## How a strategy is written here

Every rule has an id, an input, a test and an output. A rule that cannot be
tested against a candle series does not belong in these files.

- **id** — stable, referenced by the engine and by the reply he reads.
- **input** — the exact fields the engine passes in (candles, swings, ATR, bias).
- **test** — a comparison or a count with numbers in it. No "looks strong".
- **output** — the drawing or the plan field the rule produces.

The same chart must produce the same answer twice. If a rule can be read two
ways, it is rewritten until it cannot.

## How the model is allowed to use this

The language model reads his sentence and returns only: strategy name, frames,
symbol. The engine then runs the rules above and produces the drawings and the
plan. The model never decides an entry, a stop or a target.

If he names a strategy the app does not have, the app says so plainly and names
the closest one it does have. It never substitutes silently.

## Adding the fourth strategy

When the name is confirmed: add `<name>.md` here with the same rule format, add
`engine/strategies/<name>.py`, and register it in `engine/strategies/__init__.py`
with its Arabic and English aliases. Nothing else changes.
