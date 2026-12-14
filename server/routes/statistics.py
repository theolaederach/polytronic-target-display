from flask import Blueprint, render_template

import database.reader as r

routes = Blueprint("statistics", __name__, template_folder="templates")


@routes.route("/")
@routes.route("/<int:shooter_id>/<string:date>")
def getStatistics(shooter_id=None, date=None):
    if shooter_id and date:
        shooter_profile = r.get_shooter(shooter_id)
        shooter_name = (
            shooter_profile.name
            if shooter_profile is not None and shooter_profile.name
            else ""
        )
        data_shots = {
            "shooter_id": shooter_id,
            "date": date,
            "shooter_number": shooter_profile.number if shooter_profile else None,
            "shooter_name": shooter_name,
            "shooter_profile": shooter_profile,
            "shots": r.getAllShots(int(shooter_id), date),
            "programm": r.getAllProgramm(int(shooter_id), date),
        }
    else:
        data_shots = None
    return render_template("statistics.html", data=data_shots)


@routes.route("/programm/")
@routes.route("/programm/<int:programm_id>")
def getProgramm(programm_id=None):
    if programm_id:
        series = []
        for id in r.getAllSeriesIdByProgrammId(programm_id):
            series.append(r.getShotsBySeriesId(id))

        data = {"programm": r.getProgrammById(programm_id), "series": series}
    else:
        data = None
    return render_template("programm.html", data=data)
