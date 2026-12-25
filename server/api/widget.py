"""Public API endpoints for the active competition display widget."""

from datetime import datetime, timezone

from flask import Blueprint, jsonify, url_for

from database.competition import (
    get_active_competition_id,
    get_competition,
    list_competition_categories,
    list_competition_programs,
)
from database.widget import get_competition_widget
from server.competition_rankings import competition_rankings

api_widget = Blueprint("api_widget", __name__)


@api_widget.get("/current")
def current_widget():
    """Return the active competition's slideshow configuration."""
    competition_id = get_active_competition_id()
    server_time_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    if competition_id is None:
        return jsonify(
            {
                "enabled": False,
                "delay_seconds": 10,
                "slides": [],
                "server_time_ms": server_time_ms,
            }
        )

    widget = get_competition_widget(competition_id)
    slides = [
        {
            "id": slide["id"],
            "type": slide["type"],
            "category_id": slide["category_id"],
            "content": slide["content"],
            "image_url": (
                url_for("static", filename=slide["image_path"])
                if slide["image_path"]
                else None
            ),
        }
        for slide in widget["slides"]
    ]
    return jsonify(
        {
            "enabled": widget["enabled"] and bool(slides),
            "delay_seconds": widget["delay_seconds"],
            "slides": slides,
            "server_time_ms": server_time_ms,
        }
    )


@api_widget.get("/leaderboard/<int:category_id>")
def category_leaderboard(category_id: int):
    """Return the latest official top-five standings for a configured category."""
    competition_id = get_active_competition_id()
    if competition_id is None:
        return jsonify({"message": "No active competition."}), 404

    widget = get_competition_widget(competition_id)
    if not widget["enabled"] or not any(
        slide["type"] == "leaderboard" and slide["category_id"] == category_id
        for slide in widget["slides"]
    ):
        return jsonify({"message": "This leaderboard is not configured."}), 404

    competition = get_competition(competition_id)
    categories = [
        category
        for category in list_competition_categories(competition_id)
        if category["id"] == category_id
    ]
    if competition is None or not categories:
        return jsonify({"message": "The category does not exist."}), 404

    rankings = competition_rankings(
        competition, categories, list_competition_programs(competition_id)
    )
    entries = [
        {
            "place": entry["place"],
            "name": (
                entry.get("group_name")
                or entry.get("shooter_name")
                or (
                    f"Shooter #{entry['shooter_number']}"
                    if entry.get("shooter_number") is not None
                    else "Unknown shooter"
                )
            ),
            "members": [
                member.get("shooter_name")
                or (
                    f"Shooter #{member['shooter_number']}"
                    if member.get("shooter_number") is not None
                    else "Unknown shooter"
                )
                for member in entry.get("members", [])
            ],
            "score": entry["result_score"],
            "score_base100": entry["result_score_base100"],
        }
        for entry in rankings[0]["entries"][:5]
    ]
    return jsonify(
        {
            "category": categories[0]["name"],
            "category_type": categories[0]["category_type"],
            "entries": entries,
        }
    )
