import unittest
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

from fastapi import HTTPException
from routes.admissions import AdmissionCreate, create_application, validate_admission_transition


class AdmissionFoundationTests(unittest.TestCase):
    def test_review_transitions(self):
        for source, target in [("submitted", "accepted"), ("accepted", "under_review"),
                               ("under_review", "rejected"), ("waitlisted", "accepted")]:
            validate_admission_transition(source, target)

    def test_no_false_enrolment(self):
        for source, target in [("accepted", "enrolled"), ("rejected", "accepted"),
                               ("enrolled", "rejected")]:
            with self.assertRaises(HTTPException) as error:
                validate_admission_transition(source, target)
            self.assertEqual(error.exception.status_code, 409)

    def test_future_birth_date_rejected(self):
        db = MagicMock()
        payload = AdmissionCreate(applicant_first_name="Test", applicant_last_name="Applicant",
                                  guardian_name="Guardian", date_of_birth=date.today()+timedelta(days=1))
        with self.assertRaises(HTTPException) as error:
            create_application(payload, db, SimpleNamespace(school_id=uuid4()))
        self.assertEqual(error.exception.status_code, 422)
        db.add.assert_not_called()

    def test_unoffered_class_rejected(self):
        db = MagicMock()
        db.query.return_value.join.return_value.filter.return_value.filter.return_value.first.return_value = None
        payload = AdmissionCreate(applicant_first_name="Test", applicant_last_name="Applicant",
                                  guardian_name="Guardian", desired_class_id=uuid4())
        with self.assertRaises(HTTPException) as error:
            create_application(payload, db, SimpleNamespace(school_id=uuid4()))
        self.assertEqual(error.exception.status_code, 422)
        db.add.assert_not_called()

    def test_link_requires_accepted_application(self):
        from routes.admissions import AdmissionStudentLink, link_enrolled_student
        db = MagicMock()
        db.query.return_value.filter.return_value.with_for_update.return_value.first.return_value = SimpleNamespace(status="submitted", enrolled_student_id=None)
        with self.assertRaises(HTTPException) as error:
            link_enrolled_student(uuid4(), AdmissionStudentLink(student_id=uuid4()), db, SimpleNamespace(school_id=uuid4()))
        self.assertEqual(error.exception.status_code, 409)
        db.commit.assert_not_called()

    def test_link_rejects_student_outside_active_school(self):
        from routes.admissions import AdmissionStudentLink, link_enrolled_student
        db = MagicMock()
        db.query.return_value.filter.return_value.with_for_update.return_value.first.return_value = SimpleNamespace(status="accepted", enrolled_student_id=None)
        db.query.return_value.join.return_value.filter.return_value.with_for_update.return_value.first.return_value = None
        with self.assertRaises(HTTPException) as error:
            link_enrolled_student(uuid4(), AdmissionStudentLink(student_id=uuid4()), db, SimpleNamespace(school_id=uuid4()))
        self.assertEqual(error.exception.status_code, 404)
        db.commit.assert_not_called()
