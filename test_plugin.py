import importlib.util
import os
import shutil
import subprocess
import tempfile
import unittest
import urllib.error
from unittest import mock

import whoop
from test_whoop import NEW, FakeKeychainCase, body, http_error, tokens

REPO = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("steps", os.path.join(REPO, "steps.10m.py"))
steps = importlib.util.module_from_spec(spec)
spec.loader.exec_module(steps)


def cycle(count):
    return body({"records": [{"step_count": count}]})


class PluginTests(FakeKeychainCase):
    def setUp(self):
        super().setUp()
        self.store["tokens"] = tokens(3600)
        patcher = mock.patch("time.sleep")
        self.sleep = patcher.start()
        self.addCleanup(patcher.stop)

    def run_plugin(self, *responses):
        self.urlopen.side_effect = responses
        lines = steps.menu().split("\n")
        return lines[0].split(" |")[0], "\n".join(lines[1:])

    def test_normal_count(self):
        title, menu = self.run_plugin(cycle(6240))
        self.assertEqual(title, "6,240")
        self.assertIn("62% of 10,000 goal", menu)
        self.assertIn("3,760 steps remaining", menu)
        self.assertIn('param0="%s"' % os.path.join(steps.REPO, "setup.py"), menu)

    def test_zero_is_a_count(self):
        title, menu = self.run_plugin(cycle(0))
        self.assertEqual(title, "0")
        self.assertIn("10,000 steps remaining", menu)

    def test_goal_reached(self):
        title, menu = self.run_plugin(cycle(12000))
        self.assertIn("120% of 10,000 goal", menu)
        self.assertIn("Goal reached", menu)

    def test_no_data(self):
        for response in (cycle(None), body({"records": [{}]}), body({"records": []})):
            title, menu = self.run_plugin(response)
            self.assertEqual(title, "-")
            self.assertIn("No step data yet", menu)

    def test_expired_token_is_refreshed(self):
        self.store["tokens"] = tokens(-10)
        title, _ = self.run_plugin(body(NEW), cycle(5))
        self.assertEqual(title, "5")
        self.assertEqual(self.store["tokens"]["access_token"], "new-access")

    def test_rejected_refresh(self):
        self.store["tokens"] = tokens(-10)
        title, menu = self.run_plugin(http_error(400, {"error": "invalid_grant"}))
        self.assertEqual(title, "Sign in")
        self.assertIn("invalid_grant", menu)
        self.assertIn("Sign in | bash=", menu)

    def test_network_failure_tries_three_times(self):
        down = urllib.error.URLError(OSError("down"))
        title, menu = self.run_plugin(down, down, down)
        self.assertEqual(title, "-")
        self.assertIn("network error", menu)
        self.assertEqual(self.urlopen.call_count, 3)
        self.assertEqual(self.sleep.call_count, 2)

    def test_recovers_on_second_attempt(self):
        self.store["tokens"] = tokens(-10)
        title, _ = self.run_plugin(urllib.error.URLError(OSError("dns")), body(NEW), cycle(7))
        self.assertEqual(title, "7")

    def test_server_error_is_not_retried(self):
        title, menu = self.run_plugin(http_error(503, {}))
        self.assertEqual(title, "-")
        self.assertIn("503", menu)
        self.assertEqual(self.urlopen.call_count, 1)

    def test_401_with_newer_token_tries_again(self):
        with mock.patch.object(whoop, "get_access_token", side_effect=["a", "b"]):
            title, _ = self.run_plugin(http_error(401, {}), cycle(9))
        self.assertEqual(title, "9")

    def test_401_needs_sign_in(self):
        with mock.patch.object(whoop, "get_access_token", side_effect=["a", "b"]):
            title, _ = self.run_plugin(http_error(401, {}), http_error(401, {}))
        self.assertEqual(title, "Sign in")
        title, _ = self.run_plugin(http_error(401, {}))  # same token stored
        self.assertEqual(title, "Sign in")

    def test_bad_config(self):
        with tempfile.TemporaryDirectory() as folder:
            with mock.patch.object(steps, "REPO", folder):
                for text in (None, "nonsense", "[]", "{}", '{"goal": 0}',
                             '{"goal": "5000"}', '{"goal": true}', '{"goal": 1.5}'):
                    if text is not None:
                        with open(os.path.join(folder, "config.json"), "w") as f:
                            f.write(text)
                    title, menu = self.run_plugin(cycle(100))
                    self.assertEqual(title, "100", text)
                    self.assertIn("1% of 10,000 goal", menu, text)
                    self.assertIn("config.json needs", menu, text)

    def test_unexpected_exception_shows_type_only(self):
        with mock.patch.object(steps, "fetch", side_effect=RuntimeError("private|detail")):
            with mock.patch("builtins.print") as printed:
                steps.main()
        output = printed.call_args[0][0]
        self.assertIn("Unexpected error (RuntimeError)", output)
        self.assertNotIn("private", output)

    def test_dynamic_text_cannot_break_the_format(self):
        self.assertEqual(steps.clean("a|b\nc"), "a b c")


class SymlinkTests(unittest.TestCase):
    def test_runs_through_a_symlink(self):
        """A stand-in whoop.py, so the subprocess cannot reach real tokens."""
        with tempfile.TemporaryDirectory() as folder:
            repo = os.path.join(folder, "my repo")
            plugins = os.path.join(folder, "plugins")
            os.mkdir(repo)
            os.mkdir(plugins)
            shutil.copy(os.path.join(REPO, "steps.10m.py"), repo)
            with open(os.path.join(repo, "whoop.py"), "w") as f:
                f.write("def get_access_token():\n    return 't'\n"
                        "def latest_cycle(token):\n    return {'step_count': 1234}\n")
            link = os.path.join(plugins, "steps.10m.py")
            os.symlink(os.path.join(repo, "steps.10m.py"), link)
            result = subprocess.run([link], capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertIn("1,234 | sfimage=figure.walk", result.stdout)
        self.assertIn("my repo/setup.py", result.stdout)


if __name__ == "__main__":
    unittest.main()
