"""Competition management views and route registration."""

import csv
import io
import logging
from datetime import date, datetime

from flask import (
    Blueprint,
    flash,
    g,
    jsonify,
    make_response,
    redirect,
    render_template,
    request,
    url_for,
)
from werkzeug.wrappers import Response

from database.admin import (
    create_competition,
    create_competition_category,
    remove_competition_program,
    save_competition_program,
    set_competition_active,
    set_competition_program_score,
)
from database.reader import (
    get_active_competition_id,
    get_competition,
    list_active_target_programs,
    list_competition_categories,
    list_competition_programs,
    list_competitions,
    list_weapons,
    search_completed_programs,
)

logger = logging.getLogger(__name__)


def _as_date(value: date | str | None) -> date | None:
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


def _program_matches_category(
    program: dict, category: dict, competition_date: date
) -> bool:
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


def _competition_rankings(
    competition: dict, categories: list[dict], programs: list[dict]
) -> list[dict]:
    standings: list[dict] = []
    for category in categories:
        best_by_shooter: dict[int, dict] = {}
        for program in programs:
            if program["status"] not in {"included", "exception"}:
                continue
            matches = _program_matches_category(program, category, competition["date"])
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


def _render_competition_page(selected_id: int | None = None, search: str = "") -> str:
    competitions = list_competitions()
    selected_id = selected_id or get_active_competition_id()
    if selected_id is None and competitions:
        selected_id = competitions[0]["id"]

    competition = get_competition(selected_id) if selected_id is not None else None
    categories = list_competition_categories(competition["id"]) if competition else []
    programs = list_competition_programs(competition["id"]) if competition else []
    candidates = (
        search_completed_programs(competition["id"], search) if competition else []
    )
    for program in candidates:
        program["matching_categories"] = [
            category["name"]
            for category in categories
            if _program_matches_category(program, category, competition["date"])
        ]
    candidates.sort(
        key=lambda program: (
            bool(program["matching_categories"]),
            program["date"] or date.min,
            program["end_time"],
        ),
        reverse=True,
    )
    for program in programs:
        program["matching_categories"] = [
            category["name"]
            for category in categories
            if _program_matches_category(program, category, competition["date"])
        ]

    return render_template(
        "admin/competition.html",
        competitions=competitions,
        competition=competition,
        categories=categories,
        programs=programs,
        candidates=candidates,
        rankings=(
            _competition_rankings(competition, categories, programs)
            if competition
            else []
        ),
        weapons=list_weapons(),
        search=search,
    )


def competition_page() -> Response | str:
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        raw_date = request.form.get("competition_date", "").strip()
        try:
            competition_date = date.fromisoformat(raw_date)
        except ValueError:
            competition_date = None

        errors = []
        if not name or len(name) > 100:
            errors.append("Saisissez un nom de compétition (100 caractères maximum).")
        if competition_date is None:
            errors.append("Choisissez une date de compétition valide.")

        if errors:
            for error in errors:
                flash(error, "error")
            return _render_competition_page()

        competition_id = create_competition(name, competition_date)
        if competition_id is None:
            flash(
                "Impossible d’enregistrer la compétition. Consultez les journaux.",
                "error",
            )
            return _render_competition_page()

        logger.info(
            "Competition created (id=%d, name=%r, user=%s)",
            competition_id,
            name,
            g.user.username,
        )
        flash(f"Competition “{name}” created.", "success")
        return redirect(
            url_for(".competition_page", competition_id=competition_id), code=303
        )

    selected_id = request.args.get("competition_id", type=int)
    return _render_competition_page(selected_id, request.args.get("q", ""))


