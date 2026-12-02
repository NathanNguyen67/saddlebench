# Confident literature benchmark

The two baseline methods ran 500 random-start attempts each on 36 seeds (`bench_20261118`). Twenty-eight of those seeds
qualify through an actual tail of at least 200 repeats or a mean shuffled tail of at least 200, and the same 28 are in
both references below. These attempts helped build the answer key, so their recall can be optimistic for an
independently evaluated method.

## uma-s-1p2 reference (default)

[`baseline_uma_s_1p2.csv`](baseline_uma_s_1p2.csv), 56 structure–method rows, scored against Hugging Face commit
`04776ed77178e6d192dab6ef3d0aaa3242e6cda5` (branch `uma-s-1p2`). Each converged attempt is scored with its saddle
reconverged on `uma-s-1p2`; 337 converged attempts whose saddle did not reconverge stay in the convergence
and cost totals without a scored geometry. Search outcomes, force calls and times are the Nitro campaign's.
26 aligned-slide groups are excluded, leaving 845 eligible groups per method.

| Method | Attempts | Converged | Reconverged frames scored | Groups found at 0.20 Å |
| --- | ---: | ---: | ---: | ---: |
| `sella_prfo_diag4_abs01` | 14,000 | 12,798 | 12,646 | 423 of 845 |
| `tsbfgs_dimer_rot4_frot01_r23_allprobes` | 14,000 | 13,486 | 13,301 | 429 of 845 |

## Nitro reference (`--reference nitro`)

[`baseline.csv`](baseline.csv), 56 structure–method rows, scored against the pinned Nitro (`uma-s-1p2p1`) revision
`acdac15b98282a9137a76c060913fcc0ce08462b` with the bundled attempt table and the public group representatives. The
3,404 converged attempts without a public representative stay in convergence and cost totals.
60 aligned-slide groups are excluded, leaving 1,256 eligible groups per method. Regenerated on 2026-12-02 with the
current scorer (credit for every match, current aligned-slide rule); the earlier file predated those changes.

| Method | Attempts | Converged | Public representative frames scored | Groups found at 0.20 Å |
| --- | ---: | ---: | ---: | ---: |
| `sella_prfo_diag4_abs01` | 14,000 | 12,798 | 11,352 | 650 of 1,256 |
| `tsbfgs_dimer_rot4_frot01_r23_allprobes` | 14,000 | 13,486 | 11,528 | 612 of 1,256 |

With the optional exact Search geometry ZIP, all 26,284 converged frames can be scored on the Nitro reference; that
run was not repeated with the current scorer. `AGGREGATES.csv` (rate-weighted and motif-augmented rows) was also not
regenerated and still reflects the earlier scorer and the Nitro reference.

See the [README](../../README.md) for the public commands, dataset selection, and instructions for scoring the ZIP.
