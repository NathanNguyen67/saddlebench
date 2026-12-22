"""Read the pinned public SaddleBench-UMA export."""
import csv
import gzip
from io import BytesIO
import hashlib
import json
import os
from collections import defaultdict
from pathlib import Path

import pyarrow.parquet as pq
from ase.io.trajectory import Trajectory
from huggingface_hub import hf_hub_download

from saddlebench.reference import array_cache

REPO = "traingletrain/saddlebench-uma"
REVISION = "acdac15b98282a9137a76c060913fcc0ce08462b"   # the published Nitro (uma-s-1p2p1) release
REVISION_1P2 = "04776ed77178e6d192dab6ef3d0aaa3242e6cda5"   # uma-s-1p2 reference, branch uma-s-1p2 (2026-12-02 afternoon: collapsed saddles excluded again)
REVISION_CAMPAIGN = "1943fc69607999203fc3ce0c3f3c504d22497fbb"   # Dec 21 r4: campaign + uma-s-1p2 hot start (155 seeds, 152 confident), branch campaign-1p2-20261221 (was 21d9172 r3, 47a7bde r2, 6525daa r1, 348c693 Dec 17)
CONFIDENCE_TAIL = 200
# Reference answer keys, each pinned to its HF commit; SADDLEBENCH_UMA_DIR reads a local export directory instead.
# campaign-1p2 (default): the two-arm campaign (Sella + dimer arms, literature + OC20/OC22/LeMat/MP batteries) reconverged
# on uma-s-1p2. uma-s-1p2: the Dec 2 reference (earlier campaign, reconverged on uma-s-1p2). nitro: the uma-s-1p2p1 release.
REFERENCES = {
    "campaign-1p2": {"model": "uma-s-1p2", "repo": REPO, "revision": REVISION_CAMPAIGN, "baseline": "campaign"},
    "uma-s-1p2": {"model": "uma-s-1p2", "repo": REPO, "revision": REVISION_1P2},
    "nitro": {"model": "uma-s-1p2p1", "repo": REPO, "revision": REVISION},
}
DEFAULT_REFERENCE = "campaign-1p2"


def confidence_sources(seed):
    """Benchmark confidence accepts either published tail criterion."""
    return tuple(name for name, passed in (
        ("actual", (seed.get("actual_random_tail") or 0) >= CONFIDENCE_TAIL),
        ("confident", seed["confident"]),  # the dataset marks the seed confident (its stop rule was met)
    ) if passed)


class UmaDataset:
    def __init__(self, cache_dir=None, reference=None):
        self.cache_dir = cache_dir
        self.verified = {}
        self.reference = reference or os.environ.get("SADDLEBENCH_REFERENCE") or DEFAULT_REFERENCE
        if self.reference not in REFERENCES:
            raise ValueError(f"unknown reference {self.reference!r}; choose one of {sorted(REFERENCES)}")
        spec = REFERENCES[self.reference]
        self.model, self.repo, self.revision = spec["model"], spec["repo"], spec["revision"]
        # SADDLEBENCH_UMA_DIR: read a local export directory instead of the Hugging Face revision (same layout and
        # MANIFEST checksums), e.g. the uma-s-1p2 export before it is published.
        self.local = os.environ.get("SADDLEBENCH_UMA_DIR") or None
        if self.local is None and self.revision is None:
            raise RuntimeError(f"The {self.reference} reference is not published yet: set SADDLEBENCH_UMA_DIR to a "
                               "local export directory, or use --reference nitro for the published Nitro release")
        manifest_path = self.download("MANIFEST.json")
        self.manifest_sha256 = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
        self.manifest = json.loads(manifest_path.read_text())
        found = self.manifest.get("model", "uma-s-1p2p1")    # the Nitro manifest predates the model field
        if found != self.model:
            raise ValueError(f"{self.reference} reference expects model {self.model}, but the export is {found}"
                             + (f" (SADDLEBENCH_UMA_DIR={self.local})" if self.local else ""))
        with self.file("cases.csv").open(newline="") as handle:
            self.cases = {row["case_id"]: row for row in csv.DictReader(handle)}

    def provenance(self):
        """What was scored against: written into every result and report."""
        return {"reference": self.reference, "reference_model": self.model,
                "hf_revision": None if self.local else self.revision,
                "reference_manifest_sha256": self.manifest_sha256,
                "reference_source": "local export" if self.local else f"{self.repo}@{self.revision}"}

    def has(self, name):
        return name in self.manifest["sha256"]

    def download(self, name):
        if self.local:
            path = Path(self.local) / name
            if not path.is_file():
                raise FileNotFoundError(f"{name} not in SADDLEBENCH_UMA_DIR={self.local}")
            return path
        return Path(hf_hub_download(self.repo, name, repo_type="dataset",
                                    revision=self.revision, cache_dir=self.cache_dir))

    def file(self, name):
        if name not in self.verified:
            path = self.download(name)
            verify_file(path, self.manifest["sha256"][name], name)
            self.verified[name] = path
        return self.verified[name]

    def table(self, name, **options):
        # memory_map avoids pyarrow's coalesced pre-buffered reads, which fail with EFAULT ("Bad address") on
        # some Lustre mounts (LS6 /scratch, 2026-11-21) and are not faster for these local files.
        options.setdefault("memory_map", True)
        return pq.read_table(self.file(f"{name}.parquet"), **options)

    def frames(self, records):
        by_path = defaultdict(dict)
        for ident, row in records.items():
            by_path[row["geometry_path"]][ident] = row["geometry_index"]
        for path, indices in by_path.items():
            with Trajectory(self.file(path)) as trajectory:
                for ident, index in sorted(indices.items(), key=lambda item: item[1]):
                    atoms = trajectory[index]
                    if atoms.info.get("saddlebench_id") != ident:
                        raise ValueError(f"UMA geometry pointer mismatch for {ident}")
                    yield ident, atoms


def verify_file(path, expected, name):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    if digest.hexdigest() != expected:
        raise ValueError(f"UMA manifest checksum mismatch for {name}: {path}")


class BenchmarkSearchFrames:
    """Read a local copy of the exact benchmark Search geometries."""
    def __init__(self, cache_dir=None, *, directory):
        self.cache_dir = cache_dir
        self.directory = directory
        self.manifest = json.loads((directory / "MANIFEST.json").read_text())
        if self.manifest["source_hf_revision"] != REVISION:
            raise ValueError("Benchmark Search supplement targets a different UMA revision")

    def frames(self, parent):
        info = self.manifest["structures"][parent]
        name = info["shard"]
        path = self.directory / name
        compressed = path.read_bytes()
        if hashlib.sha256(compressed).hexdigest() != info["sha256"]:
            raise ValueError(f"UMA manifest checksum mismatch for {name}: {path}")
        with Trajectory(BytesIO(gzip.decompress(compressed))) as shard:
            for atoms in shard:
                yield atoms.info["saddlebench_attempt_seq"], atoms

    def geometries(self, parent):
        info = self.manifest["structures"][parent]
        path = array_cache.cache_path(self.cache_dir, "search", info["sha256"], parent)
        cached = array_cache.load(path)
        if cached is not None:
            return cached[0]
        frames = {}
        for seq, atoms in self.frames(parent):
            if seq in frames:
                raise ValueError(f"Duplicate Search geometry for attempt {seq}")
            frames[seq] = array_cache.geometry(atoms, arrays=True)
        array_cache.save(path, frames)
        return frames