def add_competition_category(competition_id: int) -> Response:
    competition = get_competition(competition_id)
    if competition is None:
        flash("Cette compétition n’existe pas.", "error")
        return redirect(url_for(".competition_page"), code=303)

    name = request.form.get("name", "").strip()
    raw_min_age = request.form.get("min_age", "").strip()
    raw_max_age = request.form.get("max_age", "").strip()
    raw_weapon = request.form.get("weapon_id", "").strip()
    errors: list[str] = []

    def parse_age(value: str, label: str) -> int | None:
        if not value:
            return None
        if not value.isascii() or not value.isdigit() or int(value) > 120:
            errors.append(f"{label} doit être un nombre entier entre 0 et 120.")
            return None
        return int(value)

    min_age = parse_age(raw_min_age, "Minimum age")
    max_age = parse_age(raw_max_age, "Maximum age")
    weapon_id = None
    if raw_weapon:
        if raw_weapon.isascii() and raw_weapon.isdigit():
            allowed_weapon_ids = {weapon["id"] for weapon in list_weapons()}
            if int(raw_weapon) in allowed_weapon_ids:
                weapon_id = int(raw_weapon)
            else:
                errors.append("Sélectionnez une arme de la liste.")
        else:
            errors.append("Sélectionnez une arme valide.")

    if not name or len(name) > 100:
        errors.append("Saisissez un nom de sous-catégorie (100 caractères maximum).")
    if min_age is not None and max_age is not None and min_age > max_age:
        errors.append("L’âge minimum ne peut pas dépasser l’âge maximum.")

    if errors:
        for error in errors:
            flash(error, "error")
    elif (
        create_competition_category(competition_id, name, min_age, max_age, weapon_id)
        is None
    ):
        flash(
            "Impossible d’enregistrer la sous-catégorie. Consultez les journaux.",
            "error",
        )
    else:
        flash(f"Sous-catégorie « {name} » créée.", "success")
    return redirect(
        url_for(".competition_page", competition_id=competition_id), code=303
    )


def toggle_competition(competition_id: int) -> Response:
    competition = get_competition(competition_id)
    if competition is None:
        flash("Cette compétition n’existe pas.", "error")
        return redirect(url_for(".competition_page"), code=303)

    raw_active = request.form.get("active")
    if raw_active not in {"0", "1"}:
        flash("Mode compétition invalide.", "error")
    elif set_competition_active(competition_id, raw_active == "1"):
        state = "activé" if raw_active == "1" else "désactivé"
        flash(f"Mode compétition {state} pour « {competition['name']} ».", "success")
        logger.info(
            "Competition mode changed (id=%d, active=%s, user=%s)",
            competition_id,
            raw_active == "1",
            g.user.username,
        )
    else:
        flash("Impossible de modifier le mode compétition.", "error")
    return redirect(
        url_for(".competition_page", competition_id=competition_id), code=303
    )


def competition_live(
    competition_id: int,
) -> Response | tuple[Response, int]:
    competition = get_competition(competition_id)
    if competition is None:
        return jsonify({"message": "Compétition introuvable"}), 404
    programs = list_active_target_programs() if competition["is_active"] else []
    pending_count = sum(
        program["status"] == "pending"
        for program in list_competition_programs(competition_id)
    )
    return jsonify(
        {
            "active": competition["is_active"],
            "programs": programs,
            "pending_count": pending_count,
        }
    )


def add_competition_program(competition_id: int) -> Response:
    competition = get_competition(competition_id)
    if competition is None:
        flash("Cette compétition n’existe pas.", "error")
        return redirect(url_for(".competition_page"), code=303)

    raw_program_id = request.form.get("programm_id", "").strip()
    if not raw_program_id.isascii() or not raw_program_id.isdigit():
        flash("Sélectionnez un programme valide.", "error")
        return redirect(
            url_for(".competition_page", competition_id=competition_id), code=303
        )

    programm_id = int(raw_program_id)
    categories = list_competition_categories(competition_id)
    programs = list_competition_programs(competition_id)
    existing = next((p for p in programs if p["id"] == programm_id), None)
    if existing is not None and existing["status"] != "pending":
        flash("Ce programme est déjà enregistré dans la compétition.", "error")
        return redirect(
            url_for(".competition_page", competition_id=competition_id), code=303
        )

    if existing is None:
        candidates = search_completed_programs(competition_id, str(programm_id))
        program = next((p for p in candidates if p["id"] == programm_id), None)
        if program is None:
            flash(
                "Ce programme terminé n’est plus disponible ou a déjà été ajouté.",
                "error",
            )
            return redirect(
                url_for(".competition_page", competition_id=competition_id), code=303
            )
    else:
        program = existing

    raw_category = request.form.get("override_category_id", "").strip()
    override_category_id = None
    if raw_category:
        if not raw_category.isascii() or not raw_category.isdigit():
            flash("Sélectionnez une sous-catégorie valide.", "error")
            return redirect(
                url_for(".competition_page", competition_id=competition_id), code=303
            )
        override_category_id = int(raw_category)
        if override_category_id not in {category["id"] for category in categories}:
            flash("Sélectionnez une sous-catégorie de cette compétition.", "error")
            return redirect(
                url_for(".competition_page", competition_id=competition_id), code=303
            )

    matches = [
        category
        for category in categories
        if _program_matches_category(program, category, competition["date"])
    ]
    status = "included" if matches and override_category_id is None else "exception"
    if not save_competition_program(
        competition_id, programm_id, status, override_category_id
    ):
        flash("Impossible d’ajouter le programme. Consultez les journaux.", "error")
    elif status == "exception":
        flash(
            "Programme ajouté comme exception. Affectez une sous-catégorie pour le classer.",
            "warning",
        )
    else:
        flash("Programme ajouté à la compétition.", "success")

    return redirect(
        url_for(".competition_page", competition_id=competition_id), code=303
    )


