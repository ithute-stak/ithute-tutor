import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

from fastapi import HTTPException
from routes.admissions import get_application, page_applications


class AdmissionReviewTests(unittest.TestCase):
    def test_missing_or_outside_school_is_not_found(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        with self.assertRaises(HTTPException) as error:
            get_application(uuid4(), db, SimpleNamespace(school_id=uuid4()))
        self.assertEqual(error.exception.status_code, 404)

    def test_review_queue_paginates_filtered_query(self):
        db = MagicMock()
        query = db.query.return_value.filter.return_value.filter.return_value
        query.count.return_value = 65
        items = [SimpleNamespace(id=uuid4())]
        query.order_by.return_value.offset.return_value.limit.return_value.all.return_value = items
        result = page_applications("submitted", 50, 15, db, SimpleNamespace(school_id=uuid4()))
        self.assertEqual(result, {"items": items, "total": 65, "offset": 50, "limit": 15})
        query.order_by.return_value.offset.assert_called_once_with(50)
        query.order_by.return_value.offset.return_value.limit.assert_called_once_with(15)
