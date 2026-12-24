import io
import json
import tempfile
import time
import unittest
import urllib.error
from unittest import mock

import whoop


def body(data):
    return io.BytesIO(json.dumps(data).encode())


def http_error(status, data):
    return urllib.error.HTTPError("https://example.invalid", status, "", {}, body(data))


def tokens(expires_in, name="old"):
    return {"access_token": name + "-access", "refresh_token": name + "-refresh",
            "expires_at": int(time.time()) + expires_in}


NEW = {"access_token": "new-access", "refresh_token": "new-refresh", "expires_in": 3600}


class FakeKeychainCase(unittest.TestCase):
    """No test here touches the real Keychain, network or lock file."""

    def setUp(self):
        self.store = {"client": {"client_id": "id", "client_secret": "secret"}}
        lock_dir = tempfile.TemporaryDirectory()
        self.addCleanup(lock_dir.cleanup)
        for name, value in (("LOCK_DIR", lock_dir.name),
                            ("keychain_read", self.store.get),
                            ("keychain_write", self.store.__setitem__)):
            patcher = mock.patch.object(whoop, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch("urllib.request.urlopen")
        self.urlopen = patcher.start()
        self.addCleanup(patcher.stop)


class CycleTests(FakeKeychainCase):
    def test_normal_count(self):
        self.urlopen.return_value = body({"records": [{"step_count": 8234}]})
        self.assertEqual(whoop.latest_cycle("t")["step_count"], 8234)
        request = self.urlopen.call_args[0][0]
        self.assertEqual(request.get_header("User-agent"), "menubar-steps/1.0")
        self.assertEqual(request.get_header("Authorization"), "Bearer t")

    def test_null_count(self):
        self.urlopen.return_value = body({"records": [{"step_count": None}]})
        self.assertIsNone(whoop.latest_cycle("t")["step_count"])

    def test_no_records(self):
        self.urlopen.return_value = body({"records": []})
        self.assertIsNone(whoop.latest_cycle("t"))

    def test_401(self):
        self.urlopen.side_effect = http_error(401, {})
        with self.assertRaises(whoop.Unauthorized):
            whoop.latest_cycle("t")


class TokenTests(FakeKeychainCase):
    def test_unexpired_token_is_not_refreshed(self):
        self.store["tokens"] = tokens(3600)
        self.assertEqual(whoop.get_access_token(), "old-access")
        self.urlopen.assert_not_called()

    def test_expiring_token_is_refreshed_and_saved(self):
        self.store["tokens"] = tokens(200)
        self.urlopen.return_value = body(NEW)
        self.assertEqual(whoop.get_access_token(), "new-access")
        self.assertEqual(self.store["tokens"]["refresh_token"], "new-refresh")
        self.assertEqual(self.urlopen.call_args[1]["timeout"], 30)

    def test_no_second_refresh_after_another_process_refreshed(self):
        reads = [tokens(-10), tokens(3600, "other")]
        with mock.patch.object(whoop, "keychain_read", lambda account: reads.pop(0)):
            self.assertEqual(whoop.get_access_token(), "other-access")
        self.urlopen.assert_not_called()

    def test_rejected_refresh(self):
        for status in (400, 401):
            self.store["tokens"] = tokens(-10)
            self.urlopen.side_effect = http_error(status, {"error": "invalid_grant"})
            with self.assertRaisesRegex(whoop.SignInNeeded, "invalid_grant"):
                whoop.get_access_token()

    def test_server_error_is_not_sign_in(self):
        self.store["tokens"] = tokens(-10)
        self.urlopen.side_effect = http_error(503, {})
        with self.assertRaisesRegex(whoop.WhoopError, "503"):
            whoop.get_access_token()

    def test_network_failure_does_not_retry_refresh(self):
        self.store["tokens"] = tokens(-10)
        self.urlopen.side_effect = urllib.error.URLError(OSError("down"))
        with self.assertRaisesRegex(whoop.WhoopError, "network"):
            whoop.get_access_token()
        self.assertEqual(self.urlopen.call_count, 1)

    def test_nothing_stored(self):
        with self.assertRaises(whoop.SignInNeeded):
            whoop.get_access_token()


class KeychainTests(unittest.TestCase):
    """Real Keychain round trip under a throwaway service name."""

    def setUp(self):
        patcher = mock.patch.object(whoop, "SERVICE", "menubar-steps-selftest")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.delete)

    def delete(self):
        whoop._security(["delete-generic-password", "-s", "menubar-steps-selftest",
                         "-a", "tokens"])

    def test_round_trip(self):
        data = {"access_token": "a" * 1500, "refresh_token": "r" * 1500,
                "odd": "\"quotes\" \\slashes\\ $HOME 'x' ; é"}
        whoop.keychain_write("tokens", data)
        self.assertEqual(whoop.keychain_read("tokens"), data)
        whoop.keychain_write("tokens", {"access_token": "b"})  # update in place
        self.assertEqual(whoop.keychain_read("tokens"), {"access_token": "b"})
        self.delete()
        self.assertIsNone(whoop.keychain_read("tokens"))

    def test_longest_command_and_too_long(self):
        overhead = len('add-generic-password -U -a tokens -s menubar-steps-selftest'
                       ' -w "{\\"t\\":\\"\\"}"\n')
        longest = {"t": "a" * (whoop.MAX_COMMAND - overhead)}
        whoop.keychain_write("tokens", longest)
        self.assertEqual(whoop.keychain_read("tokens"), longest)
        with self.assertRaisesRegex(whoop.WhoopError, "too long"):
            whoop.keychain_write("tokens", {"t": longest["t"] + "a"})
        self.assertEqual(whoop.keychain_read("tokens"), longest)  # untouched


if __name__ == "__main__":
    unittest.main()
