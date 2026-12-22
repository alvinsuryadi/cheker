import csv
import sqlite3
from pathlib import Path

DB_PATH = Path("link_checker_history.db")
REPORT_FIELDS = ["link", "decision", "status", "group_name", "members", "http_status", "source", "note"]


def save_results(results, db_path=DB_PATH):
    with sqlite3.connect(str(db_path)) as con:
        con.execute(
            """CREATE TABLE IF NOT EXISTS checks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                link TEXT,
                decision TEXT,
                status TEXT,
                group_name TEXT,
                members INTEGER,
                http_status INTEGER,
                source TEXT,
                note TEXT,
                checked_at DATETIME DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        cols = {row[1] for row in con.execute("PRAGMA table_info(checks)").fetchall()}
        if "decision" not in cols:
            con.execute("ALTER TABLE checks ADD COLUMN decision TEXT")
        if "source" not in cols:
            con.execute("ALTER TABLE checks ADD COLUMN source TEXT")

        rows = [
            {
                "link": item.get("link", ""),
                "decision": item.get("decision", ""),
                "status": item.get("status", ""),
                "group_name": item.get("group_name", ""),
                "members": item.get("members"),
                "http_status": item.get("http_status"),
                "source": item.get("source", ""),
                "note": item.get("note", ""),
            }
            for item in results
        ]
        con.executemany(
            """INSERT INTO checks
            (link, decision, status, group_name, members, http_status, source, note)
            VALUES (:link, :decision, :status, :group_name, :members, :http_status, :source, :note)""",
            rows,
        )


def export_csv(results, path):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=REPORT_FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(results)


def export_valid_txt(results, path):
    valid_links = [item["link"] for item in results if item.get("decision") == "KEEP"]
    Path(path).write_text("\n".join(valid_links) + ("\n" if valid_links else ""), encoding="utf-8")
    return len(valid_links)


def export_deleted_csv(results, path):
    deleted = [item for item in results if item.get("decision") == "DELETE"]
    export_csv(deleted, path)
    return len(deleted)


def export_excel(results, path):
    try:
        from openpyxl import Workbook
    except ImportError:
        return False

    wb = Workbook()
    ws_valid = wb.active
    ws_valid.title = "Valid (Lolos)"
    ws_deleted = wb.create_sheet("Dihapus (Mati & <50)")
    ws_all = wb.create_sheet("Semua Hasil")

    for ws, subset in (
        (ws_valid, [r for r in results if r.get("decision") == "KEEP"]),
        (ws_deleted, [r for r in results if r.get("decision") == "DELETE"]),
        (ws_all, results),
    ):
        ws.append(REPORT_FIELDS)
        for r in subset:
            ws.append([r.get(field) for field in REPORT_FIELDS])

    wb.save(path)
    return True
