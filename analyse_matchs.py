import json
from copy import deepcopy
from collections import defaultdict
from pathlib import Path

JOUEURS_CLUB_JSON = Path("joueurs_matchs_fc27.json")
JOUEURS_ADV_JSON = Path("adversaires_joueurs_fc27.json")
MATCHS_JSON = Path("matchs_fc27.json")
EVALUATIONS_JSON = Path("evaluation_matchs_fc27.json")

# Médianes et intervalles interquartiles figés sur les 20 matchs événementiels
# disponibles au calibrage initial.
NOTE_20_BENCHMARKS = {
    "shots": (5.144096942, 3.542836383),
    "shots_on_target": (4.160231251, 2.570446696),
    "goals": (4.5, 3.0),
    "pass_accuracy": (0.7627877238, 0.07163461538),
    "passes_completed": (14.88243591, 2.807666681),
    "forward_passes": (10.33270451, 5.344226625),
    "dribbles": (17.05782898, 4.522369513),
    "defensive_actions": (1.959916837, 1.106813694),
    "goals_against": (3.0, 2.25),
}


def load_json_list(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, list) else []


def load_json_dict(path: Path) -> dict:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, dict) else {}


def resume_controle_match(players_rows: list[dict]) -> dict:
    goals = sum(p.get("goals", 0) or 0 for p in players_rows)
    shots = sum(p.get("shots", 0) or 0 for p in players_rows)
    passes_made = sum(p.get("passesMade", 0) or 0 for p in players_rows)
    pass_attempts = sum(p.get("passAttempts", 0) or 0 for p in players_rows)
    tackles_made = sum(p.get("tacklesMade", 0) or 0 for p in players_rows)
    tackle_attempts = sum(p.get("tackleAttempts", 0) or 0 for p in players_rows)

    return {
        "goals": goals,
        "shots": shots,
        "conversion_pct": round((goals / shots) * 100, 1) if shots > 0 else 0.0,
        "passes_made": passes_made,
        "pass_attempts": pass_attempts,
        "pass_accuracy_pct": round((passes_made / pass_attempts) * 100, 1) if pass_attempts > 0 else 0.0,
        "tackles_made": tackles_made,
        "tackle_success_pct": round((tackles_made / tackle_attempts) * 100, 1) if tackle_attempts > 0 else 0.0,
    }
def evaluer_match_equipe(stats: dict) -> dict:
    conv = stats["conversion_pct"]
    passes = stats["pass_accuracy_pct"]
    tacles = stats["tackles_made"]

    note_tir = min(4.0, round((conv / 35.0) * 4.0, 1)) if stats["shots"] > 0 else 0.0

    if stats["pass_attempts"] > 0:
        note_passes = max(0.0, min(3.0, round(((passes - 60.0) / 32.0) * 3.0, 1)))
    else:
        note_passes = 0.0

    note_tacles = min(3.0, round((tacles / 12.0) * 3.0, 1))
    note_totale = round(note_tir + note_passes + note_tacles, 1)

    if passes >= 82 and conv >= 15:
        tendance = "Contrôle et efficacité"
    elif passes >= 82 and conv < 15:
        tendance = "Contrôle stérile"
    elif passes < 75 and conv >= 20:
        tendance = "Réalisme en contre"
    elif tacles >= 9 and passes < 75:
        tendance = "Match subi / gros pressing"
    else:
        tendance = "Match équilibré / irrégulier"

    return {
        "note_10": note_totale,
        "detail_notes": {
            "tir_4": note_tir,
            "passes_3": note_passes,
            "tacles_3": note_tacles,
        },
        "tendance": tendance,
    }
def grouper_par_match(rows: list[dict]) -> dict[str, list[dict]]:
    grouped = defaultdict(list)
    for r in rows:
        mid = r.get("matchId")
        if mid is not None:
            grouped[str(mid)].append(r)
    return dict(grouped)

def _entier_fc27(val) -> int:
    try:
        if val is None or val == "":
            return 0
        return int(float(val))
    except (ValueError, TypeError):
        return 0


