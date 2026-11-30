"""Tests for names.py: the normalisation the curated lineup relies on.

Run from the repo root:
    PYTHONPATH=dispatcharr-plugins/kodi-lineup python3 -m unittest discover -s tests
"""
import unittest

import names
from names import core, region, same_identity, same_region, slot_label


class CoreTests(unittest.TestCase):
    def test_provider_and_quality_noise_falls_out(self):
        self.assertEqual(core("US: HALLMARK HD"), core("AT&T: HALLMARK CHANNEL"))
        self.assertEqual(core("US: ESPN HD"), core("PRIME: ESPN"))

    def test_different_networks_never_match(self):
        self.assertNotEqual(core("US: HALLMARK M & M HD"), core("US: HALLMARK HD"))
        self.assertNotEqual(core("US: HALLMARK DRAMA HD"), core("US: HALLMARK HD"))

    def test_empty_and_none_are_safe(self):
        self.assertEqual(core(None), "")
        self.assertEqual(core(""), "")
        self.assertEqual(core("   "), "")


class RegionTests(unittest.TestCase):
    def test_region_tag(self):
        self.assertEqual(region("US: ESPN HD"), "US")
        self.assertEqual(region("MX: ESPN 3"), "MX")

    def test_no_region(self):
        self.assertIsNone(region("HALLMARK HD"))

    def test_same_region_allows_untagged(self):
        self.assertTrue(same_region("US: ESPN HD", "ESPN HD"))
        self.assertFalse(same_region("US: ESPN HD", "MX: ESPN 3"))


class SameIdentityTests(unittest.TestCase):
    def test_cross_provider_same_channel(self):
        self.assertTrue(same_identity("US: FOX 7 HD [AUSTIN]", "RK: FOX 7 AUSTIN ᴿᴬᵂ"))

    def test_different_channels(self):
        self.assertFalse(same_identity("US: ESPN HD", "US: ESPN 2 HD"))


class SlotLabelTests(unittest.TestCase):
    def test_event_slot_with_fixture(self):
        self.assertEqual(
            slot_label("NFL  | 02 - 1pm Chargers at Bills"),
            ("NFL", "1pm Chargers at Bills"),
        )

    def test_empty_slot(self):
        self.assertEqual(slot_label("NBA 06 :"), ("NBA", ""))

    def test_decoration_only_label_is_empty(self):
        self.assertEqual(slot_label("NFL  | 03 - ᴴᴰ"), ("NFL", ""))

    def test_non_slot_names_are_rejected(self):
        self.assertIsNone(slot_label("US: FOX 7 HD [AUSTIN]"))
        self.assertIsNone(slot_label("PPP: Soccer"))

    def test_unmanaged_leagues_are_rejected(self):
        self.assertIsNone(slot_label("XYZ 12 - anything"))


if __name__ == "__main__":
    unittest.main()


class SlotOverrideNameTests(unittest.TestCase):
    def test_event_label_becomes_league_prefixed(self):
        self.assertEqual(
            names.slot_override_name("NFL", "1pm Chargers at Bills", "NFL Live 2"),
            "NFL: 1pm Chargers at Bills",
        )

    def test_empty_slot_falls_back_to_the_generic_name(self):
        self.assertEqual(names.slot_override_name("NFL", "", "NFL Live 2"), "NFL Live 2")


if __name__ == "__main__":
    unittest.main()
