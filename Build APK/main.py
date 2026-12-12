import json
import os
import re
import threading
import time
from datetime import datetime
from urllib.parse import urlparse

import requests
from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.progressbar import ProgressBar
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput

Window.clearcolor = (0.07, 0.08, 0.11, 1)

DEFAULT_PLATFORMS = [
    {"key": "github", "name": "GitHub", "url": "https://github.com/settings/profile", "login_markers": ["sign out", "your profile", "edit profile"], "logout_markers": ["sign in to github", "join github"]},
    {"key": "discord", "name": "Discord", "url": "https://discord.com/api/v9/users/@me", "api_json": True, "auth_keys": ["id", "username"]},
    {"key": "reddit", "name": "Reddit", "url": "https://www.reddit.com/api/me.json", "api_json": True, "auth_keys": ["data"]},
    {"key": "spotify", "name": "Spotify", "url": "https://www.spotify.com/account/overview/", "login_markers": ["edit profile", "account overview", "sign out"], "logout_markers": ["log in to spotify"]},
    {"key": "twitch", "name": "Twitch", "url": "https://www.twitch.tv/settings/profile", "login_markers": ["profile picture", "stream key", "log out"], "logout_markers": ["log in to twitch"]},
    {"key": "steam", "name": "Steam", "url": "https://store.steampowered.com/account/", "login_markers": ["account details", "logout", "wallet"], "logout_markers": ["sign in", "create an account"]},
    {"key": "youtube", "name": "YouTube", "url": "https://www.youtube.com/account", "login_markers": ["your channel", "sign out", "google account"], "logout_markers": ["sign in"]},
    {"key": "x_twitter", "name": "X / Twitter", "url": "https://x.com/settings/account", "login_markers": ["your account", "log out"], "logout_markers": ["log in to x", "sign in"]},
    {"key": "instagram", "name": "Instagram", "url": "https://www.instagram.com/accounts/edit/", "login_markers": ["edit profile", "log out"], "logout_markers": ["log in"]},
    {"key": "facebook", "name": "Facebook", "url": "https://mbasic.facebook.com/settings", "login_markers": ["account settings", "log out"], "logout_markers": ["log in", "create new account"]},
]

USER_AGENT = (
    "Mozilla/5.0 (Linux; Android 13; Mobile) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36"
)


def safe_load_json(path, default):
    if not path or not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            content = f.read().strip()
            if not content:
                return default
            return json.loads(content)
    except Exception:
        return default


def safe_save_json(path, data):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp_path = path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, path)


def parse_cookies_file(cookie_path):
    """يدعم ملفات الكوكيز بصيغة JSON أو Netscape TXT."""
    if not cookie_path or not os.path.exists(cookie_path):
        raise FileNotFoundError(f"ملف الكوكيز غير موجود: {cookie_path}")

    with open(cookie_path, "r", encoding="utf-8", errors="ignore") as f:
        raw = f.read().strip()

    cookies_list = []

    if raw.startswith("[") or raw.startswith("{"):
        data = json.loads(raw)
        items = data.get("cookies", []) if isinstance(data, dict) else data
        for item in items:
            if isinstance(item, dict) and "name" in item and "value" in item:
                cookies_list.append({
                    "name": str(item["name"]),
                    "value": str(item["value"]),
                    "domain": str(item.get("domain", "")).lstrip("."),
                    "path": str(item.get("path", "/")),
                })
    else:
        for line in raw.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) >= 7:
                cookies_list.append({
                    "name": parts[5],
                    "value": parts[6],
                    "domain": parts[0].lstrip("."),
                    "path": parts[2] or "/",
                })

    return cookies_list


def attach_cookies_for_url(session, cookies_list, target_url):
    session.cookies.clear()
    host = (urlparse(target_url).hostname or "").lower()
    for c in cookies_list:
        dom = (c.get("domain") or "").lower()
        if not dom or host == dom or host.endswith("." + dom) or dom.endswith("." + host):
            session.cookies.set(c["name"], c["value"], domain=dom or host, path=c.get("path") or "/")


