import unittest
from uuid import uuid4
from pydantic import ValidationError
from routes.public_registration import RegistrationApplication


class RegistrationTests(unittest.TestCase):
    def test_valid_application(self):
        data = dict(intake_id=uuid4(), first_name=" Test ", last_name="Applicant",
                    phone="+26650000000", adult=True, consent=True)
        self.assertEqual(RegistrationApplication(**data).first_name, "Test")

    def test_requires_adult_and_consent(self):
        data = dict(intake_id=uuid4(), first_name="Test", last_name="Applicant",
                    phone="+26650000000", adult=True, consent=True)
        for key in ("adult", "consent"):
            with self.assertRaises(ValidationError):
                RegistrationApplication(**{**data, key: False})

    def test_rejects_extra_fields(self):
        with self.assertRaises(ValidationError):
            RegistrationApplication(intake_id=uuid4(), first_name="Test",
                last_name="Applicant", phone="+26650000000", adult=True,
                consent=True, status="accepted")
