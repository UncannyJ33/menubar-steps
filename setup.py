#!/usr/bin/python3
"""One-time WHOOP sign-in, then print today's steps to check the data."""
import datetime
import getpass
import html
import http.server
import secrets
import socket
import sys
import time
import urllib.parse
import webbrowser

import whoop

PORT = 8080
REDIRECT_URI = "http://localhost:%d/callback" % PORT
SCOPES = "read:cycles offline"
WAIT = 300


class SetupFailed(Exception):
    pass


def clean(text):
    """Make callback text safe to print in a terminal."""
    return "".join(c for c in text if c.isprintable())[:200]


class CallbackHandler(http.server.BaseHTTPRequestHandler):
    timeout = 5  # drop stalled connections

    def log_message(self, *args):
        pass  # the default log would print the auth code

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        if url.path != "/callback":
            return self.reply(404, "Not found")
        query = urllib.parse.parse_qs(url.query)
        state = query.get("state", [""])[0]
        if not secrets.compare_digest(state.encode(), self.server.state.encode()):
            return self.reply(400, "State does not match")
        if "error" in query:
            message = clean(query["error"][0])
            if "error_description" in query:
                message += ": " + clean(query["error_description"][0])
            self.server.error = message
            return self.reply(200, "Sign-in failed. " + message)
        if "code" not in query:
            return self.reply(400, "No code in callback")
        self.server.code = query["code"][0]
        self.reply(200, "Signed in. You can close this tab and return to Terminal.")

    def reply(self, status, message):
        body = ("<!doctype html><meta charset=utf-8><p>%s</p>"
                % html.escape(message)).encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def start_server(state):
    busy = "Port %d is already in use. Quit whatever is using it and try again." % PORT
    # The browser may try ::1 first, so check every address localhost has.
    try:
        socket.create_connection(("localhost", PORT), timeout=1).close()
    except OSError:
        pass  # nothing answered, so the port is free to use
    else:
        raise SetupFailed(busy)
    try:
        server = http.server.HTTPServer(("127.0.0.1", PORT), CallbackHandler)
    except OSError as e:
        raise SetupFailed("%s (%s)" % (busy, e.strerror)) from None
    server.state, server.code, server.error = state, None, None
    server.timeout = 1
    return server


def wait_for_code(server):
    deadline = time.monotonic() + WAIT
    while time.monotonic() < deadline:
        server.handle_request()
        if server.error:
            raise SetupFailed("WHOOP returned an error: " + server.error)
        if server.code:
            return server.code
    raise SetupFailed(
        "Timed out waiting for the browser. If WHOOP's page showed a redirect "
        "URI error, %s may not be allowed or is not registered exactly."
        % REDIRECT_URI)


def ask_credentials():
    try:
        saved = whoop.keychain_read("client")
    except whoop.WhoopError as e:
        # A bad saved item must not block sign-in, which overwrites it.
        print("%s. Enter the credentials again." % e, file=sys.stderr)
        saved = None
    if saved:
        print("Press Return at both prompts to keep the saved credentials.")
    client_id = getpass.getpass("WHOOP client ID (hidden): ").strip()
    client_secret = getpass.getpass("WHOOP client secret (hidden): ").strip()
    if saved and not client_id and not client_secret:
        return saved
    if not client_id or not client_secret:
        raise SetupFailed("Both the client ID and the client secret are required.")
    return {"client_id": client_id, "client_secret": client_secret}


def sign_in():
    client = ask_credentials()
    state = secrets.token_hex(4)  # WHOOP requires exactly 8 characters
    url = whoop.AUTH_URL + "?" + urllib.parse.urlencode({
        "response_type": "code",
        "client_id": client["client_id"],
        "redirect_uri": REDIRECT_URI,
        "scope": SCOPES,
        "state": state,
    })
    with start_server(state) as server:
        print("Opening your browser. If it does not open, visit:\n" + url)
        webbrowser.open(url)
        code = wait_for_code(server)
    response = whoop.token_request({
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": REDIRECT_URI,
        "client_id": client["client_id"],
        "client_secret": client["client_secret"],
    })
    with whoop.lock():
        whoop.keychain_write("client", client)
        whoop.save_tokens(response)


def local_time(stamp):
    if not stamp:
        return "unknown"
    try:
        parsed = datetime.datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return "unreadable (%s)" % stamp
    return parsed.astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")


def report(cycle):
    record = cycle or {}
    steps = record.get("step_count")
    if steps is not None:
        print("Steps:         {:,}".format(steps))
    elif cycle and "step_count" not in cycle:
        print("Steps:         no step data yet (no step_count field in the cycle)")
    else:
        print("Steps:         no step data yet")
    if cycle:
        print("updated_at:    %s" % record.get("updated_at"))
        print("  local:       %s" % local_time(record.get("updated_at")))


def main():
    try:
        sign_in()
    except (SetupFailed, whoop.SignInNeeded, whoop.WhoopError) as e:
        print(e, file=sys.stderr)
        return 1
    print("Signed in. Tokens saved to your Keychain.")
    try:
        report(whoop.latest_cycle(whoop.get_access_token()))
    except (whoop.SignInNeeded, whoop.WhoopError) as e:
        print("Sign-in worked and tokens were saved, but fetching steps failed: %s" % e,
              file=sys.stderr)
        return 1
    print("Now choose Refresh now in the menu bar.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.", file=sys.stderr)
        sys.exit(130)
