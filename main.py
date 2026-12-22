import base64
import io
import os
import shutil
import subprocess
import threading
from pathlib import Path

from kivy.app import App
from kivy.clock import Clock
from kivy.core.image import Image as CoreImage
from kivy.lang import Builder
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.image import Image
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.textinput import TextInput

from linkchecker.engine import (
    LinkChecker,
    get_bridge_status,
    logout_bridge,
    request_pairing_code,
    summarize_results,
)
from linkchecker.storage import (
    export_csv,
    export_deleted_csv,
    export_excel,
    export_valid_txt,
    save_results,
)

KV = '''
BoxLayout:
    orientation: "vertical"
    padding: "12dp"
    spacing: "8dp"

    Label:
        text: "WhatsApp Group Link Checker"
        size_hint_y: None
        height: "36dp"
        font_size: "20sp"
        bold: True

    BoxLayout:
        size_hint_y: None
        height: "40dp"
        spacing: "8dp"
        Label:
            id: bridge_status
            text: "WA Web: Memeriksa status..."
            font_size: "12sp"
            halign: "left"
            valign: "middle"
            text_size: self.size
        Button:
            id: qr_btn
            text: "Hubungkan WA (Pairing / QR)"
            size_hint_x: None
            width: "210dp"
            on_release: app.open_qr_modal()

    BoxLayout:
        size_hint_y: None
        height: "42dp"
        spacing: "8dp"
        Label:
            text: "Min Anggota:"
            size_hint_x: None
            width: "92dp"
            font_size: "12sp"
        TextInput:
            id: min_members
            text: "50"
            input_filter: "int"
            multiline: False
            size_hint_x: None
            width: "64dp"
        Label:
            text: "Jeda (dtk):"
            size_hint_x: None
            width: "72dp"
            font_size: "12sp"
        TextInput:
            id: delay_input
            text: "2"
            input_filter: "float"
            multiline: False
            size_hint_x: None
            width: "54dp"
        Spinner:
            id: mode_spinner
            text: "Auto (WA Web / HTTP)"
            values: ["Auto (WA Web / HTTP)", "WA Web (QR)", "HTTP Publik"]
            font_size: "12sp"

    BoxLayout:
        size_hint_y: None
        height: "36dp"
        spacing: "8dp"
        TextInput:
            id: bridge_url
            text: "http://127.0.0.1:8765"
            hint_text: "URL WA Bridge"
            multiline: False
            font_size: "12sp"
        CheckBox:
            id: remove_unknown
            size_hint_x: None
            width: "32dp"
            active: False
        Label:
            text: "Hapus jika anggota tidak terdeteksi"
            font_size: "12sp"
            halign: "left"
            valign: "middle"
            text_size: self.size

    TextInput:
        id: file_path
        hint_text: "Path TXT (opsional), contoh: links.txt"
        size_hint_y: None
        height: "42dp"
        multiline: False

    TextInput:
        id: links
        hint_text: "Tempel link https://chat.whatsapp.com/... (satu link per baris)"
        multiline: True

    Label:
        id: summary_label
        text: "Valid (>=50): 0 | Dihapus Mati: 0 | Dihapus <50: 0 | Error: 0"
        size_hint_y: None
        height: "28dp"
        font_size: "12sp"
        bold: True

    Label:
        id: progress
        text: "Siap memeriksa link."
        size_hint_y: None
        height: "28dp"
        font_size: "12sp"

    BoxLayout:
        size_hint_y: None
        height: "46dp"
        spacing: "8dp"
        Button:
            text: "Mulai Periksa"
            on_release: app.start_check()
        Button:
            text: "Hentikan"
            on_release: app.stop_check()

    Label:
        id: result
        text: "Output: valid_links.txt, deleted_links.csv, hasil_pemeriksaan.csv"
        size_hint_y: None
        height: "34dp"
        font_size: "11sp"
'''


