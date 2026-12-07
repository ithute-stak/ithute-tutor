"""Transparent, provisional campus demand scoring; no fabricated site data."""
from collections import Counter
from routes.market_research_schema import CAMPUSES

BUDGET_MINIMUM = {"under200": 0, "200-399": 200, "400-599": 400, "600-999": 600, "1000+": 1000}
MIN_SAMPLE = 20

def rank_campuses(rows, demand_weight=30, readiness_weight=25, affordability_weight=20, fee=400):
    weights = (demand_weight, readiness_weight, affordability_weight)
    if any(w < 0 for w in weights) or not sum(weights):
        raise ValueError("Positive combined weight required")
    campuses = {name: [] for name in CAMPUSES if name not in ("Other", "Not applicable")}
    districts = Counter()
    unspecified = 0
    for row in rows:
        districts[row["district"]] += 1
        if row["mode"] == "online":
            continue
        if row["campus"] in campuses:
            campuses[row["campus"]].append(row)
        else:
            unspecified += 1
    total = sum(map(len, campuses.values()))
    ranking = []
    for name, responses in campuses.items():
        n = len(responses)
        ready = sum(r["readiness"] == "ready" for r in responses)
        affordable = sum(BUDGET_MINIMUM.get(r["budget"], -1) >= fee for r in responses)
        known = sum(r["budget"] in BUDGET_MINIMUM for r in responses)
        demand = 100 * n / total if total else 0
        readiness = 100 * ready / n if n else 0
        affordability = 100 * affordable / n if n else 0
        score = sum(w * v for w,v in zip(weights, (demand, readiness, affordability))) / sum(weights) if n else None
        ranking.append({"campus": name, "responses": n, "ready": ready, "affordable": affordable, "known_budget": known, "demand": round(demand, 2), "readiness": round(readiness, 2), "affordability": round(affordability, 2), "score": round(score, 2) if score is not None else None, "sample_sufficient": n >= MIN_SAMPLE})
    ranking.sort(key=lambda r: (r["score"] is None, -(r["score"] or 0), -r["responses"], r["campus"]))
    eligible = [r for r in ranking if r["sample_sufficient"]]
    # Only recommend a shortlist, not a lease: transport and costs are not measured.
    return {"ranking": ranking, "districts": dict(districts), "physical_responses": total, "unspecified_campus": unspecified, "minimum_sample": MIN_SAMPLE, "fee": fee, "weights": dict(zip(("demand","readiness","affordability"), weights)), "shortlist": [r["campus"] for r in eligible if r["score"] == eligible[0]["score"]] if eligible else [], "missing_factors": ["Transport accessibility", "Operating costs"], "provisional": True}
