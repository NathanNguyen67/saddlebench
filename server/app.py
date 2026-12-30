"""SaddleBench-20 scoring server: the Score button on the site posts the uploaded saddle files here.

The answer key (reference saddles) stays on the server. It is read at start-up from
  SB_KEY_PATH            a local JSON file, or
  SB_KEY_REPO + SB_KEY_FILE (+ SB_KEY_REVISION)  a file in a private Hugging Face dataset, read with the HF_TOKEN secret.
Key format = the site's preview key: {case: {numbers, cell, pbc, refs: [{b, p (base64 float32 positions), g}]}}.
Refs with the same g (symmetric copies and twins of one saddle) count once: finding any of them finds the group. Without g every ref counts. e0 = energy of the starting minimum, used for the twin rule.

Matching is saddlebench's own core_drift_maxdev, cutoff 0.20 A. Fingerprints computed once per reference saddle first rule out
almost every pair (a necessary condition, so no match is ever dropped); see fingerprint(). A group counts once however many uploaded frames match it.
Twin rule: a frame that matches no reference saddle at 0.20 A still finds the closest one within 0.50 A whose barrier is within 5 meV
(barrier = energy= in the uploaded file minus e0). Frames without an energy get the 0.20 A test only.

POST /score  multipart field "files" (one or more extended XYZ files; the site names them "<case>__<original name>")
  -> {"<case>": {"frames": n, "found": k, "total": m}, ..., "_meta": {...}}   (all 20 cases always present)
GET  /health -> {"ok": true, ...}
"""
import base64, io, json, os, re, threading, time
import numpy as np
from ase import Atoms
from ase.data import atomic_numbers
from ase.io import read
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from saddlebench.matching.geometry import core_drift_maxdev_prepared, prepare_array_geometry, prepare_geometry
from scipy.spatial.distance import cdist

CUTOFF = 0.20
TWIN_CUTOFF, TWIN_EV = 0.50, 0.005
MAX_FILE_MB = float(os.environ.get("SB_MAX_FILE_MB", 50))         # one uploaded file
MAX_TOTAL_MB = float(os.environ.get("SB_MAX_TOTAL_MB", 200))      # one request
MAX_FILES = int(os.environ.get("SB_MAX_FILES", 60))
MAX_FRAMES = int(os.environ.get("SB_MAX_FRAMES_PER_STRUCTURE", 5000))
RATE = int(os.environ.get("SB_REQUESTS_PER_MINUTE", 6))           # per client address
MAX_SECONDS = float(os.environ.get("SB_MAX_SECONDS", 120))        # matching time per request (guards against pathological uploads)
CELL_TOL = 0.05


def fingerprint(k, X):
    """(frames, atoms - 1, 6): where each atom sits relative to atom 0, written so that periodic copies give the same numbers.
    No number differs between two geometries by more than the shortest distance between the two relative positions. In a match within t
    every atom moves at most t, so relative positions differ by at most 2 t: any number further apart than that rules the pair out."""
    rel = np.asarray(X, float); rel = rel[:, 1:] - rel[:, :1]
    if not all(k["pbc"]): raise ValueError("the fingerprint needs a fully periodic cell")
    inv = np.linalg.inv(k["cell"]); scale = 1 / (2 * np.pi * np.linalg.norm(inv, axis=0)); a = 2 * np.pi * (rel @ inv)
    return np.concatenate([np.cos(a) * scale, np.sin(a) * scale], axis=2)


def load_key():
    path = os.environ.get("SB_KEY_PATH")
    if not path:
        from huggingface_hub import hf_hub_download
        path = hf_hub_download(os.environ["SB_KEY_REPO"], os.environ.get("SB_KEY_FILE", "sb20_key.json"), repo_type="dataset",
                               revision=os.environ.get("SB_KEY_REVISION"), token=os.environ.get("HF_TOKEN"))
    raw = json.load(open(path))
    key = {}
    for case, k in raw.items():
        n = len(k["numbers"]); cell = np.asarray(k["cell"], float); pbc = [bool(x) for x in k["pbc"]]
        geo = lambda pos, nums=[int(x) for x in k["numbers"]], cl=cell.tolist(), pb=pbc: dict(   # bound now, not at call time
            numbers=nums, positions_angstrom=pos, cell_angstrom=cl, pbc=pb, fixed_indices=[], constraints_known=True)
        refs = [geo(np.frombuffer(base64.b64decode(r["p"]), "<f4").reshape(n, 3).astype(float).tolist()) for r in k["refs"]]
        key[case] = dict(e0=k.get("e0"), barrier=[r["b"] for r in k["refs"]], group=[r.get("g", i) for i, r in enumerate(k["refs"])], total=len({r.get("g", i) for i, r in enumerate(k["refs"])}), numbers=np.asarray(k["numbers"]), cell=cell, pbc=pbc, geo=geo, refs=[prepare_geometry(r) for r in refs])
        if refs:
            k = key[case]; k["group"] = np.array(k["group"]); k["barrier"] = np.array(k["barrier"], float)
            fp = fingerprint(k, np.array([r["positions_angstrom"] for r in refs]))
            k["order"] = np.argsort(-fp.std(axis=0).sum(1))        # atoms that differ most between saddles first: they rule out most pairs
            k["fp"] = fp[:, k["order"]]
    return key


