# Filtered 9:45 ORB structural study

**Status: pending_fresh_holdout / underpowered in this window.** Research only; deployment not authorized.

All data through 2026-03-13, including the former 49-session holdout, are **historical calibration / spent**. Fresh chronological holdout starts 2026-03-16 and requires 40 headline trades. No historical result can satisfy the gate.

Spec SHA-256: `ed7f25ace985ca41dc96570f60ce88e035b6d5620615863a42ba18513069274b`; data SHA-256: `1e279248bf80fbd78df0893b54906f0f218ef863aa01b094cc7b16f4d0668249`. 6 sessions excluded. Unadjusted per README; adjustment lineage unverified. Fresh provenance: not supplied. Fresh trading sessions: 0.

## Calibration comparison — net USD (trades), 5 bps + $1 per side

| Arm | calibration_2024 | calibration_2025 | spent_2026 | calibration_all | fresh_holdout |
|---|---:|---:|---:|---:|---:|
| arm0_baseline_2r | $-2,143.90 (202) | $-2,162.24 (247) | $-59.40 (49) | $-4,365.53 (498) | $0.00 (0) |
| arm1_min_width_30bps | $-487.05 (43) | $-768.86 (97) | $-21.89 (28) | $-1,277.80 (168) | $0.00 (0) |
| arm2_morning_cutoff_1100 | $-2,095.25 (195) | $-2,130.20 (242) | $-44.22 (48) | $-4,269.66 (485) | $0.00 (0) |
| arm3_sma20_trend_align | $-1,472.89 (137) | $-1,460.76 (177) | $-285.22 (27) | $-3,218.87 (341) | $0.00 (0) |
| arm4_combined_1_5r | $-272.07 (19) | $-181.65 (50) | $-41.86 (12) | $-495.57 (81) | $0.00 (0) |
| arm0_baseline_2r_uncapped | $-4,105.37 (202) | $-4,032.96 (247) | $5.83 (49) | $-8,132.50 (498) | $0.00 (0) |
| spy_orb | $-668.64 (115) | $-908.71 (148) | $-72.57 (28) | $-1,649.93 (291) | $0.00 (0) |

Uncapped arm0 exactly reconciles the Study 9 ledger. Capped arm0 is the preregistered comparator. Frozen spy_orb retains its cash cap, cost-aware sizing, long-only signals, midpoint stop, and 1R target. Fixed $5,000 sleeve; assumed borrow availability, no financing/locates/liquidation model.

## Costs and risk units

Each cost cell: net USD / mean net trade R. R is actual shares × stop distance.