def remove_competition_program_route(competition_id: int, programm_id: int) -> Response:
    if not remove_competition_program(competition_id, programm_id):
        flash("Impossible de retirer le programme. Consultez les journaux.", "error")
    else:
        flash("Programme retiré de la compétition.", "success")
    return redirect(
        url_for(".competition_page", competition_id=competition_id), code=303
    )


def correct_competition_program_score(
    competition_id: int, programm_id: int
) -> Response:
    raw_score = request.form.get("score_override", "").strip()
    score = None
    if raw_score:
        if not raw_score.isascii() or not raw_score.isdigit() or int(raw_score) > 65535:
            flash("Le score doit être un nombre entier entre 0 et 65535.", "error")
            return redirect(
                url_for(".competition_page", competition_id=competition_id),
                code=303,
            )
        score = int(raw_score)

    if set_competition_program_score(competition_id, programm_id, score):
        flash("Score de compétition mis à jour.", "success")
    else:
        flash(
            "Le score ne peut pas être modifié ou le programme n’existe pas.", "error"
        )
    return redirect(
        url_for(".competition_page", competition_id=competition_id), code=303
    )


def export_competition_csv(competition_id: int) -> Response:
    competition = get_competition(competition_id)
    if competition is None:
        flash("Cette compétition n’existe pas.", "error")
        return redirect(url_for(".competition_page"), code=303)

    categories = list_competition_categories(competition_id)
    programs = list_competition_programs(competition_id)
    rankings = _competition_rankings(competition, categories, programs)
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(
        [
            "Competition",
            "Date",
            "Category",
            "Place",
            "Shooter number",
            "Shooter",
            "Score",
        ]
    )

    def safe_cell(value: object) -> object:
        if isinstance(value, str) and value.startswith(
            ("=", "+", "-", "@", "\t", "\r")
        ):
            return "'" + value
        return value

    for ranking in rankings:
        for entry in ranking["entries"]:
            writer.writerow(
                [
                    safe_cell(competition["name"]),
                    competition["date"],
                    safe_cell(ranking["category"]["name"]),
                    entry["place"],
                    entry["shooter_number"],
                    safe_cell(entry["shooter_name"] or ""),
                    entry["result_score"],
                ]
            )

    response = make_response("\ufeff" + output.getvalue())
    response.headers["Content-Type"] = "text/csv; charset=utf-8"
    response.headers["Content-Disposition"] = (
        f'attachment; filename="competition-{competition_id}.csv"'
    )
    return response


def print_competition(competition_id: int) -> Response | str:
    competition = get_competition(competition_id)
    if competition is None:
        flash("Cette compétition n’existe pas.", "error")
        return redirect(url_for(".competition_page"), code=303)
    categories = list_competition_categories(competition_id)
    programs = list_competition_programs(competition_id)
    return render_template(
        "admin/competition_print.html",
        competition=competition,
        rankings=_competition_rankings(competition, categories, programs),
    )


def register_competition_routes(routes: Blueprint) -> None:
    routes.add_url_rule(
        "/competition", view_func=competition_page, methods=["GET", "POST"]
    )
    routes.add_url_rule(
        "/competition/<int:competition_id>/categories",
        view_func=add_competition_category,
        methods=["POST"],
    )
    routes.add_url_rule(
        "/competition/<int:competition_id>/active",
        view_func=toggle_competition,
        methods=["POST"],
    )
    routes.add_url_rule(
        "/competition/<int:competition_id>/live", view_func=competition_live
    )
    routes.add_url_rule(
        "/competition/<int:competition_id>/programs/add",
        view_func=add_competition_program,
        methods=["POST"],
    )
    routes.add_url_rule(
        "/competition/<int:competition_id>/programs/<int:programm_id>/remove",
        view_func=remove_competition_program_route,
        methods=["POST"],
    )
    routes.add_url_rule(
        "/competition/<int:competition_id>/programs/<int:programm_id>/score",
        view_func=correct_competition_program_score,
        methods=["POST"],
    )
    routes.add_url_rule(
        "/competition/<int:competition_id>/export.csv",
        view_func=export_competition_csv,
    )
    routes.add_url_rule(
        "/competition/<int:competition_id>/print", view_func=print_competition
    )