def stats_evenement_match(rows: list[dict]) -> dict | None:
    players = [
        row for row in rows
        if isinstance(row, dict)
        and str(row.get("position") or "").strip().lower() != "any"
        and "shotsOnTarget" in row
    ]
    minutes = sum(_entier_fc27(row.get("secondsPlayed")) for row in players) / 60
    if not players or minutes <= 0:
        return None

    def total(field: str) -> int:
        return sum(_entier_fc27(row.get(field)) for row in players)

    shots = total("shotsOnTarget") + total("shotsOffTarget")
    forward_passes = total("passesCompletedForward") + total("throughPasses")
    high_recoveries = total("possessionWonAttackingThird")
    defensive_losses = total("possessionLostDefensiveThird")
    crosses = total("passesCompletedCross") + total("passesFailedCross")
    dribbles = total("dribblesCompleted")
    aggressive_actions = total("dangerousTackles") + total("foulsConceded")
    completed_passes = total("passesCompleted")
    failed_passes = total("passesFailed")

    def per_90(value: int) -> float:
        return value * 90 / minutes

    return {
        "shots": per_90(shots),
        "shots_on_target": per_90(total("shotsOnTarget")),
        "shots_total": shots,
        "forward_passes": per_90(forward_passes),
        "high_recoveries": per_90(high_recoveries),
        "defensive_losses": per_90(defensive_losses),
        "crosses": per_90(crosses),
        "dribbles": per_90(dribbles),
        "defensive_actions": per_90(total("interceptions") + total("tacklesWon")),
        "aggressive_actions": per_90(aggressive_actions),
        "passes_completed": per_90(completed_passes),
        "pass_accuracy": (
            completed_passes / (completed_passes + failed_passes)
            if completed_passes + failed_passes
            else 0.0
        ),
    }


def _note_indicateur(value: float, benchmark: str, lower_is_better: bool = False) -> float:
    median, interquartile_range = NOTE_20_BENCHMARKS[benchmark]
    direction = -1 if lower_is_better else 1
    score = 2.5 + direction * 1.5 * (value - median) / interquartile_range
    return max(0.0, min(5.0, score))


def _note_axe(stats: dict, indicators: list[tuple[str, float, bool]]) -> float:
    weighted_score = sum(
        weight * _note_indicateur(stats[key], key, lower_is_better)
        for key, weight, lower_is_better in indicators
    )
    return weighted_score / sum(weight for _, weight, _ in indicators)


def evaluer_note_collective_evenementielle(
    rows: list[dict],
    goals_for: int,
    goals_against: int,
) -> dict | None:
    stats = stats_evenement_match(rows)
    if stats is None:
        return None

    stats["goals"] = goals_for
    stats["goals_against"] = goals_against
    raw_axes = {
        "attaque": _note_axe(
            stats,
            [("shots", 1.5, False), ("shots_on_target", 1.5, False), ("goals", 2, False)],
        ),
        "construction": _note_axe(
            stats,
            [
                ("pass_accuracy", 2, False),
                ("passes_completed", 1.5, False),
                ("forward_passes", 1.5, False),
            ],
        ),
        "progression": _note_axe(
            stats,
            [("dribbles", 1, False)],
        ),
        "defense": _note_axe(
            stats,
            [
                ("defensive_actions", 1.5, False),
                ("goals_against", 3.5, True),
            ],
        ),
    }
    axis_weights = {
        "attaque_5": ("attaque", 5),
        "construction_7": ("construction", 7),
        "progression_3": ("progression", 3),
        "defense_5": ("defense", 5),
    }
    detail_notes = {
        key: round(raw_axes[name] * maximum / 5, 1)
        for key, (name, maximum) in axis_weights.items()
    }

    return {
        "note_20": round(sum(detail_notes.values()), 1),
        "detail_notes": detail_notes,
    }


def _part_relative(value: float, opponent_value: float) -> float:
    total = value + opponent_value
    return value / total if total else 0.5


def indice_domination(team: dict, opponent: dict) -> float:
    return (
        0.4 * _part_relative(team["shots"], opponent["shots"])
        + 0.4 * _part_relative(team["forward_passes"], opponent["forward_passes"])
        + 0.2 * _part_relative(team["high_recoveries"], opponent["high_recoveries"])
    )


