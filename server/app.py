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
Starting minimum: a frame closer to the starting minimum than to a saddle counts for that saddle only by the twin rule, so its barrier has to agree (some saddles lie within 0.20 A of the minimum).
The minima are the ones the site hands out (site/downloads/saddlebench20_minima.zip, or SB_MINIMA_PATH).

POST /score  multipart field "files" (one or more extended XYZ files; the site names them "<case>__<original name>")
  -> {"<case>": {"frames": n, "found": k, "total": m}, ..., "_meta": {...}}   (all 20 cases always present)
GET  /health -> {"ok": true, ...}
"""
import base64, io, json, os, re, threading, time, zipfile
import numpy as np
from ase.cell import Cell
from ase.data import atomic_numbers
from ase.io import read
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from saddlebench.matching.batch_exact import _measure_packed
from saddlebench.matching.geometry import prepare_array_geometry, prepare_geometry
from scipy.spatial.distance import cdist

CUTOFF = 0.20
TWIN_CUTOFF, TWIN_EV = 0.50, 0.005
KT = 8.617333262e-5 * 423                 # eV; rate coverage = share of the summed exp(-barrier / kT) that was found, same temperature as saddlebench.uma_metrics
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
    here = os.path.dirname(os.path.abspath(__file__))
    minima = next(p for p in (os.environ.get("SB_MINIMA_PATH"), here + "/minima.zip", here + "/../site/downloads/saddlebench20_minima.zip") if p and os.path.exists(p))
    with zipfile.ZipFile(minima) as z:
        start = {os.path.basename(n)[:-4]: read(io.StringIO(z.read(n).decode()), format="extxyz") for n in z.namelist() if n.endswith(".xyz")}
    key = {}
    for case, k in raw.items():
        n = len(k["numbers"]); cell = np.asarray(k["cell"], float); pbc = [bool(x) for x in k["pbc"]]
        geo = lambda pos, nums=[int(x) for x in k["numbers"]], cl=cell.tolist(), pb=pbc: dict(   # bound now, not at call time
            numbers=nums, positions_angstrom=pos, cell_angstrom=cl, pbc=pb, fixed_indices=[], constraints_known=True)
        refs = [geo(np.frombuffer(base64.b64decode(r["p"]), "<f4").reshape(n, 3).astype(float).tolist()) for r in k["refs"]]
        key[case] = dict(e0=k.get("e0"), barrier=[r["b"] for r in k["refs"]], group=[r.get("g", i) for i, r in enumerate(k["refs"])], total=len({r.get("g", i) for i, r in enumerate(k["refs"])}), numbers=np.asarray(k["numbers"]), cell=cell, pbc=pbc, geo=geo, refs=[prepare_geometry(r) for r in refs])
        a = start[case]                                            # a missing or different minimum must stop the server, not switch the rule off
        if (a.numbers != key[case]["numbers"]).any() or np.abs(a.cell.array - cell).max() > 1e-3: raise ValueError(f"{case}: starting minimum does not fit the key")
        key[case]["start"] = a.positions[None]
        if refs:
            k = key[case]; k["group"] = np.array(k["group"]); k["barrier"] = np.array(k["barrier"], float)
            low = {int(g): k["barrier"][k["group"] == g].min() for g in set(k["group"].tolist())}      # each group counts once, at its lowest barrier
            k["weight"] = {g: float(np.exp((min(low.values()) - b) / KT)) for g, b in low.items()}
            fp = fingerprint(k, np.array([r["positions_angstrom"] for r in refs]))
            k["order"] = np.argsort(-fp.std(axis=0).sum(1))        # atoms that differ most between saddles first: they rule out most pairs
            k["fp"] = fp[:, k["order"]]; k["pos"] = np.array([r.positions for r in k["refs"]])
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


class Frame:
    """What scoring needs from an ase.Atoms, without the cost of building one."""
    __slots__ = ("numbers", "positions", "cell", "info"); calc = None
    def __init__(self, numbers, positions, cell, info): self.numbers, self.positions, self.cell, self.info = numbers, positions, cell, info
    def __len__(self): return len(self.numbers)


PLAIN = b"0123456789+-. \t\r\n"; LETTERS = b"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"


def read_frames(data):
    """The site's own files (columns: element x y z, the same atoms in every frame) are read in one go; anything else goes through ASE."""
    try:
        lines = data.rstrip().split(b"\n"); n = int(lines[0]); step = n + 2; count, rest = divmod(len(lines), step)
        if n < 1 or rest: raise ValueError
        names = [l.split(None, 1)[0].decode() for l in lines[2:step]]; numbers = np.array([atomic_numbers[x] for x in names])
        heads = [h.decode() for h in lines[1::step]]
        if any(int(x) != n for x in lines[0::step]) or any("Properties=species:S:1:pos:R:3 " not in h + " " for h in heads): raise ValueError
        del lines[0::step]; del lines[0::step - 1]; body = b"\n".join(lines)
        if body.translate(None, PLAIN) != "".join(names).encode() * count: raise ValueError      # other atoms, exponents or nan: not our plain format
        X = np.fromstring(body.translate(None, LETTERS), sep=" ")
        if len(X) != 3 * n * count: raise ValueError
        X = X.reshape(count, n, 3); cells = {}; out = []
        for h, x in zip(heads, X):
            c = re.search(r'Lattice="([^"]+)"', h); c = c.group(1) if c else "0 0 0 0 0 0 0 0 0"; e = re.search(r"(?:^|\s)energy=(\S+)", h)
            if c not in cells: cells[c] = Cell(np.array(c.split(), float).reshape(3, 3))
            out.append(Frame(numbers, x, cells[c], {"energy": e.group(1)} if e else {}))
        return out
    except (ValueError, IndexError, KeyError):
        return read(io.StringIO(data.decode("utf-8", "replace")), index=":", format="extxyz")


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


