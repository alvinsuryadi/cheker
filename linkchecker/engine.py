import re
import time
import requests

INVITE_RE = re.compile(r"^https?://chat\.whatsapp\.com/([A-Za-z0-9_-]+)(?:[/?#].*)?$", re.I)
INVALID_PHRASES = (
    "invite link is invalid",
    "this invite link is no longer valid",
    "link has been reset",
    "invite link has been revoked",
    "tautan undangan tidak valid",
    "tautan undangan telah diatur ulang",
    "tautan ini telah dicabut",
)
INVITE_PHRASES = ("whatsapp group invite", "join group", "gabung ke grup", "join chat")


def normalize_link(value):
    value = (value or "").strip().strip('"').strip("'")
    if not value:
        return None
    if not value.startswith(("http://", "https://")):
        value = "https://" + value
    m = INVITE_RE.match(value)
    return "https://chat.whatsapp.com/" + m.group(1) if m else None


def extract_invite_code(value):
    norm = normalize_link(value)
    if not norm:
        return None
    return norm.rsplit("/", 1)[-1]


def extract_title(html):
    for pattern in (
        r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)',
        r'<title[^>]*>(.*?)</title>',
    ):
        m = re.search(pattern, html, re.I | re.S)
        if m:
            return re.sub(r"\s+", " ", m.group(1)).strip()[:200]
    return ""


def extract_members(html):
    for pattern in (
        r'(\d[\d.,]*)\s*(?:members|anggota|participants|peserta)',
        r'(?:members|anggota|participants|peserta)\s*[:\-]?\s*(\d[\d.,]*)',
    ):
        m = re.search(pattern, html, re.I)
        if m:
            try:
                return int(re.sub(r"\D", "", m.group(1)))
            except ValueError:
                pass
    return None


def get_bridge_status(bridge_url="http://127.0.0.1:8765", timeout=3):
    url = bridge_url.rstrip("/") + "/status"
    try:
        r = requests.get(url, timeout=timeout)
        r.raise_for_status()
        data = r.json()
        data["reachable"] = True
        return data
    except Exception as exc:
        return {
            "reachable": False,
            "connected": False,
            "status": "OFFLINE",
            "qrText": None,
            "qrDataUrl": None,
            "user": None,
            "error": str(exc)[:180],
        }


def logout_bridge(bridge_url="http://127.0.0.1:8765", timeout=5):
    url = bridge_url.rstrip("/") + "/logout"
    r = requests.post(url, timeout=timeout)
    r.raise_for_status()
    return r.json()


def request_pairing_code(phone, bridge_url="http://127.0.0.1:8765", timeout=10):
    url = bridge_url.rstrip("/") + "/pair"
    r = requests.post(url, json={"phone": phone}, timeout=timeout)
    data = r.json()
    if not r.ok:
        raise RuntimeError(data.get("error") or f"HTTP {r.status_code}")
    return data


def apply_filter_rules(item, min_members=50, remove_unknown_members=False):
    """Apply deletion rules for dead links and groups with members < min_members."""
    raw_status = item.get("status")
    members = item.get("members")

    if raw_status in ("INVALID_FORMAT", "DEAD", "POSSIBLY_EXPIRED_OR_REVOKED"):
        item["status"] = "REMOVED_DEAD"
        item["decision"] = "DELETE"
        return item

    if raw_status in ("REACHABLE", "INVITE_PAGE_REACHABLE"):
        if members is not None:
            if members < min_members:
                item["status"] = "REMOVED_SMALL_GROUP"
                item["decision"] = "DELETE"
                item["note"] = f"Dihapus: jumlah anggota {members} (< {min_members})."
            else:
                item["status"] = "VALID"
                item["decision"] = "KEEP"
                item["note"] = f"Valid: grup aktif dengan {members} anggota (>= {min_members})."
        else:
            if remove_unknown_members:
                item["status"] = "REMOVED_UNKNOWN_MEMBERS"
                item["decision"] = "DELETE"
                item["note"] = "Dihapus: jumlah anggota tidak terdeteksi."
            else:
                item["status"] = "VALID_MEMBERS_UNKNOWN"
                item["decision"] = "KEEP"
                item["note"] = "Link aktif, tetapi jumlah anggota tidak terdeteksi di HTML publik."
        return item

    item["decision"] = "RETRY"
    return item


def summarize_results(results):
    summary = {
        "total": len(results),
        "valid": 0,
        "unknown_members_kept": 0,
        "deleted_dead": 0,
        "deleted_small": 0,
        "deleted_unknown": 0,
        "deleted_total": 0,
        "retry": 0,
    }
    for item in results:
        st = item.get("status")
        dec = item.get("decision")
        if st == "VALID":
            summary["valid"] += 1
        elif st == "VALID_MEMBERS_UNKNOWN":
            summary["unknown_members_kept"] += 1
        elif st == "REMOVED_DEAD":
            summary["deleted_dead"] += 1
        elif st == "REMOVED_SMALL_GROUP":
            summary["deleted_small"] += 1
        elif st == "REMOVED_UNKNOWN_MEMBERS":
            summary["deleted_unknown"] += 1
        if dec == "DELETE":
            summary["deleted_total"] += 1
        elif dec == "RETRY":
            summary["retry"] += 1
    return summary


