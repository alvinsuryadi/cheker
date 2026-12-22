import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from linkchecker.engine import (
    LinkChecker,
    apply_filter_rules,
    extract_invite_code,
    normalize_link,
    summarize_results,
)
from linkchecker.storage import (
    export_csv,
    export_deleted_csv,
    export_excel,
    export_valid_txt,
    save_results,
)


class TestLinkChecker(unittest.TestCase):
    def test_normalize_and_extract(self):
        self.assertEqual(
            normalize_link("chat.whatsapp.com/AbCdEf12345?mode=ac_t"),
            "https://chat.whatsapp.com/AbCdEf12345",
        )
        self.assertEqual(extract_invite_code("https://chat.whatsapp.com/AbCdEf12345"), "AbCdEf12345")
        self.assertIsNone(normalize_link("https://example.com/abc"))

    def test_filter_rules(self):
        kept = apply_filter_rules({"link": "a", "status": "REACHABLE", "members": 50}, min_members=50)
        self.assertEqual(kept["decision"], "KEEP")
        self.assertEqual(kept["status"], "VALID")

        small = apply_filter_rules({"link": "b", "status": "REACHABLE", "members": 49}, min_members=50)
        self.assertEqual(small["decision"], "DELETE")
        self.assertEqual(small["status"], "REMOVED_SMALL_GROUP")

        dead = apply_filter_rules({"link": "c", "status": "DEAD", "members": None}, min_members=50)
        self.assertEqual(dead["decision"], "DELETE")
        self.assertEqual(dead["status"], "REMOVED_DEAD")

        unk_keep = apply_filter_rules(
            {"link": "d", "status": "REACHABLE", "members": None},
            min_members=50,
            remove_unknown_members=False,
        )
        self.assertEqual(unk_keep["decision"], "KEEP")
        self.assertEqual(unk_keep["status"], "VALID_MEMBERS_UNKNOWN")

        unk_del = apply_filter_rules(
            {"link": "e", "status": "REACHABLE", "members": None},
            min_members=50,
            remove_unknown_members=True,
        )
        self.assertEqual(unk_del["decision"], "DELETE")
        self.assertEqual(unk_del["status"], "REMOVED_UNKNOWN_MEMBERS")

        retry = apply_filter_rules({"link": "f", "status": "TIMEOUT", "members": None}, min_members=50)
        self.assertEqual(retry["decision"], "RETRY")

    def test_checker_wa_web_mode_and_storage(self):
        checker = LinkChecker(delay=1.0, min_members=50, mode="wa-web")
        responses = {
            "VALID12345": {"status": "REACHABLE", "group_name": "Grup Besar", "members": 120, "note": "ok"},
            "SMALL12345": {"status": "REACHABLE", "group_name": "Grup Kecil", "members": 12, "note": "ok"},
            "DEAD123456": {"status": "DEAD", "group_name": "", "members": None, "note": "revoked"},
        }

        def fake_post(url, json=None, timeout=None):
            mock_resp = MagicMock()
            mock_resp.status_code = 200
            mock_resp.json.return_value = responses[json["code"]]
            return mock_resp

        checker.session.post = fake_post
        results = [
            checker.check("https://chat.whatsapp.com/VALID12345"),
            checker.check("https://chat.whatsapp.com/SMALL12345"),
            checker.check("https://chat.whatsapp.com/DEAD123456"),
            checker.check("not-a-whatsapp-link"),
        ]

        summary = summarize_results(results)
        self.assertEqual(summary["valid"], 1)
        self.assertEqual(summary["deleted_small"], 1)
        self.assertEqual(summary["deleted_dead"], 2)
        self.assertEqual(summary["deleted_total"], 3)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            db_path = tmp_dir / "history.db"
            csv_path = tmp_dir / "all.csv"
            valid_path = tmp_dir / "valid.txt"
            deleted_path = tmp_dir / "deleted.csv"
            xlsx_path = tmp_dir / "report.xlsx"

            save_results(results, db_path=db_path)
            export_csv(results, csv_path)
            kept_count = export_valid_txt(results, valid_path)
            del_count = export_deleted_csv(results, deleted_path)
            xlsx_ok = export_excel(results, xlsx_path)

            self.assertEqual(kept_count, 1)
            self.assertEqual(del_count, 3)
            self.assertTrue(xlsx_ok)
            self.assertEqual(valid_path.read_text(encoding="utf-8").strip(), "https://chat.whatsapp.com/VALID12345")
            self.assertTrue(csv_path.exists())
            self.assertTrue(deleted_path.exists())
            self.assertTrue(xlsx_path.exists())


if __name__ == "__main__":
    unittest.main()
