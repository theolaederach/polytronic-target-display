"""Shared competition category matching and official ranking calculations."""

from datetime import date, datetime


def _as_date(value: date | str | None) -> date | None:
    """Convert supported database date values into a date."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError:
            return None
    return None


def _age_on(birthdate: date | str | None, reference_date: date) -> int | None:
    """Return a shooter's age on a given date when their birthdate is known."""
    parsed_birthdate = _as_date(birthdate)
    if parsed_birthdate is None or parsed_birthdate > reference_date:
        return None
    return (
        reference_date.year
        - parsed_birthdate.year
        - (
            (reference_date.month, reference_date.day)
            < (parsed_birthdate.month, parsed_birthdate.day)
        )
    )


def program_matches_category(
    program: dict, category: dict, competition_date: date
) -> bool:
    """Check whether a program meets a category's age and weapon criteria."""
    weapon_id = category["weapon_id"]
    if weapon_id is not None and program["weapon_id"] != weapon_id:
        return False

    min_age = category["min_age"]
    max_age = category["max_age"]
    if min_age is None and max_age is None:
        return True

    age = _age_on(program["birthdate"], competition_date)
    return (
        age is not None
        and (min_age is None or age >= min_age)
        and (max_age is None or age <= max_age)
    )


def competition_rankings(
    competition: dict, categories: list[dict], programs: list[dict]
) -> list[dict]:
    """Return the official standings, preserving the existing best-score rules."""
    standings: list[dict] = []
    for category in categories:
        best_by_shooter: dict[int, dict] = {}
        for program in programs:
            if program["status"] not in {"included", "exception"}:
                continue
            matches = program_matches_category(
                program, category, competition["date"]
            )
            manually_assigned = program["override_category_id"] == category["id"]
            if not matches and not manually_assigned:
                continue
            shooter_id = program["shooter_id"]
            result_score = (
                program["score_override"]
                if program["score_override"] is not None
                else program["score_base10"]
            )
            if shooter_id is None or result_score is None:
                continue
            current = best_by_shooter.get(shooter_id)
            if current is None or result_score > current["result_score"]:
                best_by_shooter[shooter_id] = {
                    **program,
                    "result_score": result_score,
                }

        ranked = sorted(
            best_by_shooter.values(),
            key=lambda row: row["result_score"],
            reverse=True,
        )
        entries = []
        previous_score = None
        place = 0
        for index, program in enumerate(ranked, start=1):
            if program["result_score"] != previous_score:
                place = index
                previous_score = program["result_score"]
            entries.append({**program, "place": place})
        standings.append({"category": category, "entries": entries})
    return standings
