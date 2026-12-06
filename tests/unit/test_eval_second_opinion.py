"""execution/eval_second_opinion.py: keyword scoring of Gemini's second opinion. No network, no images."""
import importlib.util
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "eval_second_opinion", Path(__file__).resolve().parents[2] / "execution" / "eval_second_opinion.py")
ev = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ev)


def test_condition_and_alternatives_are_scored_separately():
    row = {"class": "WhiteFly"}
    s = ev.score(row, {"crop": "Tomato", "condition": "Sooty mold", "other_possibilities": ["Whitefly infestation"]})
    assert s == {"crop_correct": True, "condition_correct": False, "in_alternatives": True}


def test_rice_accepts_paddy_and_missing_fields_are_wrong_not_errors():
    assert ev.score({"class": "Leaf_smut"}, {"crop": "Paddy", "condition": "Leaf smut"})["condition_correct"]
    assert ev.score({"class": "Brown_spot"}, {"crop": None, "condition": None}) == {
        "crop_correct": False, "condition_correct": False, "in_alternatives": False}


def test_every_unseen_class_has_a_rule():
    import csv
    path = Path(__file__).resolve().parents[2] / "disease_model" / "splits" / "unseen_test.csv"
    with open(path, encoding="utf-8", newline="") as f:
        classes = {r["original_label"] for r in csv.DictReader(f)}
    assert classes == set(ev.RULES)
