import json
from importlib import resources

from saddlebench.scoring.uma import load_subset


def test_load_subset_json_and_text(tmp_path):
    j = tmp_path / "s.json"
    j.write_text(json.dumps({"description": "x", "saddle_ids": ["sad_a", "sad_b", "sad_a"]}))
    assert load_subset(j) == {"sad_a", "sad_b"}
    t = tmp_path / "s.txt"
    t.write_text("sad_a\n\n# comment\nsad_c\n")
    assert load_subset(t) == {"sad_a", "sad_c"}


def test_analyzer_template_has_placeholder():
    html = resources.files("saddlebench.analyze").joinpath("analyzer.html").read_text()
    assert html.count("/*__SADDLEBENCH_DATA__*/null") == 1
