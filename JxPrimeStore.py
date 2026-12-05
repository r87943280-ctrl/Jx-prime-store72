import logging
import sqlite3
import re
import os
import csv
import zipfile
import xml.etree.ElementTree as ET
import time
import json
import io
import html as html_lib
import hashlib
import math
import asyncio
import threading
from urllib.parse import urlparse
from datetime import datetime
from xml.sax.saxutils import escape as xml_escape
from flask import Flask, jsonify
from telegram import Update, KeyboardButton, ReplyKeyboardMarkup, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, CallbackQueryHandler, ContextTypes, filters

# Telegram......@Jx_Prime.........Config Section....#
BOT_TOKEN = "9246514385:AAGMVCyWs_ajg0k0-0nhQXLrPWjQ4OWR4T8"
SUPER_ADMIN_ID = int(os.getenv("SUPER_ADMIN_ID", "8655385885"))
OWNER_USERNAME = "@Jx_Prime"
RUNTIME_DB_PATH = os.getenv("RUNTIME_DB_PATH", "gx_shop.db")
MAX_BACKUP_FILE_BYTES = 19 * 1024 * 1024
BACKUP_RESTORE_SESSION_SECONDS = 15 * 60
BACKUP_RESTORE_UPLOAD_KEY = "_backup_restore_upload_started"
BACKUP_RESTORE_PENDING_KEY = "_backup_restore_pending"
MANUAL_ORDER_TIMEOUT_SECONDS = 2 * 60 * 60

_force_join_cache = {}
_force_join_cache_lock = threading.Lock()
_force_join_cache_last_cleanup = 0.0

logging.basicConfig(format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', level=logging.INFO)
BODY_LINE = "━━━━━━━━━━━━━━━━━━━━━━"

EMOJIS = {
    "done": "✅", "verify": "✅", "buy": "🛍️", "party": "🎉", "user": "👤",
    "id": "🆔", "calendar": "📅", "money": "💰", "king": "👑", "trophy": "🏆",
    "group": "👥", "chain": "🔗", "pin": "📌", "gift": "🎁", "green_dot": "🟢",
    "red_dot": "🔴", "back": "◀️", "close": "❌", "chat": "💬", "card": "💳",
    "deposit": "💳", "transaction": "🧾", "history": "📜", "megaphone": "📢",
    "dollar": "💲", "wait": "⏳", "loading": "⏳", "gear": "⚙️", "on": "🟢",
    "off": "🔴", "bkash": "💸", "nagad": "🟠", "rocket": "🚀", "binance": "🟡",
    "upay": "💳", "dbbl": "🏦", "add": "➕", "balance_add": "➕", "delete": "🗑️",
    "reject": "➖", "balance_cut": "➖", "file": "📁", "folder": "📁", "gem": "💎",
    "note": "✏️", "restore": "🔄", "shield": "🛡️", "warn": "⚠️", "hi": "👋",
    "stop": "🛑", "shop": "🏪", "data": "📄", "dashboard": "📊", "scam": "🚫",
    "fire": "🔥", "search": "🔍", "force_join": "🔗", "watch": "⌚", "admins": "👨‍💻",
    "link": "🔗", "product": "📦", "number": "🔢", "withdraw": "💸", "phone": "📱",
    "key": "🔑",
}

PRODUCT_EMOJIS = [
    ("proxy", "🌐"), ("vpn", "🛡️"), ("vless", "🛡️"), ("vmess", "🛡️"), ("trojan", "🛡️"),
    ("outlook", "📧"), ("hotmail", "📧"), ("gmail", "📧"), ("yahoo", "📧"), ("mail", "📧"),
    ("facebook", "📘"), ("fb", "📘"), ("meta", "📘"), ("instagram", "📸"), ("insta", "📸"),
    ("tiktok", "🎵"), ("twitter", "🐦"), ("youtube", "▶️"), ("netflix", "🎬"), ("spotify", "🎧"),
    ("bybit", "🟡"), ("binance", "🟡"), ("telegram", "✈️"), ("discord", "🎮"), ("canva", "🎨"),
    ("chatgpt", "🤖"), ("gpt", "🤖"), ("rdp", "🖥️"), ("vps", "🖥️"),
]


def te(icon_key):
    if not icon_key:
        return ""
    return EMOJIS.get(str(icon_key).strip(), str(icon_key).strip())


def pad_wide_label(text, min_len=14):
    s = str(text or "").strip(" \t\r\n")
    if len(s) >= min_len:
        return s
    pad = (min_len - len(s)) // 2
    return ("\u00A0" * pad) + s + ("\u00A0" * pad)


def _combine_emoji_label(emoji_str, label_str):
    lbl = str(label_str or "").strip(" \t\r\n")
    emo = str(emoji_str or "").strip()
    if not emo or lbl.startswith(emo):
        return lbl
    return f"{emo} {lbl}".strip()


def pbtn(text, icon=None, style="primary", callback_data=None, url=None, emoji=None):
    kwargs = {}
    if callback_data is not None:
        kwargs["callback_data"] = callback_data
    if url is not None:
        kwargs["url"] = url
    if style:
        kwargs["style"] = style
    final_emo = str(emoji).strip() if emoji is not None else (EMOJIS.get(icon, icon) if icon else "")
    display_text = _combine_emoji_label(final_emo, text)
    try:
        return InlineKeyboardButton(display_text, **kwargs)
    except TypeError:
        extra = {"style": kwargs.pop("style")} if "style" in kwargs else {}
        if extra:
            kwargs["api_kwargs"] = extra
        return InlineKeyboardButton(display_text, **kwargs)


def rkbtn(text, icon=None, style="primary"):
    kwargs = {"style": style} if style else {}
    display_text = _combine_emoji_label(EMOJIS.get(icon, icon) if icon else "", text)
    try:
        return KeyboardButton(display_text, **kwargs)
    except TypeError:
        extra = {"style": kwargs.pop("style")} if "style" in kwargs else {}
        if extra:
            kwargs["api_kwargs"] = extra
        return KeyboardButton(display_text, **kwargs)


def get_payment_method_icon_key(method_name, fallback="card"):
    m = str(method_name or "").lower()
    for key in ("bkash", "nagad", "rocket", "binance", "upay", "dbbl"):
        if key in m:
            return key
    return fallback or "card"


def get_payment_method_emoji(method_name, fallback="card"):
    return EMOJIS.get(get_payment_method_icon_key(method_name, fallback), "💳")


def get_product_emoji(title):
    t_lower = str(title or "").lower()
    for keyword, emo in PRODUCT_EMOJIS:
        if keyword in t_lower:
            return emo
    return EMOJIS["product"]


def get_category_emoji(cat_name):
    c_lower = str(cat_name or "").lower()
    if "proxy" in c_lower:
        return "🌐"
    if "vpn" in c_lower:
        return "🛡️"
    if any(k in c_lower for k in ("gmail", "yahoo", "hotmail", "outlook", "mail")):
        return "📧"
    if any(k in c_lower for k in ("fb", "facebook", "meta")):
        return "📘"
    if "netflix" in c_lower:
        return "🎬"
    if "youtube" in c_lower:
        return "▶️"
    if "bybit" in c_lower or "binance" in c_lower:
        return "🟡"
    return "📦"


def _is_host(val):
    v = str(val or "").strip().lower()
    return v == "localhost" or ("." in v and not v.startswith(".") and " " not in v and "@" not in v)


def _is_port(val):
    s = str(val or "").strip()
    return s.isdigit() and 1 <= int(s) <= 65535


def _detect_kv_label_emoji(key_name):
    k = str(key_name or "").strip().lower()
    if any(w in k for w in ("host", "ip", "server", "domain", "addr")):
        return "🌐"
    if "port" in k:
        return "🔌"
    if any(w in k for w in ("2fa", "totp", "otp", "auth", "secret")):
        return "🔐"
    if any(w in k for w in ("pass", "pwd")):
        return "🔑"
    if any(w in k for w in ("recovery", "backup")):
        return "📩"
    if any(w in k for w in ("mail", "email")):
        return "📧"
    if any(w in k for w in ("user", "login", "account", "uid")):
        return "👤"
    if "cookie" in k:
        return "🍪"
    if any(w in k for w in ("token", "refresh", "client")):
        return "🔄"
    if any(w in k for w in ("country", "region", "zone", "loc")):
        return "📍"
    if any(w in k for w in ("link", "url")):
        return "🔗"
    if any(w in k for w in ("phone", "num", "mobile")):
        return "📱"
    if any(w in k for w in ("key", "license", "code")):
        return "🔑"
    return "📌"


def _is_2fa_secret(val):
    s = re.sub(r"\s+", "", str(val or ""))
    return 12 <= len(s) <= 64 and bool(re.fullmatch(r"[A-Z2-7]+=*", s, re.I)) and not s.isdigit()


def _is_cookie_str(val):
    s = str(val or "")
    return "c_user=" in s or "xs=" in s or "datr=" in s or ("=" in s and ";" in s and len(s) > 25)


def _is_email_str(val):
    return bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", str(val or "").strip()))


def _is_vpn_uri(val):
    return bool(re.match(r"^(?:vless|vmess|trojan|ss|ssr|hy2|hysteria2|tuic|wg|wireguard)://", str(val or "").strip(), re.I))


def _format_delimited_fields(parts):
    if len(parts) == 4:
        p0, p1, p2, p3 = parts
        if _is_host(p0) and _is_port(p1):
            return [
                f"🌐 <b>Host:</b> <code>{html_lib.escape(p0)}</code>",
                f"🔌 <b>Port:</b> <code>{html_lib.escape(p1)}</code>",
                f"👤 <b>Username:</b> <code>{html_lib.escape(p2)}</code>",
                f"🔑 <b>Password:</b> <code>{html_lib.escape(p3)}</code>",
            ]
        if _is_host(p2) and _is_port(p3):
            return [
                f"🌐 <b>Host:</b> <code>{html_lib.escape(p2)}</code>",
                f"🔌 <b>Port:</b> <code>{html_lib.escape(p3)}</code>",
                f"👤 <b>Username:</b> <code>{html_lib.escape(p0)}</code>",
                f"🔑 <b>Password:</b> <code>{html_lib.escape(p1)}</code>",
            ]
        if _is_email_str(p0) and len(p2) >= 20 and "-" in p3:
            return [
                f"📧 <b>Email:</b> <code>{html_lib.escape(p0)}</code>",
                f"🔑 <b>Password:</b> <code>{html_lib.escape(p1)}</code>",
                f"🔄 <b>Refresh Token:</b> <code>{html_lib.escape(p2)}</code>",
                f"🆔 <b>Client ID:</b> <code>{html_lib.escape(p3)}</code>",
            ]
    if len(parts) == 3 and _is_email_str(parts[0]) and len(parts[1]) >= 20:
        return [
            f"📧 <b>Email:</b> <code>{html_lib.escape(parts[0])}</code>",
            f"🔄 <b>Refresh Token:</b> <code>{html_lib.escape(parts[1])}</code>",
            f"🆔 <b>Client ID:</b> <code>{html_lib.escape(parts[2])}</code>",
        ]
    if len(parts) == 2 and _is_host(parts[0]) and _is_port(parts[1]):
        return [
            f"🌐 <b>Host:</b> <code>{html_lib.escape(parts[0])}</code>",
            f"🔌 <b>Port:</b> <code>{html_lib.escape(parts[1])}</code>",
        ]
    out, seen_user, seen_pass, seen_email, extra_idx = [], False, False, False, 1
    for val in parts:
        esc = html_lib.escape(val)
        if _is_cookie_str(val):
            out.append(f"🍪 <b>Cookie:</b> <code>{esc}</code>")
        elif _is_vpn_uri(val):
            out.append(f"🛡️ <b>VPN Config:</b> <code>{esc}</code>")
        elif _is_email_str(val):
            lbl = "📧 <b>Email:</b>" if not seen_email else "📩 <b>Recovery Email:</b>"
            seen_email = True
            out.append(f"{lbl} <code>{esc}</code>")
        elif _is_2fa_secret(val):
            out.append(f"🔐 <b>2FA Key:</b> <code>{esc}</code>")
        elif re.match(r"^https?://", val, re.I):
            out.append(f"🔗 <b>Link:</b> <code>{esc}</code>")
        elif not seen_user:
            seen_user = True
            lbl = "🆔 <b>UID:</b>" if val.isdigit() and len(val) >= 6 else "👤 <b>Username:</b>"
            out.append(f"{lbl} <code>{esc}</code>")
        elif not seen_pass:
            seen_pass = True
            out.append(f"🔑 <b>Password:</b> <code>{esc}</code>")
        else:
            out.append(f"📌 <b>Info {extra_idx}:</b> <code>{esc}</code>")
            extra_idx += 1
    return out


def format_item_to_code(text):
    raw = str(text or "").strip()
    if not raw:
        return ""
    formatted_lines = []
    for raw_line in raw.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if _is_vpn_uri(line):
            formatted_lines.append(f"🛡️ <b>VPN Config:</b> <code>{html_lib.escape(line)}</code>")
            continue
        proxy_url = re.match(r"^(https?|socks[45]?)://([^:@\s]+):([^@\s]+)@([^:\s]+):(\d+)$", line, re.I)
        if proxy_url:
            scheme, uname, pwd, host, port = proxy_url.groups()
            formatted_lines.extend([
                f"🛡️ <b>Protocol:</b> <code>{html_lib.escape(scheme.upper())}</code>",
                f"🌐 <b>Host:</b> <code>{html_lib.escape(host)}</code>",
                f"🔌 <b>Port:</b> <code>{html_lib.escape(port)}</code>",
                f"👤 <b>Username:</b> <code>{html_lib.escape(uname)}</code>",
                f"🔑 <b>Password:</b> <code>{html_lib.escape(pwd)}</code>",
            ])
            continue
        if ":" in line and not re.match(r"^https?://", line, re.I):
            key, val = line.split(":", 1)
            k_clean, v_clean = key.strip(), val.strip()
            if len(k_clean) <= 20 and not any(ch in k_clean for ch in ("@", "/", "|", ".")) and re.fullmatch(r"[A-Za-z0-9_ -]+", k_clean) and not k_clean.isdigit() and not _is_host(k_clean) and "|" not in line:
                formatted_lines.append(f"{_detect_kv_label_emoji(k_clean)} <b>{html_lib.escape(k_clean)}:</b> <code>{html_lib.escape(v_clean)}</code>")
                continue
        if "|" in line:
            parts = [p.strip() for p in line.split("|") if p.strip()]
            if len(parts) >= 2:
                formatted_lines.extend(_format_delimited_fields(parts))
                continue
        if ";" in line and not _is_cookie_str(line):
            parts = [p.strip() for p in line.split(";") if p.strip()]
            if len(parts) >= 2:
                formatted_lines.extend(_format_delimited_fields(parts))
                continue
        if ":" in line and not re.match(r"^https?://", line, re.I):
            parts = [p.strip() for p in line.split(":") if p.strip()]
            if len(parts) >= 2:
                formatted_lines.extend(_format_delimited_fields(parts))
                continue
        if "\t" in line:
            parts = [p.strip() for p in line.split("\t") if p.strip()]
            if len(parts) >= 2:
                formatted_lines.extend(_format_delimited_fields(parts))
                continue
        formatted_lines.append(f"📌 <code>{html_lib.escape(line)}</code>")
    return "\n".join(formatted_lines)


def _looks_like_header_row(row_cells):
    exact_headers = {
        "email", "e-mail", "mail", "pass", "password", "pwd", "host", "ip", "port",
        "user", "username", "login", "key", "token", "refresh_token", "client_id",
        "data", "account", "accounts", "product", "products", "item", "items",
        "proxy", "proxies", "region", "country", "status", "note", "notes", "id", "no", "sl",
    }
    non_empty = [str(c).strip() for c in row_cells if str(c).strip()]
    if not non_empty:
        return False
    for c in non_empty:
        if any(ch in c for ch in ("@", "|", "/", "\\")) or ":" in c or len(c) > 25:
            return False
    return all(c.lower() in exact_headers for c in non_empty)


def parse_text_stock_items(raw_text):
    decoded = str(raw_text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not decoded:
        return []
    blocks = [b.strip() for b in re.split(r'\n\s*\n+', decoded) if b.strip()]
    multiline_blocks = [b for b in blocks if "\n" in b]
    if len(blocks) > 1 and multiline_blocks:
        kv_pat = re.compile(r'^(?:\d+\.\s*)?(?:host|ip|port|user|username|pass|password|email|mail|token|refresh_token|client_id|key|login|region|type|proxy|link|url|code|2fa|cookie)\s*:\s*\S+', re.I)
        if all(2 <= len(b.splitlines()) <= 12 and all(kv_pat.match(ln.strip()) for ln in b.splitlines() if ln.strip()) for b in multiline_blocks):
            return blocks
    return [ln.strip() for ln in decoded.splitlines() if ln.strip()]


def parse_spreadsheet_upload(filename, raw_bytes):
    fname = str(filename or "").lower()
    rows = []
    if fname.endswith(".xlsx"):
        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
            shared_strings = []
            if "xl/sharedStrings.xml" in zf.namelist():
                ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                for si in ss_root.iter():
                    if si.tag.endswith("}si") or si.tag == "si":
                        shared_strings.append("".join(t.text or "" for t in si.iter() if t.tag.endswith("}t") or t.tag == "t"))
            sheet_files = sorted(n for n in zf.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
            if not sheet_files:
                raise ValueError("No worksheet found inside XLSX file.")
            ws_root = ET.fromstring(zf.read(sheet_files[0]))
            for row_el in ws_root.iter():
                if not (row_el.tag.endswith("}row") or row_el.tag == "row"):
                    continue
                row_vals = []
                for c_el in row_el:
                    if not (c_el.tag.endswith("}c") or c_el.tag == "c"):
                        continue
                    c_type, val = c_el.attrib.get("t", ""), ""
                    if c_type == "inlineStr":
                        val = "".join(t.text or "" for t in c_el.iter() if t.tag.endswith("}t") or t.tag == "t")
                    else:
                        v_el = next((ch for ch in c_el if ch.tag.endswith("}v") or ch.tag == "v"), None)
                        if v_el is not None and v_el.text is not None:
                            v_txt = str(v_el.text).strip()
                            val = (shared_strings[int(v_txt)] if int(v_txt) < len(shared_strings) else v_txt) if (c_type == "s" and v_txt.isdigit()) else v_txt
                    row_vals.append(str(val).strip())
                if any(row_vals):
                    rows.append(row_vals)
    elif fname.endswith(".csv"):
        decoded = raw_bytes.decode("utf-8-sig", errors="replace")
        if "," not in decoded:
            return parse_text_stock_items(decoded)
        for r in csv.reader(io.StringIO(decoded)):
            cleaned = [str(c).strip() for c in r]
            if any(cleaned):
                rows.append(cleaned)
        raw_lines = [ln.strip() for ln in decoded.splitlines() if ln.strip()]
        if len(raw_lines) > 1 and len(rows) < len(raw_lines) and any(ln.count('"') % 2 == 1 for ln in raw_lines):
            rows = [[c.strip() for c in ln.split(",") if c.strip()] for ln in raw_lines]
    else:
        return parse_text_stock_items(raw_bytes.decode("utf-8-sig", errors="replace"))
    if not rows:
        return []
    has_header = len(rows) > 1 and _looks_like_header_row(rows[0])
    headers, data_rows, items = (rows[0] if has_header else []), (rows[1:] if has_header else rows), []
    for r in data_rows:
        if has_header and len(headers) > 1:
            pairs = [f"{headers[idx] if idx < len(headers) and headers[idx] else f'Field{idx + 1}'}: {val}" for idx, val in enumerate(r) if val]
            if pairs:
                items.append("\n".join(pairs))
        else:
            non_empty = [c for c in r if c]
            if len(non_empty) == 1:
                items.append(non_empty[0])
            elif non_empty:
                items.append(" | ".join(non_empty))
    return items


def generate_export_file(records, fmt, title="products"):
    items = [str(r["item_data"] or "").strip() for r in records if str(r["item_data"] or "").strip()]
    safe_base = re.sub(r"[^A-Za-z0-9_-]+", "_", str(title or "products")).strip("_") or "products"
    fmt = fmt.lower()
    if fmt == "txt":
        return ("\n\n" if any("\n" in it for it in items) else "\n").join(items).encode("utf-8"), f"{safe_base}.txt"
    if fmt == "env":
        return "\n".join(it.replace("\r\n", "\n").replace("\n", " | ") for it in items).encode("utf-8"), f"{safe_base}.env"
    if fmt == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        for it in items:
            writer.writerow([it.replace("\r\n", "\n").replace("\n", " | ")])
        return buf.getvalue().encode("utf-8-sig"), f"{safe_base}.csv"
    if fmt == "xlsx":
        row_xml = "".join(f'<row r="{i}"><c r="A{i}" t="inlineStr"><is><t>{xml_escape(it.replace(chr(13)+chr(10), chr(10)).replace(chr(10), " | "))}</t></is></c></row>' for i, it in enumerate(items, 1))
        sheet_xml = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>{row_xml}</sheetData></worksheet>'
        ct = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>'
        rels = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>'
        wb = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Products" sheetId="1" r:id="rId1"/></sheets></workbook>'
        wrels = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>'
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("[Content_Types].xml", ct)
            zf.writestr("_rels/.rels", rels)
            zf.writestr("xl/workbook.xml", wb)
            zf.writestr("xl/_rels/workbook.xml.rels", wrels)
            zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
        return out.getvalue(), f"{safe_base}.xlsx"
    return "\n".join(items).encode("utf-8"), f"{safe_base}.txt"


def _cleanup_force_join_cache(now=None):
    global _force_join_cache_last_cleanup
    now = time.monotonic() if now is None else now
    with _force_join_cache_lock:
        if len(_force_join_cache) <= 10000 and now - _force_join_cache_last_cleanup < 60:
            return
        for uid in [u for u, t in _force_join_cache.items() if now - t >= 5]:
            _force_join_cache.pop(uid, None)
        if len(_force_join_cache) > 10000:
            for uid, _ in sorted(_force_join_cache.items(), key=lambda x: x[1])[:len(_force_join_cache) - 10000]:
                _force_join_cache.pop(uid, None)
        _force_join_cache_last_cleanup = now


def get_db():
    conn = sqlite3.connect(RUNTIME_DB_PATH, check_same_thread=False, timeout=30)
    conn.execute("PRAGMA busy_timeout = 30000")
    conn.execute("PRAGMA synchronous = FULL")
    conn.execute("PRAGMA wal_autocheckpoint = 1000")
    conn.row_factory = sqlite3.Row
    return conn


def hash_stock_item(item_data):
    return hashlib.sha256(str(item_data or "").strip().encode("utf-8")).hexdigest()


def init_db():
    conn = get_db()
    conn.execute("PRAGMA journal_mode = WAL")
    c = conn.cursor()
    c.execute('CREATE TABLE IF NOT EXISTS users (user_id INTEGER PRIMARY KEY, first_name TEXT, username TEXT DEFAULT "", balance REAL DEFAULT 0.0, ref_earnings REAL DEFAULT 0.0, referred_by INTEGER DEFAULT 0, joined_date TEXT, is_banned INTEGER DEFAULT 0)')
    c.execute('CREATE TABLE IF NOT EXISTS admins (user_id INTEGER PRIMARY KEY)')
    c.execute('CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)')
    c.execute('CREATE TABLE IF NOT EXISTS channels (username TEXT PRIMARY KEY, join_url TEXT DEFAULT "", button_label TEXT DEFAULT "")')
    c.execute('CREATE TABLE IF NOT EXISTS categories (name TEXT PRIMARY KEY)')
    c.execute('CREATE TABLE IF NOT EXISTS payment_methods (name TEXT PRIMARY KEY, number_or_address TEXT, min_deposit REAL DEFAULT 10.0, icon_key TEXT DEFAULT "card")')
    c.execute('CREATE TABLE IF NOT EXISTS product_catalog (id INTEGER PRIMARY KEY AUTOINCREMENT, category TEXT, title TEXT, price REAL, UNIQUE(category, title))')
    c.execute('CREATE TABLE IF NOT EXISTS products (id INTEGER PRIMARY KEY AUTOINCREMENT, category TEXT, title TEXT, price REAL, item_data TEXT)')
    c.execute('CREATE TABLE IF NOT EXISTS sold_stock_hashes (item_hash TEXT PRIMARY KEY, sold_at TEXT)')
    c.execute('CREATE TABLE IF NOT EXISTS purchases (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, title TEXT, price REAL, date TEXT, item_data TEXT DEFAULT "", batch_id TEXT DEFAULT "")')
    c.execute('CREATE TABLE IF NOT EXISTS deposits (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, amount REAL, method TEXT, trx_id TEXT UNIQUE, screenshot_file_id TEXT, status TEXT DEFAULT "pending", approved_by INTEGER, approved_at TIMESTAMP, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, hidden_by_user INTEGER DEFAULT 0)')
    c.execute('CREATE TABLE IF NOT EXISTS manual_orders (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, category TEXT, title TEXT, qty INTEGER, unit_price REAL, total_price REAL, status TEXT DEFAULT "pending", created_at REAL, expires_at REAL, resolved_by INTEGER, resolved_at TEXT DEFAULT "", delivered_data TEXT DEFAULT "")')
    c.execute('CREATE TABLE IF NOT EXISTS withdrawals (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, amount REAL, method TEXT, account_info TEXT, status TEXT DEFAULT "pending", processed_by INTEGER, processed_at TIMESTAMP, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)')
    c.execute('CREATE TABLE IF NOT EXISTS deleted_categories (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, deleted_at REAL, deleted_date TEXT)')
    c.execute('CREATE TABLE IF NOT EXISTS deleted_products (id INTEGER PRIMARY KEY AUTOINCREMENT, category TEXT, title TEXT, price REAL, item_data TEXT DEFAULT "", deleted_at REAL, deleted_date TEXT)')
    c.execute('CREATE TABLE IF NOT EXISTS meta_bonus_rules (id INTEGER PRIMARY KEY AUTOINCREMENT, min_qty INTEGER UNIQUE, bonus_qty INTEGER)')

    for tbl, col, sql in [
        ("users", "username", "ALTER TABLE users ADD COLUMN username TEXT DEFAULT ''"),
        ("channels", "join_url", "ALTER TABLE channels ADD COLUMN join_url TEXT DEFAULT ''"),
        ("channels", "button_label", "ALTER TABLE channels ADD COLUMN button_label TEXT DEFAULT ''"),
        ("deposits", "screenshot_file_id", "ALTER TABLE deposits ADD COLUMN screenshot_file_id TEXT"),
        ("deposits", "hidden_by_user", "ALTER TABLE deposits ADD COLUMN hidden_by_user INTEGER DEFAULT 0"),
        ("purchases", "item_data", "ALTER TABLE purchases ADD COLUMN item_data TEXT DEFAULT ''"),
        ("purchases", "batch_id", "ALTER TABLE purchases ADD COLUMN batch_id TEXT DEFAULT ''"),
    ]:
        if col not in {r["name"] for r in c.execute(f'PRAGMA table_info("{tbl}")')}:
            try:
                c.execute(sql)
            except sqlite3.OperationalError:
                pass

    c.execute("INSERT OR IGNORE INTO product_catalog (category, title, price) SELECT category, title, MIN(price) FROM products GROUP BY category, title")
    c.execute("INSERT OR IGNORE INTO admins (user_id) VALUES (?)", (SUPER_ADMIN_ID,))
    for k, v in [('referral_commission', '10'), ('support_link', f'https://t.me/{OWNER_USERNAME.lstrip("@")}'), ('force_join_status', 'ON'), ('usdt_rate', '120'), ('min_withdraw', '50'), ('welcome_message', '')]:
        c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, v))
    for m_name, m_num, m_min, m_icon in [('bKash', '01700000000', 10.0, 'bkash'), ('Nagad', '01700000000', 10.0, 'nagad'), ('Rocket', '01700000000', 10.0, 'rocket'), ('Upay', '01700000000', 10.0, 'upay'), ('Binance', '1261150963', 0.1, 'binance')]:
        c.execute("INSERT OR IGNORE INTO payment_methods (name, number_or_address, min_deposit, icon_key) VALUES (?, ?, ?, ?)", (m_name, m_num, m_min, m_icon))
    c.execute("CREATE INDEX IF NOT EXISTS idx_users_referred_by ON users(referred_by)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_products_category_title ON products(category, title)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_purchases_user_id_id ON purchases(user_id, id DESC)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_purchases_batch_id ON purchases(batch_id)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_deposits_user_status_id ON deposits(user_id, status, id)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_manual_orders_status_exp ON manual_orders(status, expires_at)")
    conn.execute("PRAGMA optimize")
    conn.commit()
    conn.close()


def is_admin(user_id):
    if int(user_id) == SUPER_ADMIN_ID:
        return True
    conn = get_db()
    res = conn.execute("SELECT user_id FROM admins WHERE user_id = ?", (user_id,)).fetchone()
    conn.close()
    return res is not None


def is_user_banned(user_id):
    conn = get_db()
    res = conn.execute("SELECT is_banned FROM users WHERE user_id = ?", (user_id,)).fetchone()
    conn.close()
    return (res['is_banned'] == 1) if res else False


def get_all_admin_ids():
    conn = get_db()
    ids = {int(r['user_id']) for r in conn.execute("SELECT user_id FROM admins").fetchall()}
    conn.close()
    ids.add(SUPER_ADMIN_ID)
    return list(ids)


def get_total_users_count():
    conn = get_db()
    res = conn.execute("SELECT COUNT(*) as total FROM users").fetchone()
    conn.close()
    return res['total'] if res else 0


def get_or_create_user(user_id, name, ref_id=0, username=""):
    conn = get_db()
    c = conn.cursor()
    user = c.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
    if not user:
        c.execute("INSERT INTO users (user_id, first_name, username, balance, ref_earnings, referred_by, joined_date, is_banned) VALUES (?, ?, ?, 0.0, 0.0, ?, ?, 0)", (user_id, name, username or "", ref_id, datetime.now().strftime("%Y-%m-%d")))
        conn.commit()
        user = c.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
    elif (username and user["username"] != username) or (name and user["first_name"] != name):
        c.execute("UPDATE users SET first_name = ?, username = ? WHERE user_id = ?", (name, username or user["username"], user_id))
        conn.commit()
        user = c.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
    conn.close()
    return user


def get_setting(key):
    conn = get_db()
    res = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    conn.close()
    return res['value'] if res else ""


def set_setting(key, value):
    conn = get_db()
    conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, value))
    conn.commit()
    conn.close()


