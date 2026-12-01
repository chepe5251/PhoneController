import unittest
from unittest import mock

from phonecontroller import keys, security


class HostOriginTests(unittest.TestCase):
    def test_host(self):
        for host in ("127.0.0.1:8790", "localhost:8790", "[::1]:8790", "LOCALHOST:8790"):
            self.assertTrue(security.host_ok(host, 8790), host)
        for host in (None, "", "127.0.0.1", "127.0.0.1:8791", "evil.com:8790", "127.0.0.1.evil.com:8790"):
            self.assertFalse(security.host_ok(host, 8790), host)

    def test_origin(self):
        ok = [{}, {"Origin": "http://127.0.0.1:8790"}, {"Sec-Fetch-Site": "same-origin"}, {"Sec-Fetch-Site": "none"}]
        for headers in ok:
            self.assertTrue(security.origin_ok(headers, 8790), headers)
        bad = [{"Origin": "https://evil.com"}, {"Origin": "http://127.0.0.1:9999"}, {"Origin": "null"},
               {"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "same-site"}]
        for headers in bad:
            self.assertFalse(security.origin_ok(headers, 8790), headers)

    def test_token_equal(self):
        self.assertTrue(security.token_equal("abc", "abc"))
        self.assertFalse(security.token_equal("abc", "abd"))
        self.assertFalse(security.token_equal("", ""))
        self.assertFalse(security.token_equal(None, "abc"))


class AdminSessionTests(unittest.TestCase):
    def test_code_is_single_use(self):
        admin = security.AdminSessions()
        code = admin.new_code()
        session = admin.redeem(code)
        self.assertTrue(session)
        self.assertTrue(admin.valid(session))
        self.assertIsNone(admin.redeem(code))
        self.assertIsNone(admin.redeem("inventado"))
        self.assertFalse(admin.valid("inventado"))

    def test_code_expires(self):
        admin = security.AdminSessions()
        with mock.patch("phonecontroller.security.time.time", return_value=1000.0):
            code = admin.new_code()
        with mock.patch("phonecontroller.security.time.time", return_value=1000.0 + security.LOGIN_CODE_TTL + 1):
            self.assertIsNone(admin.redeem(code))

    def test_session_expires(self):
        admin = security.AdminSessions()
        with mock.patch("phonecontroller.security.time.time", return_value=1000.0):
            session = admin.redeem(admin.new_code())
        with mock.patch("phonecontroller.security.time.time", return_value=1000.0 + security.SESSION_TTL + 1):
            self.assertFalse(admin.valid(session))


class ComboTests(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(keys.parse_combo("ctrl+shift+esc"), [0x11, 0x10, 0x1B])
        self.assertEqual(keys.parse_combo("Win + E"), [0x5B, ord("E")])
        self.assertEqual(keys.parse_combo("f5"), [0x74])
        self.assertEqual(keys.parse_combo("f24"), [0x87])
        self.assertEqual(keys.parse_combo("ctrl+plus"), [0x11, 0xBB])
        self.assertEqual(keys.parse_combo("alt+1"), [0x12, ord("1")])
        self.assertEqual(keys.parse_combo("media_play_pause"), [0xB3])

    def test_invalid(self):
        for text in ("", "   ", "ctrl+", "ctrl++", "f25", "ctrl+ctrl", "a+b+c+d+e+f", "hyper+x", None, 5):
            with self.assertRaises(ValueError, msg=repr(text)):
                keys.parse_combo(text)


if __name__ == "__main__":
    unittest.main()
