import argparse
import sys
from pathlib import Path
from linkchecker.engine import LinkChecker, get_bridge_status, summarize_results
from linkchecker.storage import (
    save_results,
    export_csv,
    export_valid_txt,
    export_deleted_csv,
    export_excel,
)


def main():
    p = argparse.ArgumentParser(description="WhatsApp Group Link Checker (Filter Mati & <50 Anggota)")
    p.add_argument("input", help="File TXT berisi link grup WhatsApp (satu link per baris)")
    p.add_argument("--min-members", type=int, default=50, help="Minimal jumlah anggota agar link dipertahankan (default: 50)")
    p.add_argument("--delay", type=float, default=2.0, help="Jeda antar permintaan dalam detik (default: 2.0)")
    p.add_argument("--mode", choices=["auto", "wa-web", "http"], default="auto", help="Mode pengecekan (default: auto)")
    p.add_argument("--bridge-url", default="http://127.0.0.1:8765", help="URL WhatsApp Web Bridge")
    p.add_argument("--remove-unknown", action="store_true", help="Hapus juga link jika jumlah anggota tidak terdeteksi")
    p.add_argument("--output", default="hasil_pemeriksaan.csv", help="File CSV laporan lengkap")
    p.add_argument("--valid-output", default="valid_links.txt", help="File TXT berisi link valid yang lolos")
    p.add_argument("--deleted-output", default="deleted_links.csv", help="File CSV berisi link yang dihapus")
    p.add_argument("--excel-output", default="hasil_pemeriksaan.xlsx", help="File Excel laporan (opsional)")
    a = p.parse_args()

    input_path = Path(a.input)
    if not input_path.exists():
        print(f"File tidak ditemukan: {input_path}", file=sys.stderr)
        sys.exit(1)

    if a.mode == "wa-web":
        st = get_bridge_status(a.bridge_url)
        if not st.get("connected"):
            print(
                f"WhatsApp Web Bridge di {a.bridge_url} belum terhubung (status: {st.get('status')}).\n"
                "Jalankan terlebih dahulu: node wa_bridge/server.js lalu scan QR Code.",
                file=sys.stderr,
            )
            sys.exit(2)

    links = list(dict.fromkeys(x.strip() for x in input_path.read_text(encoding="utf-8-sig").splitlines() if x.strip()))
    print(f"Total link unik: {len(links)} | Minimal anggota: {a.min_members} | Mode: {a.mode}")

    def progress(i, total, item):
        members_txt = str(item["members"]) if item.get("members") is not None else "?"
        name = (item.get("group_name") or "-")[:30]
        print(f"[{i}/{total}] {item['decision']:6s} | {item['status']:22s} | anggota={members_txt:>4s} | {name} | {item['link']}")

    checker = LinkChecker(
        delay=a.delay,
        min_members=a.min_members,
        mode=a.mode,
        bridge_url=a.bridge_url,
        remove_unknown_members=a.remove_unknown,
    )
    results = checker.check_many(links, progress)

    save_results(results)
    export_csv(results, a.output)
    kept_count = export_valid_txt(results, a.valid_output)
    del_count = export_deleted_csv(results, a.deleted_output)
    xlsx_ok = export_excel(results, a.excel_output)

    s = summarize_results(results)
    print("\n=== RINGKASAN ===")
    print(f"Total diperiksa       : {s['total']}")
    print(f"Valid (>= {a.min_members} anggota) : {s['valid']}")
    if s["unknown_members_kept"]:
        print(f"Aktif (anggota ?)     : {s['unknown_members_kept']}")
    print(f"Dihapus (Mati/Invalid): {s['deleted_dead']}")
    print(f"Dihapus (< {a.min_members} anggota): {s['deleted_small']}")
    if s["deleted_unknown"]:
        print(f"Dihapus (Anggota ?)   : {s['deleted_unknown']}")
    print(f"Gagal/Retry           : {s['retry']}")
    print(f"\nFile bersih ({kept_count} link) : {a.valid_output}")
    print(f"File dihapus ({del_count} link): {a.deleted_output}")
    print(f"Laporan lengkap       : {a.output}")
    if xlsx_ok:
        print(f"Laporan Excel         : {a.excel_output}")


if __name__ == "__main__":
    main()