def classer_tendances_match(
    team_rows: list[dict],
    opponent_rows: list[dict],
    goals_for: int,
    goals_against: int,
) -> list[str] | None:
    team = stats_evenement_match(team_rows)
    opponent = stats_evenement_match(opponent_rows)
    if team is None or opponent is None:
        return None

    dominance = indice_domination(team, opponent)
    goal_difference = goals_for - goals_against

    if dominance >= 0.58:
        primary = "Domination maîtrisée" if goal_difference > 0 else "Domination sans finition"
    elif dominance <= 0.45:
        if goal_difference > 0:
            team_conversion = goals_for / team["shots_total"] if team["shots_total"] else 0.0
            opponent_conversion = (
                goals_against / opponent["shots_total"] if opponent["shots_total"] else 0.0
            )
            if (
                team["shots"] < opponent["shots"]
                and team_conversion >= opponent_conversion + 0.2
            ):
                primary = "Réalisme en contre"
            else:
                primary = "Hold-up"
        elif (
            goal_difference == 0
            and team["shots"] >= 3.5
            and opponent["shots"] >= 3.5
            and goals_for + goals_against >= 6
        ):
            primary = "Match ouvert"
        else:
            primary = "Match subi"
    elif (
        team["shots"] >= 3.5
        and opponent["shots"] >= 3.5
        and goals_for + goals_against >= 6
    ):
        primary = "Match ouvert"
    elif (
        goal_difference > 0
        and team["high_recoveries"] >= max(0.5, opponent["high_recoveries"] + 0.25)
    ):
        primary = "Pressing gagnant"
    elif abs(goal_difference) <= 1:
        primary = "Match équilibré"
    else:
        primary = "Match disputé"

    candidates = []

    def add_secondary(label: str, value: float, opponent_value: float, minimum: float):
        if value >= minimum and value >= max(minimum, opponent_value * 1.25):
            strength = (value - opponent_value) / max(value, minimum)
            candidates.append((strength, label))

    add_secondary("Construction verticale", team["forward_passes"], opponent["forward_passes"], 8.0)
    add_secondary("Jeu sur les ailes", team["crosses"], opponent["crosses"], 1.0)
    add_secondary("Percussion en dribble", team["dribbles"], opponent["dribbles"], 10.0)
    add_secondary("Récupération haute", team["high_recoveries"], opponent["high_recoveries"], 0.5)
    if (
        team["defensive_losses"] >= 0.25
        and team["defensive_losses"] >= opponent["defensive_losses"] + 0.25
    ):
        strength = (
            team["defensive_losses"] - opponent["defensive_losses"]
        ) / max(team["defensive_losses"], 0.25)
        candidates.append((strength, "Relance risquée"))
    add_secondary(
        "Défense agressive",
        team["aggressive_actions"],
        opponent["aggressive_actions"],
        1.5,
    )
    if team["shots"] >= 3.5 and opponent["shots"] >= 3.5 and goals_for + goals_against >= 6:
        candidates.append((1.0, "Match ouvert"))

    secondary = [
        label for _, label in sorted(candidates, reverse=True)
        if label != primary
    ][:2]
    return [primary, *secondary]


