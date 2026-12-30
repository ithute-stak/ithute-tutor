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


def report_changes(before, after):
    """Print changed schema keys only. Never print field defaults or example data."""
    def walk(old, new, path):
        if old == new:
            return
        if isinstance(old, dict) and isinstance(new, dict):
            for key in sorted(old.keys() | new.keys()):
                child = path + "/" + key
                if key not in old:
                    yield "added", child
                elif key not in new:
                    yield "removed", child
                else:
                    yield from walk(old[key], new[key], child)
        elif isinstance(old, list) and isinstance(new, list) and sorted(map(fingerprint, old)) == sorted(map(fingerprint, new)):
            yield "reordered", path
        else:
            yield "changed", path

    changes = list(walk(before, after, ""))
    print("API contract differences", len(changes))
    for kind, path in changes[:40]:
        print("API contract", kind, path[:180])
    assert before["paths"] == after["paths"], "API operation descriptions changed"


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
    required = {
        "/rooms/booking": {"put"},
        "/workspace/register": {"get"},
        "/workspace/register/{room}/attendance": {"post"},
        "/operations/boarding/stays/{key}": {"post"},
        "/operations/boarding": {"get"},
        "/admissions/assisted/{school_id}": {"post"},
        "/admissions/file/{aid}/{fid}": {"get", "put", "post"},
        "/portal/me": {"get"},
    }
    for path, methods in required.items():
        assert methods <= paths[path].keys(), path
    assert "201" in paths["/admissions/assisted/{school_id}"]["post"]["responses"]
    operations = {path: sorted(methods) for path, methods in paths.items()}
    print("API contract", len(paths), "paths", sum(map(len, operations.values())), "operations")
    for label, value in (("methods", operations), ("paths", paths), ("components", spec["components"]),
                         ("document", spec)):
        print("API contract", label, fingerprint(value))
    print("PASS in-process health and admission size guards")
    # Optional offline comparison with an earlier framework in the same CI job.
    if sys.argv[1:]:
        from pathlib import Path
        directory = Path(os.environ["TUTOR_API_DIR"]).resolve()
        assert directory.parent == Path(os.environ["RUNNER_TEMP"]).resolve()
        assert directory.name.startswith("tutor-framework.")
        snapshot = directory / "tutor-api-reference.json"
        if sys.argv[1:] == ["--snapshot"]:
            with snapshot.open("x") as output:
                json.dump(spec, output, sort_keys=True)
        elif sys.argv[1:] == ["--compare"]:
            report_changes(json.loads(snapshot.read_text()), spec)
        else:
            raise ValueError("Expected --snapshot or --compare")


if __name__ == "__main__":
    db = urlsplit(os.environ["DATABASE_URL"])
    if (not __debug__ or os.getenv("GITHUB_ACTIONS") != "true" or db.hostname != "127.0.0.1"
            or db.path != "/tutor_school_test"):
        raise RuntimeError("Requires the disposable school test configuration")
    sys.addaudithook(guard)
    asyncio.run(asyncio.wait_for(verify(), timeout=20))