| Cohort | Arm | Trades | 0 bps | 5 bps | 10 bps | 20 bps |
|---|---|---:|---:|---:|---:|---:|
| calibration_2024 | arm0_baseline_2r | 202 | 194.88 / 0.0493 | -2,143.90 / -0.4572 | -4,078.67 / -0.8766 | -7,948.22 / -1.7155 |
| calibration_2024 | arm1_min_width_30bps | 43 | -12.52 / -0.0194 | -487.05 / -0.2875 | -875.58 / -0.5074 | -1,652.64 / -0.9472 |
| calibration_2024 | arm2_morning_cutoff_1100 | 195 | 161.15 / 0.0410 | -2,095.25 / -0.4639 | -3,961.64 / -0.8819 | -7,694.43 / -1.7181 |
| calibration_2024 | arm3_sma20_trend_align | 137 | 118.32 / 0.0327 | -1,472.89 / -0.4917 | -2,790.11 / -0.9261 | -5,424.54 / -1.7949 |
| calibration_2024 | arm4_combined_1_5r | 19 | -57.33 / -0.1092 | -272.07 / -0.3808 | -448.81 / -0.6045 | -802.29 / -1.0520 |
| calibration_2024 | arm0_baseline_2r_uncapped | 202 | 483.84 / 0.0493 | -4,105.37 / -0.4108 | -8,290.57 / -0.8303 | -16,660.99 / -1.6692 |
| calibration_2024 | spy_orb | 115 | 102.25 / 0.0609 | -668.64 / -1.0619 | -1,209.54 / -1.8496 | -2,291.32 / -3.4252 |
| calibration_2025 | arm0_baseline_2r | 247 | 588.92 / 0.0719 | -2,162.24 / -0.3664 | -4,419.40 / -0.7275 | -8,933.72 / -1.4499 |
| calibration_2025 | arm1_min_width_30bps | 97 | 239.12 / 0.0784 | -768.86 / -0.1662 | -1,582.84 / -0.3642 | -3,210.80 / -0.7601 |
| calibration_2025 | arm2_morning_cutoff_1100 | 242 | 574.15 / 0.0709 | -2,130.20 / -0.3713 | -4,350.54 / -0.7358 | -8,791.23 / -1.4649 |
| calibration_2025 | arm3_sma20_trend_align | 177 | 508.69 / 0.0767 | -1,460.76 / -0.3672 | -3,076.21 / -0.7331 | -6,307.11 / -1.4648 |
| calibration_2025 | arm4_combined_1_5r | 50 | 337.61 / 0.1700 | -181.65 / -0.0731 | -600.90 / -0.2699 | -1,439.40 / -0.6634 |
| calibration_2025 | arm0_baseline_2r_uncapped | 247 | 843.67 / 0.0719 | -4,032.96 / -0.3303 | -8,415.60 / -0.6915 | -17,180.86 / -1.4138 |
| calibration_2025 | spy_orb | 148 | 78.78 / 0.0362 | -908.71 / -0.8944 | -1,600.20 / -1.5463 | -2,983.19 / -2.8500 |
| spent_2026 | arm0_baseline_2r | 49 | 475.97 / 0.3264 | -59.40 / -0.0252 | -496.77 / -0.3139 | -1,371.51 / -0.8912 |
| spent_2026 | arm1_min_width_30bps | 28 | 269.05 / 0.2205 | -21.89 / -0.0207 | -256.83 / -0.2160 | -726.71 / -0.6066 |
| spent_2026 | arm2_morning_cutoff_1100 | 48 | 479.47 / 0.3352 | -44.22 / -0.0172 | -471.91 / -0.3064 | -1,327.30 / -0.8849 |
| spent_2026 | arm3_sma20_trend_align | 27 | 13.89 / 0.0365 | -285.22 / -0.3458 | -530.34 / -0.6603 | -1,020.58 / -1.2895 |
| spent_2026 | arm4_combined_1_5r | 12 | 83.04 / 0.1695 | -41.86 / -0.0773 | -142.75 / -0.2772 | -344.53 / -0.6770 |
| spent_2026 | arm0_baseline_2r_uncapped | 49 | 793.20 / 0.3264 | 5.83 / -0.0035 | -683.53 / -0.2921 | -2,062.26 / -0.8695 |
| spent_2026 | spy_orb | 28 | 118.04 / 0.3077 | -72.57 / -0.3943 | -207.18 / -0.8902 | -476.40 / -1.8822 |
| calibration_all | arm0_baseline_2r | 498 | 1,259.77 / 0.0877 | -4,365.53 / -0.3696 | -8,994.84 / -0.7473 | -18,253.45 / -1.5026 |
| calibration_all | arm1_min_width_30bps | 168 | 495.65 / 0.0771 | -1,277.80 / -0.1730 | -2,715.25 / -0.3762 | -5,590.16 / -0.7824 |
| calibration_all | arm2_morning_cutoff_1100 | 485 | 1,214.77 / 0.0850 | -4,269.66 / -0.3734 | -8,784.10 / -0.7521 | -17,812.96 / -1.5093 |
| calibration_all | arm3_sma20_trend_align | 341 | 640.91 / 0.0558 | -3,218.87 / -0.4155 | -6,396.66 / -0.8049 | -12,752.23 / -1.5835 |
| calibration_all | arm4_combined_1_5r | 81 | 363.32 / 0.1044 | -495.57 / -0.1459 | -1,192.46 / -0.3495 | -2,586.23 / -0.7566 |
| calibration_all | arm0_baseline_2r_uncapped | 498 | 2,120.71 / 0.0877 | -8,132.50 / -0.3308 | -17,389.70 / -0.7085 | -35,904.11 / -1.4638 |
| calibration_all | spy_orb | 291 | 299.07 / 0.0721 | -1,649.93 / -0.9124 | -3,016.92 / -1.6030 | -5,750.91 / -2.9842 |
| fresh_holdout | arm0_baseline_2r | 0 | 0.00 / — | 0.00 / — | 0.00 / — | 0.00 / — |
| fresh_holdout | arm1_min_width_30bps | 0 | 0.00 / — | 0.00 / — | 0.00 / — | 0.00 / — |
| fresh_holdout | arm2_morning_cutoff_1100 | 0 | 0.00 / — | 0.00 / — | 0.00 / — | 0.00 / — |
| fresh_holdout | arm3_sma20_trend_align | 0 | 0.00 / — | 0.00 / — | 0.00 / — | 0.00 / — |
| fresh_holdout | arm4_combined_1_5r | 0 | 0.00 / — | 0.00 / — | 0.00 / — | 0.00 / — |
| fresh_holdout | arm0_baseline_2r_uncapped | 0 | 0.00 / — | 0.00 / — | 0.00 / — | 0.00 / — |
| fresh_holdout | spy_orb | 0 | 0.00 / — | 0.00 / — | 0.00 / — | 0.00 / — |

