from urllib.parse import parse_qs, urlparse

from fastapi import FastAPI
from fastapi.testclient import TestClient

from database.config.config import settings
from routes.auth import _pkce_challenge, router


def test_direct_form_uses_the_existing_authorization_contract():
    app = FastAPI()
    app.include_router(router)
    origin = settings.TUTOR_FRONTEND_URL.rstrip("/")
    with TestClient(app, base_url=origin) as client:
        endpoint = "/auth/oidc/prepare"
        assert client.post(endpoint).status_code == 403
        assert client.post(endpoint,headers={"origin":"https://example.org"}).status_code == 403
        assert not client.cookies
        response = client.post(endpoint, headers={"origin":origin})
        assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        fields = response.json()
        verifier = client.cookies[settings.AUTH_OIDC_VERIFIER_COOKIE_NAME]
        assert fields["code_challenge"] == _pkce_challenge(verifier)
        assert fields["code_challenge_method"] == "S256"
        assert fields["state"] == client.cookies[settings.AUTH_OIDC_STATE_COOKIE_NAME]
        assert fields["nonce"] == client.cookies[settings.AUTH_OIDC_NONCE_COOKIE_NAME]
        assert fields["client_id"] == settings.AUTH_AUDIENCE
        assert fields["redirect_uri"] == settings.AUTH_OIDC_REDIRECT_URI
        assert verifier not in response.text
        assert all("httponly" in c.lower() and "secure" in c.lower()
                   for c in response.headers.get_list("set-cookie"))
        sso = client.get("/auth/oidc/login?mobile=true", follow_redirects=False)
        assert sso.status_code == 303 and client.cookies["tutor_mobile_login"] == "1"
        params = parse_qs(urlparse(sso.headers["location"]).query)
        assert set(fields) == set(params)
        for key in fields:
            assert (fields[key] != params[key][0]) == (key in {"nonce","state","code_challenge"})