KEY = load_key()
KEY_ID = os.environ.get("SB_KEY_REVISION") or os.path.basename(os.environ.get("SB_KEY_PATH", "") or os.environ.get("SB_KEY_FILE", ""))
app = FastAPI(title="SaddleBench-20 scorer", docs_url=None, redoc_url=None)
app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in os.environ.get("SB_ALLOWED_ORIGINS", "*").split(",")],
                   allow_methods=["POST", "GET"], allow_headers=["*"])
_hits, _lock = {}, threading.Lock()


def rate_ok(addr):
    now = time.time()
    with _lock:
        q = [t for t in _hits.get(addr, []) if now - t < 60]
        if len(q) >= RATE: _hits[addr] = q; return False
        q.append(now); _hits[addr] = q; return True


def case_of(name, frames):
    m = re.match(r"(case\d{4})__", os.path.basename(name or ""))
    if m and m.group(1) in KEY: return m.group(1)
    for c, k in KEY.items():                                       # fall back: same atoms in the same order
        if len(frames[0]) == len(k["numbers"]) and (frames[0].numbers == k["numbers"]).all(): return c
    return None


def read_frames(text):
    """The site's own files (columns: element x y z) are read directly; anything else goes through ASE."""
    lines = text.split("\n"); out = []; i = 0
    try:
        while i < len(lines):
            if not lines[i].strip(): i += 1; continue
            n = int(lines[i]); head = lines[i + 1]
            if "Properties=species:S:1:pos:R:3 " not in head + " ": return read(io.StringIO(text), index=":", format="extxyz")
            tok = " ".join(lines[i + 2:i + 2 + n]).split()
            if n < 1 or len(tok) != 4 * n: raise ValueError(f"frame {len(out) + 1} is cut short")
            cell = re.search(r'Lattice="([^"]+)"', head); energy = re.search(r"(?:^|\s)energy=(\S+)", head)
            out.append(Atoms(numbers=[atomic_numbers[x] for x in tok[0::4]], positions=np.array([tok[1::4], tok[2::4], tok[3::4]], float).T,
                             cell=np.array(cell.group(1).split(), float).reshape(3, 3) if cell else None, info={"energy": energy.group(1)} if energy else {}))
            i += 2 + n
        return out
    except (ValueError, IndexError, KeyError):
        return read(io.StringIO(text), index=":", format="extxyz")


def check(case, frames):
    k = KEY[case]
    for i, a in enumerate(frames, 1):
        if len(a) != len(k["numbers"]) or (a.numbers != k["numbers"]).any():
            return f"frame {i}: atoms differ from {case} (same atoms, same order)"
        if a.cell.rank == 3 and np.max(np.abs(a.cell.array - k["cell"])) > CELL_TOL:
            return f"frame {i}: cell differs from {case}"
        if not np.isfinite(a.positions).all():
            return f"frame {i}: positions are not finite"
    return None


def energy_of(a):
    e = a.calc.results.get("energy") if a.calc is not None else a.info.get("energy")
    try: e = float(e)
    except (TypeError, ValueError): return None
    return e if np.isfinite(e) else None


