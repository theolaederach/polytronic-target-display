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

    if category.get("category_type", "individual") == "group":
        return True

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


def competition_program_status(
    program: dict,
    categories: list[dict],
    competition_date: date,
    override_category_id: int | None = None,
) -> str:
    """Return whether a program fits its selected or automatically matched category."""
    if override_category_id is not None:
        selected_category = next(
            (
                category
                for category in categories
                if category["id"] == override_category_id
            ),
            None,
        )
        matches = (
            selected_category is not None
            and program_matches_category(
                program, selected_category, competition_date
            )
        )
    else:
        matches = any(
            program_matches_category(program, category, competition_date)
            for category in categories
        )
    return "included" if matches else "exception"


def duplicate_group_category_names(
    program: dict,
    group_id: int | None,
    categories: list[dict],
    programs: list[dict],
    competition_date: date,
    exclude_program_id: int | None = None,
) -> list[str]:
    """Find group categories where this shooter already has a program in the group."""
    shooter_id = program["shooter_id"]
    if group_id is None or shooter_id is None:
        return []

    new_category_ids = {
        category["id"]
        for category in categories
        if category.get("category_type") == "group"
        and (
            program_matches_category(program, category, competition_date)
            or program.get("override_category_id") == category["id"]
        )
    }
    duplicates: set[int] = set()
    for existing in programs:
        if (
            existing["id"] == exclude_program_id
            or existing.get("status") not in {"included", "exception"}
            or existing.get("group_id") != group_id
            or existing.get("shooter_id") != shooter_id
        ):
            continue
        for category in categories:
            if category["id"] not in new_category_ids:
                continue
            if category.get("category_type") != "group":
                continue
            if (
                program_matches_category(existing, category, competition_date)
                or existing.get("override_category_id") == category["id"]
            ):
                duplicates.add(category["id"])

    return [
        category["name"]
        for category in categories
        if category["id"] in duplicates
    ]


def _result_score_base100(program: dict) -> int | None:
    """Return the 100-base equivalent for a ranking program."""
    score_override = program.get("score_override")
    if score_override is not None:
        return int(score_override) * 10

    score_base100 = program.get("score_base100")
    if score_base100 is not None:
        return int(score_base100)

    score_base10 = program.get("score_base10")
    return int(score_base10) * 10 if score_base10 is not None else None


def competition_rankings(
    competition: dict, categories: list[dict], programs: list[dict]
) -> list[dict]:
    """Return the official standings, preserving the existing best-score rules."""
    standings: list[dict] = []
    for category in categories:
        if category.get("category_type", "individual") == "group":
            best_by_group: dict[int, dict] = {}
            for program in programs:
                if program["status"] not in {"included", "exception"}:
                    continue
                matches = program_matches_category(
                    program, category, competition["date"]
                )
                manually_assigned = (
                    program["override_category_id"] == category["id"]
                )
                group_id = program.get("group_id")
                shooter_id = program["shooter_id"]
                result_score = (
                    program["score_override"]
                    if program["score_override"] is not None
                    else program["score_base10"]
                )
                if (
                    (not matches and not manually_assigned)
                    or group_id is None
                    or shooter_id is None
                    or result_score is None
                ):
                    continue

                group = best_by_group.setdefault(
                    group_id,
                    {
                        "group_id": group_id,
                        "group_name": program.get("group_name") or "",
                        "best_by_shooter": {},
                    },
                )
                current = group["best_by_shooter"].get(shooter_id)
                if current is None or result_score > current["result_score"]:
                    group["best_by_shooter"][shooter_id] = {
                        **program,
                        "result_score": result_score,
                    }

            ranked = [
                {
                    "group_id": group["group_id"],
                    "group_name": group["group_name"],
                    "member_count": len(group["best_by_shooter"]),
                    "members": list(group["best_by_shooter"].values()),
                    "result_score": sum(
                        member["result_score"]
                        for member in group["best_by_shooter"].values()
                    ),
                    "result_score_base100": sum(
                        _result_score_base100(member)
                        for member in group["best_by_shooter"].values()
                        if _result_score_base100(member) is not None
                    ),
                }
                for group in best_by_group.values()
            ]
        else:
            best_by_shooter: dict[int, dict] = {}
            for program in programs:
                if program["status"] not in {"included", "exception"}:
                    continue
                matches = program_matches_category(
                    program, category, competition["date"]
                )
                manually_assigned = (
                    program["override_category_id"] == category["id"]
                )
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

        if category.get("category_type", "individual") == "group":
            ranked.sort(key=lambda row: row["result_score"], reverse=True)
        entries = []
        previous_score = None
        place = 0
        for index, program in enumerate(ranked, start=1):
            if program["result_score"] != previous_score:
                place = index
                previous_score = program["result_score"]
            if category.get("category_type", "individual") != "group":
                program = {
                    **program,
                    "result_score_base100": _result_score_base100(program),
                }
            entries.append({**program, "place": place})
        standings.append({"category": category, "entries": entries})
    return standings
