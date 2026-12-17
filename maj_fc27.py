import argparse
import csv
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import time
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo
from pathlib import Path
from fc_clubs_api import FC27API, FC27APIError

CLUB_NAME = "Azertyteam"
CLUB_ID = 73986
PLATFORM = "common-gen5"
TIMEZONE = "Europe/Paris"

CURRENT_SEASON = 2
MATCH_TYPES = ["leagueMatch", "playoffMatch"]

# Bornes de dates (YYYY-MM-DD) renseignées manuellement si besoin.
# Si une saison a des dates définies, elles permettent d'affecter la saison correspondante ;
# sinon on applique CURRENT_SEASON par défaut.
SEASONS_DATES = {
    1: {"start": None, "end": None},
    2: {"start": "2026-10-22", "end": "2026-12-03"},
}

MATCHS_JSON = Path("matchs_fc27.json")
JOUEURS_JSON = Path("joueurs_matchs_fc27.json")
ADVERSAIRES_JOUEURS_JSON = Path("adversaires_joueurs_fc27.json")
CLUB_PROFILES_JSON = Path("profils_clubs_fc27.json")
BENCHMARK_MATCHS_JSON = Path("matchs_clubs_1000.json")
BENCHMARK_SKILL_RATINGS_JSON = Path("skill_ratings_1000.json")

MATCHS_CSV = Path("matchs_fc27.csv")
JOUEURS_CSV = Path("joueurs_matchs_fc27.csv")
ADVERSAIRES_JOUEURS_CSV = Path("adversaires_joueurs_fc27.csv")


def serialize_value(val):
    if isinstance(val, (datetime, date)):
        return val.isoformat()
    if isinstance(val, (dict, list)):
        return json.dumps(val, ensure_ascii=False, default=serialize_value)
    return str(val)


def load_json_list(path: Path) -> list:
    if not path.exists():
        return []
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, list) else []


def load_json_dict(path: Path) -> dict:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, dict) else {}


def match_key(match: dict) -> str:
    for k in ("matchId", "match_id", "id", "matchid"):
        if k in match and match[k] not in (None, ""):
            return str(match[k])
    raw = json.dumps(match, sort_keys=True, ensure_ascii=False, default=serialize_value)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def player_row_key(row: dict) -> str:
    identity_fields = ("matchId", "clubId", "playerId")
    if all(row.get(field) not in (None, "") for field in identity_fields):
        return json.dumps([str(row[field]) for field in identity_fields])
    raw = json.dumps(row, sort_keys=True, ensure_ascii=False, default=serialize_value)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def upsert_player_row(rows: list, row_indexes: dict, row: dict) -> str:
    key = player_row_key(row)
    existing_index = row_indexes.get(key)
    if existing_index is None:
        row_indexes[key] = len(rows)
        rows.append(row)
        return "added"

    existing_row = rows[existing_index]
    changed = any(existing_row.get(field) != value for field, value in row.items())
    existing_row.update(row)
    return "updated" if changed else "unchanged"


def merge_player_rows(rows: list) -> tuple[list, dict]:
    merged_rows = []
    row_indexes = {}
    for row in rows:
        upsert_player_row(merged_rows, row_indexes, row)
    return merged_rows, row_indexes


def parse_match_date(match: dict) -> date | None:
    ts = match.get("timestamp")
    if ts in (None, ""):
        return None
    tz = ZoneInfo(TIMEZONE)
    if isinstance(ts, (int, float)):
        # Gère les timestamps en secondes ou millisecondes
        sec = ts / 1000 if ts > 1e11 else ts
        return datetime.fromtimestamp(sec, tz=timezone.utc).astimezone(tz).date()
    if isinstance(ts, str):
        try:
            dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(tz).date()
        except ValueError:
            try:
                return date.fromisoformat(ts[:10])
            except ValueError:
                return None
    return None


def resolve_season(match: dict) -> int:
    match_date = parse_match_date(match)
    if match_date is not None:
        for season_num, bounds in SEASONS_DATES.items():
            start_str = bounds.get("start")
            end_str = bounds.get("end")
            if start_str and end_str:
                start_d = date.fromisoformat(start_str)
                end_d = date.fromisoformat(end_str)
                if start_d <= match_date <= end_d:
                    return int(season_num)
    return CURRENT_SEASON


def _parse_season_counter(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, float):
        return int(value) if value.is_integer() and value >= 0 else None
    if isinstance(value, str) and value.strip().isdecimal():
        return int(value.strip())
    return None


def estimate_current_division(promotions: object, relegations: object) -> int | None:
    promotions = _parse_season_counter(promotions)
    relegations = _parse_season_counter(relegations)
    if promotions is None or relegations is None:
        return None
    return max(0, min(5, 5 - promotions + relegations))