def score_case(case, frames, deadline=float("inf"), chunk=256, few=8):
    """Groups found by these frames."""
    k = KEY[case]; found = set()
    if not len(k["refs"]): return found
    group, m = k["group"], len(k["refs"]); done = np.zeros(m, bool)     # done = its group is already found
    for lo in range(0, len(frames), chunk):
        part = frames[lo:lo + chunk]; X = np.array([a.positions for a in part]); fp = fingerprint(k, X)[:, k["order"]]
        e = [energy_of(a) if k["e0"] is not None else None for a in part]
        barrier = np.array([np.nan if x is None else x - k["e0"] for x in e])
        low = cdist(fp[:, :few].reshape(len(part), -1), k["fp"][:, :few].reshape(m, -1), "chebyshev")
        twin = np.abs(barrier[:, None] - k["barrier"]) <= TWIN_EV       # False without an energy
        f, r = np.nonzero(low <= np.where(twin, 2 * TWIN_CUTOFF, 2 * CUTOFF) + 1e-6)
        keep = np.zeros(len(part), bool); keep[f[~done[r]]] = True; ok = keep[f]; f, r = f[ok], r[ok]      # frames that could add something
        full = np.array([np.abs(fp[i] - k["fp"][j]).max() for i, j in zip(f, r)])                           # all atoms
        for i in np.unique(f):
            mine = f == i; js, d = r[mine], full[mine]
            cand = js[d <= 2 * CUTOFF + 1e-6]; near = js[(d <= 2 * TWIN_CUTOFF + 1e-6) & twin[i, js]]
            if done[cand].all() and done[near].all(): continue          # nothing new possible
            if time.time() > deadline: raise HTTPException(413, f"scoring took longer than {MAX_SECONDS:g} s; upload fewer frames")
            pq = prepare_array_geometry({**k["geo"](X[i]), "cell_angstrom": k["cell"]}); dist = {}
            def dev(j):
                if j not in dist: dist[j] = core_drift_maxdev_prepared(k["refs"][j], pq)
                return dist[j]
            hit = [j for j in cand if not done[j] and dev(j) <= CUTOFF]
            if not hit and not done[near].all() and not any(dev(j) <= CUTOFF for j in cand):
                x, j = min((dev(j), j) for j in near)
                if x <= TWIN_CUTOFF: hit = [j]
            if hit: found.update(group[hit].tolist()); done = np.isin(group, list(found))
    return found


_scoring = threading.Lock()


def score_all(by_case):
    with _scoring:                                                 # one submission at a time; others wait their turn
        end = time.time() + MAX_SECONDS
        return {c: dict(frames=len(by_case.get(c, [])), found=len(score_case(c, by_case[c], end)) if c in by_case else 0, total=k["total"])
                for c, k in KEY.items()}


@app.get("/health")
def health():
    return {"ok": True, "structures": len(KEY), "reference_saddles": sum(k["total"] for k in KEY.values()), "geometries": sum(len(k["refs"]) for k in KEY.values()), "key": KEY_ID,
            "limits": dict(seconds=MAX_SECONDS, file_mb=MAX_FILE_MB, total_mb=MAX_TOTAL_MB, files=MAX_FILES, frames_per_structure=MAX_FRAMES, requests_per_minute=RATE)}


@app.post("/score")
async def score(request: Request, files: list[UploadFile] = File(...)):
    addr = request.headers.get("x-forwarded-for", request.client.host if request.client else "?").split(",")[0].strip()
    if not rate_ok(addr): raise HTTPException(429, f"at most {RATE} scorings per minute")
    if len(files) > MAX_FILES: raise HTTPException(413, f"at most {MAX_FILES} files per request")
    t0 = time.time(); total = 0; by_case = {}; problems = {}
    for f in files:
        data = await f.read(int(MAX_FILE_MB * 2**20) + 1)
        if len(data) > MAX_FILE_MB * 2**20: raise HTTPException(413, f"{f.filename}: larger than {MAX_FILE_MB:g} MB")
        total += len(data)
        if total > MAX_TOTAL_MB * 2**20: raise HTTPException(413, f"upload larger than {MAX_TOTAL_MB:g} MB")
        try:
            frames = await run_in_threadpool(read_frames, data.decode("utf-8", "replace"))
        except Exception as e:
            problems[f.filename] = f"could not be read as extended XYZ ({type(e).__name__})"; continue
        if not frames: problems[f.filename] = "no frames"; continue
        case = case_of(f.filename, frames)
        if case is None: problems[f.filename] = "atoms do not match any of the structures"; continue
        bad = check(case, frames)
        if bad: problems[f.filename] = bad; continue
        by_case.setdefault(case, []).extend(frames)
    for c, fr in by_case.items():
        if len(fr) > MAX_FRAMES: raise HTTPException(413, f"{c}: {len(fr)} frames, at most {MAX_FRAMES} per structure")
    out = await run_in_threadpool(score_all, by_case)
    out["_meta"] = dict(cutoff_angstrom=CUTOFF, key=KEY_ID, seconds=round(time.time() - t0, 2), problems=problems)
    return out