def get_usdt_rate():
    try:
        rate = float(get_setting('usdt_rate') or 120.0)
        return rate if rate > 0 else 120.0
    except (TypeError, ValueError):
        return 120.0


def get_meta_bonus_qty(cat_name, buy_qty):
    if "meta" not in str(cat_name or "").lower():
        return 0
    conn = get_db()
    row = conn.execute("SELECT bonus_qty FROM meta_bonus_rules WHERE min_qty <= ? ORDER BY min_qty DESC LIMIT 1", (int(buy_qty),)).fetchone()
    conn.close()
    return int(row["bonus_qty"]) if row else 0


def get_meta_bonus_rules_list():
    conn = get_db()
    rows = conn.execute("SELECT id, min_qty, bonus_qty FROM meta_bonus_rules ORDER BY min_qty ASC").fetchall()
    conn.close()
    return rows

# @iamGuruX #
def get_support_button_info():
    raw = get_setting("support_link").strip() or f"https://t.me/{OWNER_USERNAME.lstrip('@')}"
    if "|" in raw:
        label, target = [x.strip() for x in raw.split("|", 1)]
    else:
        label, target = "", raw
    if target.startswith("@"):
        url, label = f"https://t.me/{target[1:]}", (label or target)
    elif re.match(r"^(?:https?://)?(?:t\.me|telegram\.me)/", target, re.I):
        url = target if target.startswith(("http://", "https://")) else f"https://{target}"
        if not label:
            path = urlparse(url).path.strip("/").split("/", 1)[0]
            label = f"@{path}" if path and not path.startswith("+") else "Support"
    else:
        clean = target.lstrip("@")
        ok = bool(re.fullmatch(r"[A-Za-z0-9_]{4,32}", clean))
        url = f"https://t.me/{clean}" if ok else f"https://t.me/{OWNER_USERNAME.lstrip('@')}"
        label = label or (f"@{clean}" if ok else target)
    return label, url


def get_pending_deposit(user_id):
    conn = get_db()
    pending = conn.execute("SELECT id, amount, method, trx_id, created_at FROM deposits WHERE user_id = ? AND status = 'pending' ORDER BY id ASC LIMIT 1", (user_id,)).fetchone()
    conn.close()
    return pending


def archive_category_row(conn, cat_row, now_ts=None, date_str=None):
    if not cat_row:
        return
    now_ts = time.time() if now_ts is None else now_ts
    date_str = datetime.now().strftime("%m-%d-%Y") if date_str is None else date_str
    conn.execute("INSERT INTO deleted_categories (name, deleted_at, deleted_date) VALUES (?, ?, ?)", (cat_row["name"], now_ts, date_str))


def archive_product_catalog_row(conn, cp_row, now_ts=None, date_str=None):
    if not cp_row:
        return
    now_ts = time.time() if now_ts is None else now_ts
    date_str = datetime.now().strftime("%m-%d-%Y") if date_str is None else date_str
    stock_rows = conn.execute("SELECT item_data FROM products WHERE category = ? AND title = ?", (cp_row["category"], cp_row["title"])).fetchall()
    if stock_rows:
        for sr in stock_rows:
            conn.execute("INSERT INTO deleted_products (category, title, price, item_data, deleted_at, deleted_date) VALUES (?, ?, ?, ?, ?, ?)", (cp_row["category"], cp_row["title"], float(cp_row["price"]), sr["item_data"], now_ts, date_str))
    else:
        conn.execute("INSERT INTO deleted_products (category, title, price, item_data, deleted_at, deleted_date) VALUES (?, ?, ?, '', ?, ?)", (cp_row["category"], cp_row["title"], float(cp_row["price"]), now_ts, date_str))


def parse_recover_date_filter(filter_spec):
    if filter_spec == "today":
        today_str = datetime.now().strftime("%m-%d-%Y")
        return "deleted_date = ?", (today_str,), f"Today ({today_str})"
    if filter_spec in ("7d", "30d", "365d"):
        days = int(filter_spec[:-1])
        return "deleted_at >= ?", (time.time() - (days * 86400),), f"Last {days} Days"
    if filter_spec.startswith("date:"):
        d_str = filter_spec.split(":", 1)[1]
        return "deleted_date = ?", (d_str,), f"Date: {d_str}"
    return "1=1", (), "All"

# @iamGuruX ##
def restore_deleted_categories_by_filter(filter_spec, cat_id=None):
    where_sql, params, _ = parse_recover_date_filter(filter_spec)
    conn = get_db()
    restored = 0
    try:
        conn.execute("BEGIN IMMEDIATE")
        rows = conn.execute("SELECT * FROM deleted_categories WHERE id = ?", (cat_id,)).fetchall() if cat_id is not None else conn.execute(f"SELECT * FROM deleted_categories WHERE {where_sql}", params).fetchall()
        for r in rows:
            conn.execute("INSERT OR IGNORE INTO categories (name) VALUES (?)", (r["name"],))
            conn.execute("DELETE FROM deleted_categories WHERE id = ?", (r["id"],))
            restored += 1
        conn.commit()
    finally:
        conn.close()
    return restored


def restore_deleted_products_by_filter(filter_spec, sample_id=None):
    where_sql, params, _ = parse_recover_date_filter(filter_spec)
    conn = get_db()
    restored_prods, restored_items, skipped_sold, skipped_dup = 0, 0, 0, 0
    try:
        conn.execute("BEGIN IMMEDIATE")
        if sample_id is not None:
            sample = conn.execute("SELECT category, title FROM deleted_products WHERE id = ?", (sample_id,)).fetchone()
            if not sample:
                conn.rollback()
                return 0, 0, 0, 0
            rows = conn.execute(f"SELECT * FROM deleted_products WHERE category = ? AND title = ? AND {where_sql}", (sample["category"], sample["title"], *params)).fetchall()
        else:
            rows = conn.execute(f"SELECT * FROM deleted_products WHERE {where_sql}", params).fetchall()
        sold_hashes = {r["item_hash"] for r in conn.execute("SELECT item_hash FROM sold_stock_hashes").fetchall()}
        existing_hashes = {hash_stock_item(r["item_data"]) for r in conn.execute("SELECT item_data FROM products").fetchall()}
        seen_catalog = set()
        for r in rows:
            cat_name, title = r["category"], r["title"]
            conn.execute("INSERT OR IGNORE INTO categories (name) VALUES (?)", (cat_name,))
            if (cat_name, title) not in seen_catalog:
                seen_catalog.add((cat_name, title))
                restored_prods += 1
                conn.execute("INSERT INTO product_catalog (category, title, price) VALUES (?, ?, ?) ON CONFLICT(category, title) DO UPDATE SET price = excluded.price", (cat_name, title, float(r["price"])))
            item_data = str(r["item_data"] or "").strip()
            if item_data:
                h = hash_stock_item(item_data)
                if h in sold_hashes:
                    skipped_sold += 1
                elif h in existing_hashes:
                    skipped_dup += 1
                else:
                    existing_hashes.add(h)
                    conn.execute("INSERT INTO products (category, title, price, item_data) VALUES (?, ?, ?, ?)", (cat_name, title, float(r["price"]), item_data))
                    restored_items += 1
            conn.execute("DELETE FROM deleted_products WHERE id = ?", (r["id"],))
        conn.commit()
    finally:
        conn.close()
    return restored_prods, restored_items, skipped_sold, skipped_dup


def build_users_data_exports():
    conn = get_db()
    users = conn.execute("SELECT user_id, first_name, username, balance, ref_earnings, joined_date, is_banned FROM users ORDER BY user_id ASC").fetchall()
    conn.close()
    txt_lines, csv_buf = [], io.StringIO()
    writer = csv.writer(csv_buf)
    writer.writerow(["User ID", "Name", "Username", "Balance (BDT)", "Ref Earnings (BDT)", "Joined Date", "Status"])
    for u in users:
        uname = f"@{u['username']}" if u["username"] else "-"
        status = "Banned" if u["is_banned"] == 1 else "Active"
        txt_lines.append(f"Name: {u['first_name'] or 'User'} | ID: {u['user_id']} | Username: {uname} | Balance: {float(u['balance'] or 0):.2f} BDT | Ref: {float(u['ref_earnings'] or 0):.2f} BDT | Joined: {u['joined_date'] or '-'} | Status: {status}")
        writer.writerow([u["user_id"], u["first_name"] or "User", uname, f"{float(u['balance'] or 0):.2f}", f"{float(u['ref_earnings'] or 0):.2f}", u["joined_date"] or "-", status])
    return ("\n".join(txt_lines) if txt_lines else "No users found.").encode("utf-8"), csv_buf.getvalue().encode("utf-8-sig"), len(users)


def build_env_file_bytes():
    lines = [
        f"BOT_TOKEN={BOT_TOKEN}",
        f"SUPER_ADMIN_ID={SUPER_ADMIN_ID}",
        f"RUNTIME_DB_PATH={RUNTIME_DB_PATH}",
        f"USDT_RATE={get_setting('usdt_rate') or '120'}",
        f"PORT={os.getenv('PORT', '8080')}",
    ]
    return ("\n".join(lines) + "\n").encode("utf-8")


BOT_BACKUP_TABLES = (
    "users", "admins", "settings", "channels", "categories",
    "payment_methods", "product_catalog", "products", "sold_stock_hashes",
    "purchases", "deposits", "manual_orders", "withdrawals",
    "deleted_categories", "deleted_products", "meta_bonus_rules",
)
CORE_BACKUP_TABLES = {"users", "admins", "settings", "channels", "categories", "payment_methods", "products", "purchases", "deposits"}
BOT_BACKUP_HEADERS = ("table", "record_key", "record_json")

