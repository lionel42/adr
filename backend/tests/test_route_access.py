"""Every route must declare who may call it (see the access rules in web.py)."""

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from starlette.routing import Mount

from ..main import app

# Routes anyone may call, signed in or not. Adding one here is a deliberate decision.
PUBLIC_ROUTES = {
    ("GET", "/"),
    ("GET", "/favicon.ico"),
    ("GET", "/health"),
    ("GET", "/Home/Index"),
    ("GET", "/Home/Error"),
    ("GET", "/Help"),
    ("GET", "/People"),  # redirect
    ("GET", "/Authenticate/SignIn"),
    ("POST", "/Authenticate/SignIn"),
    ("POST", "/Authenticate/SignOut"),
    ("GET", "/Authenticate/AccessDenied"),
    ("GET", "/Authenticate/IsAdmin"),
    ("GET", "/Authenticate/Users"),  # redirect
}


def _access_rules(dependant) -> list:
    """The access rules among a route's dependencies (searched recursively)."""
    rules = []
    for sub in dependant.dependencies:
        if getattr(sub.call, "is_access_rule", False):
            rules.append(sub.call)
        rules.extend(_access_rules(sub))
    return rules


def _api_routes(routes) -> list[APIRoute]:
    """All APIRoutes, also those of included routers: recent FastAPI versions
    keep these in a wrapper with the `original_router` instead of copying them."""
    found = []
    for route in routes:
        if isinstance(route, APIRoute):
            found.append(route)
        elif hasattr(route, "original_router"):
            found.extend(_api_routes(route.original_router.routes))
        elif isinstance(route, Mount):
            continue
        else:
            # Never skip routes silently: a route this test can't see is untested
            raise TypeError(f"Unknown kind of route: {route!r}")
    return found


def _routes() -> list[tuple[str, str, APIRoute]]:
    return [
        (method, route.path, route)
        for route in _api_routes(app.routes)
        for method in sorted(route.methods)
    ]


def test_all_routes_are_found():
    paths = {path for _, path, _ in _routes()}
    assert {"/health", "/Help", "/QATool/GetDatasets", "/Manage/Users"} <= paths
    assert len(paths) > 50


@pytest.mark.parametrize(
    ("method", "path", "route"), _routes(), ids=lambda v: v if isinstance(v, str) else ""
)
def test_every_route_declares_an_access_rule(method: str, path: str, route: APIRoute):
    assert _access_rules(route.dependant), (
        f"{method} {path} has no access rule: add a dependency from web.py "
        "(api_user, api_admin, page_user, page_admin, or public)"
    )


def test_public_routes_are_the_expected_ones():
    from ..web import public

    public_routes = {
        (method, path)
        for method, path, route in _routes()
        if public in _access_rules(route.dependant)
    }
    assert public_routes == PUBLIC_ROUTES


PROTECTED_ROUTES = [
    (method, path)
    for method, path, _ in _routes()
    if (method, path) not in PUBLIC_ROUTES
]


@pytest.mark.parametrize(("method", "path"), PROTECTED_ROUTES)
def test_protected_routes_refuse_signed_out_users(
    client: TestClient, method: str, path: str
):
    """Checked before the parameters: no valid request needs to be built."""
    response = client.request(method, path, follow_redirects=False)
    if response.status_code == 303:
        assert response.headers["location"].startswith("/Authenticate/SignIn")
    else:
        assert response.status_code == 401, response.text


def test_station_metadata_page_requires_signin(client: TestClient):
    response = client.get(
        "/Manage/StationMetadata", params={"code": "TEST"}, follow_redirects=False
    )
    assert response.status_code == 303
    assert response.headers["location"].startswith("/Authenticate/SignIn")


def test_admin_pages_and_actions_refuse_other_users(station_user: TestClient):
    response = station_user.get("/Manage/Users", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/Authenticate/AccessDenied"

    response = station_user.post("/Authenticate/AddStation", data={"code": "NEW"})
    assert response.status_code == 403


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_no_public_api_documentation(client: TestClient, path: str):
    assert client.get(path).status_code == 404
