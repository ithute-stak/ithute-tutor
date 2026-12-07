import unittest
from routes.market_research_schema import Survey, aggregate
from pydantic import ValidationError

def response(**overrides):
    return dict(district="Leribe", town="Hlotse", campus="Hlotse", courses=["AI", "Programming"], mode="hybrid", budget="200-399", schedule="weekend", device="phone", internet="limited", readiness="ready", consent=True) | overrides

class ResearchTests(unittest.TestCase):
    def test_consent_required(self):
        with self.assertRaises(ValidationError):
            Survey(**response(consent=False))
    def test_online_not_counted_as_campus_demand(self):
        report = aggregate([response(), response(mode="online", campus="Not applicable")])
        self.assertEqual(report["total"], 2)
        self.assertEqual(report["campus"], {"Hlotse": 1})
        self.assertEqual(report["ready_campus"], {"Hlotse": 1})
        self.assertEqual(report["courses"]["AI"], 2)
    def test_empty(self):
        self.assertEqual(aggregate([])["total"], 0)
