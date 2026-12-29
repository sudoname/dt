# Momentum pullback research

Read MOMENTUM_PULLBACK_SPEC.md and momentum_registration.json before use.
The spec and registration are pinned by normalized text hashes. This is
offline research. There is no broker connection, order route or promotion.

Use Python 3.12 with NumPy and timezone data. Run from the repository root.
An existing licensed export can be used directly. For a hosted export, supply
its independently verified manifest SHA-256 and a new local directory.

```
python momentum_pullback.py fetch https://example.invalid/export evidence MANIFEST_SHA256
python momentum_pullback.py evidence new-report
python -m unittest tests.test_momentum_pullback
```

Open new-report/index.html. The adjacent report.json contains the evidence
manifest, study rules, code digest, matched IDs, daily equity, realized
trades, skipped entries, unresolved IDs and all contrast results. Each
output directory must be new. Keep evidence and reports outside Git.

## Export contract

Use UTF-8 CSV with headers, ISO session dates and stable security identifiers.
manifest.json must contain source, adjustment, availability and universe_source
as descriptions, true values for adjusted, point_in_time, includes_delisted
and complete_calendar, and a sha256 object mapping each CSV filename to its
hex digest. Document when each field was knowable and how splits, dividends,
symbol changes and delistings are handled. Verify the vendor attestations
independently. Checksums cannot establish historical completeness.

* sessions.csv contains date in increasing exchange session order, including
  warmup. Include 200 sessions before the first study date when available.
* membership.csv contains symbol,first,last for each inclusive continuous
  point-in-time listing interval. Include delisted names. Gaps reset warmup.
* bars.csv contains date,symbol,open,high,low,close for every covered member
  session. Use a consistent adjusted basis with the registered tick.

## Interpretation

The fixed rules have no fitted parameters. The three splits restart cash
and positions. Only past price history carries over for indicators. An absent
split is reported as uncovered. The balance starts at $100,000 per arm and
cost. Realized P&L excludes open trades. Equity metrics use closing marks,
252 sessions per year and zero risk-free rate. Exposure is mean invested
fraction just after open executions. A missing mark retains the last mark
and invalidates support for affected comparisons. Never infer an edge from
incomplete evidence.

Controls are retrospective matched samples. Matching uses signal-close
covariates only, before risk filtering, without consulting trade outcomes.
It requires the month's opportunity set and is unsuitable for live signals.
Matching does not recycle rejected or unfilled controls. Pairs are indexed
by bounce entry session. Common completed entries isolate exit comparisons.
The interaction uses complete quartets. The 30-pair floor is conservative.
Intervals use circular 20-session blocks across the entire split including
zero-trade dates. A resample without pairs is undefined. Fewer than 9,500
usable replicates suppresses the interval. Reported p-values use centered
two-sided bootstrap tails with a plus-one correction and 24-way Bonferroni.
The zero-cost case, training and validation are descriptive.
