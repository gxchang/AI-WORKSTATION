

import json
import os
import re
import sqlite3
import stat
import time
import urllib.parse
import urllib.request
import zipfile

from flask import Blueprint, jsonify, request

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_REPO = "gxchang/AI-WORKSTATION"
_API_LATEST = "https://api.github.com/repos/%s/releases/latest" % _REPO
_CACHE_TTL = 24 * 3600



_DIRS = ("server", "assets_api", "longvideo_api", "prompts", "src", "core")
_FILES = (
    "index.html", "requirements.txt", "Dockerfile", ".dockerignore",
    ".gitattributes", "README.md", "LICENSE", ".gitignore",
    "start.bat", "start.sh", "env_probe.py", "docs/USER_GUIDE.html",
)
_DENY_TOP = ("data", "storage", "bin", "logs", ".git", "__pycache__")

_CACHE = {"ts": 0.0, "rel": None}
update_bp = Blueprint("update", __name__, url_prefix="/api/update")


def _version():
    
    try:
        with open(os.path.join(_ROOT, "core", "VERSION"), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def _vkey(v):
    
    s = str(v or "").strip()
    m = re.fullmatch(r"[vV]?(\d{14})", s)
    if m:
        d = m.group(1)
        return (int(d[0:4]), int(d[4:6]), int(d[6:8]),
                int(d[8:10]), int(d[10:12]), int(d[12:14]))
    nums = re.findall(r"\d+", s)
    if not nums:
        return ()
    head = tuple(int(x) for x in nums[:6])
    return head + (0,) * (6 - len(head))


def _fetch():
    
    now = time.time()
    if _CACHE["rel"] is not None and now - _CACHE["ts"] < _CACHE_TTL:
        return _CACHE["rel"]
    try:
        req = urllib.request.Request(_API_LATEST, headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "AI-WORKSTATION-update-check",
        })
        with urllib.request.urlopen(req, timeout=8) as r:
            obj = json.load(r)
        if not isinstance(obj, dict) or not obj.get("tag_name"):
            return None
        rel = {k: obj.get(k) or "" for k in ("tag_name", "body", "html_url", "zipball_url")}
        _CACHE["rel"], _CACHE["ts"] = rel, now
        return rel
    except Exception:
        return None


def _backup_db():
    
    src = os.path.join(_ROOT, "data", "app.db")
    if not os.path.isfile(src):
        return None
    out = os.path.join(_ROOT, "data", "backups")
    os.makedirs(out, exist_ok=True)
    dst = os.path.join(out, "app-%s.db" % time.strftime("%Y%m%d-%H%M%S"))
    con = sqlite3.connect(src)
    try:
        bak = sqlite3.connect(dst)
        try:
            con.backup(bak)
            try:
                bak.execute("PRAGMA journal_mode=DELETE")
            except sqlite3.OperationalError:
                pass
        finally:
            bak.close()
    finally:
        con.close()
    fs = sorted(f for f in os.listdir(out) if f.startswith("app-") and f.endswith(".db"))
    for f in fs[:-1]:
        try:
            os.remove(os.path.join(out, f))
        except OSError:
            pass
    return dst


def _allowed(rel):
    rel = rel.replace("\\", "/").lstrip("/")
    if not rel or ".." in rel.split("/") or rel.startswith("/"):
        return False
    top = rel.split("/")[0]
    if top in _DENY_TOP:
        return False
    return top in _DIRS or rel in _FILES


@update_bp.route("/check", methods=["GET"])
def check():
    cur = _version()
    rel = _fetch()
    has = bool(rel and _vkey(rel["tag_name"]) > _vkey(cur))
    return jsonify({
        "current": cur,
        "latest": rel["tag_name"] if rel else "",
        "notes": rel["body"] if rel else "",
        "url": rel["html_url"] if rel else "",
        "has_update": has,
        "offline": rel is None,
    })


@update_bp.route("/apply", methods=["POST"])
def apply():
    body = request.get_json(silent=True) or {}
    tag = str(body.get("tag") or "").strip()
    rel = _fetch()
    if not rel:
        return jsonify({"ok": False, "error": "无法连接版本源"}), 503
    if not tag or tag != rel["tag_name"]:
        return jsonify({"ok": False, "error": "版本不匹配"}), 400
    if not rel.get("zipball_url"):
        return jsonify({"ok": False, "error": "版本源未提供下载地址"}), 502

    zip_path = os.path.join(_ROOT, "data", "_update.zip")
    try:
        req = urllib.request.Request(rel["zipball_url"], headers={
            "User-Agent": "AI-WORKSTATION-update",
        })
        with urllib.request.urlopen(req, timeout=120) as r, open(zip_path, "wb") as f:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)

        with zipfile.ZipFile(zip_path) as z:
            entries = []
            for info in z.infolist():
                if info.is_dir():
                    continue
                parts = info.filename.replace("\\", "/").split("/")
                rel_path = "/".join(parts[1:]) if len(parts) > 1 else ""
                if not _allowed(rel_path):
                    continue
                if stat.S_ISLNK(info.external_attr >> 16):
                    return jsonify({"ok": False, "error": "包内含有符号链接，已拒绝"}), 400
                entries.append((info.filename, rel_path))

            if not entries:
                return jsonify({"ok": False, "error": "包内没有可更新的文件"}), 400

            backup = _backup_db()
            for src_name, rel_path in entries:
                dst = os.path.join(_ROOT, rel_path.replace("/", os.sep))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                tmp = dst + ".update-tmp"
                with z.open(src_name) as s, open(tmp, "wb") as d:
                    while True:
                        chunk = s.read(1 << 20)
                        if not chunk:
                            break
                        d.write(chunk)
                os.replace(tmp, dst)
    except Exception as e:
        return jsonify({"ok": False, "error": "更新失败：%s" % e}), 500
    finally:
        try:
            if os.path.exists(zip_path):
                os.remove(zip_path)
        except OSError:
            pass

    return jsonify({"ok": True, "needs_restart": True, "db_backup": os.path.basename(backup) if backup else ""})


def register_update(app):
    app.register_blueprint(update_bp)


__all__ = ["register_update", "update_bp"]
