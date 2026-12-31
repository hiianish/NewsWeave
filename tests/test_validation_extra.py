from __future__ import annotations

import copy
import json

from conftest import SAMPLE_PATH

from newsweave.validation.checks import extra_puzzle_checks
from newsweave.validation.rules import check_puzzle_dict
from newsweave.validation.runner import run_official_checker, validate_files


def test_sample_has_no_extra_or_grounding_errors(sample_data, sample_snapshot):
    assert check_puzzle_dict(sample_data) == []
    assert extra_puzzle_checks(sample_data) == []
    assert extra_puzzle_checks(sample_data, snapshot=sample_snapshot) == []


def test_grounding_detects_answer_missing_from_source(sample_data, sample_snapshot):
    target = sample_data["words"][0]
    snapshot = sample_snapshot.model_copy(deep=True)
    article = next(a for a in snapshot.articles if a.url == target["source"]["url"])
    article.title = "Space drama breaks record"
    article.body_text = "A full report with no relevant answer token in the stored text."
    errors = extra_puzzle_checks(sample_data, snapshot=snapshot)
    assert any("answer does not appear in its source article" in e for e in errors)


def test_grounding_detects_source_not_in_snapshot(sample_data, sample_snapshot):
    p = copy.deepcopy(sample_data)
    p["words"][0]["source"]["url"] = "https://example.com/news/not-in-snapshot"
    assert check_puzzle_dict(p) == []
    errors = extra_puzzle_checks(p, snapshot=sample_snapshot)
    assert any("source url is not in the news snapshot" in e for e in errors)


def test_extra_check_requires_all_words_attempted_unless_gave_up(sample_data):
    p = copy.deepcopy(sample_data)
    ent = next(x for x in p["plays"] if x["persona"] == "entertainment_fan")
    ent["attempts"] = ent["attempts"][:-1]  # 7 attempts, still gave_up=False, words_solved=6
    assert check_puzzle_dict(p) == []  # checker itself does not enforce completeness
    errors = extra_puzzle_checks(p)
    assert any("did not attempt all words and did not give up" in e for e in errors)


def test_extra_check_rejects_duplicate_attempts(sample_data):
    p = copy.deepcopy(sample_data)
    ent = next(x for x in p["plays"] if x["persona"] == "entertainment_fan")
    ent["attempts"].append(copy.deepcopy(ent["attempts"][-1]))
    assert check_puzzle_dict(p) == []
    errors = extra_puzzle_checks(p)
    assert any("duplicate attempt for 6D" in e for e in errors)


def test_extra_check_requires_uppercase_guess(sample_data):
    p = copy.deepcopy(sample_data)
    p["plays"][0]["attempts"][0]["guess"] = "wicket"
    errors = extra_puzzle_checks(p)
    assert any("must be empty or uppercase A-Z" in e for e in errors)


def test_extra_check_gave_up_without_attempts(sample_data):
    p = copy.deepcopy(sample_data)
    p["plays"][0]["attempts"] = []
    p["plays"][0]["gave_up"] = True
    errors = extra_puzzle_checks(p)
    assert any("gave_up without any attempts" in e for e in errors)


def test_validate_files_sample_and_official_checker():
    outcome = validate_files([SAMPLE_PATH], run_official=True)
    assert outcome.passed is True
    assert outcome.official is not None and outcome.official.passed
    assert "PASS" in outcome.official.output
    assert outcome.reports[0].path == SAMPLE_PATH
    assert outcome.reports[0].errors == []

    direct = run_official_checker([SAMPLE_PATH])
    assert direct.passed and direct.returncode == 0


def test_validate_files_invalid_and_malformed(tmp_path, sample_data):
    bad = copy.deepcopy(sample_data)
    bad["words"][0]["clue"] = "A trailer appears here"
    bad_path = tmp_path / "bad.json"
    bad_path.write_text(json.dumps(bad), encoding="utf-8")

    malformed = tmp_path / "malformed.json"
    malformed.write_text("{not valid json", encoding="utf-8")

    outcome = validate_files([bad_path, malformed], run_official=True)
    assert outcome.passed is False
    assert outcome.official is not None and not outcome.official.passed

    bad_report = outcome.reports[0]
    assert any("clue contains the answer" in e for e in bad_report.errors)
    assert bad_report.official_passed is False

    malformed_report = outcome.reports[1]
    assert any("bad format" in e for e in malformed_report.errors)
    assert malformed_report.official_passed is False


def test_validate_files_with_snapshot_grounding(sample_snapshot, tmp_path):
    outcome = validate_files([SAMPLE_PATH], run_official=True, snapshot=sample_snapshot)
    assert outcome.passed is True