# @iamGuruX #
def _get_backup_rows():
    conn = get_db()
    values = [list(BOT_BACKUP_HEADERS)]
    try:
        conn.execute("BEGIN")
        for table_name in BOT_BACKUP_TABLES:
            columns = list(conn.execute(f'PRAGMA table_info("{table_name}")').fetchall())
            primary_keys = [row["name"] for row in sorted((c for c in columns if c["pk"]), key=lambda c: c["pk"])]
            cursor = conn.execute(f'SELECT * FROM "{table_name}"')
            column_names = [item[0] for item in cursor.description]
            for row in cursor.fetchall():
                record = {name: row[name] for name in column_names}
                key_values = [record[name] for name in primary_keys] if primary_keys else [hashlib.sha256(json.dumps(record, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")).hexdigest()]
                values.append([table_name, json.dumps(key_values, ensure_ascii=False, separators=(",", ":"), default=str), json.dumps(record, ensure_ascii=False, sort_keys=True, default=str)])
    finally:
        conn.close()
    values[1:] = sorted(values[1:], key=lambda row: (row[0], row[1]))
    return values


def _backup_rows_to_tables(values):
    if not values or tuple(values[0][:3]) != BOT_BACKUP_HEADERS:
        raise ValueError("Invalid backup file header format.")
    tables = {name: {} for name in BOT_BACKUP_TABLES}
    for row_number, row in enumerate(values[1:], start=2):
        if len(row) < 3 or not any(str(cell).strip() for cell in row[:3]):
            continue
        table_name, record_key, record_json = (str(row[i]).strip() for i in range(3))
        if table_name in tables:
            try:
                tables[table_name][record_key] = json.loads(record_json)
            except (TypeError, json.JSONDecodeError) as error:
                raise ValueError(f"Invalid JSON at backup row {row_number}.") from error
    return {t: list(recs.values()) for t, recs in tables.items()}


def validate_backup_tables(tables):
    if not isinstance(tables, dict) or not CORE_BACKUP_TABLES.issubset(set(tables)):
        raise ValueError("Required tables are missing in backup file.")
    conn = get_db()
    try:
        validated = {}
        for table_name in BOT_BACKUP_TABLES:
            columns = conn.execute(f'PRAGMA table_info("{table_name}")').fetchall()
            col_names = {row["name"] for row in columns}
            pk_names = {row["name"] for row in columns if row["pk"]}
            records = tables.get(table_name, [])
            if not isinstance(records, list):
                raise ValueError(f"Invalid backup list for {table_name}.")
            validated[table_name] = []
            for record in records:
                if not isinstance(record, dict) or not record:
                    raise ValueError(f"Invalid backup record in {table_name}.")
                cleaned_rec = {k: v for k, v in record.items() if k in col_names}
                if any(k not in cleaned_rec or cleaned_rec[k] is None for k in pk_names):
                    raise ValueError(f"Missing primary key in {table_name}.")
                validated[table_name].append(cleaned_rec)
        return validated
    finally:
        conn.close()


def parse_backup_upload(raw_bytes):
    try:
        payload = json.loads(raw_bytes.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("File is not valid UTF-8 JSON.") from error
    if not isinstance(payload, dict) or payload.get("backup_format") != "gx-shop-full-state":
        raise ValueError("Not a valid Shop Bot full backup file.")
    if payload.get("backup_version") != 1:
        raise ValueError("Unsupported backup version.")
    tables = validate_backup_tables(payload.get("tables"))
    return tables, {t: len(tables[t]) for t in BOT_BACKUP_TABLES}


def restore_database_tables(tables):
    validated = validate_backup_tables(tables)
    conn = get_db()
    cursor = conn.cursor()
    added_counts = {t: 0 for t in BOT_BACKUP_TABLES}
    try:
        cursor.execute("BEGIN IMMEDIATE")
        existing_sold = {r["item_hash"]: r["sold_at"] for r in cursor.execute("SELECT item_hash, sold_at FROM sold_stock_hashes").fetchall()}
        for rec in validated.get("sold_stock_hashes", []):
            ih = rec.get("item_hash")
            if ih and ih not in existing_sold:
                sat = rec.get("sold_at") or datetime.now().strftime("%Y-%m-%d %H:%M")
                cursor.execute("INSERT OR IGNORE INTO sold_stock_hashes (item_hash, sold_at) VALUES (?, ?)", (ih, sat))
                added_counts["sold_stock_hashes"] += cursor.rowcount
                existing_sold[ih] = sat
        for rec in validated.get("purchases", []):
            idata = str(rec.get("item_data") or "").strip()
            if idata:
                ih = hash_stock_item(idata)
                if ih not in existing_sold:
                    sat = rec.get("date") or datetime.now().strftime("%Y-%m-%d %H:%M")
                    cursor.execute("INSERT OR IGNORE INTO sold_stock_hashes (item_hash, sold_at) VALUES (?, ?)", (ih, sat))
                    added_counts["sold_stock_hashes"] += cursor.rowcount
                    existing_sold[ih] = sat
        for tbl in ("users", "admins", "channels", "categories", "payment_methods"):
            for record in validated.get(tbl, []):
                names = list(record)
                if names:
                    cols_sql = ", ".join(f'"{n}"' for n in names)
                    ph_sql = ", ".join("?" for _ in names)
                    cursor.execute(f'INSERT OR IGNORE INTO "{tbl}" ({cols_sql}) VALUES ({ph_sql})', [record[n] for n in names])
                    added_counts[tbl] += cursor.rowcount
        for record in validated.get("settings", []):
            k, v = record.get("key"), record.get("value", "")
            if k is not None:
                cursor.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = CASE WHEN settings.value IS NULL OR settings.value = '' THEN excluded.value ELSE settings.value END", (k, v))
                added_counts["settings"] += cursor.rowcount
        existing_catalog = {(r["category"], r["title"]) for r in cursor.execute("SELECT category, title FROM product_catalog").fetchall()}
        for record in validated.get("product_catalog", []):
            key = (record.get("category"), record.get("title"))
            names = [n for n in record if n != "id"]
            if key not in existing_catalog and names:
                cursor.execute(f'INSERT OR IGNORE INTO "product_catalog" ({", ".join(names)}) VALUES ({", ".join("?" for _ in names)})', [record[n] for n in names])
                added_counts["product_catalog"] += cursor.rowcount
                existing_catalog.add(key)
        existing_prod_hashes = {hash_stock_item(r["item_data"]) for r in cursor.execute("SELECT item_data FROM products").fetchall()}
        for record in validated.get("products", []):
            h = hash_stock_item(record.get("item_data"))
            names = [n for n in record if n != "id"]
            if h and h not in existing_sold and h not in existing_prod_hashes and names:
                existing_prod_hashes.add(h)
                cursor.execute(f'INSERT INTO "products" ({", ".join(names)}) VALUES ({", ".join("?" for _ in names)})', [record[n] for n in names])
                added_counts["products"] += cursor.rowcount
        existing_purch = {(r["user_id"], r["title"], r["date"], r["item_data"], r["batch_id"]) for r in cursor.execute("SELECT user_id, title, date, item_data, batch_id FROM purchases").fetchall()}
        for record in validated.get("purchases", []):
            sig = (record.get("user_id"), record.get("title"), record.get("date"), record.get("item_data", ""), record.get("batch_id", ""))
            names = [n for n in record if n != "id"]
            if sig not in existing_purch and names:
                cursor.execute(f'INSERT INTO "purchases" ({", ".join(names)}) VALUES ({", ".join("?" for _ in names)})', [record[n] for n in names])
                added_counts["purchases"] += cursor.rowcount
                existing_purch.add(sig)
        existing_trx = {str(r["trx_id"] or "").strip().lower() for r in cursor.execute("SELECT trx_id FROM deposits").fetchall()}
        for record in validated.get("deposits", []):
            tkey = str(record.get("trx_id") or "").strip().lower()
            names = [n for n in record if n != "id"]
            if tkey and tkey not in existing_trx and names:
                cursor.execute(f'INSERT OR IGNORE INTO "deposits" ({", ".join(names)}) VALUES ({", ".join("?" for _ in names)})', [record[n] for n in names])
                added_counts["deposits"] += cursor.rowcount
                existing_trx.add(tkey)
        existing_mo = {(r["user_id"], r["category"], r["title"], int(r["qty"] or 0), str(r["created_at"])) for r in cursor.execute("SELECT user_id, category, title, qty, created_at FROM manual_orders").fetchall()}
        for record in validated.get("manual_orders", []):
            sig = (record.get("user_id"), record.get("category"), record.get("title"), int(record.get("qty") or 0), str(record.get("created_at")))
            names = [n for n in record if n != "id"]
            if sig not in existing_mo and names:
                cursor.execute(f'INSERT INTO "manual_orders" ({", ".join(names)}) VALUES ({", ".join("?" for _ in names)})', [record[n] for n in names])
                added_counts["manual_orders"] += cursor.rowcount
                existing_mo.add(sig)
        existing_wd = {(r["user_id"], float(r["amount"] or 0), r["method"], r["account_info"], str(r["created_at"])) for r in cursor.execute("SELECT user_id, amount, method, account_info, created_at FROM withdrawals").fetchall()}
        for record in validated.get("withdrawals", []):
            sig = (record.get("user_id"), float(record.get("amount") or 0), record.get("method"), record.get("account_info"), str(record.get("created_at")))
            names = [n for n in record if n != "id"]
            if sig not in existing_wd and names:
                cursor.execute(f'INSERT INTO "withdrawals" ({", ".join(names)}) VALUES ({", ".join("?" for _ in names)})', [record[n] for n in names])
                added_counts["withdrawals"] += cursor.rowcount
                existing_wd.add(sig)
        existing_dc = {(r["name"], str(r["deleted_at"]), str(r["deleted_date"])) for r in cursor.execute("SELECT name, deleted_at, deleted_date FROM deleted_categories").fetchall()}
        for record in validated.get("deleted_categories", []):
            sig = (record.get("name"), str(record.get("deleted_at")), str(record.get("deleted_date")))
            names = [n for n in record if n != "id"]
            if sig not in existing_dc and names:
                cursor.execute(f'INSERT INTO "deleted_categories" ({", ".join(names)}) VALUES ({", ".join("?" for _ in names)})', [record[n] for n in names])
                added_counts["deleted_categories"] += cursor.rowcount
                existing_dc.add(sig)
        existing_dp = {(r["category"], r["title"], str(r["item_data"]), str(r["deleted_at"])) for r in cursor.execute("SELECT category, title, item_data, deleted_at FROM deleted_products").fetchall()}
        for record in validated.get("deleted_products", []):
            sig = (record.get("category"), record.get("title"), str(record.get("item_data")), str(record.get("deleted_at")))
            names = [n for n in record if n != "id"]
            if sig not in existing_dp and names:
                cursor.execute(f'INSERT INTO "deleted_products" ({", ".join(names)}) VALUES ({", ".join("?" for _ in names)})', [record[n] for n in names])
                added_counts["deleted_products"] += cursor.rowcount
                existing_dp.add(sig)
        for record in validated.get("meta_bonus_rules", []):
            mq, bq = record.get("min_qty"), record.get("bonus_qty")
            if mq and bq:
                cursor.execute("INSERT OR IGNORE INTO meta_bonus_rules (min_qty, bonus_qty) VALUES (?, ?)", (int(mq), int(bq)))
                added_counts["meta_bonus_rules"] += cursor.rowcount
        cursor.execute("INSERT OR IGNORE INTO categories (name) SELECT DISTINCT category FROM products WHERE category IS NOT NULL AND category != ''")
        cursor.execute("INSERT OR IGNORE INTO product_catalog (category, title, price) SELECT category, title, MIN(price) FROM products GROUP BY category, title")
        cursor.execute("INSERT OR IGNORE INTO admins (user_id) VALUES (?)", (SUPER_ADMIN_ID,))
        conn.commit()
        return added_counts
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def build_full_backup():
    rows = _get_backup_rows()
    return {
        "backup_format": "gx-shop-full-state",
        "backup_version": 1,
        "created_at": datetime.utcnow().isoformat(timespec="seconds") + "Z",
        "tables": _backup_rows_to_tables([list(BOT_BACKUP_HEADERS), *rows[1:]]),
    }


def reset_all_bot_data():
    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        for table_name in BOT_BACKUP_TABLES:
            conn.execute(f'DELETE FROM "{table_name}"')
        conn.execute("DELETE FROM sqlite_sequence WHERE name IN ('products', 'product_catalog', 'purchases', 'deposits', 'manual_orders', 'withdrawals', 'deleted_categories', 'deleted_products', 'meta_bonus_rules')")
        conn.execute("INSERT INTO admins (user_id) VALUES (?)", (SUPER_ADMIN_ID,))
        conn.executemany("INSERT INTO settings (key, value) VALUES (?, ?)", [("referral_commission", "10"), ("support_link", f"https://t.me/{OWNER_USERNAME.lstrip('@')}"), ("force_join_status", "ON"), ("usdt_rate", "120"), ("min_withdraw", "50"), ("welcome_message", "")])
        conn.executemany("INSERT INTO payment_methods (name, number_or_address, min_deposit, icon_key) VALUES (?, ?, ?, ?)", [("bKash", "01700000000", 10.0, "bkash"), ("Nagad", "01700000000", 10.0, "nagad"), ("Rocket", "01700000000", 10.0, "rocket"), ("Upay", "01700000000", 10.0, "upay"), ("Binance", "1261150963", 0.1, "binance")])
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    with _force_join_cache_lock:
        _force_join_cache.clear()


async def safe_delete_msg(context, chat_id, message_id):
    try:
        if message_id:
            await context.bot.delete_message(chat_id=chat_id, message_id=message_id)
    except Exception:
        pass

# @iamGuruX #
def parse_force_join_channel_input(raw_value):
    raw = str(raw_value or "").strip()
    if not raw:
        return None, None, "", "Channel info cannot be empty."
    button_label, target_part = "", raw
    slash_match = re.match(r"^(.*?)\s+/\s+(.+)$", raw)
    if slash_match and not raw.startswith(("http://", "https://")):
        button_label, target_part = slash_match.group(1).strip(), slash_match.group(2).strip()
    elif "/" in raw and not raw.startswith(("http://", "https://")):
        left, right = raw.split("/", 1)
        if right.strip().startswith(("@", "http://", "https://", "-100")):
            button_label, target_part = left.strip(), right.strip()
    target, separator, invite = target_part.partition("|")
    target, invite = target.strip(), (invite.strip() if separator else "")
    if invite and not re.match(r"^https?://t\.me/(?:\+|joinchat/)", invite, re.I):
        return None, None, "", "Private invite link must be in https://t.me/+... format."
    if re.fullmatch(r"-100\d{5,}", target):
        if not invite:
            return None, None, "", "Private channel must include invite link: <code>Button / -100ID | https://t.me/+invite</code>"
        return target, invite, button_label, None
    if target.startswith(("https://t.me/", "http://t.me/")):
        path = urlparse(target).path.strip("/")
        if path.startswith("+") or path.startswith("joinchat/"):
            return None, None, "", "Use <code>Button / -100ChatID | https://t.me/+...</code> for private channels."
        target = path.split("/", 1)[0]
    target = target.lstrip("@")
    if invite:
        return None, None, "", "Invite link is only needed for private -100 Chat IDs."
    if re.fullmatch(r"[A-Za-z0-9_]{5,32}", target):
        return f"@{target}", f"https://t.me/{target}", button_label, None
    return None, None, "", "Invalid format.\n• <code>Button Name / @channel</code>\n• or <code>@channel</code>"


def get_channel_button_meta(channel_ref):
    conn = get_db()
    row = conn.execute("SELECT join_url, button_label FROM channels WHERE username = ?", (str(channel_ref),)).fetchone()
    conn.close()
    join_url = row["join_url"] if row and row["join_url"] else ""
    label = row["button_label"] if row and row["button_label"] else "Join Channel"
    if not join_url:
        val = str(channel_ref or "").strip()
        if val.startswith("@"):
            join_url = f"https://t.me/{val[1:]}"
        elif re.fullmatch(r"[A-Za-z0-9_]{5,32}", val):
            join_url = f"https://t.me/{val}"
    return join_url, label


async def check_force_join(user_id, context: ContextTypes.DEFAULT_TYPE):
    if get_setting('force_join_status') != 'ON':
        return True, []
    cache_now = time.monotonic()
    _cleanup_force_join_cache(cache_now)
    with _force_join_cache_lock:
        cached_at = _force_join_cache.get(user_id)
    if cached_at and cache_now - cached_at < 5:
        return True, []
    conn = get_db()
    channels = [row['username'] for row in conn.execute("SELECT username FROM channels").fetchall()]
    conn.close()
    not_joined = []
    for ch in channels:
        ch_clean = str(ch).strip()
        try:
            chat_id = int(ch_clean) if re.fullmatch(r"-100\d{5,}", ch_clean) else ch_clean
            member = await context.bot.get_chat_member(chat_id=chat_id, user_id=user_id)
            if member.status in ['left', 'kicked'] or (member.status == "restricted" and not getattr(member, "is_member", False)):
                not_joined.append(ch_clean)
        except Exception:
            not_joined.append(ch_clean)
    if not not_joined:
        with _force_join_cache_lock:
            _force_join_cache[user_id] = time.monotonic()
        _cleanup_force_join_cache()
    return (len(not_joined) == 0), not_joined


def build_force_join_markup(missing_channels):
    buttons = [[pbtn(label, icon="force_join", style="primary", url=join_url)] for ch in missing_channels for join_url, label in [get_channel_button_meta(ch)] if join_url]
    buttons.append([pbtn("Verify Joined", icon="verify", style="success", callback_data="check_join")])
    return InlineKeyboardMarkup(buttons)


def build_1221_layout(items_buttons, footer_button=None):
    rows = []
    if items_buttons:
        rows.append([items_buttons[0]])
        for idx in range(1, len(items_buttons), 2):
            rows.append(items_buttons[idx:idx + 2])
    if footer_button is not None:
        rows.append([footer_button])
    return InlineKeyboardMarkup(rows)


def get_main_keyboard(user_id):
    keyboard = [
        [rkbtn("Buy Products", icon="buy", style="success")],
        [rkbtn("My Profile", icon="user", style="primary"), rkbtn("Deposit", icon="deposit", style="primary")],
        [rkbtn("Withdraw", icon="withdraw", style="primary"), rkbtn("Support", icon="chat", style="success")],
    ]
    if is_admin(user_id):
        keyboard.append([rkbtn("Admin Panel", icon="admins", style="danger")])
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)


def match_main_menu_action(raw_text):
    return {
        "🛍️ Buy Products": "buy", "Buy Products": "buy",
        "👤 My Profile": "profile", "My Profile": "profile",
        "💳 Deposit": "deposit", "Deposit": "deposit",
        "💸 Withdraw": "withdraw", "Withdraw": "withdraw",
        "💬 Support": "support", "Support": "support",
        "👨‍💻 Admin Panel": "admin_panel", "Admin Panel": "admin_panel",
    }.get(str(raw_text or "").strip(" \t\r\n"))


def build_delivery_buttons(batch_id=None, purch_id=None, back_cb=None):
    prefix, ident = ("dlbatch" if batch_id else "dlpurch"), (batch_id if batch_id else purch_id)
    open_cb = f"openbatch_{batch_id}" if batch_id else f"openpurch_{purch_id}"
    footer = pbtn("Back", icon="back", style="primary", callback_data=back_cb) if back_cb else pbtn("Close", icon="close", style="danger", callback_data="close_msg")
    return InlineKeyboardMarkup([
        [pbtn("Open Here", icon="file", style="success", callback_data=open_cb)],
        [pbtn("CSV", icon="data", style="primary", callback_data=f"{prefix}_csv_{ident}"), pbtn("ENV", icon="gear", style="primary", callback_data=f"{prefix}_env_{ident}")],
        [pbtn("XLSX", icon="dashboard", style="primary", callback_data=f"{prefix}_xlsx_{ident}"), pbtn("TXT", icon="file", style="primary", callback_data=f"{prefix}_txt_{ident}")],
        [footer],
    ])


def build_product_detail_ui(cp, stock, cat_rowid, sel_qty=1):
    cp_id, price, rate = cp["id"], float(cp["price"]), get_usdt_rate()
    p_emo = get_product_emoji(cp["title"])
    sel_qty = max(1, int(sel_qty))
    is_manual = (stock <= 0)
    total_price = price * sel_qty
    amt_txt = f"{total_price:.0f}" if float(total_price).is_integer() else f"{total_price:.2f}"
    bonus_qty = get_meta_bonus_qty(cp["category"], sel_qty)
    bonus_line = f"\n{te('gift')} <b>Free Bonus:</b> +<code>{bonus_qty}</code> Pcs Extra" if bonus_qty > 0 else ""
    offer_hint = ""
    if "meta" in str(cp["category"] or "").lower():
        rules = get_meta_bonus_rules_list()
        if rules:
            offer_hint = "\n" + " · ".join(f"Buy {r['min_qty']}+ Get +{r['bonus_qty']} Free" for r in rules[:3])
            offer_hint = f"\n{te('fire')} <b>Bonus Offer:</b> <i>{offer_hint.strip()}</i>"
    if not is_manual:
        text = (
            f"{p_emo} <b>{html_lib.escape(str(cp['title']))}</b>\n{BODY_LINE}\n"
            f"{te('folder')} <b>Category:</b> {html_lib.escape(str(cp['category']))}\n"
            f"{te('product')} <b>Stock:</b> <code>{stock}</code> Pcs\n"
            f"{te('money')} <b>Price:</b> <code>{price:.2f}</code> BDT / <code>{price / rate:.4f}</code> USDT\n"
            f"{te('number')} <b>Qty:</b> <code>{sel_qty}</code>x · <b>Total:</b> <code>{total_price:.2f}</code> BDT{bonus_line}{offer_hint}\n{BODY_LINE}"
        )
    else:
        text = (
            f"{te('warn')} <b>Product Is Out of Stock!</b>\n{BODY_LINE}\n"
            f"{p_emo} <b>{html_lib.escape(str(cp['title']))}</b> — <code>{price:.2f}</code> BDT\n\n"
            f"You can place a manual order — delivery within 1 to 2 hours (auto-refund if unavailable).\n{BODY_LINE}\n"
            f"{te('number')} <b>Qty:</b> <code>{sel_qty}</code>x · <b>Total:</b> <code>{total_price:.2f}</code> BDT{bonus_line}{offer_hint}"
        )
    custom_cb = f"mocustom_{cp_id}" if is_manual else f"qty_custom_{cp_id}"
    keyboard = [
        [
            pbtn("-", icon="reject", style="danger", callback_data=f"pqty_dec_{cp_id}_{cat_rowid}_{sel_qty}"),
            pbtn(f"{sel_qty}x · {amt_txt}৳", icon="buy", style="success", callback_data=f"pbuy_{cp_id}_{cat_rowid}_{sel_qty}"),
            pbtn("+", icon="add", style="primary", callback_data=f"pqty_inc_{cp_id}_{cat_rowid}_{sel_qty}"),
        ],
        [pbtn("Custom Quantity", icon="note", style="primary", callback_data=custom_cb)],
        [pbtn("1", emoji="1️⃣", style="primary", callback_data=f"pquick_{cp_id}_{cat_rowid}_1"), pbtn("5", emoji="5️⃣", style="primary", callback_data=f"pquick_{cp_id}_{cat_rowid}_5"), pbtn("10", emoji="🔟", style="primary", callback_data=f"pquick_{cp_id}_{cat_rowid}_10")],
        [pbtn("20", emoji="📦", style="primary", callback_data=f"pquick_{cp_id}_{cat_rowid}_20"), pbtn("50", emoji="📦", style="primary", callback_data=f"pquick_{cp_id}_{cat_rowid}_50"), pbtn("100", emoji="📦", style="primary", callback_data=f"pquick_{cp_id}_{cat_rowid}_100")],
        [pbtn("Back", icon="back", style="danger", callback_data=f"buycatid_{cat_rowid}")],
    ]
    return text, InlineKeyboardMarkup(keyboard)


def build_order_summary_text(title, qty, price, user_balance, category="", is_manual=False):
    rate, total = get_usdt_rate(), price * qty
    bonus_qty = get_meta_bonus_qty(category, qty)
    header = "Manual Order Summary" if is_manual else "Order Summary"
    bonus_line = f"\n{te('gift')} <b>Free Bonus</b> : +<code>{bonus_qty}</code> Pcs (Total Delivery: <code>{qty + bonus_qty}</code>)" if bonus_qty > 0 else ""
    extra_note = f"\n{te('watch')} <b>Delivery Time:</b> 1 - 2 Hours (Auto-Refund if failed)" if is_manual else ""
    return (
        f"{te('shield')} <b>{header}</b>\n{BODY_LINE}\n"
        f"{te('product')} <b>Package</b> : {html_lib.escape(str(title))}\n"
        f"{te('number')} <b>Quantity</b> : <code>{qty}</code>x{bonus_line}\n"
        f"{te('money')} <b>Total</b> : <code>{total:.2f}</code> BDT / <code>{total / rate:.4f}</code> USDT\n"
        f"{te('card')} <b>Balance</b> : <code>{user_balance:.2f}</code> BDT{extra_note}\n{BODY_LINE}"
    )


def build_order_summary_keyboard(is_manual=False):
    return InlineKeyboardMarkup([[pbtn("Confirm Order", icon="done", style="success", callback_data="mo_confirm" if is_manual else "qty_confirm"), pbtn("Cancel", icon="close", style="danger", callback_data="qty_cancel")]])


def build_open_here_chunks(records):
    chunks, current, items_in_chunk = [], f"{te('key')} <b>Delivered Product Details ({len(records)} Pcs · Tap to Copy):</b>\n{BODY_LINE}\n", 0
    for idx, rec in enumerate(records, start=1):
        block = f"<b>{idx}.</b>\n<blockquote>{format_item_to_code(rec['item_data'])}</blockquote>\n"
        if items_in_chunk >= 22 or (len(current) + len(block) > 3400 and items_in_chunk > 0):
            chunks.append(current.strip())
            current, items_in_chunk = block, 1
        else:
            current += block
            items_in_chunk += 1
    if current.strip():
        chunks.append(current.strip())
    return chunks


def build_profile_text(user_id, db_user):
    rate, bal = get_usdt_rate(), float(db_user['balance'] or 0.0)
    return (
        f"{te('user')} <b>My Profile</b>\n{BODY_LINE}\n"
        f"{te('user')} <b>Name</b> : {html_lib.escape(str(db_user['first_name'] or 'User'))}\n"
        f"{te('id')} <b>User ID</b> : <code>{user_id}</code>\n"
        f"{te('king')} <b>Type</b> : {'Admin' if is_admin(user_id) else 'User'}\n"
        f"{te('money')} <b>Balance</b> : <code>{bal:.2f}</code> BDT / <code>{bal / rate:.4f}</code> USDT\n"
        f"{te('calendar')} <b>Joined</b> : {html_lib.escape(str(db_user['joined_date'] or '-'))}\n{BODY_LINE}"
    )


def build_profile_keyboard():
    return InlineKeyboardMarkup([
        [pbtn("Balance Details", icon="money", style="primary", callback_data="profile_balance"), pbtn("Deposit History", icon="history", style="primary", callback_data="profile_deposits")],
        [pbtn("Referral", icon="group", style="primary", callback_data="profile_referral"), pbtn("Purchases", icon="buy", style="primary", callback_data="purchases")],
        [pbtn("Close", icon="close", style="danger", callback_data="close_msg")],
    ])


def build_deposit_methods_ui(methods):
    btns = []
    for m in methods:
        lbl = f"{m['name']} (USDT)" if m['name'].lower() == 'binance' else f"{m['name']} ({m['min_deposit']:.0f}+)"
        btns.append(pbtn(pad_wide_label(lbl, 14), style="primary", callback_data=f"depmethod_{m['name']}", emoji=get_payment_method_emoji(m['name'], m['icon_key'])))
    return f"{te('deposit')} <b>Deposit Balance</b>\n{BODY_LINE}\nSelect a payment method below:\n{BODY_LINE}", build_1221_layout(btns, pbtn("Close", icon="close", style="danger", callback_data="close_msg"))


def build_withdraw_methods_ui(bal, min_wd):
    btns = [pbtn(pad_wide_label(m, 14), style="primary", callback_data=f"wdmethod_{m}", emoji=get_payment_method_emoji(m)) for m in ("bKash", "Nagad", "Rocket", "Upay", "Binance")]
    text = f"{te('withdraw')} <b>Withdraw Balance</b>\n{BODY_LINE}\n{te('money')} <b>Balance:</b> <code>{bal:.2f}</code> BDT\n{te('warn')} <b>Min Withdraw:</b> <code>{min_wd:.2f}</code> BDT\n{BODY_LINE}\nSelect a withdrawal method:"
    return text, build_1221_layout(btns, pbtn("Close", icon="close", style="danger", callback_data="close_msg"))


async def send_admin_panel(update: Update):
    usdt_rate, total_users = (get_setting('usdt_rate') or "120"), get_total_users_count()
    keyboard = [
        [pbtn("User Mgmt", icon="user", style="primary", callback_data='admin_user_mgmt'), pbtn("Users Data", icon="data", style="primary", callback_data='admin_download_users')],
        [pbtn("Manual Orders", icon="watch", style="primary", callback_data="admin_manual_orders"), pbtn("Broadcast", icon="megaphone", style="primary", callback_data='admin_broadcast')],
        [pbtn("Leaderboard", icon="king", style="primary", callback_data='view_leaderboard'), pbtn("Admins", icon="admins", style="primary", callback_data='admin_mgmt')],
        [pbtn("Force Join", icon="force_join", style="primary", callback_data='admin_fj_sys'), pbtn("Categories", icon="folder", style="primary", callback_data='admin_cat_mgmt')],
        [pbtn("Add Product", icon="add", style="success", callback_data='admin_add_prod'), pbtn("Meta Bonus", icon="gift", style="success", callback_data='admin_meta_bonus')],
        [pbtn("Recover Deleted", icon="restore", style="success", callback_data='admin_recover_menu'), pbtn("Welcome Msg", icon="hi", style="primary", callback_data='admin_welcome_menu')],
        [pbtn("GX CONTROL", icon="gear", style="danger", callback_data='admin_gx_control'), pbtn("Get Env File", icon="data", style="primary", callback_data="admin_get_env")],
        [pbtn("Backup File", emoji="💾", style="success", callback_data="admin_backup_file"), pbtn("Restore Backup", icon="restore", style="primary", callback_data="admin_restore_file")],
        [pbtn("Delete All Data", icon="stop", style="danger", callback_data="admin_delete_all")],
        [pbtn("Close", icon="close", style="danger", callback_data='close_msg')],
    ]
    text = f"{te('gear')} <b>SYSTEM SETTINGS</b>\n{BODY_LINE}\n{te('group')} <b>Total Users:</b> <code>{total_users}</code>\n{te('dollar')} <b>USDT Rate:</b> <code>1$ = {usdt_rate} BDT</code>"
    if update.callback_query:
        await update.callback_query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="HTML")
    else:
        await update.message.reply_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="HTML")


async def render_categories_menu(update_or_query):
    conn = get_db()
    cats = conn.execute("SELECT rowid, name FROM categories ORDER BY rowid ASC").fetchall()
    conn.close()
    if not cats:
        text, kb = f"{te('close')} <b>No categories available!</b>", InlineKeyboardMarkup([[pbtn("Close", icon="close", style="danger", callback_data="close_msg")]])
        if hasattr(update_or_query, 'edit_message_text'):
            await update_or_query.edit_message_text(text, reply_markup=kb, parse_mode="HTML")
        elif hasattr(update_or_query, 'message'):
            await update_or_query.message.reply_text(text, reply_markup=kb, parse_mode="HTML")
        else:
            await update_or_query.reply_text(text, reply_markup=kb, parse_mode="HTML")
        return
    keyboard, row = [], []
    for c in cats:
        row.append(pbtn(pad_wide_label(c['name'], 14), style="primary", callback_data=f"buycatid_{c['rowid']}", emoji=get_category_emoji(c['name'])))
        if len(row) == 2:
            keyboard.append(row)
            row = []
    if row:
        keyboard.append(row)
    keyboard.append([pbtn("Close", icon="close", style="danger", callback_data="close_msg")])
    text = f"{te('buy')} <b>Buy Products &amp; Services</b>\n{BODY_LINE}\nChoose a category below:\n{BODY_LINE}"
    if hasattr(update_or_query, 'edit_message_text'):
        await update_or_query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="HTML")
    elif hasattr(update_or_query, 'message'):
        await update_or_query.message.reply_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="HTML")
    else:
        await update_or_query.reply_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="HTML")


async def process_expired_manual_orders(bot):
    conn = get_db()
    expired_rows = conn.execute("SELECT id, user_id, title, total_price FROM manual_orders WHERE status = 'pending' AND expires_at <= ?", (time.time(),)).fetchall()
    conn.close()
    for row in expired_rows:
        order_id, user_id, refund_amt, title = row["id"], row["user_id"], float(row["total_price"] or 0.0), row["title"]
        conn = get_db()
        refunded_ok = False
        try:
            conn.execute("BEGIN IMMEDIATE")
            check = conn.execute("SELECT status FROM manual_orders WHERE id = ?", (order_id,)).fetchone()
            if check and check["status"] == "pending":
                conn.execute("UPDATE manual_orders SET status = 'refunded', resolved_at = ? WHERE id = ?", (datetime.now().strftime("%Y-%m-%d %H:%M"), order_id))
                conn.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (refund_amt, user_id))
                conn.commit()
                refunded_ok = True
            else:
                conn.rollback()
        except Exception as e:
            conn.rollback()
            logging.error(f"Auto-refund failed #{order_id}: {e}")
        finally:
            conn.close()
        if refunded_ok:
            try:
                await bot.send_message(chat_id=user_id, text=f"{te('warn')} <b>Sorry, Your Order Has Expired.</b>\n{BODY_LINE}\n{te('product')} <b>Product:</b> {html_lib.escape(str(title))}\n{te('money')} <b>Refunded:</b> <code>{refund_amt:.2f}</code> BDT\n\nYour balance has been automatically refunded.\nNeed help? Contact: {OWNER_USERNAME}", parse_mode="HTML")
            except Exception:
                pass


async def manual_order_expiry_worker(app):
    while True:
        try:
            await process_expired_manual_orders(app.bot)
        except Exception as e:
            logging.error(f"Manual order worker error: {e}")
        await asyncio.sleep(45)


