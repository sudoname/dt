# Triple RSI discrepancy: proxy replay versus option-chain evidence

Registered after the Williams %R rebound capture study (22 prior registry entries). This is a retrospective historical comparison on already-frozen SPY daily bars, with no paper or live orders. It reads local files only and never a broker, and promotion is always BLOCK.

## Hypothesis

For the registered Triple RSI daily rule on SPY, a single deep-in-the-money call priced end to end from captured option-chain NBBO agrees in sign with its matched underlying proxy trade on every completed opportunity. The study reports the per-pair dollar discrepancy between the option net and the proxy net, and the chain-snapshot coverage needed to decide the comparison.

## Frozen signal rules

Decisions use chronological completed daily bars only. The oscillator is a 5-period RSI seeded by the simple average of the first five close-to-close gains and losses, then updated with a one-fifth decay: gain becomes (4 x gain + up move) / 5 and loss becomes (4 x loss + down move) / 5 per bar. RSI is 100 x gain / (gain + loss), and 50.0 when gain plus loss is zero. Entry requires at least 200 bars of history, the latest RSI below 30, the RSI three bars earlier below 60, four strictly decreasing consecutive RSI values ending at the latest bar, and the latest close above the 200-bar simple average of closes. Exit requires the latest RSI above 50. One long position at a time; no parameter search.

## Frozen proxy execution

The underlying proxy fills on the bar after each decision at the opening price, adverse side, with 5 basis points of slippage and a 1 dollar fee per side on a 5,000 dollar notional sleeve. A decision without a following bar remains a pending signal, and a position still open at the data cutoff stays open and is excluded from realized numbers.

## Frozen option rules

Contract selection and cash handling follow the Williams %R rebound capture protocol unchanged: the full listed standard-call chain at 09:31 ET with positive uncrossed two-sided displayed quotes, a strike below entry-date spot, 25 through 35 calendar days to expiry inclusive, delta 0.85 through 0.95 inclusive, selection by distance from 30 days then from 0.90 delta then narrower spread, earlier expiry and lower strike, frozen before the 09:32 fill snapshot. Buy one standard contract at the displayed ask and sell at the displayed bid at 09:32 ET, 1 dollar per contract per side, a 5,000 dollar budget and no leverage. A complete chain with no qualifying call, insufficient displayed size or an unaffordable ask is a missed entry with zero option P&L. Missing or incomplete chain evidence, missing Greeks on potentially eligible contracts, missing or invalid fill quotes and inadequate exit depth are unresolved. A missing quote is never a free or zero fill.

## Pairing, coverage and verdict

Each proxy opportunity is paired with the option outcome that replays it. A pair is matched only when the proxy trade completed (entry and exit both filled in the underlying replay) and the option closed with a net priced from captured NBBO end to end. Every other outcome is named, never imputed: an open proxy or option position, a missed entry and every unresolved status are reported with their reasons and excluded from matched totals.

Coverage lists every chain snapshot the ledger needed: a 09:31 ET selection snapshot that counts as present only when the symbol and date were declared a complete chain, a 09:32 ET entry snapshot, a 09:32 ET exit snapshot when the position closed, and a 09:32 ET expiry snapshot when the sale date differs from the stock exit.

The registered comparison is decided only on full pairing of every opportunity. With full pairing the verdict is sign agreement when no matched pair flips sign between proxy net and option net, and sign disagreement otherwise. With anything less the verdict is unresolved and the report names the missing evidence instead. A favorable point estimate on a previously inspected period cannot promote a strategy; the promotion gate is mechanical and always returns BLOCK.
