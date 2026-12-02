import pytest
from fastapi.testclient import TestClient

from .. import login_throttle as throttle_module
from ..login_throttle import FAILURES_PER_LOCK, LoginThrottle
from .helpers import _shown_error


def _sign_in(client: TestClient, password: str, username: str = "admin"):
    return client.post(
        "/Authenticate/SignIn",
        data={"username": username, "password": password},
        follow_redirects=False,
    )


def test_sign_in_is_blocked_after_too_many_failures(client: TestClient):
    for _ in range(FAILURES_PER_LOCK):
        assert _sign_in(client, "wrong").status_code == 401

    # Even the right password is refused now, without being checked
    response = _sign_in(client, "admin")
    assert response.status_code == 429
    assert int(response.headers["Retry-After"]) > 0
    assert "Too many failed sign-in attempts" in response.text


def test_block_is_per_user_name(client: TestClient):
    for _ in range(FAILURES_PER_LOCK):
        _sign_in(client, "wrong", username="nobody")
    # The user name is compared without case and surrounding spaces
    assert _sign_in(client, "wrong", username=" NoBody ").status_code == 429
    assert _sign_in(client, "admin").status_code == 303


def test_successful_sign_in_clears_the_failures(client: TestClient):
    for _ in range(FAILURES_PER_LOCK - 1):
        _sign_in(client, "wrong")
    assert _sign_in(client, "admin").status_code == 303
    for _ in range(FAILURES_PER_LOCK - 1):
        assert _sign_in(client, "wrong").status_code == 401
    assert _sign_in(client, "admin").status_code == 303


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """The throttle's time, moved forward by changing clock[0]."""
    now = [1000.0]
    monkeypatch.setattr(throttle_module.time, "monotonic", lambda: now[0])
    return now


def _fail(throttle: LoginThrottle, key, times: int) -> None:
    for _ in range(times):
        assert throttle.attempt(key) == 0


def test_locks_get_longer(clock: list[float]):
    throttle = LoginThrottle(failures_per_lock=5, lock_seconds=(60, 900))
    key = throttle.key("admin", "1.2.3.4")

    _fail(throttle, key, 4)
    assert throttle.attempt(key) == 0
    assert throttle.retry_after(key) == 60
    assert throttle.attempt(key) == 60
    # Other addresses are not affected
    assert throttle.retry_after(throttle.key("admin", "5.6.7.8")) == 0

    clock[0] += 60
    _fail(throttle, key, 5)
    assert throttle.retry_after(key) == 900

    # The last duration repeats
    clock[0] += 900
    _fail(throttle, key, 5)
    assert throttle.retry_after(key) == 900


def test_success_resets_the_locks(clock: list[float]):
    throttle = LoginThrottle(failures_per_lock=5, lock_seconds=(60, 900))
    key = throttle.key("admin", "1.2.3.4")
    _fail(throttle, key, 5)
    clock[0] += 60
    throttle.succeeded(key)
    _fail(throttle, key, 5)
    assert throttle.retry_after(key) == 60


def test_failures_are_forgotten(clock: list[float]):
    throttle = LoginThrottle(
        failures_per_lock=5, lock_seconds=(60, 900), forget_seconds=3600
    )
    key = throttle.key("admin", "1.2.3.4")
    _fail(throttle, key, 5)
    clock[0] += 3599
    _fail(throttle, key, 5)  # not forgotten yet: the 10th failure locks for 15 minutes
    assert throttle.retry_after(key) == 900

    clock[0] += 3600
    _fail(throttle, key, 5)  # forgotten: back to the first lock
    assert throttle.retry_after(key) == 60


@pytest.mark.parametrize(
    ("typed", "accepted"),
    [("admin", True), (" Admin ", True), ("ádmin", False), ("admín", False)],
)
def test_only_case_variants_of_the_user_name_sign_in(session, monkeypatch, typed, accepted):
    """MySQL's collation also ignores accents, so "ádmin" finds the user "admin".
    Such a spelling would get its own count of failures (the sign-in limit only
    ignores case): it must not sign in. SQLite is accent-sensitive, so the lookup
    is simulated."""
    from sqlmodel import select

    from ..auth.users import authenticate
    from ..models import AppUser

    admin = session.scalar(select(AppUser).where(AppUser.username == "admin"))
    monkeypatch.setattr(session, "scalar", lambda statement: admin)

    assert (authenticate(session, typed, "admin") is not None) is accepted
    if not accepted:
        assert LoginThrottle.key(typed, "") != LoginThrottle.key("admin", "")


