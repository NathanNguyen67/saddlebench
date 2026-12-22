"""saddlebench analyze: one self-contained HTML page to find out what a method finds and misses.

Every reference saddle in scope, with the attributes a method developer filters on (barriers, how many atoms move, how
collective the move is, which elements move, data flags), and whether your submission and each baseline method found
it. Filters update the counts live; a filtered set can be saved and re-scored with `saddlebench score --references`.
"""
import argparse
from collections import defaultdict
from datetime import datetime, timezone
from importlib.resources import files
import json
from pathlib import Path
import re
import sys

import numpy as np
from ase.data import chemical_symbols
from ase.io import iread

from saddlebench.reference.uma import UmaDataset, confidence_sources
from saddlebench.scoring.uma import THRESHOLDS, UmaScoring, geometry, load_subset
from saddlebench.uma_catalog import add_dataset_argument, add_reference_argument, check_dataset, select_cases
from saddlebench.uma_metrics import METHOD_LABELS

MOVER_A = 0.1        # atoms shown in the viewer: moved more than this (seed -> saddle or seed -> product)


def displacement(a, b):
    """b - a, minimum image, with the rigid drift of the least-moving half removed (the matching convention)."""
    cell = np.asarray(a.cell.array, float)
    inv = np.linalg.inv(cell)
    d = b.positions - a.positions
    f = d @ inv
    d = (f - np.round(f)) @ cell
    n = np.linalg.norm(d, axis=1)
    d = d - d[n <= np.median(n)].mean(0)
    f = d @ inv
    return (f - np.round(f)) @ cell


def move_stats(d, numbers):
    n = np.linalg.norm(d, axis=1)
    w = n ** 2
    elements = sorted({chemical_symbols[numbers[i]] for i in np.flatnonzero(n > 0.3)})
    lead = chemical_symbols[numbers[int(np.argmax(n))]]
    return dict(max_disp=round(float(n.max()), 3), movers=int((n > 0.3).sum()), movers5=int((n > 0.5).sum()),
                pr=round(float(w.sum() ** 2 / max((w ** 2).sum(), 1e-30)), 2), elements=elements, lead=lead), n


def tiers(by_threshold, sid):
    """-1 = the method did not run on this seed, 0 = not found, 1 = within 0.20 A, 2 = within 0.10 A, 3 = within 0.05 A."""
    if by_threshold is None:
        return -1
    if not by_threshold:
        return 0
    t = 0
    for i, cut in enumerate(THRESHOLDS):
        if sid in set(by_threshold.get(f"{cut:.2f}", ())):
            t = i + 1
    return t


def submission_matches(scoring, seeds, directory):
    out = {}
    by_parent = defaultdict(list)
    for seed in seeds:
        by_parent[seed["parent_id"]].append(seed)
    for parent, group in by_parent.items():
        scorers = scoring.structure(parent, [s["minimum_id"] for s in group])
        for seed in group:
            path = next((p for p in (directory / f"{seed['case_id']}.traj", directory / f"{seed['case_id']}.extxyz")
                         if p.is_file()), None)
            predictions = (geometry(a, arrays=True) for a in iread(path, index=":")) if path else ()
            report = scorers[seed["minimum_id"]].score(predictions, group_outside=False)
            out[seed["minimum_id"]] = dict(report["matched_saddle_ids_by_threshold"], _file=path is not None,
                                           _n=report["predictions_scored"])
    return out


_LIT = None


def seed_name(parent):
    """Short human name for a seed: the literature code and system (B01, Li0.5FePO4) or dataset + structure id."""
    global _LIT
    if _LIT is None:
        _LIT = json.loads(files("saddlebench.reference").joinpath("uma_literature.json").read_text())
    m = re.search(r":([BCLO]\d\d)", parent)
    if m and m.group(1) in _LIT:
        system = re.sub(r"\s*\(.*\)$", "", _LIT[m.group(1)].get("system") or "")
        token = re.split(r"_p?v20\d{6}", parent.partition(":")[2])[0]
        token = re.sub(r"_cf$", "", re.sub(r"^([BCLO]\d\d)v\d+[a-z]?", r"\1", token))
        return token, system
    prefix, _, rest = parent.partition(":")
    ident = re.split(r"_(?:pv|v|un|cf)20\d{6}|_cf_", rest)[0]
    return f"{ {'mp20bat': 'MP', 'lemat': 'LeMat', 'oc20': 'OC20', 'oc22': 'OC22'}.get(prefix, prefix)} {ident}", ""


