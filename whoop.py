"""Shared WHOOP code: Keychain storage, tokens and HTTP."""
import contextlib
import fcntl
import http.client
import json
import os
import re
import socket
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

SERVICE = "menubar-steps"
AUTH_URL = "https://api.prod.whoop.com/oauth/oauth2/auth"
TOKEN_URL = "https://api.prod.whoop.com/oauth/oauth2/token"
CYCLE_URL = "https://api.prod.whoop.com/developer/v2/cycle?limit=1"
USER_AGENT = "menubar-steps/1.0"
LOCK_DIR = os.path.expanduser("~/Library/Application Support/menubar-steps")
TIMEOUT = 30
REFRESH_MARGIN = 300
# `security -i` reads lines into a 4096-byte buffer. A longer line is split:
# the first part runs, silently storing a truncated value.
MAX_COMMAND = 4095


class SignInNeeded(Exception):
    """Nothing usable is stored; the user has to run setup.py."""


class WhoopError(Exception):
    """Any other failure. The message is short and safe to show."""


class NetworkError(WhoopError):
    """The connection failed or timed out; trying again may work."""


class Unauthorized(WhoopError):
    """The API refused the access token."""


def _security(args, stdin=None):
    try:
        return subprocess.run(["/usr/bin/security"] + args, input=stdin,
                              capture_output=True, timeout=TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise WhoopError("keychain unavailable (%s)" % type(e).__name__) from None


def keychain_read(account):
    """Return the stored dict, or None if there is no such item."""
    result = _security(["find-generic-password", "-s", SERVICE, "-a", account, "-w"])
    if result.returncode == 44:
        return None
    if result.returncode != 0:
        raise WhoopError("keychain read failed (security exit %d)" % result.returncode)
    try:
        return json.loads(result.stdout.decode())
    except ValueError:
        raise WhoopError("keychain item '%s' is corrupt" % account) from None


def keychain_write(account, data):
    # The command goes to stdin so secrets never show up in process arguments.
    # -w with quoting fits about twice as much on the line as -X hex.
    value = json.dumps(data, separators=(",", ":"))  # printable ASCII only
    quoted = value.replace("\\", "\\\\").replace('"', '\\"')
    command = ('add-generic-password -U -a %s -s %s -w "%s"\n'
               % (account, SERVICE, quoted)).encode("ascii")
    if len(command) > MAX_COMMAND:
        raise WhoopError("value too long for the keychain")
    result = _security(["-i"], command)
    # stderr is not reported: it can echo parts of the command.
    if result.returncode != 0 or keychain_read(account) != data:
        raise WhoopError("keychain write failed")


@contextlib.contextmanager
def lock():
    """Exclusive lock so two processes never use the same refresh token."""
    try:
        os.makedirs(LOCK_DIR, mode=0o700, exist_ok=True)
        fd = os.open(os.path.join(LOCK_DIR, "lock"), os.O_RDWR | os.O_CREAT, 0o600)
    except OSError as e:
        raise WhoopError("cannot open lock file (%s)" % e.strerror) from None
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _oauth_error(error):
    """The OAuth error code from an HTTPError body, or None."""
    try:
        code = json.loads(error.read().decode())["error"]
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
        return None  # no readable code; the HTTP status is still reported
    if isinstance(code, str) and re.fullmatch(r"[a-z_]{1,40}", code):
        return code
    return None


def _request_json(request):
    """Send a request. HTTPError passes through for the caller to judge."""
    request.add_header("User-Agent", USER_AGENT)
    request.add_header("Accept", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            body = response.read()
    except urllib.error.HTTPError:
        raise
    except (OSError, http.client.HTTPException) as e:
        reason = getattr(e, "reason", e)
        if isinstance(reason, socket.timeout):
            detail = "timed out"
        else:  # other messages can quote the response, so fall back to the type
            detail = getattr(reason, "strerror", None) or type(reason).__name__
        raise NetworkError("network error (%s)" % detail) from None
    try:
        return json.loads(body.decode())
    except ValueError:
        raise WhoopError("WHOOP sent an unreadable response") from None


def token_request(params):
    """POST to the token endpoint. Not retried here: the grant may be spent.

    The plugin does retry after a NetworkError. Its next scheduled run would
    send the same refresh token anyway, so that is no riskier.
    """
    request = urllib.request.Request(
        TOKEN_URL, data=urllib.parse.urlencode(params).encode())
    try:
        response = _request_json(request)
    except urllib.error.HTTPError as e:
        code = _oauth_error(e)
        reason = "HTTP %d%s" % (e.code, ", " + code if code else "")
        if e.code in (400, 401):
            raise SignInNeeded("WHOOP rejected the sign-in (%s)" % reason) from None
        raise WhoopError("token request failed (%s)" % reason) from None
    try:
        if not (response["access_token"] and response["refresh_token"]):
            raise ValueError
        float(response["expires_in"])
    except (KeyError, TypeError, ValueError):
        raise WhoopError("WHOOP sent an incomplete token response") from None
    return response


def save_tokens(response):
    """Store a token response. The caller must hold lock()."""
    tokens = {
        "access_token": response["access_token"],
        "refresh_token": response["refresh_token"],
        "expires_at": int(time.time() + float(response["expires_in"])),
    }
    keychain_write("tokens", tokens)
    return tokens


def _stored_tokens():
    tokens = keychain_read("tokens")
    if tokens is None:
        raise SignInNeeded("not signed in")
    return tokens


def _fresh(tokens):
    return tokens["expires_at"] - time.time() > REFRESH_MARGIN


def get_access_token():
    tokens = _stored_tokens()
    if _fresh(tokens):
        return tokens["access_token"]
    with lock():
        tokens = _stored_tokens()  # another process may have just refreshed
        if _fresh(tokens):
            return tokens["access_token"]
        client = keychain_read("client")
        if client is None:
            raise SignInNeeded("not signed in")
        response = token_request({
            "grant_type": "refresh_token",
            "refresh_token": tokens["refresh_token"],
            "scope": "offline",
            "client_id": client["client_id"],
            "client_secret": client["client_secret"],
        })
        return save_tokens(response)["access_token"]


def latest_cycle(access_token):
    """The newest cycle record, or None if there are none."""
    request = urllib.request.Request(
        CYCLE_URL, headers={"Authorization": "Bearer " + access_token})
    try:
        response = _request_json(request)
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise Unauthorized("WHOOP refused the access token (HTTP 401)") from None
        raise WhoopError("cycle request failed (HTTP %d)" % e.code) from None
    try:
        records = response["records"]
        record = records[0] if records else None
        if record is not None and not isinstance(record, dict):
            raise TypeError
    except (KeyError, TypeError, IndexError):
        raise WhoopError("WHOOP sent an unexpected cycle response") from None
    return record
