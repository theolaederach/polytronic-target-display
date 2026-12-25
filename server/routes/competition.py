"""Competition management views and route registration."""

import csv
import io
import logging
from datetime import date
from pathlib import Path
from uuid import uuid4

from flask import (
    Blueprint,
    current_app,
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

from database.admin import list_groups
from database.competition import (
    create_competition,
    create_competition_category,
    get_active_competition_id,
    get_competition,
    list_active_target_programs,
    list_competition_categories,
    list_competition_programs,
    list_competitions,
    list_weapons,
    remove_competition_program,
    save_competition_program,
    search_completed_programs,
    set_competition_active,
    set_competition_program_group,
    set_competition_program_score,
)
from database.widget import (
    DEFAULT_DELAY_SECONDS,
    MAX_DELAY_SECONDS,
    MAX_SLIDES,
    MAX_TEXT_LENGTH,
    MIN_DELAY_SECONDS,
    get_competition_widget,
    save_competition_widget as persist_competition_widget,
)
from server.competition_rankings import (
    competition_program_status as _competition_program_status,
    competition_rankings as _competition_rankings,
    duplicate_group_category_names as _duplicate_group_category_names,
    program_matches_category as _program_matches_category,
)

logger = logging.getLogger(__name__)

MAX_WIDGET_IMAGE_BYTES = 5 * 1024 * 1024
MAX_WIDGET_UPLOAD_BYTES = 20 * 1024 * 1024
ALLOWED_WIDGET_IMAGE_SIGNATURES = {
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".gif": (b"GIF87a", b"GIF89a"),
    ".webp": (b"RIFF",),
}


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
        widget=(
            get_competition_widget(competition["id"])
            if competition
            else {
                "enabled": False,
                "delay_seconds": DEFAULT_DELAY_SECONDS,
                "slides": [],
            }
        ),
        weapons=list_weapons(),
        groups=list_groups() if competition else [],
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
            errors.append("Enter a competition name (100 characters maximum).")
        if competition_date is None:
            errors.append("Choose a valid competition date.")

        if errors:
            for error in errors:
                flash(error, "error")
            return _render_competition_page()

        competition_id = create_competition(name, competition_date)
        if competition_id is None:
            flash(
                "Could not save the competition. Check the logs.",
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
        flash("This competition does not exist.", "error")
        return redirect(url_for(".competition_page"), code=303)

    name = request.form.get("name", "").strip()
    category_type = request.form.get("category_type", "").strip()
    raw_min_age = request.form.get("min_age", "").strip()
    raw_max_age = request.form.get("max_age", "").strip()
    raw_weapon = request.form.get("weapon_id", "").strip()
    errors: list[str] = []

    def parse_age(value: str, label: str) -> int | None:
        if not value:
            return None
        if not value.isascii() or not value.isdigit() or int(value) > 120:
            errors.append(f"{label} must be a whole number between 0 and 120.")
            return None
        return int(value)

    min_age = None
    max_age = None
    if category_type == "individual":
        min_age = parse_age(raw_min_age, "Minimum age")
        max_age = parse_age(raw_max_age, "Maximum age")
    weapon_id = None
    if raw_weapon:
        if raw_weapon.isascii() and raw_weapon.isdigit():
            allowed_weapon_ids = {weapon["id"] for weapon in list_weapons()}
            if int(raw_weapon) in allowed_weapon_ids:
                weapon_id = int(raw_weapon)
            else:
                errors.append("Select a weapon from the list.")
        else:
            errors.append("Select a valid weapon.")

    if not name or len(name) > 100:
        errors.append("Enter a subcategory name (100 characters maximum).")
    if category_type not in {"individual", "group"}:
        errors.append("Choose an individual or group category type.")
    if min_age is not None and max_age is not None and min_age > max_age:
        errors.append("Minimum age cannot be greater than maximum age.")

    if errors:
        for error in errors:
            flash(error, "error")
    elif (
        create_competition_category(
            competition_id,
            name,
            category_type,
            min_age,
            max_age,
            weapon_id,
        )
        is None
    ):
        flash(
            "Could not save the subcategory. Check the logs.",
            "error",
        )
    else:
        flash(f'Subcategory "{name}" created.', "success")
    return redirect(
        url_for(".competition_page", competition_id=competition_id), code=303
    )


def toggle_competition(competition_id: int) -> Response:
    competition = get_competition(competition_id)
    if competition is None:
        flash("This competition does not exist.", "error")
        return redirect(url_for(".competition_page"), code=303)

    raw_active = request.form.get("active")
    if raw_active not in {"0", "1"}:
        flash("Invalid competition mode.", "error")
    elif set_competition_active(competition_id, raw_active == "1"):
        state = "activated" if raw_active == "1" else "deactivated"
        flash(f'Competition mode {state} for "{competition["name"]}".', "success")
        logger.info(
            "Competition mode changed (id=%d, active=%s, user=%s)",
            competition_id,
            raw_active == "1",
            g.user.username,
        )
    else:
        flash("Could not change competition mode.", "error")
    return redirect(
        url_for(".competition_page", competition_id=competition_id), code=303
    )


def competition_live(
    competition_id: int,
) -> Response | tuple[Response, int]:
    competition = get_competition(competition_id)
    if competition is None:
        return jsonify({"message": "Competition not found"}), 404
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
        flash("This competition does not exist.", "error")
        return redirect(url_for(".competition_page"), code=303)

    raw_program_id = request.form.get("programm_id", "").strip()
    if not raw_program_id.isascii() or not raw_program_id.isdigit():
        flash("Select a valid program.", "error")
        return redirect(
            url_for(".competition_page", competition_id=competition_id), code=303
        )

    programm_id = int(raw_program_id)
    categories = list_competition_categories(competition_id)
    programs = list_competition_programs(competition_id)
    existing = next((p for p in programs if p["id"] == programm_id), None)
    if existing is not None and existing["status"] != "pending":
        flash("This program is already included in the competition.", "error")
        return redirect(
            url_for(".competition_page", competition_id=competition_id), code=303
        )

    if existing is None:
        candidates = search_completed_programs(competition_id, str(programm_id))
        program = next((p for p in candidates if p["id"] == programm_id), None)
        if program is None:
            flash(
                "This completed program is no longer available or has already been added.",
                "error",
            )
            return redirect(
                url_for(".competition_page", competition_id=competition_id), code=303
            )
    else:
        program = existing

    raw_group = request.form.get("group_id", "").strip()
    group_id = None
    if raw_group:
        if not raw_group.isascii() or not raw_group.isdigit():
            flash("Select a valid group.", "error")
            return redirect(
                url_for(".competition_page", competition_id=competition_id), code=303
            )
        group_id = int(raw_group)
        group = next(
            (item for item in list_groups() if item.id == group_id),
            None,
        )
        if group is None or program["shooter_number"] not in group.shooter_numbers:
            flash("Select a group that contains this program's shooter.", "error")
            return redirect(
                url_for(".competition_page", competition_id=competition_id), code=303
            )

    raw_category = request.form.get("override_category_id", "").strip()
    override_category_id = None
    if raw_category:
        if not raw_category.isascii() or not raw_category.isdigit():
            flash("Select a valid subcategory.", "error")
            return redirect(
                url_for(".competition_page", competition_id=competition_id), code=303
            )
        override_category_id = int(raw_category)
        if override_category_id not in {category["id"] for category in categories}:
            flash("Select a subcategory from this competition.", "error")
            return redirect(
                url_for(".competition_page", competition_id=competition_id), code=303
            )

    duplicate_categories = _duplicate_group_category_names(
        program,
        group_id,
        categories,
        programs,
        competition["date"],
        exclude_program_id=programm_id,
    )
    force_duplicate = request.form.get("force_group_duplicate") == "1"
    if duplicate_categories and not force_duplicate:
        flash(
            "This shooter already has a program in this group for: "
            f"{', '.join(duplicate_categories)}. Confirm the duplicate option to force it.",
            "error",
        )
        return redirect(
            url_for(".competition_page", competition_id=competition_id), code=303
        )

    status = _competition_program_status(
        program,
        categories,
        competition["date"],
        override_category_id,
    )
    if duplicate_categories:
        status = "exception"
    if not save_competition_program(
        competition_id, programm_id, status, override_category_id, group_id
    ):
        flash("Could not add the program. Check the logs.", "error")
    elif duplicate_categories:
        flash(
            "Duplicate group-category entry forced as an exception.",
            "warning",
        )
    elif status == "exception":
        if override_category_id is not None:
            flash(
                "Program does not match the selected subcategory and was added as a forced exception.",
                "warning",
            )
        else:
            flash(
                "Program does not match any subcategory. Assign one manually if it should be ranked.",
                "warning",
            )
    else:
        flash("Program added to the competition.", "success")

    return redirect(
        url_for(".competition_page", competition_id=competition_id), code=303
    )


def assign_competition_program_group(
    competition_id: int, programm_id: int
) -> Response:
    competition = get_competition(competition_id)
    if competition is None:
        flash("This competition does not exist.", "error")
        return redirect(url_for(".competition_page"), code=303)

    raw_group = request.form.get("group_id", "").strip()
    group_id = None
    if raw_group:
        if not raw_group.isascii() or not raw_group.isdigit():
            flash("Select a valid group.", "error")
            return redirect(
                url_for(".competition_page", competition_id=competition_id), code=303
            )
        group_id = int(raw_group)
    programs = list_competition_programs(competition_id)
    program = next((item for item in programs if item["id"] == programm_id), None)
    if program is None:
        flash("This competition program does not exist.", "error")
        return redirect(
            url_for(".competition_page", competition_id=competition_id), code=303
        )
    if group_id is not None:
        group = next((item for item in list_groups() if item.id == group_id), None)
        if (
            group is None
            or program["shooter_number"] not in group.shooter_numbers
        ):
            flash("Select a group that contains this program's shooter.", "error")
            return redirect(
                url_for(".competition_page", competition_id=competition_id), code=303
            )

    duplicate_categories = _duplicate_group_category_names(
        program,
        group_id,
        list_competition_categories(competition_id),
        programs,
        competition["date"],
        exclude_program_id=programm_id,
    )
    force_duplicate = request.form.get("force_group_duplicate") == "1"
    if duplicate_categories and not force_duplicate:
        flash(
            "This shooter already has a program in this group for: "
            f"{', '.join(duplicate_categories)}. Confirm the duplicate option to force it.",
            "error",
        )
        return redirect(
            url_for(".competition_page", competition_id=competition_id), code=303
        )
    forced_duplicate = bool(duplicate_categories)

    if set_competition_program_group(
        competition_id, programm_id, group_id, forced_duplicate
    ):
        if forced_duplicate:
            flash(
                "Duplicate group-category entry forced as an exception.",
                "warning",
            )
        else:
            flash("Program group assignment updated.", "success")
    else:
        flash("The program group assignment could not be saved.", "error")
    return redirect(
        url_for(".competition_page", competition_id=competition_id), code=303
    )


def remove_competition_program_route(competition_id: int, programm_id: int) -> Response:
    if not remove_competition_program(competition_id, programm_id):
        flash("Could not remove the program. Check the logs.", "error")
    else:
        flash("Program removed from the competition.", "success")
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
            flash("The score must be a whole number between 0 and 65535.", "error")
            return redirect(
                url_for(".competition_page", competition_id=competition_id),
                code=303,
            )
        score = int(raw_score)

    if set_competition_program_score(competition_id, programm_id, score):
        flash("Competition score updated.", "success")
    else:
        flash(
            "The score could not be changed or the program does not exist.", "error"
        )
    return redirect(
        url_for(".competition_page", competition_id=competition_id), code=303
    )


def _widget_image_type_is_valid(filename: str, data: bytes) -> bool:
    """Validate an uploaded image using its extension and file signature."""
    extension = Path(filename).suffix.lower()
    if extension not in ALLOWED_WIDGET_IMAGE_SIGNATURES:
        return False
    if extension == ".webp":
        return data.startswith(b"RIFF") and data[8:12] == b"WEBP"
    return any(
        data.startswith(signature)
        for signature in ALLOWED_WIDGET_IMAGE_SIGNATURES[extension]
    )


def _delete_widget_image(image_path: str) -> bool:
    """Delete an unreferenced widget image without leaving its upload directory."""
    static_root = Path(current_app.static_folder or "static").resolve()
    widget_root = (static_root / "uploads" / "widgets").resolve()
    image = (static_root / image_path).resolve()
    if widget_root not in image.parents:
        logger.error(
            "Refusing to delete widget image outside upload directory: %s",
            image_path,
        )
        return False
    try:
        image.unlink(missing_ok=True)
        return True
    except OSError:
        logger.exception("Could not remove unused widget image %s", image_path)
        return False


def save_competition_widget_route(competition_id: int) -> Response:
    """Validate and save the ordered widget slides for a competition."""
    competition = get_competition(competition_id)
    if competition is None:
        flash("This competition does not exist.", "error")
        return redirect(url_for(".competition_page"), code=303)

    if request.content_length and request.content_length > MAX_WIDGET_UPLOAD_BYTES:
        flash("The combined image uploads must be 20 MB or smaller.", "error")
        return redirect(
            url_for(".competition_page", competition_id=competition_id), code=303
        )

    raw_delay = request.form.get("delay_seconds", "").strip()
    if (
        len(raw_delay) > 3
        or not raw_delay.isascii()
        or not raw_delay.isdigit()
    ):
        flash("The slide delay must be a whole number of seconds.", "error")
        return redirect(
            url_for(".competition_page", competition_id=competition_id), code=303
        )
    delay_seconds = int(raw_delay)
    if not MIN_DELAY_SECONDS <= delay_seconds <= MAX_DELAY_SECONDS:
        flash("The slide delay must be between 3 and 120 seconds.", "error")
        return redirect(
            url_for(".competition_page", competition_id=competition_id), code=303
        )

    raw_count = request.form.get("slide_count", "").strip()
    if (
        len(raw_count) > 2
        or not raw_count.isascii()
        or not raw_count.isdigit()
    ):
        flash("The slideshow entries are invalid.", "error")
        return redirect(
            url_for(".competition_page", competition_id=competition_id), code=303
        )
    slide_count = int(raw_count)
    if slide_count > MAX_SLIDES:
        flash(f"A slideshow can contain no more than {MAX_SLIDES} entries.", "error")
        return redirect(
            url_for(".competition_page", competition_id=competition_id), code=303
        )

    current_widget = get_competition_widget(competition_id)
    existing_slides = {slide["id"]: slide for slide in current_widget["slides"]}
    categories = list_competition_categories(competition_id)
    category_ids = {category["id"] for category in categories}
    seen_slide_ids: set[int] = set()
    slides: list[dict] = []
    pending_uploads: list[tuple[int, str, bytes]] = []
    errors: list[str] = []
    total_upload_bytes = 0

    for index in range(slide_count):
        slide_type = request.form.get(f"slide_type_{index}", "")
        if slide_type not in {"leaderboard", "image", "text"}:
            errors.append(f"Entry {index + 1}: choose a valid slide type.")
            continue

        raw_slide_id = request.form.get(f"slide_id_{index}", "").strip()
        slide_id = None
        old_slide = None
        if raw_slide_id:
            if (
                len(raw_slide_id) > 10
                or not raw_slide_id.isascii()
                or not raw_slide_id.isdigit()
            ):
                errors.append(f"Entry {index + 1}: the slide identifier is invalid.")
                continue
            slide_id = int(raw_slide_id)
            old_slide = existing_slides.get(slide_id)
            if old_slide is None or slide_id in seen_slide_ids:
                errors.append(f"Entry {index + 1}: the slide no longer exists.")
                continue
            seen_slide_ids.add(slide_id)

        slide = {
            "type": slide_type,
            "category_id": None,
            "content": None,
            "image_path": None,
        }
        if slide_type == "leaderboard":
            raw_category = request.form.get(f"category_id_{index}", "").strip()
            if (
                len(raw_category) > 10
                or
                not raw_category.isascii()
                or not raw_category.isdigit()
                or int(raw_category) not in category_ids
            ):
                errors.append(
                    f"Entry {index + 1}: choose a category in this competition."
                )
                continue
            slide["category_id"] = int(raw_category)
        elif slide_type == "text":
            content = request.form.get(f"content_{index}", "")
            if not content.strip() or len(content) > MAX_TEXT_LENGTH:
                errors.append(
                    f"Entry {index + 1}: text must contain 1 to "
                    f"{MAX_TEXT_LENGTH} characters."
                )
                continue
            slide["content"] = content
        else:
            image_file = request.files.get(f"image_{index}")
            if image_file and image_file.filename:
                filename = image_file.filename
                image_data = image_file.stream.read(MAX_WIDGET_IMAGE_BYTES + 1)
                total_upload_bytes += len(image_data)
                if len(image_data) > MAX_WIDGET_IMAGE_BYTES:
                    errors.append(f"Entry {index + 1}: images must be 5 MB or smaller.")
                    continue
                if total_upload_bytes > MAX_WIDGET_UPLOAD_BYTES:
                    errors.append("The combined image uploads must be 20 MB or smaller.")
                    continue
                if not _widget_image_type_is_valid(filename, image_data):
                    errors.append(
                        f"Entry {index + 1}: upload a valid PNG, JPEG, GIF, or WebP image."
                    )
                    continue
                extension = Path(filename).suffix.lower()
                stored_path = f"uploads/widgets/{uuid4().hex}{extension}"
                slide["image_path"] = stored_path
                pending_uploads.append((index, stored_path, image_data))
            elif old_slide and old_slide["type"] == "image" and old_slide["image_path"]:
                slide["image_path"] = old_slide["image_path"]
            else:
                errors.append(f"Entry {index + 1}: choose an image file.")
                continue
        slides.append(slide)

    enabled = request.form.get("widget_enabled") == "1"
    if enabled and not slides:
        errors.append("Add at least one slideshow entry before enabling the widget.")

    if errors:
        for error in errors:
            flash(error, "error")
        return redirect(
            url_for(".competition_page", competition_id=competition_id), code=303
        )

    upload_root = Path(current_app.static_folder or "static") / "uploads" / "widgets"
    written_paths: list[str] = []
    try:
        upload_root.mkdir(parents=True, exist_ok=True)
        static_root = Path(current_app.static_folder or "static").resolve()
        resolved_upload_root = upload_root.resolve()
        if static_root not in resolved_upload_root.parents:
            raise OSError("Resolved widget upload directory is outside static files.")
        for _, stored_path, image_data in pending_uploads:
            destination = (static_root / stored_path).resolve()
            if resolved_upload_root not in destination.parents:
                raise OSError("Resolved widget upload path is outside its directory.")
            written_paths.append(stored_path)
            destination.write_bytes(image_data)
    except OSError:
        logger.exception("Could not store widget images for competition %d", competition_id)
        for image_path in written_paths:
            _delete_widget_image(image_path)
        flash("The uploaded images could not be saved.", "error")
        return redirect(
            url_for(".competition_page", competition_id=competition_id), code=303
        )

    if not persist_competition_widget(
        competition_id, enabled, delay_seconds, slides
    ):
        for image_path in written_paths:
            _delete_widget_image(image_path)
        flash("The widget configuration could not be saved.", "error")
        return redirect(
            url_for(".competition_page", competition_id=competition_id), code=303
        )

    retained_paths = {
        slide["image_path"] for slide in slides if slide["image_path"] is not None
    }
    for old_slide in current_widget["slides"]:
        old_path = old_slide["image_path"]
        if old_path and old_path not in retained_paths:
            _delete_widget_image(old_path)

    logger.info(
        "Competition widget updated (id=%d, enabled=%s, slides=%d, user=%s)",
        competition_id,
        enabled,
        len(slides),
        g.user.username,
    )
    flash("Widget settings saved.", "success")
    return redirect(
        url_for(".competition_page", competition_id=competition_id), code=303
    )


def export_competition_csv(competition_id: int) -> Response:
    competition = get_competition(competition_id)
    if competition is None:
        flash("This competition does not exist.", "error")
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
            "Group",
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
                    entry.get("shooter_number"),
                    safe_cell(entry.get("shooter_name") or ""),
                    safe_cell(entry.get("group_name") or ""),
                    f'{entry["result_score"]} ({entry["result_score_base100"]})',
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
        flash("This competition does not exist.", "error")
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
        "/competition/<int:competition_id>/programs/<int:programm_id>/group",
        view_func=assign_competition_program_group,
        methods=["POST"],
    )
    routes.add_url_rule(
        "/competition/<int:competition_id>/programs/<int:programm_id>/score",
        view_func=correct_competition_program_score,
        methods=["POST"],
    )
    routes.add_url_rule(
        "/competition/<int:competition_id>/widget",
        view_func=save_competition_widget_route,
        methods=["POST"],
    )
    routes.add_url_rule(
        "/competition/<int:competition_id>/export.csv",
        view_func=export_competition_csv,
    )
    routes.add_url_rule(
        "/competition/<int:competition_id>/print", view_func=print_competition
    )
