#!/usr/bin/python3
"""SwiftBar plugin: today's WHOOP step count in the menu bar.

Nothing here may write the step count anywhere but stdout (see PRIVACY.md).
"""
import json
import os
import sys
import time

# SwiftBar runs this through a symlink; the other files sit beside the target.
REPO = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, REPO)
try:
    import whoop
except Exception as e:
    print("-\n---\nCannot load whoop.py (%s). Symlink this file, do not copy it."
          % type(e).__name__)
    sys.exit(0)

DEFAULT_GOAL = 10000
RETRY_DELAYS = (3, 3)


def load_goal():
    """Return (goal, warning or None)."""
    try:
        with open(os.path.join(REPO, "config.json")) as f:
            goal = json.load(f)["goal"]
        if type(goal) is int and goal > 0:
            return goal, None
    except (OSError, ValueError, KeyError, TypeError):
        pass  # reported by the warning below
    return DEFAULT_GOAL, ('config.json needs a positive whole "goal"; using {:,}'
                          .format(DEFAULT_GOAL))


def fetch():
    token = whoop.get_access_token()
    try:
        return whoop.latest_cycle(token)
    except whoop.Unauthorized:
        # Another process may have refreshed, which revokes the token we held.
        newer = whoop.get_access_token()
        if newer != token:
            try:
                return whoop.latest_cycle(newer)
            except whoop.Unauthorized:
                pass  # a current token was refused too
        raise whoop.SignInNeeded("WHOOP refused the access token") from None


def fetch_with_retry():
    for delay in RETRY_DELAYS:
        try:
            return fetch()
        except whoop.NetworkError:
            time.sleep(delay)
    return fetch()


def clean(text):
    """Keep dynamic text from breaking SwiftBar's line format."""
    return " ".join(str(text).replace("|", " ").split())


def layout(title, rows, sign_in="Sign in again"):
    # param0 rather than bash=setup.py: SwiftBar shell-quotes params properly.
    return "\n".join(
        ["%s | sfimage=figure.walk" % title, "---"] + rows + [
            "---",
            "Refresh now | refresh=true",
            '%s | bash="/usr/bin/python3" param0="%s" terminal=true'
            % (sign_in, os.path.join(REPO, "setup.py")),
        ])


def menu():
    try:
        cycle = fetch_with_retry()
    except whoop.SignInNeeded as e:
        return layout("Sign in", [clean(e)], "Sign in")
    except whoop.WhoopError as e:
        return layout("-", [clean(e)])
    steps = (cycle or {}).get("step_count")
    if steps is None:
        return layout("-", ["No step data yet"])
    goal, warning = load_goal()
    rows = [
        "{}% of {:,} goal".format(steps * 100 // goal, goal),
        "{:,} steps remaining".format(goal - steps) if steps < goal else "Goal reached",
    ]
    if warning:
        rows.append(warning)
    return layout("{:,}".format(steps), rows)


def main():
    try:
        output = menu()
    except Exception as e:
        # Type only: the text of an unexpected error could contain anything.
        output = layout("-", ["Unexpected error (%s)" % type(e).__name__])
    print(output)


if __name__ == "__main__":
    main()