async def finalize_stock_addition(reply_target, context, user, items_to_add, is_zero_stock=False):
    title, category, price = context.user_data.get('add_title'), context.user_data.get('add_category'), float(context.user_data.get('add_price', 0))
    conn = get_db()
    cursor = conn.cursor()
    cat_row = cursor.execute("SELECT rowid FROM categories WHERE name = ?", (category,)).fetchone()
    cat_rowid = cat_row['rowid'] if cat_row else 0
    cursor.execute("INSERT INTO product_catalog (category, title, price) VALUES (?, ?, ?) ON CONFLICT(category, title) DO UPDATE SET price = excluded.price", (category, title, price))
    added_count, sold_items, dup_items = 0, [], []
    if not is_zero_stock:
        existing_hashes = {hash_stock_item(r['item_data']) for r in cursor.execute("SELECT item_data FROM products").fetchall()}
        sold_hashes = {r['item_hash'] for r in cursor.execute("SELECT item_hash FROM sold_stock_hashes").fetchall()}
        for item_data in items_to_add:
            clean_item = str(item_data or "").strip()
            if not clean_item:
                continue
            h = hash_stock_item(clean_item)
            if h in sold_hashes:
                sold_items.append(clean_item)
                continue
            if h in existing_hashes:
                dup_items.append(clean_item)
                continue
            existing_hashes.add(h)
            cursor.execute("INSERT INTO products (category, title, price, item_data) VALUES (?, ?, ?, ?)", (category, title, price, clean_item))
            added_count += 1
    conn.commit()
    total_stock_now = cursor.execute("SELECT COUNT(*) as current_stock FROM products WHERE title = ? AND category = ?", (title, category)).fetchone()['current_stock']
    conn.close()
    context.user_data.clear()
    if is_zero_stock:
        await reply_target.reply_text(f"{te('done')} <b>Product added to catalog (Manual / Out of Stock Mode)!</b>\n{BODY_LINE}\n{te('product')} <b>Name:</b> {html_lib.escape(str(title))}\n{te('folder')} <b>Category:</b> {html_lib.escape(str(category))}\n{te('money')} <b>Price:</b> <code>{price:.2f}</code> BDT", parse_mode="HTML")
        return
    safe_title = re.sub(r"[^A-Za-z0-9_-]+", "_", str(title or "stock")).strip("_") or "stock"
    if sold_items:
        await context.bot.send_document(chat_id=user.id, document=io.BytesIO("\n".join(it.replace("\r\n", "\n").replace("\n", " | ") for it in sold_items).encode("utf-8")), filename=f"already_bought_by_users_{safe_title}.txt", caption=f"{te('warn')} <b>Already Sold Items Skipped:</b> <code>{len(sold_items)}</code> items.", parse_mode="HTML")
    if dup_items:
        await context.bot.send_document(chat_id=user.id, document=io.BytesIO("\n".join(it.replace("\r\n", "\n").replace("\n", " | ") for it in dup_items).encode("utf-8")), filename=f"duplicate_products_{safe_title}.txt", caption=f"{te('warn')} <b>Duplicate Items Skipped:</b> <code>{len(dup_items)}</code> items.", parse_mode="HTML")
    prod_emo = get_product_emoji(title)
    broadcast_text = f"{te('fire')} <b>NEW PRODUCT AVAILABLE!</b>\n{BODY_LINE}\n{prod_emo} <b>Product:</b> {html_lib.escape(str(title))}\n{te('folder')} <b>Category:</b> {html_lib.escape(str(category))}\n{te('money')} <b>Price:</b> <code>{price:.2f}</code> BDT\n{te('data')} <b>Total Stock:</b> <code>{total_stock_now}</code> Pcs\n\n{te('buy')} Tap the button below to buy now!"
    context.user_data['pending_broadcast'] = {"text": broadcast_text, "cat_rowid": cat_rowid}
    total_input = len([it for it in items_to_add if str(it or "").strip()])
    skip_lines = f"\n{te('data')} <b>Total Found in Input:</b> <code>{total_input}</code>"
    if sold_items:
        skip_lines += f"\n{te('scam')} <b>Already Sold Skipped:</b> <code>{len(sold_items)}</code> (TXT sent)"
    if dup_items:
        skip_lines += f"\n{te('warn')} <b>Duplicate Skipped:</b> <code>{len(dup_items)}</code> (TXT sent)"
    await reply_target.reply_text(
        f"{te('party')} <b>Stock Added: {added_count} new items!</b>{skip_lines}\n{BODY_LINE}\n{prod_emo} <b>Name:</b> {html_lib.escape(str(title))}\n{te('folder')} <b>Category:</b> {html_lib.escape(str(category))}\n{te('money')} <b>Price:</b> <code>{price:.2f}</code> BDT\n{te('data')} <b>Current Stock:</b> <code>{total_stock_now}</code> Pcs\n\nSend broadcast to all users?",
        reply_markup=InlineKeyboardMarkup([[pbtn("Send Broadcast", icon="megaphone", style="success", callback_data="send_bc_confirm"), pbtn("Cancel", icon="close", style="danger", callback_data="cancel_bc")]]),
        parse_mode="HTML",
    )


async def send_welcome_screen(target_chat_id, user, context):
    safe_name = html_lib.escape(str(user.first_name or "User"))
    custom_welcome = get_setting("welcome_message").strip()
    welcome_msg = custom_welcome.replace("{name}", safe_name) if custom_welcome else f"{te('hi')} {te('shop')} <b>Welcome to Bangladeshi Shop Bot</b>, {safe_name}!\n{BODY_LINE}\nChoose an option from the menu below:"
    await context.bot.send_message(chat_id=target_chat_id, text=welcome_msg, reply_markup=get_main_keyboard(user.id), parse_mode="HTML")


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    context.user_data.clear()
    if is_user_banned(user.id):
        await update.message.reply_text(f"{te('scam')} <b>You have been banned from this bot!</b>", parse_mode="HTML")
        return
    ref_id = 0
    if context.args:
        try:
            pid = int(context.args[0])
            if pid != user.id:
                ref_id = pid
        except ValueError:
            pass
    if not is_admin(user.id):
        is_joined, missing_channels = await check_force_join(user.id, context)
        if not is_joined:
            await update.message.reply_text(f"{te('warn')} <b>Please join the channels below to use this bot:</b>", reply_markup=build_force_join_markup(missing_channels), parse_mode="HTML")
            return
    get_or_create_user(user.id, user.first_name, ref_id, getattr(user, "username", "") or "")
    await send_welcome_screen(update.effective_chat.id, user, context)


async def execute_simple_broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, user = update.message, update.effective_user
    if not msg or not user or not is_admin(user.id):
        return
    context.user_data.clear()
    conn = get_db()
    all_users = conn.execute("SELECT user_id FROM users WHERE is_banned = 0").fetchall()
    conn.close()
    status_msg = await msg.reply_text(f"{te('loading')} <b>Broadcasting to {len(all_users)} users...</b>", parse_mode="HTML")
    ok, fail = 0, 0
    for u in all_users:
        try:
            if msg.photo:
                await context.bot.send_photo(chat_id=u["user_id"], photo=msg.photo[-1].file_id, caption=html_lib.escape(msg.caption) if msg.caption else None, parse_mode="HTML" if msg.caption else None)
            elif msg.video:
                await context.bot.send_video(chat_id=u["user_id"], video=msg.video.file_id, caption=html_lib.escape(msg.caption) if msg.caption else None, parse_mode="HTML" if msg.caption else None)
            elif msg.document:
                await context.bot.send_document(chat_id=u["user_id"], document=msg.document.file_id, caption=html_lib.escape(msg.caption) if msg.caption else None, parse_mode="HTML" if msg.caption else None)
            elif msg.animation:
                await context.bot.send_animation(chat_id=u["user_id"], animation=msg.animation.file_id, caption=html_lib.escape(msg.caption) if msg.caption else None, parse_mode="HTML" if msg.caption else None)
            elif msg.audio:
                await context.bot.send_audio(chat_id=u["user_id"], audio=msg.audio.file_id, caption=html_lib.escape(msg.caption) if msg.caption else None, parse_mode="HTML" if msg.caption else None)
            elif msg.voice:
                await context.bot.send_voice(chat_id=u["user_id"], voice=msg.voice.file_id, caption=html_lib.escape(msg.caption) if msg.caption else None, parse_mode="HTML" if msg.caption else None)
            elif msg.text:
                await context.bot.send_message(chat_id=u["user_id"], text=html_lib.escape(msg.text), parse_mode="HTML", disable_web_page_preview=True)
            else:
                await context.bot.copy_message(chat_id=u["user_id"], from_chat_id=msg.chat_id, message_id=msg.message_id)
            ok += 1
        except Exception:
            fail += 1
        await asyncio.sleep(0.05)
    await status_msg.edit_text(f"{te('done')} <b>Broadcast Complete!</b>\n{BODY_LINE}\n{te('green_dot')} Sent: <code>{ok}</code>\n{te('red_dot')} Failed: <code>{fail}</code>", reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data="back_admin_panel")]]), parse_mode="HTML")


async def handle_broadcast_other_media(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if user and is_admin(user.id) and context.user_data.get("state") == "awaiting_simple_broadcast":
        await execute_simple_broadcast(update, context)


async def handle_messages(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return
    text, user = update.message.text, update.effective_user
    menu_action = match_main_menu_action(text)
    if menu_action and (menu_action != "admin_panel" or is_admin(user.id)):
        await safe_delete_msg(context, user.id, context.user_data.get("last_msg_id"))
        context.user_data.clear()
    state = context.user_data.get('state')
    if is_user_banned(user.id):
        await update.message.reply_text(f"{te('scam')} <b>You have been banned from this bot!</b>", parse_mode="HTML")
        return
    if not is_admin(user.id):
        is_joined, missing_channels = await check_force_join(user.id, context)
        if not is_joined:
            await update.message.reply_text(f"{te('warn')} <b>Please join the channels below first:</b>", reply_markup=build_force_join_markup(missing_channels), parse_mode="HTML")
            return
    db_user = get_or_create_user(user.id, user.first_name, username=getattr(user, "username", "") or "")

    if is_admin(user.id) and state == "awaiting_simple_broadcast":
        await execute_simple_broadcast(update, context)
        return

    if is_admin(user.id) and state == "awaiting_meta_bonus_rule":
        raw_r = text.strip()
        m = re.fullmatch(r"(\d+)\s*/\s*(\d+)", raw_r)
        if not m:
            await update.message.reply_text(f"{te('close')} Invalid format! Send like:\n<code>Products amount / extra bonus amount</code>\nExample: <code>5 / 1</code>", parse_mode="HTML")
            return
        min_q, bonus_q = int(m.group(1)), int(m.group(2))
        if min_q <= 0 or bonus_q <= 0:
            await update.message.reply_text(f"{te('close')} Both numbers must be greater than 0!", parse_mode="HTML")
            return
        conn = get_db()
        conn.execute("INSERT INTO meta_bonus_rules (min_qty, bonus_qty) VALUES (?, ?) ON CONFLICT(min_qty) DO UPDATE SET bonus_qty = excluded.bonus_qty", (min_q, bonus_q))
        conn.commit()
        conn.close()
        context.user_data.clear()
        await update.message.reply_text(
            f"{te('done')} <b>Bonus Rule Saved!</b>\n{te('gift')} Buy <code>{min_q}+</code> → <code>+{bonus_q}</code> Free Extra",
            reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data="admin_meta_bonus")]]),
            parse_mode="HTML",
        )
        return

    if is_admin(user.id) and state == "awaiting_recover_custom_date":
        m = re.fullmatch(r"(\d{1,2})-(\d{1,2})-(\d{4})", text.strip().replace("/", "-"))
        if not m:
            await update.message.reply_text(f"{te('close')} Enter date in <code>MM-DD-YYYY</code> format.\nExample: <code>{datetime.now().strftime('%m-%d-%Y')}</code>", parse_mode="HTML")
            return
        try:
            dt = datetime(int(m.group(3)), int(m.group(1)), int(m.group(2)))
        except ValueError:
            await update.message.reply_text(f"{te('close')} Invalid calendar date! Enter <code>MM-DD-YYYY</code>:", parse_mode="HTML")
            return
        norm_date = dt.strftime("%m-%d-%Y")
        filter_spec = f"date:{norm_date}"
        conn = get_db()
        cat_cnt = conn.execute("SELECT COUNT(*) as c FROM deleted_categories WHERE deleted_date = ?", (norm_date,)).fetchone()["c"]
        prod_cnt = conn.execute("SELECT COUNT(DISTINCT category || '||' || title) as c FROM deleted_products WHERE deleted_date = ?", (norm_date,)).fetchone()["c"]
        conn.close()
        context.user_data.clear()
        if cat_cnt == 0 and prod_cnt == 0:
            await update.message.reply_text(f"{te('close')} No deleted products or categories found on <b>{norm_date}</b>!", reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data="admin_recover_menu")]]), parse_mode="HTML")
            return
        await update.message.reply_text(
            f"{te('restore')} <b>RECOVER DELETED ({norm_date})</b>\n{BODY_LINE}\n{te('folder')} Deleted Categories: <code>{cat_cnt}</code>\n{te('product')} Deleted Products: <code>{prod_cnt}</code>\n{BODY_LINE}\n<b>Select Options:</b>",
            reply_markup=InlineKeyboardMarkup([[pbtn(f"Category ({cat_cnt})", icon="folder", style="primary", callback_data=f"recopt_cat_{filter_spec}"), pbtn(f"Products ({prod_cnt})", icon="product", style="success", callback_data=f"recopt_prod_{filter_spec}")], [pbtn("Back", icon="back", style="danger", callback_data="admin_recover_menu")]]),
            parse_mode="HTML",
        )
        return

    if is_admin(user.id) and state == 'awaiting_manual_delivery':
        order_id, raw_delivery = context.user_data.get('mo_deliver_id'), text.strip()
        context.user_data.clear()
        if not order_id or not raw_delivery:
            return
        conn = get_db()
        try:
            conn.execute("BEGIN IMMEDIATE")
            mo = conn.execute("SELECT * FROM manual_orders WHERE id = ?", (order_id,)).fetchone()
            if not mo or mo["status"] != "pending":
                conn.rollback()
                await update.message.reply_text(f"{te('warn')} This order has already been processed or refunded.", parse_mode="HTML")
                return
            now_str, batch_id = datetime.now().strftime("%Y-%m-%d %H:%M"), f"MO{order_id}_{int(time.time())}"
            conn.execute("UPDATE manual_orders SET status = 'delivered', resolved_by = ?, resolved_at = ?, delivered_data = ? WHERE id = ?", (user.id, now_str, raw_delivery, order_id))
            conn.execute("INSERT INTO purchases (user_id, title, price, date, item_data, batch_id) VALUES (?, ?, ?, ?, ?, ?)", (mo["user_id"], mo["title"], mo["total_price"], now_str, raw_delivery, batch_id))
            conn.commit()
        finally:
            conn.close()
        await update.message.reply_text(f"{te('done')} Order <code>#MO-{order_id}</code> delivered successfully!", parse_mode="HTML")
        try:
            await context.bot.send_message(chat_id=mo["user_id"], text=f"{te('party')} <b>Manual Order Delivered!</b>\n{BODY_LINE}\n{te('product')} <b>Product:</b> {html_lib.escape(str(mo['title']))}\n{te('number')} <b>Quantity:</b> <code>{mo['qty']}</code> Pcs\n{te('money')} <b>Total Paid:</b> <code>{float(mo['total_price']):.2f}</code> BDT\n\n<b>Choose Method</b>\nSelect a format below to receive your product:", reply_markup=build_delivery_buttons(batch_id=batch_id), parse_mode="HTML")
        except Exception:
            pass
        return

    if state == 'awaiting_withdraw_account':
        account_info = text.strip()
        if len(account_info) < 4:
            await update.message.reply_text(f"{te('close')} Enter a valid account number or Pay ID!", parse_mode="HTML")
            return
        context.user_data['wd_account'], context.user_data['state'] = account_info, 'awaiting_withdraw_amount'
        min_wd, bal = float(get_setting('min_withdraw') or 50.0), float(db_user['balance'] or 0.0)
        await update.message.reply_text(f"{te('money')} Enter the amount (BDT) you want to <b>Withdraw</b>:\n{BODY_LINE}\n{te('pin')} Your Balance: <code>{bal:.2f}</code> BDT\n{te('warn')} Min Withdraw: <code>{min_wd:.2f}</code> BDT", reply_markup=InlineKeyboardMarkup([[pbtn("Cancel", icon="close", style="danger", callback_data="close_msg")]]), parse_mode="HTML")
        return

    if state == 'awaiting_withdraw_amount':
        try:
            wd_amount = float(text.strip())
        except ValueError:
            await update.message.reply_text(f"{te('close')} Please enter the amount in numbers!", parse_mode="HTML")
            return
        min_wd = float(get_setting('min_withdraw') or 50.0)
        if not math.isfinite(wd_amount) or wd_amount < min_wd:
            await update.message.reply_text(f"{te('close')} Minimum withdrawal is <code>{min_wd:.2f}</code> BDT!", parse_mode="HTML")
            return
        wd_method, wd_account = context.user_data.get('wd_method', 'bKash'), context.user_data.get('wd_account', '')
        context.user_data.clear()
        conn = get_db()
        try:
            conn.execute("BEGIN IMMEDIATE")
            cur_bal = float((conn.execute("SELECT balance FROM users WHERE user_id = ?", (user.id,)).fetchone() or {'balance': 0})['balance'] or 0.0)
            if cur_bal < wd_amount:
                conn.rollback()
                await update.message.reply_text(f"{te('close')} Insufficient balance! Your balance: <code>{cur_bal:.2f}</code> BDT", parse_mode="HTML")
                return
            conn.execute("UPDATE users SET balance = balance - ? WHERE user_id = ?", (wd_amount, user.id))
            wd_id = conn.execute("INSERT INTO withdrawals (user_id, amount, method, account_info, status) VALUES (?, ?, ?, ?, 'pending')", (user.id, wd_amount, wd_method, wd_account)).lastrowid
            conn.commit()
        finally:
            conn.close()
        m_emo = get_payment_method_emoji(wd_method)
        await update.message.reply_text(f"{te('wait')} <b>Withdraw Request Submitted!</b>\n{BODY_LINE}\n{m_emo} <b>Method:</b> {html_lib.escape(wd_method)}\n{te('phone')} <b>Account:</b> <code>{html_lib.escape(wd_account)}</code>\n{te('money')} <b>Amount:</b> <code>{wd_amount:.2f}</code> BDT", parse_mode="HTML")
        wd_kb = InlineKeyboardMarkup([[pbtn("Approve", icon="done", style="success", callback_data=f"appwd_{wd_id}"), pbtn("Cancel & Refund", icon="close", style="danger", callback_data=f"rejwd_{wd_id}")]])
        for admin_id in get_all_admin_ids():
            try:
                await context.bot.send_message(chat_id=admin_id, text=f"{te('withdraw')} <b>NEW WITHDRAW (#WD-{wd_id})</b>\n{BODY_LINE}\n{te('user')} {html_lib.escape(str(user.first_name or 'User'))} (<code>{user.id}</code>)\n{m_emo} {html_lib.escape(wd_method)}\n{te('phone')} <code>{html_lib.escape(wd_account)}</code>\n{te('money')} <code>{wd_amount:.2f}</code> BDT", reply_markup=wd_kb, parse_mode="HTML")
            except Exception:
                pass
        return

    if is_admin(user.id) and state in ['admin_add_balance', 'admin_cut_balance']:
        try:
            uid_s, amt_s = text.strip().split()
            target_uid, amount = int(uid_s), float(amt_s)
            if not math.isfinite(amount) or amount <= 0:
                raise ValueError
        except ValueError:
            await update.message.reply_text(f"{te('close')} Invalid format! Use: <code>User_ID Amount</code>", parse_mode="HTML")
            return
        conn = get_db()
        target_user = conn.execute("SELECT * FROM users WHERE user_id = ?", (target_uid,)).fetchone()
        if not target_user:
            conn.close()
            await update.message.reply_text(f"{te('close')} User ID not found in database!", parse_mode="HTML")
            return
        if state == 'admin_add_balance':
            conn.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (amount, target_uid))
            conn.commit()
            msg = f"{te('done')} Added <code>{amount:.2f}</code> BDT to user <code>{target_uid}</code>."
            try:
                await context.bot.send_message(chat_id=target_uid, text=f"{te('party')} Admin added <code>{amount:.2f}</code> BDT to your balance!", parse_mode="HTML")
            except Exception:
                pass
        else:
            if target_user['balance'] < amount:
                conn.close()
                await update.message.reply_text(f"{te('close')} User does not have enough balance!", parse_mode="HTML")
                return
            conn.execute("UPDATE users SET balance = balance - ? WHERE user_id = ?", (amount, target_uid))
            conn.commit()
            msg = f"{te('done')} Deducted <code>{amount:.2f}</code> BDT from user <code>{target_uid}</code>."
            try:
                await context.bot.send_message(chat_id=target_uid, text=f"{te('warn')} Admin deducted <code>{amount:.2f}</code> BDT from your balance!", parse_mode="HTML")
            except Exception:
                pass
        conn.close()
        context.user_data.pop('state', None)
        await update.message.reply_text(msg, reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data="admin_gx_control")]]), parse_mode="HTML")
        return

    if state == 'awaiting_deposit_amount':
        await safe_delete_msg(context, user.id, update.message.message_id)
        await safe_delete_msg(context, user.id, context.user_data.get('last_msg_id'))
        try:
            val_input, method_name = float(text.strip()), context.user_data.get('dep_method')
            conn = get_db()
            m_data = conn.execute("SELECT number_or_address, min_deposit, icon_key FROM payment_methods WHERE name = ?", (method_name,)).fetchone()
            conn.close()
            min_limit = m_data['min_deposit'] if m_data else 10.0
            num = m_data['number_or_address'] if m_data else "Not Set"
            m_emo = get_payment_method_emoji(method_name, m_data['icon_key'] if m_data else 'card')
            if not math.isfinite(val_input) or val_input < min_limit:
                unit = "USDT" if str(method_name).lower() == 'binance' else "BDT"
                m = await context.bot.send_message(chat_id=user.id, text=f"{te('close')} Minimum deposit for {html_lib.escape(method_name)} is <code>{min_limit}</code> {unit}!", parse_mode="HTML")
                context.user_data['last_msg_id'] = m.message_id
                return
            if str(method_name).lower() == 'binance':
                usdt_rate = get_usdt_rate()
                calc_bdt = val_input * usdt_rate
                context.user_data['dep_amount'], context.user_data['dep_usdt'], context.user_data['state'] = calc_bdt, val_input, 'awaiting_trxid'
                msg = f"{m_emo} <b>{html_lib.escape(method_name)} Pay Instructions (Tap to Copy):</b>\n{BODY_LINE}\n{te('phone')} <b>Pay ID:</b> <code>{html_lib.escape(str(num))}</code>\n{te('dollar')} <b>Amount:</b> <code>{val_input:g}</code> USDT\n{te('money')} <b>Balance Added:</b> <code>{calc_bdt:.2f}</code> BDT (1$ = {usdt_rate:.2f} BDT)\n\n{te('pin')} Send <code>{val_input:g}</code> USDT to the ID above, then send your <b>Transaction ID (TrxID)</b>:"
            else:
                context.user_data['dep_amount'], context.user_data['dep_usdt'], context.user_data['state'] = val_input, 0, 'awaiting_trxid'
                msg = f"{m_emo} <b>{html_lib.escape(method_name)} Send Money (Tap to Copy):</b>\n{BODY_LINE}\n{te('phone')} <b>Number / ID:</b> <code>{html_lib.escape(str(num))}</code>\n{te('money')} <b>Amount:</b> <code>{val_input:.2f}</code> BDT\n\n{te('pin')} After sending money, submit your <b>Transaction ID (TrxID)</b>:"
            m = await context.bot.send_message(chat_id=user.id, text=msg, parse_mode="HTML")
            context.user_data['last_msg_id'] = m.message_id
            return
        except ValueError:
            m = await context.bot.send_message(chat_id=user.id, text=f"{te('close')} Please enter the amount in numbers!", parse_mode="HTML")
            context.user_data['last_msg_id'] = m.message_id
            return

    if is_admin(user.id):
        if state == 'awaiting_welcome_msg':
            welcome_html = html_lib.escape(text.strip())
            set_setting('welcome_message', welcome_html)
            context.user_data.clear()
            await update.message.reply_text(f"{te('done')} New Welcome Message saved!\n\n<b>Preview:</b>\n{welcome_html.replace('{name}', html_lib.escape(user.first_name or 'User'))}", reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data="admin_welcome_menu")]]), parse_mode="HTML")
            return
        if state == 'awaiting_usdt_rate':
            try:
                rate_val = float(text.strip())
                if not math.isfinite(rate_val) or rate_val <= 0:
                    raise ValueError
                set_setting('usdt_rate', str(rate_val))
                context.user_data.clear()
                await update.message.reply_text(f"{te('done')} USDT Rate updated to <code>1$ = {rate_val:.2f} BDT</code>!", parse_mode="HTML")
            except ValueError:
                await update.message.reply_text(f"{te('close')} Please enter a valid numeric rate!", parse_mode="HTML")
            return
        if state == 'awaiting_min_withdraw':
            try:
                min_w = float(text.strip())
                if not math.isfinite(min_w) or min_w <= 0:
                    raise ValueError
                set_setting('min_withdraw', str(min_w))
                context.user_data.clear()
                await update.message.reply_text(f"{te('done')} Minimum Withdraw updated to <code>{min_w:.2f} BDT</code>!", parse_mode="HTML")
            except ValueError:
                await update.message.reply_text(f"{te('close')} Enter a valid number!", parse_mode="HTML")
            return
        if state == 'add_pay_step1_name':
            context.user_data['new_pay_name'], context.user_data['state'] = text.strip(), 'add_pay_step2_num'
            await update.message.reply_text(f"{te('phone')} Enter Account Number / Pay ID for <b>{html_lib.escape(text.strip())}</b>:", parse_mode="HTML")
            return
        elif state == 'add_pay_step2_num':
            context.user_data['new_pay_num'], context.user_data['state'] = text.strip(), 'add_pay_step3_min'
            p_name = context.user_data.get('new_pay_name', '')
            await update.message.reply_text(f"{te('money')} Enter Minimum Deposit Limit ({'USDT' if 'binance' in p_name.lower() else 'BDT'}):", parse_mode="HTML")
            return
        elif state == 'add_pay_step3_min':
            try:
                min_dep = float(text.strip())
                name, num = context.user_data.get('new_pay_name'), context.user_data.get('new_pay_num')
                icon_key = get_payment_method_icon_key(name)
                conn = get_db()
                conn.execute("INSERT OR REPLACE INTO payment_methods (name, number_or_address, min_deposit, icon_key) VALUES (?, ?, ?, ?)", (name, num, min_dep, icon_key))
                conn.commit()
                conn.close()
                context.user_data.clear()
                await update.message.reply_text(f"{te('done')} <b>Payment method saved!</b>\n{te(icon_key)} {html_lib.escape(name)} — <code>{html_lib.escape(num)}</code>", parse_mode="HTML")
                return
            except ValueError:
                await update.message.reply_text(f"{te('close')} Enter a valid number!", parse_mode="HTML")
                return

    if state in ('awaiting_custom_qty', 'awaiting_mo_custom_qty'):
        is_manual = (state == 'awaiting_mo_custom_qty')
        await safe_delete_msg(context, user.id, update.message.message_id)
        await safe_delete_msg(context, user.id, context.user_data.get('last_msg_id'))
        try:
            qty = int(text.strip())
            if qty <= 0:
                m = await context.bot.send_message(chat_id=user.id, text=f"{te('close')} Minimum quantity is 1!", parse_mode="HTML")
                context.user_data['last_msg_id'] = m.message_id
                return
            cat_prod_id = context.user_data.get('buy_cat_prod_id')
            conn = get_db()
            cat_prod = conn.execute("SELECT id, category, title, price FROM product_catalog WHERE id = ?", (cat_prod_id,)).fetchone()
            stock = conn.execute("SELECT COUNT(*) as stock FROM products WHERE title = ? AND category = ?", (cat_prod['title'], cat_prod['category'])).fetchone()['stock'] if cat_prod else 0
            conn.close()
            if not cat_prod:
                return
            if not is_manual and (stock == 0 or qty > stock):
                m = await context.bot.send_message(chat_id=user.id, text=f"{te('close')} <b>Requested quantity exceeds available stock!</b>\n{te('product')} Available Stock: <code>{stock}</code> Pcs", parse_mode="HTML")
                context.user_data['last_msg_id'] = m.message_id
                return
            context.user_data['buy_cat'], context.user_data['buy_qty'], context.user_data['state'] = cat_prod['category'], qty, None
            m = await context.bot.send_message(chat_id=user.id, text=build_order_summary_text(cat_prod['title'], qty, float(cat_prod['price']), float(db_user['balance'] or 0.0), category=cat_prod['category'], is_manual=is_manual), reply_markup=build_order_summary_keyboard(is_manual=is_manual), parse_mode="HTML")
            context.user_data['last_msg_id'] = m.message_id
            return
        except ValueError:
            m = await context.bot.send_message(chat_id=user.id, text=f"{te('close')} Please enter the quantity in numbers!", parse_mode="HTML")
            context.user_data['last_msg_id'] = m.message_id
            return

    if is_admin(user.id):
        if state == 'awaiting_search_user_id':
            try:
                target_id = int(text.strip())
                conn = get_db()
                u_info = conn.execute("SELECT * FROM users WHERE user_id = ?", (target_id,)).fetchone()
                total_buy = conn.execute("SELECT COUNT(*) as total_buy FROM purchases WHERE user_id = ?", (target_id,)).fetchone()['total_buy'] if u_info else 0
                conn.close()
                if not u_info:
                    await update.message.reply_text(f"{te('close')} User ID not found in database!", parse_mode="HTML")
                    return
                status_txt = f"{te('red_dot')} Banned" if u_info['is_banned'] == 1 else f"{te('green_dot')} Active"
                u_msg = f"{te('user')} <b>USER DETAILS</b>\n{BODY_LINE}\n{te('id')} <b>User ID:</b> <code>{u_info['user_id']}</code>\n{te('user')} <b>Name:</b> {html_lib.escape(str(u_info['first_name'] or 'User'))}\n{te('money')} <b>Balance:</b> <code>{u_info['balance']:.2f}</code> BDT\n{te('buy')} <b>Total Orders:</b> <code>{total_buy}</code> Pcs\n{te('calendar')} <b>Joined:</b> {u_info['joined_date']}\n{te('shield')} <b>Status:</b> {status_txt}"
                context.user_data.clear()
                await update.message.reply_text(u_msg, reply_markup=InlineKeyboardMarkup([[pbtn("Unban User" if u_info['is_banned'] == 1 else "Ban User", icon="done" if u_info['is_banned'] == 1 else "stop", style="success" if u_info['is_banned'] == 1 else "danger", callback_data=f"toggle_ban_{target_id}")], [pbtn("Back", icon="back", style="danger", callback_data="back_admin_panel")]]), parse_mode="HTML")
                return
            except ValueError:
                await update.message.reply_text(f"{te('close')} Telegram User ID must be numeric!", parse_mode="HTML")
                return
        elif state == 'add_prod_step1_name':
            clean_title = text.strip()
            if not clean_title:
                await update.message.reply_text(f"{te('close')} Enter a product name!", parse_mode="HTML")
                return
            context.user_data['add_title'] = clean_title
            conn = get_db()
            cats = conn.execute("SELECT rowid, name FROM categories ORDER BY rowid ASC").fetchall()
            conn.close()
            if not cats:
                await update.message.reply_text(f"{te('close')} Please create a category from Admin Panel first!", parse_mode="HTML")
                context.user_data.clear()
                return
            await update.message.reply_text(f"{te('folder')} Select a <b>Category</b> for this product:", reply_markup=InlineKeyboardMarkup([[pbtn(c['name'], style="primary", callback_data=f"seladdcatid_{c['rowid']}", emoji=get_category_emoji(c['name']))] for c in cats]), parse_mode="HTML")
            return
        elif state == 'add_prod_step3_price':
            try:
                price_val = float(text.strip())
                if not math.isfinite(price_val) or price_val <= 0:
                    raise ValueError
                context.user_data['add_price'], context.user_data['state'] = price_val, 'add_prod_step4_stock'
                await update.message.reply_text(f"{te('product')} Send <b>Stock Items</b> now, or upload a <code>.xlsx</code> / <code>.csv</code> / <code>.txt</code> / <code>.env</code> file:\n\n{te('pin')} <i>Send <code>0</code> to add with 0 stock (Manual Order Mode).</i>", parse_mode="HTML")
            except ValueError:
                await update.message.reply_text(f"{te('close')} Enter a valid numeric price!", parse_mode="HTML")
            return
        elif state == 'add_prod_step4_stock':
            raw_input = text.strip()
            is_zero = raw_input.lower() in {"0", "out", "empty", "none"}
            await finalize_stock_addition(update.message, context, user, [] if is_zero else parse_text_stock_items(raw_input), is_zero_stock=is_zero)
            return
        elif state == 'awaiting_new_category':
            cat_name = text.strip().upper()
            if not cat_name:
                return
            conn = get_db()
            conn.execute("INSERT OR IGNORE INTO categories (name) VALUES (?)", (cat_name,))
            conn.commit()
            conn.close()
            context.user_data.clear()
            await update.message.reply_text(f"{te('done')} Category {get_category_emoji(cat_name)} <b>{html_lib.escape(cat_name)}</b> added!", parse_mode="HTML")
            return
        elif state == 'awaiting_new_admin_id':
            try:
                new_id = int(text.strip())
                conn = get_db()
                conn.execute("INSERT OR IGNORE INTO admins (user_id) VALUES (?)", (new_id,))
                conn.commit()
                conn.close()
                context.user_data.clear()
                await update.message.reply_text(f"{te('done')} User <code>{new_id}</code> added as admin!", parse_mode="HTML")
            except ValueError:
                await update.message.reply_text(f"{te('close')} Admin ID must be numeric!", parse_mode="HTML")
            return
        elif state == 'awaiting_add_channel':
            ch_username, join_url, btn_label, parse_error = parse_force_join_channel_input(text)
            if parse_error:
                await update.message.reply_text(f"{te('close')} {parse_error}", parse_mode="HTML")
                return
            conn = get_db()
            conn.execute("INSERT INTO channels (username, join_url, button_label) VALUES (?, ?, ?) ON CONFLICT(username) DO UPDATE SET join_url = excluded.join_url, button_label = excluded.button_label", (ch_username, join_url or "", btn_label or ""))
            conn.commit()
            conn.close()
            with _force_join_cache_lock:
                _force_join_cache.clear()
            context.user_data.clear()
            await update.message.reply_text(f"{te('done')} Channel added: {te('force_join')} <b>{html_lib.escape(btn_label or 'Join Channel')}</b>", parse_mode="HTML")
            return
        elif state == 'awaiting_support_link':
            set_setting('support_link', text.strip())
            context.user_data.clear()
            s_lbl, s_url = get_support_button_info()
            await update.message.reply_text(f"{te('done')} Support updated!\n{te('chat')} Button Label: <b>{html_lib.escape(s_lbl)}</b>\n{te('link')} Link: <code>{html_lib.escape(s_url)}</code>", reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data="admin_gx_control")]]), parse_mode="HTML")
            return
        elif state == 'awaiting_ref_bonus':
            try:
                bonus_val = float(text.strip())
                set_setting('referral_commission', str(bonus_val))
                context.user_data.clear()
                await update.message.reply_text(f"{te('done')} Referral commission set to <code>{bonus_val}%</code>!", parse_mode="HTML")
            except ValueError:
                await update.message.reply_text(f"{te('close')} Enter percentage in numbers!", parse_mode="HTML")
            return

    if state == 'awaiting_trxid':
        await safe_delete_msg(context, user.id, update.message.message_id)
        await safe_delete_msg(context, user.id, context.user_data.get('last_msg_id'))
        trx_id = text.strip()
        conn = get_db()
        if conn.execute("SELECT id FROM deposits WHERE lower(trim(trx_id)) = lower(trim(?)) LIMIT 1", (trx_id,)).fetchone():
            conn.close()
            m = await context.bot.send_message(chat_id=user.id, text=f"{te('close')} <b>This Transaction ID has already been used!</b>\nSend a new TrxID:", parse_mode="HTML")
            context.user_data['last_msg_id'] = m.message_id
            return
        if conn.execute("SELECT id FROM deposits WHERE user_id = ? AND status = 'pending' LIMIT 1", (user.id,)).fetchone():
            conn.close()
            context.user_data.clear()
            await context.bot.send_message(chat_id=user.id, text=f"{te('wait')} You already have a pending deposit request.", parse_mode="HTML")
            return
        conn.close()
        context.user_data['dep_trx_id'], context.user_data['state'] = trx_id, 'awaiting_deposit_screenshot'
        m = await context.bot.send_message(chat_id=user.id, text=f"{te('data')} Now send a clear payment screenshot:", parse_mode="HTML")
        context.user_data['last_msg_id'] = m.message_id
        return

    if menu_action == "buy":
        await render_categories_menu(update)
    elif menu_action == "profile":
        await update.message.reply_text(build_profile_text(user.id, db_user), reply_markup=build_profile_keyboard(), parse_mode="HTML")
    elif menu_action == "withdraw":
        wd_text, wd_kb = build_withdraw_methods_ui(float(db_user['balance'] or 0.0), float(get_setting('min_withdraw') or 50.0))
        await update.message.reply_text(wd_text, reply_markup=wd_kb, parse_mode="HTML")
    elif menu_action == "deposit":
        pending = get_pending_deposit(user.id)
        if pending:
            await update.message.reply_text(f"{te('wait')} <b>You already have a pending deposit request.</b>\n{BODY_LINE}\n{te('money')} Amount: <code>{pending['amount']:.2f}</code> BDT\n{get_payment_method_emoji(pending['method'])} Method: <b>{html_lib.escape(str(pending['method']))}</b>\n{te('transaction')} TrxID: <code>{html_lib.escape(str(pending['trx_id']))}</code>", parse_mode="HTML")
            return
        conn = get_db()
        methods = conn.execute("SELECT name, min_deposit, icon_key FROM payment_methods").fetchall()
        conn.close()
        if not methods:
            await update.message.reply_text(f"{te('close')} No payment methods available right now!", parse_mode="HTML")
            return
        dep_text, dep_kb = build_deposit_methods_ui(methods)
        await update.message.reply_text(dep_text, reply_markup=dep_kb, parse_mode="HTML")
    elif menu_action == "support":
        supp_label, supp_url = get_support_button_info()
        await update.message.reply_text(
            f"{te('chat')} <b>Support Center</b>\n{BODY_LINE}\nNeed help with an order or deposit?\nTap the button below to contact support:",
            reply_markup=InlineKeyboardMarkup([[pbtn(supp_label, icon="chat", style="success", url=supp_url)], [pbtn("Close", icon="close", style="danger", callback_data="close_msg")]]),
            parse_mode="HTML",
        )
    elif menu_action == "admin_panel" and is_admin(user.id):
        await send_admin_panel(update)


