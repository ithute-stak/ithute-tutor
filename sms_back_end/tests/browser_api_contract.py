"""Disposable CI check of the actual app without starting workers or using a network."""
import asyncio
import hashlib
from importlib.metadata import version
import json
import os
import sys
from urllib.parse import urlsplit


def guard(event, args):
    if event in {"socket.connect", "socket.getaddrinfo"}:
        raise RuntimeError("The API contract check must stay in process")


def fingerprint(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


async def verify():
    import httpx
    from main import app

    for package in ("fastapi", "starlette", "anyio", "opentelemetry-api", "httpx"):
        print("Dependency check", package, version(package))

    # ASGITransport does not enter the lifespan. No workers or application data.
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1",
                                 trust_env=False, timeout=4) as client:
        response = await client.get("/healthz")
        assert response.status_code == 200 and response.json()["service"] == "ithute-tutor"
        for path in ("/admissions/public/", "/admissions/assisted/", "/admissions/file/"):
            response = await client.post(path + "fixture", content=b"",
                                         headers={"content-length": str(9 * 1024 * 1024 + 1)})
            assert response.status_code == 413

    spec = app.openapi()
    assert spec.get("components", {}).get("schemas"), "Missing API schemas"
    paths = spec["paths"]
    export = paths["/learner-leave/sheet/export"]["post"]
    assert "text/csv" in export["responses"]["200"]["content"]
    assert any(p["in"] == "header" and p["name"].lower() == "x-tutor-expected-actor" and p["required"]
               for p in export["parameters"])
    from routes.learner_leave import _sheet_csv
    import csv
    from io import StringIO
    fixture = dict(detail=False, dates=[], rows=[
        dict(name=name, present=1, late=0, absent=0, excused=0, days={"private":"absent"}, id="private")
        for name in ['\t =1+1','+1','-2',' @record','＝sample','Mpho, "A"\nTest']])
    rows = list(csv.reader(StringIO(_sheet_csv(fixture).decode("utf-8-sig"))))
    assert len(rows) == 7 and all(len(row)==5 for row in rows)
    assert [row[0] for row in rows[1:]] == ["'=1+1","'+1","'-2","'@record","'＝sample",'Mpho, "A" Test']
    print("PASS monthly CSV required actor, identifiers excluded, formula prefixes and quoted names")

    required = {
        "/rooms": {"get"},
        "/rooms/booking": {"put"},
        "/workspace/register": {"get"},
        "/workspace/register/{room}/attendance": {"post"},
        "/operations/boarding/stays/{key}": {"post"},
        "/operations/boarding": {"get"},
        "/operations/boarding/access": {"get"},
        "/admissions/assisted/{school_id}": {"post"},
        "/admissions/file/{aid}/{fid}": {"get", "put", "post"},
        "/admissions/placement/{aid}": {"get", "post"},
        "/admissions/placement/{aid}/renew": {"post"},
        "/portal/me": {"get"},
        "/portal/family/access": {"get"},
    }
    for path, methods in required.items():
        assert methods <= paths[path].keys(), path
    assert "201" in paths["/admissions/assisted/{school_id}"]["post"]["responses"]
    for endpoint in ("", "/room", "/booking", "/cancel", "/rules", "/skip", "/restore"):
        method = "get" if not endpoint else "post" if endpoint in ("/cancel", "/skip", "/restore") else "put"
        parameters = paths["/rooms" + endpoint][method]["parameters"]
        [actor] = [p for p in parameters if p["in"] == "header" and p["name"].lower() == "x-tutor-expected-actor"]
        assert not actor.get("required")
    print("PASS expected actor header on all seven room management operations")
    for endpoint, method in (("/workspace/register", "get"),
                             ("/operations/boarding", "get"), ("/operations/boarding/access", "get"),
                             ("/admissions/assisted/{school_id}", "post"),
                             ("/admissions/registers", "put"), ("/admissions/intake", "put"),
                             ("/admissions/intake", "get"), ("/admissions/applications", "get"),
                             ("/admissions/applications/page", "get"),
                             ("/admissions/applications/{application_id}", "get"),
                             ("/admissions/file/{aid}", "get"), ("/admissions/file/{aid}/{fid}", "get"),
                             ("/admissions/placement/{aid}", "get"),
                             ("/admissions/students/{student_id}/documents", "get"),
                             ("/admissions/students/{student_id}/documents", "post"),
                             ("/admissions/documents/{document_id}/review", "put"),
                             ("/learner-leave/rules", "get"), ("/learner-leave/rules", "put"),
                             ("/academic/report-cards/{student_id}/pdf", "get"),
                             ("/academic/report-cards/{student}/{term}/confirm", "post"),
                             ("/academic/report-cards/{student}/{term}/receipt", "get"),
                             ("/portal/family/{student_id}/statement.pdf", "get"),
                             ("/portal/family/{student_id}/invoices/{invoice_id}.pdf", "get"),
                             ("/portal/me", "get"), ("/portal/family/access", "get"),
                             ("/learner-leave/mine", "get"), ("/learner-leave/request", "post"),
                             ("/learner-leave/report", "get"), ("/learner-leave/sheet", "get"),
                             ("/school-classes/{school_class_id}/capacity", "patch"),
                             ("/academic/assignments", "get"), ("/academic/assignments", "post"),
                             ("/workspace/register/{room}", "get"),
                             ("/workspace/register/{room}/access", "get"),
                             ("/workspace/register/{room}/attendance", "post"),
                             ("/workspace/register/{room}/correct", "post"),
                             ("/workspace/register/{room}/move", "post"),
                             ("/lesson-register", "get"), ("/lesson-register", "post")):
        parameters = paths[endpoint][method]["parameters"]
        assert any(p["in"] == "header" and p["name"].lower() == "x-tutor-expected-actor"
                   and not p.get("required") for p in parameters)
    print("PASS boarding, admissions, roster, reports, daily correction, class move, capacity, assignment and lesson actor headers")
    # Updated clients bind each placement to the reviewer and renew only the
    # invitation they saw. Older clients can still omit the new headers.
    placement = "/admissions/placement/{aid}"
    for path, method in ((placement, "get"), (placement, "post"), (placement + "/renew", "post")):
        headers = {p["name"].lower(): p for p in paths[path][method]["parameters"] if p["in"] == "header"}
        expected = {"x-tutor-expected-reviewer": "uuid"}
        if path.endswith("/renew"):
            expected["x-tutor-invite-expires"] = "date-time"
        for name, fmt in expected.items():
            parameter = headers[name]
            assert not parameter.get("required"), (path, method, name)
            schema = parameter["schema"]
            assert any(t.get("format") == fmt for t in schema.get("anyOf", [schema])), (path, name)
    print("PASS admission placement reviewer and renewal headers")
    # Inspect the specification only. Do not enable Community or send uploads.
    uploads = {
        "/admissions/public/{school_id}": "documents",
        "/admissions/assisted/{school_id}": "documents",
        "/admissions/file/{aid}/{fid}": "document",
        "/community/files": "file",
    }
    for path, field in uploads.items():
        content = paths[path]["post"]["requestBody"]["content"]
        ref = content["multipart/form-data"]["schema"]["$ref"]
        schema = spec["components"]["schemas"][ref.rsplit("/", 1)[-1]]
        assert field in schema["required"], path
        node = schema["properties"][field]
        if field == "documents":
            assert node["type"] == "array", path
            node = node["items"]
        assert node.get("format") == "binary", (path, node.get("format"))
    print("PASS binary multipart declarations", len(uploads))
    operations = {path: sorted(methods) for path, methods in paths.items()}
    print("API contract", len(paths), "paths", sum(map(len, operations.values())), "operations")
    for label, value in (("methods", operations), ("paths", paths), ("components", spec["components"]),
                         ("document", spec)):
        print("API contract", label, fingerprint(value))
    print("PASS in-process health and admission size guards")


if __name__ == "__main__":
    db = urlsplit(os.environ["DATABASE_URL"])
    if (not __debug__ or os.getenv("GITHUB_ACTIONS") != "true" or db.hostname != "127.0.0.1"
            or db.path != "/tutor_school_test"):
        raise RuntimeError("Requires the disposable school test configuration")
    sys.addaudithook(guard)
    asyncio.run(asyncio.wait_for(verify(), timeout=20))