class LinkChecker:
    def __init__(
        self,
        timeout=15,
        delay=2.0,
        min_members=50,
        mode="auto",
        bridge_url="http://127.0.0.1:8765",
        remove_unknown_members=False,
    ):
        self.timeout = timeout
        self.delay = max(1.0, float(delay))
        self.min_members = int(min_members)
        self.mode = mode  # "auto" | "wa-web" | "http"
        self.bridge_url = bridge_url.rstrip("/")
        self.remove_unknown_members = bool(remove_unknown_members)
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Linux; Android 10) AppleWebKit/537.36 Chrome/120.0 Mobile Safari/537.36",
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "en-US,en;q=0.9,id;q=0.8",
        })

    def _resolve_mode(self):
        if self.mode in ("wa-web", "http"):
            return self.mode
        st = get_bridge_status(self.bridge_url, timeout=2)
        return "wa-web" if st.get("connected") else "http"

    def _check_via_bridge(self, link):
        code = extract_invite_code(link)
        try:
            r = self.session.post(
                f"{self.bridge_url}/check",
                json={"code": code, "link": link},
                timeout=self.timeout,
            )
            data = r.json()
            return dict(
                link=link,
                status=data.get("status", "CHECK_FAILED"),
                group_name=data.get("group_name", ""),
                members=data.get("members"),
                http_status=r.status_code,
                source="wa-web",
                note=data.get("note", ""),
            )
        except requests.Timeout:
            return dict(
                link=link,
                status="TIMEOUT",
                group_name="",
                members=None,
                http_status=None,
                source="wa-web",
                note="Waktu koneksi ke WhatsApp Web Bridge habis.",
            )
        except requests.RequestException as exc:
            return dict(
                link=link,
                status="NETWORK_ERROR",
                group_name="",
                members=None,
                http_status=None,
                source="wa-web",
                note=f"Bridge error: {str(exc)[:160]}",
            )

    def _check_via_http(self, link):
        try:
            r = self.session.get(link, timeout=self.timeout, allow_redirects=True)
            html = r.text[:1500000]
            lower = html.lower()
            title = extract_title(html)
            members = extract_members(html)
            if r.status_code in (404, 410) or any(x in lower for x in INVALID_PHRASES):
                status, note = "DEAD", "Link undangan mati, kedaluwarsa, atau telah direset."
            elif r.status_code == 200 and (
                any(x in lower for x in INVITE_PHRASES) or "whatsapp group invite" in title.lower()
            ):
                status, note = "REACHABLE", "Halaman undangan dapat dimuat."
            elif r.status_code == 200:
                status, note = "UNKNOWN", "Halaman terbuka, tetapi status undangan tidak dapat dipastikan."
            else:
                status, note = "CHECK_FAILED", f"Respons HTTP {r.status_code} tidak cukup."
            return dict(
                link=link,
                status=status,
                group_name=title,
                members=members,
                http_status=r.status_code,
                source="http",
                note=note,
            )
        except requests.Timeout:
            return dict(
                link=link,
                status="TIMEOUT",
                group_name="",
                members=None,
                http_status=None,
                source="http",
                note="Waktu koneksi habis; coba ulang.",
            )
        except requests.RequestException as exc:
            return dict(
                link=link,
                status="NETWORK_ERROR",
                group_name="",
                members=None,
                http_status=None,
                source="http",
                note=str(exc)[:180],
            )

    def check(self, raw_link):
        link = normalize_link(raw_link)
        if not link:
            item = dict(
                link=(raw_link or "").strip(),
                status="INVALID_FORMAT",
                group_name="",
                members=None,
                http_status=None,
                source="validator",
                note="Dihapus: bukan format link undangan grup WhatsApp.",
            )
            return apply_filter_rules(item, self.min_members, self.remove_unknown_members)

        active_mode = self._resolve_mode()
        item = self._check_via_bridge(link) if active_mode == "wa-web" else self._check_via_http(link)
        return apply_filter_rules(item, self.min_members, self.remove_unknown_members)

    def check_many(self, links, callback=None, stop_event=None):
        results = []
        for i, link in enumerate(links, 1):
            if stop_event and stop_event.is_set():
                break
            item = self.check(link)
            results.append(item)
            if callback:
                callback(i, len(links), item)
            if i < len(links) and not (stop_event and stop_event.is_set()):
                time.sleep(self.delay)
        return results
