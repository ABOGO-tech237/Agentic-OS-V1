#!/usr/bin/env python3
# Lignes réelles de llama-server b8681 pour l'annulation. GNU GPL v3.
"""Vérifie les regex d'annulation et de libération du slot."""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("ai_bench", ROOT / "tests" / "ai-bench.py")
assert SPEC and SPEC.loader
BENCH = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BENCH)

# Lignes relevées sur llama-server b8681.
REAL_PROMPT = "slot update_slots: id  0 | task 0 | new prompt, n_ctx_slot = 4096, n_keep = 0, task.n_tokens = 1812"
REAL_CANCEL = "srv          stop: cancel task, id_task = 0"
REAL_RELEASE = "slot      release: id  0 | task 0 | stop processing: n_tokens = 64, truncated = 0"
REAL_PROMPT_15 = "slot update_slots: id  0 | task 15 | new prompt, n_ctx_slot = 4096, n_keep = 0, task.n_tokens = 128"
REAL_CANCEL_15 = "srv          stop: cancel task, id_task = 15"
REAL_RELEASE_15 = "slot      release: id  0 | task 15 | stop processing: n_tokens = 128, truncated = 0"
OTHER_SLOT_RELEASE = "slot      release: id  1 | task 15 | stop processing: n_tokens = 128, truncated = 0"


class CancelLogTests(unittest.TestCase):
    def test_cancel_regex_matches_real_b8681_line(self) -> None:
        match = BENCH.CANCEL_TASK_RE.search(REAL_CANCEL)
        self.assertIsNotNone(match)
        self.assertEqual(match.group(1), "0")
        match15 = BENCH.CANCEL_TASK_RE.search(REAL_CANCEL_15)
        self.assertIsNotNone(match15)
        self.assertEqual(match15.group(1), "15")
        self.assertIsNone(BENCH.CANCEL_TASK_RE.search("cancel task 15"))

    def test_slot_release_regex_matches_real_b8681_line(self) -> None:
        match = BENCH.SLOT_RELEASE_RE.search(REAL_RELEASE)
        self.assertIsNotNone(match)
        self.assertEqual(match.group(1), "0")
        self.assertEqual(match.group(2), "0")
        match15 = BENCH.SLOT_RELEASE_RE.search(REAL_RELEASE_15)
        self.assertIsNotNone(match15)
        self.assertEqual(match15.group(2), "15")

    def test_released_slot_must_match_cancelled_task(self) -> None:
        text = "\n".join((REAL_PROMPT, REAL_CANCEL, REAL_RELEASE))
        self.assertEqual(BENCH.cancelled_slot_released(text), ("0", "0"))
        text15 = "\n".join((REAL_PROMPT_15, REAL_CANCEL_15, REAL_RELEASE_15))
        self.assertEqual(BENCH.cancelled_slot_released(text15), ("0", "15"))
        wrong_slot = "\n".join((REAL_PROMPT_15, REAL_CANCEL_15, OTHER_SLOT_RELEASE))
        self.assertIsNone(BENCH.cancelled_slot_released(wrong_slot))
        wrong_task = "\n".join((REAL_PROMPT_15, REAL_CANCEL_15, REAL_RELEASE))
        self.assertIsNone(BENCH.cancelled_slot_released(wrong_task))
        before_cancel = "\n".join((REAL_PROMPT_15, REAL_RELEASE_15, REAL_CANCEL_15))
        self.assertIsNone(BENCH.cancelled_slot_released(before_cancel))


if __name__ == "__main__":
    unittest.main(verbosity=2)
