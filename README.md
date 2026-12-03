# SaddleBench UMA

A benchmark for saddle-point searches on Meta's UMA potential. Each case is a seed minimum with a reference set: every
saddle connected to that seed with a barrier below 1.0 eV, found by an exhaustive search campaign that ran until 200
consecutive random searches found nothing new. You run your search from the seed, and SaddleBench reports how many
reference saddles your predicted geometries recover. Scoring runs locally on CPU.

## Install

```sh
git clone https://github.com/NathanNguyen67/saddlebench.git
cd saddlebench
python3.11 -m venv .venv && . .venv/bin/activate
python -m pip install "numpy==1.26.4" "scipy==1.13.1" "pyarrow==21.0.0" "ase==3.29.0" "huggingface_hub==2.4.0" .
export OPENBLAS_NUM_THREADS=1 HF_HUB_DISABLE_XET=1
```

Check the install with the bundled example (four frames; it should find one of one reference saddle and report two
unmatched frames):

```sh
saddlebench score --case-id case0046 --submission benchmarks/uma/quick.traj --recall-only --html quick.html
```

## Score your search

```sh
saddlebench cases --dataset literature                       # list cases
saddlebench seed --case-id case0046 --output seed.traj       # download a seed minimum
# ... run your saddle search from seed.traj; write one predicted saddle per frame (ASE .traj or extended XYZ),
#     keeping the seed's atom order, cell and periodic boundary conditions ...
saddlebench score --case-id case0046 --submission my.traj --recall-only --output my.json --html my.html
saddlebench score --dataset literature --submission-dir predictions --recall-only --output my.csv --html my.html
```

For a dataset, `predictions/` holds one `CASE_ID.traj` per case. Open the HTML report in a browser: it shows your
recall next to the baseline methods, per structure, and an explorer with every found and missed reference saddle.

**Matching.** A predicted frame recovers every reference saddle within 0.20 Å (core-drift maximum deviation, after
removing rigid drift). Recall is also reported at 0.10 and 0.05 Å. Saddles where a whole layer or chain slides are
excluded.

## Reference sets

| `--reference` | Model | Hugging Face data |
|---|---|---|
| `uma-s-1p2` (default) | UMA-S-1.2; campaign saddles reconverged on this model | [`traingletrain/saddlebench-uma`, branch `uma-s-1p2`](https://huggingface.co/datasets/traingletrain/saddlebench-uma/tree/uma-s-1p2), pinned commit `04776ed` |
| `nitro` | UMA-S-1.2.1 (`uma-s-1p2p1`), as found by the campaign | [`main`](https://huggingface.co/datasets/traingletrain/saddlebench-uma/tree/main), pinned commit `acdac15` |

Score against the reference that matches the model your search uses. The `uma-s-1p2` reference has 125 seeds and
3,135 reference saddle groups below 1 eV. Seeds marked `seed_status = under_revision` in `cases.csv` will be replaced
in a later release and are scored like the others.

| Dataset | Structures |
|---|---|
| `lit_oc20`, `lit_oc22`, `lit_bulk`, `lit_battery` | Literature metal surfaces, oxide surfaces, bulk defects, battery materials (`literature` = all four) |
| `oc20`, `oc22`, `lemat`, `mp20bat` | Confident cases from those datasets |
| `all` | Every confident seed |

## Baseline

```sh
saddlebench baseline --dataset literature --recall-only --workers 4 --output baseline.csv --html baseline.html
```

Two methods, 500 random-start searches each per seed, on the 28 literature seeds of the benchmark cohort
(`uma-s-1p2` reference, 845 eligible saddle groups):

| Method | Converged searches | Groups found at 0.20 Å | SUs |
|---|---:|---:|---:|
| Sella PRFO (`sella_prfo_diag4_abs01`) | 12,798 of 14,000 | 423 of 845 | 19.2 |
| TS-BFGS dimer (`tsbfgs_dimer_rot4_frot01_r23_allprobes`) | 13,486 of 14,000 | 429 of 845 | 26.6 |
| Sella PRFO + SaddleMotif | | 467 of 845 | 19.4 |
| TS-BFGS dimer + SaddleMotif | | 504 of 845 | 26.8 |

SUs are TACC Lonestar6 service units: 1 SU per GPU-hour (an A100 node is 3 SU per hour with 3 GPUs) and 0.0089 SU
per CPU core-hour (a 16-core vm-small node is 0.143 SU per hour). Each search is charged its share of the GPU: several
searches shared each GPU, and summed attempt wall time would count that shared time about three times (per-attempt
values in `benchmarks/uma/gpu_share.parquet`). The SaddleMotif rows add proposals generated on CPU from each method's
own saddles (18 and 28 CPU core-hours); those proposals are not yet published for this reference (`--motif-dir` with
`scripts/generate_uma_motif.py` output).
These searches helped build the reference, so their recall is optimistic compared with an independent method. Per-structure
results and the Nitro numbers are in [benchmarks/uma/SUMMARY.md](benchmarks/uma/SUMMARY.md). The command takes about a
minute after a first-run download of about 2 GB.

## More

[docs/DETAILS.md](docs/DETAILS.md) covers the eligibility and aligned-slide rules, the explorer, timing, the Nitro-only
inputs (exact Search trajectories, SaddleMotif proposals), caching and known limitations.