def build_payload(args, dataset, scoring, seeds):
    methods, matched = [], {}
    if args.submission_dir:
        methods.append(dict(id="submission", label=args.label))
        for mid, m in submission_matches(scoring, seeds, args.submission_dir).items():
            matched[(mid, "submission")] = m
    if not args.no_baseline:
        from saddlebench.uma_baseline import default_comparison
        rows, baseline_matched, _ = default_comparison(scoring, {s["minimum_id"] for s in seeds},
                                                       cache_dir=args.cache_dir, workers=args.workers)
        for mid_method, found in baseline_matched.items():
            matched[mid_method] = found
        for mid_method in sorted({k[1] for k in baseline_matched}):
            methods.append(dict(id=mid_method, label=METHOD_LABELS.get(mid_method, mid_method)))
    mids = {s["minimum_id"]: s for s in seeds}
    refs = [(mid, sid, row) for mid in mids for sid, row in sorted(scoring.references[mid].items())]
    saddles = {r["saddle_id"]: r for r in dataset.table(
        "saddles", columns=["saddle_id", "geometry_path", "geometry_index", "fmax", "hessian_status"]).to_pylist()}
    pairs = {}
    for r in dataset.table("endpoint_pairs", columns=["saddle_id", "minimum_a", "minimum_b"]).to_pylist():
        pairs.setdefault(r["saddle_id"], r)
    minima = {r["minimum_id"]: r for r in dataset.table(
        "minima", columns=["minimum_id", "geometry_path", "geometry_index"]).to_pylist()}
    features = {}
    if dataset.has("reference_features.parquet"):
        for r in dataset.table("reference_features").to_pylist():
            features[r["saddle_id"]] = r
    want = {}
    for mid, s in mids.items():
        want[mid] = s
    for mid, sid, _ in refs:
        if sid in saddles:
            want[sid] = saddles[sid]
        p = pairs.get(sid)
        if p:
            other = p["minimum_b"] if p["minimum_a"] == mid else p["minimum_a"]
            if other in minima and other != mid:
                want[other] = minima[other]
    frames = dict(dataset.frames({k: v for k, v in want.items() if v.get("geometry_path")}))
    cases = {}
    for mid, s in mids.items():
        a = frames[mid]
        name, system = seed_name(s["parent_id"])
        cases[s["case_id"]] = dict(
            parent=s["parent_id"], dataset=scoring.datasets[s["parent_id"]], label=s.get("dataset_label"),
            formula=a.get_chemical_formula(mode="metal"), name=name, system=system,
            confident=bool(confidence_sources(s)), n=len(a), Z=a.numbers.tolist(),
            cell=np.round(a.cell.array, 3).tolist(), pos=np.round(a.positions, 2).ravel().tolist(),
            submitted=bool(matched.get((mid, "submission"), {}).get("_file")) if args.submission_dir else None)
    cols = defaultdict(list)
    for mid, sid, row in refs:
        seed = frames[mid]
        sad = frames.get(sid)
        if sad is None:
            continue
        ds = displacement(seed, sad)
        st, ns = move_stats(ds, seed.numbers)
        p = pairs.get(sid)
        other = None if not p else (p["minimum_b"] if p["minimum_a"] == mid else p["minimum_a"])
        prod = frames.get(other) if other and other != mid else None
        if prod is not None:
            dp = displacement(seed, prod)
            pst, npd = move_stats(dp, seed.numbers)
        else:
            dp, pst, npd = None, {}, np.zeros(len(seed))
        show = np.flatnonzero((ns > MOVER_A) | (npd > MOVER_A))
        if len(show) > 60:      # collective moves: keep the 60 largest
            show = show[np.argsort(-np.maximum(ns, npd)[show])[:60]]
        feat = features.get(sid, {})
        rb = row.get("reverse_barrier_eV")
        flags = []
        if row["barrier_eV"] < 0.02:
            flags.append("near_null")
        if rb is not None and rb < 0.025:
            flags.append("shallow_product")
        if st["movers"] >= 10 and st["pr"] >= 10:
            flags.append("collective")
        if (saddles.get(sid, {}).get("hessian_status") or "unverified") == "unverified":
            flags.append("order_unverified")
        if mids[mid].get("metastable"):
            flags.append("metastable_seed")
        cols["sid"].append(sid)
        cols["case"].append(mids[mid]["case_id"])
        cols["b"].append(round(float(row["barrier_eV"]), 4))
        cols["rb"].append(None if rb is None else round(float(rb), 4))
        cols["pe"].append(None if row.get("product_vs_seed_eV") is None else round(float(row["product_vs_seed_eV"]), 4))
        cols["mv"].append(st["movers"])
        cols["pr"].append(st["pr"])
        cols["dmax"].append(st["max_disp"])
        cols["el"].append(st["elements"] or [st["lead"]])
        cols["flags"].append(flags)
        cols["by"].append(row.get("found_by") or "")
        cols["found"].append([tiers(matched.get((mid, m["id"])), sid) for m in methods])
        cols["vi"].append(show.tolist())
        cols["vs"].append(np.round(ds[show], 2).ravel().tolist())
        cols["vp"].append(None if dp is None else np.round(dp[show], 2).ravel().tolist())
    meta = dict(reference=dataset.reference, model=dataset.model, source=dataset.provenance()["reference_source"],
                generated=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), thresholds=list(THRESHOLDS),
                methods=methods, scope=args.dataset, subset=str(args.references) if args.references else None,
                kT_eV=8.617333e-5 * 423.0)
    return dict(meta=meta, cases=cases, refs=cols)


