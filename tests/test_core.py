"""Unit tests for the pure helpers (no network, no cookies)."""
import json
import tempfile
import unittest
from pathlib import Path

from uc_drive_dl.core import cookie_header, load_cookies, parse_pwd_id, safe_name
from uc_drive_dl.ui import fmt_size, parse_selection


class TestParsePwdId(unittest.TestCase):
    def test_share_url(self):
        self.assertEqual(parse_pwd_id("https://drive.ucweb.com/s/abc12345?la=id"), "abc12345")

    def test_share_path(self):
        self.assertEqual(parse_pwd_id("https://drive.ucweb.com/share/abc12345"), "abc12345")

    def test_pwd_id_param(self):
        self.assertEqual(parse_pwd_id("https://x/?pwd_id=zzz99999"), "zzz99999")

    def test_missing_exits(self):
        with self.assertRaises(SystemExit):
            parse_pwd_id("https://drive.ucweb.com/")


class TestSafeName(unittest.TestCase):
    def test_strips_reserved(self):
        self.assertEqual(safe_name([], "a/b:c*d?.mp4"), Path("a_b_c_d_.mp4"))

    def test_keeps_folder_parts(self):
        self.assertEqual(safe_name(["folder"], "video 1.mp4"), Path("folder", "video 1.mp4"))

    def test_empty_fallback(self):
        self.assertEqual(safe_name([], "   "), Path("video"))


class TestFmtSize(unittest.TestCase):
    def test_mb(self):
        self.assertEqual(fmt_size(1048576 * 3 // 2), "1.5 MB")

    def test_gb(self):
        self.assertEqual(fmt_size(1 << 30), "1.00 GB")

    def test_zero(self):
        self.assertEqual(fmt_size(0), "0.0 MB")


class TestParseSelection(unittest.TestCase):
    def test_empty_means_all(self):
        self.assertEqual(parse_selection("", 4), [1, 2, 3, 4])

    def test_ranges_and_list(self):
        self.assertEqual(parse_selection("1,3,5-7", 10), [1, 3, 5, 6, 7])

    def test_out_of_range_and_junk(self):
        self.assertEqual(parse_selection("0,2,9,x,4-5", 5), [2, 4, 5])

    def test_duplicates_collapse(self):
        self.assertEqual(parse_selection("2,2,1-2", 3), [1, 2])


class TestCookies(unittest.TestCase):
    def test_netscape(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "cookies.txt"
            p.write_text("# Netscape HTTP Cookie File\n"
                         ".ucweb.com\tTRUE\t/\tTRUE\t0\t__puus\tabc\n")
            ck = load_cookies(str(p))
            self.assertEqual(ck[0]["name"], "__puus")
            self.assertEqual(ck[0]["domain"], ".ucweb.com")

    def test_extension_export(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "cookies.txt"
            p.write_text("__pus\tabc\t.ucweb.com\t/\t2026-12-26T10:48:36.435Z\n")
            ck = load_cookies(str(p))
            self.assertEqual(ck[0]["name"], "__pus")
            self.assertEqual(ck[0]["domain"], ".ucweb.com")

    def test_json(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "cookies.json"
            p.write_text(json.dumps([{"name": "a", "value": "1", "domain": ".ucweb.com"}]))
            ck = load_cookies(str(p))
            self.assertEqual(ck, [{"name": "a", "value": "1", "domain": ".ucweb.com",
                                   "path": "/", "expires": -1, "httpOnly": False,
                                   "secure": True}])

    def test_header_dedupes(self):
        ck = [{"name": "a", "value": "1"}, {"name": "a", "value": "2"},
              {"name": "b", "value": "3"}]
        self.assertEqual(cookie_header(ck), "a=1; b=3")


if __name__ == "__main__":
    unittest.main()
