import pyarrow as pa

from saddlebench.uma_baseline import campaign_attempts


def test_campaign_attempts_map_to_export_seeds_and_saddles():
    base = {"task_id": "t", "attempt": 0, "status": "converged", "converged": 1, "geometry_path": None,
            "geometry_index": None, "physical_pes_calls": 10, "total_wall_s": 1.0, "pes_wall_s": 0.5,
            "benchmark_cohort": "campaign_20261208", "arm": "S6", "seed_minimum_id_export": "min_seed",
            "parent_id_export": "oc22:1", "method_label": "sella_prfo_diag4_abs01"}
    table = pa.Table.from_pylist([
        {**base, "seq": 1, "seed_kind": "random", "saddle_id": "sad_member", "export_saddle_id": "sad_rep",
         "geometry_path": "geometries/structure0001.traj", "geometry_index": 3},
        {**base, "seq": 2, "seed_kind": "motif", "saddle_id": "sad_x", "export_saddle_id": "sad_rep"},
        {**base, "seq": 3, "seed_kind": "random", "saddle_id": "sad_outside", "export_saddle_id": None},
    ])
    rows = campaign_attempts(table).to_pylist()
    assert [row["seq"] for row in rows] == [1, 3]                    # SaddleMotif attempts are not a baseline method
    assert {(row["minimum_id"], row["parent_id"], row["method_id"]) for row in rows} == {
        ("min_seed", "oc22:1", "sella_prfo_diag4_abs01")}
    assert [row["saddle_id"] for row in rows] == ["sad_rep", "sad_outside"]   # pointer id = the reconverged saddle