def main(argv):
    parser = argparse.ArgumentParser(prog="saddlebench analyze", description=__doc__.splitlines()[0])
    add_dataset_argument(parser, default="all")
    parser.add_argument("--submission-dir", type=Path, help="CASE_ID.traj or CASE_ID.extxyz files (optional: without "
                        "it the page shows the baseline methods only)")
    parser.add_argument("--label", default="Your method", help="Name of your submission in the page")
    parser.add_argument("--html", type=Path, required=True, help="Output page (new file)")
    parser.add_argument("--cache-dir", type=Path)
    parser.add_argument("--include-unconfident", action="store_true", help="Also include seeds below confidence")
    parser.add_argument("--references", type=Path, help="Restrict to a saved reference subset")
    parser.add_argument("--no-baseline", action="store_true", help="Leave the baseline methods out")
    parser.add_argument("--workers", type=int, default=1)
    add_reference_argument(parser)
    args = parser.parse_args(argv)
    if args.html.exists():
        parser.error(f"{args.html} exists")
    dataset = UmaDataset(args.cache_dir, args.reference)
    subset = load_subset(args.references) if args.references else None
    scoring = UmaScoring(dataset, include_unconfident=args.include_unconfident, subset=subset)
    check_dataset(parser, scoring, args.dataset)
    seeds = select_cases(scoring, args.dataset)
    payload = build_payload(args, dataset, scoring, seeds)
    template = files("saddlebench.analyze").joinpath("analyzer.html").read_text()
    data = json.dumps(payload, separators=(",", ":")).replace("</", "<\\/")
    args.html.write_text(template.replace("/*__SADDLEBENCH_DATA__*/null", data, 1))
    n = len(payload["refs"]["sid"])
    print(f"wrote {args.html}: {n} reference saddles on {len(payload['cases'])} seeds, "
          f"{len(payload['meta']['methods'])} method(s)", file=sys.stderr)
    return 0
