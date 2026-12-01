# Williams %R rebound capture with calls

Registered after the SPY share replication (21 prior registry entries). SPY's three closed holdout trades and their $982.40 next-open-to-signal-close capture target have already been observed. The three symbols are fixed. This is a retrospective historical comparison, with no paper or live orders.

## Hypothesis

On positive stock moves, one standard deep-in-the-money call captures at least 80% of the gross dollar gain on 100 shares over the same execution window, net of option spreads and commissions. The call must also produce positive mean net dollars over all completed stock opportunities, including losses and identified missed entries. Evaluate each of SPY, AAPL and NVDA separately.

## Stock opportunities

Use the parent N=2 signal, warm-up, one-long-position rule and exit precedence without a lookback sweep. Use the frozen SPY minute CSV and the archived raw Alpaca SIP bars for AAPL and NVDA. Verify archived input hashes. Retain complete 390-minute sessions from March 11, 2024 through March 13, 2026. Rebase NVDA OHLC consistently across the June 10, 2024 ten-for-one split for indicators and fixed-sleeve returns. For contemporaneous strikes, share lots and dollar capture use the actual entry-date share basis. No separate dividend credit. Cohorts are 2024, 2025 and 2026, attributed on exit.

Report the parent's next-open entry to signal-close stock replay as a reference. For the paired stock/call test use 09:31 ET on the next eligible session for contract selection, then model a purchase at 09:32. The exit signal uses the final stock close, so execute both assets at 09:32 on the following eligible session. Use the stock's 09:32 minute open for the matched share price. The stock reference and the paired window therefore answer different questions. Carry an unfinished position or pending execution across boundaries. Report it separately at the data cutoff.

## Frozen contract and cash rules

Use the full listed standard-call chain at 09:31 ET, OPRA consolidated NBBO, entry-date spot and contemporaneous delta. Require positive uncrossed two-sided quotes with displayed size, a strike below spot, 25–35 calendar days to expiry inclusive, and delta from 0.85 through 0.95 inclusive. Select by smallest distance from 30 days, then smallest distance from 0.90 delta, narrower dollar spread, earlier expiry and lower strike. Freeze the identity before seeing the 09:32 fill snapshot. No replacements, rolls or parameter search.

Buy one standard 100-share contract at the displayed ask, sell at the displayed bid. Use $1 per contract per side, a separate $5,000 fixed sleeve per symbol and no leverage. A complete chain with no qualifying call, insufficient displayed ask size or an unaffordable ask is a missed entry with zero option P&L. Missing or incomplete chain evidence, missing Greeks on potentially eligible contracts, missing/invalid fill quotes and inadequate exit depth are unresolved. A missing quote is never a free or zero fill. Keep fees per adjusted contract on sale. If the planned sale is after expiration, close at the expiry-day 09:32 bid (unavailable data leaves it unresolved), hold cash thereafter and retain the full stock benchmark window. A standard NVDA call crossing the split becomes ten contracts at one-tenth the strike under OCC memo 54623.

## Analysis and evidence

Evaluate by symbol and calendar cohort. Record completed stock opportunities, winners and losers, net share P&L and expectancy on the $5,000 sleeve at 5 bps plus $1 per side, win rate, profit factor and a seed-19 2,000-draw session-bootstrap 95% interval for mean realized share P&L per session. Include buy-and-hold at the same costs. List each opportunity, matched stock move, 80% dollar hurdle on a winning 100-share reference, contract identity, selection and trade evidence/status.

Upside capture is the sum of option net dollars on all positive-stock opportunities divided by their total gross 100-share gains. Include negative option outcomes and known zero-P&L misses. Suppress the ratio if any required positive-stock observation is unresolved or the denominator is zero. Independently suppress net option P&L and expectancy if any completed opportunity is unresolved. Report coverage explicitly, and use all completed opportunities in the expectancy denominator. Open positions are outside realized metrics. These are three named-symbol descriptive comparisons. A favorable point estimate on a previously inspected period cannot promote a strategy.

Minute option trade bars, daily chains, indicative quotes and present-day Greeks do not establish historical execution. Consume archived full-chain NBBO snapshots with historical Greeks; do not create synthetic historical prices.

Sources: [Cboe interval layout](https://datashop.cboe.com/documents/Option_Quotes_Layout.pdf) and [OCC NVDA adjustment](https://infomemo.theocc.com/infomemos?number=54623).