async def handle_document_uploads(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.document:
        return
    user = update.effective_user
    if not user or not is_admin(user.id):
        return
    document, filename = update.message.document, update.message.document.file_name or ""
    if context.user_data.get("state") == "awaiting_simple_broadcast":
        await execute_simple_broadcast(update, context)
        return
    if context.user_data.get("state") == "add_prod_step4_stock":
        if not filename.lower().endswith((".xlsx", ".csv", ".txt", ".env")):
            await update.message.reply_text(f"{te('close')} Only <code>.xlsx</code>, <code>.csv</code>, <code>.txt</code>, or <code>.env</code> files are supported.", parse_mode="HTML")
            return
        if document.file_size and document.file_size > MAX_BACKUP_FILE_BYTES:
            await update.message.reply_text(f"{te('close')} File too large! Maximum size is 19 MiB.", parse_mode="HTML")
            return
        try:
            raw_bytes = bytes(await (await context.bot.get_file(document.file_id)).download_as_bytearray())
            if len(raw_bytes) > MAX_BACKUP_FILE_BYTES:
                raise ValueError("File exceeds 19 MiB limit.")
            items = await asyncio.to_thread(parse_spreadsheet_upload, filename, raw_bytes)
            if not items:
                await update.message.reply_text(f"{te('close')} No valid items found inside file!", parse_mode="HTML")
                return
            await finalize_stock_addition(update.message, context, user, items, is_zero_stock=False)
        except Exception as err:
            await update.message.reply_text(f"{te('close')} Could not read file: <code>{html_lib.escape(str(err)[:250])}</code>", parse_mode="HTML")
        return
    session_started = context.user_data.get(BACKUP_RESTORE_UPLOAD_KEY)
    if session_started is None:
        return
    if time.monotonic() - session_started > BACKUP_RESTORE_SESSION_SECONDS:
        context.user_data.clear()
        await update.message.reply_text(f"{te('warn')} Restore session expired. Please try again.", parse_mode="HTML")
        return
    if not filename.lower().endswith(".json"):
        await update.message.reply_text(f"{te('close')} Only <code>.json</code> backup files are accepted.", parse_mode="HTML")
        return
    if document.file_size and document.file_size > MAX_BACKUP_FILE_BYTES:
        await update.message.reply_text(f"{te('close')} File too large (max 19 MiB).", parse_mode="HTML")
        return
    try:
        content = bytes(await (await context.bot.get_file(document.file_id)).download_as_bytearray())
        if len(content) > MAX_BACKUP_FILE_BYTES:
            raise ValueError("File exceeds 19 MiB limit.")
        tables, counts = await asyncio.to_thread(parse_backup_upload, content)
    except Exception as error:
        await update.message.reply_text(f"{te('close')} Backup verification failed: <code>{html_lib.escape(str(error)[:250])}</code>", parse_mode="HTML")
        return
    context.user_data.pop(BACKUP_RESTORE_UPLOAD_KEY, None)
    context.user_data[BACKUP_RESTORE_PENDING_KEY] = {"tables": tables, "counts": counts, "created_at": time.monotonic()}
    await update.message.reply_text(
        f"{te('done')} <b>Backup Verified.</b>\nTap Confirm Restore to merge data:\n\n" + "\n".join(f"• {t}: <code>{c}</code>" for t, c in counts.items()),
        reply_markup=InlineKeyboardMarkup([[pbtn("Confirm Restore", icon="restore", style="danger", callback_data="admin_restore_file_confirm")], [pbtn("Cancel", icon="close", style="primary", callback_data="admin_restore_file_cancel")]]),
        parse_mode="HTML",
    )


async def handle_deposit_screenshot(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.photo:
        return
    if context.user_data.get("state") == "awaiting_simple_broadcast" and is_admin(update.effective_user.id):
        await execute_simple_broadcast(update, context)
        return
    if context.user_data.get("state") != "awaiting_deposit_screenshot":
        return
    user = update.effective_user
    if is_user_banned(user.id):
        return
    method, amount, dep_usdt, trx_id = context.user_data.get("dep_method", "Payment"), float(context.user_data.get("dep_amount", 0) or 0), float(context.user_data.get("dep_usdt", 0) or 0), str(context.user_data.get("dep_trx_id", "")).strip()
    screenshot_file_id = update.message.photo[-1].file_id
    conn = get_db()
    cursor = conn.cursor()
    try:
        cursor.execute("BEGIN IMMEDIATE")
        if cursor.execute("SELECT id FROM deposits WHERE user_id = ? AND status = 'pending' LIMIT 1", (user.id,)).fetchone():
            conn.rollback()
            context.user_data.clear()
            await update.message.reply_text(f"{te('wait')} You already have a pending deposit request.", parse_mode="HTML")
            return
        if cursor.execute("SELECT id FROM deposits WHERE lower(trim(trx_id)) = lower(trim(?)) AND status IN ('pending', 'approved')", (trx_id,)).fetchone():
            conn.rollback()
            context.user_data.clear()
            await update.message.reply_text(f"{te('close')} This Transaction ID has already been used.", parse_mode="HTML")
            return
        cursor.execute("INSERT INTO deposits (user_id, amount, method, trx_id, screenshot_file_id, status) VALUES (?, ?, ?, ?, ?, 'pending')", (user.id, amount, method, trx_id, screenshot_file_id))
        deposit_id = cursor.lastrowid
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        context.user_data.clear()
        await update.message.reply_text(f"{te('close')} This Transaction ID has already been used.", parse_mode="HTML")
        return
    finally:
        conn.close()
    context.user_data.clear()
    await update.message.reply_text(f"{te('wait')} <b>Your payment request has been submitted!</b>\nBalance will be added once approved.", parse_mode="HTML")
    m_emo = get_payment_method_emoji(method)
    kb = InlineKeyboardMarkup([[pbtn(f"Approve {amount:.2f} BDT", icon="done", style="success", callback_data=f"appdep_{deposit_id}")], [pbtn("Reject", icon="close", style="danger", callback_data=f"rejdep_{deposit_id}")]])
    usdt_info = f"\n{te('dollar')} USDT: <code>{dep_usdt:g}</code> USDT" if dep_usdt > 0 else ""
    cap = f"{m_emo} <b>New Deposit Request!</b>\n{BODY_LINE}\n{te('user')} {html_lib.escape(str(user.first_name or 'User'))} (<code>{user.id}</code>)\n{m_emo} Method: <b>{html_lib.escape(method)}</b>{usdt_info}\n{te('money')} Balance: <code>{amount:.2f}</code> BDT\n{te('transaction')} TrxID: <code>{html_lib.escape(trx_id)}</code>"
    for admin_id in get_all_admin_ids():
        try:
            await context.bot.send_photo(chat_id=admin_id, photo=screenshot_file_id, caption=cap, reply_markup=kb, parse_mode="HTML")
        except Exception:
            pass


async def button_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await _handle_button_callback(update, context, query)
    finally:
        try:
            await query.answer()
        except Exception:
            pass


async def _handle_button_callback(update: Update, context: ContextTypes.DEFAULT_TYPE, query):
    data, user = query.data or "", update.effective_user
    if not is_admin(user.id) and data not in {"check_join", "close_msg"}:
        if is_user_banned(user.id):
            await query.edit_message_text(f"{te('scam')} <b>You have been banned from this bot!</b>", parse_mode="HTML")
            return
        is_joined, missing_channels = await check_force_join(user.id, context)
        if not is_joined:
            await query.edit_message_text(f"{te('warn')} <b>Please join the channels below to use this bot:</b>", reply_markup=build_force_join_markup(missing_channels), parse_mode="HTML")
            return

    cont_flows = {"qty_cancel", "qty_confirm", "mo_confirm", "delitem_confirm", "admin_restore_file_confirm", "send_bc_confirm", "cancel_bc", "bc_cancel"}
    if data not in cont_flows and not data.startswith(("seladdcatid_", "deliver_mo_", "refund_mo_", "pqty_", "pbuy_", "pquick_", "rec", "confirm_del_", "del_metabonus_")):
        context.user_data.clear()

    if data == "noop":
        return
    if data == "close_msg":
        await safe_delete_msg(context, query.message.chat_id, query.message.message_id)
        return

    if is_admin(user.id) and data == "admin_meta_bonus":
        rules = get_meta_bonus_rules_list()
        kb = [[pbtn(f"Delete: Buy {r['min_qty']}+ → +{r['bonus_qty']} Free", icon="delete", style="danger", callback_data=f"del_metabonus_{r['id']}")] for r in rules]
        kb.append([pbtn("Add Bonus Rule", icon="add", style="success", callback_data="add_meta_bonus_prompt")])
        kb.append([pbtn("Back", icon="back", style="danger", callback_data="back_admin_panel")])
        desc = "\n".join(f"{te('gift')} Buy <code>{r['min_qty']}+</code> → <b>+{r['bonus_qty']} Free Extra</b>" for r in rules) if rules else "<i>No bonus rules set yet.</i>"
        await query.edit_message_text(f"{te('gift')} <b>META EXTRA BONUS RULES</b>\n{BODY_LINE}\n{desc}\n{BODY_LINE}", reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")
        return

    if is_admin(user.id) and data == "add_meta_bonus_prompt":
        context.user_data["state"] = "awaiting_meta_bonus_rule"
        await query.edit_message_text(
            f"{te('gift')} <b>Add Meta Bonus Rule</b>\n{BODY_LINE}\nSend in format:\n<code>Products amount / extra bonus amount</code>\n\nExample: <code>5 / 1</code>",
            reply_markup=InlineKeyboardMarkup([[pbtn("Cancel", icon="close", style="danger", callback_data="admin_meta_bonus")]]),
            parse_mode="HTML",
        )
        return

    if is_admin(user.id) and data.startswith("del_metabonus_"):
        rid = int(data.split("_")[2])
        conn = get_db()
        conn.execute("DELETE FROM meta_bonus_rules WHERE id = ?", (rid,))
        conn.commit()
        conn.close()
        rules = get_meta_bonus_rules_list()
        kb = [[pbtn(f"Delete: Buy {r['min_qty']}+ → +{r['bonus_qty']} Free", icon="delete", style="danger", callback_data=f"del_metabonus_{r['id']}")] for r in rules] + [[pbtn("Add Bonus Rule", icon="add", style="success", callback_data="add_meta_bonus_prompt")], [pbtn("Back", icon="back", style="danger", callback_data="back_admin_panel")]]
        desc = "\n".join(f"{te('gift')} Buy <code>{r['min_qty']}+</code> → <b>+{r['bonus_qty']} Free Extra</b>" for r in rules) if rules else "<i>No bonus rules set yet.</i>"
        await query.edit_message_text(f"{te('done')} Rule deleted!\n\n{te('gift')} <b>META EXTRA BONUS RULES</b>\n{BODY_LINE}\n{desc}", reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")
        return

    if data.startswith(("dlbatch_", "dlpurch_")):
        parts = data.split("_", 2)
        if len(parts) != 3:
            return
        kind, fmt, ident = parts
        conn = get_db()
        records = conn.execute("SELECT title, item_data FROM purchases WHERE batch_id = ? AND user_id = ? ORDER BY id ASC", (ident, user.id)).fetchall() if kind == "dlbatch" else conn.execute("SELECT title, item_data FROM purchases WHERE id = ? AND user_id = ?", (int(ident), user.id)).fetchall()
        conn.close()
        valid_recs = [r for r in records if str(r["item_data"] or "").strip()]
        if not valid_recs:
            await query.answer("No downloadable data found!", show_alert=True)
            return
        file_bytes, fname = await asyncio.to_thread(generate_export_file, valid_recs, fmt, valid_recs[0]["title"] or "products")
        await context.bot.send_document(chat_id=user.id, document=io.BytesIO(file_bytes), filename=fname)
        return

    if data.startswith("openbatch_"):
        batch_id = data.replace("openbatch_", "", 1)
        conn = get_db()
        records = conn.execute("SELECT id, title, item_data FROM purchases WHERE batch_id = ? AND user_id = ? ORDER BY id ASC", (batch_id, user.id)).fetchall()
        conn.close()
        if not records:
            await query.answer("Order data not found!", show_alert=True)
            return
        chunks = build_open_here_chunks(records)
        await query.edit_message_text(chunks[0], reply_markup=InlineKeyboardMarkup([[pbtn("Close", icon="close", style="danger", callback_data="close_msg")]]), parse_mode="HTML")
        for extra in chunks[1:]:
            for attempt in range(3):
                try:
                    await context.bot.send_message(chat_id=user.id, text=extra, parse_mode="HTML")
                    break
                except Exception as err:
                    wait_s = getattr(err, "retry_after", None)
                    if wait_s:
                        await asyncio.sleep(float(wait_s) + 0.5)
                    elif attempt < 2:
                        await asyncio.sleep(0.5)
            await asyncio.sleep(0.08)
        return

    if data.startswith("openpurch_"):
        purch_id = int(data.split("_")[1])
        conn = get_db()
        row = conn.execute("SELECT id, title, item_data FROM purchases WHERE id = ? AND user_id = ?", (purch_id, user.id)).fetchone()
        conn.close()
        if not row or not row["item_data"]:
            await query.answer("No saved data found for this order.", show_alert=True)
            return
        await query.edit_message_text(build_open_here_chunks([row])[0], reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="primary", callback_data="purchases")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data == "admin_download_users":
        txt_bytes, csv_bytes, total_u = await asyncio.to_thread(build_users_data_exports)
        stamp = datetime.now().strftime("%Y%m%d_%H%M")
        await context.bot.send_document(chat_id=user.id, document=io.BytesIO(txt_bytes), filename=f"users_data_{stamp}.txt", caption=f"{te('group')} <b>All Users Data (TXT)</b> — Total: <code>{total_u}</code>", parse_mode="HTML")
        await context.bot.send_document(chat_id=user.id, document=io.BytesIO(csv_bytes), filename=f"users_data_{stamp}.csv", caption=f"{te('data')} <b>All Users Data (CSV / Excel)</b> — Total: <code>{total_u}</code>", parse_mode="HTML")
        await query.edit_message_text(f"{te('done')} <b>Exported <code>{total_u}</code> users (.txt &amp; .csv) to your inbox.</b>", reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data="back_admin_panel")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data == "admin_recover_menu":
        kb = InlineKeyboardMarkup([[pbtn("Today", icon="calendar", style="success", callback_data="recf_today"), pbtn("Last 7 Days", icon="calendar", style="primary", callback_data="recf_7d")], [pbtn("Last 30 Days", icon="calendar", style="primary", callback_data="recf_30d"), pbtn("Last 365 Days", icon="calendar", style="primary", callback_data="recf_365d")], [pbtn("Custom Date (MM-DD-YYYY)", icon="search", style="primary", callback_data="recf_custom")], [pbtn("Back", icon="back", style="danger", callback_data="back_admin_panel")]])
        await query.edit_message_text(f"{te('restore')} <b>RECOVER DELETED DATA</b>\n{BODY_LINE}\nSelect a time range to recover deleted categories or products:", reply_markup=kb, parse_mode="HTML")
        return

    if is_admin(user.id) and data == "recf_custom":
        context.user_data["state"] = "awaiting_recover_custom_date"
        await query.edit_message_text(f"{te('calendar')} <b>CUSTOM DATE (MM-DD-YYYY)</b>\n{BODY_LINE}\nEnter the date in full format:\n<code>MM-DD-YYYY</code> (e.g. <code>{datetime.now().strftime('%m-%d-%Y')}</code>)", reply_markup=InlineKeyboardMarkup([[pbtn("Cancel", icon="close", style="danger", callback_data="admin_recover_menu")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data.startswith("recf_"):
        filter_spec = data.replace("recf_", "", 1)
        where_sql, params, label = parse_recover_date_filter(filter_spec)
        conn = get_db()
        cat_cnt = conn.execute(f"SELECT COUNT(*) as c FROM deleted_categories WHERE {where_sql}", params).fetchone()["c"]
        prod_cnt = conn.execute(f"SELECT COUNT(DISTINCT category || '||' || title) as c FROM deleted_products WHERE {where_sql}", params).fetchone()["c"]
        conn.close()
        await query.edit_message_text(f"{te('restore')} <b>RECOVER ({html_lib.escape(label)})</b>\n{BODY_LINE}\n{te('folder')} Deleted Categories: <code>{cat_cnt}</code>\n{te('product')} Deleted Products: <code>{prod_cnt}</code>\n{BODY_LINE}\n<b>Select Options:</b>", reply_markup=InlineKeyboardMarkup([[pbtn(f"Category ({cat_cnt})", icon="folder", style="primary", callback_data=f"recopt_cat_{filter_spec}"), pbtn(f"Products ({prod_cnt})", icon="product", style="success", callback_data=f"recopt_prod_{filter_spec}")], [pbtn("Back", icon="back", style="danger", callback_data="admin_recover_menu")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data.startswith("recopt_cat_"):
        filter_spec = data.replace("recopt_cat_", "", 1)
        where_sql, params, label = parse_recover_date_filter(filter_spec)
        conn = get_db()
        rows = conn.execute(f"SELECT id, name FROM deleted_categories WHERE {where_sql} ORDER BY id DESC LIMIT 30", params).fetchall()
        conn.close()
        if not rows:
            await query.edit_message_text(f"{te('close')} No deleted categories found for <b>{html_lib.escape(label)}</b>!", reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data=f"recf_{filter_spec}")]]), parse_mode="HTML")
            return
        kb = [[pbtn(r["name"], style="primary", callback_data=f"recone_cat_{r['id']}_{filter_spec}", emoji=get_category_emoji(r["name"]))] for r in rows] + [[pbtn("Restore All Categories", icon="restore", style="success", callback_data=f"recall_cat_{filter_spec}")], [pbtn("Back", icon="back", style="danger", callback_data=f"recf_{filter_spec}")]]
        await query.edit_message_text(f"{te('folder')} <b>Deleted Categories ({html_lib.escape(label)})</b>\nTap any item to restore it:", reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")
        return

    if is_admin(user.id) and data.startswith("recopt_prod_"):
        filter_spec = data.replace("recopt_prod_", "", 1)
        where_sql, params, label = parse_recover_date_filter(filter_spec)
        conn = get_db()
        rows = conn.execute(f"SELECT MIN(id) as sid, category, title, SUM(CASE WHEN item_data != '' THEN 1 ELSE 0 END) as stock_cnt FROM deleted_products WHERE {where_sql} GROUP BY category, title ORDER BY MAX(id) DESC LIMIT 30", params).fetchall()
        conn.close()
        if not rows:
            await query.edit_message_text(f"{te('close')} No deleted products found for <b>{html_lib.escape(label)}</b>!", reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data=f"recf_{filter_spec}")]]), parse_mode="HTML")
            return
        kb = [[pbtn(f"{r['title']} [{r['category']}] ({r['stock_cnt']} Pcs)", style="primary", callback_data=f"recone_prod_{r['sid']}_{filter_spec}", emoji=get_product_emoji(r["title"]))] for r in rows] + [[pbtn("Restore All Products", icon="restore", style="success", callback_data=f"recall_prod_{filter_spec}")], [pbtn("Back", icon="back", style="danger", callback_data=f"recf_{filter_spec}")]]
        await query.edit_message_text(f"{te('product')} <b>Deleted Products ({html_lib.escape(label)})</b>\nTap any item to restore it:", reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")
        return

    if is_admin(user.id) and data.startswith("recone_cat_"):
        _, _, cid_s, filter_spec = data.split("_", 3)
        cnt = await asyncio.to_thread(restore_deleted_categories_by_filter, filter_spec, int(cid_s))
        await query.answer(f"Restored {cnt} category!", show_alert=True)
        where_sql, params, _ = parse_recover_date_filter(filter_spec)
        conn = get_db()
        rows = conn.execute(f"SELECT id, name FROM deleted_categories WHERE {where_sql} ORDER BY id DESC LIMIT 30", params).fetchall()
        conn.close()
        if not rows:
            await query.edit_message_text(f"{te('done')} Category restore completed!", reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data=f"recf_{filter_spec}")]]), parse_mode="HTML")
            return
        kb = [[pbtn(r["name"], style="primary", callback_data=f"recone_cat_{r['id']}_{filter_spec}", emoji=get_category_emoji(r["name"]))] for r in rows] + [[pbtn("Restore All Categories", icon="restore", style="success", callback_data=f"recall_cat_{filter_spec}")], [pbtn("Back", icon="back", style="danger", callback_data=f"recf_{filter_spec}")]]
        await query.edit_message_text(f"{te('done')} Restored! Remaining Deleted Categories:", reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")
        return

    if is_admin(user.id) and data.startswith("recall_cat_"):
        filter_spec = data.replace("recall_cat_", "", 1)
        cnt = await asyncio.to_thread(restore_deleted_categories_by_filter, filter_spec, None)
        await query.edit_message_text(f"{te('done')} Restored <code>{cnt}</code> deleted categories!", reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data=f"recf_{filter_spec}")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data.startswith("recone_prod_"):
        _, _, sid_s, filter_spec = data.split("_", 3)
        rp, ri, ss, sd = await asyncio.to_thread(restore_deleted_products_by_filter, filter_spec, int(sid_s))
        await query.answer(f"Recovered {rp} product ({ri} stock). Skipped sold: {ss}, dup: {sd}", show_alert=True)
        where_sql, params, _ = parse_recover_date_filter(filter_spec)
        conn = get_db()
        rows = conn.execute(f"SELECT MIN(id) as sid, category, title, SUM(CASE WHEN item_data != '' THEN 1 ELSE 0 END) as stock_cnt FROM deleted_products WHERE {where_sql} GROUP BY category, title ORDER BY MAX(id) DESC LIMIT 30", params).fetchall()
        conn.close()
        if not rows:
            await query.edit_message_text(f"{te('done')} <b>Product Restore Complete!</b>\nRestored Stock: <code>{ri}</code> | Sold Skipped: <code>{ss}</code> | Dup Skipped: <code>{sd}</code>", reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data=f"recf_{filter_spec}")]]), parse_mode="HTML")
            return
        kb = [[pbtn(f"{r['title']} [{r['category']}] ({r['stock_cnt']} Pcs)", style="primary", callback_data=f"recone_prod_{r['sid']}_{filter_spec}", emoji=get_product_emoji(r["title"]))] for r in rows] + [[pbtn("Restore All Products", icon="restore", style="success", callback_data=f"recall_prod_{filter_spec}")], [pbtn("Back", icon="back", style="danger", callback_data=f"recf_{filter_spec}")]]
        await query.edit_message_text(f"{te('done')} <b>Product Restored</b> (Stock: <code>{ri}</code>, Sold Blocked: <code>{ss}</code>)!\nRemaining Products:", reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")
        return

    if is_admin(user.id) and data.startswith("recall_prod_"):
        filter_spec = data.replace("recall_prod_", "", 1)
        rp, ri, ss, sd = await asyncio.to_thread(restore_deleted_products_by_filter, filter_spec, None)
        await query.edit_message_text(f"{te('done')} <b>All Deleted Products Restored!</b>\n{BODY_LINE}\n{te('product')} Products Restored: <code>{rp}</code>\n{te('data')} Stock Restored: <code>{ri}</code>\n{te('scam')} Sold Blocked: <code>{ss}</code>\n{te('warn')} Duplicate Skipped: <code>{sd}</code>", reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data=f"recf_{filter_spec}")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data == "cancel_bc":
        context.user_data.pop('pending_broadcast', None)
        await query.edit_message_text(f"{te('close')} Broadcast cancelled.", parse_mode="HTML")
        return

    if is_admin(user.id) and data == "send_bc_confirm":
        draft = context.user_data.pop('pending_broadcast', None)
        if not draft:
            await query.edit_message_text(f"{te('warn')} Broadcast data not found.", parse_mode="HTML")
            return
        conn = get_db()
        all_users = conn.execute("SELECT user_id FROM users WHERE is_banned = 0").fetchall()
        conn.close()
        cat_rowid = draft.get("cat_rowid", 0)
        buy_kb = InlineKeyboardMarkup([[pbtn("Buy Now", icon="buy", style="success", callback_data=f"buycatid_{cat_rowid}" if cat_rowid else "back_to_cats")]])
        await query.edit_message_text(f"{te('loading')} <b>Sending broadcast...</b>", parse_mode="HTML")
        sent = 0
        for u in all_users:
            try:
                await context.bot.send_message(chat_id=u['user_id'], text=draft["text"], reply_markup=buy_kb, parse_mode="HTML")
                sent += 1
            except Exception:
                pass
            await asyncio.sleep(0.03)
        await query.edit_message_text(f"{te('done')} <b>Broadcast complete!</b> Sent to <code>{sent}</code> users.", reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data="back_admin_panel")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data == "admin_welcome_menu":
        cur_w = get_setting("welcome_message").strip()
        preview = cur_w if cur_w else "<i>Default Welcome Message</i>"
        await query.edit_message_text(f"{te('hi')} <b>WELCOME MESSAGE SETTINGS</b>\n{BODY_LINE}\n<b>Current:</b>\n{preview}", reply_markup=InlineKeyboardMarkup([[pbtn("Set Welcome Message", icon="hi", style="success", callback_data="edit_welcome_prompt")], [pbtn("Reset Welcome", icon="warn", style="danger", callback_data="reset_welcome_msg")], [pbtn("Back", icon="back", style="primary", callback_data="back_admin_panel")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data == "edit_welcome_prompt":
        context.user_data['state'] = 'awaiting_welcome_msg'
        await query.edit_message_text(f"{te('hi')} Send your new <b>Welcome Message</b> (you can use <code>{{name}}</code>):", reply_markup=InlineKeyboardMarkup([[pbtn("Cancel", icon="close", style="danger", callback_data="admin_welcome_menu")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data == "reset_welcome_msg":
        set_setting("welcome_message", "")
        await query.edit_message_text(f"{te('done')} Welcome Message reset to default!", reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data="admin_welcome_menu")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data == "admin_del_all_prods":
        await query.edit_message_text(f"{te('warn')} <b>Are you sure you want to delete ALL products from all categories?</b>", reply_markup=InlineKeyboardMarkup([[pbtn("Yes, Delete All", icon="done", style="danger", callback_data="confirm_del_all_prods"), pbtn("No, Cancel", icon="close", style="primary", callback_data="admin_gx_control")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data == "confirm_del_all_prods":
        conn = get_db()
        now_ts, d_str = time.time(), datetime.now().strftime("%m-%d-%Y")
        try:
            conn.execute("BEGIN IMMEDIATE")
            for cp in conn.execute("SELECT * FROM product_catalog").fetchall():
                archive_product_catalog_row(conn, cp, now_ts, d_str)
            conn.execute("DELETE FROM products")
            conn.execute("DELETE FROM product_catalog")
            conn.commit()
        finally:
            conn.close()
        await query.edit_message_text(f"{te('done')} <b>All products deleted across all categories!</b>", reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data="admin_gx_control")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data == "admin_del_all_cats":
        await query.edit_message_text(f"{te('warn')} <b>Are you sure you want to delete ALL categories?</b>", reply_markup=InlineKeyboardMarkup([[pbtn("Yes, Delete All", icon="done", style="danger", callback_data="confirm_del_all_cats"), pbtn("No, Cancel", icon="close", style="primary", callback_data="admin_gx_control")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data == "confirm_del_all_cats":
        conn = get_db()
        now_ts, d_str = time.time(), datetime.now().strftime("%m-%d-%Y")
        try:
            conn.execute("BEGIN IMMEDIATE")
            for c in conn.execute("SELECT * FROM categories").fetchall():
                archive_category_row(conn, c, now_ts, d_str)
            conn.execute("DELETE FROM categories")
            conn.commit()
        finally:
            conn.close()
        await query.edit_message_text(f"{te('done')} <b>All categories deleted!</b>", reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data="admin_gx_control")]]), parse_mode="HTML")
        return

    if data.startswith("wdmethod_"):
        wd_method = data.replace("wdmethod_", "", 1)
        context.user_data['wd_method'], context.user_data['state'] = wd_method, 'awaiting_withdraw_account'
        prompt_lbl = "Binance Pay ID" if wd_method.lower() == "binance" else f"{wd_method} Number"
        await query.edit_message_text(f"{get_payment_method_emoji(wd_method)} {te('phone')} Enter your <b>{html_lib.escape(prompt_lbl)}</b>:", reply_markup=InlineKeyboardMarkup([[pbtn("Cancel", icon="close", style="danger", callback_data="close_msg")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and (data.startswith("appwd_") or data.startswith("rejwd_")):
        is_app, wd_id = data.startswith("appwd_"), int(data.split("_")[1])
        conn = get_db()
        try:
            conn.execute("BEGIN IMMEDIATE")
            wd = conn.execute("SELECT * FROM withdrawals WHERE id = ?", (wd_id,)).fetchone()
            if not wd or wd["status"] != "pending":
                conn.rollback()
                await query.answer("This withdrawal was already processed.", show_alert=True)
                return
            conn.execute("UPDATE withdrawals SET status = ?, processed_by = ?, processed_at = ? WHERE id = ?", ("approved" if is_app else "rejected", user.id, datetime.now(), wd_id))
            if not is_app:
                conn.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (wd["amount"], wd["user_id"]))
            conn.commit()
        finally:
            conn.close()
        await query.edit_message_text(f"{te('done' if is_app else 'close')} <b>Withdraw #WD-{wd_id} {'Approved' if is_app else 'Rejected & Refunded'}.</b>\nAmount: <code>{wd['amount']:.2f}</code> BDT", parse_mode="HTML")
        try:
            await context.bot.send_message(chat_id=wd["user_id"], text=f"{te('party' if is_app else 'warn')} Your Withdraw #WD-{wd_id} (<code>{wd['amount']:.2f}</code> BDT) has been {'approved' if is_app else 'rejected and refunded to your balance'}!", parse_mode="HTML")
        except Exception:
            pass
        return

    if is_admin(user.id) and data == "admin_get_env":
        await context.bot.send_document(chat_id=user.id, document=io.BytesIO(await asyncio.to_thread(build_env_file_bytes)), filename=".env", caption=f"{te('data')} Current bot <b>.env</b> configuration file.", parse_mode="HTML")
        await query.edit_message_text(f"{te('done')} <b>.env file sent to your inbox.</b>", reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data="back_admin_panel")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data in {"admin_backup_file", "admin_backup_file_legacy"}:
        try:
            payload = json.dumps(await asyncio.to_thread(build_full_backup), ensure_ascii=False, indent=2, default=str).encode("utf-8")
            await context.bot.send_document(chat_id=user.id, document=io.BytesIO(payload), filename=f"gx_shop_full_backup_{datetime.now():%Y%m%d_%H%M%S}.json", caption=f"{te('done')} Full bot JSON backup file.", parse_mode="HTML")
            await query.edit_message_text(f"{te('done')} <b>Full backup file sent to your inbox.</b>", reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data="back_admin_panel")]]), parse_mode="HTML")
        except Exception as err:
            await query.edit_message_text(f"{te('close')} Backup error: <code>{type(err).__name__}</code>", reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data="back_admin_panel")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data == "admin_restore_file":
        context.user_data.pop(BACKUP_RESTORE_PENDING_KEY, None)
        context.user_data[BACKUP_RESTORE_UPLOAD_KEY] = time.monotonic()
        await query.edit_message_text(f"{te('restore')} <b>Upload JSON Backup File</b>\n\nSend the full <code>.json</code> backup file for this bot (session active for 15 minutes).", reply_markup=InlineKeyboardMarkup([[pbtn("Cancel", icon="close", style="danger", callback_data="admin_restore_file_cancel")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data == "admin_restore_file_cancel":
        context.user_data.clear()
        await query.edit_message_text(f"{te('warn')} Restore cancelled. Local data remains unchanged.", reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data="back_admin_panel")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data == "admin_restore_file_confirm":
        pending = context.user_data.get(BACKUP_RESTORE_PENDING_KEY)
        if not isinstance(pending, dict) or time.monotonic() - pending.get("created_at", 0) > BACKUP_RESTORE_SESSION_SECONDS:
            context.user_data.clear()
            await query.edit_message_text(f"{te('warn')} Restore preview expired. Tap Restore Backup again.", reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data="back_admin_panel")]]), parse_mode="HTML")
            return
        await query.edit_message_text(f"{te('loading')} <b>Merging backup data safely...</b>", parse_mode="HTML")
        try:
            try:
                auto_bk = json.dumps(await asyncio.to_thread(build_full_backup), ensure_ascii=False, indent=2, default=str).encode("utf-8")
                await context.bot.send_document(chat_id=user.id, document=io.BytesIO(auto_bk), filename=f"auto_pre_restore_backup_{datetime.now():%Y%m%d_%H%M%S}.json", caption=f"{te('shield')} <b>Auto Safety Backup (Before Restore)</b>", parse_mode="HTML")
            except Exception:
                pass
            restored = await asyncio.to_thread(restore_database_tables, pending["tables"])
            context.user_data.clear()
            await query.edit_message_text(f"{te('done')} <b>Merge Restore Complete!</b>\n\n" + "\n".join(f"• {name}: <code>+{count}</code>" for name, count in restored.items()), reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data="back_admin_panel")]]), parse_mode="HTML")
        except Exception as err:
            context.user_data.clear()
            await query.edit_message_text(f"{te('close')} <b>Restore failed:</b> <code>{html_lib.escape(str(err)[:300])}</code>", reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data="back_admin_panel")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data == "admin_delete_all":
        await query.edit_message_text(f"{te('stop')} <b>Reset ALL bot data?</b>\n\nAll users, balances, deposits, purchases, products, and categories will be wiped.", reply_markup=InlineKeyboardMarkup([[pbtn("Yes, Delete All", icon="done", style="danger", callback_data="admin_delete_all_confirm"), pbtn("No, Cancel", icon="close", style="primary", callback_data="back_admin_panel")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data == "admin_delete_all_confirm":
        await query.edit_message_text(f"{te('loading')} <b>Resetting bot data...</b>", parse_mode="HTML")
        try:
            await asyncio.to_thread(reset_all_bot_data)
            await query.edit_message_text(f"{te('done')} Local bot data reset complete. Only owner admin remains.", reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data="back_admin_panel")]]), parse_mode="HTML")
        except Exception as err:
            await query.edit_message_text(f"{te('close')} Reset error: <code>{html_lib.escape(str(err)[:250])}</code>", reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data="back_admin_panel")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data == "admin_manual_orders":
        conn = get_db()
        orders = conn.execute("SELECT * FROM manual_orders WHERE status = 'pending' ORDER BY id ASC LIMIT 15").fetchall()
        conn.close()
        if not orders:
            await query.edit_message_text(f"{te('done')} No pending manual orders right now.", reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data="back_admin_panel")]]), parse_mode="HTML")
            return
        kb = [[pbtn(f"#MO-{o['id']} {o['title']} ({o['qty']}x)", icon="watch", style="primary", callback_data=f"view_mo_{o['id']}")] for o in orders] + [[pbtn("Back", icon="back", style="danger", callback_data="back_admin_panel")]]
        await query.edit_message_text(f"{te('watch')} <b>Pending Manual Orders:</b>", reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")
        return

    if is_admin(user.id) and data.startswith("view_mo_"):
        oid = int(data.split("_")[2])
        conn = get_db()
        o = conn.execute("SELECT * FROM manual_orders WHERE id = ?", (oid,)).fetchone()
        conn.close()
        if not o:
            return
        rem_mins = max(0, int((o["expires_at"] - time.time()) // 60))
        msg = f"{te('watch')} <b>Manual Order #MO-{oid}</b>\n{BODY_LINE}\n{te('user')} <b>User ID:</b> <code>{o['user_id']}</code>\n{te('product')} <b>Product:</b> {html_lib.escape(str(o['title']))}\n{te('number')} <b>Quantity:</b> <code>{o['qty']}</code>\n{te('money')} <b>Paid:</b> <code>{o['total_price']:.2f}</code> BDT\n{te('watch')} <b>Auto-Refund In:</b> <code>{rem_mins}</code> mins"
        kb = ([[pbtn("Deliver Product", icon="done", style="success", callback_data=f"deliver_mo_{oid}"), pbtn("Cancel & Refund", icon="close", style="danger", callback_data=f"refund_mo_{oid}")]] if o["status"] == "pending" else []) + [[pbtn("Back", icon="back", style="danger", callback_data="admin_manual_orders")]]
        await query.edit_message_text(msg, reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")
        return

    if is_admin(user.id) and data.startswith("deliver_mo_"):
        oid = int(data.split("_")[2])
        context.user_data['state'], context.user_data['mo_deliver_id'] = 'awaiting_manual_delivery', oid
        await query.edit_message_text(f"{te('data')} Send the delivery data for order <code>#MO-{oid}</code>:", reply_markup=InlineKeyboardMarkup([[pbtn("Cancel", icon="close", style="danger", callback_data="admin_manual_orders")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data.startswith("refund_mo_"):
        oid = int(data.split("_")[2])
        conn = get_db()
        mo = None
        try:
            conn.execute("BEGIN IMMEDIATE")
            mo = conn.execute("SELECT * FROM manual_orders WHERE id = ?", (oid,)).fetchone()
            if mo and mo["status"] == "pending":
                conn.execute("UPDATE manual_orders SET status = 'refunded', resolved_by = ?, resolved_at = ? WHERE id = ?", (user.id, datetime.now().strftime("%Y-%m-%d %H:%M"), oid))
                conn.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (mo["total_price"], mo["user_id"]))
                conn.commit()
            else:
                conn.rollback()
                mo = None
        finally:
            conn.close()
        if not mo:
            await query.answer("Order was already processed!", show_alert=True)
            return
        await query.edit_message_text(f"{te('done')} Order <code>#MO-{oid}</code> cancelled and <code>{mo['total_price']:.2f}</code> BDT refunded.", parse_mode="HTML")
        try:
            await context.bot.send_message(chat_id=mo["user_id"], text=f"{te('warn')} <b>Sorry, Your Order Could Not Be Completed.</b>\n\n<code>{mo['total_price']:.2f}</code> BDT has been refunded to your balance.\n\nNeed help? Contact: {OWNER_USERNAME}", parse_mode="HTML")
        except Exception:
            pass
        return

    if is_admin(user.id) and data == "admin_gx_control":
        ref_bonus, usdt_rate, min_wd = get_setting('referral_commission'), (get_setting('usdt_rate') or "120"), (get_setting('min_withdraw') or "50")
        keyboard = [
            [pbtn(f"Referral ({ref_bonus}%)", icon="gift", style="primary", callback_data='admin_set_ref'), pbtn(f"USDT Rate ({usdt_rate})", icon="binance", style="primary", callback_data='admin_set_usdt_rate')],
            [pbtn("Payment Set", icon="card", style="primary", callback_data='admin_set_payment'), pbtn("Support Set", icon="chat", style="primary", callback_data='admin_set_supp')],
            [pbtn("Balance Control", icon="money", style="success", callback_data='admin_balance_menu'), pbtn(f"Min Withdraw ({min_wd})", icon="withdraw", style="primary", callback_data='admin_set_min_wd')],
            [pbtn("Delete Product", icon="delete", style="danger", callback_data='admin_del_prod_prompt')],
            [pbtn("Delete All Products", icon="delete", style="danger", callback_data="admin_del_all_prods"), pbtn("Delete All Categories", icon="delete", style="danger", callback_data="admin_del_all_cats")],
            [pbtn("Back", icon="back", style="danger", callback_data="back_admin_panel")],
        ]
        await query.edit_message_text(f"{te('gear')} <b>GX CONTROL PANEL</b>\n{BODY_LINE}\nManage your core settings below:", reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="HTML")
        return

    if is_admin(user.id) and data == "admin_del_prod_prompt":
        conn = get_db()
        cats = conn.execute("SELECT rowid, name FROM categories ORDER BY rowid ASC").fetchall()
        conn.close()
        if not cats:
            await query.edit_message_text(f"{te('close')} No categories found!", reply_markup=InlineKeyboardMarkup([[pbtn("Delete All Products", icon="delete", style="danger", callback_data="admin_del_all_prods")], [pbtn("Back", icon="back", style="danger", callback_data="admin_gx_control")]]), parse_mode="HTML")
            return
        kb, row = [], []
        for c in cats:
            row.append(pbtn(c['name'], style="primary", callback_data=f"delcatid_{c['rowid']}", emoji=get_category_emoji(c['name'])))
            if len(row) == 2:
                kb.append(row)
                row = []
        if row:
            kb.append(row)
        kb.append([pbtn("Delete All Products", icon="delete", style="danger", callback_data="admin_del_all_prods")])
        kb.append([pbtn("Back", icon="back", style="danger", callback_data="admin_gx_control")])
        await query.edit_message_text(f"{te('delete')} <b>Select a category to delete a product, or delete all products:</b>", reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")
        return

    if is_admin(user.id) and data.startswith("delcatid_"):
        conn = get_db()
        cr = conn.execute("SELECT name FROM categories WHERE rowid = ?", (int(data.split("_")[1]),)).fetchone()
        items = conn.execute("SELECT pc.id, pc.title, COUNT(p.id) as stock FROM product_catalog pc LEFT JOIN products p ON p.category = pc.category AND p.title = pc.title WHERE pc.category = ? GROUP BY pc.id ORDER BY pc.id ASC", (cr["name"],)).fetchall() if cr else []
        conn.close()
        if not items:
            await query.edit_message_text(f"{te('close')} No products found in this category!", reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data="admin_del_prod_prompt")]]), parse_mode="HTML")
            return
        kb = [[pbtn(f"{i['title']} ({i['stock']} Stock)", icon="delete", style="danger", callback_data=f"delcatprod_{i['id']}")] for i in items] + [[pbtn("Back", icon="back", style="danger", callback_data="admin_del_prod_prompt")]]
        await query.edit_message_text(f"{te('delete')} <b>{html_lib.escape(cr['name'])}</b> Products:", reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")
        return

    if is_admin(user.id) and data.startswith("delcatprod_"):
        cp_id = int(data.split("_")[1])
        conn = get_db()
        row = conn.execute("SELECT title FROM product_catalog WHERE id = ?", (cp_id,)).fetchone()
        conn.close()
        context.user_data['del_cat_prod_id'] = cp_id
        await query.edit_message_text(f"{te('warn')} Are you sure you want to delete <b>{html_lib.escape(row['title'] if row else 'Product')}</b>?", reply_markup=InlineKeyboardMarkup([[pbtn("Yes, Delete", icon="done", style="danger", callback_data="delitem_confirm"), pbtn("No, Cancel", icon="close", style="primary", callback_data="admin_del_prod_prompt")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data == "delitem_confirm":
        cid = context.user_data.pop('del_cat_prod_id', None)
        conn = get_db()
        row = conn.execute("SELECT * FROM product_catalog WHERE id = ?", (cid,)).fetchone() if cid else None
        if row:
            archive_product_catalog_row(conn, row)
            conn.execute("DELETE FROM products WHERE title = ? AND category = ?", (row["title"], row["category"]))
            conn.execute("DELETE FROM product_catalog WHERE id = ?", (cid,))
            conn.commit()
        conn.close()
        await query.edit_message_text(f"{te('done')} Product deleted (recoverable via Recover Deleted)!", reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data="admin_gx_control")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data == "admin_set_min_wd":
        context.user_data['state'] = 'awaiting_min_withdraw'
        await query.edit_message_text(f"{te('withdraw')} Enter the new minimum withdrawal limit (BDT):", reply_markup=InlineKeyboardMarkup([[pbtn("Cancel", icon="close", style="danger", callback_data="admin_gx_control")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data == "admin_balance_menu":
        await query.edit_message_text(f"{te('money')} <b>Balance Management</b>\n\nAdd or deduct balance for any user:", reply_markup=InlineKeyboardMarkup([[pbtn("Add Balance", icon="balance_add", style="success", callback_data="admin_add_bal_prompt"), pbtn("Cut Balance", icon="balance_cut", style="danger", callback_data="admin_cut_bal_prompt")], [pbtn("Back", icon="back", style="danger", callback_data="admin_gx_control")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data in {"admin_add_bal_prompt", "admin_cut_bal_prompt"}:
        is_add = (data == "admin_add_bal_prompt")
        context.user_data['state'] = 'admin_add_balance' if is_add else 'admin_cut_balance'
        await query.edit_message_text(f"{te('balance_add' if is_add else 'balance_cut')} <b>{'Add' if is_add else 'Cut'} Balance</b>\n\nSend <b>User ID</b> and <b>Amount</b>:\n<code>User_ID Amount</code>", reply_markup=InlineKeyboardMarkup([[pbtn("Cancel", icon="close", style="danger", callback_data="admin_balance_menu")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data == "admin_set_usdt_rate":
        context.user_data['state'] = 'awaiting_usdt_rate'
        await query.edit_message_text(f"{te('dollar')} <b>SET USDT CONVERSION RATE</b>\n\nCurrent Rate: <code>1$ = {get_setting('usdt_rate') or '120'} BDT</code>\n\nEnter new BDT rate per 1 USDT:", reply_markup=InlineKeyboardMarkup([[pbtn("Cancel", icon="close", style="danger", callback_data="admin_gx_control")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data == "admin_broadcast":
        context.user_data.clear()
        context.user_data["state"] = "awaiting_simple_broadcast"
        await query.edit_message_text(f"{te('megaphone')} <b>BROADCAST TO ALL USERS</b>\n{BODY_LINE}\nSend the <b>Text, Photo, Video, or Document</b> you want to broadcast to all users:", reply_markup=InlineKeyboardMarkup([[pbtn("Cancel", icon="close", style="danger", callback_data="bc_cancel")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data == "bc_cancel":
        context.user_data.clear()
        await query.edit_message_text(f"{te('close')} Broadcast cancelled.", reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data="back_admin_panel")]]), parse_mode="HTML")
        return

    if data == "profile_balance":
        db_u = get_or_create_user(user.id, user.first_name, username=getattr(user, "username", "") or "")
        bal, rate = float(db_u['balance'] or 0.0), get_usdt_rate()
        await query.edit_message_text(f"{te('money')} <b>My Balance</b>\n{BODY_LINE}\n{te('card')} <b>BDT</b> : <code>{bal:.2f}</code> BDT\n{te('dollar')} <b>USDT</b> : <code>{bal/rate:.6f}</code> USDT\n\n{te('dashboard')} <b>Rate</b> : 1 USDT = {rate:.1f} BDT\n{BODY_LINE}", reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="primary", callback_data="back_to_profile")]]), parse_mode="HTML")
        return

    if data in {"profile_deposits", "clear_dep_history"}:
        conn = get_db()
        if data == "clear_dep_history":
            conn.execute("UPDATE deposits SET hidden_by_user = 1 WHERE user_id = ? AND status != 'pending'", (user.id,))
            conn.commit()
        deps = conn.execute("SELECT amount, method, status, created_at FROM deposits WHERE user_id = ? AND COALESCE(hidden_by_user, 0) = 0 ORDER BY id DESC LIMIT 15", (user.id,)).fetchall()
        conn.close()
        bal = float(get_or_create_user(user.id, user.first_name, username=getattr(user, "username", "") or "")['balance'] or 0.0)
        if not deps:
            txt, kb = f"{te('history')} <b>Deposit History</b>\n\n<i>No deposit history found.</i>\n\n{te('money')} <b>Total Balance: <code>{bal:.2f}</code> BDT</b>", [[pbtn("Back", icon="back", style="primary", callback_data="back_to_profile")]]
        else:
            lines = [f"{te('history')} <b>Deposit History</b>\n{BODY_LINE}"] + [f"{te('done' if str(d['status'] or '').lower() == 'approved' else ('wait' if str(d['status'] or '').lower() == 'pending' else 'close'))} {str(d['created_at'] or '')[:10]} +<code>{float(d['amount'] or 0):.2f}</code> BDT ({get_payment_method_emoji(d['method'])} {html_lib.escape(str(d['method']))})" for d in deps] + [f"\n{te('money')} <b>Total Balance: <code>{bal:.2f}</code> BDT</b>"]
            txt, kb = "\n".join(lines), [[pbtn("Clear History", icon="delete", style="danger", callback_data="clear_dep_history")], [pbtn("Back", icon="back", style="primary", callback_data="back_to_profile")]]
        await query.edit_message_text(txt, reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")
        return

    if data == "profile_referral":
        db_u = get_or_create_user(user.id, user.first_name, username=getattr(user, "username", "") or "")
        bot_info = await context.bot.get_me()
        conn = get_db()
        cnt = conn.execute("SELECT COUNT(*) as c FROM users WHERE referred_by = ?", (user.id,)).fetchone()['c']
        conn.close()
        await query.edit_message_text(f"{te('group')} <b>Referral System</b>\n{BODY_LINE}\n<b>Referred Users:</b> <code>{cnt}</code>\n<b>Total Earned:</b> <code>{float(db_u['ref_earnings'] or 0):.2f}</code> BDT ({get_setting('referral_commission')}%)\n\n{te('chain')} <b>Referral Link:</b>\n<code>https://t.me/{bot_info.username}?start={user.id}</code>", reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="primary", callback_data="back_to_profile")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data == "view_leaderboard":
        conn = get_db()
        top = conn.execute("SELECT u.first_name, SUM(p.price) as s FROM purchases p JOIN users u ON p.user_id = u.user_id GROUP BY u.user_id ORDER BY s DESC LIMIT 10").fetchall()
        conn.close()
        txt = f"{te('trophy')} <b>TOP 10 BUYERS LEADERBOARD</b>\n{BODY_LINE}\n" + ("\n".join(f"{te('king' if i==1 else 'gem')} <b>{i}. {html_lib.escape(str(r['first_name'] or 'User'))}</b> — <code>{r['s']:.2f}</code> BDT" for i, r in enumerate(top, 1)) if top else "<i>No purchases yet!</i>")
        await query.edit_message_text(txt, reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data="back_admin_panel")]]), parse_mode="HTML")
        return

    if data == "back_to_profile":
        await query.edit_message_text(build_profile_text(user.id, get_or_create_user(user.id, user.first_name, username=getattr(user, "username", "") or "")), reply_markup=build_profile_keyboard(), parse_mode="HTML")
        return

    if data == "purchases":
        conn = get_db()
        total_cnt = conn.execute("SELECT COUNT(*) as c FROM purchases WHERE user_id = ?", (user.id,)).fetchone()['c']
        recs = conn.execute("SELECT MIN(id) as id, title, MAX(date) as date, COUNT(*) as qty, batch_id FROM purchases WHERE user_id = ? GROUP BY COALESCE(NULLIF(batch_id, ''), CAST(id AS TEXT)) ORDER BY MAX(id) DESC LIMIT 20", (user.id,)).fetchall()
        conn.close()
        kb = [[pbtn(f"#{r['id']} {r['title']} ({r['qty']}x · {str(r['date'] or '')[:10]})", style="primary", callback_data=f"viewpurch_{r['id']}", emoji=get_product_emoji(r['title']))] for r in recs] + [[pbtn("Back", icon="back", style="primary", callback_data="back_to_profile")]]
        await query.edit_message_text(f"{te('buy')} <b>My Purchases</b> (<code>{total_cnt}</code> Pcs)\n{BODY_LINE}\n" + ("Tap any order below to view or download:" if recs else "<i>You haven't purchased any products yet!</i>"), reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")
        return

    if data.startswith("viewpurch_"):
        pid = int(data.split("_")[1])
        conn = get_db()
        row = conn.execute("SELECT id, title, price, date, batch_id FROM purchases WHERE id = ? AND user_id = ?", (pid, user.id)).fetchone()
        if not row:
            conn.close()
            return
        bid = row["batch_id"] or None
        if bid:
            agg = conn.execute("SELECT COUNT(*) as qty, SUM(price) as total_p FROM purchases WHERE batch_id = ? AND user_id = ?", (bid, user.id)).fetchone()
            qty_disp, price_disp = agg["qty"], float(agg["total_p"] or row["price"])
        else:
            qty_disp, price_disp = 1, float(row["price"])
        conn.close()
        await query.edit_message_text(f"{te('product')} <b>Order #{row['id']}</b>\n{BODY_LINE}\n{te('product')} <b>Product:</b> {html_lib.escape(str(row['title']))}\n{te('number')} <b>Quantity:</b> <code>{qty_disp}</code> Pcs\n{te('money')} <b>Price:</b> <code>{price_disp:.2f}</code> BDT\n{te('calendar')} <b>Date:</b> {html_lib.escape(str(row['date']))}\n\n<b>Choose Method</b>", reply_markup=build_delivery_buttons(batch_id=bid, purch_id=None if bid else row['id'], back_cb="purchases"), parse_mode="HTML")
        return

    if is_admin(user.id) and data == "admin_user_mgmt":
        context.user_data['state'] = 'awaiting_search_user_id'
        await query.edit_message_text(f"{te('search')} Send the <b>Telegram User ID</b> to view details or ban/unban:", reply_markup=InlineKeyboardMarkup([[pbtn("Cancel", icon="close", style="danger", callback_data="back_admin_panel")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data.startswith("toggle_ban_"):
        tid = int(data.split('_')[2])
        if tid == SUPER_ADMIN_ID:
            await query.answer("Cannot ban the owner!", show_alert=True)
            return
        conn = get_db()
        u = conn.execute("SELECT is_banned FROM users WHERE user_id = ?", (tid,)).fetchone()
        if u:
            new_st = 0 if u['is_banned'] == 1 else 1
            conn.execute("UPDATE users SET is_banned = ? WHERE user_id = ?", (new_st, tid))
            conn.commit()
            conn.close()
            st_msg = "banned!" if new_st == 1 else "unbanned!"
            await query.answer(f"User {tid} {st_msg}", show_alert=True)
            context.user_data['state'] = 'awaiting_search_user_id'
            await query.edit_message_text(f"{te('done')} User <code>{tid}</code> has been {st_msg}\n\nSend another <b>Telegram User ID</b> to inspect:", reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data="back_admin_panel")]]), parse_mode="HTML")
            return
        conn.close()

    if data == "check_join":
        with _force_join_cache_lock:
            _force_join_cache.pop(user.id, None)
        ok, missing = await check_force_join(user.id, context)
        if ok:
            await safe_delete_msg(context, query.message.chat_id, query.message.message_id)
            get_or_create_user(user.id, user.first_name, username=getattr(user, "username", "") or "")
            await send_welcome_screen(user.id, user, context)
        else:
            await query.answer("You haven't joined all required channels yet!", show_alert=True)
            try:
                await query.edit_message_text(f"{te('warn')} <b>Please join the channels below to use this bot:</b>", reply_markup=build_force_join_markup(missing), parse_mode="HTML")
            except Exception:
                pass
        return

    if data.startswith('depmethod_'):
        if get_pending_deposit(user.id):
            await query.answer("Please wait until your previous deposit request is processed.", show_alert=True)
            return
        m_name = data.split('_', 1)[1]
        conn = get_db()
        res = conn.execute("SELECT min_deposit, icon_key FROM payment_methods WHERE name = ?", (m_name,)).fetchone()
        conn.close()
        m_min, m_emo = (res['min_deposit'] if res else 10.0), get_payment_method_emoji(m_name, res['icon_key'] if res else 'card')
        context.user_data['dep_method'], context.user_data['state'] = m_name, 'awaiting_deposit_amount'
        await safe_delete_msg(context, query.message.chat_id, query.message.message_id)
        ptxt = f"{m_emo} Selected <b>{html_lib.escape(m_name)}</b>.\n\nEnter deposit amount in <b>USDT ($)</b> (Min: <code>{m_min}</code> USDT):\n{te('dollar')} <i>Rate: 1$ = {get_usdt_rate():.2f} BDT</i>" if m_name.lower() == 'binance' else f"{m_emo} Selected <b>{html_lib.escape(m_name)}</b>.\n\nEnter deposit amount in <b>BDT</b> (Min: <code>{m_min:.2f}</code> BDT):"
        m = await context.bot.send_message(chat_id=user.id, text=ptxt, parse_mode="HTML")
        context.user_data['last_msg_id'] = m.message_id
        return

    if is_admin(user.id) and data.startswith('seladdcatid_'):
        conn = get_db()
        cr = conn.execute("SELECT name FROM categories WHERE rowid = ?", (int(data.split("_")[1]),)).fetchone()
        conn.close()
        if cr:
            context.user_data['add_category'], context.user_data['state'] = cr['name'], 'add_prod_step3_price'
            await query.edit_message_text(f"{te('done')} Selected Category: <b>{html_lib.escape(cr['name'])}</b>\n\n{te('money')} Enter unit <b>Price (BDT)</b>:", parse_mode="HTML")
        return

    if is_admin(user.id) and data == 'admin_cat_mgmt':
        conn = get_db()
        cats = conn.execute("SELECT rowid, name FROM categories ORDER BY rowid ASC").fetchall()
        conn.close()
        kb = [[pbtn(f"Delete: {c['name']}", style="danger", callback_data=f"del_catid_{c['rowid']}", emoji=get_category_emoji(c['name']))] for c in cats] + [[pbtn("Add Category", icon="add", style="success", callback_data="admin_add_cat_prompt")], [pbtn("Back", icon="back", style="danger", callback_data="back_admin_panel")]]
        await query.edit_message_text(f"{te('folder')} <b>CATEGORY MANAGEMENT</b>\nCreate or delete categories below:", reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")
        return

    if is_admin(user.id) and data == 'admin_add_cat_prompt':
        context.user_data['state'] = 'awaiting_new_category'
        await query.edit_message_text(f"{te('folder')} Enter new category name:", reply_markup=InlineKeyboardMarkup([[pbtn("Cancel", icon="close", style="danger", callback_data="admin_cat_mgmt")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data.startswith('del_catid_'):
        rid = int(data.replace('del_catid_', ''))
        conn = get_db()
        cr = conn.execute("SELECT name FROM categories WHERE rowid = ?", (rid,)).fetchone()
        conn.close()
        await query.edit_message_text(f"{te('warn')} Are you sure you want to delete category <b>{html_lib.escape(cr['name'] if cr else 'Category')}</b>?", reply_markup=InlineKeyboardMarkup([[pbtn("Yes, Delete", icon="done", style="danger", callback_data=f"confirm_del_cat_{rid}"), pbtn("No, Cancel", icon="close", style="primary", callback_data="admin_cat_mgmt")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data.startswith("confirm_del_cat_"):
        rid = int(data.replace("confirm_del_cat_", ""))
        conn = get_db()
        cr = conn.execute("SELECT * FROM categories WHERE rowid = ?", (rid,)).fetchone()
        if cr:
            archive_category_row(conn, cr)
            conn.execute("DELETE FROM categories WHERE rowid = ?", (rid,))
            conn.commit()
        conn.close()
        await query.edit_message_text(f"{te('done')} Category deleted (recoverable via Recover Deleted)!", reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data="admin_cat_mgmt")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data == 'admin_set_payment':
        conn = get_db()
        pm = conn.execute("SELECT rowid, name, number_or_address, icon_key FROM payment_methods").fetchall()
        conn.close()
        det = "\n".join(f"{get_payment_method_emoji(p['name'], p['icon_key'])} <b>{html_lib.escape(p['name'])}:</b> <code>{html_lib.escape(p['number_or_address'])}</code>" for p in pm)
        kb = [[pbtn(f"Delete {p['name']}", icon="delete", style="danger", callback_data=f"del_pay_{p['rowid']}")] for p in pm] + [[pbtn("Add / Update Payment", icon="add", style="success", callback_data='add_pay_prompt')], [pbtn("Back", icon="back", style="danger", callback_data='admin_gx_control')]]
        await query.edit_message_text(f"{te('card')} <b>PAYMENT SETTINGS</b>\n\n{det}", reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")
        return

    if is_admin(user.id) and data == 'add_pay_prompt':
        context.user_data['state'] = 'add_pay_step1_name'
        await query.edit_message_text(f"{te('card')} Enter payment method name (e.g. bKash, Nagad, Rocket, Upay, Binance):", reply_markup=InlineKeyboardMarkup([[pbtn("Cancel", icon="close", style="danger", callback_data="admin_set_payment")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data.startswith('del_pay_'):
        rid = int(data.replace('del_pay_', ''))
        await query.edit_message_text(f"{te('warn')} Are you sure you want to delete this payment method?", reply_markup=InlineKeyboardMarkup([[pbtn("Yes, Delete", icon="done", style="danger", callback_data=f"confirm_del_pay_{rid}"), pbtn("No, Cancel", icon="close", style="primary", callback_data="admin_set_payment")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data.startswith("confirm_del_pay_"):
        conn = get_db()
        conn.execute("DELETE FROM payment_methods WHERE rowid = ?", (int(data.replace("confirm_del_pay_", "")),))
        conn.commit()
        conn.close()
        await query.edit_message_text(f"{te('done')} Payment method deleted!", reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data="admin_set_payment")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data == 'admin_set_ref':
        context.user_data['state'] = 'awaiting_ref_bonus'
        await query.edit_message_text(f"{te('gift')} Enter referral commission percentage (<b>%</b>) (e.g. 10):", reply_markup=InlineKeyboardMarkup([[pbtn("Cancel", icon="close", style="danger", callback_data="admin_gx_control")]]), parse_mode="HTML")
        return

    if data.startswith('buycatid_'):
        cat_rowid = int(data.split('_')[1])
        conn = get_db()
        cr = conn.execute("SELECT rowid, name FROM categories WHERE rowid = ?", (cat_rowid,)).fetchone()
        if not cr:
            conn.close()
            await render_categories_menu(query)
            return
        items = conn.execute("SELECT pc.id, pc.title, pc.price, COUNT(p.id) as stock FROM product_catalog pc LEFT JOIN products p ON p.category = pc.category AND p.title = pc.title WHERE pc.category = ? GROUP BY pc.id ORDER BY pc.id ASC", (cr['name'],)).fetchall()
        conn.close()
        if not items:
            await query.edit_message_text(f"{te('close')} No products available in <b>{html_lib.escape(cr['name'])}</b> right now!", reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data="back_to_cats")]]), parse_mode="HTML")
            return
        kb = []
        for i in items:
            pv = float(i['price'])
            ps = f"{pv:.0f}" if pv.is_integer() else f"{pv:.2f}"
            plbl = f"{i['title']} · {ps}৳ ({i['stock']})" if i['stock'] > 0 else f"{i['title']} · {ps}৳ (Out)"
            kb.append([pbtn(plbl, style="primary" if i['stock'] > 0 else "danger", callback_data=f"catselect_{i['id']}_{cat_rowid}", emoji=get_product_emoji(i['title']))])
        kb.append([pbtn("Back", icon="back", style="danger", callback_data="back_to_cats")])
        await query.edit_message_text(f"{get_category_emoji(cr['name'])} <b>{html_lib.escape(cr['name'])}</b>\n{BODY_LINE}\nSelect Product:", reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")
        return

    if data == "back_to_cats":
        await render_categories_menu(query)
        return

    if data.startswith('catselect_'):
        parts = data.split('_')
        cp_id, cat_rowid = int(parts[1]), (int(parts[2]) if len(parts) > 2 else 0)
        conn = get_db()
        cp = conn.execute("SELECT id, category, title, price FROM product_catalog WHERE id = ?", (cp_id,)).fetchone()
        if not cp:
            conn.close()
            return
        if not cat_rowid:
            cat_rowid = (conn.execute("SELECT rowid FROM categories WHERE name = ?", (cp['category'],)).fetchone() or {'rowid': 0})['rowid']
        stock = conn.execute("SELECT COUNT(*) as s FROM products WHERE title = ? AND category = ?", (cp['title'], cp['category'])).fetchone()['s']
        conn.close()
        txt, kb = build_product_detail_ui(cp, stock, cat_rowid, sel_qty=1)
        await query.edit_message_text(txt, reply_markup=kb, parse_mode="HTML")
        return

    if data.startswith(('pqty_inc_', 'pqty_dec_')):
        _, action, cp_id_s, cat_rowid_s, cur_qty_s = data.split('_')
        cp_id, cat_rowid, cur_qty = int(cp_id_s), int(cat_rowid_s), int(cur_qty_s)
        new_qty = (cur_qty + 1) if action == "inc" else max(1, cur_qty - 1)
        if action == "dec" and cur_qty <= 1:
            await query.answer("Minimum quantity is 1!", show_alert=False)
            return
        conn = get_db()
        cp = conn.execute("SELECT id, category, title, price FROM product_catalog WHERE id = ?", (cp_id,)).fetchone()
        stock = conn.execute("SELECT COUNT(*) as s FROM products WHERE title = ? AND category = ?", (cp['title'], cp['category'])).fetchone()['s'] if cp else 0
        conn.close()
        if not cp:
            return
        if action == "inc" and stock > 0 and new_qty > stock:
            await query.answer(f"Insufficient stock! (Available: {stock} Pcs)", show_alert=True)
            return
        txt, kb = build_product_detail_ui(cp, stock, cat_rowid, sel_qty=new_qty)
        await query.edit_message_text(txt, reply_markup=kb, parse_mode="HTML")
        return

    if data.startswith(('pbuy_', 'pquick_')):
        _, cp_id_s, cat_rowid_s, qty_s = data.split('_')
        cp_id, cat_rowid, qty = int(cp_id_s), int(cat_rowid_s), int(qty_s)
        conn = get_db()
        cp = conn.execute("SELECT id, category, title, price FROM product_catalog WHERE id = ?", (cp_id,)).fetchone()
        stock = conn.execute("SELECT COUNT(*) as s FROM products WHERE title = ? AND category = ?", (cp['title'], cp['category'])).fetchone()['s'] if cp else 0
        conn.close()
        if not cp:
            return
        is_m = (stock <= 0)
        if not is_m and qty > stock:
            await query.answer(f"Insufficient stock! (Available: {stock} Pcs)", show_alert=True)
            return
        db_u = get_or_create_user(user.id, user.first_name, username=getattr(user, "username", "") or "")
        context.user_data['buy_cat_prod_id'], context.user_data['buy_cat'], context.user_data['buy_qty'] = cp_id, cp['category'], qty
        await query.edit_message_text(build_order_summary_text(cp['title'], qty, float(cp['price']), float(db_u['balance'] or 0), category=cp['category'], is_manual=is_m), reply_markup=build_order_summary_keyboard(is_manual=is_m), parse_mode="HTML")
        return

    if data.startswith(('qty_custom_', 'mocustom_')):
        is_m, cp_id = data.startswith('mocustom_'), int(data.rsplit('_', 1)[1])
        conn = get_db()
        cp = conn.execute("SELECT id, category, title FROM product_catalog WHERE id = ?", (cp_id,)).fetchone()
        stock = conn.execute("SELECT COUNT(*) as s FROM products WHERE title = ? AND category = ?", (cp['title'], cp['category'])).fetchone()['s'] if cp else 0
        conn.close()
        if not cp:
            return
        context.user_data['buy_cat_prod_id'], context.user_data['buy_cat'] = cp_id, cp['category']
        context.user_data['state'] = 'awaiting_mo_custom_qty' if is_m else 'awaiting_custom_qty'
        await safe_delete_msg(context, query.message.chat_id, query.message.message_id)
        m = await context.bot.send_message(chat_id=user.id, text=f"{te('note')} <b>Enter quantity below:</b>\n({'Manual Order' if is_m else f'Available Stock: {stock}'})", reply_markup=InlineKeyboardMarkup([[pbtn("Cancel", icon="close", style="danger", callback_data="qty_cancel")]]), parse_mode="HTML")
        context.user_data['last_msg_id'] = m.message_id
        return

    if data == 'qty_cancel':
        context.user_data.clear()
        await query.edit_message_text(f"{te('close')} Order cancelled.", parse_mode="HTML")
        return

    if data == 'qty_confirm':
        cp_id, qty = context.user_data.get('buy_cat_prod_id'), int(context.user_data.get('buy_qty', 1) or 1)
        if not cp_id or qty <= 0:
            return
        conn = get_db()
        cursor = conn.cursor()
        extra_given = 0
        try:
            cursor.execute("BEGIN IMMEDIATE")
            cp = cursor.execute("SELECT category, title, price FROM product_catalog WHERE id = ?", (cp_id,)).fetchone()
            if not cp:
                conn.rollback()
                return
            cat_name, title, price = cp['category'], cp['title'], float(cp['price'])
            total_price = price * qty
            u_row = cursor.execute("SELECT balance FROM users WHERE user_id = ?", (user.id,)).fetchone()
            user_bal = float(u_row['balance'] or 0.0) if u_row else 0.0
            if user_bal < total_price:
                conn.rollback()
                await query.edit_message_text(f"{te('close')} <b>Insufficient balance!</b>\n\n{te('money')} Required: <code>{total_price:.2f}</code> BDT\n{te('card')} Your Balance: <code>{user_bal:.2f}</code> BDT", parse_mode="HTML")
                return
            bonus_qty = get_meta_bonus_qty(cat_name, qty)
            need_total = qty + bonus_qty
            sold_set = {r['item_hash'] for r in cursor.execute("SELECT item_hash FROM sold_stock_hashes").fetchall()}
            picked, seen_hashes, stale_ids = [], set(), []
            for item in cursor.execute("SELECT id, item_data FROM products WHERE category = ? AND title = ? ORDER BY id ASC", (cat_name, title)).fetchall():
                h = hash_stock_item(item['item_data'])
                if h in seen_hashes or h in sold_set:
                    stale_ids.append((item['id'],))
                    continue
                seen_hashes.add(h)
                picked.append((item['id'], item['item_data'], h))
                if len(picked) == need_total:
                    break
            if stale_ids:
                cursor.executemany("DELETE FROM products WHERE id = ?", stale_ids)
            if len(picked) < qty:
                conn.commit()
                await query.edit_message_text(f"{te('warn')} <b>Insufficient stock!</b>\n{te('product')} Available: <code>{len(picked)}</code> Pcs", parse_mode="HTML")
                return
            extra_given = max(0, len(picked) - qty)
            cursor.execute("UPDATE users SET balance = balance - ? WHERE user_id = ?", (total_price, user.id))
            today, batch_id = datetime.now().strftime("%Y-%m-%d %H:%M"), f"ORD{int(time.time() * 1000)}{user.id % 10000}"
            cursor.executemany("DELETE FROM products WHERE id = ?", [(pid,) for pid, _, _ in picked])
            cursor.executemany("INSERT OR IGNORE INTO sold_stock_hashes (item_hash, sold_at) VALUES (?, ?)", [(phash, today) for _, _, phash in picked])
            purchase_rows = [(user.id, title, price if idx < qty else 0.0, today, pdata, batch_id) for idx, (_, pdata, _) in enumerate(picked)]
            cursor.executemany("INSERT INTO purchases (user_id, title, price, date, item_data, batch_id) VALUES (?, ?, ?, ?, ?, ?)", purchase_rows)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        context.user_data.clear()
        bonus_txt = f"\n{te('gift')} <b>Free Bonus:</b> +<code>{extra_given}</code> Pcs (Total Delivered: <code>{qty + extra_given}</code> Pcs)" if extra_given > 0 else ""
        await query.edit_message_text(
            f"{te('party')} <b>Purchase Successful!</b>\n{BODY_LINE}\n{te('product')} <b>Product:</b> {html_lib.escape(title)}\n{te('number')} <b>Quantity:</b> <code>{qty}</code> Pcs{bonus_txt}\n{te('money')} <b>Total Paid:</b> <code>{total_price:.2f}</code> BDT\n\n<b>Choose Method</b>\nSelect a format below to receive your products:",
            reply_markup=build_delivery_buttons(batch_id=batch_id),
            parse_mode="HTML",
        )
        return

    if data == 'mo_confirm':
        cp_id, qty = context.user_data.get('buy_cat_prod_id'), int(context.user_data.get('buy_qty', 1) or 1)
        if not cp_id or qty <= 0:
            return
        conn = get_db()
        try:
            conn.execute("BEGIN IMMEDIATE")
            cp = conn.execute("SELECT category, title, price FROM product_catalog WHERE id = ?", (cp_id,)).fetchone()
            if not cp:
                conn.rollback()
                return
            total_price = float(cp['price']) * qty
            user_bal = float((conn.execute("SELECT balance FROM users WHERE user_id = ?", (user.id,)).fetchone() or {'balance': 0})['balance'] or 0.0)
            if user_bal < total_price:
                conn.rollback()
                await query.edit_message_text(f"{te('close')} <b>Insufficient balance!</b>\n\n{te('money')} Required: <code>{total_price:.2f}</code> BDT\n{te('card')} Your Balance: <code>{user_bal:.2f}</code> BDT", parse_mode="HTML")
                return
            bonus_qty = get_meta_bonus_qty(cp['category'], qty)
            now_ts = time.time()
            conn.execute("UPDATE users SET balance = balance - ? WHERE user_id = ?", (total_price, user.id))
            oid = conn.execute("INSERT INTO manual_orders (user_id, category, title, qty, unit_price, total_price, status, created_at, expires_at) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?)", (user.id, cp['category'], cp['title'], qty + bonus_qty, float(cp['price']), total_price, now_ts, now_ts + MANUAL_ORDER_TIMEOUT_SECONDS)).lastrowid
            conn.commit()
        finally:
            conn.close()
        context.user_data.clear()
        bonus_txt = f" (+{bonus_qty} Free)" if bonus_qty > 0 else ""
        await query.edit_message_text(f"{te('wait')} <b>Manual Order Placed (#MO-{oid})!</b>\n{BODY_LINE}\n{te('product')} <b>Product:</b> {html_lib.escape(cp['title'])}\n{te('number')} <b>Quantity:</b> <code>{qty}</code> Pcs{bonus_txt}\n{te('money')} <b>Paid:</b> <code>{total_price:.2f}</code> BDT\n\n{te('watch')} Delivery within 1 - 2 hours (auto-refund if unavailable).", parse_mode="HTML")
        mo_kb = InlineKeyboardMarkup([[pbtn("Deliver Product", icon="done", style="success", callback_data=f"deliver_mo_{oid}"), pbtn("Cancel & Refund", icon="close", style="danger", callback_data=f"refund_mo_{oid}")]])
        for aid in get_all_admin_ids():
            try:
                await context.bot.send_message(chat_id=aid, text=f"{te('watch')} <b>NEW MANUAL ORDER (#MO-{oid})</b>\n{BODY_LINE}\n{te('user')} Buyer: <code>{user.id}</code>\n{te('product')} {html_lib.escape(cp['title'])} ({qty}x{bonus_txt})\n{te('money')} Paid: <code>{total_price:.2f}</code> BDT", reply_markup=mo_kb, parse_mode="HTML")
            except Exception:
                pass
        return

    if is_admin(user.id) and data == 'admin_mgmt':
        conn = get_db()
        admins = [r['user_id'] for r in conn.execute("SELECT user_id FROM admins").fetchall()]
        conn.close()
        kb = [[pbtn(f"Owner: {a}", icon="king", style="primary", callback_data="noop") if a == SUPER_ADMIN_ID else pbtn(f"Delete: {a}", icon="delete", style="danger", callback_data=f"del_admin_{a}")] for a in admins] + [[pbtn("Add Admin", icon="add", style="success", callback_data="admin_add_admin_prompt")], [pbtn("Back", icon="back", style="danger", callback_data="back_admin_panel")]]
        await query.edit_message_text(f"{te('admins')} <b>ADMIN MANAGEMENT</b>", reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")
        return

    if is_admin(user.id) and data.startswith("del_admin_"):
        did = int(data.split('_')[2])
        if did != SUPER_ADMIN_ID:
            await query.edit_message_text(f"{te('warn')} Are you sure you want to remove Admin <code>{did}</code>?", reply_markup=InlineKeyboardMarkup([[pbtn("Yes, Delete", icon="done", style="danger", callback_data=f"confirm_del_admin_{did}"), pbtn("No, Cancel", icon="close", style="primary", callback_data="admin_mgmt")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data.startswith("confirm_del_admin_"):
        did = int(data.replace("confirm_del_admin_", ""))
        if did != SUPER_ADMIN_ID:
            conn = get_db()
            conn.execute("DELETE FROM admins WHERE user_id = ?", (did,))
            conn.commit()
            conn.close()
        await query.edit_message_text(f"{te('done')} Admin <code>{did}</code> removed!", reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data="admin_mgmt")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data == "admin_add_admin_prompt":
        context.user_data['state'] = 'awaiting_new_admin_id'
        await query.edit_message_text(f"{te('king')} Enter new admin <b>Telegram User ID</b>:", reply_markup=InlineKeyboardMarkup([[pbtn("Cancel", icon="close", style="danger", callback_data="admin_mgmt")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data == 'admin_fj_sys':
        st = get_setting('force_join_status')
        conn = get_db()
        chs = conn.execute("SELECT rowid, username, button_label FROM channels").fetchall()
        conn.close()
        kb = [[pbtn(f"STATUS: {st}", icon="on" if st == 'ON' else "off", style="success" if st == 'ON' else "danger", callback_data="toggle_fj_status")]] + [[pbtn(f"Delete: {c['button_label'] or c['username']}", icon="force_join", style="danger", callback_data=f"del_channelid_{c['rowid']}")] for c in chs] + [[pbtn("Add Channel", icon="add", style="success", callback_data="admin_add_channel_prompt")], [pbtn("Back", icon="back", style="danger", callback_data="back_admin_panel")]]
        await query.edit_message_text(f"{te('force_join')} <b>FORCE JOIN SYSTEM</b>", reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")
        return

    if is_admin(user.id) and data == "toggle_fj_status":
        nst = 'OFF' if get_setting('force_join_status') == 'ON' else 'ON'
        set_setting('force_join_status', nst)
        with _force_join_cache_lock:
            _force_join_cache.clear()
        conn = get_db()
        chs = conn.execute("SELECT rowid, username, button_label FROM channels").fetchall()
        conn.close()
        kb = [[pbtn(f"STATUS: {nst}", icon="on" if nst == 'ON' else "off", style="success" if nst == 'ON' else "danger", callback_data="toggle_fj_status")]] + [[pbtn(f"Delete: {c['button_label'] or c['username']}", icon="force_join", style="danger", callback_data=f"del_channelid_{c['rowid']}")] for c in chs] + [[pbtn("Add Channel", icon="add", style="success", callback_data="admin_add_channel_prompt")], [pbtn("Back", icon="back", style="danger", callback_data="back_admin_panel")]]
        await query.edit_message_text(f"{te('force_join')} <b>FORCE JOIN SYSTEM</b>", reply_markup=InlineKeyboardMarkup(kb), parse_mode="HTML")
        return

    if is_admin(user.id) and data.startswith("del_channelid_"):
        rid = int(data.replace('del_channelid_', ''))
        await query.edit_message_text(f"{te('warn')} Are you sure you want to delete this Force Join channel?", reply_markup=InlineKeyboardMarkup([[pbtn("Yes, Delete", icon="done", style="danger", callback_data=f"confirm_del_chid_{rid}"), pbtn("No, Cancel", icon="close", style="primary", callback_data="admin_fj_sys")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data.startswith("confirm_del_chid_"):
        conn = get_db()
        conn.execute("DELETE FROM channels WHERE rowid = ?", (int(data.replace("confirm_del_chid_", "")),))
        conn.commit()
        conn.close()
        with _force_join_cache_lock:
            _force_join_cache.clear()
        await query.edit_message_text(f"{te('done')} Force Join channel deleted!", reply_markup=InlineKeyboardMarkup([[pbtn("Back", icon="back", style="danger", callback_data="admin_fj_sys")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data == "admin_add_channel_prompt":
        context.user_data['state'] = 'awaiting_add_channel'
        await query.edit_message_text(f"{te('force_join')} <b>Add Force Join Channel:</b>\n\n• <code>Button Name / https://t.me/channelname</code>\n• or <code>@channelname</code>\n• Private: <code>Button Name / -1001234567890 | https://t.me/+invite</code>", reply_markup=InlineKeyboardMarkup([[pbtn("Cancel", icon="close", style="danger", callback_data="admin_fj_sys")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data == "back_admin_panel":
        await send_admin_panel(update)
        return

    if is_admin(user.id) and data == 'admin_add_prod':
        context.user_data['state'] = 'add_prod_step1_name'
        await query.edit_message_text(f"{te('product')} <b>Step 1:</b> Enter the <b>Product Name / Title</b>:", reply_markup=InlineKeyboardMarkup([[pbtn("Cancel", icon="close", style="danger", callback_data="back_admin_panel")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and data == 'admin_set_supp':
        context.user_data['state'] = 'awaiting_support_link'
        await query.edit_message_text(f"{te('chat')} Enter new <b>Support Username / Link</b> (e.g. <code>@username</code> or <code>https://t.me/username</code>):", reply_markup=InlineKeyboardMarkup([[pbtn("Cancel", icon="close", style="danger", callback_data="admin_gx_control")]]), parse_mode="HTML")
        return

    if is_admin(user.id) and (data.startswith('appdep_') or data.startswith('rejdep_')):
        is_app, dep_id = data.startswith('appdep_'), int(data.split('_')[1])
        conn = get_db()
        cursor = conn.cursor()
        ref_id, cpct, camt = 0, 10.0, 0.0
        try:
            cursor.execute("BEGIN IMMEDIATE")
            dep = cursor.execute("SELECT user_id, amount, method, status FROM deposits WHERE id = ?", (dep_id,)).fetchone()
            if not dep or dep['status'] != 'pending':
                conn.rollback()
                await query.answer("Deposit not found or already processed!", show_alert=True)
                return
            t_uid, amt, meth = dep['user_id'], dep['amount'], dep['method']
            m_emo = get_payment_method_emoji(meth)
            if is_app:
                cursor.execute("UPDATE deposits SET status = 'approved', approved_by = ?, approved_at = ? WHERE id = ?", (user.id, datetime.now(), dep_id))
                cursor.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (amt, t_uid))
                u_inf = cursor.execute("SELECT referred_by FROM users WHERE user_id = ?", (t_uid,)).fetchone()
                if u_inf and u_inf['referred_by'] > 0:
                    ref_id = int(u_inf['referred_by'])
                    ref_row = cursor.execute("SELECT value FROM settings WHERE key = 'referral_commission'").fetchone()
                    try:
                        cpct = float(ref_row['value']) if ref_row else 10.0
                    except (TypeError, ValueError):
                        cpct = 10.0
                    camt = round((amt * cpct) / 100.0, 2)
                    if camt > 0:
                        cursor.execute("UPDATE users SET balance = balance + ?, ref_earnings = ref_earnings + ? WHERE user_id = ?", (camt, camt, ref_id))
            else:
                cursor.execute("UPDATE deposits SET status = 'rejected', approved_by = ?, approved_at = ? WHERE id = ?", (user.id, datetime.now(), dep_id))
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        if is_app:
            ref_msg = ""
            if ref_id > 0 and camt > 0:
                ref_msg = f"\n{te('gift')} <i>Referrer (<code>{ref_id}</code>) earned <code>{camt:.2f}</code> BDT!</i>"
                try:
                    await context.bot.send_message(chat_id=ref_id, text=f"{te('party')} <b>Referral Bonus Received!</b>\nYour referral (<code>{t_uid}</code>) deposited, earning you <code>{camt:.2f}</code> BDT ({cpct}%)!", parse_mode="HTML")
                except Exception:
                    pass
            rtxt = f"{te('done')} <b>Approved by {html_lib.escape(str(user.first_name or 'Admin'))}!</b>\n\n{te('user')} User: <code>{t_uid}</code>\n{m_emo} {html_lib.escape(meth)} — <code>{amt:.2f}</code> BDT{ref_msg}"
            await (query.edit_message_caption(caption=rtxt, parse_mode="HTML") if query.message.photo else query.edit_message_text(rtxt, parse_mode="HTML"))
            try:
                await context.bot.send_message(chat_id=t_uid, text=f"{te('party')} <b>Your deposit has been approved!</b>\n{te('money')} Added to balance: <code>{amt:.2f}</code> BDT", parse_mode="HTML")
            except Exception:
                pass
        else:
            rtxt = f"{te('close')} <b>Rejected by {html_lib.escape(str(user.first_name or 'Admin'))}!</b>"
            await (query.edit_message_caption(caption=rtxt, parse_mode="HTML") if query.message.photo else query.edit_message_text(rtxt, parse_mode="HTML"))
            try:
                await context.bot.send_message(chat_id=t_uid, text=f"{te('close')} Your deposit was rejected. Please submit valid details.", parse_mode="HTML")
            except Exception:
                pass
        return


health_app = Flask(__name__)


@health_app.get("/")
def health_home():
    return jsonify({"status": "ok", "service": "gx-shop-bot"})


@health_app.get("/health")
def health_check():
    return jsonify({"status": "ok"})


def run_health_server():
    health_app.run(host="0.0.0.0", port=int(os.getenv("PORT", "8080")), use_reloader=False)


async def post_init(application):
    application.bot_data["expiry_task"] = asyncio.create_task(manual_order_expiry_worker(application))


async def post_stop(application):
    exp_task = application.bot_data.get("expiry_task")
    if exp_task and not exp_task.done():
        exp_task.cancel()


if __name__ == '__main__':
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN env variable is not set.")
    if SUPER_ADMIN_ID <= 0:
        raise RuntimeError("SUPER_ADMIN_ID env variable is not set.")
    init_db()
    threading.Thread(target=run_health_server, daemon=True).start()
    app = ApplicationBuilder().token(BOT_TOKEN).post_init(post_init).post_stop(post_stop).build()
    app.add_handler(CommandHandler('start', start))
    app.add_handler(MessageHandler(filters.Document.ALL, handle_document_uploads))
    app.add_handler(MessageHandler(filters.PHOTO, handle_deposit_screenshot))
    app.add_handler(MessageHandler((filters.VIDEO | filters.ANIMATION | filters.AUDIO | filters.VOICE | filters.VIDEO_NOTE | filters.Sticker.ALL) & ~filters.COMMAND, handle_broadcast_other_media))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_messages))
    app.add_handler(CallbackQueryHandler(button_callback))
    print("Bot is running.")
    app.run_polling(drop_pending_updates=True)