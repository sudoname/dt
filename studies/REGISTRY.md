# Study registry

Any future claim of an edge must disclose the number of prior studies and
all hypotheses and variants inspected in the relevant family, including the
current claim. Report the raw p-value, family size m, and a multiple-testing
adjustment at least as conservative as Bonferroni, p_adj = min(1, m × p).
A registry row can cover many tests. Descriptive diagnostics and repeated
reports of one experiment should be identified explicitly. Historical
significance cannot promote a strategy.

13 registered studies and diagnostics. Dates without a run timestamp use the first artifact or protocol commit.

| Study | Date | Hypothesis | Data window | Cost basis | Headline result | Verdict |
| --- | --- | --- | --- | --- | --- | --- |
| [spy-orb](../results/spy_orb.json) | 2026-11-22 | Does the frozen long share breakout cover costs? | 2024-03-11 to 2026-03-13 | Assumed 0/5/10/20 bps per side, $1/side at nonzero bps | 498 sessions. Holdout 28 trades, +$118.04 gross, −$72.57 at 5 bps. | No demonstrated after-cost edge. |
| [nn-direction](../results/nn_spy_validation.json) | 2026-11-22 | Can a 60-minute MLP improve direction on selected breakouts? | 2024-03-11 to 2026-03-13 | Price labels only, no execution costs | Selected 16/48, model and ORB each correct on 7. | No directional improvement. |
| [nn-sweep](../results/nn_horizon_threshold_sweep.md) | 2026-11-22 | Does a 30/60-minute horizon or 5/10-bps band improve direction? | 2024-03-11 to 2026-03-13 | Price labels only, no execution costs | Across four settings, no model beat ORB on its own selections. | Exploratory, inspected holdout. |
| [nn-target](../results/nn_target_eval.json) | 2026-11-22 | Does a price target filter improve the frozen neural decisions? | 2024-03-11 to 2026-03-13 | Price labels only, no execution costs | 6/48 selected, both directions correct on 4, 5 targets touched. | OHLC touches establish no fills. |
| [breakout-benchmark](../results/breakout_benchmark.json) | 2026-11-22 | Can first-breakout logistic/ridge or MLP beat ORB direction? | 2024-03-11 to 2026-03-13 | Price labels only, no execution costs | Logistic correct on 4/7 versus ORB 5/7. MLP selected zero. | No promotable challenger. |
| [orb-variants](../results/spy_orb_variants.json) | 2026-11-23 | Do re-entry or additional windows improve the share replay? | 2024-03-11 to 2026-03-13 | Assumed 0/5/10/20 bps per side, $1/side at nonzero bps | Holdout at 5 bps: frozen −$72.57, four alternatives −$58.45 to −$292.91. | All five lost money under that assumption. |
| [profitability-tournament](../profitability_protocol.json) | 2026-11-25 | Can directional models beat the ORB after costs on identical opportunities? | 2024-03-11 to 2026-03-13 | Assumed 10 bps round trip on underlying | Protocol and implementation committed. No numeric tournament report in the base revision. | After-cost option edge unestablished. |
| [gap-v1](https://github.com/sudoname/dt/blob/72d6b3e/results/research/gap_study.json) | 2026-11-25 | Does aligning ORB with the overnight gap improve results? | 2024-03-12 to 2026-03-13 | Assumed 10 bps round trip on underlying | Holdout unfiltered −174.82 bps total, aligned-only −195.98. | Filter did not improve holdout. |
| [gap-v2](https://github.com/sudoname/dt/blob/8d10216/results/research/gap_study.json) | 2026-11-25 | Do observed premarket features improve the breakout forecast? | 2024-03-12 to 2026-03-13 | Assumed 10 bps round trip on underlying | 484 matched sessions. Holdout logistic total −79.38 to −71.80 bps, LightGBM −3.11 to −105.29. | No consistent after-cost benefit. |
| [gap-v3](https://github.com/sudoname/dt/blob/30fbbd8/results/research/gap_study.json) | 2026-11-25 | Do prior-close SMA20/50 regime features improve selection? | 2024-05-21 to 2026-03-13 (439 SMA-ready breakouts) | Assumed 10 bps round trip on underlying | SMA logistic +29.79 bps total on 10/48 selections, lower bound −2.26 bps/session. | No established edge. |
| [exit-vol](../results/research/exit_vol_study.json) | 2026-11-25 | Can a stop, target or holding horizon overcome costs? | 2024-03-11 to 2026-03-13 | Assumed 10 bps round trip on underlying | None of 150 policies cleared cost in both train and validation. | No selected policy to score on holdout. |
| [execution-autopsy](../results/research/execution_autopsy.json) | 2026-11-25 | How much of option paper P&L comes from spreads and fill slippage? | 2026-11-23 to 2026-11-25 | Indicative spreads and simulated paper fills | 9,785 quotes, median full spread 0.922% of mid. Two round trips totaled −$164. | Descriptive evidence only. |
| [short-premium](../results/research/short_premium_study.json) | 2026-11-25 | Does a defined-risk short straddle at the break earn a premium? | 2024-03-11 to 2026-03-13 | Bachelier with zero VRP, assumed 1% spread charge | 100-bps wings, mean +7.41/+9.93/+23.28 underlying bps on train/validation/holdout. | Conditional on modeled premium. |
