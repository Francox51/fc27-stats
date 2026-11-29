import unittest

from analyse_matchs import (
    classer_tendances_match,
    construire_evaluations_matchs,
    evaluer_note_collective_evenementielle,
)


def event_row(
    *,
    shots=0,
    forward_passes=0,
    high_recoveries=0,
    defensive_losses=0,
    crosses=0,
    dribbles=0,
    aggressive_actions=0,
    shots_off_target=0,
    through_passes=0,
    passes_completed=0,
    passes_failed=0,
    interceptions=0,
    tackles_won=0,
):
    return {
        "position": "ST",
        "secondsPlayed": 5400,
        "shotsOnTarget": shots,
        "shotsOffTarget": shots_off_target,
        "passesCompletedForward": forward_passes,
        "throughPasses": through_passes,
        "possessionWonAttackingThird": high_recoveries,
        "possessionLostDefensiveThird": defensive_losses,
        "passesCompletedCross": crosses,
        "passesFailedCross": 0,
        "dribblesCompleted": dribbles,
        "dangerousTackles": aggressive_actions,
        "foulsConceded": 0,
        "passesCompleted": passes_completed,
        "passesFailed": passes_failed,
        "interceptions": interceptions,
        "tacklesWon": tackles_won,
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

    def test_event_match_collective_score_is_recalculated_with_new_model(self):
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

        expected = evaluer_note_collective_evenementielle(rows["1"], 2, 1)
        expected_opponent = evaluer_note_collective_evenementielle(
            opponent_rows["1"], 1, 2
        )
        self.assertEqual(result["1"]["club"]["note_20"], expected["note_20"])
        self.assertEqual(
            result["1"]["adversaire"]["note_20"],
            expected_opponent["note_20"],
        )
        self.assertEqual(
            result["1"]["adversaire"]["detail_notes"],
            expected_opponent["detail_notes"],
        )
        self.assertEqual(result["1"]["club"]["tendance_principale"], "Domination maîtrisée")
        self.assertEqual(existing["1"]["club"]["tendances"], ["Ancienne tendance"])

    def test_opponent_who_quits_is_given_zero_even_without_player_stats(self):
        result = construire_evaluations_matchs(
            ["1"],
            {"1": [event_row(shots=8)]},
            {},
            {"1": {"goals": 3, "goalsAgainst": 0, "dnf": True, "result": "win"}},
            {},
        )

        self.assertEqual(result["1"]["adversaire"]["note_20"], 0.0)
        self.assertEqual(
            result["1"]["adversaire"]["detail_notes"],
            {
                "attaque_5": 0.0,
                "construction_7": 0.0,
                "progression_3": 0.0,
                "defense_5": 0.0,
            },
        )

    def test_opponent_rating_is_not_forced_to_zero_when_our_club_quits(self):
        opponent_rows = {"1": [event_row(shots=6, passes_completed=30)]}
        result = construire_evaluations_matchs(
            ["1"],
            {"1": [event_row(shots=8)]},
            opponent_rows,
            {"1": {"goals": 0, "goalsAgainst": 2, "dnf": True, "result": "loss"}},
            {},
        )
        expected = evaluer_note_collective_evenementielle(opponent_rows["1"], 2, 0)

        self.assertEqual(result["1"]["adversaire"]["note_20"], expected["note_20"])

    def test_well_played_loss_can_outscore_a_poor_win(self):
        strong_loss = evaluer_note_collective_evenementielle(
            [
                event_row(
                    shots=8,
                    shots_off_target=4,
                    forward_passes=20,
                    through_passes=5,
                    dribbles=15,
                    passes_completed=90,
                    passes_failed=10,
                    interceptions=10,
                    tackles_won=20,
                )
            ],
            1,
            2,
        )
        poor_win = evaluer_note_collective_evenementielle(
            [
                event_row(
                    shots=1,
                    passes_completed=1,
                    passes_failed=4,
                )
            ],
            2,
            1,
        )

        self.assertGreater(strong_loss["note_20"], poor_win["note_20"])
        self.assertEqual(
            set(strong_loss["detail_notes"]),
            {"attaque_5", "construction_7", "progression_3", "defense_5"},
        )
        self.assertTrue(
            all(
                0 <= score <= int(key.rsplit("_", 1)[1])
                for key, score in strong_loss["detail_notes"].items()
            )
        )
        self.assertEqual(
            round(sum(strong_loss["detail_notes"].values()), 1),
            strong_loss["note_20"],
        )

    def test_constructed_play_improves_construction_points(self):
        built_play = evaluer_note_collective_evenementielle(
            [
                event_row(
                    forward_passes=20,
                    passes_completed=90,
                    passes_failed=10,
                )
            ],
            2,
            1,
        )
        rushed_play = evaluer_note_collective_evenementielle(
            [
                event_row(
                    forward_passes=2,
                    passes_completed=20,
                    passes_failed=80,
                )
            ],
            2,
            1,
        )

        self.assertGreater(
            built_play["detail_notes"]["construction_7"],
            rushed_play["detail_notes"]["construction_7"],
        )

    def test_fewer_goals_conceded_improve_defense_points(self):
        rows = [event_row(interceptions=4, tackles_won=4)]
        clean_defense = evaluer_note_collective_evenementielle(rows, 2, 0)
        leaky_defense = evaluer_note_collective_evenementielle(rows, 2, 4)

        self.assertGreater(
            clean_defense["detail_notes"]["defense_5"],
            leaky_defense["detail_notes"]["defense_5"],
        )

    def test_legacy_match_without_event_data_drops_its_old_score(self):
        existing = {
            "1": {
                "matchId": 1,
                "club": {"note_20": 14.2},
                "adversaire": {"note_20": 9.5},
            }
        }

        result = construire_evaluations_matchs(
            ["1"],
            {"1": [{"position": "ST", "goals": 2, "shots": 4}]},
            {"1": [{"position": "ST", "goals": 1, "shots": 2}]},
            {"1": {"goals": 2, "goalsAgainst": 1}},
            existing,
        )

        self.assertNotIn("note_20", result["1"]["club"])
        self.assertNotIn("note_20", result["1"]["adversaire"])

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
        self.assertNotIn("note_20", result["1"]["club"])


if __name__ == "__main__":
    unittest.main()