## Diagnostics at 5 bps + $1/side

Exit mix = target / stop / flat at 15:55 (%). Drawdown uses realized session-close equity. A dash is undefined (e.g., no losing trades for PF). Cap hits count binding sizing caps; wide risk counts R > $50. Frozen ORB uses its own sizing, not the $10k ceiling.

| Cohort | Arm | Long / short | Win % | Avg win / loss R | PF | Exit mix % | Cap / wide R | Max DD $ | Worst $ | Loss streak | 95% mean $/session CI | Raw / adj p |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| calibration_2024 | arm0_baseline_2r | 95 / 107 | 36.6 | 1.134 / -1.377 | 0.52 | 24.3 / 54.0 / 21.8 | 183 / 0 | 2,177.14 | -61.81 | 11 | -15.43 / -5.33 | 1.0000 / 1.0000 |
| calibration_2024 | arm1_min_width_30bps | 19 / 24 | 39.5 | 0.967 / -1.108 | 0.59 | 14.0 / 48.8 / 37.2 | 26 / 0 | 600.06 | -60.52 | 5 | -5.51 / 0.86 | 0.9315 / 1.0000 |
| calibration_2024 | arm2_morning_cutoff_1100 | 93 / 102 | 36.9 | 1.130 / -1.397 | 0.52 | 24.1 / 54.9 / 21.0 | 176 / 0 | 2,128.49 | -61.81 | 11 | -15.15 / -5.20 | 1.0000 / 1.0000 |
| calibration_2024 | arm3_sma20_trend_align | 102 / 35 | 35.0 | 1.155 / -1.380 | 0.50 | 22.6 / 54.7 / 22.6 | 127 / 0 | 1,584.10 | -61.71 | 9 | -11.08 / -3.26 | 0.9995 / 1.0000 |
| calibration_2024 | arm4_combined_1_5r | 8 / 11 | 36.8 | 1.005 / -1.189 | 0.54 | 21.1 / 52.6 / 26.3 | 12 / 0 | 321.72 | -59.57 | 4 | -3.45 / 0.75 | 0.9020 / 1.0000 |
| calibration_2024 | arm0_baseline_2r_uncapped | 95 / 107 | 36.6 | 1.181 / -1.331 | 0.51 | 24.3 / 54.0 / 21.8 | 0 / 0 | 4,151.83 | -109.01 | 11 | -28.99 / -11.43 | 1.0000 / 1.0000 |
| calibration_2024 | spy_orb | 115 / 0 | 23.5 | 0.340 / -1.492 | 0.17 | 53.0 / 47.0 / 0.0 | 0 / 0 | 680.95 | -23.39 | 15 | -4.24 / -2.32 | 1.0000 / 1.0000 |
| calibration_2025 | arm0_baseline_2r | 125 / 122 | 36.8 | 1.112 / -1.229 | 0.60 | 18.6 / 48.2 / 33.2 | 194 / 0 | 2,231.81 | -60.26 | 10 | -13.52 / -3.64 | 1.0000 / 1.0000 |
| calibration_2025 | arm1_min_width_30bps | 50 / 47 | 40.2 | 1.132 / -1.039 | 0.71 | 15.5 / 46.4 / 38.1 | 46 / 0 | 920.74 | -60.26 | 8 | -7.09 / 0.86 | 0.9365 / 1.0000 |
| calibration_2025 | arm2_morning_cutoff_1100 | 123 / 119 | 36.4 | 1.139 / -1.234 | 0.60 | 19.0 / 48.8 / 32.2 | 191 / 0 | 2,190.44 | -60.26 | 10 | -13.39 / -3.48 | 1.0000 / 1.0000 |
| calibration_2025 | arm3_sma20_trend_align | 131 / 46 | 37.3 | 0.997 / -1.179 | 0.60 | 14.7 / 45.2 / 40.1 | 140 / 0 | 1,720.28 | -60.26 | 6 | -9.80 / -1.70 | 0.9980 / 1.0000 |
| calibration_2025 | arm4_combined_1_5r | 22 / 28 | 44.0 | 1.130 / -1.019 | 0.86 | 38.0 / 42.0 / 20.0 | 25 / 0 | 596.65 | -60.26 | 10 | -3.56 / 1.98 | 0.6977 / 1.0000 |
| calibration_2025 | arm0_baseline_2r_uncapped | 125 / 122 | 37.2 | 1.132 / -1.199 | 0.56 | 18.6 / 48.2 / 33.2 | 0 / 0 | 4,102.19 | -106.13 | 10 | -23.74 / -8.56 | 1.0000 / 1.0000 |
| calibration_2025 | spy_orb | 148 / 0 | 35.1 | 0.349 / -1.568 | 0.22 | 51.4 / 48.0 / 0.7 | 0 / 0 | 908.71 | -38.54 | 10 | -4.79 / -2.57 | 1.0000 / 1.0000 |
| spent_2026 | arm0_baseline_2r | 24 / 25 | 49.0 | 0.976 / -0.986 | 0.93 | 24.5 / 30.6 / 44.9 | 34 / 0 | 287.14 | -58.60 | 5 | -12.36 / 10.08 | 0.5642 / 1.0000 |
| spent_2026 | arm1_min_width_30bps | 16 / 12 | 50.0 | 0.777 / -0.818 | 0.96 | 14.3 / 25.0 / 60.7 | 14 / 0 | 250.59 | -58.60 | 4 | -9.09 / 8.20 | 0.5257 / 1.0000 |
| spent_2026 | arm2_morning_cutoff_1100 | 24 / 24 | 50.0 | 0.976 / -1.010 | 0.95 | 25.0 / 31.2 / 43.8 | 33 / 0 | 287.14 | -58.60 | 5 | -12.01 / 10.51 | 0.5507 / 1.0000 |
| spent_2026 | arm3_sma20_trend_align | 13 / 14 | 33.3 | 1.106 / -1.071 | 0.54 | 18.5 / 44.4 / 37.0 | 21 / 0 | 381.27 | -58.60 | 5 | -14.54 / 2.74 | 0.9100 / 1.0000 |
| spent_2026 | arm4_combined_1_5r | 3 / 9 | 41.7 | 1.093 / -0.913 | 0.85 | 33.3 / 41.7 / 25.0 | 6 / 0 | 166.86 | -58.60 | 3 | -7.51 / 5.80 | 0.6022 / 1.0000 |
| spent_2026 | arm0_baseline_2r_uncapped | 24 / 25 | 49.0 | 1.000 / -0.966 | 1.00 | 24.5 / 30.6 / 44.9 | 0 / 0 | 343.96 | -80.42 | 5 | -15.22 / 15.27 | 0.4763 / 1.0000 |
| spent_2026 | spy_orb | 28 / 0 | 53.6 | 0.395 / -1.305 | 0.56 | 57.1 / 32.1 / 10.7 | 0 / 0 | 87.95 | -25.61 | 3 | -3.91 / 0.86 | 0.8956 / 1.0000 |
| calibration_all | arm0_baseline_2r | 244 / 254 | 38.0 | 1.104 / -1.271 | 0.59 | 21.5 / 48.8 / 29.7 | 411 / 0 | 4,557.63 | -61.81 | 11 | -11.95 / -5.48 | 1.0000 / 1.0000 |
| calibration_all | arm1_min_width_30bps | 85 / 83 | 41.7 | 1.021 / -1.026 | 0.70 | 14.9 / 43.5 / 41.7 | 86 / 0 | 1,353.84 | -60.52 | 8 | -4.94 / -0.02 | 0.9830 / 1.0000 |
| calibration_all | arm2_morning_cutoff_1100 | 240 / 245 | 37.9 | 1.115 / -1.283 | 0.59 | 21.6 / 49.5 / 28.9 | 400 / 0 | 4,474.96 | -61.81 | 11 | -11.82 / -5.26 | 1.0000 / 1.0000 |
| calibration_all | arm3_sma20_trend_align | 246 / 95 | 36.1 | 1.067 / -1.252 | 0.55 | 18.2 / 49.0 / 32.8 | 288 / 0 | 3,392.89 | -61.71 | 9 | -9.12 / -3.84 | 1.0000 / 1.0000 |
| calibration_all | arm4_combined_1_5r | 33 / 48 | 42.0 | 1.099 / -1.046 | 0.77 | 33.3 / 44.4 / 22.2 | 43 / 0 | 692.70 | -60.26 | 10 | -2.72 / 0.76 | 0.8701 / 1.0000 |
| calibration_all | arm0_baseline_2r_uncapped | 244 / 254 | 38.2 | 1.135 / -1.235 | 0.56 | 21.5 / 48.8 / 29.7 | 0 / 0 | 8,482.29 | -109.01 | 11 | -21.51 / -10.98 | 1.0000 / 1.0000 |
| calibration_all | spy_orb | 291 / 0 | 32.3 | 0.354 / -1.517 | 0.23 | 52.6 / 46.0 / 1.4 | 0 / 0 | 1,677.61 | -38.54 | 15 | -4.03 / -2.59 | 1.0000 / 1.0000 |
| fresh_holdout | arm0_baseline_2r | 0 / 0 | — | — / — | — | — / — / — | 0 / 0 | 0.00 | — | 0 | — | — |
| fresh_holdout | arm1_min_width_30bps | 0 / 0 | — | — / — | — | — / — / — | 0 / 0 | 0.00 | — | 0 | — | — |
| fresh_holdout | arm2_morning_cutoff_1100 | 0 / 0 | — | — / — | — | — / — / — | 0 / 0 | 0.00 | — | 0 | — | — |
| fresh_holdout | arm3_sma20_trend_align | 0 / 0 | — | — / — | — | — / — / — | 0 / 0 | 0.00 | — | 0 | — | — |
| fresh_holdout | arm4_combined_1_5r | 0 / 0 | — | — / — | — | — / — / — | 0 / 0 | 0.00 | — | 0 | — | — |
| fresh_holdout | arm0_baseline_2r_uncapped | 0 / 0 | — | — / — | — | — / — / — | 0 / 0 | 0.00 | — | 0 | — | — |
| fresh_holdout | spy_orb | 0 / 0 | — | — / — | — | — / — / — | 0 / 0 | 0.00 | — | 0 | — | — |

