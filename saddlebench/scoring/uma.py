"""Score ASE saddle predictions against the published per-seed reference."""
from collections import defaultdict
import csv
from hashlib import sha256
from importlib.resources import files
import json
from types import SimpleNamespace

import numpy as np

from saddlebench.matching.geometry import BatchedAnchorFilter, prepare_array_geometry
from saddlebench.matching.matcher import PreparedReferenceMatcher
from saddlebench.matching.profile_index import FIELDS, ProfileIndex
from saddlebench.reference import array_cache
from saddlebench.reference.array_cache import geometry
from saddlebench.reference.uma import confidence_sources

THRESHOLDS = (0.20, 0.10, 0.05)


def load_subset(path):
    """Reference subset file written by the analyzer: JSON {"saddle_ids": [...], ...} or one saddle id per line."""
    text = open(path).read()
    if text.lstrip().startswith("{"):
        data = json.loads(text)
        return set(data["saddle_ids"])
    return {line.strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")}


GEOMETRY_COLUMNS = ["geometry_path", "geometry_index"]


class SeedScorer:
    def __init__(self, reference, profile=None):
        self.records = [
            {"reference_id": ident, "identity_id": ident, "geometry": geom}
            for ident, geom in sorted(reference.items())
        ]
        self.matcher = PreparedReferenceMatcher(
            SimpleNamespace(records=self.records, by_numbers=None), prepare=prepare_array_geometry,
        )
        self.anchors = None
        if profile and set(profile) == set(FIELDS):
            first = self.records[0]["geometry"]
            self.index = ProfileIndex(first["numbers"], first["pbc"], first["cell_angstrom"], profile)
        else:
            self.index = ProfileIndex.build([record["geometry"] for record in self.records])

    def nearest(self, prediction):
        matches = self.within(prediction, every=False)
        return matches[0] if matches else None

    def within(self, prediction, every=True):
        """Reference matches of one prediction, nearest first: every reference within 0.20 A (every=True), or only
        the nearest. A prediction credits each reference it lies within a cutoff of, not only its nearest."""
        ranked = self.index.candidates(prediction, THRESHOLDS[0]) if self.index is not None else None
        if ranked is None:
            if self.anchors is None:
                self.anchors = BatchedAnchorFilter(self.records, all_atoms=True)
            bounds = self.anchors.lower_bounds(prediction, THRESHOLDS[0])
            candidates = np.flatnonzero(bounds <= THRESHOLDS[0])
            bounds = bounds[candidates]
        else:
            candidates, bounds = ranked
        ordered = np.argsort(bounds, kind="stable")
        return self.matcher.match(
            {"geometry": prediction},
            ordered_bounds=((bounds[i], self.records[candidates[i]]) for i in ordered), all_within=every,
        )["matches"]

    def score(self, predictions, *, group_outside=True, on_prediction=None, known=()):
        """known: match lists (within()) already computed for the first len(known) predictions, reused as is.
        on_prediction receives each prediction's match list (empty when it matches nothing)."""
        hits = {threshold: set() for threshold in THRESHOLDS}
        outside = []
        count = unmatched = 0
        for prediction in predictions:
            found = as_matches(known[count]) if count < len(known) else self.within(prediction)
            count += 1
            if on_prediction is not None:
                on_prediction(found)
            if not found:
                unmatched += 1
                if group_outside:
                    outside.append(prediction)
                continue
            for match in found:
                for threshold, groups in hits.items():
                    if match["maxdev_angstrom"] <= threshold:
                        groups.add(match["identity_id"])
        eligible = len(self.records)
        return {
            "predictions_scored": count,
            "eligible_reference_groups": eligible,
            "matched_reference_groups": {f"{t:.2f}": len(groups) for t, groups in hits.items()},
            "recall": {f"{t:.2f}": len(groups) / eligible if eligible else None
                       for t, groups in hits.items()},
            "matched_saddle_ids": sorted(hits[THRESHOLDS[0]]),
            "matched_saddle_ids_by_threshold": {
                f"{t:.2f}": sorted(groups) for t, groups in hits.items()
            },
            "outside_reference_predictions": unmatched,
            "outside_reference_groups": distinct_outside(outside) if group_outside else None,
        }


def as_matches(value):
    """A match list from within(); also accepts an older single nearest match or None."""
    if value is None:
        return []
    return [value] if isinstance(value, dict) else value


def distinct_outside(predictions):
    """Greedily count unmatched geometries against earlier representatives."""
    if not predictions:
        return 0
    records = [{"reference_id": i, "identity_id": i, "geometry": geom}
               for i, geom in enumerate(predictions)]
    anchors = BatchedAnchorFilter(records)
    matcher = PreparedReferenceMatcher(
        SimpleNamespace(records=records, by_numbers=None), prepare=prepare_array_geometry,
    )
    representatives = set()
    seen = set()
    for i, prediction in enumerate(predictions):
        fingerprint = (tuple(prediction["numbers"]), tuple(prediction["pbc"]),
                       tuple(map(tuple, prediction["cell_angstrom"])),
                       np.asarray(prediction["positions_angstrom"], dtype=float).tobytes())
        if fingerprint in seen:
            continue
        seen.add(fingerprint)
        candidates = ()
        if representatives:
            possible = anchors.possible(prediction, THRESHOLDS[0])
            candidates = (records[j] for j in representatives if possible[j])
        if not matcher.match({"geometry": prediction}, candidates=candidates, first=True)["matches"]:
            representatives.add(i)
    return len(representatives)


def dataset_label(parent_id, source):
    if source == "lit_metal_surfaces" or parent_id in {"oc20:al_385", "oc20:pt_343"}:
        return "lit_oc20"
    if source == "lit_oxide_surfaces":
        return "lit_oc22"
    return source


class UmaScoring:
    def __init__(self, dataset, *, include_unconfident=False, subset=None):
        """subset: optional collection of reference saddle ids; only those are scored (a filtered reference saved from
        the analyzer, `saddlebench analyze`). Recall is then over the subset."""
        self.dataset = dataset
        self.include_unconfident = include_unconfident
        self.subset = None if subset is None else frozenset(subset)
        overlay = files("saddlebench.reference").joinpath("uma_aligned.csv").read_text()
        self.revision_digest = sha256(
            (json.dumps(dataset.manifest, sort_keys=True) + overlay
             + ("" if self.subset is None else "\0subset\0" + "\0".join(sorted(self.subset)))).encode()
        ).hexdigest()
        self.seeds = {row["minimum_id"]: row for row in dataset.table("seeds").to_pylist()}
        self.datasets = {
            row["parent_id"]: dataset_label(row["parent_id"], row["dataset"])
            for row in dataset.table("structures", columns=["parent_id", "dataset"]).to_pylist()
        }
        self.references = defaultdict(dict)
        self.aligned_counts = defaultdict(int)
        self.aligned_ids = defaultdict(set)
        aligned = {(row["minimum_id"], row["saddle_id"]) for row in csv.DictReader(overlay.splitlines())}
        for row in dataset.table("reference").to_pylist():
            mid, sid = row["minimum_id"], row["saddle_id"]
            if self.subset is not None and sid not in self.subset:
                continue
            if (include_unconfident or confidence_sources(self.seeds[mid])) and row["barrier_eV"] < 1.0:
                if (mid, sid) in aligned:
                    self.aligned_counts[mid] += 1
                    self.aligned_ids[mid].add(sid)
                else:
                    self.references[mid][sid] = row

    def structure(self, parent, seeds):
        scorers, pending = {}, {}
        for mid in seeds:
            path = array_cache.cache_path(self.dataset.cache_dir, "reference", self.revision_digest, mid)
            ids = sorted(self.references[mid])
            cached = array_cache.load(path, ids) if ids else None
            if cached is not None:
                scorers[mid] = SeedScorer(*cached)
            elif ids:
                pending[mid] = path
            else:
                scorers[mid] = SeedScorer({})
        if not pending:
            return scorers

        references = set().union(*(self.references[mid] for mid in pending))
        saddles = {
            row["saddle_id"]: row
            for row in self.dataset.table(
                "saddles", columns=["saddle_id", *GEOMETRY_COLUMNS],
                filters=[("parent_id", "=", parent)],
            ).to_pylist()
            if row["saddle_id"] in references
        }
        missing = references.difference(saddles)
        if missing:
            raise ValueError(f"Missing published reference geometry links for {sorted(missing)}")
        frames = {ident: geometry(atoms, arrays=True) for ident, atoms in self.dataset.frames(saddles)}
        for mid, path in pending.items():
            reference = {sid: frames[sid] for sid in sorted(self.references[mid])}
            scorer = SeedScorer(reference)
            array_cache.save(path, reference, scorer.index.arrays if scorer.index else None)
            scorers[mid] = scorer
        return scorers
