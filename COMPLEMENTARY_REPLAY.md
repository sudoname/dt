# Complementary strategy replay

Pure offline research, based on the frozen
[registration](studies/COMPLEMENTARY_STRATEGIES_SPEC.md).
No broker keys are needed or read. No results have been generated from
historical data in this PR. The existing PR #8 and PR #7 runners remain
unchanged, and PR #10 remains an independent lower-priority experiment.

## Run

Use Python 3.10+ and NumPy. Obtain an authorized, independently reviewed
daily total-return export. Keep data and reports outside Git.

```sh
python -m unittest tests.test_complementary_strategies
python complementary_strategies.py /private/adjusted-export /private/complementary-v1.json
```

The runner exits with BLOCKED if inputs are missing or fail validation.
The output path must be new. Each split includes all costs, aligned
daily equity and exposures, turnover, trade ledger, per-symbol metrics,
benchmark and adjusted inference. Read the spec before interpreting.
The 2027–2036 full prospective holdout is not available now.

## Data contract

* sessions.csv: date (ISO YYYY-MM-DD), strictly ascending complete
  exchange calendar including >=253 pre-2008 warmup sessions.
* bars.csv: date,symbol,open,high,low,close; all nine fixed assets on
  every calendar session, prices on a consistent total-return adjusted
  basis. No missing sessions or assets and no forward filling.
* manifest.json: source, adjustments, calendar, availability, reviewer,
  calendar_verified_through (last included verified session), untouched_from
  (no later than 2027-01-01); adjusted, complete_calendar and
  independently_reviewed true; sha256 mapping sessions.csv and bars.csv
  to their exact SHA-256 hashes. Explain independent calendar, vendor
  adjustments, and data-release checks. Optional full_holdout_complete
  and holdout_released flags require separate dated reviewer evidence;
  both are false until the prospective window is complete.

A hash confirms bytes, not the truth of an attestation. The reviewer is
responsible for authenticating the calendar and data vendor, coverage,
corporate actions, and untouched holdout release; the runner cannot
independently validate those declarations. Do not commit paid data,
credentials, account IDs, or private reports.

## Next actions

1. Complete the nine-ETF adjusted daily export and independent review.
2. Run historical descriptive comparisons. No winner promotion.
3. For VRP, obtain licensed full-chain OPRA marks, including both legs
   and expiry settlement data; finish the existing slow-VRP registration.
4. For momentum, obtain its separate point-in-time universe/delisting
   export and execute all eight frozen arms with random controls.
5. For filtered ORB, supply the independently verified fresh minute
   history and executable quote-cost evidence for PR #10; do not refit.
6. Portfolio comparison requires independent marked ledgers and a further
   frozen protocol. The proposed equal-weight composite remains a
   research diagnostic, not an implemented allocation or a strategy.