class LinkCheckerApp(App):
    def build(self):
        self.stop_event = threading.Event()
        self.running = False
        self.bridge_proc = None
        self.qr_popup = None
        self.qr_image_widget = None
        self.qr_status_label = None
        self.qr_poll_event = None
        Clock.schedule_once(lambda dt: self.refresh_bridge_status(), 0.5)
        Clock.schedule_interval(lambda dt: self.refresh_bridge_status(), 6.0)
        return Builder.load_string(KV)

    def on_stop(self):
        if self.bridge_proc and self.bridge_proc.poll() is None:
            try:
                self.bridge_proc.terminate()
            except Exception:
                pass

    def _bridge_url(self):
        return self.root.ids.bridge_url.text.strip() or "http://127.0.0.1:8765"

    def refresh_bridge_status(self):
        url = self._bridge_url()

        def _bg():
            st = get_bridge_status(url, timeout=2)
            Clock.schedule_once(lambda dt: self._apply_bridge_status(st), 0)

        threading.Thread(target=_bg, daemon=True).start()

    def _apply_bridge_status(self, st):
        if st.get("connected"):
            user = (st.get("user") or {}).get("id", "").split(":")[0]
            self.root.ids.bridge_status.text = f"WA Web: Terhubung ({user or 'Aktif'})"
            self.root.ids.qr_btn.text = "Info / Putuskan WA"
        elif st.get("reachable"):
            self.root.ids.bridge_status.text = f"WA Web: {st.get('status', 'Menunggu Tautan')}"
            self.root.ids.qr_btn.text = "Pairing / Scan QR"
        else:
            self.root.ids.bridge_status.text = "WA Web: Offline (Mode HTTP)"
            self.root.ids.qr_btn.text = "Hubungkan WA (Pairing / QR)"

    def _ensure_local_bridge(self):
        bridge_dir = Path(__file__).resolve().parent / "wa_bridge"
        server_js = bridge_dir / "server.js"
        node_bin = shutil.which("node")
        if not node_bin or not server_js.exists():
            return False
        if self.bridge_proc and self.bridge_proc.poll() is None:
            return True
        try:
            creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            self.bridge_proc = subprocess.Popen(
                [node_bin, str(server_js)],
                cwd=str(bridge_dir),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
            )
            return True
        except Exception:
            return False

    def open_qr_modal(self):
        url = self._bridge_url()
        st = get_bridge_status(url, timeout=2)
        if not st.get("reachable") and ("127.0.0.1" in url or "localhost" in url):
            self._ensure_local_bridge()

        content = BoxLayout(orientation="vertical", padding="12dp", spacing="8dp")
        self.qr_status_label = Label(
            text="Memuat status WhatsApp Web Bridge...",
            size_hint_y=None,
            height="42dp",
            font_size="13sp",
        )

        pair_row = BoxLayout(size_hint_y=None, height="40dp", spacing="8dp")
        phone_input = TextInput(
            hint_text="Nomor HP (contoh: 081234567890 / 62812...)",
            multiline=False,
            font_size="13sp",
        )
        pair_btn = Button(text="Minta Kode Pairing", size_hint_x=None, width="160dp")
        pair_row.add_widget(phone_input)
        pair_row.add_widget(pair_btn)

        self.pairing_code_label = Label(
            text="",
            size_hint_y=None,
            height="38dp",
            font_size="22sp",
            bold=True,
        )
        self.qr_image_widget = Image(allow_stretch=True, keep_ratio=True)

        def do_pair(_):
            phone = phone_input.text.strip()
            if not phone:
                self.qr_status_label.text = "Masukkan nomor HP terlebih dahulu (mis. 081234567890)."
                return
            self.qr_status_label.text = "Meminta kode pairing dari WhatsApp..."

            def _bg_pair():
                try:
                    res = request_pairing_code(phone, bridge_url=url)
                    code = res.get("pairingCode", "")
                    msg = (
                        f"Kode Pairing: {code} — Masukkan di WhatsApp HP > Perangkat Tertaut > Tautkan dengan nomor telepon."
                        if code
                        else "Perangkat sudah terhubung."
                    )
                    Clock.schedule_once(lambda dt: self._set_pair_ui(msg, code), 0)
                except Exception as exc:
                    err = str(exc)
                    Clock.schedule_once(lambda dt: self._set_pair_ui(f"Gagal pairing: {err}", ""), 0)

            threading.Thread(target=_bg_pair, daemon=True).start()

        pair_btn.bind(on_release=do_pair)

        btn_row = BoxLayout(size_hint_y=None, height="42dp", spacing="8dp")
        logout_btn = Button(text="Reset / Ganti Akun")
        close_btn = Button(text="Tutup")

        def do_logout(_):
            self.qr_status_label.text = "Mereset sesi..."
            self.pairing_code_label.text = ""
            threading.Thread(target=lambda: logout_bridge(url), daemon=True).start()

        logout_btn.bind(on_release=do_logout)
        close_btn.bind(on_release=lambda _: self.close_qr_modal())
        btn_row.add_widget(logout_btn)
        btn_row.add_widget(close_btn)

        content.add_widget(self.qr_status_label)
        content.add_widget(pair_row)
        content.add_widget(self.pairing_code_label)
        content.add_widget(self.qr_image_widget)
        content.add_widget(btn_row)

        self.qr_popup = Popup(
            title="Hubungkan WhatsApp Web (Pairing Code / QR)",
            content=content,
            size_hint=(0.90, 0.86),
        )
        self.qr_popup.bind(on_dismiss=lambda _: self._stop_qr_poll())
        self.qr_popup.open()
        self.qr_poll_event = Clock.schedule_interval(lambda dt: self._poll_qr(), 1.5)
        self._poll_qr()

    def _stop_qr_poll(self):
        if self.qr_poll_event:
            self.qr_poll_event.cancel()
            self.qr_poll_event = None

    def close_qr_modal(self):
        self._stop_qr_poll()
        if self.qr_popup:
            self.qr_popup.dismiss()
            self.qr_popup = None

    def _poll_qr(self):
        url = self._bridge_url()

        def _bg():
            st = get_bridge_status(url, timeout=2)
            Clock.schedule_once(lambda dt: self._update_qr_popup(st), 0)

        threading.Thread(target=_bg, daemon=True).start()

    def _set_pair_ui(self, status_msg, code):
        if self.qr_status_label:
            self.qr_status_label.text = status_msg
        if self.pairing_code_label and code:
            self.pairing_code_label.text = f"KODE PAIRING: {code}"

    def _update_qr_popup(self, st):
        if not self.qr_popup:
            return
        self._apply_bridge_status(st)
        if st.get("connected"):
            user = (st.get("user") or {}).get("id", "").split(":")[0]
            self.qr_status_label.text = f"Terhubung ke WhatsApp Web ({user or 'Aktif'}). Silakan tutup jendela ini."
            self.pairing_code_label.text = ""
            self.qr_image_widget.texture = None
        elif st.get("pairingCode"):
            code = st["pairingCode"]
            self.pairing_code_label.text = f"KODE PAIRING: {code}"
            self.qr_status_label.text = "Masukkan kode di WhatsApp HP > Perangkat Tertaut > Tautkan dengan nomor telepon."
            self.qr_image_widget.texture = None
        elif st.get("qrDataUrl"):
            self.qr_status_label.text = "Masukkan Nomor HP untuk Pairing Code, atau Scan QR di bawah:"
            try:
                b64 = st["qrDataUrl"].split(",", 1)[-1]
                raw = base64.b64decode(b64)
                img = CoreImage(io.BytesIO(raw), ext="png")
                self.qr_image_widget.texture = img.texture
            except Exception:
                pass
        elif st.get("reachable"):
            self.qr_status_label.text = f"Status Bridge: {st.get('status')} (menunggu siap...)"
        else:
            self.qr_status_label.text = "Menghubungkan ke WA Bridge... Pastikan Node.js & wa_bridge berjalan."

    def _selected_mode(self):
        label = self.root.ids.mode_spinner.text
        if label.startswith("WA Web"):
            return "wa-web"
        if label.startswith("HTTP"):
            return "http"
        return "auto"

    def start_check(self):
        if self.running:
            return
        path = self.root.ids.file_path.text.strip()
        try:
            raw = (
                Path(path).read_text(encoding="utf-8-sig").splitlines()
                if path
                else self.root.ids.links.text.splitlines()
            )
        except Exception as exc:
            self.root.ids.progress.text = f"Gagal membaca file: {exc}"
            return

        links = list(dict.fromkeys(x.strip() for x in raw if x.strip()))
        if not links:
            self.root.ids.progress.text = "Masukkan link terlebih dahulu."
            return

        min_members = int(self.root.ids.min_members.text.strip() or "50")
        delay = float(self.root.ids.delay_input.text.strip() or "2")
        mode = self._selected_mode()
        bridge_url = self._bridge_url()
        remove_unknown = bool(self.root.ids.remove_unknown.active)

        self.running = True
        self.stop_event.clear()
        self.root.ids.summary_label.text = (
            f"Valid (>={min_members}): 0 | Dihapus Mati: 0 | Dihapus <{min_members}: 0 | Error: 0"
        )
        self.root.ids.progress.text = f"Memulai {len(links)} link (mode: {mode}, min anggota: {min_members})..."
        threading.Thread(
            target=self.worker,
            args=(links, min_members, delay, mode, bridge_url, remove_unknown),
            daemon=True,
        ).start()

    def worker(self, links, min_members, delay, mode, bridge_url, remove_unknown):
        results = []

        def callback(i, total, item):
            results.append(item)
            summary = summarize_results(results)
            Clock.schedule_once(
                lambda dt: self.update_progress(i, total, item, summary, min_members), 0
            )

        checker = LinkChecker(
            delay=delay,
            min_members=min_members,
            mode=mode,
            bridge_url=bridge_url,
            remove_unknown_members=remove_unknown,
        )
        checker.check_many(links, callback, self.stop_event)

        try:
            save_results(results)
            export_csv(results, "hasil_pemeriksaan.csv")
            kept = export_valid_txt(results, "valid_links.txt")
            deleted = export_deleted_csv(results, "deleted_links.csv")
            export_excel(results, "hasil_pemeriksaan.xlsx")
            msg = f"Selesai! Lolos: {kept} link (valid_links.txt) | Dihapus: {deleted} link."
        except Exception as exc:
            msg = f"Gagal menyimpan hasil: {exc}"

        Clock.schedule_once(lambda dt: self.finish(msg), 0)

    def update_progress(self, i, total, item, summary, min_members):
        self.root.ids.summary_label.text = (
            f"Valid (>={min_members}): {summary['valid']} | "
            f"Dihapus Mati: {summary['deleted_dead']} | "
            f"Dihapus <{min_members}: {summary['deleted_small']} | "
            f"Error: {summary['retry']}"
        )
        members_txt = item["members"] if item.get("members") is not None else "?"
        self.root.ids.progress.text = f"{i}/{total} — {item['status']} (anggota: {members_txt})"
        self.root.ids.result.text = item["link"]

    def finish(self, msg):
        self.running = False
        self.root.ids.progress.text = msg

    def stop_check(self):
        self.stop_event.set()
        self.root.ids.progress.text = "Permintaan berhenti dikirim..."


if __name__ == "__main__":
    LinkCheckerApp().run()
