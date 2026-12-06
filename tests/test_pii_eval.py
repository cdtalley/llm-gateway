"""Guard the numbers the README quotes for the redactor: if rules change, this fails first."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks"))
import pii_eval


def test_structured_types_meet_precision_and_recall_floor() -> None:
    result = pii_eval.evaluate()
    assert result["regex_types"]["precision"] >= 0.95
    assert result["regex_types"]["recall"] >= 0.90


def test_ner_lite_limits_are_known_and_bounded() -> None:
    result = pii_eval.evaluate()
    # NER-lite is cue and gazetteer based: it must catch most cued names, and the set keeps
    # its known misses visible rather than hiding them.
    assert result["ner_lite_types"]["recall"] >= 0.6
    assert any("Rodrigo Alvarez" in miss for miss in result["misses"])
