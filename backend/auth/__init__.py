"""Authentication and authorization.

- `passwords`: hashing and checking passwords
- `permissions`: the admin role, the rights on stations, and checks of a user's rights
- `users`: user accounts (default admin, creating users, passwords, rights)
- `sessions`: signing in and out, the session cookie, the signed-in user

The route access rules (who may call which route) are in `backend/web.py`.
"""
