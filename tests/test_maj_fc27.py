import unittest
from unittest.mock import patch

from fc_clubs_api import FC27APIError

from maj_fc27 import estimate_current_division, refresh_club_profiles


class FakeFC27API:
    def get_club_overall_stats(self, club_id):
        return [{"skillRating": 1683}]

    def search_club_by_name(self, club_name, **kwargs):
        return [
            {
                "clubId": 73986,
                "currentDivision": 6,
                "promotions": 4,
                "relegations": 1,
            },
            {
                "clubId": 2011971,
                "currentDivision": 4,
                "promotions": 2,
                "relegations": 0,
            },
        ]


class OpponentClubProfileTests(unittest.TestCase):
    @patch("maj_fc27.time.sleep")
    def test_refreshes_skill_rating_and_exact_club_division_once_per_opponent(self, sleep):
        api = FakeFC27API()
        recent_matches = [
            {"opponentId": 2011971, "opponentName": "Fc Molembek"},
            {"opponentId": "2011971", "opponentName": "Fc Molembek"},
        ]

        profiles = refresh_club_profiles(api, recent_matches, {}, 73986, "AZERTYTEAM")

        self.assertEqual(profiles["2011971"]["skillRating"], 1683)
        self.assertEqual(profiles["2011971"]["currentDivision"], 4)
        self.assertEqual(profiles["2011971"]["estimatedDivision"], 3)
        self.assertEqual(profiles["2011971"]["seasonPromotions"], 2)
        self.assertEqual(profiles["2011971"]["seasonRelegations"], 0)
        self.assertEqual(profiles["2011971"]["clubName"], "Fc Molembek")
        self.assertIn("skillRatingUpdatedAt", profiles["2011971"])
        self.assertIn("divisionUpdatedAt", profiles["2011971"])
        self.assertEqual(profiles["73986"]["skillRating"], 1683)
        self.assertNotIn("currentDivision", profiles["73986"])
        self.assertEqual(profiles["73986"]["currentDivisionRaw"], 6)
        self.assertEqual(profiles["73986"]["estimatedDivision"], 2)
        self.assertEqual(sleep.call_count, 1)

    def test_estimated_division_is_limited_to_elite_and_division_5(self):
        self.assertEqual(estimate_current_division(8, 1), 0)
        self.assertEqual(estimate_current_division(1, 3), 5)
        self.assertIsNone(estimate_current_division(None, 0))
        self.assertIsNone(estimate_current_division(2.5, 0))

    @patch("maj_fc27.time.sleep")
    def test_failed_rating_refresh_preserves_last_value_and_still_updates_division(self, sleep):
        class PartiallyFailingAPI(FakeFC27API):
            def get_club_overall_stats(self, club_id):
                raise FC27APIError("EA temporarily unavailable")

        profiles = {
            "2011971": {
                "clubId": "2011971",
                "skillRating": 1600,
                "skillRatingUpdatedAt": "2026-11-01T00:00:00+00:00",
            }
        }

        result = refresh_club_profiles(
            PartiallyFailingAPI(),
            [{"opponentId": 2011971, "opponentName": "Fc Molembek"}],
            profiles,
            73986,
            "AZERTYTEAM",
        )

        self.assertEqual(result["2011971"]["skillRating"], 1600)
        self.assertEqual(result["2011971"]["currentDivision"], 4)
        self.assertEqual(sleep.call_count, 1)


if __name__ == "__main__":
    unittest.main()