def check_single_platform(platform, cookies_list, timeout=15):
    url = platform["url"]
    session = requests.Session()
    session.headers.update({
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9,ar;q=0.8",
    })
    attach_cookies_for_url(session, cookies_list, url)

    try:
        resp = session.get(url, timeout=timeout, allow_redirects=True)
        final_url = (resp.url or "").lower()
        text = resp.text or ""
        low_text = text.lower()

        if any(k in final_url for k in ["login", "signin", "auth/login", "accounts.google.com/v3/signin"]):
            return {"status": "logged_out", "reason": "Redirected to login page", "http_status": resp.status_code, "final_url": resp.url}

        if platform.get("api_json"):
            try:
                js = resp.json()
                if isinstance(js, dict):
                    keys = platform.get("auth_keys", [])
                    if any(k in js and js[k] for k in keys):
                        return {"status": "logged_in", "reason": "Authenticated JSON response", "http_status": resp.status_code, "final_url": resp.url}
            except Exception:
                pass
            return {"status": "logged_out", "reason": "JSON endpoint did not confirm auth", "http_status": resp.status_code, "final_url": resp.url}

        login_markers = [m.lower() for m in platform.get("login_markers", [])]
        logout_markers = [m.lower() for m in platform.get("logout_markers", [])]

        has_login = any(m in low_text for m in login_markers)
        has_logout = any(m in low_text for m in logout_markers)

        if has_login and not has_logout:
            return {"status": "logged_in", "reason": "Matched login indicator", "http_status": resp.status_code, "final_url": resp.url}
        if has_logout and not has_login:
            return {"status": "logged_out", "reason": "Matched logout/guest indicator", "http_status": resp.status_code, "final_url": resp.url}

        if resp.status_code in (401, 403):
            return {"status": "needs_browser", "reason": f"HTTP {resp.status_code} (may need JS/browser)", "http_status": resp.status_code, "final_url": resp.url}

        return {"status": "uncertain", "reason": "No clear login/logout marker found", "http_status": resp.status_code, "final_url": resp.url}

    except requests.RequestException as e:
        return {"status": "error", "reason": str(e), "http_status": None, "final_url": url}