def test_user_names_are_stored_in_lowercase(admin_client: TestClient, session):
    from sqlmodel import select

    from ..models import AppUser

    response = admin_client.post(
        "/Authenticate/CreateUser",
        data={"username": " Bob ", "password": "a-long-password"},
        follow_redirects=False,
    )
    assert response.status_code == 303, response.text
    assert "user_created=1" in response.headers["location"], response.headers
    assert session.scalar(select(AppUser.username).where(AppUser.username == "bob"))

    bob = TestClient(admin_client.app)
    assert _sign_in(bob, "a-long-password", username="BOB").status_code == 303


def test_decomposed_accents_are_the_same_user_name():
    from ..auth.users import normalize_username

    composed = "jos\u00e9"  # é as one character
    decomposed = "jose\u0301"  # e + combining acute accent
    assert normalize_username(decomposed) == normalize_username(composed) == composed


def test_parallel_attempts_are_counted_one_by_one():
    """Each attempt is counted before its (slow) password check: of many attempts
    sent at once, only FAILURES_PER_LOCK get to check a password."""
    import threading

    throttle = LoginThrottle(failures_per_lock=5, lock_seconds=(60,))
    key = throttle.key("admin", "1.2.3.4")
    start = threading.Barrier(40)
    allowed: list[bool] = []

    def try_once():
        start.wait()
        allowed.append(throttle.attempt(key) == 0)

    threads = [threading.Thread(target=try_once) for _ in range(40)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert allowed.count(True) == 5


def test_mistyped_new_password_does_not_count_as_a_guess(admin_client: TestClient):
    for _ in range(FAILURES_PER_LOCK + 1):
        response = admin_client.post(
            "/Authenticate/ChangePassword",
            data={
                "current_password": "admin",
                "new_password": "a-long-password",
                "confirm_password": "another-password",
            },
            follow_redirects=False,
        )
        assert "do not match" in _shown_error(admin_client, response)

    response = admin_client.post(
        "/Authenticate/ChangePassword",
        data={
            "current_password": "admin",
            "new_password": "a-long-password",
            "confirm_password": "a-long-password",
        },
        follow_redirects=False,
    )
    assert "password_changed=1" in response.headers["location"]


def test_one_address_trying_many_user_names_is_slowed_down(clock: list[float]):
    throttle = LoginThrottle(address_failures=30, address_delay_seconds=10)
    for i in range(30):
        assert throttle.attempt(throttle.key(f"user{i}", "1.2.3.4")) == 0
    # Any user name from that address now waits, other addresses don't
    assert throttle.attempt(throttle.key("someone", "1.2.3.4")) == 10
    assert throttle.attempt(throttle.key("someone", "5.6.7.8")) == 0

    # One attempt every 10 s, not a lock
    clock[0] += 10
    assert throttle.attempt(throttle.key("someone", "1.2.3.4")) == 0
    assert throttle.attempt(throttle.key("other", "1.2.3.4")) == 10


def test_one_account_guessed_from_many_addresses_is_slowed_down(clock: list[float]):
    throttle = LoginThrottle(account_failures=20, account_delay_seconds=30)
    for i in range(20):
        assert throttle.attempt(throttle.key("admin", f"10.0.0.{i}")) == 0
    assert throttle.attempt(throttle.key("admin", "10.0.1.1")) == 30
    assert throttle.attempt(throttle.key("bob", "10.0.1.1")) == 0

    clock[0] += 30
    key = throttle.key("admin", "10.0.1.1")
    assert throttle.attempt(key) == 0
    # The right password clears the account's count
    throttle.succeeded(key)
    assert throttle.attempt(throttle.key("admin", "10.0.1.2")) == 0


def test_success_keeps_the_count_of_the_address(clock: list[float]):
    """Else signing in to one's own account would reset the count of an address
    trying other accounts."""
    throttle = LoginThrottle(address_failures=3, address_delay_seconds=10)
    throttle.attempt(throttle.key("victim1", "1.2.3.4"))
    throttle.attempt(throttle.key("victim2", "1.2.3.4"))
    own = throttle.key("me", "1.2.3.4")
    throttle.attempt(own)
    throttle.succeeded(own)
    assert throttle.attempt(throttle.key("victim3", "1.2.3.4")) == 10


def test_counts_are_bounded():
    throttle = LoginThrottle(max_entries=50)
    for i in range(1000):
        throttle.attempt(throttle.key(f"user{i}", f"10.{i // 256}.{i % 256}.1"))
    assert len(throttle._failures) <= 50


def test_ipv6_addresses_are_counted_per_64_network():
    key = LoginThrottle.key
    assert key("a", "2001:db8:1:2::1") == key("a", "2001:db8:1:2:ffff::9")
    assert key("a", "2001:db8:1:2::1") != key("a", "2001:db8:1:3::1")
    assert key("a", "::ffff:1.2.3.4") == key("a", "1.2.3.4")
    assert key("a", "not an address") == ("a", "not an address")


def test_too_long_credentials_are_refused_without_counting(client: TestClient):
    from ..login_throttle import login_throttle

    assert _sign_in(client, "x", username="a" * 65).status_code == 401
    assert _sign_in(client, "x" * 1025).status_code == 401
    assert len(login_throttle._failures) == 0


def test_new_passwords_have_a_maximum_length():
    from ..auth.users import MAX_PASSWORD_LENGTH, check_new_password

    check_new_password("x" * MAX_PASSWORD_LENGTH)
    with pytest.raises(ValueError, match="at most"):
        check_new_password("x" * (MAX_PASSWORD_LENGTH + 1))


def test_sign_in_is_busy_when_all_password_check_slots_are_taken(client: TestClient):
    from .. import login_throttle as module

    slots = module.PASSWORD_CHECK_SLOTS
    for _ in range(slots):
        assert module._password_checks.acquire(timeout=1)
    try:
        response = _sign_in(client, "admin")
        assert response.status_code == 503
        assert response.headers["Retry-After"] == "5"
    finally:
        for _ in range(slots):
            module._password_checks.release()
    # Not counted as a failure
    assert len(module.login_throttle._failures) == 0
    assert _sign_in(client, "admin").status_code == 303


def _browser(address: str) -> TestClient:
    from ..main import app

    return TestClient(app, client=(address, 1234))


def _lock_out_admin_by_name(attacker_addresses: list[str]) -> None:
    """Fail on "admin" from several addresses (under the lock per address) until
    the account delay is on."""
    from ..login_throttle import ACCOUNT_FAILURES

    failures = 0
    for address in attacker_addresses:
        attacker = _browser(address)
        for _ in range(FAILURES_PER_LOCK - 1):
            if failures == ACCOUNT_FAILURES:
                return
            assert _sign_in(attacker, "wrong").status_code == 401
            failures += 1


def test_device_cookie_signs_in_while_others_fail_on_the_account(client: TestClient):
    """Someone failing on purpose with the admin's name slows down every attempt
    on it, but not a browser where the admin signed in before."""
    from ..auth.device_cookie import DEVICE_COOKIE

    known = _browser("192.0.2.10")
    assert _sign_in(known, "admin").status_code == 303
    assert DEVICE_COOKIE in known.cookies
    known.post("/Authenticate/SignOut")

    _lock_out_admin_by_name([f"198.51.100.{i}" for i in range(10)])

    # A new browser is slowed down, the known one signs in
    assert _sign_in(_browser("192.0.2.20"), "admin").status_code == 429
    assert _sign_in(known, "admin").status_code == 303


def test_device_cookie_has_its_own_lock(client: TestClient):
    """A stolen device cookie doesn't help guessing: its failures lock it."""
    known = _browser("192.0.2.10")
    assert _sign_in(known, "admin").status_code == 303
    known.post("/Authenticate/SignOut")

    for _ in range(FAILURES_PER_LOCK):
        assert _sign_in(known, "wrong").status_code == 401
    assert _sign_in(known, "admin").status_code == 429


def test_device_cookie_is_only_for_its_user_name(client: TestClient):
    from ..auth.device_cookie import DEVICE_COOKIE

    known = _browser("192.0.2.10")
    assert _sign_in(known, "admin").status_code == 303
    known.post("/Authenticate/SignOut")

    for i in range(FAILURES_PER_LOCK):
        _sign_in(known, "wrong", username="bob")
    # The cookie is the admin's: bob's attempts from this browser are limited
    assert _sign_in(known, "wrong", username="bob").status_code == 429

    # A forged or altered cookie is ignored
    forged = _browser("192.0.2.30")
    forged.cookies.set(DEVICE_COOKIE, known.cookies[DEVICE_COOKIE] + "x")
    for _ in range(FAILURES_PER_LOCK):
        _sign_in(forged, "wrong")
    assert _sign_in(forged, "admin").status_code == 429


def test_device_attempts_skip_the_account_delay(clock: list[float]):
    throttle = LoginThrottle(account_failures=3, account_delay_seconds=30)
    for i in range(3):
        throttle.attempt(throttle.key("admin", f"10.0.0.{i}"))
    key = throttle.key("admin", "10.0.1.1")
    assert throttle.attempt(key) == 30
    assert throttle.attempt(key, device="abc") == 0
    throttle.succeeded(key, device="abc")
    assert ("device", "abc") not in throttle._failures
    # The others failing on the account stay slowed down
    assert throttle.attempt(throttle.key("admin", "10.0.1.2")) == 30
