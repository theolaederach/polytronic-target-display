# Title : server/routes/admin
# Author : Théo
# Description : Admin pages : login, logout and protection of the admin routes.

import csv
import io
import logging
import math
from datetime import date, datetime
from typing import NamedTuple

from flask import (
    Blueprint,
    flash,
    g,
    jsonify,
    make_response,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.datastructures import MultiDict
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.wrappers import Response

from database.admin import (
    create_competition,
    create_competition_category,
    create_group,
    create_society,
    delete_group,
    delete_society,
    remove_competition_program,
    save_competition_program,
    set_competition_active,
    set_competition_program_score,
    update_group,
    update_shooter,
    update_society,
)
from database.reader import (
    Society,
    count_group_programms,
    get_group,
    get_shooter,
    get_active_competition_id,
    get_competition,
    get_society,
    get_user_by_id,
    get_user_by_username,
    group_exists,
    list_active_target_programs,
    list_competition_categories,
    list_competition_programs,
    list_competitions,
    list_groups,
    list_societies,
    list_societies_detail,
    list_weapons,
    search_completed_programs,
    search_shooters,
    shooter_number_exists,
    society_exists,
)
from server.extensions import limiter

logger = logging.getLogger(__name__)

# Limits of the group form (the shooter number is an INT in the database)
MAX_GROUP_NAME_LENGTH: int = 100
MAX_SHOOTERS_PER_GROUP: int = 4
MAX_SHOOTER_NUMBER: int = 2_147_483_647

# Limit of the society form (name and location are varchar(100))
MAX_SOCIETY_FIELD_LENGTH: int = 100

# Limits of the shooters page (the name is a varchar(100))
SHOOTERS_PER_PAGE: int = 20
MAX_SHOOTER_NAME_LENGTH: int = 100
MAX_SEARCH_LENGTH: int = 100
MAX_PAGE: int = 1_000_000
MIN_BIRTHDATE: date = date(1900, 1, 1)

routes = Blueprint("admin", __name__, template_folder="templates")

# Hash checked when the username does not exist, so the response time is the
# same whether the user exists or not (prevents user enumeration by timing)
_DUMMY_HASH: str = generate_password_hash("not-a-real-password")


@routes.before_request
def require_login() -> Response | None:
    """
    Protect every route of the admin blueprint except the login page.

    Args :
        None

    Return :
        A redirect to the login page if nobody is logged in, else None
        (the request goes on and the user is available in ``g.user``).
    """
    # the login page must stay public
    if request.endpoint == f"{request.blueprint}.login":
        return None

    user_id: int | None = session.get("user_id")
    user = get_user_by_id(user_id) if user_id is not None else None

    if user is None:
        # not logged in, or the account was deleted : drop the session
        session.clear()
        return redirect(url_for(".login"))

    # make the user available in the routes and the templates
    g.user = user
    return None


@routes.route("/")
def main_page():
    # fetch latest shooters, groups, societies
    shooters_all, _ = search_shooters("", 1, SHOOTERS_PER_PAGE)
    shooters = shooters_all[:10]
    # get all groups and pick last few
    groups = list_groups()[:10]
    groups = groups[-SHOOTERS_PER_PAGE:] if len(groups) > SHOOTERS_PER_PAGE else groups
    societies = list_societies_detail()[:10]
    societies = (
        societies[-SHOOTERS_PER_PAGE:]
        if len(societies) > SHOOTERS_PER_PAGE
        else societies
    )
    return render_template(
        "admin/accueil.html", shooters=shooters, groups=groups, societies=societies
    )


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
    return reference_date.year - parsed_birthdate.year - (
        (reference_date.month, reference_date.day)
        < (parsed_birthdate.month, parsed_birthdate.day)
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
    return age is not None and (min_age is None or age >= min_age) and (
        max_age is None or age <= max_age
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
            matches = _program_matches_category(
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


def _render_competition_page(
    selected_id: int | None = None, search: str = ""
) -> str:
    competitions = list_competitions()
    selected_id = selected_id or get_active_competition_id()
    if selected_id is None and competitions:
        selected_id = competitions[0]["id"]

    competition = get_competition(selected_id) if selected_id is not None else None
    categories = (
        list_competition_categories(competition["id"]) if competition else []
    )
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


@routes.route("/competition", methods=["GET", "POST"])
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
            flash("Impossible d’enregistrer la compétition. Consultez les journaux.", "error")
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


@routes.route(
    "/competition/<int:competition_id>/categories", methods=["POST"]
)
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
    elif create_competition_category(
        competition_id, name, min_age, max_age, weapon_id
    ) is None:
        flash("Impossible d’enregistrer la sous-catégorie. Consultez les journaux.", "error")
    else:
        flash(f"Sous-catégorie « {name} » créée.", "success")
    return redirect(
        url_for(".competition_page", competition_id=competition_id), code=303
    )


@routes.route(
    "/competition/<int:competition_id>/active", methods=["POST"]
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


@routes.route("/competition/<int:competition_id>/live")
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


@routes.route(
    "/competition/<int:competition_id>/programs/add", methods=["POST"]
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
            flash("Ce programme terminé n’est plus disponible ou a déjà été ajouté.", "error")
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


@routes.route(
    "/competition/<int:competition_id>/programs/<int:programm_id>/remove",
    methods=["POST"],
)
def remove_competition_program_route(
    competition_id: int, programm_id: int
) -> Response:
    if not remove_competition_program(competition_id, programm_id):
        flash("Impossible de retirer le programme. Consultez les journaux.", "error")
    else:
        flash("Programme retiré de la compétition.", "success")
    return redirect(
        url_for(".competition_page", competition_id=competition_id), code=303
    )


@routes.route(
    "/competition/<int:competition_id>/programs/<int:programm_id>/score",
    methods=["POST"],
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
        flash("Le score ne peut pas être modifié ou le programme n’existe pas.", "error")
    return redirect(
        url_for(".competition_page", competition_id=competition_id), code=303
    )


@routes.route("/competition/<int:competition_id>/export.csv")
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
        ["Competition", "Date", "Category", "Place", "Shooter number", "Shooter", "Score"]
    )

    def safe_cell(value: object) -> object:
        if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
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


@routes.route("/competition/<int:competition_id>/print")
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


class GroupForm(NamedTuple):
    """The checked content of the group form."""

    name: str
    society_id: int | None
    shooter_numbers: list[int]
    errors: list[str]


def parse_group_form(form: MultiDict, society_ids: set[int]) -> GroupForm:
    """
    Read and check the fields of the group form.

    Args :
        form (MultiDict): the submitted form (request.form).
        society_ids (set[int]): ids of the societies that exist in the database.

    Return :
        The checked values (GroupForm). If ``errors`` is not empty, the form
        must not be saved. The shooter numbers are packed without the empty
        fields, in the order of the form.
    """
    errors: list[str] = []

    # --- name
    name: str = form.get("name", "").strip()
    if not name:
        errors.append("The group name is required.")
    elif len(name) > MAX_GROUP_NAME_LENGTH:
        errors.append(f"The group name is too long (max {MAX_GROUP_NAME_LENGTH}).")

    # --- society : optional, but if given it must be one of the database
    society_id: int | None = None
    raw_society: str = form.get("society", "").strip()
    if raw_society:
        if (
            raw_society.isascii()
            and raw_society.isdigit()
            and int(raw_society) in society_ids
        ):
            society_id = int(raw_society)
        else:
            errors.append("Please select a society from the list, or none.")

    # --- shooters : empty fields are allowed, the others must be valid numbers
    shooter_numbers: list[int] = []
    shooter_errors: list[str] = []
    for position in range(1, MAX_SHOOTERS_PER_GROUP + 1):
        raw_number: str = form.get(f"shooter_{position}", "").strip()
        if not raw_number:
            continue

        if not (raw_number.isascii() and raw_number.isdigit()):
            shooter_errors.append(
                f"Shooter {position}: the number must be a whole number."
            )
        elif not 1 <= int(raw_number) <= MAX_SHOOTER_NUMBER:
            shooter_errors.append(f"Shooter {position}: the number is out of range.")
        else:
            shooter_numbers.append(int(raw_number))

    if not shooter_numbers and not shooter_errors:
        shooter_errors.append("Add at least one shooter.")

    if len(set(shooter_numbers)) != len(shooter_numbers):
        shooter_errors.append("A shooter can only be in a group once.")

    errors += shooter_errors

    return GroupForm(name, society_id, shooter_numbers, errors)


@routes.route("/groups", methods=["GET", "POST"])
def groups_page() -> Response | str | tuple[str, int]:
    """
    Show the groups page (GET) or create a group from the form (POST).

    Args :
        None

    Return :
        The page with the form and the list of groups. After a valid POST,
        a redirect to the page (so a refresh does not send the form again).
        An invalid form returns the page with the errors (status 400).
    """
    societies = list_societies()
    errors: list[str] = []
    status: int = 200

    if request.method == "POST":
        form = parse_group_form(request.form, {society.id for society in societies})
        errors = form.errors

        # the name must be free in this society (checked only on valid fields)
        if not errors and group_exists(form.name, form.society_id):
            errors.append("This society already has a group with this name.")

        if errors:
            status = 400
        elif create_group(form.name, form.society_id, form.shooter_numbers) is None:
            errors.append("The group could not be saved, see the server logs.")
            status = 500
        else:
            logger.info("Group created (name=%r, user=%s)", form.name, g.user.username)
            flash(f"Group “{form.name}” created.", "success")
            # 303 : the browser reloads the page with a GET
            return redirect(url_for(".groups_page"), code=303)

    # on error, the form is filled again with what the user typed
    values = request.form if request.method == "POST" else None
    return _render_groups_page(societies, errors, values, status=status)


def _render_groups_page(
    societies: list[Society],
    errors: list[str] | None = None,
    values: MultiDict | None = None,
    edit_errors: list[str] | None = None,
    edit_values: MultiDict | None = None,
    edit_group_id: int | None = None,
    status: int = 200,
) -> tuple[str, int]:
    """
    Render the groups page with the form, the list and the edit popup.

    Args :
        societies (list[Society]): the societies of the select fields.
        errors (list[str] | None): errors of the creation form.
        values (MultiDict | None): what the user typed in the creation form.
        edit_errors (list[str] | None): errors of the edit popup.
        edit_values (MultiDict | None): what the user typed in the edit popup.
        edit_group_id (int | None): group of the edit popup. If set, the popup
            is opened when the page loads (to show the errors).
        status (int): HTTP status of the response.

    Return :
        The page and its status (tuple).
    """
    page = render_template(
        "admin/groups.html",
        societies=societies,
        groups=list_groups(),
        errors=errors or [],
        values=values or {},
        edit_errors=edit_errors or [],
        edit_values=edit_values or {},
        edit_group_id=edit_group_id,
        max_shooters=MAX_SHOOTERS_PER_GROUP,
    )
    return page, status


@routes.route("/groups/<int:group_id>/edit", methods=["POST"])
def edit_group(group_id: int) -> Response | tuple[str, int]:
    """
    Change the name, the society and the shooters of a group (edit popup).

    Args :
        group_id (int): id of the group, from the URL.

    Return :
        A redirect to the groups page if the group is saved. An invalid form
        returns the page with the popup open and the errors (status 400).
    """
    if get_group(group_id) is None:
        flash("This group does not exist anymore.", "error")
        return redirect(url_for(".groups_page"), code=303)

    societies = list_societies()
    form = parse_group_form(request.form, {society.id for society in societies})
    errors = form.errors

    # the name must be free in this society, the group itself is ignored
    if not errors and group_exists(form.name, form.society_id, exclude_id=group_id):
        errors.append("This society already has a group with this name.")

    status: int = 400
    if not errors:
        if update_group(group_id, form.name, form.society_id, form.shooter_numbers):
            logger.info(
                "Group updated (id=%d, name=%r, user=%s)",
                group_id,
                form.name,
                g.user.username,
            )
            flash(f"Group “{form.name}” updated.", "success")
            return redirect(url_for(".groups_page"), code=303)

        errors.append("The group could not be saved, see the server logs.")
        status = 500

    return _render_groups_page(
        societies,
        edit_errors=errors,
        edit_values=request.form,
        edit_group_id=group_id,
        status=status,
    )


@routes.route("/groups/<int:group_id>/delete", methods=["POST"])
def remove_group(group_id: int) -> Response:
    """
    Delete a group. A group used by programms is kept, to not lose their results.

    Args :
        group_id (int): id of the group, from the URL.

    Return :
        A redirect to the groups page, with a message.
    """
    group = get_group(group_id)
    if group is None:
        flash("This group does not exist anymore.", "error")
        return redirect(url_for(".groups_page"), code=303)

    programm_count = count_group_programms(group_id)
    if programm_count:
        flash(
            f"Group “{group.name}” cannot be deleted: "
            f"it is used by {programm_count} programm(s).",
            "error",
        )
    elif delete_group(group_id):
        logger.info(
            "Group deleted (id=%d, name=%r, user=%s)",
            group_id,
            group.name,
            g.user.username,
        )
        flash(f"Group “{group.name}” deleted.", "success")
    else:
        flash("The group could not be deleted, see the server logs.", "error")

    return redirect(url_for(".groups_page"), code=303)


class SocietyForm(NamedTuple):
    """The checked content of the society form."""

    name: str
    location: str
    errors: list[str]


def parse_society_form(form: MultiDict) -> SocietyForm:
    """
    Read and check the fields of the society form.

    Args :
        form (MultiDict): the submitted form (request.form).

    Return :
        The checked values (SocietyForm). If ``errors`` is not empty, the form
        must not be saved.
    """
    errors: list[str] = []

    name: str = form.get("name", "").strip()
    if not name:
        errors.append("The society name is required.")
    elif len(name) > MAX_SOCIETY_FIELD_LENGTH:
        errors.append(f"The society name is too long (max {MAX_SOCIETY_FIELD_LENGTH}).")

    location: str = form.get("location", "").strip()
    if not location:
        errors.append("The location is required.")
    elif len(location) > MAX_SOCIETY_FIELD_LENGTH:
        errors.append(f"The location is too long (max {MAX_SOCIETY_FIELD_LENGTH}).")

    return SocietyForm(name, location, errors)


def _render_societies_page(
    errors: list[str] | None = None,
    values: MultiDict | None = None,
    edit_errors: list[str] | None = None,
    edit_values: MultiDict | None = None,
    edit_society_id: int | None = None,
    status: int = 200,
) -> tuple[str, int]:
    """
    Render the societies page : creation form, list and edit popup.

    Args :
        errors (list[str] | None): errors of the creation form.
        values (MultiDict | None): what the user typed in the creation form.
        edit_errors (list[str] | None): errors of the edit popup.
        edit_values (MultiDict | None): what the user typed in the edit popup.
        edit_society_id (int | None): society of the edit popup. If set, the
            popup is opened when the page loads (to show the errors).
        status (int): HTTP status of the response.

    Return :
        The page and its status (tuple).
    """
    page = render_template(
        "admin/societies.html",
        societies=list_societies_detail(),
        errors=errors or [],
        values=values or {},
        edit_errors=edit_errors or [],
        edit_values=edit_values or {},
        edit_society_id=edit_society_id,
    )
    return page, status


@routes.route("/societies", methods=["GET", "POST"])
def societies_page() -> Response | tuple[str, int]:
    """
    Show the societies page (GET) or create a society from the form (POST).

    Args :
        None

    Return :
        The page with the form, the list and the shooters. After a valid POST,
        a redirect to the page (so a refresh does not send the form again).
        An invalid form returns the page with the errors (status 400).
    """
    errors: list[str] = []
    status: int = 200

    if request.method == "POST":
        form = parse_society_form(request.form)
        errors = form.errors

        # the location must be free (checked only on valid fields)
        if not errors and society_exists(form.location):
            errors.append("A society already exists at this location.")

        if errors:
            status = 400
        elif create_society(form.name, form.location) is None:
            errors.append("The society could not be saved, see the server logs.")
            status = 500
        else:
            logger.info(
                "Society created (name=%r, location=%r, user=%s)",
                form.name,
                form.location,
                g.user.username,
            )
            flash(f"Society “{form.name} ({form.location})” created.", "success")
            # 303 : the browser reloads the page with a GET
            return redirect(url_for(".societies_page"), code=303)

    # on error, the form is filled again with what the user typed
    values = request.form if request.method == "POST" else None
    return _render_societies_page(errors, values, status=status)


@routes.route("/societies/<int:society_id>/edit", methods=["POST"])
def edit_society(society_id: int) -> Response | tuple[str, int]:
    """
    Change the name and the location of a society (edit popup).

    Args :
        society_id (int): id of the society, from the URL.

    Return :
        A redirect to the societies page if the society is saved. An invalid
        form returns the page with the popup open and the errors (status 400).
    """
    if get_society(society_id) is None:
        flash("This society does not exist anymore.", "error")
        return redirect(url_for(".societies_page"), code=303)

    form = parse_society_form(request.form)
    errors = form.errors
    status: int = 400

    # the location must be free, the society itself is ignored
    if not errors and society_exists(form.location, exclude_id=society_id):
        errors.append("A society already exists at this location.")

    if not errors:
        if update_society(society_id, form.name, form.location):
            logger.info(
                "Society updated (id=%d, name=%r, user=%s)",
                society_id,
                form.name,
                g.user.username,
            )
            flash(f"Society “{form.name} ({form.location})” updated.", "success")
            return redirect(url_for(".societies_page"), code=303)

        errors.append("The society could not be saved, see the server logs.")
        status = 500

    return _render_societies_page(
        edit_errors=errors,
        edit_values=request.form,
        edit_society_id=society_id,
        status=status,
    )


@routes.route("/societies/<int:society_id>/delete", methods=["POST"])
def remove_society(society_id: int) -> Response:
    """
    Delete a society. A society used by groups is kept, its shooters are detached.

    Args :
        society_id (int): id of the society, from the URL.

    Return :
        A redirect to the societies page, with a message.
    """
    society = get_society(society_id)
    if society is None:
        flash("This society does not exist anymore.", "error")
        return redirect(url_for(".societies_page"), code=303)

    if society.group_count:
        flash(
            f"Society “{society.label}” cannot be deleted: "
            f"it is used by {society.group_count} group(s).",
            "error",
        )
    elif delete_society(society_id):
        logger.info(
            "Society deleted (id=%d, name=%r, user=%s)",
            society_id,
            society.name,
            g.user.username,
        )
        flash(f"Society “{society.label}” deleted.", "success")
    else:
        flash("The society could not be deleted, see the server logs.", "error")

    return redirect(url_for(".societies_page"), code=303)


class ShooterForm(NamedTuple):
    """The checked content of the shooter form."""

    number: int | None
    name: str | None
    birthdate: date | None
    society_id: int | None
    errors: list[str]


def parse_shooter_form(form: MultiDict, society_ids: set[int]) -> ShooterForm:
    """
    Read and check the fields of the shooter form.

    Args :
        form (MultiDict): the submitted form (request.form).
        society_ids (set[int]): ids of the societies that exist in the database.

    Return :
        The checked values (ShooterForm). If ``errors`` is not empty, the form
        must not be saved. The name, the birthdate and the society are optional
        (an empty field gives None).
    """
    errors: list[str] = []

    # --- number : required, a whole number
    number: int | None = None
    raw_number: str = form.get("number", "").strip()
    if not (raw_number.isascii() and raw_number.isdigit()):
        errors.append("The shooter number must be a whole number.")
    elif not 1 <= int(raw_number) <= MAX_SHOOTER_NUMBER:
        errors.append("The shooter number is out of range.")
    else:
        number = int(raw_number)

    # --- name : optional
    name: str | None = form.get("name", "").strip() or None
    if name and len(name) > MAX_SHOOTER_NAME_LENGTH:
        errors.append(f"The name is too long (max {MAX_SHOOTER_NAME_LENGTH}).")

    # --- birthdate : optional, sent as YYYY-MM-DD by the date field
    birthdate: date | None = None
    raw_birthdate: str = form.get("birthdate", "").strip()
    if raw_birthdate:
        try:
            birthdate = date.fromisoformat(raw_birthdate)
        except ValueError:
            errors.append("The birthdate is not a valid date.")
        else:
            if not MIN_BIRTHDATE <= birthdate <= date.today():
                errors.append("The birthdate is out of range.")

    # --- society : optional, but if given it must be one of the database
    society_id: int | None = None
    raw_society: str = form.get("society", "").strip()
    if raw_society:
        if (
            raw_society.isascii()
            and raw_society.isdigit()
            and int(raw_society) in society_ids
        ):
            society_id = int(raw_society)
        else:
            errors.append("Please select a society from the list, or none.")

    return ShooterForm(number, name, birthdate, society_id, errors)


def _parse_page(raw_page: str | None) -> int:
    """
    Read the page number sent by the browser.

    Args :
        raw_page (str | None): the text of the "page" field or parameter.

    Return :
        The page number (int), at least 1. An invalid text gives 1.
    """
    if raw_page and raw_page.isascii() and raw_page.isdigit():
        return min(max(int(raw_page), 1), MAX_PAGE)
    return 1


def _shooters_url(search: str, page: int) -> str:
    """
    Build the URL of a page of the shooters list.

    Args :
        search (str): text of the search (can be empty).
        page (int): number of the page.

    Return :
        The URL (str). Empty values are left out to keep the URL short.
    """
    return url_for(".shooters_page", q=search or None, page=page if page > 1 else None)


def _render_shooters_page(
    search: str,
    page: int,
    edit_errors: list[str] | None = None,
    edit_values: MultiDict | None = None,
    edit_shooter_id: int | None = None,
    status: int = 200,
) -> tuple[str, int]:
    """
    Render one page of the shooters list with the search and the edit popup.

    Args :
        search (str): text to find in the number, name or society (can be empty).
        page (int): number of the page, starting at 1. A page after the last
            one gives the last page.
        edit_errors (list[str] | None): errors of the edit popup.
        edit_values (MultiDict | None): what the user typed in the edit popup.
        edit_shooter_id (int | None): shooter of the edit popup. If set, the
            popup is opened when the page loads (to show the errors).
        status (int): HTTP status of the response.

    Return :
        The page and its status (tuple).
    """
    shooters, total = search_shooters(search, page, SHOOTERS_PER_PAGE)
    total_pages: int = max(1, math.ceil(total / SHOOTERS_PER_PAGE))

    # a page after the last one (for example after a new search) : show the last
    if page > total_pages:
        page = total_pages
        shooters, total = search_shooters(search, page, SHOOTERS_PER_PAGE)

    html = render_template(
        "admin/shooters.html",
        shooters=shooters,
        societies=list_societies(),
        search=search,
        page=page,
        total=total,
        total_pages=total_pages,
        prev_url=_shooters_url(search, page - 1) if page > 1 else None,
        next_url=_shooters_url(search, page + 1) if page < total_pages else None,
        edit_errors=edit_errors or [],
        edit_values=edit_values or {},
        edit_shooter_id=edit_shooter_id,
    )
    return html, status


@routes.route("/shooters")
def shooters_page() -> tuple[str, int]:
    """
    Show one page of the shooters, the most recent first, with a search field.

    Args :
        None

    Return :
        The page and its status (tuple). The URL parameters are "q" (search
        text) and "page" (page number).
    """
    search: str = request.args.get("q", "").strip()[:MAX_SEARCH_LENGTH]
    page: int = _parse_page(request.args.get("page"))
    return _render_shooters_page(search, page)


@routes.route("/shooters/<int:shooter_id>/edit", methods=["POST"])
def edit_shooter(shooter_id: int) -> Response | tuple[str, int]:
    """
    Change the number, name, birthdate and society of a shooter (edit popup).

    Args :
        shooter_id (int): id of the shooter, from the URL.

    Return :
        A redirect to the same page of the list if the shooter is saved. An
        invalid form returns the page with the popup open and the errors
        (status 400).
    """
    # the popup sends the search and the page back, to stay where the user was
    search: str = request.form.get("q", "").strip()[:MAX_SEARCH_LENGTH]
    page: int = _parse_page(request.form.get("page"))

    if get_shooter(shooter_id) is None:
        flash("This shooter does not exist anymore.", "error")
        return redirect(_shooters_url(search, page), code=303)

    form = parse_shooter_form(
        request.form, {society.id for society in list_societies()}
    )
    errors = form.errors
    status: int = 400

    # the number is UNIQUE : the shooter itself is ignored
    if (
        not errors
        and form.number is not None
        and shooter_number_exists(form.number, exclude_id=shooter_id)
    ):
        errors.append("Another shooter already has this number.")

    if not errors and form.number is not None:
        if update_shooter(
            shooter_id, form.number, form.name, form.birthdate, form.society_id
        ):
            logger.info(
                "Shooter updated (id=%d, number=%d, user=%s)",
                shooter_id,
                form.number,
                g.user.username,
            )
            flash(f"Shooter #{form.number} updated.", "success")
            return redirect(_shooters_url(search, page), code=303)

        errors.append("The shooter could not be saved, see the server logs.")
        status = 500

    return _render_shooters_page(
        search,
        page,
        edit_errors=errors,
        edit_values=request.form,
        edit_shooter_id=shooter_id,
        status=status,
    )


@routes.route("/login", methods=["GET", "POST"])
@limiter.limit("5 per minute", methods=["POST"])
def login() -> Response | str | tuple[str, int]:
    """
    Show the login form (GET) or check the credentials (POST).

    Args :
        None

    Return :
        The login page, or a redirect to the admin home if the login succeeds.
        A failed login returns the login page with the status 401.
    """
    if request.method == "GET":
        # already logged in : no need to see the form
        if session.get("user_id") is not None:
            return redirect(url_for(".main_page"))
        return render_template("admin/login.html")

    username: str = request.form.get("username", "").strip()[:100]
    password: str = request.form.get("password", "")
    stay_logged_in: bool = request.form.get("remember") == "on"

    user = get_user_by_username(username)

    # always compute a hash check, with a dummy hash if the user is unknown
    hash_to_check: str = user.password_hash if user else _DUMMY_HASH
    password_ok: bool = check_password_hash(hash_to_check, password)

    if user is None or not password_ok:
        logger.warning(
            "Failed admin login (username=%r, ip=%s)", username, request.remote_addr
        )
        # same message whether the username or the password is wrong
        return render_template("admin/login.html", error="Invalid credentials"), 401

    # new session : avoids reusing a session id that existed before the login
    session.clear()
    session["user_id"] = user.id
    # permanent = the cookie survives the browser closing (PERMANENT_SESSION_LIFETIME)
    session.permanent = stay_logged_in
    logger.info("Admin login (username=%r, ip=%s)", username, request.remote_addr)
    return redirect(url_for(".main_page"))


@routes.route("/logout")
def logout() -> Response:
    """
    Log the user out by emptying the session.

    Args :
        None

    Return :
        A redirect to the login page.
    """
    session.clear()
    return redirect(url_for(".login"))
