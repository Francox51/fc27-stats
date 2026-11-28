import unittest

from analyse_matchs import classer_tendances_match, construire_evaluations_matchs


def event_row(
    *,
    shots=0,
    forward_passes=0,
    high_recoveries=0,
    defensive_losses=0,
    crosses=0,
    dribbles=0,
    aggressive_actions=0,
):
    return {
        "position": "ST",
        "secondsPlayed": 5400,
        "shotsOnTarget": shots,
        "shotsOffTarget": 0,
        "passesCompletedForward": forward_passes,
        "throughPasses": 0,
        "possessionWonAttackingThird": high_recoveries,
        "possessionLostDefensiveThird": defensive_losses,
        "passesCompletedCross": crosses,
        "passesFailedCross": 0,
        "dribblesCompleted": dribbles,
        "dangerousTackles": aggressive_actions,
        "foulsConceded": 0,
        "passesCompleted": 0,
        "passesFailed": 0,
    }


class MatchTrendsTests(unittest.TestCase):
    def test_dominant_team_gets_one_primary_and_at_most_two_secondary_trends(self):
        trends = classer_tendances_match(
            [event_row(shots=14, forward_passes=20, high_recoveries=4, crosses=4)],
            [event_row(shots=6, forward_passes=10, high_recoveries=1)],
            2,
            1,
        )

        self.assertEqual(trends[0], "Domination maîtrisée")
        self.assertLessEqual(len(trends), 3)

    def test_low_dominance_winner_is_classified_as_counter_or_hold_up_by_efficiency(self):
        counter = classer_tendances_match(
            [event_row(shots=2, forward_passes=3)],
            [event_row(shots=10, forward_passes=20, high_recoveries=4)],
            2,
            1,
        )
        hold_up = classer_tendances_match(
            [event_row(shots=8, forward_passes=3)],
            [event_row(shots=12, forward_passes=20, high_recoveries=4)],
            2,
            1,
        )

        self.assertEqual(counter[0], "Réalisme en contre")
        self.assertEqual(hold_up[0], "Hold-up")

    def test_high_scoring_even_match_is_open(self):
        trends = classer_tendances_match(
            [event_row(shots=8, forward_passes=12, high_recoveries=2)],
            [event_row(shots=8, forward_passes=12, high_recoveries=2)],
            5,
            5,
        )

        self.assertEqual(trends[0], "Match ouvert")

    def test_existing_collective_scores_are_preserved_while_trends_update(self):
        existing = {
            "1": {
                "matchId": 1,
                "club": {"note_20": 14.2, "tendances": ["Ancienne tendance"]},
                "adversaire": {"note_20": 9.5, "tendances": ["Ancienne tendance"]},
            }
        }
        rows = {
            "1": [event_row(shots=14, forward_passes=20, high_recoveries=4)],
        }
        opponent_rows = {
            "1": [event_row(shots=6, forward_passes=10, high_recoveries=1)],
        }

        result = construire_evaluations_matchs(
            ["1"],
            rows,
            opponent_rows,
            {"1": {"goals": 2, "goalsAgainst": 1}},
            existing,
        )

        self.assertEqual(result["1"]["club"]["note_20"], 14.2)
        self.assertEqual(result["1"]["adversaire"]["note_20"], 9.5)
        self.assertEqual(result["1"]["club"]["tendance_principale"], "Domination maîtrisée")
        self.assertEqual(existing["1"]["club"]["tendances"], ["Ancienne tendance"])

    def test_trends_are_not_reclassified_without_a_match_result(self):
        existing = {
            "1": {
                "matchId": 1,
                "club": {"note_20": 14.2, "tendances": ["Ancienne tendance"]},
                "adversaire": {"note_20": 9.5, "tendances": ["Ancienne tendance"]},
            }
        }

        result = construire_evaluations_matchs(
            ["1"],
            {"1": [event_row(shots=14, forward_passes=20, high_recoveries=4)]},
            {"1": [event_row(shots=6, forward_passes=10, high_recoveries=1)]},
            {},
            existing,
        )

        self.assertEqual(result["1"]["club"]["tendances"], ["Ancienne tendance"])
        self.assertEqual(result["1"]["club"]["note_20"], 14.2)


if __name__ == "__main__":
    unittest.main()
