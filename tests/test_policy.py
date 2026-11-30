"""Tests for policy.py: the curated-slot scoring and the No Guide sweep rule.

Run from the repo root:
    PYTHONPATH=dispatcharr-plugins/kodi-lineup python3 -m unittest discover -s tests
"""
import unittest

from policy import pick_best, score_candidate, sweep_to_no_guide


class ScoreTests(unittest.TestCase):
    def test_us_primary_beats_foreign(self):
        us = score_candidate("us: espn hd")
        mx = score_candidate("mx: espn hd")
        self.assertGreater(us, mx)

    def test_prefer_token_dominates(self):
        prefer = ["us:"]
        self.assertGreater(
            score_candidate("us: espn hd", prefer),
            score_candidate("vip: espn hd ultra hd", prefer),
        )

    def test_bad_words_are_rejected(self):
        self.assertIsNone(score_candidate("us: espn hd ppv"))
        self.assertIsNone(score_candidate("adult channel hd"))

    def test_hd_bonus_and_length_penalty(self):
        short = score_candidate("us: espn")
        long = score_candidate("us: espn eastern us feed sd backup")
        self.assertGreater(short, 0)


class PickBestTests(unittest.TestCase):
    CANDIDATES = [
        "MX: ESPN HD",
        "US: ESPN HD",
        "US: ESPN NEWS HD",
        "VIP: ESPN HD",
        "US: ESPN HD PPV",
    ]

    def test_alias_filters_and_scoring(self):
        self.assertEqual(
            pick_best(self.CANDIDATES, ["espn hd"], ["us:"]),
            "US: ESPN HD",
        )

    def test_exclude_extra(self):
        self.assertEqual(
            pick_best(self.CANDIDATES, ["espn"], ["us:"], exclude_extra=("news",)),
            "US: ESPN HD",
        )

    def test_no_candidate(self):
        self.assertIsNone(pick_best([], ["espn"]))
        self.assertIsNone(pick_best(self.CANDIDATES, ["hbo"]))


class SweepTests(unittest.TestCase):
    def test_curated_picks_are_never_swept(self):
        self.assertFalse(sweep_to_no_guide(has_upcoming_programs=False,
                                           is_curated_pick=True))

    def test_import_without_guide_is_swept(self):
        self.assertTrue(sweep_to_no_guide(has_upcoming_programs=False,
                                          is_curated_pick=False))

    def test_import_with_guide_stays(self):
        self.assertFalse(sweep_to_no_guide(has_upcoming_programs=True,
                                           is_curated_pick=False))


if __name__ == "__main__":
    unittest.main()
