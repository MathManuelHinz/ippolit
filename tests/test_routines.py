"""Tests of the routine tasks: made on their day, expired with a 0 when the next one comes, counters follow.

Both databases are in memory. Run: .venv/bin/python -m unittest discover -s tests -v
"""

import os
import sys
import tempfile
import unittest
from datetime import date, datetime

if "ippolit" not in sys.modules:  # settings are read on import; another test module may have done it
    TMP = tempfile.mkdtemp(prefix="ippolit-test-")
    for name in ("DB", "TS", "KOVAAKS", "PLEOS", "MIELE", "BAMBU", "MOVA", "NOTES", "TASKS", "FOOD", "SYMPTOMS", "ZIGBEE"):
        os.environ[f"IPPOLIT_{name}_URL"] = f"sqlite:///{TMP}/{name.lower()}.db"
    os.chdir(TMP)  # no .env of the real installation

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from ippolit.models import Base, DataKind, DataType, Task, TaskEntry, TasksBase  # noqa: E402
from ippolit.services.routine_service import Routine, RoutineService  # noqa: E402
from ippolit.day import current_day  # noqa: E402
from ippolit.services.task_service import TaskService, is_overdue, routine_today  # noqa: E402

ROUTINES = [Routine("plants", "Water plants", "daily"), Routine("tidy", "Tidy up", "daily"),
            Routine("vacuum", "Vacuum", "saturday"), Routine("bins", "Bins out", "monday")]
# Fri 25 Dec 2026; Sat 26 Dec
FRI = date(2026, 12, 25)


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute)


class RoutineTest(unittest.TestCase):
    def setUp(self):
        main, tasks = create_engine("sqlite://"), create_engine("sqlite://")
        Base.metadata.create_all(main)
        TasksBase.metadata.create_all(tasks)
        self.db = sessionmaker(bind=main)()
        self.tasks_db = sessionmaker(bind=tasks)()
        self.db.add(DataType(name="plants", data_kind=DataKind.BOOLEAN))  # an existing counter
        self.db.commit()
        self.service = RoutineService(self.tasks_db, self.db, ROUTINES)
        self.changes = self.service.ensure_counters()

    def tearDown(self):
        self.db.close()
        self.tasks_db.close()

    def open_tasks(self):
        return sorted((t.routine, t.routine_day) for t in self.tasks_db.query(Task).filter(Task.completed_date.is_(None)))

    def counter(self, name, day):
        dt = self.db.query(DataType).filter(DataType.name == name).one()
        entry = self.db.query(TaskEntry).filter(TaskEntry.data_type_id == dt.id, TaskEntry.date == day).first()
        return None if entry is None else entry.completed

    def tick(self, counter, on):
        task = self.service.open_task(counter)
        before = task.completed_date
        task = TaskService(self.tasks_db).complete(task.id, on)
        self.service.completion_changed(task, before)
        return task

    def test_counters_created(self):
        self.assertEqual(sorted(self.changes), ["created bins", "created tidy", "created vacuum"])
        names = {n for (n,) in self.db.query(DataType.name)}
        self.assertEqual(names, {"plants", "tidy", "vacuum", "bins"})
        self.assertEqual(self.service.ensure_counters(), [])  # nothing more to do

    def test_day_starts_at_four(self):
        self.assertEqual(current_day(at(26, 3, 59)), FRI)
        self.assertEqual(current_day(at(26, 4, 0)), date(2026, 12, 26))
        self.assertEqual(routine_today(at(26, 3, 59)), FRI)  # the old name, kept for callers

    def test_not_overdue_before_four(self):
        self.service.run(at(25, 10))
        task = self.service.open_task("tidy")
        self.assertFalse(is_overdue(task, current_day(at(26, 2))))  # 02:00: still its day
        self.assertTrue(is_overdue(task, current_day(at(26, 5))))

    def test_created_on_their_day(self):
        out = self.service.run(at(25, 10))
        self.assertEqual(self.open_tasks(), [("bins", date(2026, 12, 21)), ("plants", FRI), ("tidy", FRI),
                                             ("vacuum", date(2026, 12, 19))])
        self.assertEqual(len(out["created"]), 4)
        vacuum = self.service.open_task("vacuum")
        self.assertEqual((vacuum.planned_date, vacuum.due_date), (date(2026, 12, 19), date(2026, 12, 25)))
        self.assertEqual([t.name for t in vacuum.tags], ["routine"])
        self.assertEqual(self.service.run(at(25, 11)), {"created": [], "expired": []})  # no repeats

    def test_ticked_before_the_task_came_starts_done(self):
        self.service.set_counter("plants", FRI, True)  # e.g. by an NFC tag this morning
        self.service.run(at(25, 10))
        self.assertIsNone(self.service.open_task("plants"))
        self.assertEqual(self.tasks_db.query(Task).filter(Task.routine == "plants").one().completed_date, FRI)

    def test_undone_expire_with_zero_done_stay(self):
        self.service.run(at(25, 10))
        self.tick("plants", FRI)
        self.assertTrue(self.counter("plants", FRI))
        self.service.run(at(26, 3, 30))  # still Friday
        self.assertIn(("tidy", FRI), self.open_tasks())
        out = self.service.run(at(26, 4, 1))  # Saturday: new day, new vacuum week
        self.assertEqual(sorted(out["expired"]), ["tidy 2026-12-25", "vacuum 2026-12-19"])
        self.assertFalse(self.counter("tidy", FRI))  # 0 for the undone day
        self.assertFalse(self.counter("vacuum", date(2026, 12, 19)))
        self.assertTrue(self.counter("plants", FRI))  # done stays done
        self.assertEqual(self.tasks_db.query(Task).filter(Task.routine == "plants").count(), 2)  # done one kept
        self.assertEqual(self.open_tasks(), [("bins", date(2026, 12, 21)), ("plants", date(2026, 12, 26)),
                                             ("tidy", date(2026, 12, 26)), ("vacuum", date(2026, 12, 26))])

    def test_weekly_counts_on_the_day_done(self):
        self.service.run(at(26, 10))
        self.tick("vacuum", date(2026, 12, 29))  # done on Tuesday
        self.assertTrue(self.counter("vacuum", date(2026, 12, 29)))
        self.assertIsNone(self.counter("vacuum", date(2026, 12, 26)))
        self.service.run(at(2, 10).replace(year=2027, month=1))  # next Saturday: nothing expires
        self.assertIsNone(self.counter("vacuum", date(2026, 12, 26)))
        self.assertEqual(self.service.open_task("vacuum").routine_day, date(2027, 1, 2))

    def test_reopen_removes_the_yes(self):
        self.service.run(at(25, 10))
        task = self.tick("tidy", FRI)
        task = TaskService(self.tasks_db).reopen(task.id)
        self.service.completion_changed(task, FRI)
        self.assertFalse(self.counter("tidy", FRI))
        self.assertEqual(self.service.open_task("tidy").id, task.id)

    def test_done_routines_hidden_whatever_the_filter(self):
        self.service.run(at(25, 10))
        self.tick("plants", FRI)
        TaskService(self.tasks_db).create("Tax return", completed_date=FRI)
        titles = lambda **kw: sorted(t.title for t in TaskService(self.tasks_db).search(**kw))  # noqa: E731
        self.assertIn("Water plants", titles(status="all"))
        self.assertEqual(titles(status="done", hide_done_routines=True), ["Tax return"])
        self.assertNotIn("Water plants", titles(status="all", hide_done_routines=True))
        self.assertIn("Tidy up", titles(status="open", hide_done_routines=True))  # open ones still show


if __name__ == "__main__":
    unittest.main()
