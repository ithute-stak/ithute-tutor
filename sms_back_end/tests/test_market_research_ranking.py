import unittest
from routes.market_research_ranking import rank_campuses

def row(campus="Hlotse", district="Leribe", mode="hybrid", readiness="ready", budget="400-599"):
    return dict(campus=campus, district=district, mode=mode, readiness=readiness, budget=budget)

class RankingTests(unittest.TestCase):
    def test_no_data(self):
        result = rank_campuses([])
        self.assertEqual(result["shortlist"], [])
        self.assertTrue(all(r["score"] is None for r in result["ranking"]))
    def test_real_demand_only(self):
        result = rank_campuses([row()] * 20 + [row("Maseru", "Maseru", readiness="later", budget="unsure")] * 5 + [row("Not applicable", mode="online")] * 100)
        self.assertEqual(result["physical_responses"], 25)
        self.assertEqual(result["shortlist"], ["Hlotse"])
        self.assertEqual(result["ranking"][0]["affordability"], 100)
    def test_small_sample_and_conservative_budget(self):
        result = rank_campuses([row(budget="200-399"), row(budget="unsure")], fee=300)
        self.assertEqual(result["shortlist"], [])
        self.assertEqual(result["ranking"][0]["affordable"], 0)
        self.assertEqual(result["ranking"][0]["known_budget"], 1)
    def test_zero_weights(self):
        with self.assertRaises(ValueError):
            rank_campuses([], 0, 0, 0)
