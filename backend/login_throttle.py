"""Limit of failed sign-in attempts, against guessing passwords.

Each attempt is counted three ways:

- per user name and address: every FAILURES_PER_LOCK failures, further attempts
  are refused (without checking the password) for a while: the first time for
  LOCK_SECONDS[0], then for LOCK_SECONDS[1], and so on, the last duration
  repeating. With the defaults: 5 tries, locked 1 minute, 5 more tries, then
  locked 15 minutes after every 5 failures.
- per address, whatever the user name (against trying one password on every
  account): after ADDRESS_FAILURES failures, attempts from that address must be
  ADDRESS_DELAY_SECONDS apart.
- per user name, whatever the address (against guessing from many addresses):
  after ACCOUNT_FAILURES failures, attempts on that user name must be
  ACCOUNT_DELAY_SECONDS apart.

The last two only slow attempts down: they never lock anyone out for long, even
when many people share an address (a NAT, or a proxy whose X-Forwarded-For is not
trusted). Someone failing on purpose with another user's name can keep them up,
though: a browser where the user signed in before (device cookie, see
`auth/device_cookie.py`) skips them, and is counted on its own instead, like a
user name and address.

An attempt is counted as a failure before the password is checked (`attempt`),
and a successful sign-in clears its counts per user name (`succeeded`; the count
per address stays, else signing in to one's own account would reset it). So
requests sent in parallel can't all pass the check before the first failures are
counted. FORGET_SECONDS without a failure also clears a count.

IPv6 addresses are counted per /64 network: one client usually has a whole one.

The counts are kept in memory, at most MAX_ENTRIES of them (the least recently
used are dropped first): they are per server process and lost on restart. That
is enough to make guessing passwords impractical.

The address is the client's as uvicorn sees it. Behind a reverse proxy, that is
the proxy's address unless uvicorn trusts the proxy's X-Forwarded-For header
(`--forwarded-allow-ips` or FORWARDED_ALLOW_IPS); the limit per user name and
address then applies per user name only, so someone failing on purpose can lock
a user out.

Separately, at most PASSWORD_CHECK_SLOTS password checks run at once
(`password_check_slot`): each one takes a noticeable time of CPU, and requests
with ever new user names (never limited above) must not take all the CPU and all
the threads that handle requests.
"""

import ipaddress
import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from .auth.users import normalize_username

logger = logging.getLogger(__name__)

FAILURES_PER_LOCK = 5
LOCK_SECONDS = (60, 15 * 60)
ADDRESS_FAILURES = 30
ADDRESS_DELAY_SECONDS = 10
ACCOUNT_FAILURES = 20
ACCOUNT_DELAY_SECONDS = 30
FORGET_SECONDS = 60 * 60
MAX_ENTRIES = 100_000

PASSWORD_CHECK_SLOTS = 4
# How long a request waits for a free slot before it is answered "busy"; while
# waiting, it holds one of the threads that handle requests
PASSWORD_SLOT_WAIT_SECONDS = 0.25

# (user name, address) of an attempt
Key = tuple[str, str]
# ("pair", user name, address), ("address", address), ("account", user name) or
# ("device", device id)
_CountKey = tuple[str, ...]


@dataclass
class _Failures:
    count: int = 0
    last_failure: float = 0.0
    # No attempt before (a lock or a delay)
    blocked_until: float = 0.0


