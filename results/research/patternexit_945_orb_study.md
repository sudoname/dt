# Pattern Exit 9:45 ORB on SPY

**Historical verdict — not supported in this window.** The reused 2026 holdout had 49 trades.
Gross $793.20 less $689.36 assumed spread/slippage and $98 commissions left $5.83.
Mean net was $0.119/session, 95% IID [-15.22, 15.27], five-session blocks [-16.27, 16.85].
Mean net R was -0.0035 (IID [-0.32, 0.31]). Variable planned dollars explain the different signs.
Profit factor 1.005, IID [0.52, 1.91]. Cost averaged 0.330R and reversed 4.1% of all trades from gains to losses.

**Separate significance check.** One-sided centered session bootstrap p=0.4763, Bonferroni p=1.0000 at 5%.
The [registration](../../studies/REGISTRY.md#registration-for-patternexit-945-orb) counts 24 prior rows and seven current views (headline, same close, two directions, two targets, random).
This adjustment cannot account for every earlier within-study search. Both percentile methods use 2,000 draws with seed 19 and zero on idle days. PF intervals omit draws without losses.

**Deployment blocked.** 48 trades exceeded $5,000 cash, peaking at $37,501.92. Worst net trade $-80.42, maximum drawdown $343.96, longest losing streak 5.
Unrestricted shorting and free borrow assumed. Margin, locates, financing and liquidation are unmodeled. Fixed-risk arithmetic continues through insolvency.
Adjusted significance, feasible sizing, reliable advantages over both controls and independent unseen confirmation are required. No paper or live action.

## Holdout equity at 5 bps plus $1 per side

![Realized equity by session](patternexit_945_orb_study.svg)

Matched random timing averaged $27.01 gross and $-1934.06 net (central 95% of path totals [-5348.39, -633.35]).
Mean paired headline advantage per session was $39.59 versus random (IID [24.67, 54.92]) and $1.60 versus frozen ORB (IID [-13.21, 16.26]).
The timing comparison favors the breakout, but random opens near the stop create very large positions and friction. It cannot isolate predictive skill from exposure or establish a directional edge.
Each of 2,000 paths (seed 945) retains date and direction and samples a valid grid open uniformly with the same sizing and exits. The archived ORB caps shares at cash and includes costs in sizing.

## Headline returns and execution sensitivity

Unadjusted SPY minutes, 2024-03-11 through 2026-03-13. 6 sessions excluded, 0 invalid first fills.
The publisher claims +38%, +26%, −7% on unspecified NASDAQ exposure and sizing. SPY returns below divide P&L by a fixed $5,000. Both endpoint years are partial.
Each cell shows USD net / mean trade R, with $1 per side at nonzero bps.

| Cohort | Arm | Trades | 0 | 5 | 10 | 20 | 5 bps return |
|---|---|---:|---:|---:|---:|---:|---:|
| train | headline | 202 | 483.84 / 0.049 | -4105.37 / -0.411 | -8290.57 / -0.830 | -16660.99 / -1.669 | -82.11% |
| train | frozen | 115 | 102.25 / 0.061 | -668.64 / -1.062 | -1209.54 / -1.850 | -2291.32 / -3.425 | -13.37% |
| train | same_close | 202 | 501.94 / 0.050 | -4087.62 / -0.411 | -8273.17 / -0.831 | -16644.29 / -1.670 | -81.75% |
| train | long | 95 | 233.88 / 0.051 | -2037.56 / -0.433 | -4119.00 / -0.876 | -8281.87 / -1.763 | -40.75% |
| train | short | 107 | 249.96 / 0.048 | -2067.81 / -0.391 | -4171.58 / -0.789 | -8379.12 / -1.586 | -41.36% |
| validation | headline | 247 | 843.67 / 0.072 | -4032.96 / -0.330 | -8415.60 / -0.691 | -17180.86 / -1.414 | -80.66% |
| validation | frozen | 148 | 78.78 / 0.036 | -908.71 / -0.894 | -1600.20 / -1.546 | -2983.19 / -2.850 | -18.17% |
| validation | same_close | 247 | 833.88 / 0.071 | -4044.84 / -0.331 | -8429.55 / -0.692 | -17198.98 / -1.414 | -80.90% |
| validation | long | 125 | 159.71 / 0.030 | -2300.93 / -0.371 | -4511.57 / -0.731 | -8932.84 / -1.451 | -46.02% |
| validation | short | 122 | 683.96 / 0.115 | -1732.03 / -0.288 | -3904.03 / -0.651 | -8248.02 / -1.376 | -34.64% |
| development | headline | 449 | 1327.51 / 0.062 | -8138.33 / -0.367 | -16706.17 / -0.754 | -33841.85 / -1.529 | -162.77% |
| development | frozen | 263 | 181.03 / 0.047 | -1577.35 / -0.968 | -2809.74 / -1.679 | -5274.51 / -3.102 | -31.55% |
| development | same_close | 449 | 1335.82 / 0.062 | -8132.45 / -0.367 | -16702.73 / -0.754 | -33843.27 / -1.529 | -162.65% |
| development | long | 220 | 393.58 / 0.039 | -4338.49 / -0.398 | -8630.56 / -0.794 | -17214.71 / -1.586 | -86.77% |
| development | short | 229 | 933.93 / 0.084 | -3799.84 / -0.336 | -8075.61 / -0.716 | -16627.14 / -1.474 | -76.00% |
| holdout | headline | 49 | 793.20 / 0.326 | 5.83 / -0.003 | -683.53 / -0.292 | -2062.26 / -0.869 | 0.12% |
| holdout | frozen | 28 | 118.04 / 0.308 | -72.57 / -0.394 | -207.18 / -0.890 | -476.40 / -1.882 | -1.45% |
| holdout | same_close | 49 | 794.44 / 0.328 | 4.31 / -0.002 | -687.81 / -0.291 | -2072.06 / -0.869 | 0.09% |
| holdout | long | 24 | 282.63 / 0.240 | -93.96 / -0.083 | -422.54 / -0.365 | -1079.72 / -0.928 | -1.88% |
| holdout | short | 25 | 510.57 / 0.409 | 99.79 / 0.073 | -260.99 / -0.223 | -982.54 / -0.813 | 2.00% |
| all | headline | 498 | 2120.71 / 0.088 | -8132.50 / -0.331 | -17389.70 / -0.708 | -35904.11 / -1.464 | -162.65% |
| all | frozen | 291 | 299.07 / 0.072 | -1649.93 / -0.912 | -3016.92 / -1.603 | -5750.91 / -2.984 | -33.00% |
| all | same_close | 498 | 2130.26 / 0.088 | -8128.14 / -0.331 | -17390.54 / -0.709 | -35915.33 / -1.464 | -162.56% |
| all | long | 244 | 676.22 / 0.059 | -4432.45 / -0.367 | -9053.11 / -0.752 | -18294.43 / -1.521 | -88.65% |
| all | short | 254 | 1444.49 / 0.116 | -3700.05 / -0.296 | -8336.59 / -0.667 | -17609.68 / -1.409 | -74.00% |

## Headline risk at 5 bps

Recovery measures sessions from peak to regained equity. A dash indicates no recovery by cohort end.

| Cohort | Long / short | Win % | Mean win / loss R | Target / stop / flat % | Drawdown USD | Recovery | Loss streak | Above cash |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| train | 95 / 107 | 36.6 | 1.181 / -1.331 | 24.3 / 54.0 / 21.8 | 4151.83 | — | 11 | 200 |
| validation | 125 / 122 | 37.2 | 1.132 / -1.199 | 18.6 / 48.2 / 33.2 | 4102.19 | — | 10 | 239 |
| development | 220 / 229 | 37.0 | 1.154 / -1.258 | 21.2 / 50.8 / 28.1 | 8207.55 | — | 11 | 439 |
| holdout | 24 / 25 | 49.0 | 1.000 / -0.966 | 24.5 / 30.6 / 44.9 | 343.96 | 26 | 5 | 48 |
| all | 244 / 254 | 38.2 | 1.135 / -1.235 | 21.5 / 48.8 / 29.7 | 8482.29 | — | 11 | 487 |

## Observations only

Full-window headline at 5 bps. Width in dollars, hours ET. No filters selected.

| Group | Period or bin | Trades | Net USD | Mean USD | Return % |
|---|---|---:|---:|---:|---:|
| width | 1–<2 | 219 | -2697.79 | -12.32 | -53.96 |
| width | 2+ | 148 | -1422.07 | -9.61 | -28.44 |
| width | <1 | 131 | -4012.64 | -30.63 | -80.25 |
| hour | 09 | 253 | -4529.50 | -17.90 | -90.59 |
| hour | 10 | 229 | -3444.75 | -15.04 | -68.90 |
| hour | 11 | 14 | -179.00 | -12.79 | -3.58 |
| hour | 13 | 1 | 55.49 | 55.49 | 1.11 |
| hour | 14 | 1 | -34.74 | -34.74 | -0.69 |
| annual | 2024 | 202 | -4105.37 | -20.32 | -82.11 |
| annual | 2025 | 247 | -4032.96 | -16.33 | -80.66 |
| annual | 2026 | 49 | 5.83 | 0.12 | 0.12 |
| monthly | 2024-03 | 14 | -394.96 | -28.21 | -7.90 |
| monthly | 2024-04 | 22 | -358.83 | -16.31 | -7.18 |
| monthly | 2024-05 | 22 | -448.48 | -20.39 | -8.97 |
| monthly | 2024-06 | 19 | -931.61 | -49.03 | -18.63 |
| monthly | 2024-07 | 21 | -579.94 | -27.62 | -11.60 |
| monthly | 2024-08 | 22 | 35.52 | 1.61 | 0.71 |
| monthly | 2024-09 | 20 | -834.14 | -41.71 | -16.68 |
| monthly | 2024-10 | 23 | -2.77 | -0.12 | -0.06 |
| monthly | 2024-11 | 19 | 54.88 | 2.89 | 1.10 |
| monthly | 2024-12 | 20 | -645.03 | -32.25 | -12.90 |
| monthly | 2025-01 | 20 | -477.00 | -23.85 | -9.54 |
| monthly | 2025-02 | 19 | 25.86 | 1.36 | 0.52 |
| monthly | 2025-03 | 21 | 91.13 | 4.34 | 1.82 |
| monthly | 2025-04 | 21 | 79.10 | 3.77 | 1.58 |
| monthly | 2025-05 | 21 | -652.20 | -31.06 | -13.04 |
| monthly | 2025-06 | 20 | -521.92 | -26.10 | -10.44 |
| monthly | 2025-07 | 21 | -195.05 | -9.29 | -3.90 |
| monthly | 2025-08 | 21 | -412.57 | -19.65 | -8.25 |
| monthly | 2025-09 | 21 | -874.56 | -41.65 | -17.49 |
| monthly | 2025-10 | 23 | -310.11 | -13.48 | -6.20 |
| monthly | 2025-11 | 18 | -536.84 | -29.82 | -10.74 |
| monthly | 2025-12 | 21 | -248.80 | -11.85 | -4.98 |
| monthly | 2026-01 | 20 | -258.69 | -12.93 | -5.17 |
| monthly | 2026-02 | 19 | 449.00 | 23.63 | 8.98 |
| monthly | 2026-03 | 10 | -184.47 | -18.45 | -3.69 |

## Quarantined target appendix

Descriptive net USD at 5 bps only. No target selection.

| Cohort | 1R | 3R |
|---|---:|---:|
| train | -4206.84 | -4318.21 |
| validation | -4208.30 | -3514.50 |
| development | -8415.13 | -7832.70 |
| holdout | -251.37 | -372.38 |
| all | -8666.50 | -8205.08 |

Run `python patternexit_945_orb.py` with NumPy and ET timezone data from the repository root.
[Full metrics and ledgers](patternexit_945_orb_study.json) use zero-based minute offsets from 09:30 ET. [Draft source](../../studies/PATTERNEXIT_945_ORB_SPEC.md) is superseded by the registration where amended.