### Direction split (descriptive only)

| Cohort | Arm | Direction | Trades | Net USD | Win % | Avg win / loss R | PF |
|---|---|---|---:|---:|---:|---:|---:|
| calibration_2024 | arm0_baseline_2r | long | 95 | -1,032.48 | 38.9 | 1.062 / -1.471 | 0.49 |
| calibration_2024 | arm0_baseline_2r | short | 107 | -1,111.41 | 34.6 | 1.206 / -1.300 | 0.54 |
| calibration_2024 | arm1_min_width_30bps | long | 19 | -197.17 | 42.1 | 0.950 / -1.177 | 0.62 |
| calibration_2024 | arm1_min_width_30bps | short | 24 | -289.88 | 37.5 | 0.982 / -1.057 | 0.57 |
| calibration_2024 | arm2_morning_cutoff_1100 | long | 93 | -992.18 | 39.8 | 1.062 / -1.491 | 0.50 |
| calibration_2024 | arm2_morning_cutoff_1100 | short | 102 | -1,103.06 | 34.3 | 1.203 / -1.319 | 0.53 |
| calibration_2024 | arm3_sma20_trend_align | long | 102 | -1,261.61 | 34.3 | 1.053 / -1.455 | 0.38 |
| calibration_2024 | arm3_sma20_trend_align | short | 35 | -211.28 | 37.1 | 1.429 / -1.151 | 0.77 |
| calibration_2024 | arm4_combined_1_5r | long | 8 | -219.56 | 25.0 | 0.504 / -1.113 | 0.16 |
| calibration_2024 | arm4_combined_1_5r | short | 11 | -52.50 | 45.5 | 1.205 / -1.265 | 0.84 |
| calibration_2024 | arm0_baseline_2r_uncapped | long | 95 | -2,037.56 | 38.9 | 1.112 / -1.419 | 0.50 |
| calibration_2024 | arm0_baseline_2r_uncapped | short | 107 | -2,067.81 | 34.6 | 1.250 / -1.258 | 0.52 |
| calibration_2024 | spy_orb | long | 115 | -668.64 | 23.5 | 0.340 / -1.492 | 0.17 |
| calibration_2024 | spy_orb | short | 0 | 0.00 | — | — / — | — |
| calibration_2025 | arm0_baseline_2r | long | 125 | -1,291.87 | 36.8 | 0.998 / -1.224 | 0.53 |
| calibration_2025 | arm0_baseline_2r | short | 122 | -870.37 | 36.9 | 1.230 / -1.234 | 0.67 |
| calibration_2025 | arm1_min_width_30bps | long | 50 | -439.38 | 42.0 | 1.033 / -1.042 | 0.67 |
| calibration_2025 | arm1_min_width_30bps | short | 47 | -329.48 | 38.3 | 1.247 / -1.036 | 0.75 |
| calibration_2025 | arm2_morning_cutoff_1100 | long | 123 | -1,320.72 | 35.8 | 1.024 / -1.224 | 0.52 |
| calibration_2025 | arm2_morning_cutoff_1100 | short | 119 | -809.48 | 37.0 | 1.255 / -1.245 | 0.69 |
| calibration_2025 | arm3_sma20_trend_align | long | 131 | -1,141.99 | 36.6 | 0.932 / -1.222 | 0.52 |
| calibration_2025 | arm3_sma20_trend_align | short | 46 | -318.77 | 39.1 | 1.171 / -1.050 | 0.74 |
| calibration_2025 | arm4_combined_1_5r | long | 22 | -35.12 | 45.5 | 1.075 / -0.925 | 0.92 |
| calibration_2025 | arm4_combined_1_5r | short | 28 | -146.52 | 42.9 | 1.176 / -1.089 | 0.82 |
| calibration_2025 | arm0_baseline_2r_uncapped | long | 125 | -2,300.93 | 37.6 | 1.007 / -1.202 | 0.50 |
| calibration_2025 | arm0_baseline_2r_uncapped | short | 122 | -1,732.03 | 36.9 | 1.263 / -1.195 | 0.62 |
| calibration_2025 | spy_orb | long | 148 | -908.71 | 35.1 | 0.349 / -1.568 | 0.22 |
| calibration_2025 | spy_orb | short | 0 | 0.00 | — | — / — | — |
| spent_2026 | arm0_baseline_2r | long | 24 | -79.74 | 54.2 | 0.544 / -0.869 | 0.75 |
| spent_2026 | arm0_baseline_2r | short | 25 | 20.34 | 44.0 | 1.486 / -1.078 | 1.04 |
| spent_2026 | arm1_min_width_30bps | long | 16 | -15.44 | 62.5 | 0.398 / -0.852 | 0.92 |
| spent_2026 | arm1_min_width_30bps | short | 12 | -6.45 | 33.3 | 1.724 / -0.793 | 0.98 |
| spent_2026 | arm2_morning_cutoff_1100 | long | 24 | -79.74 | 54.2 | 0.544 / -0.869 | 0.75 |
| spent_2026 | arm2_morning_cutoff_1100 | short | 24 | 35.52 | 45.8 | 1.486 / -1.130 | 1.07 |
| spent_2026 | arm3_sma20_trend_align | long | 13 | -124.39 | 38.5 | 0.840 / -1.100 | 0.43 |
| spent_2026 | arm3_sma20_trend_align | short | 14 | -160.84 | 28.6 | 1.438 / -1.049 | 0.61 |
| spent_2026 | arm4_combined_1_5r | long | 3 | -26.82 | 33.3 | 0.497 / -0.719 | 0.42 |
| spent_2026 | arm4_combined_1_5r | short | 9 | -15.04 | 44.4 | 1.242 / -0.991 | 0.94 |
| spent_2026 | arm0_baseline_2r_uncapped | long | 24 | -93.96 | 54.2 | 0.563 / -0.846 | 0.79 |
| spent_2026 | arm0_baseline_2r_uncapped | short | 25 | 99.79 | 44.0 | 1.515 / -1.061 | 1.14 |
| spent_2026 | spy_orb | long | 28 | -72.57 | 53.6 | 0.395 / -1.305 | 0.56 |
| spent_2026 | spy_orb | short | 0 | 0.00 | — | — / — | — |
| calibration_all | arm0_baseline_2r | long | 244 | -2,404.09 | 39.3 | 0.961 / -1.294 | 0.53 |
| calibration_all | arm0_baseline_2r | short | 254 | -1,961.45 | 36.6 | 1.251 / -1.249 | 0.65 |
| calibration_all | arm1_min_width_30bps | long | 85 | -651.99 | 45.9 | 0.853 / -1.050 | 0.68 |
| calibration_all | arm1_min_width_30bps | short | 83 | -625.81 | 37.3 | 1.232 / -1.005 | 0.72 |
| calibration_all | arm2_morning_cutoff_1100 | long | 240 | -2,392.64 | 39.2 | 0.973 / -1.300 | 0.53 |
| calibration_all | arm2_morning_cutoff_1100 | short | 245 | -1,877.03 | 36.7 | 1.263 / -1.267 | 0.66 |
| calibration_all | arm3_sma20_trend_align | long | 246 | -2,527.99 | 35.8 | 0.975 / -1.314 | 0.45 |
| calibration_all | arm3_sma20_trend_align | short | 95 | -690.89 | 36.8 | 1.297 / -1.087 | 0.73 |
| calibration_all | arm4_combined_1_5r | long | 33 | -281.50 | 39.4 | 0.943 / -0.961 | 0.63 |
| calibration_all | arm4_combined_1_5r | short | 48 | -214.07 | 43.8 | 1.196 / -1.110 | 0.84 |
| calibration_all | arm0_baseline_2r_uncapped | long | 244 | -4,432.45 | 39.8 | 0.988 / -1.261 | 0.51 |
| calibration_all | arm0_baseline_2r_uncapped | short | 254 | -3,700.05 | 36.6 | 1.288 / -1.211 | 0.61 |
| calibration_all | spy_orb | long | 291 | -1,649.93 | 32.3 | 0.354 / -1.517 | 0.23 |
| calibration_all | spy_orb | short | 0 | 0.00 | — | — / — | — |
| fresh_holdout | arm0_baseline_2r | long | 0 | 0.00 | — | — / — | — |
| fresh_holdout | arm0_baseline_2r | short | 0 | 0.00 | — | — / — | — |
| fresh_holdout | arm1_min_width_30bps | long | 0 | 0.00 | — | — / — | — |
| fresh_holdout | arm1_min_width_30bps | short | 0 | 0.00 | — | — / — | — |
| fresh_holdout | arm2_morning_cutoff_1100 | long | 0 | 0.00 | — | — / — | — |
| fresh_holdout | arm2_morning_cutoff_1100 | short | 0 | 0.00 | — | — / — | — |
| fresh_holdout | arm3_sma20_trend_align | long | 0 | 0.00 | — | — / — | — |
| fresh_holdout | arm3_sma20_trend_align | short | 0 | 0.00 | — | — / — | — |
| fresh_holdout | arm4_combined_1_5r | long | 0 | 0.00 | — | — / — | — |
| fresh_holdout | arm4_combined_1_5r | short | 0 | 0.00 | — | — / — | — |
| fresh_holdout | arm0_baseline_2r_uncapped | long | 0 | 0.00 | — | — / — | — |
| fresh_holdout | arm0_baseline_2r_uncapped | short | 0 | 0.00 | — | — / — | — |
| fresh_holdout | spy_orb | long | 0 | 0.00 | — | — / — | — |
| fresh_holdout | spy_orb | short | 0 | 0.00 | — | — / — | — |

