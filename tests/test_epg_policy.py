"""Tests for epg_policy.py: the EPG rebind decision logic (port of remap-epg.py).

Run from the repo root:
    PYTHONPATH=dispatcharr-plugins/kodi-lineup python3 -m unittest discover -s tests
"""
import unittest

from epg_policy import (
    accepts, call_from_tvg, better_candidate, fallback_order, norm,
    parse_callsign, plan_for_channel, region_of,
)


class NormTests(unittest.TestCase):
    def test_source_tag_is_stripped(self):
        self.assertEqual(norm("CNN.HD.us2"), norm("CNN"))
        self.assertEqual(norm("KXAN-DT.us_locals1"), norm("KXAN-DT"))

    def test_region_prefix_is_stripped(self):
        self.assertEqual(norm("US: ESPN HD"), norm("ESPN HD"))

    def test_quality_tokens_are_stripped(self):
        self.assertEqual(norm("ESPN HD RAW 4K"), norm("ESPN"))


class RegionTests(unittest.TestCase):
    def test_group_wins_over_name(self):
        # the group's tag wins when it has one ("US" beats the name's "MX:")
        self.assertEqual(region_of("US NETWORKS", "MX: SOMETHING"), "us")

    def test_name_decides_when_group_is_silent(self):
        # "Austin Local" carries no region tag, so the name's MX: applies
        self.assertEqual(region_of("Austin Local", "MX: SOMETHING"), "mx")

    def test_name_prefix_used_when_group_silent(self):
        self.assertEqual(region_of("", "FR: CANAL+ LIVE 1"), "fr")

    def test_vip_and_mexico_map_to_mx(self):
        self.assertEqual(region_of("Anything", "VIP: CANAL 13 (CAMPECHE)"), "mx")
        self.assertEqual(region_of("MX| MEXICO", "whatever"), "mx")

    def test_unknown_region(self):
        self.assertIsNone(region_of("Sports", "DEEP STATE TV"))


class AcceptTests(unittest.TestCase):
    def test_us_accepts_ca_rides(self):
        self.assertTrue(accepts("us", "ca"))

    def test_us_rejects_fr(self):
        self.assertFalse(accepts("us", "fr"))

    def test_unknown_region_accepts_everything(self):
        self.assertTrue(accepts(None, "fr"))


class CallsignTests(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_callsign("US: NBC 36 (KXAN) AUSTIN"), "KXAN")
        self.assertIsNone(parse_callsign("US: ESPN HD"))

    def test_valid_call_from_tvg(self):
        self.assertEqual(call_from_tvg("KXAN-DT.us_locals1"), "kxan")
        self.assertIsNone(call_from_tvg("CNN.HD.us2"))

    def test_better_candidate_prefers_non_pacific(self):
        self.assertTrue(better_candidate("KCPQ-DT.us", "KCPQ-DT.us (pacific)"))
        self.assertFalse(better_candidate("KCPQ-DT.us (pacific)", "KCPQ-DT.us"))


class FallbackOrderTests(unittest.TestCase):
    def test_us_order(self):
        self.assertEqual(fallback_order("us"), ["us", "us_locals1", "us2", "us"])

    def test_mx_order(self):
        self.assertEqual(fallback_order("mx"), ["mx", "mx", "us2", "es"])

    def test_other_region(self):
        self.assertEqual(fallback_order("fr"), ["fr", "us2", "us"])


class PlanForChannelTests(unittest.TestCase):
    INDEX = {
        norm("KXAN-DT"): {"us_locals1": "KXAN-DT.us_locals1"},
        norm("ESPN"): {"us2": "ESPN.HD.us2", "us": "ESPN.us"},
        norm("CANAL+ LIVE 1"): {"fr": "CANALPLUS1.fr"},
    }
    CALLS = {"kxan": "KXAN-DT.us_locals1"}
    NOGUIDE = "no-guide"

    def test_callsign_match_wins(self):
        verdict = plan_for_channel(
            "US: NBC 36 (KXAN) AUSTIN", "Austin Local", "KTRK.us", self.NOGUIDE,
            self.INDEX, self.CALLS)
        self.assertEqual(verdict[0], "rebind")
        self.assertEqual(verdict[1], "KXAN-DT.us_locals1")
        self.assertEqual(verdict[2], "callsign")

    def test_already_correct(self):
        verdict = plan_for_channel(
            "US: NBC 36 (KXAN) AUSTIN", "Austin Local", "KXAN-DT.us_locals1",
            self.NOGUIDE, self.INDEX, self.CALLS)
        self.assertEqual(verdict[0], "keep")

    def test_region_match(self):
        verdict = plan_for_channel(
            "FR: CANAL+ LIVE 1 ᴿᴬᵚ", "Sports: International", "ESPN.HD.us2",
            self.NOGUIDE, self.INDEX, {})
        self.assertEqual(verdict[0], "rebind")
        self.assertEqual(verdict[1], "CANALPLUS1.fr")
        self.assertEqual(verdict[2], "region")

    def test_wrong_region_binding_is_unbound(self):
        # a Mexican channel bound to a French guide: nothing correct available
        verdict = plan_for_channel(
            "VIP: CANAL 13 (CAMPECHE)", "Mexico VIP", "CANALPLUS1.fr",
            self.NOGUIDE, self.INDEX, {})
        self.assertEqual(verdict[0], "unbind")

    def test_already_parked_is_kept(self):
        verdict = plan_for_channel(
            "VIP: CANAL 13 (CAMPECHE)", "Mexico VIP", "no-guide",
            self.NOGUIDE, self.INDEX, {})
        self.assertEqual(verdict[0], "keep")

    def test_unknown_region_is_left_alone(self):
        verdict = plan_for_channel(
            "DEEP STATE TV", "Sports", "WEIRD.xx", self.NOGUIDE,
            self.INDEX, {})
        self.assertEqual(verdict[0], "none")

    def test_us_channel_bound_to_french_guide_gets_unbound(self):
        verdict = plan_for_channel(
            "US: DISNEY CHANNEL WEST", "Kids", "DisneyChannel.hu",
            self.NOGUIDE, self.INDEX, {})
        self.assertEqual(verdict[0], "unbind")


if __name__ == "__main__":
    unittest.main()
