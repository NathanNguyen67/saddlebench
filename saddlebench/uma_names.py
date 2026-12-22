"""Display names for UMA dataset seeds, shared by the analyzer and the SaddleMotif explorer pages (Claude 2026-12-21).

Literature seeds: family code plus a short readable variant only where a family has several seeds (Dec 9 rule:
"B01", "O06 F5d", "C02 close divacancy 30°", "O05 trivacancy"); other seeds: dataset and structure id ("MP 102302846").
No date stamps, arm or reseed suffixes."""
from __future__ import annotations

import json
import re
from importlib.resources import files

LIT_VARIANTS = [   # (regex on the name after the code, label); first match wins; "" = plain code; None = the group
    (r"^fam_bare|^_30u_bare", "bare"), (r"^fam_close_divac|^_30u_close", "close divacancy"),
    (r"^fam_far_divac_30deg", "far divacancy 30°"), (r"^fam_far_divac|^_30u_far", "far divacancy"),
    (r"^_D3zero", "D3"), (r"^_2N", "2N"), (r"^_flat", "flat N2"), (r"^_N2_upright", "upright N2"), (r"^_CH_3H", "CH+3H"),
    (r"^_InH_CO2", "InH+CO2"), (r"^_CH2_2H", "CH2+2H"), (r"^_CH3_H", "CH3+H"), (r"^_CH3OH", "CH3OH"), (r"^_CH3O_H", "CH3O+H"),
    (r"^_(F\d\w*|R\d\w*)", None), (r"^_I_", "interstitial"), (r"^_V_", "vacancy"),
    (r"^_NN_close", "close N+N"),
]
O05 = [(r"^v2d", "trivacancy"), (r"^_VC_cf", "cis divacancy")]   # Dec 21: both O05 seeds kept
DATASETS = {"mp20bat": "MP", "lemat": "LeMat", "oc20": "OC20", "oc22": "OC22"}
_LIT = None


def literature():
    global _LIT
    if _LIT is None:
        _LIT = json.loads(files("saddlebench.reference").joinpath("uma_literature.json").read_text())
    return _LIT


def _token(parent):
    rest = parent.partition(":")[2]
    return re.split(r"_(?:pv|v|un)20\d{6}$", rest)[0]


def _one(parent):
    prefix, _, rest = parent.partition(":")
    rest = re.sub(r"_?(v|pv|un)?20\d{6}$", "", re.sub(r"_arm(S6|D6)$", "", rest))
    if not prefix.startswith("lit_"):
        if prefix == "oc20" and rest in ("al_385", "pt_343"):
            return f"{rest[:2].capitalize()} {rest[3:]}"
        return f"{DATASETS.get(prefix, prefix)} {re.split(r'_cf$', rest)[0]}"
    m = re.match(r"([BCLO]\d\d)(.*)$", rest)
    if not m:
        return rest
    code, tail = m.groups()
    for rx, label in (O05 if code == "O05" else []) + LIT_VARIANTS:
        mm = re.match(rx, tail)
        if mm:
            label = label if label is not None else mm.group(1)
            if code == "C02" and tail.startswith("_30u"):
                label += " 30°"
            return f"{code} {label}" if label else code
    return code


def display_names(parents):
    """{parent: (name, system)}; names are unique (a family code shared by several seeds falls back to its variant token)."""
    lit = literature()
    out = {}
    for p in parents:
        m = re.search(r":([BCLO]\d\d)", p)
        system = re.sub(r"\s*\(.*\)$", "", lit[m.group(1)].get("system") or "") if m and m.group(1) in lit else ""
        out[p] = [_one(p), system]
    seen = {}
    for p, (name, _) in out.items():
        seen.setdefault(name, []).append(p)
    for name, ps in seen.items():
        if len(ps) > 1:
            for p in ps:
                out[p][0] = re.sub(r"_cf$", "", _token(p)).replace("_", " ")
    names = [v[0] for v in out.values()]
    if len(names) != len(set(names)):
        raise ValueError(f"duplicate display names: {sorted(n for n in names if names.count(n) > 1)}")
    return {p: tuple(v) for p, v in out.items()}