def construire_evaluations_matchs(
    tous_les_matchs: list[str],
    club_par_match: dict[str, list[dict]],
    adv_par_match: dict[str, list[dict]],
    matchs_par_id: dict[str, dict],
    evaluations_existantes: dict,
) -> dict[str, dict]:
    evaluations = deepcopy(evaluations_existantes)
    for mid in tous_les_matchs:
        c_rows = club_par_match.get(mid, [])
        a_rows = adv_par_match.get(mid, [])
        entry = evaluations.get(mid)
        if not isinstance(entry, dict):
            entry = {"matchId": int(mid) if mid.isdigit() else mid}

        if not isinstance(entry.get("club"), dict):
            entry["club"] = {}

        if a_rows and not isinstance(entry.get("adversaire"), dict):
            entry["adversaire"] = {}

        match = matchs_par_id.get(mid)
        if match and match.get("goals") is not None and match.get("goalsAgainst") is not None:
            goals_for = _entier_fc27(match.get("goals"))
            goals_against = _entier_fc27(match.get("goalsAgainst"))
            collective_note = evaluer_note_collective_evenementielle(
                c_rows, goals_for, goals_against
            )
            opponent_collective_note = evaluer_note_collective_evenementielle(
                a_rows, goals_against, goals_for
            )
            if collective_note is not None:
                entry["club"].update(collective_note)
            if opponent_collective_note is not None:
                if not isinstance(entry.get("adversaire"), dict):
                    entry["adversaire"] = {}
                entry["adversaire"].update(opponent_collective_note)
            club_trends = classer_tendances_match(c_rows, a_rows, goals_for, goals_against)
            opponent_trends = classer_tendances_match(
                a_rows, c_rows, goals_against, goals_for
            )
        else:
            club_trends = None
            opponent_trends = None

        if match and match.get("dnf") is True and match.get("result") == "win":
            if not isinstance(entry.get("adversaire"), dict):
                entry["adversaire"] = {}
            entry["adversaire"].update({
                "note_20": 0.0,
                "detail_notes": {
                    "attaque_5": 0.0,
                    "construction_7": 0.0,
                    "progression_3": 0.0,
                    "defense_5": 0.0,
                },
            })

        if club_trends is not None:
            entry["club"]["tendances"] = club_trends
            entry["club"]["tendance_principale"] = club_trends[0]
            entry["club"]["tendances_secondaires"] = club_trends[1:]
            entry["adversaire"]["tendances"] = opponent_trends
            entry["adversaire"]["tendance_principale"] = opponent_trends[0]
            entry["adversaire"]["tendances_secondaires"] = opponent_trends[1:]

        evaluations[mid] = entry

    for entry in evaluations.values():
        if not isinstance(entry, dict):
            continue
        for side in ("club", "adversaire"):
            team_evaluation = entry.get(side)
            if isinstance(team_evaluation, dict) and "detail_notes" not in team_evaluation:
                team_evaluation.pop("note_20", None)

    return evaluations


def main():
    club_rows = load_json_list(JOUEURS_CLUB_JSON)
    adv_rows = load_json_list(JOUEURS_ADV_JSON)
    match_rows = load_json_list(MATCHS_JSON)

    club_par_match = grouper_par_match(club_rows)
    adv_par_match = grouper_par_match(adv_rows)
    matchs_par_id = {
        str(match["matchId"]): match
        for match in match_rows
        if match.get("matchId") is not None
    }

    tous_les_matchs = sorted(set(club_par_match.keys()) | set(adv_par_match.keys()))

    for mid in tous_les_matchs[-3:]:
        c_rows = club_par_match.get(mid, [])
        a_rows = adv_par_match.get(mid, [])

        c_stats = resume_controle_match(c_rows)
        c_eval = evaluer_match_equipe(c_stats)

        print(f"=== Match {mid} ===")
        print(
            f"  Club : {c_stats['goals']} buts / {c_stats['shots']} tirs "
            f"(conv {c_stats['conversion_pct']}%) | "
            f"Passes {c_stats['passes_made']}/{c_stats['pass_attempts']} ({c_stats['pass_accuracy_pct']}%) | "
            f"Tacles réussis : {c_stats['tackles_made']}"
        )
        print(
            f"  Éval : {c_eval['note_10']}/10 "
            f"[Tir {c_eval['detail_notes']['tir_4']}/4, "
            f"Passes {c_eval['detail_notes']['passes_3']}/3, "
            f"Tacles {c_eval['detail_notes']['tacles_3']}/3] "
            f"-> {c_eval['tendance']}"
        )

        if a_rows:
            a_stats = resume_controle_match(a_rows)
            a_eval = evaluer_match_equipe(a_stats)
            print(
                f"  Adv  : {a_stats['goals']} buts / {a_stats['shots']} tirs "
                f"(conv {a_stats['conversion_pct']}%) | "
                f"Passes {a_stats['passes_made']}/{a_stats['pass_attempts']} ({a_stats['pass_accuracy_pct']}%) | "
                f"Tacles réussis : {a_stats['tackles_made']} "
                f"| Note : {a_eval['note_10']}/10 ({a_eval['tendance']})"
            )

    evaluations = construire_evaluations_matchs(
        tous_les_matchs,
        club_par_match,
        adv_par_match,
        matchs_par_id,
        load_json_dict(EVALUATIONS_JSON),
    )
    EVALUATIONS_JSON.write_text(
        json.dumps(evaluations, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
