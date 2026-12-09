import unittest
from pydantic import ValidationError
from routes.registration_admin import IntakeEdit


class IntakeTests(unittest.TestCase):
    def test_closed_by_default(self):
        self.assertFalse(IntakeEdit(course_key="AI", label="First intake").applications_open)

    def test_open_requires_complete_configuration(self):
        with self.assertRaises(ValidationError):
            IntakeEdit(course_key="AI", label="First intake", applications_open=True)

    def test_open_with_configuration(self):
        intake = IntakeEdit(course_key="AI", label="First intake", applications_open=True,
            capacity=30, tuition_maloti="500.00",
            opens_at="2027-01-01T08:00:00+02:00", closes_at="2027-02-01T08:00:00+02:00")
        self.assertTrue(intake.applications_open)

    def test_reversed_dates_rejected(self):
        with self.assertRaises(ValidationError):
            IntakeEdit(course_key="AI", label="First intake",
                opens_at="2027-02-01T08:00:00+02:00", closes_at="2027-01-01T08:00:00+02:00")