def save_csv(rows: list, filename: Path):
    if not rows or not isinstance(rows[0], dict):
        return
    fieldnames = sorted({k for row in rows for k in row.keys()})
    cleaned_rows = [
        {k: serialize_value(v) if v is not None else "" for k, v in row.items()}
        for row in rows
    ]
    with open(filename, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(cleaned_rows)


def refresh_club_profiles(
    api: FC27API,
    recent_matches: list[dict],
    profiles: dict,
    tracked_club_id: int,
    tracked_club_name: str,
) -> dict:
    opponents = {}
    for match in recent_matches:
        opponent_id = match.get("opponentId")
        opponent_name = str(match.get("opponentName") or "").strip()
        if opponent_id not in (None, "") and opponent_name:
            opponents[str(opponent_id)] = opponent_name
    opponents[str(tracked_club_id)] = tracked_club_name

    opponent_items = list(opponents.items())
    for index, (opponent_id, opponent_name) in enumerate(opponent_items):
        profile = profiles.get(opponent_id)
        if not isinstance(profile, dict):
            profile = {"clubId": opponent_id}
            profiles[opponent_id] = profile

        try:
            stats = api.get_club_overall_stats(opponent_id)
        except FC27APIError as exc:
            print(
                f"AVERTISSEMENT : skill rating indisponible pour "
                f"{opponent_name} ({opponent_id}) : {exc}"
            )
        else:
            if stats and stats[0].get("skillRating") is not None:
                profile["skillRating"] = stats[0]["skillRating"]
                profile["skillRatingUpdatedAt"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            else:
                print(f"AVERTISSEMENT : aucun skill rating renvoyé pour {opponent_name} ({opponent_id}).")

        try:
            leaderboard = api.search_club_by_name(
                opponent_name,
                scope="current_season",
                max_result_count=50,
            )
        except FC27APIError as exc:
            print(
                f"AVERTISSEMENT : division actuelle indisponible pour "
                f"{opponent_name} ({opponent_id}) : {exc}"
            )
        else:
            matching_clubs = [
                club for club in leaderboard
                if str(club.get("clubId")) == opponent_id
            ]
            raw_division = matching_clubs[0].get("currentDivision") if matching_clubs else None
            if raw_division is not None:
                try:
                    current_division = int(raw_division)
                except (TypeError, ValueError):
                    current_division = None
                profile["divisionUpdatedAt"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                if current_division is not None and 1 <= current_division <= 5:
                    profile["currentDivision"] = current_division
                    profile.pop("currentDivisionRaw", None)
                else:
                    profile.pop("currentDivision", None)
                    profile["currentDivisionRaw"] = raw_division
            if matching_clubs:
                club_data = matching_clubs[0]
                promotions = club_data.get("promotions")
                relegations = club_data.get("relegations")
                estimated_division = estimate_current_division(promotions, relegations)
                if estimated_division is not None:
                    profile["seasonPromotions"] = _parse_season_counter(promotions)
                    profile["seasonRelegations"] = _parse_season_counter(relegations)
                    profile["estimatedDivision"] = estimated_division
                    profile["divisionUpdatedAt"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                else:
                    profile.pop("seasonPromotions", None)
                    profile.pop("seasonRelegations", None)
                    profile.pop("estimatedDivision", None)
                    print(
                        f"AVERTISSEMENT : promotions ou relégations indisponibles "
                        f"pour {opponent_name} ({opponent_id}) ; division non estimée."
                    )
            else:
                print(f"AVERTISSEMENT : aucun classement exact pour {opponent_name} ({opponent_id}).")

        profile["clubName"] = opponent_name
        if index < len(opponent_items) - 1:
            time.sleep(1)

    return profiles


def refresh_benchmark_skill_ratings(api: FC27API) -> dict:
    benchmark_matches = load_json_list(BENCHMARK_MATCHS_JSON)
    club_ids = {}
    for match in benchmark_matches:
        clubs = match.get("clubs") if isinstance(match, dict) else None
        if not isinstance(clubs, dict):
            continue
        for club_id, club in clubs.items():
            details = club.get("details") if isinstance(club, dict) else None
            club_name = details.get("name") if isinstance(details, dict) else None
            club_ids[str(club_id)] = str(club_name or club_id)

    ratings = {}

    def fetch_rating(club_id: str, club_name: str):
        try:
            stats = api.get_club_overall_stats(club_id)
        except FC27APIError as exc:
            return club_id, club_name, None, str(exc)

        if stats:
            skill_rating = stats[0].get("skillRating")
            if skill_rating is not None:
                return club_id, club_name, int(skill_rating), None
        return club_id, club_name, None, "aucun skill rating renvoyé"

    club_items = list(club_ids.items())
    completed = 0
    with ThreadPoolExecutor(max_workers=5) as executor:
        futures = {
            executor.submit(fetch_rating, club_id, club_name): (club_id, club_name)
            for club_id, club_name in club_items
        }
        for future in as_completed(futures):
            club_id, club_name, skill_rating, error = future.result()
            completed += 1
            if skill_rating is not None:
                ratings[club_id] = {
                    "clubId": club_id,
                    "clubName": club_name,
                    "skillRating": skill_rating,
                    "skillRatingUpdatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                }
            if error:
                print(f"[{completed}/{len(club_items)}] AVERTISSEMENT : {club_name} ({club_id}) : {error}")

    with BENCHMARK_SKILL_RATINGS_JSON.open("w", encoding="utf-8") as f:
        json.dump(ratings, f, indent=2, ensure_ascii=False)
    return ratings


def main():
    api = FC27API(platform=PLATFORM, timezone=TIMEZONE)
    club_id = CLUB_ID
    print(f"Club ciblé : {CLUB_NAME} (ID {club_id})")

    existing_matches = load_json_list(MATCHS_JSON)
    seen_matches = {match_key(m) for m in existing_matches}
    added_matches = 0

    existing_players, player_indexes = merge_player_rows(load_json_list(JOUEURS_JSON))
    added_players = 0
    updated_players = 0

    existing_opp_players, opp_player_indexes = merge_player_rows(
        load_json_list(ADVERSAIRES_JOUEURS_JSON)
    )
    club_profiles = load_json_dict(CLUB_PROFILES_JSON)
    added_opp_players = 0
    updated_opp_players = 0

    club_id_str = str(club_id)
    match_season_map = {}
    recent_matches = []

    for match_type in MATCH_TYPES:
        raw_matches = api.get_club_matches(club_id, match_type=match_type, count=10) or []
        recent_matches.extend(raw_matches)
        print(f"[{match_type}] Matchs reçus de l'API : {len(raw_matches)}")

        for m in raw_matches:
            resolved_type = m.get("matchType") or match_type
            resolved_season = resolve_season(m)
            m["matchType"] = resolved_type
            m["season"] = resolved_season
            match_season_map[match_key(m)] = (resolved_type, resolved_season)

            mk = match_key(m)
            if mk not in seen_matches:
                existing_matches.append(m)
                seen_matches.add(mk)
                added_matches += 1

        raw_players = api.get_match_players(
            club_id,
            match_type=match_type,
            count=10,
            both_teams=True,
            include_events=True,
        ) or []
        print(f"[{match_type}] Lignes joueurs reçues (both_teams=True) : {len(raw_players)}")
        clubs_vus = {str(p.get("clubId")) for p in raw_players}
        print(f"[{match_type}] ClubIds présents : {clubs_vus}")

        for p in raw_players:
            p_key_match = match_key(p)
            m_type, m_season = match_season_map.get(p_key_match, (match_type, CURRENT_SEASON))
            p["matchType"] = p.get("matchType") or m_type
            p["season"] = m_season

            if str(p.get("clubId")) == club_id_str:
                result = upsert_player_row(existing_players, player_indexes, p)
                if result == "added":
                    added_players += 1
                elif result == "updated":
                    updated_players += 1
            else:
                result = upsert_player_row(existing_opp_players, opp_player_indexes, p)
                if result == "added":
                    added_opp_players += 1
                elif result == "updated":
                    updated_opp_players += 1

    club_profiles = refresh_club_profiles(
        api,
        recent_matches,
        club_profiles,
        club_id,
        CLUB_NAME,
    )

    with open(MATCHS_JSON, "w", encoding="utf-8") as f:
        json.dump(existing_matches, f, indent=2, ensure_ascii=False, default=serialize_value)

    with open(JOUEURS_JSON, "w", encoding="utf-8") as f:
        json.dump(existing_players, f, indent=2, ensure_ascii=False, default=serialize_value)

    with open(ADVERSAIRES_JOUEURS_JSON, "w", encoding="utf-8") as f:
        json.dump(existing_opp_players, f, indent=2, ensure_ascii=False, default=serialize_value)
    with open(CLUB_PROFILES_JSON, "w", encoding="utf-8") as f:
        json.dump(club_profiles, f, indent=2, ensure_ascii=False, default=serialize_value)

    save_csv(existing_matches, MATCHS_CSV)
    save_csv(existing_players, JOUEURS_CSV)
    save_csv(existing_opp_players, ADVERSAIRES_JOUEURS_CSV)

    print(f"Nouveaux matchs ajoutés : {added_matches} (total : {len(existing_matches)})")
    print(
        f"Lignes joueurs club ajoutées/mises à jour : {added_players}/{updated_players} "
        f"(total : {len(existing_players)})"
    )
    print(
        f"Lignes joueurs adverses ajoutées/mises à jour : "
        f"{added_opp_players}/{updated_opp_players} (total : {len(existing_opp_players)})"
    )
    print(f"Clubs avec profil : {len(club_profiles)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Mettre a jour les statistiques FC 27")
    parser.add_argument("--benchmark", action="store_true", help="Récupérer les skill ratings des clubs du fichier 1000 matchs")
    args = parser.parse_args()

    if args.benchmark:
        benchmark_api = FC27API(platform=PLATFORM, timezone=TIMEZONE)
        benchmark_ratings = refresh_benchmark_skill_ratings(benchmark_api)
        print(f"Skill ratings benchmark enregistrés : {len(benchmark_ratings)}")
    else:
        main()