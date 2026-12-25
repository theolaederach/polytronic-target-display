import datetime
import json
import os

from dotenv import load_dotenv
from flask import Blueprint, render_template

import database.reader as r

load_dotenv()
try:
    numberOfTarget = int(os.getenv("NumberOfTarget", "5"))
except TypeError:
    numberOfTarget = 5

routes = Blueprint("default_routes", __name__, template_folder="templates")

from database.connection import execute_request


def get_best_results():
    """Return list of best shooters for today with average score per weapon/category."""
    today = datetime.date.today().strftime("%Y-%m-%d")
    query = (
        "SELECT s.shooter_number, COALESCE(w.abbreviation, 'Undefined'), p.target_type, "
        "AVG(sh.score_base10) AS avg_score, AVG(sh.score_base100) AS avg_score_base100 "
        "FROM shots sh "
        "JOIN series se ON sh.series_id = se.id "
        "JOIN programm p ON se.programm_id = p.id "
        "JOIN shooters s ON p.shooters_id = s.id "
        "LEFT JOIN weapons w ON p.weapon_id = w.id "
        "WHERE p.date = ? "
        "GROUP BY s.id, w.id, p.target_type "
        "ORDER BY avg_score DESC "
        "LIMIT 5"
    )
    rows = execute_request(query, (today,))
    results = []
    for row in rows:
        shooter_number, weapon, category, avg_score, avg_score_base100 = row
        results.append(
            {
                "shooter": shooter_number,
                "weapon": weapon,
                "category": category,
                "score": round(avg_score, 2) if avg_score is not None else 0,
                "score_base100": (
                    round(avg_score_base100, 2)
                    if avg_score_base100 is not None
                    else 0
                ),
            }
        )
    return results


@routes.route("/")
def home():
    try:
        with open("weather.json", "r") as json_file:
            weather_data = json.load(json_file)
    except FileNotFoundError:
        weather_data = {}
    chart_data = {
        "programm_counter": r.getProgrammCountByTarget(),
        "weapons_charts": r.getWeaponsRatio(),
    }
    best_results = get_best_results()
    return render_template(
        "home.html", weather=weather_data, charts=chart_data, best_results=best_results
    )


@routes.route("/target")
def target():
    return render_template("target.html", target_number=numberOfTarget)


@routes.route("/target/fullscreen")
def target_fs():
    return render_template("target_fs.html", target_number=5)


@routes.route("/credits")
def credits():
    return render_template("credits.html")


@routes.route("/login")
def login():
    return render_template("admin/login.html")


# @routes.route("/test")
# def test():
#    return render_template("test.html")
