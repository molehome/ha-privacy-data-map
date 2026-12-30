"""The carry-across script prints SQL and runs nothing. site/test runs what it prints."""

import importlib.util
import json
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "carry", Path(__file__).parents[1] / "scripts" / "carry_reviews.py"
)
carry = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(carry)
ITEM = {"key": "met@us", "old_hash": "0" * 16, "new_hash": "a" * 16}


def test_one_statement_for_each_policy(tmp_path, capsys) -> None:
    path = tmp_path / "list.json"
    path.write_text(json.dumps([ITEM, {**ITEM, "key": "hive"}]))
    assert carry.main([str(path)]) == 0
    out = capsys.readouterr().out
    assert out.count("UPDATE reviews SET") == out.count(";") == 2
    assert "domain = 'met@us'" in out


@pytest.mark.parametrize(
    "items",
    [
        {},
        [{**ITEM, "key": "x' OR 1=1 --"}],
        [{**ITEM, "new_hash": "'; DROP TABLE reviews"}],
        [{**ITEM, "new_hash": ITEM["old_hash"]}],
        [{**ITEM, "extra": 1}],
        [ITEM, ITEM],
    ],
)
def test_anything_odd_stops_it(items) -> None:
    with pytest.raises(SystemExit):
        carry.check(items)


def test_pairs_lists_only_what_changed(tmp_path, capsys) -> None:
    old, new = tmp_path / "old.json", tmp_path / "new.json"
    old.write_text(
        json.dumps(
            {
                "met": {"hash": "0" * 16},
                "same": {"hash": "b" * 16},
                "gone": {"hash": "c" * 16},
            }
        )
    )
    new.write_text(
        json.dumps(
            {
                "met": {"hash": "a" * 16},
                "same": {"hash": "b" * 16},
                "added": {"hash": "d" * 16},
            }
        )
    )
    assert carry.main(["pairs", str(old), str(new)]) == 0
    assert json.loads(capsys.readouterr().out) == [{**ITEM, "key": "met"}]
