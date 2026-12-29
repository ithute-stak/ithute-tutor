"""Exercise the room conflict query against an isolated, in-memory schedule."""
import sqlite3
from datetime import date
from types import SimpleNamespace
from unittest import TestCase

from fastapi import HTTPException
from routes.rooms import conflicts


class Schedule:
    def __init__(self):
        self.db = sqlite3.connect(":memory:")
        self.db.executescript("""
            CREATE TABLE school_rooms (school_id, id, label_key);
            CREATE TABLE room_bookings (school_id, id, room, day, starts, ends, teacher, classroom);
            INSERT INTO school_rooms VALUES (1, 7, 'lab a'), (2, 7, 'library');
            INSERT INTO room_bookings VALUES
                (1, 11, 7, '2027-01-04', '09:00', '10:00', 5, 8),
                (2, 12, 7, '2027-01-04', '10:00', '11:00', 5, 8);
        """)

    def execute(self, statement, params):
        for identity, day, teacher, classroom, label in self.db.execute(str(statement), params):
            yield SimpleNamespace(id=identity, day=date.fromisoformat(day), teacher=teacher,
                                  classroom=classroom, label_key=label)


class BookingConflicts(TestCase):
    def setUp(self):
        self.schedule = Schedule()
        self.addCleanup(self.schedule.db.close)

    def check_slot(self, start, end, room=" Lab   A ", assignment=None, ignore=None):
        monday = "2027-01-04"
        conflicts(self.schedule, 1, start, end, room, assignment, monday, monday, 1, ignore)

    def test_adjacent_intervals_and_other_school_do_not_block(self):
        self.check_slot("08:00", "09:00")
        self.check_slot("10:00", "11:00", "Library", SimpleNamespace(teacher_id=5, class_id=8))

    def test_partial_and_enclosing_overlaps(self):
        for start, end in [("08:59", "09:01"), ("09:59", "10:01"), ("08:00", "11:00")]:
            with self.subTest(start=start), self.assertRaises(HTTPException) as error:
                self.check_slot(start, end)
            self.assertEqual(error.exception.status_code, 409)

    def test_edit_excludes_only_its_own_reservation(self):
        self.check_slot("09:15", "09:30", ignore=11)
        with self.assertRaises(HTTPException):
            self.check_slot("09:15", "09:30", ignore=12)

    def test_shared_teacher_or_class_blocks_another_room(self):
        for teacher, classroom in [(5, 9), (6, 8)]:
            with self.subTest(teacher=teacher), self.assertRaises(HTTPException):
                self.check_slot("09:15", "09:30", "Hall",
                                SimpleNamespace(teacher_id=teacher, class_id=classroom))
        self.check_slot("09:15", "09:30", "Hall", SimpleNamespace(teacher_id=6, class_id=9))
