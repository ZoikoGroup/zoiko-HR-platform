"""The Copilot's company-wide people list ("List all employees") answers from the database, sorted by name.
Found by the accuracy evaluation (2026-12-22): it sorted by Employee.full_name, a Python property, and every request failed."""
from app.modules.assistant.adapters.zoiko_hr import data_answers


def test_the_roster_lists_this_organizations_active_people_sorted_by_name(world):
    answer = data_answers.employee_roster(world.db, 1)
    names = [line[2:].split(" (")[0] for line in answer.text.splitlines() if line.startswith("- ")]
    assert names and names == sorted(names, key=lambda n: tuple(n.split(" ", 1)))
    assert "Rowan Bee" not in answer.text and "Bailey Admin" not in answer.text      # the other organization's people
    assert answer.text.startswith("There are ")
