import unittest
from datetime import date

from server.competition_rankings import (
    competition_program_status,
    competition_rankings,
    duplicate_group_category_names,
)


class GroupCompetitionRankingsTests(unittest.TestCase):
    def setUp(self):
        self.competition = {"date": date(2026, 12, 22)}
        self.category = {
            "id": 4,
            "name": "Teams",
            "category_type": "group",
            "min_age": 18,
            "max_age": 40,
            "weapon_id": None,
        }

    def make_program(
        self,
        program_id,
        shooter_id,
        group_id,
        score,
        *,
        status="included",
        score_override=None,
        weapon_id=82,
    ):
        return {
            "id": program_id,
            "shooter_name": f"Shooter {shooter_id}",
            "shooter_number": shooter_id,
            "status": status,
            "override_category_id": None,
            "shooter_id": shooter_id,
            "group_id": group_id,
            "group_name": f"Group {group_id}",
            "score_base10": score,
            "score_override": score_override,
            "weapon_id": weapon_id,
            "birthdate": None,
        }

    def test_group_total_uses_best_program_per_member(self):
        programs = [
            self.make_program(1, 10, 1, 80),
            self.make_program(2, 10, 1, 90),
            self.make_program(3, 11, 1, 70),
            self.make_program(4, 20, 2, 100),
            self.make_program(5, 21, 2, 30, status="pending"),
            self.make_program(6, 30, None, 1000),
        ]

        ranking = competition_rankings(
            self.competition, [self.category], programs
        )[0]

        self.assertEqual(
            [
                (entry["group_id"], entry["result_score"], entry["member_count"])
                for entry in ranking["entries"]
            ],
            [(1, 160, 2), (2, 100, 1)],
        )
        self.assertEqual(ranking["entries"][0]["result_score_base100"], 1600)
        self.assertEqual(
            [member["shooter_name"] for member in ranking["entries"][0]["members"]],
            ["Shooter 10", "Shooter 11"],
        )

    def test_group_category_ignores_age_and_honors_weapon_and_score_override(self):
        category = {**self.category, "weapon_id": 82}
        programs = [
            self.make_program(
                1, 10, 1, 20, score_override=95, weapon_id=82
            ),
            self.make_program(2, 11, 1, 80, weapon_id=84),
        ]

        ranking = competition_rankings(
            self.competition, [category], programs
        )[0]

        self.assertEqual(len(ranking["entries"]), 1)
        self.assertEqual(ranking["entries"][0]["result_score"], 95)

    def test_individual_category_keeps_best_score_per_shooter(self):
        category = {
            **self.category,
            "category_type": "individual",
            "min_age": None,
            "max_age": None,
        }
        programs = [
            self.make_program(1, 10, 1, 80),
            self.make_program(2, 10, 1, 90),
        ]

        ranking = competition_rankings(
            self.competition, [category], programs
        )[0]

        self.assertEqual(len(ranking["entries"]), 1)
        self.assertEqual(ranking["entries"][0]["result_score"], 90)

    def test_matching_manual_category_is_included(self):
        category = {
            **self.category,
            "weapon_id": 82,
        }
        program = self.make_program(1, 10, 1, 80, weapon_id=82)

        status = competition_program_status(
            program, [category], self.competition["date"], category["id"]
        )

        self.assertEqual(status, "included")

    def test_matching_automatic_category_is_included(self):
        category = {
            **self.category,
            "weapon_id": 82,
        }
        program = self.make_program(1, 10, 1, 80, weapon_id=82)

        status = competition_program_status(
            program, [category], self.competition["date"]
        )

        self.assertEqual(status, "included")

    def test_forced_nonmatching_manual_category_is_an_exception(self):
        category = {
            **self.category,
            "weapon_id": 84,
        }
        program = self.make_program(1, 10, 1, 80, weapon_id=82)

        status = competition_program_status(
            program, [category], self.competition["date"], category["id"]
        )

        self.assertEqual(status, "exception")

    def test_no_automatic_category_match_is_an_exception(self):
        category = {
            **self.category,
            "weapon_id": 84,
        }
        program = self.make_program(1, 10, 1, 80, weapon_id=82)

        status = competition_program_status(
            program, [category], self.competition["date"]
        )

        self.assertEqual(status, "exception")

    def test_duplicate_group_category_entry_is_detected(self):
        category = {**self.category, "weapon_id": 82}
        program = self.make_program(2, 10, 1, 80, weapon_id=82)
        existing = self.make_program(1, 10, 1, 90, weapon_id=82)

        duplicates = duplicate_group_category_names(
            program,
            1,
            [category],
            [{**existing, "status": "included"}],
            self.competition["date"],
        )

        self.assertEqual(duplicates, ["Teams"])

    def test_same_shooter_in_another_category_is_not_a_duplicate(self):
        category = {**self.category, "weapon_id": 82}
        program = self.make_program(2, 10, 1, 80, weapon_id=84)
        existing = self.make_program(1, 10, 1, 90, weapon_id=82)

        duplicates = duplicate_group_category_names(
            program,
            1,
            [category],
            [{**existing, "status": "included"}],
            self.competition["date"],
        )

        self.assertEqual(duplicates, [])


if __name__ == "__main__":
    unittest.main()
