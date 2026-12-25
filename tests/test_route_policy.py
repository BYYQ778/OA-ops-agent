import pytest

from ui.middleware import _PUBLIC_EXACT, _VIEWER_POSTS, AuthGateMiddleware, is_public_path, required_role
from ui.server import create_app


def test_policy_matches_registered_api():
    app = create_app(enable_background_services=False)
    assert AuthGateMiddleware in {entry.cls for entry in app.user_middleware}
    paths = app.openapi()["paths"]
    posts = {p for p, methods in paths.items() if "post" in methods}
    assert _VIEWER_POSTS <= posts, sorted(_VIEWER_POSTS - posts)
    assert not any(is_public_path(path) for path in _VIEWER_POSTS)
    for path, methods in paths.items():
        if path.startswith("/api/") and path not in _PUBLIC_EXACT:
            assert not is_public_path(path)
            for method in set(methods) & {"post", "delete", "patch", "put"}:
                expected = "viewer" if method == "post" and path in _VIEWER_POSTS else "admin"
                assert required_role(method.upper(), path) == expected


@pytest.mark.parametrize("method", ["PATCH", "PUT", "DELETE"])
def test_viewer_post_exception_is_method_specific(method: str):
    for path in _VIEWER_POSTS:
        assert required_role(method, path) == "admin"


@pytest.mark.parametrize("method", ["POST", "PATCH", "PUT", "DELETE"])
def test_new_write_routes_default_to_admin(method: str):
    assert required_role(method, "/api/new-operation") == "admin"
