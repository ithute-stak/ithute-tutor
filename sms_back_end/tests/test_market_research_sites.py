import unittest
from routes.market_research_sites import feasibility

class SiteTests(unittest.TestCase):
    def test_round_up(self):
        result = feasibility(dict(monthly_rent=3000, monthly_other_cost=1000, capacity=10), 300)
        self.assertEqual(result["break_even_students"], 14)
        self.assertFalse(result["capacity_sufficient"])
    def test_zero_cost(self):
        self.assertEqual(feasibility(dict(monthly_rent=0, monthly_other_cost=0, capacity=1), 200)["break_even_students"], 0)