class CheckerUI(BoxLayout):
    def __init__(self, **kwargs):
        super().__init__(orientation="vertical", padding=14, spacing=10, **kwargs)
        self.stop_flag = threading.Event()
        self.worker_thread = None

        self.add_widget(Label(
            text="أداة الفحص بالكوكيز (أندرويد)",
            font_size="20sp",
            bold=True,
            size_hint_y=None,
            height=40,
        ))

        self.add_widget(Label(text="مسار ملف الكوكيز (JSON أو TXT):", size_hint_y=None, height=24))
        self.cookie_input = TextInput(
            text="/sdcard/Download/cookies.json",
            multiline=False,
            size_hint_y=None,
            height=42,
        )
        self.add_widget(self.cookie_input)

        self.add_widget(Label(text="مسار مجلد الاستخراج (Output):", size_hint_y=None, height=24))
        self.out_input = TextInput(
            text="/sdcard/Download/CheckerOutput",
            multiline=False,
            size_hint_y=None,
            height=42,
        )
        self.add_widget(self.out_input)

        self.add_widget(Label(text="ملف منصات إضافي (اختياري - JSON):", size_hint_y=None, height=24))
        self.platforms_input = TextInput(
            text="",
            hint_text="/sdcard/Download/platforms.json",
            multiline=False,
            size_hint_y=None,
            height=42,
        )
        self.add_widget(self.platforms_input)

        btn_row = BoxLayout(size_hint_y=None, height=48, spacing=10)
        self.start_btn = Button(text="بدء الفحص", background_color=(0.15, 0.65, 0.35, 1))
        self.start_btn.bind(on_press=self.on_start)

        self.stop_btn = Button(text="إيقاف", background_color=(0.75, 0.2, 0.2, 1), disabled=True)
        self.stop_btn.bind(on_press=self.on_stop)

        btn_row.add_widget(self.start_btn)
        btn_row.add_widget(self.stop_btn)
        self.add_widget(btn_row)

        self.progress = ProgressBar(max=100, value=0, size_hint_y=None, height=24)
        self.add_widget(self.progress)

        self.status_label = Label(text="الحالة: جاهز", size_hint_y=None, height=28)
        self.add_widget(self.status_label)

        self.log_box = TextInput(
            text="",
            readonly=True,
            font_size="13sp",
            background_color=(0.11, 0.13, 0.17, 1),
            foreground_color=(0.92, 0.95, 1, 1),
        )
        scroll = ScrollView()
        scroll.add_widget(self.log_box)
        self.add_widget(scroll)

    def append_log(self, msg):
        def _update(dt):
            ts = datetime.now().strftime("%H:%M:%S")
            self.log_box.text += f"[{ts}] {msg}\n"
            self.log_box.cursor = (0, len(self.log_box.text))
        Clock.schedule_once(_update, 0)

    def set_status(self, text, prog=None):
        def _update(dt):
            self.status_label.text = f"الحالة: {text}"
            if prog is not None:
                self.progress.value = prog
        Clock.schedule_once(_update, 0)

    def on_start(self, instance):
        if self.worker_thread and self.worker_thread.is_alive():
            return
        self.stop_flag.clear()
        self.start_btn.disabled = True
        self.stop_btn.disabled = False
        self.log_box.text = ""
        self.worker_thread = threading.Thread(target=self.run_checker, daemon=True)
        self.worker_thread.start()

    def on_stop(self, instance):
        self.stop_flag.set()
        self.set_status("جاري الإيقاف...")

    def run_checker(self):
        cookie_path = self.cookie_input.text.strip()
        out_dir = self.out_input.text.strip() or "/sdcard/Download/CheckerOutput"
        custom_plat_path = self.platforms_input.text.strip()

        os.makedirs(out_dir, exist_ok=True)
        cache_path = os.path.join(out_dir, "cache.json")
        history_path = os.path.join(out_dir, "history.json")
        results_path = os.path.join(out_dir, "results.json")
        summary_path = os.path.join(out_dir, "summary.txt")

        try:
            self.set_status("قراءة ملف الكوكيز...", 5)
            cookies_list = parse_cookies_file(cookie_path)
            self.append_log(f"تم تحميل {len(cookies_list)} كوكي بنجاح.")
        except Exception as e:
            self.append_log(f"خطأ في الكوكيز: {e}")
            self.finish_ui("فشل قراءة الكوكيز")
            return

        platforms = list(DEFAULT_PLATFORMS)
        if custom_plat_path:
            extra = safe_load_json(custom_plat_path, [])
            if isinstance(extra, list) and extra:
                platforms = extra
                self.append_log(f"تم تحميل {len(platforms)} منصة من الملف المخصص.")

        cache = safe_load_json(cache_path, {})
        history = safe_load_json(history_path, {})

        total = len(platforms)
        results = []
        logged_in_names = []

        for idx, plat in enumerate(platforms, start=1):
            if self.stop_flag.is_set():
                self.append_log("تم إيقاف الفحص بواسطة المستخدم.")
                break

            pct = int((idx - 1) / max(total, 1) * 90) + 5
            self.set_status(f"فحص {plat['name']} ({idx}/{total})...", pct)

            res = check_single_platform(plat, cookies_list)
            entry = {
                "key": plat["key"],
                "name": plat["name"],
                "url": plat["url"],
                "status": res["status"],
                "reason": res["reason"],
                "http_status": res["http_status"],
                "checked_at": datetime.now().isoformat(),
            }
            results.append(entry)

            cache[plat["key"]] = entry
            history.setdefault(plat["key"], []).append({
                "status": res["status"],
                "checked_at": entry["checked_at"],
            })

            icon = {
                "logged_in": "[OK]",
                "logged_out": "[OUT]",
                "needs_browser": "[WEB]",
                "uncertain": "[?]",
                "error": "[ERR]",
            }.get(res["status"], "[*]")

            if res["status"] == "logged_in":
                logged_in_names.append(plat["name"])

            self.append_log(f"{icon} {plat['name']} -> {res['status']} ({res['reason']})")
            time.sleep(0.35)

        safe_save_json(cache_path, cache)
        safe_save_json(history_path, history)
        safe_save_json(results_path, {
            "generated_at": datetime.now().isoformat(),
            "cookie_source": cookie_path,
            "total_checked": len(results),
            "logged_in_count": len(logged_in_names),
            "logged_in": logged_in_names,
            "results": results,
        })

        with open(summary_path, "w", encoding="utf-8") as f:
            f.write(f"تقرير الفحص - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write(f"ملف الكوكيز: {cookie_path}\n")
            f.write(f"إجمالي المنصات المفحوصة: {len(results)}\n")
            f.write(f"المنصات المسجل دخولها ({len(logged_in_names)}):\n")
            for name in logged_in_names:
                f.write(f" - {name}\n")

        self.append_log(f"تم حفظ النتائج في: {out_dir}")
        self.finish_ui("اكتمل الفحص", 100)

    def finish_ui(self, status_text, prog=None):
        def _done(dt):
            self.set_status(status_text, prog)
            self.start_btn.disabled = False
            self.stop_btn.disabled = True
        Clock.schedule_once(_done, 0)


class CookieCheckerAPKApp(App):
    def build(self):
        self.title = "Cookie Checker"
        return CheckerUI()


if __name__ == "__main__":
    CookieCheckerAPKApp().run()