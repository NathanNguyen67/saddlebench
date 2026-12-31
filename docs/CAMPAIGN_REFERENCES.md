# Campaign references and the local scorer (December 2026)

> This describes an earlier, larger benchmark with other rules. It is not the 20-structure benchmark on the
> [website](https://henkelmangroup.github.io/saddlebench/); see the [README](../README.md) for that one.
> Its reference data is in a Hugging Face dataset that is currently private, so the commands that download data only work with
> access to it.

A benchmark for saddle-point searches on Meta's UMA potential. Each case is a seed minimum with a reference set: every
first-order saddle connected to that seed with a barrier below 1.0 eV. The reference comes from two independent search
campaigns per seed (Sella PRFO and a TS-BFGS dimer, each with SaddleMotif), each run until 100 consecutive random
searches found no new seed-connected reaction; every saddle was then reconverged and reconnected on UMA-S-1.2 and put
through one rule set. You run your search from the seed, and SaddleBench reports how many reference saddles your
predicted geometries recover. Scoring runs locally on CPU.

## Install

```sh
git clone https://github.com/henkelmangroup/saddlebench.git
cd saddlebench
python3.11 -m venv .venv && . .venv/bin/activate
python -m pip install "numpy==1.26.4" "scipy==1.13.1" "pyarrow==21.0.0" "ase==3.29.0" "huggingface_hub==2.4.0" .
export OPENBLAS_NUM_THREADS=1 HF_HUB_DISABLE_XET=1
```

Check the install with the bundled example (three frames for `case0001`: one reference saddle, the seed and a
randomly displaced saddle). It should report recall 0.19 at 0.20 Å (4 of 21 reference groups; 1 at 0.10 Å) and one
frame outside the reference:

```sh
saddlebench score --case-id case0001 --submission benchmarks/uma/quick_campaign.traj --recall-only --html quick.html
```

## Score your search

```sh
saddlebench cases --dataset literature                       # list confident cases
saddlebench seed --case-id case0001 --output seed.traj       # download a seed minimum
# ... run your saddle search from seed.traj; write one predicted saddle per frame (ASE .traj or extended XYZ),
#     keeping the seed's atom order, cell and periodic boundary conditions ...
saddlebench score --case-id case0001 --submission my.traj --recall-only --output my.json --html my.html
saddlebench score --dataset literature --submission-dir predictions --recall-only --output my.csv --html my.html
```

For a dataset, `predictions/` holds one `CASE_ID.traj` per case. Open the HTML report in a browser: it shows your
recall next to the baseline methods, per structure, and an explorer with every found and missed reference saddle.

**Matching.** A predicted frame recovers every reference saddle within 0.20 Å (core-drift maximum deviation, after
removing rigid drift). Recall is also reported at 0.10 and 0.05 Å, and weighted by rate (exp(−E<sub>b</sub>/kT) at
423 K, the same prefactor for every saddle), so missing the fastest escapes costs the most.

## Reference sets

| `--reference` | Model | Hugging Face data |
|---|---|---|
| `campaign-1p2` (default) | UMA-S-1.2; two-arm campaign, Dec 17 rule set | [`traingletrain/saddlebench-uma`, branch `campaign-1p2-20261217`](https://huggingface.co/datasets/traingletrain/saddlebench-uma/tree/campaign-1p2-20261217), pinned commit `348c693` |
| `uma-s-1p2` | UMA-S-1.2; earlier Dec 2 reference | branch `uma-s-1p2`, pinned commit `04776ed` |
| `nitro` | UMA-S-1.2.1 (`uma-s-1p2p1`), as found by the first campaign | former `main`, pinned commit `acdac15` |

The default reference has 147 seeds, 101 of them confident (both methods reached the stop rule), and 6,430 reference
saddle groups below 1 eV. Commands score confident seeds unless you pass `--include-unconfident`.

| Dataset | Seeds | Confident | Reference groups |
|---|---:|---:|---:|
| Literature (`literature` = `lit_oc20`, `lit_oc22`, `lit_bulk`, `lit_battery`; plus the Al and Pt test surfaces in `oc20`) | 45 | 36 | 2,353 |
| `oc20` | 30 | 23 | 1,145 |
| `oc22` | 30 | 24 | 456 |
| `lemat` | 18 | 12 | 651 |
| `mp20bat` | 24 | 6 | 1,825 |

**Rules.** A saddle is a reference reaction when it passes all of these (details in the export's `MANIFEST.json`):

1. Same minimum: within 0.2 Å and 5 meV; identical atoms may swap and symmetry copies count as the seed.
2. Same saddle: complete-link groups at 0.2 Å; the lowest-energy member represents the group.
3. First order: saddles that relax onto a minimum, or are second order where checked, are excluded.
4. Connected: exactly one DoubleMin side is the seed; a stalled side, or a product above the saddle, does not count.
5. Barrier from the seed below 1.0 eV on UMA-S-1.2.
6. Periodic slide: a collective move whose moving atoms connect to their own periodic image is excluded.
7. Seed: seeds where a small shake finds a lower state are removed until reseeded; `seeds.metastable` flags seeds
   with an exit below 25 meV into a lower state.
8. Confident: both search arms reached 100 random searches in a row with no new reaction.

Every excluded saddle is kept in `reference_excluded.parquet` with its rule; removed seeds are in `removed_seeds.json`.

## Baseline

```sh
saddlebench baseline --dataset all --recall-only --workers 4 --output baseline.csv --html baseline.html
```

The two campaign arms, every recorded search (random and SaddleMotif), on the 92 confident seeds that have recorded
attempts (2,122 eligible reference groups):

| Method | Searches (converged) | Groups found at 0.20 Å | Rate found (pooled) | Force calls |
|---|---:|---:|---:|---:|
| Sella PRFO (`sella_prfo_diag4_abs01`) | 87,337 (80,935) | 1,366 of 2,122 | 95.8% | 23.5 M |
| TS-BFGS dimer (`tsbfgs_dimer_rot4_frot01_r23_allprobes`) | 85,806 (83,063) | 1,567 of 2,122 | 85.9% | 36.5 M |

These searches built the reference, so their recall is optimistic compared with an independent method. The nine
seeds added on Dec 14 have no recorded attempts yet. The command takes about a minute after a first-run download.

## More

[DETAILS.md](DETAILS.md) covers the eligibility and aligned-slide rules, the explorer, timing, the Nitro-only
inputs (exact Search trajectories, SaddleMotif proposals), caching and known limitations.