def score_case(case, frames, deadline=float("inf"), few=8):
    """Groups found by these frames."""
    k = KEY[case]; found = set()
    if not len(k["refs"]): return found
    group, m = k["group"], len(k["refs"]); done = np.zeros(m, bool); lo, chunk = 0, 32      # done = its group is already found
    while lo < len(frames):
        if time.time() > deadline: raise HTTPException(413, f"scoring took longer than {MAX_SECONDS:g} s; upload fewer frames")
        part = frames[lo:lo + chunk]; lo += chunk; chunk = min(2 * chunk, 256)              # small steps first, while most is still unfound
        X = np.array([a.positions for a in part]); fp = fingerprint(k, X)[:, k["order"]]
        e = [energy_of(a) if k["e0"] is not None else None for a in part]; barrier = np.array([np.nan if x is None else x - k["e0"] for x in e])
        twin = np.abs(barrier[:, None] - k["barrier"]) <= TWIN_EV       # False without an energy
        reach = np.where(twin, 2 * TWIN_CUTOFF, 2 * CUTOFF) + 1e-6
        f, r = np.nonzero(cdist(fp[:, :few].reshape(len(part), -1), k["fp"][:, :few].reshape(m, -1), "chebyshev") <= reach)
        def new(f, r):                                                  # keep only frames that could still add something
            keep = np.zeros(len(part), bool); keep[f[~done[r]]] = True; return f[keep[f]], r[keep[f]]
        f, r = new(f, r)
        for a in range(few, fp.shape[1], 64):                           # the other atoms
            if not len(f): break
            ok = np.abs(fp[f, a:a + 64] - k["fp"][r, a:a + 64]).reshape(len(f), -1).max(1) <= reach[f, r]; f, r = f[ok], r[ok]
        f, r = new(f, r)
        if not len(f): continue
        d = np.concatenate([_measure_packed(list(zip(f[i:i + 64], r[i:i + 64])), X, k["pos"], k["cell"], k["refs"][0].pbc, prepared=k["refs"][0]) for i in range(0, len(f), 64)])
        close = (d <= CUTOFF) | (twin[f, r] & (d <= TWIN_CUTOFF)); f, r, d = f[close], r[close], d[close]
        if not len(f): continue
        u, back = np.unique(f, return_inverse=True)                     # closer to the starting minimum than to the saddle: position alone is not enough
        d0 = np.concatenate([_measure_packed([(i, 0) for i in u[a:a + 64]], X, k["start"], k["cell"], k["refs"][0].pbc, prepared=k["refs"][0]) for a in range(0, len(u), 64)])[back]
        hit = (d <= CUTOFF) & (d <= d0); found.update(group[r[hit]].tolist()); direct = np.zeros(len(part), bool); direct[f[hit]] = True
        best = {}                                                       # twin rule: nearest saddle with the same barrier, if none matched directly
        for i, j, x in zip(f, r, d):
            if not direct[i] and twin[i, j] and x <= TWIN_CUTOFF and (i not in best or (x, j) < best[i]): best[i] = (x, j)
        found.update(int(group[j]) for _, j in best.values()); done = np.isin(group, list(found))
    return found


def rate_coverage(case, found):
    w = KEY[case].get("weight") or {}
    return round(sum(w[g] for g in found) / sum(w.values()), 4) if w else 0.0


_scoring = threading.Lock()


def score_all(by_case):
    with _scoring:                                                 # one submission at a time; others wait their turn
        end = time.time() + MAX_SECONDS
        out = {}
        for c, k in KEY.items():
            found = score_case(c, by_case[c], end) if c in by_case else set()
            out[c] = dict(frames=len(by_case.get(c, [])), found=len(found), total=k["total"], rate=rate_coverage(c, found))
        return out


@app.get("/awake")          # for the page: ad blockers block onrender.com/health
@app.get("/health")         # for Render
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
            frames = await run_in_threadpool(read_frames, data)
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
