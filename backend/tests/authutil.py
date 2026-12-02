"""Test helpers for Milestone 12: create accounts and sessions directly in the test database (no password hashing, so it is fast)."""
from app.models.user import User
from app.services import auth_service


def make_user(factory, settings, username="admin1", role="admin", **extra):
    """Create an active user and a login session; returns (user, bearer_token)."""
    with factory() as db:
        user = User(username=username, display_name=username, password_hash="not-a-real-hash", role=role, **extra)
        db.add(user)
        db.commit()
        token, _ = auth_service.create_session(db, user, "127.0.0.1", "pytest", settings)
        return user, token


def sign_in(client, factory, settings, role="admin", username=None):
    """Make every request of `client` act as a user with `role` (Authorization: Bearer ...). Returns the user."""
    user, token = make_user(factory, settings, username or f"{role}-user", role)
    client.headers["Authorization"] = f"Bearer {token}"
    client.user = user
    return user