## Share-matched random timing diagnostic

Retain date, direction and exactly the headline shares. Sample valid morning grid opens within the notional ceiling using seed 945, 2,000 paths. R uses each control's own stop distance. This conditions on hindsight direction and selection; it is not a prospectively tradeable control and does not isolate directional skill.

| Cohort | Trades/path | 0 bps USD / R | 5 bps USD / R | 10 bps USD / R | 20 bps USD / R | Mean paired advantage $/session (95% CI) |
|---|---:|---:|---:|---:|---:|---:|
| calibration_2024 | 19 | -179.90 / -0.1278 | -394.66 / -1.0907 | -571.42 / -1.8871 | -924.94 / -3.4798 | 0.61 [-0.84, 2.58] |
| calibration_2025 | 50 | 149.39 / 0.1127 | -369.88 / -0.4023 | -789.15 / -0.8138 | -1,627.69 / -1.6368 | 0.76 [-1.01, 2.72] |
| spent_2026 | 12 | 30.96 / 0.1098 | -93.99 / -0.6686 | -194.94 / -1.2899 | -396.85 / -2.5324 | 1.06 [-1.44, 3.74] |
| calibration_all | 81 | 0.46 / 0.0559 | -858.53 / -0.6032 | -1,555.51 / -1.1361 | -2,949.48 / -2.2018 | 0.73 [-0.38, 2.01] |
| fresh_holdout | 0 | 0.00 / — | 0.00 / — | 0.00 / — | 0.00 / — | — — |

Bootstrap: 2,000 percentile IID session draws including idle sessions, seed 19. Raw p is one-sided zero-centered bootstrap; Bonferroni m=32 (25 prior registry rows + seven current views); prior within-study searches are not fully counted. Historical inference is descriptive only.

Fresh gate: >=40 traded headline sessions, positive net at 5 bps + $1/side, 95% lower bound >0, strictly better net than BOTH capped arm0 and frozen spy_orb on identical sessions. Independent provenance required; no automatic deployment.

Run `python filtered_945_orb.py` from repo root. For independently verified unseen data, use `--fresh-csv PATH --fresh-provenance REFERENCE` with fresh-only minutes and the documented independent provenance reference. [Full JSON metrics and ledgers](filtered_945_orb_study.json).
