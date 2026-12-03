"""Benchmark metrics shared by the UMA CSV and HTML reports."""
from math import exp, fsum, isfinite

from ase.units import kB

from saddlebench.scoring.uma import THRESHOLDS

# TACC Lonestar6 charge rates (service units): a gpu-a100 node is 3 SU per node-hour with 3 A100s, so one GPU-hour
# is 1 SU; a vm-small node is 0.143 SU per node-hour with 16 cores.
SU_PER_GPU_HOUR = 3.0 / 3
SU_PER_CPU_CORE_HOUR = 0.143 / 16


def service_units(gpu_s=0.0, cpu_core_s=0.0):
    return gpu_s / 3600 * SU_PER_GPU_HOUR + cpu_core_s / 3600 * SU_PER_CPU_CORE_HOUR

TEMPERATURE_K = 423
METHOD_LABELS = {
    "sella_prfo_diag4_abs01": "Sella PRFO",
    "tsbfgs_dimer_rot4_frot01_r23_allprobes": "TS-BFGS dimer",
    "sella_motif_augmented": "Sella motif augmented",
    "tsbfgs_dimer_motif_augmented": "TS-BFGS dimer motif augmented",
}
AUGMENTED = {
    "sella_prfo_diag4_abs01": "sella_motif_augmented",
    "tsbfgs_dimer_rot4_frot01_r23_allprobes": "tsbfgs_dimer_motif_augmented",
}


def rate_weights(reference):
    weights = {}
    for ident, record in reference.items():
        barrier = record["barrier_eV"]
        if not isfinite(barrier):
            raise ValueError(f"Non-finite reference barrier for {ident}")
        weights[ident] = exp(-barrier / (kB * TEMPERATURE_K))
    return weights


def rate_totals(reference, matched):
    weights = rate_weights(reference)
    result = {"eligible_rate_weight": fsum(weights.values())}
    for threshold in THRESHOLDS:
        key = f"{threshold:.2f}"
        result[f"found_rate_weight_{key}_A"] = fsum(weights[ident] for ident in matched[key])
    return result


def first_hit_events(attempts, evaluated, matches, reference, *, proposal_time=None, proposal_cpu_core_s=None):
    """Record novel hits on a clock of attempt costs. With GPU time (gpu_share_s) on every attempt the clock counts
    service units (x 3600, so clock / 3600 = SU), and the SaddleMotif stage adds its CPU core time at the CPU rate;
    otherwise the clock is reported attempt durations plus the SaddleMotif wall time."""
    key = "gpu_share_s" if all(row.get("gpu_share_s") is not None for row in attempts) else "total_wall_s"
    if key == "gpu_share_s" and proposal_time is not None:
        cores = proposal_cpu_core_s if proposal_cpu_core_s is not None else proposal_time
        proposal_time = 3600 * service_units(cpu_core_s=cores)
    if any(row[key] is None for row in attempts):
        return None
    if len(matches) > len(evaluated) and proposal_time is None:
        return None
    clock = 0.0
    durations = {}
    for row in attempts:
        clock += 3600 * service_units(gpu_s=row[key]) if key == "gpu_share_s" else row[key]
        durations[row["seq"]] = clock
    times = [durations[row["seq"]] for row in evaluated]
    if proposal_time is not None:
        clock += proposal_time
    if len(matches) > len(evaluated):
        times.extend([clock] * (len(matches) - len(evaluated)))
    weights = rate_weights(reference)
    seen = [set() for _ in THRESHOLDS]
    events = []
    for time, found in zip(times, matches):
        # one prediction credits every reference it lies within a cutoff of (a single match or None also accepted)
        for match in ([] if found is None else [found] if isinstance(found, dict) else found):
            sid, distance = match["identity_id"], match["maxdev_angstrom"]
            for index, threshold in enumerate(THRESHOLDS):
                if distance <= threshold and sid not in seen[index]:
                    seen[index].add(sid)
                    events.append((time, index, weights[sid]))
    return clock, events
