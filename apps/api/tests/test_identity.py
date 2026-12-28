import uuid

import pytest
from content_core.db import app_session
from content_core.models import Project
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import ProgrammingError


def test_sign_in_and_out(client):
    assert client.call("GET", "/auth/me")["role"] == "owner"
    client.call("POST", "/auth/logout", 204)
    client.call("GET", "/auth/me", 401)
    wrong = {"email": client.email, "password": "wrong"}
    assert client.call("POST", "/auth/login", 401, json=wrong)["error"]["code"] == "wrong_login"
    right = {"email": client.email.upper(), "password": "correct-horse-battery"}
    client.call("POST", "/auth/login", 204, json=right)
    client.call("GET", "/auth/me")


def test_repeated_wrong_passwords_are_stopped(client):
    body = {"email": client.email, "password": "wrong"}
    for _ in range(10):
        client.call("POST", "/auth/login", 401, json=body)
    client.call("POST", "/auth/login", 429, json=body)


def test_every_data_route_needs_a_session():
    from content_api.main import app

    anonymous = TestClient(app)
    public = {"/auth/setup", "/auth/register", "/auth/login"}
    checked = 0
    for path, methods in app.openapi()["paths"].items():
        if not path.startswith("/api/v1") or path.removeprefix("/api/v1") in public:
            continue
        for method in methods:
            url = path
            while "{" in url:
                start, end = url.index("{"), url.index("}")
                url = url[:start] + str(uuid.uuid4()) + url[end + 1 :]
            assert anonymous.request(method, url).status_code == 401, f"{method} {path}"
            checked += 1
    assert checked > 35


def test_other_websites_cannot_write(client):
    headers = {"Origin": "https://evil.example"}
    body = {"name": "x", "kind": "movie"}
    res = client.request("POST", "/api/v1/projects", json=body, headers=headers)
    assert res.status_code == 403


def test_organizations_cannot_see_each_other(new_client):
    first, second = new_client(), new_client()
    project = first.project("anime")
    path = f"/projects/{project['id']}"
    second.call("GET", path, 404)
    second.call("PATCH", path, 404, json={"name": "mine now"})
    second.call("DELETE", path, 404)
    season = f"/seasons/{project['seasons'][0]['id']}"
    second.call("PATCH", season, 404, json={"title": "mine now"})
    assert second.call("GET", "/projects")["items"] == []
    assert second.call("GET", "/dashboard")["projects"] == 0


def test_database_itself_separates_organizations(new_client):
    """Row-level security must hold even if a query forgets to filter."""
    first, second = new_client(), new_client()
    first.project()
    count = select(func.count()).select_from(Project)
    with app_session() as session:
        assert session.scalar(count) == 0
    with app_session(first.call("GET", "/auth/me")["org_id"]) as session:
        assert session.scalar(count) == 1
        session.add(
            Project(org_id=second.call("GET", "/auth/me")["org_id"], name="x", kind="movie")
        )
        with pytest.raises(ProgrammingError, match="row-level security"):
            session.flush()


def test_roles(client):
    from conftest import Client

    member = Client()
    body = {
        "email": member.email,
        "name": "Viewer",
        "password": "another-long-password",
        "role": "viewer",
    }
    added = client.call("POST", "/members", 201, json=body)
    login = {"email": member.email, "password": body["password"]}
    member.call("POST", "/auth/login", 204, json=login)
    member.call("GET", "/projects")
    new = {"name": "x", "kind": "movie"}
    member.call("POST", "/projects", 403, json=new)
    client.call("PATCH", f"/members/{added['user_id']}", 204, json={"role": "editor"})
    member.call("POST", "/projects", 201, json=new)
    member.call("POST", "/members", 403, json=body)
    member.call("GET", "/workers", 403)
    client.call("DELETE", f"/members/{added['user_id']}", 204)
    member.call("GET", "/projects", 401)


def test_last_owner_stays(client):
    me = client.call("GET", "/auth/me")["user_id"]
    client.call("PATCH", f"/members/{me}", 409, json={"role": "viewer"})
    client.call("DELETE", f"/members/{me}", 409)
