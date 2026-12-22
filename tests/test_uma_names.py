from saddlebench.uma_names import display_names


def test_display_names_are_short_and_unique():
    parents = ["lit_battery:B01reld_v20261206", "lit_bulk:O05v2d_v20261206", "lit_bulk:O05_VC_cf_v20261218",
               "lit_oxide_surfaces:O01_A_cf_v20261218", "lit_oxide_surfaces:O01_B_cf_v20261218", "lit_battery:B05v2d_v20261206",
               "lit_metal_surfaces:C06_NN_close_5x5_v20261214", "mp20bat:102302846_pv20261206", "lemat:171942_cf_v20261218",
               "oc20:al_385_v20261210"]
    names = {p: n for p, (n, _) in display_names(parents).items()}
    assert names["lit_battery:B01reld_v20261206"] == "B01"
    assert names["lit_bulk:O05v2d_v20261206"] == "O05 trivacancy"
    assert names["lit_bulk:O05_VC_cf_v20261218"] == "O05 cis divacancy"
    assert names["lit_battery:B05v2d_v20261206"] == "B05"
    assert names["lit_oxide_surfaces:O01_A_cf_v20261218"] == "O01 A"
    assert names["lit_metal_surfaces:C06_NN_close_5x5_v20261214"] == "C06 close N+N"
    assert names["mp20bat:102302846_pv20261206"] == "MP 102302846"
    assert names["lemat:171942_cf_v20261218"] == "LeMat 171942"
    assert names["oc20:al_385_v20261210"] == "Al 385"
    assert len(set(names.values())) == len(names)