def _address_group(address: str) -> str:
    """The address, or its /64 network for IPv6."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network(f"{ip}/64", strict=False))
    return str(ip)


def wait_text(seconds: int) -> str:
    """ "5 seconds", "2 minutes"..."""
    if seconds < 60:
        return f"{seconds} second{'s' if seconds > 1 else ''}"
    minutes = -(-seconds // 60)
    return f"{minutes} minute{'s' if minutes > 1 else ''}"


class LoginThrottle:
    def __init__(
        self,
        failures_per_lock: int = FAILURES_PER_LOCK,
        lock_seconds: tuple[float, ...] = LOCK_SECONDS,
        forget_seconds: float = FORGET_SECONDS,
        address_failures: int = ADDRESS_FAILURES,
        address_delay_seconds: float = ADDRESS_DELAY_SECONDS,
        account_failures: int = ACCOUNT_FAILURES,
        account_delay_seconds: float = ACCOUNT_DELAY_SECONDS,
        max_entries: int = MAX_ENTRIES,
    ) -> None:
        self.failures_per_lock = failures_per_lock
        self.lock_seconds = lock_seconds
        self.forget_seconds = forget_seconds
        self.address_failures = address_failures
        self.address_delay_seconds = address_delay_seconds
        self.account_failures = account_failures
        self.account_delay_seconds = account_delay_seconds
        self.max_entries = max_entries
        # Least recently used first
        self._failures: OrderedDict[_CountKey, _Failures] = OrderedDict()
        # Sign-in requests are handled in a thread pool
        self._lock = threading.Lock()

    @staticmethod
    def key(username: str, client_address: str | None) -> Key:
        return (normalize_username(username), _address_group(client_address or ""))

    @staticmethod
    def _count_keys(key: Key, device: str | None = None) -> list[_CountKey]:
        """The counts of an attempt: of a known device (device cookie) only its
        own, so that failures of others don't slow it down."""
        if device:
            return [("device", device)]
        username, address = key
        return [("pair", username, address), ("address", address), ("account", username)]

    def _is_forgotten(self, entry: _Failures, now: float) -> bool:
        return (
            now >= entry.blocked_until
            and now - entry.last_failure >= self.forget_seconds
        )

    def _entry(self, count_key: _CountKey, now: float) -> _Failures | None:
        entry = self._failures.get(count_key)
        if entry is not None and self._is_forgotten(entry, now):
            del self._failures[count_key]
            return None
        return entry

    def _retry_after(self, key: Key, now: float, device: str | None = None) -> int:
        blocked_until = max(
            (
                entry.blocked_until
                for count_key in self._count_keys(key, device)
                if (entry := self._entry(count_key, now)) is not None
            ),
            default=0.0,
        )
        if now >= blocked_until:
            return 0
        return max(1, int(blocked_until - now + 0.999))

    def retry_after(self, key: Key, device: str | None = None) -> int:
        """Seconds until the next attempt is allowed (0: allowed now)."""
        with self._lock:
            return self._retry_after(key, time.monotonic(), device)

    def _count_failure(self, count_key: _CountKey, now: float) -> None:
        entry = self._entry(count_key, now)
        if entry is None:
            entry = self._failures[count_key] = _Failures()
        self._failures.move_to_end(count_key)
        entry.count += 1
        entry.last_failure = now

        kind = count_key[0]
        if kind in ("pair", "device"):
            if entry.count % self.failures_per_lock == 0:
                locks = entry.count // self.failures_per_lock
                duration = self.lock_seconds[min(locks, len(self.lock_seconds)) - 1]
                entry.blocked_until = now + duration
                logger.warning(
                    "Sign-in %s locked for %d s after %d failures.",
                    (
                        f"of user {count_key[1]!r} from "
                        f"{count_key[2] or 'an unknown address'}"
                        if kind == "pair"
                        else "from a known device (device cookie)"
                    ),
                    duration,
                    entry.count,
                )
            return

        if kind == "address":
            threshold, delay = self.address_failures, self.address_delay_seconds
            what = f"from {count_key[1] or 'an unknown address'}"
        else:
            threshold, delay = self.account_failures, self.account_delay_seconds
            what = f"of user {count_key[1]!r}"
        if entry.count >= threshold:
            entry.blocked_until = now + delay
            if entry.count == threshold:
                logger.warning(
                    "%d failed sign-ins %s: further attempts slowed down to one "
                    "every %d s.",
                    entry.count,
                    what,
                    delay,
                )

    def attempt(self, key: Key, device: str | None = None) -> int:
        """Start an attempt: if it is allowed (0 returned), it is counted as a
        failure until `succeeded`. Else the seconds until the next one is allowed.
        One step under the lock, so parallel attempts are counted one by one.

        `device`: the id of a browser where this user signed in before (device
        cookie): only its own count applies."""
        now = time.monotonic()
        with self._lock:
            retry_after = self._retry_after(key, now, device)
            if retry_after:
                return retry_after
            for count_key in self._count_keys(key, device):
                self._count_failure(count_key, now)
            while len(self._failures) > self.max_entries:
                self._failures.popitem(last=False)
            return 0

    def succeeded(self, key: Key, device: str | None = None) -> None:
        """Clear the counts of the user name. From a known device, its own count
        instead of the user name's: that sign-in says nothing about the others
        failing on it, who stay slowed down (else each sign-in of the user during
        an attack would give them a new series of attempts)."""
        pair, _address, account = self._count_keys(key)
        with self._lock:
            self._failures.pop(pair, None)
            if device:
                self._failures.pop(("device", device), None)
            else:
                self._failures.pop(account, None)

    def clear(self) -> None:
        with self._lock:
            self._failures.clear()


login_throttle = LoginThrottle()


class ServerBusy(Exception):
    """All the password check slots are taken."""


_password_checks = threading.BoundedSemaphore(PASSWORD_CHECK_SLOTS)


@contextmanager
def password_check_slot() -> Iterator[None]:
    """Hold one of the PASSWORD_CHECK_SLOTS slots while checking a password, or
    raise ServerBusy when none frees up quickly."""
    if not _password_checks.acquire(timeout=PASSWORD_SLOT_WAIT_SECONDS):
        raise ServerBusy
    try:
        yield
    finally:
        _password_checks.release()
