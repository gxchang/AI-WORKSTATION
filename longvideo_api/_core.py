

import os
import io
import re
import json
import time
import base64
import sqlite3
import threading
import uuid
import shutil
import logging
import subprocess
import sys
import ipaddress
from urllib.parse import urlparse

import requests
from flask import Blueprint, request, jsonify, current_app, send_file, has_request_context

import assets_api.store as _assets_store


_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS_DIR = os.path.join(_ROOT, "storage", "assets")
os.makedirs(ASSETS_DIR, exist_ok=True)
DB_PATH = os.path.join(_ROOT, "data", "app.db")


class ShotBudgetViolation(ValueError):
    pass
os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
JOBS_DIR = os.path.join(_ROOT, "storage", "longvideo_jobs")
os.makedirs(JOBS_DIR, exist_ok=True)

AGNES_API_KEY = os.environ.get("AGNES_API_KEY", "")
AGNES_BASE_URL = os.environ.get("AGNES_BASE_URL", "https://api.agnes-ai.cn/v1").rstrip("/")
POLL_ENDPOINT = os.environ.get("POLL_ENDPOINT") or "https://api.agnes-ai.cn/agnesapi"

VIDEO_MODEL = "agnes-video-2.5-flash"
LLM_MODEL = "agnes-2.5-flash"

ALLOWED_LLM_MODELS = ("agnes-2.5-flash", "agnes-3.0-flash")






def _prov():
    
    import server.provider as _provider
    return _provider


def _cfg_key() -> str:
    return _prov().get("api_key")

def _cfg_base() -> str:
    return _prov().get("base_url")

def _cfg_poll() -> str:
    return _prov().get("poll_endpoint")

def _cfg_video_model() -> str:
    return (_cfg_video_models() or [VIDEO_MODEL])[0]

def _cfg_video_models() -> tuple:
    
    try:
        import server.video_caps as _vc
        ms, _lim = _vc.video_provider_models()
        if ms:
            return tuple(ms)
    except Exception:
        pass
    return ("agnes-video-2.5-flash", "agnes-video-2.5")

def _cfg_llm_model() -> str:
    
    try:
        import server.llm as _llm
        return _llm.default_model() or LLM_MODEL
    except Exception:
        return LLM_MODEL


def _cfg_llm_models() -> tuple:
    
    try:
        import server.llm as _llm
        return tuple(_llm.models_for() or list(ALLOWED_LLM_MODELS))
    except Exception:
        return tuple(ALLOWED_LLM_MODELS)

IMG_EXTS = {"png", "jpg", "jpeg", "webp", "bmp", "gif"}
AUD_EXTS = {"mp3", "wav", "m4a", "aac", "ogg", "flac"}
ALLOWED = IMG_EXTS | AUD_EXTS


MAX_REF_IMAGES = 5


MAX_REF_AUDIOS = 3






VISUAL_MATCH_DEFAULT = True


SEG_GAP_SEC = 65



_GAP_MAX_SEC = 900

_MODEL_GAP_BASE = {"agnes-video-2.5-flash": SEG_GAP_SEC, "agnes-video-2.5": SEG_GAP_SEC}

MAX_SEG_SEC = 12
MIN_SEG_SEC = 4


_MODEL_SEC_BOUNDS = {"agnes-video-2.5-flash": (4, 12), "agnes-video-2.5": (4, 12)}


def _seg_bounds(model=None):
    
    m = model or _cfg_video_model()
    try:
        from server.video_caps import model_limits as _ml
        lim = _ml(m) or {}
        if lim.get("min_seconds") and lim.get("max_seconds"):
            return int(lim["min_seconds"]), int(lim["max_seconds"])
    except Exception:
        pass
    return _MODEL_SEC_BOUNDS.get(m, (MIN_SEG_SEC, MAX_SEG_SEC))


def _submit_gap_base(model=None):
    
    m = model or _cfg_video_model()
    try:
        from server.video_caps import model_limits as _ml
        lim = _ml(m) or {}
        if lim.get("submit_gap_base"):
            return int(lim["submit_gap_base"])
    except Exception:
        pass
    return _MODEL_GAP_BASE.get(m, SEG_GAP_SEC)


def _job_cancelled(job_id):
    
    try:
        c = _db()
        try:
            r = c.execute("SELECT status FROM lv_jobs WHERE id=?", (job_id,)).fetchone()
            return bool(r and r["status"] == "cancelled")
        finally:
            c.close()
    except Exception:
        return False


def _cancelable_sleep(job_id, seconds, step=2.0):
    
    deadline = time.time() + max(0.0, seconds)
    while True:
        if _job_cancelled(job_id):
            return True
        remain = deadline - time.time()
        if remain <= 0:
            return False
        time.sleep(min(step, remain))


def _ref_caps(model=None):
    
    from server.video_caps import ref_caps as _rc
    return _rc(model or _cfg_video_model())


def _ref_budget(model=None):
    
    model = model or _cfg_video_model()
    img_cap, aud_cap = _ref_caps(model)




    tail_slot = True
    try:
        try:
            from . import providers as _lvprov
        except Exception:
            import importlib as _il
            _lvprov = _il.import_module("longvideo_api.providers")
        tail_slot = not bool(getattr(_lvprov.get_submitter(model),
                                     "supports_native_multi_segment", False))
    except Exception:
        pass
    return int(img_cap), int(aud_cap), tail_slot


def _ref_count(images, audio, model=None):
    
    _, _, tail_slot = _ref_budget(model)
    n_img = 0
    for x in (images or []):
        if not x:
            continue
        if not tail_slot and str(x) == "tail":
            continue
        n_img += 1
    return n_img, len([x for x in (audio or []) if x])


def _ref_overflow(images, audio, model=None):
    
    img_cap, aud_cap, _ = _ref_budget(model)
    n_img, n_aud = _ref_count(images, audio, model)
    bad = []
    if n_img > img_cap:
        bad.append("参考图 %d 张（上限 %d）" % (n_img, img_cap))
    if n_aud > aud_cap:
        bad.append("参考音频 %d 段（上限 %d）" % (n_aud, aud_cap))
    return "、".join(bad) if bad else None


def _shot_budget_gate(shots, model):
    
    if not isinstance(shots, list):
        return None
    _lo, _hi = _seg_bounds(model)
    bad = []
    for _i, _s in enumerate(shots, start=1):
        if not isinstance(_s, dict):
            continue
        _tag = "第 %s 组" % (_s.get("shot_no") or _i)
        _why = _ref_overflow(_s.get("images"), _s.get("audio"), model)
        if _why:
            bad.append("%s：%s" % (_tag, _why))
        _raw = _s.get("estimated_seconds")
        if _raw is not None:
            try:
                _sec = int(_raw)
            except (TypeError, ValueError):
                _sec = None
            if _sec is not None and not (_lo <= _sec <= _hi):
                bad.append("%s：时长 %s 秒越界（本模型 %s–%s 秒）" % (_tag, _sec, _lo, _hi))
    for _gi, _unit in enumerate(_group_units(shots, model), 1):
        _why = _unit_budget_error(_unit, model)
        if _why:
            _nos = "、".join(str(_s.get("shot_no") or "?") for _s in _unit)
            bad.append("第 %d 批（组 %s，一条续接链）：%s" % (_gi, _nos, _why))
    if not bad:
        return None
    _more = "（共 %d 条，此处列出前 %d 条）" % (len(bad), 6) if len(bad) > 6 else ""
    return (
        "分镜超出所选模型上限，未落库：%s%s。上限取自模型（%s）的能力表：参考图 / 音频"
        "按本次提交实际素材数计（串行续接组的尾帧占位占 1 张、H3 由远端帧接力不计），"
        "单组时长按该模型的区间。**一条续接链（链首组 + 其后续接组）整链一起提交**，"
        "超限时请重新生成分镜或改选模型。"
        % ("；".join(bad[:6]), _more, model or _cfg_video_model()))


def _unit_refs(unit):
    
    imgs, auds = [], []
    for s in unit:
        if not isinstance(s, dict):
            continue
        _iu = s.get("images_urls") or []
        for i, nm in enumerate(s.get("images") or []):
            if not nm or str(nm) == "tail":
                continue
            k = _iu[i] if i < len(_iu) and _iu[i] else nm
            if k not in imgs:
                imgs.append(k)
        _au = s.get("audio_urls") or []
        for i, lb in enumerate(s.get("audio") or []):
            if not lb:
                continue
            k = _au[i] if i < len(_au) and _au[i] else lb
            if k not in auds:
                auds.append(k)
    return imgs, auds


def _group_units(shots, model=None):
    
    if not isinstance(shots, list) or not shots:
        return []
    _items = [s for s in shots if isinstance(s, dict)]
    if _ref_budget(model)[2]:
        return [[s] for s in _items]
    units, cur = [], []
    for s in _items:
        if cur and not s.get("is_continuation"):
            units.append(cur)
            cur = []
        cur.append(s)
    if cur:
        units.append(cur)
    return units


def _assign_group_no(shots, model=None):
    
    if not isinstance(shots, list):
        return shots
    if _ref_budget(model)[2]:
        for i, s in enumerate(shots, 1):
            if isinstance(s, dict):
                s["group_no"] = i
        return shots
    g = 0
    for s in shots:
        if not isinstance(s, dict):
            continue
        if g == 0 or not s.get("is_continuation"):
            g += 1
        s["group_no"] = g
    return shots


def _unit_budget_error(unit, model):
    
    img_cap, aud_cap, tail_slot = _ref_budget(model)
    if tail_slot:
        return None
    imgs, auds = _unit_refs(unit)
    bad = []
    if len(imgs) > img_cap:
        bad.append("整组参考图去重并集 %d 张（上限 %d）" % (len(imgs), img_cap))
    if len(auds) > aud_cap:
        bad.append("整组参考音频去重并集 %d 段（上限 %d）" % (len(auds), aud_cap))
    return "、".join(bad) if bad else None


def _stored_model(gen_params_json):
    
    try:
        gp = json.loads(gen_params_json or "{}")
    except (TypeError, ValueError):
        gp = {}
    return _norm_gen_params(gp if isinstance(gp, dict) else {}).get("model")






from core import media_tools as _mt


def _ffmpeg():
    return _mt.resolve("ffmpeg")


def _ffprobe():
    return _mt.resolve("ffprobe")




_mt.log_status()


def _concat_final(out_dir, ordered):
    
    final = os.path.join(out_dir, "final.mp4")
    if not ordered:
        return False
    if len(ordered) == 1:

        try:
            shutil.copyfile(ordered[0], final)
            return os.path.getsize(final) > 0
        except Exception:
            return False
    list_file = os.path.join(out_dir, "concat.txt")
    try:
        with open(list_file, "w", encoding="utf-8") as f:
            for p in ordered:
                f.write(f"file '{p}'\n")
    except Exception:
        return False
    ff = _ffmpeg()
    if not ff:
        return False
    try:
        r = subprocess.run([ff, "-y", "-f", "concat", "-safe", "0", "-i", list_file,
                            "-c", "copy", final],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300)
    except Exception:
        return False
    ok = (r.returncode == 0 and os.path.exists(final) and os.path.getsize(final) > 0)
    if not ok and os.path.exists(final):
        try:
            os.remove(final)
        except Exception:
            pass
    return ok


def _concat_and_register(job_id, out_dir, ordered):
    
    if not _concat_final(out_dir, ordered):
        return None
    _register_final_asset(job_id)
    return f"/api/jobs/{job_id}/final.mp4"


def _probe_duration(path):
    
    fp = _ffprobe() or _ffmpeg()
    if not fp or not os.path.exists(path):
        return None
    try:
        if "ffprobe" in os.path.basename(fp).lower():
            out = subprocess.run(
                [fp, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=60,
            )
            v = out.stdout.decode().strip()
            if v and v.replace(".", "", 1).replace("-", "", 1).isdigit():
                return float(v)

        out = subprocess.run(
            [fp, "-v", "info", "-hide_banner", "-i", path, "-f", "null", "-"],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=60,
        )
        m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", out.stderr.decode(errors="ignore"))
        if m:
            h, mi, se = m.groups()
            return int(h) * 3600 + int(mi) * 60 + float(se)
    except Exception:
        return None
    return None


def _db():


    con = _assets_store.connect()
    _assets_store.ensure_assets_table(con)
    con.execute(
        """CREATE TABLE IF NOT EXISTS lv_jobs(
            id TEXT PRIMARY KEY,
            script TEXT,
            status TEXT,
            segment_count INTEGER,
            final_url TEXT,
            error TEXT,
            created_at REAL,
            updated_at REAL
        )"""
    )
    con.execute(
        """CREATE TABLE IF NOT EXISTS lv_segments(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            job_id TEXT NOT NULL,
            seg_no INTEGER NOT NULL,
            shot_no INTEGER,
            is_continuation INTEGER,
            prompt TEXT,
            seconds INTEGER,
            images_keys TEXT,
            images_urls TEXT,
            audio_urls TEXT,
            status TEXT,
            video_id TEXT,
            video_url TEXT,
            local_path TEXT,
            tail_frame TEXT,
            error TEXT,
            created_at REAL,
            updated_at REAL
        )"""
    )


    try:
        con.execute("ALTER TABLE lv_segments ADD COLUMN mode TEXT")
    except sqlite3.OperationalError:
        pass

    for sql in (
        "ALTER TABLE lv_jobs ADD COLUMN stage TEXT",
        "ALTER TABLE lv_jobs ADD COLUMN assets_json TEXT",
        "ALTER TABLE lv_jobs ADD COLUMN shots_json TEXT",
    ):
        try:
            con.execute(sql)
        except sqlite3.OperationalError:
            pass

    try:
        con.execute("ALTER TABLE lv_segments ADD COLUMN real_seconds REAL")
    except sqlite3.OperationalError:
        pass


    try:
        con.execute("ALTER TABLE lv_jobs ADD COLUMN gen_params_json TEXT")
    except sqlite3.OperationalError:
        pass


    try:
        con.execute("ALTER TABLE lv_jobs ADD COLUMN name TEXT")
    except sqlite3.OperationalError:
        pass




    try:
        con.execute("ALTER TABLE lv_jobs ADD COLUMN session_id TEXT")
    except sqlite3.OperationalError:
        pass

    for sql in (
        "ALTER TABLE lv_segments ADD COLUMN aspect_ratio TEXT",
        "ALTER TABLE lv_segments ADD COLUMN resolution TEXT",
    ):
        try:
            con.execute(sql)
        except sqlite3.OperationalError:
            pass


    try:
        con.execute("ALTER TABLE lv_segments ADD COLUMN audio TEXT")
    except sqlite3.OperationalError:
        pass

    try:
        con.execute("ALTER TABLE lv_segments ADD COLUMN started_at REAL")
    except sqlite3.OperationalError:
        pass



    try:
        con.execute("ALTER TABLE lv_segments ADD COLUMN finished_at REAL")
    except sqlite3.OperationalError:
        pass






    try:
        con.execute("ALTER TABLE lv_segments ADD COLUMN run_started_at REAL")
    except sqlite3.OperationalError:
        pass



    try:
        con.execute("ALTER TABLE lv_segments ADD COLUMN prompt_history TEXT")
    except sqlite3.OperationalError:
        pass



    try:
        con.execute("ALTER TABLE lv_jobs ADD COLUMN shots_history TEXT")
    except sqlite3.OperationalError:
        pass


    try:
        con.execute("ALTER TABLE lv_jobs ADD COLUMN current_shot_ver INTEGER DEFAULT -1")
    except sqlite3.OperationalError:
        pass


    try:
        con.execute("ALTER TABLE lv_jobs ADD COLUMN sb_mode TEXT DEFAULT 'smart'")
    except sqlite3.OperationalError:
        pass


    for sql in (
        "ALTER TABLE lv_jobs ADD COLUMN instance_tier TEXT",
        "ALTER TABLE lv_jobs ADD COLUMN accel TEXT",
        "ALTER TABLE lv_jobs ADD COLUMN quality_tier TEXT",
        "ALTER TABLE lv_segments ADD COLUMN post_refine TEXT",
        "ALTER TABLE lv_segments ADD COLUMN post_face TEXT",
        "ALTER TABLE lv_segments ADD COLUMN group_id TEXT",




        "ALTER TABLE lv_segments ADD COLUMN model TEXT",
    ):
        try:
            con.execute(sql)
        except sqlite3.OperationalError:
            pass







    for sql in (
        "ALTER TABLE lv_segments ADD COLUMN phase TEXT",
        "ALTER TABLE lv_segments ADD COLUMN phase_attempt INTEGER DEFAULT 0",
        "ALTER TABLE lv_jobs ADD COLUMN phase_detail TEXT",
    ):
        try:
            con.execute(sql)
        except sqlite3.OperationalError:
            pass







    for sql in (
        "ALTER TABLE lv_jobs ADD COLUMN started_at REAL",
        "ALTER TABLE lv_jobs ADD COLUMN finished_at REAL",
    ):
        try:
            con.execute(sql)
        except sqlite3.OperationalError:
            pass
    return con







_ASSET_TASK_FIELDS = ("label", "kind", "owner", "posture")


def _pack_assets(assets):
    
    out = []
    for a in assets or []:
        if isinstance(a, dict):
            n = a.get("name") or a.get("path")
        else:
            n = a
        n = str(n or "").strip()
        if not n:
            continue
        rec = {"name": n}
        if isinstance(a, dict):
            for k in _ASSET_TASK_FIELDS:
                v = a.get(k)
                if isinstance(v, str) and v.strip():
                    rec[k] = v.strip()
                elif isinstance(v, (int, float)):
                    rec[k] = v
        out.append(rec)
    return out


def _attach_appearance(items):
    
    if not items:
        return items
    con = _db()
    try:
        rows = con.execute(
            "SELECT name, url, appearance, job_id, type FROM assets").fetchall()
        ap_map = {r["name"]: (r["appearance"] or "") for r in rows}
        owner_map = {r["name"]: r["job_id"] for r in rows}
        type_map = {r["name"]: r["type"] for r in rows}
        url_map = {r["name"]: (r["url"] or "") for r in rows}
    finally:
        con.close()
    for it in items:
        n = it.get("name")
        it["appearance"] = ap_map.get(n) or ""

        it["job_id"] = owner_map.get(n)
        it["url"] = url_map.get(n) or it.get("url") or ""



        it["type"] = type_map.get(n) or it.get("type") or "image"
    return items





def _mime_of(name: str) -> str:
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext in ("jpg", "jpeg"):
        return "image/jpeg"
    if ext == "png":
        return "image/png"
    if ext == "webp":
        return "image/webp"
    if ext == "bmp":
        return "image/bmp"
    if ext == "gif":
        return "image/gif"
    if ext == "mp3":
        return "audio/mpeg"
    if ext == "wav":
        return "audio/wav"
    if ext == "m4a":
        return "audio/mp4"
    if ext == "aac":
        return "audio/aac"
    if ext == "ogg":
        return "audio/ogg"
    if ext == "flac":
        return "audio/flac"
    return "application/octet-stream"


_PM_MEDIA = None


def _media_helper():
    
    global _PM_MEDIA
    if _PM_MEDIA is None:
        mod = sys.modules.get("server.payload_media")
        if mod is None:
            import importlib.util as _ilu
            _spec = _ilu.spec_from_file_location(
                "_payload_media_ext", os.path.join(_ROOT, "server", "payload_media.py"))
            mod = _ilu.module_from_spec(_spec)
            _spec.loader.exec_module(mod)
        _PM_MEDIA = mod
    return _PM_MEDIA


def _local_asset_path(url: str) -> str:
    
    if not url or not isinstance(url, str):
        return ""
    try:
        return _media_helper().asset_local_path(url, ASSETS_DIR) or ""
    except Exception:

        if not url.startswith("/assets/"):
            return ""
        p = os.path.join(ASSETS_DIR, os.path.basename(url))
        return p if os.path.exists(p) else ""


def _unreachable_for_upstream(url: str) -> bool:
    
    if not url or not isinstance(url, str) or not url.startswith(("http://", "https://")):
        return False
    try:
        host = (urlparse(url).hostname or "").strip().lower()
    except ValueError:
        return False
    if not host:
        return False
    if host in ("localhost", "127.0.0.1", "0.0.0.0", "::1", "host.docker.internal"):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_private or ip.is_link_local or ip.is_unspecified


def _local_to_b64(url: str, max_side: int = None) -> str:
    
    p = _local_asset_path(url)
    if not p:
        return url

    if not max_side:
        with open(p, "rb") as f:
            b = f.read()
        return f"data:{_mime_of(p)};base64," + base64.b64encode(b).decode("ascii")

    try:
        from PIL import Image
        import io
        im = Image.open(p)
        if im.mode in ("RGBA", "P", "LA"):
            im = im.convert("RGB")
        if max(im.size) > max_side:
            scale = max_side / max(im.size)
            im = im.resize((int(im.size[0] * scale), int(im.size[1] * scale)), Image.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=82)
        b = buf.getvalue()
        return "data:image/jpeg;base64," + base64.b64encode(b).decode("ascii")
    except Exception:

        with open(p, "rb") as f:
            b = f.read()
        return f"data:{_mime_of(p)};base64," + base64.b64encode(b).decode("ascii")














INJECT_ABSTRACT_DIMENSIONS = False


def _appearance_to_spec(text, source="registry", label="", kind=""):
    
    return _assets_store._appearance_to_spec(text, source=source, label=label, kind=kind)


def _spec_to_appearance(spec):
    if isinstance(spec, str):
        return spec
    return json.dumps(spec, ensure_ascii=False)


def _appearance_display(ap):
    
    if not ap:
        return ""
    s = ap.strip()
    if s.startswith("{"):
        try:
            obj = json.loads(s)
            if isinstance(obj, dict):
                raw = (obj.get("raw") or "").strip()
                if raw:
                    return raw
                return json.dumps(obj.get("concrete", {}), ensure_ascii=False)
        except Exception:
            pass
    return ap


def _robust_json_loads(text, default=None):
    
    if not text or not isinstance(text, str):
        return default
    s = text.strip()

    try:
        return json.loads(s)
    except Exception:
        pass

    if s.startswith("```"):
        s = re.sub(r'^```[a-zA-Z]*', '', s).strip()
        s = s.rstrip("`").strip()
    s = s.lstrip("\ufeff")
    try:
        return json.loads(s)
    except Exception:
        pass



    fixed = _fix_bare_quotes(s)
    if fixed != s:
        try:
            return json.loads(fixed)
        except Exception:
            s = fixed

    s2 = _escape_raw_control(s)
    if s2 != s:
        try:
            return json.loads(s2)
        except Exception:
            s = s2

    s3 = re.sub(r',\s*([}\]])', r'\1', s)
    if s3 != s:
        try:
            return json.loads(s3)
        except Exception:
            pass
    return default


def _repair_truncated_json(s):
    
    text = (s or "").rstrip()
    if not text:
        return text

    in_str, esc = False, False
    for ch in text:
        if esc:
            esc = False
            continue
        if ch == '\\':
            esc = True
            continue
        if ch == '"':
            in_str = not in_str
    if in_str:
        text += '"'

    opens = []
    instr, escp = False, False
    for ch in text:
        if escp:
            escp = False
            continue
        if ch == '\\':
            escp = True
            continue
        if ch == '"':
            instr = not instr
            continue
        if instr:
            continue
        if ch == '{':
            opens.append('{')
        elif ch == '[':
            opens.append('[')
        elif ch == '}':
            if opens and opens[-1] == '{':
                opens.pop()
        elif ch == ']':
            if opens and opens[-1] == '[':
                opens.pop()
    close_map = {'{': '}', '[': ']'}
    return text + ''.join(close_map[o] for o in reversed(opens))


def _normalize_shots_structure(shots):
    
    out = []
    for s in (shots if isinstance(shots, list) else []):
        if not isinstance(s, dict):
            continue
        sc = s.get("scene")
        if not isinstance(sc, dict):
            if isinstance(sc, str):
                s["scene"] = {"text": sc.strip()} if sc.strip() else {}
            elif isinstance(sc, (list, tuple)):
                txt = "，".join(str(x).strip() for x in sc
                               if isinstance(x, str) and str(x).strip())
                s["scene"] = {"text": txt} if txt else {}
            else:
                s["scene"] = {}
        for key in ("images", "audio", "sfx"):
            v = s.get(key)
            s[key] = ([x for x in v if isinstance(x, str)]
                      if isinstance(v, (list, tuple)) else [])
        for key in ("characters", "dialogue"):
            v = s.get(key)
            s[key] = ([x for x in v if isinstance(x, dict)]
                      if isinstance(v, (list, tuple)) else [])
        out.append(s)
    return out


def _recover_shots_array(value):
    
    if isinstance(value, list):
        return value
    if not isinstance(value, str):
        return []
    s = value.strip()
    if not s:
        return []
    parsed = _robust_json_loads(s, None)
    if isinstance(parsed, list) and parsed:
        return parsed

    start = s.find('[')
    if start == -1:
        return []
    depth, end = 0, -1
    for i in range(start, len(s)):
        ch = s[i]
        if ch == '[':
            depth += 1
        elif ch == ']':
            depth -= 1
            if depth == 0:
                end = i
                break
    block = s[start:end + 1] if end != -1 else s[start:]
    parsed = _robust_json_loads(block, None)
    if isinstance(parsed, list) and parsed:
        return parsed

    repaired = _repair_truncated_json(block)
    if repaired != block:
        parsed = _robust_json_loads(repaired, None)
        if isinstance(parsed, list) and parsed:
            return parsed
    return []


def _explicitly_anchored(prompt, name, name_labels):
    
    cset = set(name_labels.get(name, set()))
    cset.add(name)
    for cs in cset:
        if cs and re.search(r'图\s*\d+\s*的\s*' + re.escape(cs), prompt):
            return True
    return False


def _fix_bare_quotes(s):
    
    out = []
    in_str = False
    esc = False
    i = 0
    n = len(s)
    replace_count = 0
    while i < n:
        c = s[i]
        if esc:
            out.append(c)
            esc = False
            i += 1
            continue
        if c == "\\":
            out.append(c)
            esc = True
            i += 1
            continue
        if c == '"':
            if not in_str:
                in_str = True
                out.append(c)
            else:

                j = i + 1
                while j < n and s[j] in " \t\r\n":
                    j += 1
                nxt = s[j] if j < n else ""
                if nxt in (":", ",", "}", "]"):
                    in_str = False
                    out.append(c)
                else:
                    out.append("\u201c")
                    replace_count += 1
            i += 1
            continue
        out.append(c)
        i += 1
    if replace_count:
        print(f"[OPT-诊断] _fix_bare_quotes 替换裸引号 {replace_count} 处", flush=True)
    return "".join(out)


def _escape_raw_control(s):
    
    out = []
    in_str = False
    esc = False
    changed = False
    for c in s:
        if esc:
            out.append(c)
            esc = False
            continue
        if c == "\\":
            out.append(c)
            esc = True
            continue
        if c == '"':
            in_str = not in_str
            out.append(c)
            continue
        if in_str and c in "\n\r\t":
            out.append({"\n": "\\n", "\r": "\\r", "\t": "\\t"}[c])
            changed = True
            continue
        out.append(c)
    return "".join(out) if changed else s







_RECOGNITION_SPEC = {
    "character": {
        "role": "你是严谨的角色设定识别助手，只描述真实看到的视觉信息，不脑补。",
        "user": (
            "请严格按视觉识别，用中文逐条列出该角色{who}的：\n"
            "1) 姿态（拟人直立 / 四足行走，二选一并明确）；\n"
            "2) 外形（毛色、品种特征、体型）；\n"
            "3) 服装（头部配饰的颜色与款式、上装、下装、鞋袜、其他配饰）。\n"
            "只写你真正看到的，不要推测。"
        ),
        "field_label": "外观",
    },
    "scene": {
        "role": "你是严谨的场景设定识别助手，只描述真实看到的视觉信息，不脑补。",
        "user": (
            "请严格按视觉识别，用中文描述该场景/环境{who}的：\n"
            "1) 地点与空间（室内/室外、建筑类型、街道/院落/房间）；\n"
            "2) 建筑与陈设（墙面、门窗、可辨识物体、堆叠物）；\n"
            "3) 植被与自然（树、花、地面材质）；\n"
            "4) 光照与时段（白天/黄昏/夜晚、光源方向）；\n"
            "5) 色调与氛围（整体色彩倾向、情绪）；\n"
            "6) 天气（晴/雨/雾/雪/阴）。\n"
            "7) 空间布局：必须用「方位=内容」列出画面构图（方位仅用 左/右/前/中/后/上/下/远景/中景/近景），"
            "例如「左侧=窗台，右侧=堆纸箱，中景=巷子深处，前景=自行车道」；若画面无明确方位结构，写「整体=一处<简要空间描述>」。\n"
            "只写你真正看到的，不要推测。"
        ),
        "field_label": "场景描述",
    },
    "prop": {
        "role": "你是严谨的道具设定识别助手，只描述真实看到的视觉信息，不脑补。",
        "user": (
            "请严格按视觉识别，用中文描述该道具{who}的：\n"
            "1) 类别与功能；\n"
            "2) 外形与材质；\n"
            "3) 尺寸与显著特征；\n"
            "4) 风格与年代感。\n"
            "只写你真正看到的，不要推测。"
        ),
        "field_label": "道具",
    },
}
_DEFAULT_RECOGNITION_KIND = "character"


def _spec_kind(ap):
    
    if not ap or not str(ap).strip().startswith("{"):
        return ""
    try:
        obj = json.loads(ap)
        if isinstance(obj, dict):
            return (obj.get("kind") or "").strip()
    except Exception:
        pass
    return ""


def _recognize_visual(url: str, label: str = "", kind: str = "character", llm_model: str = LLM_MODEL) -> str:
    
    spec = _RECOGNITION_SPEC.get(kind) or _RECOGNITION_SPEC[_DEFAULT_RECOGNITION_KIND]
    if not url or not url.startswith("/assets/"):
        return ""

    import server.llm as _llm
    if not _llm.caps("storyboard", "vision"):
        print("[OPT-诊断] 识图跳过：当前分镜引擎未声明图片识别能力", flush=True)
        return ""
    b64 = _local_to_b64(url, max_side=1024)
    if b64 == url:
        return ""
    who = f"（{spec['field_label']}：{label}）" if label else ""
    payload = {
        "model": llm_model,
        "messages": [
            {"role": "system", "content": spec["role"]},
            {"role": "user", "content": [
                {"type": "text", "text": spec["user"].format(who=who)},
                {"type": "image_url", "image_url": {"url": b64}},
            ]},
        ],
        "temperature": 0.2,
    }
    last = ""




    for _attempt in range(3):
        try:
            r = _llm.chat("storyboard", messages=payload["messages"], model=llm_model,
                          temperature=0.2, timeout=120)
            if r.status_code == 200:
                data = r.json()
                return _spec_to_appearance(_appearance_to_spec(
                    (data["choices"][0]["message"].get("content") or "").strip(),
                    source="registry", label=label, kind=kind))
            if r.status_code == 429:
                time.sleep(5 * (_attempt + 1))
                continue
            return ""
        except Exception:
            time.sleep(2)
            continue
    return last









_OPT_PROGRESS = {}
_OPT_PROGRESS_LOCK = threading.Lock()
_OPT_PROGRESS_TTL = 900


def _opt_progress_set(req_id, stage, detail=None):
    if not req_id:
        return
    with _OPT_PROGRESS_LOCK:
        _OPT_PROGRESS[str(req_id)] = {"stage": stage, "detail": detail or {}, "ts": time.time()}

        if len(_OPT_PROGRESS) > 128:
            _now = time.time()
            for _k in list(_OPT_PROGRESS):
                if _now - _OPT_PROGRESS[_k].get("ts", 0) > _OPT_PROGRESS_TTL:
                    _OPT_PROGRESS.pop(_k, None)


def _opt_progress_get(req_id):
    with _OPT_PROGRESS_LOCK:
        _v = _OPT_PROGRESS.get(str(req_id or ""))
        return dict(_v) if _v else None


def _clear_tail_frames(job_id):
    
    con = _db()
    try:
        con.execute(
            "UPDATE lv_segments SET tail_frame=NULL WHERE job_id=? AND tail_frame IS NOT NULL",
            (job_id,),
        )
        con.commit()
    except Exception as e:
        logging.getLogger(__name__).warning("清空 tail_frame 失败 %s: %s", job_id, e)
    finally:
        con.close()



def _rel_to_root(p):
    
    if not p:
        return ""
    try:
        rel = os.path.relpath(os.path.abspath(str(p)), _ROOT)
    except (ValueError, OSError):
        return str(p)
    return rel.replace(os.sep, "/")


def _seg_path(p):
    
    if not p:
        return ""
    s = str(p)
    return s if os.path.isabs(s) else os.path.join(_ROOT, s.replace("/", os.sep))


def _norm_asset_url(u):
    
    s = str(u or "").strip()
    if not s:
        return s
    if s.startswith("/") or s.startswith("data:") or s.startswith("http://") or s.startswith("https://"):
        return s
    return "/assets/" + s


def _extract_tail_frame(mp4_path: str) -> str:
    
    ff = _ffmpeg()
    if not ff or not os.path.exists(mp4_path):
        return ""
    tmp = mp4_path + ".tail.png"
    try:
        subprocess.run(
            [ff, "-y", "-sseof", "-0.3", "-i", mp4_path, "-frames:v", "1", tmp],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60,
        )
        if not os.path.exists(tmp):
            return ""
        with open(tmp, "rb") as f:
            b = f.read()
        return "data:image/png;base64," + base64.b64encode(b).decode("ascii")
    except Exception:
        return ""
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except Exception:
                pass


def _load_registry_rows(job_id=None):
    
    con = _db()
    try:
        if not job_id:

            return []

        job = con.execute("SELECT assets_json FROM lv_jobs WHERE id=?", (job_id,)).fetchone()
        names, local = [], {}
        if job and job["assets_json"]:
            try:
                assets = json.loads(job["assets_json"])
            except Exception:
                assets = []
            for a in assets:

                if isinstance(a, dict):
                    n = a.get("name") or a.get("path")
                else:
                    n = a
                if n:
                    names.append(n)
                    if isinstance(a, dict):
                        local[n] = a
        if not names:
            return []


        placeholders = ",".join("?" * len(names))

        rows = con.execute(
            f"SELECT a.name,a.url,a.type,a.label,a.kind,"
            f"COALESCE(s.name, a.owner) AS owner,a.posture,a.appearance FROM assets a "
            f"LEFT JOIN subjects s ON s.id = a.subject_id "
            f"WHERE a.name IN ({placeholders})",
            names,
        ).fetchall()



        out = []
        for r in rows:
            d = dict(r)
            la = local.get(d["name"]) or {}
            for k in ("label", "kind", "owner", "posture"):
                v = la.get(k)
                if isinstance(v, str) and v.strip():
                    d[k] = v
            out.append(d)
        return out
    finally:
        con.close()








def _allowed_models():
    
    return list(_cfg_video_models())


def _is_ark_model(model):
    
    if not model:
        return False
    try:
        import server.ark_provider as _ark
        return _ark.is_video_model(model)
    except Exception:
        return False


def _is_wan_model(model):
    
    if not model:
        return False
    try:
        import server.wan_provider as _wan
        return _wan.is_video_model(model)
    except Exception:
        return False


def _is_sand_model(model):
    
    if not model:
        return False
    try:
        import server.sand_provider as _sand
        return _sand.is_video_model(model)
    except Exception:
        return False

_ALLOWED_ASPECTS = ("16:9", "9:16", "1:1", "4:3", "3:4", "21:9")



_ALLOWED_RESOLUTIONS_ALL = ("720P", "1080P", "1K", "2K")
_ALLOWED_RESOLUTIONS_FLASH = ("720P",)


def _allowed_resolutions(model):
    
    try:
        from server.video_caps import model_limits as _ml
        lim = _ml(model) or {}
        if isinstance(lim.get("sizes"), (list, tuple)) and lim["sizes"]:
            return list(lim["sizes"])
    except Exception:
        pass
    if "flash" in (model or ""):
        return _ALLOWED_RESOLUTIONS_FLASH
    return _ALLOWED_RESOLUTIONS_ALL


def _allowed_aspects(model, resolution=None):
    
    try:
        from server.video_caps import model_limits as _ml
        lim = _ml(model) or {}
        for _k in ("ratios", "aspect_ratios"):
            v = lim.get(_k)
            if isinstance(v, (list, tuple)) and v:
                only = lim.get("ratio_only_at") or {}
                if isinstance(only, dict) and only and resolution:
                    _rsv = str(resolution).strip().lower()
                    _f = [a for a in v
                          if not str(only.get(a) or "").strip().lower()
                          or str(only.get(a) or "").strip().lower() == _rsv]
                    if _f:
                        return list(_f)
                return list(v)
    except Exception:
        pass
    return list(_ALLOWED_ASPECTS)


def _norm_gen_params(raw):
    
    if not isinstance(raw, dict):
        raw = {}
    _pool = _allowed_models()
    _stored_model = str(raw.get("model") or "").strip()



    _model_kept = bool(_stored_model) and _stored_model in _pool
    model = _stored_model if _model_kept else (_pool[0] if _pool else "agnes-video-2.5-flash")
    _res = _allowed_resolutions(model)
    _rsv = raw.get("resolution") if raw.get("resolution") in _res else (_res[0] if _res else "720P")
    _ars = _allowed_aspects(model, _rsv)


    try:
        from server.video_caps import model_limits as _ml
        _ar_def = str((_ml(model) or {}).get("default_aspect_ratio") or "").strip()
    except Exception:
        _ar_def = ""
    if _ar_def not in _ars:
        _ar_def = "16:9" if "16:9" in _ars else (_ars[0] if _ars else "16:9")
    out = {
        "model": model,
        "aspect_ratio": raw.get("aspect_ratio") if raw.get("aspect_ratio") in _ars else _ar_def,
        "resolution": _rsv,
    }
    if isinstance(raw.get("style"), str) and raw.get("style").strip():
        out["style"] = raw["style"].strip()[:40]


    _seed = raw.get("seed")
    if _seed is not None and _seed != "":
        try:
            out["seed"] = max(0, int(_seed))
        except (TypeError, ValueError):
            pass







    _sw_keep = _model_kept
    for _ck in (("prompt_enhance", "sound") if _sw_keep else ()):
        if _ck not in raw or raw.get(_ck) is None:
            continue
        _v = raw.get(_ck)
        if isinstance(_v, str):
            _lv = _v.strip().lower()
            if _lv in ("true", "1", "on", "开"):
                _v = True
            elif _lv in ("false", "0", "off", "关"):
                _v = False
            else:
                continue
        if isinstance(_v, bool):
            out[_ck] = _v
    _dr = raw.get("dynamic_range")
    if _sw_keep and isinstance(_dr, str) and _dr.strip():
        out["dynamic_range"] = _dr.strip().lower()[:16]





    try:
        import server.comfyui_provider as _h3p
        _lim = _h3p.limits(_h3p.MODEL_ID) or {}
    except Exception:
        _lim = {}
    _insts = [str(x.get("v") or x.get("value")) for x in (_lim.get("instance_tiers") or []) if isinstance(x, dict)]
    _tiers = list((_lim.get("steps_by_tier") or {}).keys())
    _iv = str(raw.get("instance_tier") or "").strip()
    if _iv and (not _insts or _iv in _insts):
        out["instance_tier"] = _iv
    _tv = str(raw.get("quality_tier") or "").strip()
    if _tv and (not _tiers or _tv in _tiers):
        out["quality_tier"] = _tv
    if raw.get("accel") is not None:
        out["accel"] = "" if raw.get("accel") in ("", 0, False, "0", "false", "off") else "1"





    if isinstance(raw.get("vsr"), dict):
        _vsr = raw["vsr"]
        _vm = str(_vsr.get("model") or "").strip().lower()
        _choices = []
        try:
            import server.comfyui_provider as _cp
            for _p in (_cp.limits().get("post_vsr") or {}).get("params") or []:
                if isinstance(_p, dict) and _p.get("key") == "model":
                    _choices = [str(c.get("v") or c.get("value")) for c in (_p.get("choices") or []) if isinstance(c, dict)]
                    break
        except Exception:
            _choices = []
        if _vm and (not _choices or _vm in _choices):
            out["vsr"] = {"model": _vm}



    if isinstance(raw.get("selflift"), dict):
        _sl = raw["selflift"]
        out["selflift"] = {
            "enabled": bool(_sl.get("enabled")),
            "scale": _sl.get("scale"),
            "highres": _sl.get("highres"),
            "latent_upsample": _sl.get("latent_upsample"),
        }
    return out





_SPK_RE = re.compile(r"([^\s:：\"“”+，、]{1,12})\s*[:：]\s*[\"“](?!（)")


def _speaker_of(sound_cell):
    
    out = []
    for mm in _SPK_RE.finditer(sound_cell or ""):
        nm = (mm.group(1) or "").strip()
        if not nm or "画外" in nm or "·" in nm or nm.endswith("声"):
            continue
        if nm not in out:
            out.append(nm)
    return out


def _script_rows(script):
    
    scenes, cur = [], None
    for raw in (script or "").splitlines():
        s = raw.strip()
        m = re.match(r"^场景\s*([0-9一二三四五六七八九十百]+)\s*[｜|]\s*(.*)$", s)
        if m:
            cur = {"no": m.group(1), "name": (m.group(2) or "").strip(), "rows": []}
            scenes.append(cur)
            continue
        if not s.startswith("|"):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if len(cells) < 6 or not re.match(r"^[0-9]+[-.][0-9]+$", cells[0]):
            continue
        dm = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*s", cells[5])
        sec = float(dm.group(1)) if dm else 0.0
        if cur is None:
            cur = {"no": "?", "name": "", "rows": []}
            scenes.append(cur)
        cur["rows"].append((cells[0], sec, tuple(_speaker_of(cells[3]))))
    return [sc for sc in scenes if sc["rows"]]


def _script_total_seconds(script):
    
    return sum(r[1] for sc in _script_rows(script) for r in sc["rows"])


def _build_rows_ledger(script, model=None):
    
    lo, hi = _seg_bounds(model)
    _img_cap, aud_cap = _ref_caps(model)
    scenes = _script_rows(script)
    if not scenes:
        return ""

    def _plan(rows):
        
        n = len(rows)
        best = [None] * (n + 1)
        best[n] = (0, 0.0, [])
        for i in range(n - 1, -1, -1):
            sec, spk = 0.0, set()
            for j in range(i, n):
                sec, spk = sec + rows[j][1], spk | set(rows[j][2])
                if sec > hi or len(spk) > aud_cap:
                    break
                if sec < lo or best[j + 1] is None:
                    continue
                g, m, tail = best[j + 1]
                cand = (g + 1, max(m, sec), [(i, j)] + tail)
                if best[i] is None or (cand[0], cand[1]) < (best[i][0], best[i][1]):
                    best[i] = cand
        return None if best[0] is None else best[0][2]

    out = ["【分镜表切组方案】后端按 6 列分镜表的「时长」「声音」两列把每场的切法算好了 —— "
           "照此切，不许自己合并、也不许再拆："]
    _rows_all, _sec_all, _grp_all, _bad = 0, 0.0, 0, []
    for sc in scenes:
        rows = sc["rows"]
        _rows_all += len(rows)
        _sec_all += sum(r[1] for r in rows)
        plan = _plan(rows)
        if not plan:
            _bad.append("场%s" % sc["no"])
            out.append("场%s %s ｜ %d 行 %gs ｜ ⚠ 本场无合规切法（单行自身就超限）："
                       "回上游重切镜头行，不许拆行、不许砍台词"
                       % (sc["no"], sc["name"][:12], len(rows), sum(r[1] for r in rows)))
            continue
        _parts = []
        for (a, b) in plan:
            _spk = set()
            for k in range(a, b + 1):
                _spk |= set(rows[k][2])
            _parts.append("%s~%s（%gs，说话 %d）" % (
                rows[a][0], rows[b][0], sum(rows[k][1] for k in range(a, b + 1)), len(_spk)))
        _grp_all += len(plan)
        out.append("场%s %s ｜ %d 行 %gs ｜ %d 组：%s" % (
            sc["no"], sc["name"][:12], len(rows), sum(r[1] for r in rows),
            len(plan), " ／ ".join(_parts)))
    out.append("全片 %d 行 %gs → %d 组。组数与每组末镜号已定：少一组 / 多一组 / 换切点都是违规；"
               "每组 `estimated_seconds` 必须等于所含镜头行时长之和。"
               % (_rows_all, _sec_all, _grp_all))
    if _bad:
        out.append("（%s 无解，其余场照上表切）" % "、".join(_bad))
    return "\n".join(out) + "\n\n"


def _optimize_checked(script, rows, llm_model=LLM_MODEL, video_model=None, tries=3):
    
    _fb, _last = "", None
    for _i in range(max(1, tries)):
        try:
            return _optimize(script, rows, llm_model, video_model, feedback=_fb)
        except ShotBudgetViolation as e:
            _last = e
            _fb = str(e)
            if _i + 1 < tries:
                print("[OPT-诊断] 第%d轮分镜不合规，回喂重出：%s" % (_i + 1, _fb[:200]), flush=True)
    raise _last


def _build_registry_text(rows, aud_cap=None) -> str:
    
    if aud_cap is None:
        aud_cap = _ref_caps(_cfg_video_model())[1]
    lines = ["可用素材登记册（『标签』是人类可读的主索引，写分镜时优先按标签精确匹配；images 字段必须填 name 键值；续接组 images[0]='tail'）："]
    img_lines, aud_lines = [], []
    for r in rows:
        if r["type"] == "image":
            kind_lbl = "角色图" if r["kind"] == "character" else ("场景图" if r["kind"] == "scene" else "道具图")
            primary_label = (r["label"] or r["owner"] or r["name"]) or "未命名"
            parts = [f"标签={primary_label}"]
            if r["label"] and r["owner"] and r["label"] != r["owner"]:
                parts.append(f"owner={r['owner']}")
            if r["posture"]:
                parts.append(f"姿态={r['posture']}")
            line = f"- [{kind_lbl}] 标签「{primary_label}」({', '.join(parts)})；name={r['name']}"

            if r.get("appearance"):
                _kind = r.get("kind") or _DEFAULT_RECOGNITION_KIND
                _fl = _RECOGNITION_SPEC.get(_kind, _RECOGNITION_SPEC[_DEFAULT_RECOGNITION_KIND])["field_label"]
                line += f"\n    {_fl}(已视觉识别，写分镜时锁死)：{_appearance_display(r['appearance'])}"
                if _kind == "scene":

                    _lay = re.search(r'空间布局[：:]\s*([\s\S]+)$', _appearance_display(r['appearance']))
                    if _lay:
                        line += f"\n    空间布局(角色可站位点)：{_lay.group(1).strip().strip('。；;')}"
            img_lines.append(line)
        elif r["type"] == "audio":
            primary_label = (r["label"] or r["name"]) or "未命名"
            aud_lines.append((primary_label, r["owner"] or "", r["name"]))
    if img_lines:
        lines.append("\n【图片素材】")
        lines.extend(img_lines)
    else:
        lines.append("\n【图片素材】(暂无)")
    if aud_lines:
        lines.append(
            "\n【已归属的声线】(硬规则：下列『角色 X』有归属声线；只有本组 `dialogue.line` 非空"
            "（本组确实说话）的角色才把 X 写入 audio 数组；本组有台词的角色数超 %d 时"
            "按 §2.1「一场多组」把多的镜头行拆到下一组，不删台词、不裁剪 audio；"
            "audio 填『角色 label』，不是『声线 label』，也禁止写声线 name=xxx)" % aud_cap
        )
        for lbl, owner, name in aud_lines:
            if owner:
                lines.append(f"  - 角色「{owner}」 ← 声线「{lbl}」")
            else:
                lines.append(f"  - 声线「{lbl}」 ← 未归属角色（暂不参与 audio 匹配）")
    else:
        lines.append("\n【已归属的声线】(暂无)")
    return "\n".join(lines)











import os
_PROMPT_DIR = os.path.join(_ROOT, "prompts", "storyboard_llm")
_PROMPT_PATH = os.path.join(_PROMPT_DIR, "system_prompt.txt")







_WORKBENCH_PROMPT_FILES = ("trans-prompt-workbench.txt", "trans-prompt-workbench.md")
_SIX_COL_HEADERS = ("镜号", "景别角度", "画面描述", "声音", "运镜", "时长")
_SIX_COL_DATA_RE = re.compile(r"^\|?\s*\d+\s*[-–—]\s*\d+\s*\|")


def _workbench_prompt_path():
    
    for _n in _WORKBENCH_PROMPT_FILES:
        _p = os.path.join(_PROMPT_DIR, _n)
        if os.path.isfile(_p):
            return _p
    return None


def _looks_like_six_col_table(script: str) -> bool:
    
    _head_hit, _row_hit = False, False
    for _raw in (script or "").splitlines():
        _line = _raw.strip().strip("`").strip().replace("｜", "|")
        if not _line:
            continue
        if "|" in _line and sum(1 for _h in _SIX_COL_HEADERS if _h in _line) >= 5:
            _head_hit = True
        if _SIX_COL_DATA_RE.match(_line):
            _row_hit = True
    return _head_hit and _row_hit


def _select_prompt_variant(script: str):
    
    if _looks_like_six_col_table(script):
        _p = _workbench_prompt_path()
        if _p:
            return "workbench", _p
    return "legacy", _PROMPT_PATH


def _load_system_prompt(path=None):
    with open(path or _PROMPT_PATH, "r", encoding="utf-8") as _f:
        return _f.read()
SYSTEM_PROMPT = _load_system_prompt()


def _render_system_prompt(video_model=None, path=None):
    
    lo, hi = _seg_bounds(video_model)
    img_cap, aud_cap, _tail_slot = _ref_budget(video_model)
    aud_note = "" if aud_cap > 0 else (
        '> 本次视频模型不支持参考音频：所有组的 `audio` 必须留空，'
        '台词直接写「角色名："台词"」，禁止出现「音频N」或「（音频N）」占位。')





    _tail_zh = "tail"
    if _tail_slot:
        tail_note = (
            '> 续接组尾帧占位（`images` 第一张固定写 `"%s"`）**占用**一个图槽位：上一组末帧'
            '就是本组实发的第一张图。故**本组真图最多 %d 张**（连尾帧占位共 %d 张）；'
            '非续接组真图仍 ≤ %d 张。'
            % (_tail_zh, img_cap - 1, img_cap, img_cap)
        )
    else:
        tail_note = (
            '> 续接组尾帧占位（`images` 第一张固定写 `"%s"`）**不占用**图槽位：该占位不会'
            '发给上游。故**本组真图最多 %d 张**，与非续接组一致。'
            % (_tail_zh, img_cap)
        )
    _text = _load_system_prompt(path)









    _go_block = r"<<<GROUP_ONLY:BEGIN>>>\r?\n(.*?)<<<GROUP_ONLY:END>>>\r?\n"
    if _tail_slot:
        def _go_sub(_m):
            if _m.group(1).lstrip().startswith("**链级素材槽位"):
                return ("- **组级素材槽位**：每组 `images` ≤ {{IMG_MAX}}、`audio` ≤ {{AUD_MAX}}、"
                        "有台词的角色数 ≤ {{AUD_MAX}}，单组超上限按 §2.1 在该行前收组。\n")
            return ("- 每组 `images` ≤ {{IMG_MAX}}、`audio` ≤ {{AUD_MAX}}、有台词的角色数 ≤ "
                    "{{AUD_MAX}}，超了按 §2.1 在该行前收组；未砍素材、未删台词、未删镜头行。\n")
        _text = re.sub(_go_block, _go_sub, _text, flags=re.S)
    else:



        _text = re.sub(_go_block, lambda _m: _m.group(1), _text, flags=re.S)
    return (_text
            .replace("{{VIDEO_MODEL}}", video_model or _cfg_video_model())
            .replace("{{SEC_MIN}}", str(lo))
            .replace("{{SEC_MAX}}", str(hi))
            .replace("{{IMG_MAX}}", str(img_cap))
            .replace("{{AUD_MAX}}", str(aud_cap))
            .replace("{{AUD_NOTE}}", aud_note)
            .replace("{{TAIL_SLOT_NOTE}}", tail_note))


def _optimize(script: str, rows, llm_model: str = LLM_MODEL, video_model: str = None,
              feedback: str = "") -> dict:
    
    def _opt_stage(stage, detail=None):
        
        if not has_request_context():
            return
        _rid = (request.headers.get("X-Opt-Req-Id") or "").strip()
        if _rid:
            _opt_progress_set(_rid, stage, detail)
    import server.llm as _llm
    from concurrent.futures import ThreadPoolExecutor

    rows = [dict(r) for r in rows]



    prompt_variant, prompt_path = _select_prompt_variant(script)
    sys_prompt = _render_system_prompt(video_model, prompt_path)
    print(f"[OPT-诊断] 分镜规约={prompt_variant} 文件={os.path.basename(prompt_path)} "
          f"长度={len(sys_prompt)}字", flush=True)
    img_rows = [r for r in rows if r.get("type") == "image" and r.get("url")]

    def _need_rec(r):
        
        ap = r.get("appearance")
        if not ap:
            return True
        sk = _spec_kind(ap)
        cur = r.get("kind") or _DEFAULT_RECOGNITION_KIND
        if not sk:
            return cur != _DEFAULT_RECOGNITION_KIND
        return sk != cur

    missing = [r for r in img_rows if _need_rec(r)]
    if missing:






        _opt_stage("recognize")


        def _rec(r):
            ap = _recognize_visual(r["url"], r.get("label") or r.get("name") or "",
                                   r.get("kind") or _DEFAULT_RECOGNITION_KIND,
                                   llm_model=llm_model)
            r["appearance"] = ap
            if ap:
                try:
                    _c = _db()
                    _c.execute(
                        "UPDATE assets SET appearance=? WHERE name=?",
                        (ap, r["name"]),
                    )
                    _c.commit()
                except Exception:
                    pass
            return r
        with ThreadPoolExecutor(max_workers=min(2, len(missing))) as ex:
            list(ex.map(_rec, missing))


    _opt_stage("storyboard")





    _, _aud_cap = _ref_caps(video_model)
    registry_text = _build_registry_text(rows, _aud_cap)








    tool_schema = {
        "type": "function",
        "function": {
            "name": "save_shots",
            "parameters": {
                "type": "object",
                "properties": {
                    "shots": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "shot_no": {"type": "integer"},



                                "estimated_seconds": {"type": "integer"},
                                "mode": {"type": "string", "enum": ["reference"]},
                                "is_continuation": {"type": "boolean"},
                                "characters": {"type": "array", "items": {
                                    "type": "object", "properties": {
                                        "label": {"type": "string"},
                                        "matched": {"type": "boolean"},
                                        "voice_source": {"type": "string",
                                                         "enum": ["reference_audio", "text_voice",
                                                                  "model_default"]},
                                        "position": {"type": "string"},
                                    }}},
                                "dialogue": {"type": "array", "items": {
                                    "type": "object", "properties": {
                                        "character": {"type": "string"},
                                        "voice": {"type": "string"},
                                        "line": {"type": "string"},
                                        "needs_review": {"type": "boolean"},
                                    }}},
                                "sfx": {"type": "array", "items": {"type": "string"}},
                                "scene": {"type": "object", "properties": {
                                    "text": {"type": "string"},
                                    "style_anchor": {"type": "string"},
                                }},
                                "images": {"type": "array", "items": {"type": "string"}},
                                "audio": {"type": "array", "items": {"type": "string"}},
                                "prompt": {"type": "string"},
                            },
                            "required": ["shot_no", "estimated_seconds", "mode", "prompt",
                                         "is_continuation", "images"],
                        }
                    }
                },
                "required": ["shots"],
            },
        },
    }



    _budget_line = "本次每个组的参考素材上限：图 %d 张"
    user_text = (
        _build_rows_ledger(script, video_model) +


        ("【上一次输出被拒，必须修正】" + feedback.strip() +
         "\n按上面的【分镜表切组方案】重出全部分镜，组数 / 起止镜号 / 每组时长一律照方案，"
         "一行台词都不许丢。\n\n" if feedback.strip() else "") +
        "请优化以下脚本为分镜数组。\n\n" + registry_text +
        "\n\n初始脚本：\n" + script
    )



    user_content = [{"type": "text", "text": user_text}]
    payload = {
        "model": llm_model,
        "messages": [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": user_content},
        ],
        "tools": [tool_schema],
        "tool_choice": {"type": "function", "function": {"name": "save_shots"}},
        "temperature": 0.2,





        "max_tokens": _llm.max_output_for("storyboard", default=32768),
    }









    print(f"[OPT-诊断] 输入体量: SYSTEM_PROMPT={len(sys_prompt)}字 user_text={len(user_text)}字 "
          f"(合计约{len(sys_prompt)+len(user_text)}字)", flush=True)




    if not _llm.caps("storyboard", "tools"):
        raise RuntimeError(
            "当前分镜引擎模型未声明支持工具调用 —— 分镜依赖强制工具调用（save_shots）"
            "产出结构化结果。请在「服务商设置」更换支持工具调用的模型。")
    _ctx_limit = _llm.ctx_limit("storyboard")
    _est_chars = len(sys_prompt) + len(user_text)
    if _ctx_limit and _est_chars > int(_ctx_limit):
        raise RuntimeError(
            f"脚本体量约 {_est_chars} 字符，超出当前分镜模型的上下文声明（{_ctx_limit} token）—— "
            "请精简脚本或拆段提交；若声明值填错，请在「服务商设置」修正上下文上限。")
    shots, last_err = [], ""
    MAX_CONTENT_RETRIES = 2
    for _attempt in range(MAX_CONTENT_RETRIES + 1):
        if _attempt:
            time.sleep(3)
        _t0 = time.time()
        try:







            r = _llm.chat("storyboard", messages=payload["messages"], model=llm_model,
                          tools=payload.get("tools"), tool_choice=payload.get("tool_choice"),
                          temperature=0.2, max_tokens=payload.get("max_tokens"),
                          timeout=(60, 900))
        except Exception as e:

            last_err = f"网络异常 {type(e).__name__}"
            print(f"[OPT-诊断] 第{_attempt+1}次尝试失败（网络/5xx 已耗尽内部重试）: {last_err} ({e})", flush=True)
            break
        _elapsed = round(time.time() - _t0, 1)
        if r.status_code != 200:
            last_err = f"LLM 返回 {r.status_code}: {r.text[:200]}"
            print(f"[OPT-诊断] 第{_attempt+1}次尝试 HTTP {r.status_code}，耗时{_elapsed}s", flush=True)

            if r.status_code == 429 and _attempt < MAX_CONTENT_RETRIES:
                time.sleep(15)
                continue
            break
        data = r.json()
        _ch = (data.get("choices") or [{}])[0]
        msg = _ch.get("message") or {}
        _usage = data.get("usage") or {}
        print(f"[OPT-诊断] 第{_attempt+1}次尝试 HTTP 200 耗时{_elapsed}s "
              f"finish_reason={_ch.get('finish_reason')} "
              f"prompt_tokens={_usage.get('prompt_tokens')} completion_tokens={_usage.get('completion_tokens')} "
              f"tool_calls={'有' if msg.get('tool_calls') else '无'}", flush=True)
        if not msg.get("tool_calls"):

            last_err = "LLM 未调用 save_shots 工具"
            if _attempt < MAX_CONTENT_RETRIES:
                continue
            break

        args = _robust_json_loads(msg["tool_calls"][0]["function"]["arguments"], None)
        if not isinstance(args, dict):
            last_err = "tool arguments 解析失败（含容错修复后仍失败）"
            print(f"[OPT-诊断] 参数残缺: {last_err}; finish_reason={_ch.get('finish_reason')}", flush=True)
            if _attempt < MAX_CONTENT_RETRIES:
                continue
            break
        shots = _recover_shots_array(args.get("shots", []))
        if shots:
            break
        last_err = "LLM 返回 shots=[]"

        try:
            _raw_args = msg["tool_calls"][0]["function"]["arguments"]
            print(f"[OPT-诊断] 空分镜: args类型={type(args).__name__} keys={list(args.keys()) if isinstance(args, dict) else 'N/A'} "
                  f"raw_args长度={len(_raw_args)} 前6000字={_raw_args[:6000]} 后200字={_raw_args[-200:]}", flush=True)
        except Exception as _e:
            print(f"[OPT-诊断] 空分镜: 无法打印 raw_args ({_e})", flush=True)
        if _attempt < MAX_CONTENT_RETRIES:
            continue
        break
    if not shots:
        raise RuntimeError(
            "优化器未产出任何分镜（已自动重试仍失败）。"
            "请稍等片刻再重试；若反复出现，可缩短脚本或拆成更少的逻辑段再提交。"
        )

    shots = _normalize_shots_structure(shots)

    name_to_url = {r["name"]: r["url"] for r in rows}
    owner_to_audio = {r["owner"]: r["url"] for r in rows if r["type"] == "audio" and r["owner"]}


    label_to_audio = {r["label"]: r["url"] for r in rows if r["type"] == "audio" and r["label"]}
    for s in shots:
        s["mode"] = "reference"
        imgs = s.get("images") or []
        resolved_imgs, unresolved = [], []
        cleaned_imgs = []
        for k in imgs:
            if k == "tail":
                resolved_imgs.append("tail")
                cleaned_imgs.append("tail")
            elif k in name_to_url:
                resolved_imgs.append(name_to_url[k])
                cleaned_imgs.append(k)
            else:

                unresolved.append(k)

        s["images_urls"] = resolved_imgs
        s["unresolved_images"] = unresolved

        s["images"] = cleaned_imgs
        auds = s.get("audio") or []
        resolved_auds, kept_labels = [], []
        for who in auds:
            u = owner_to_audio.get(who) or label_to_audio.get(who)
            if u:
                resolved_auds.append(u)
                kept_labels.append(who)


        s["audio_urls"] = resolved_auds
        s["audio"] = kept_labels


        if resolved_auds:
            resolved_audio_keys = set()
            for r in rows:
                if r.get("type") == "audio" and r.get("url") in resolved_auds:
                    if r.get("owner"):
                        resolved_audio_keys.add(r["owner"])
                    if r.get("label"):
                        resolved_audio_keys.add(r["label"])
            for c in (s.get("characters") or []):
                if (c.get("label") or "").strip() in resolved_audio_keys:
                    c["voice_source"] = "reference_audio"




    for _i, _s in enumerate(shots, 1):
        if not isinstance(_s.get("shot_no"), int):
            _s["shot_no"] = _i

    _strictly_validate_shots(shots, rows, script)

    shots = _enforce_visual_lock(shots, rows, script, video_model)




    _want_sec = _script_total_seconds(script)
    if _want_sec > 0:
        _got_sec = 0
        for _sh in shots:
            try:
                _got_sec += int(_sh.get("estimated_seconds") or 0)
            except (TypeError, ValueError):
                pass
        if abs(_got_sec - _want_sec) > 1:
            raise ShotBudgetViolation(
                "分镜总时长 %ds ≠ 分镜表行时长之和 %ds（差 %+ds）：说明有镜头行被漏掉、"
                "重复，或某组 `estimated_seconds` 被改小。请按【分镜表切组方案】把每一行都放进"
                "对应组、并把每组时长写成该组行时长之和，一行台词都不许丢。"
                % (_got_sec, _want_sec, _got_sec - _want_sec))


    _nl = {r.get("name"): (r.get("label") or "").strip()
           for r in rows if r.get("type") == "image"}
    for _s in shots:
        _pm = _s.get("prompt") or ""
        _labs = {_nl.get(_n, "") for _n in (_s.get("images") or []) if isinstance(_n, str)}
        _s["characters"] = [c for c in (_s.get("characters") or [])
                            if isinstance(c, dict) and
                            (((c.get("label") or "").strip() in _labs)
                             or ((c.get("label") or "").strip()
                                 and (c.get("label") or "").strip() in _pm))]


    if not shots:
        raise RuntimeError(
            "优化器未产出任何分镜（LLM 返回 shots=[]）。"
            "请直接重试；若反复出现可缩短脚本或拆成更少的逻辑段再提交。"
        )


    return {"shots": shots, "prompt_variant": prompt_variant}


def _split_script_by_shot(script: str):
    
    return re.split(r'\n?\s*镜头\s*\d+\s*[|:：｜]', script or "")


def _label_candidates_from_name(name: str):
    
    cands = []
    base = os.path.splitext(os.path.basename(name or ""))[0]

    stripped = re.sub(r'^lv_[a-f0-9]{6,}_?', '', base, flags=re.IGNORECASE).strip("_")
    if stripped and stripped != base:
        cands.append(stripped)

        for m in re.findall(r'[\u4e00-\u9fff]+', stripped):
            if len(m) >= 2 and m not in cands:
                cands.append(m)

    if not cands and base:
        for m in re.findall(r'[\u4e00-\u9fff]+', base):
            if len(m) >= 2 and m not in cands:
                cands.append(m)
    return cands


def _norm_text(s):
    
    return re.sub(r'[\s『』「」""“”\'\'《》<> ,。，！？!?；：…—\-_/\\]', '', s or "")


def _str_in_script(needle, hay):
    n = _norm_text(needle)
    h = _norm_text(hay)
    return bool(n) and (n in h)


def _strictly_validate_shots(shots, rows, script):
    
    parts = _split_script_by_shot(script)

    name_to_label = {}
    label_to_names = {}
    name_to_kind = {}




    for r in rows:
        if r.get("type") == "image":
            lab = (r.get("label") or r.get("owner") or "").strip()

            if not lab:
                cands = _label_candidates_from_name(r["name"])
                if cands:
                    lab = cands[0]
            if lab:
                name_to_label[r["name"]] = lab
                label_to_names.setdefault(lab, []).append(r["name"])
            name_to_kind[r["name"]] = (r.get("kind") or "character").strip()

    for s in shots:
        idx = (s.get("shot_no") or 1) - 1

        if 1 <= idx + 1 < len(parts):
            shot_text = parts[idx + 1]
        else:
            shot_text = parts[0] if parts else script
        shot_text = shot_text or ""


        for c in (s.get("characters") or []):
            label = (c.get("label") or "").strip()
            if not label:
                c["matched"] = False
                continue
            matched = _str_in_script(label, shot_text)

            if not matched:
                for r in rows:
                    if r.get("type") == "image":
                        ow = (r.get("owner") or "").strip()
                        lab2 = (r.get("label") or "").strip()
                        if ow and _str_in_script(ow, shot_text) and (label in lab2 or lab2 in label or label in ow):
                            matched = True
                            break

            if not matched:
                for short in re.findall(r'[\u4e00-\u9fff]{2,4}', label):
                    if _str_in_script(short, shot_text):
                        matched = True
                        break
            c["matched"] = bool(matched)


        kept_imgs_names, kept_imgs_urls, removed_names, kept_indices = [], [], [], []
        img_names = s.get("images") or []
        img_urls = s.get("images_urls") or []

        for i, k in enumerate(img_names):
            if k == "tail":
                kept_imgs_names.append(k)
                kept_imgs_urls.append(img_urls[i] if i < len(img_urls) else "tail")
                kept_indices.append(i)
                continue


            _kind = name_to_kind.get(k)
            if _kind in ("scene", "prop") and k in name_to_label:
                kept_imgs_names.append(k)
                kept_imgs_urls.append(img_urls[i] if i < len(img_urls) else None)
                kept_indices.append(i)
                continue
            label = name_to_label.get(k, k)
            in_script = _str_in_script(label, shot_text) if label else False

            if not in_script and label:
                for short in re.split(r'[·•/、（）() ]', label):
                    short = short.strip()
                    if len(short) >= 2 and _str_in_script(short, shot_text):
                        in_script = True
                        break
            if in_script:
                kept_imgs_names.append(k)
                kept_imgs_urls.append(img_urls[i] if i < len(img_urls) else None)
                kept_indices.append(i)
            else:
                removed_names.append(k)
        s["images"] = kept_imgs_names
        s["images_urls"] = kept_imgs_urls

        existing_unresolved = list(s.get("unresolved_images") or [])
        s["unresolved_images"] = [n for n in existing_unresolved if n not in removed_names] + [
            n for n in removed_names if n not in existing_unresolved
        ]


        for d in (s.get("dialogue") or []):
            line = (d.get("line") or "").strip()
            if not line:
                d["needs_review"] = True
                continue
            if _str_in_script(line, shot_text) or _str_in_script(line[: max(4, len(line) // 2)], shot_text):
                d["needs_review"] = bool(d.get("needs_review"))
            else:
                d["needs_review"] = True
                prefix = "[脚本片段中未找到具体台词] "
                if not line.startswith(prefix):
                    d["line"] = prefix + line


        st = dict(s.get("scene") or {})
        txt = (st.get("text") or "").strip()
        if txt and not _str_in_script(txt, shot_text):

            tokens = [t for t in re.split(r'[·•、，, ]', txt) if len(t) >= 2]
            kept_token = next((t for t in tokens if _str_in_script(t, shot_text)), "")
            st["text"] = kept_token
        s["scene"] = st


        kept_sfx = []
        for sx in (s.get("sfx") or []):
            if not sx or _str_in_script(sx, shot_text):
                kept_sfx.append(sx)
            else:

                tokens = [t for t in re.split(r'[、，, ]', sx) if len(t) >= 2]
                if any(_str_in_script(t, shot_text) for t in tokens):
                    kept_sfx.append(sx)
        s["sfx"] = kept_sfx

    return shots


def _concise_signature(ap):
    
    if not ap:
        return ""
    sig = []
    for line in ap.split("\n"):
        line = line.strip()
        if not line:
            continue
        for kw in ("毛色", "体型", "头部配饰", "上装"):
            m = re.search(kw + r"[：:]\s*([^，。；\n（）()]+)", line)
            if m:
                sig.append(m.group(1).strip())
                break
    s = "·".join(sig)
    if len(s) > 40 and '·' in s:
        s = s[:s.rfind('·')]
    return s[:40]


def _appearance_span(prompt, lbl):
    
    pat = re.compile(re.escape(lbl) + r'[（(](?!(?:音频\s*\d+))([\s\S]*?)[）]')
    best = None
    for m in pat.finditer(prompt):
        inner = m.group(1).strip()
        is_voice = bool(re.search(r'嗓音|声线|声|音|老|青|中|女|男|沙哑|清亮|偏低|偏高|软糯|憨|扁|正', inner))
        is_appear = bool(re.search(r'毛色|体型|服装|发型|帽|鞋|·|发带|开衫|裤|袍|衫|矮胖|虎斑|三花|橘', inner))
        if is_appear and not is_voice:
            return m
        if best is None and not is_voice:
            best = m
    return best


def _inject_appearance(prompt, lbl, sig, dialogue=None):
    
    if not sig:
        return prompt
    spans = _dialogue_spans(prompt, dialogue)
    for m in re.finditer(re.escape(lbl), prompt):
        pos = m.end()
        if _overlaps_spans(m.start(), pos, spans):
            continue
        if prompt.count('『', 0, pos) - prompt.count('』', 0, pos) > 0:
            continue
        if pos < len(prompt) and prompt[pos] in '（(':
            continue
        return prompt[:pos] + '（' + sig + '）' + prompt[pos:]
    return prompt





_SHOT_DIRECTIVES = [
    ("performance", "表演"),
    ("micro_expression", "微表情"),
    ("lighting_mood", "光线氛围"),
    ("audio_cue", "音效"),
    ("exclusions", "画面禁止", True),
]


_CHAIN_TAIL_SENT_RE = re.compile(r'^[^：:。]{0,30}?上一段视频的最后一帧[^：:。]{0,30}?[：:]')


def _chain_sets(sh):
    
    return ({str(n) for n in (sh.get("images") or []) if n and str(n) != "tail"},
            {str(a) for a in (sh.get("audio") or []) if a})


def _pick_scene_anchor(shots, i, sh, name_kind, name_label, name_url):
    
    def _ok(n):
        return (name_kind.get(n) or "").strip() == "scene" and bool(name_url.get(n))

    obj = sh.get("scene") if isinstance(sh.get("scene"), dict) else {}
    sa = str(obj.get("style_anchor") or "").strip()
    if sa and _ok(sa):
        return sa
    txt = str(obj.get("text") or "")
    for n in name_kind:
        lb = (name_label.get(n) or "").strip()
        if _ok(n) and lb and lb in txt:
            return n
    for k in range(i - 1, -1, -1):
        for n in (shots[k].get("images") or []):
            n = str(n)
            if n != "tail" and _ok(n):
                return n
    return None


def _as_chain_head(shots, i, name_kind, name_label, name_url, img_cap):
    
    sh = shots[i]
    imgs = [str(n) for n in (sh.get("images") or [])]
    urls = list(sh.get("images_urls") or [])
    has_tail = bool(imgs) and imgs[0] == "tail"
    body = [(n, urls[k] if k < len(urls) else None)
            for k, n in enumerate(imgs) if not (has_tail and k == 0)]
    body = [(n, u) for n, u in body if n and u]
    if not body:
        return False

    scn = _pick_scene_anchor(shots, i, sh, name_kind, name_label, name_url)
    _scene_obj = sh.get("scene") if isinstance(sh.get("scene"), dict) else {}
    _present = {n for n, _ in body}
    if scn and scn not in _present:
        if len(body) < img_cap:
            body.append((scn, name_url[scn]))
        else:
            sh.setdefault("_bind_warn", []).append(
                "断链补场景图失败：本组 %d 张图已达上限 %d，未删任何素材" % (len(body), img_cap))
            scn = None
    sh["images"] = [n for n, _ in body]
    sh["images_urls"] = [u for _, u in body]
    sh["is_continuation"] = False
    if scn and isinstance(sh.get("scene"), dict):
        sh["scene"] = dict(_scene_obj, style_anchor=scn)

    p = sh.get("prompt") or ""
    if "上一段视频的最后一帧" in p:
        m = _CHAIN_TAIL_SENT_RE.match(p)
        p = p[m.end():] if m else re.sub(
            r'^[^：:]*上一段视频的最后一帧[^：:]*[：:]', "", p, count=1)
    if scn:


        p = "%s场景中，" % (name_label.get(scn) or scn).strip() + p.lstrip("，, ")
    sh["prompt"] = p
    return True


def _break_overfull_chains(shots, video_model, name_kind, name_label, name_url):
    
    if not isinstance(shots, list) or not shots:
        return []
    img_cap, aud_cap, tail_slot = _ref_budget(video_model)
    if tail_slot:
        return []
    broken, cur_i, cur_a = [], set(), set()
    for i, sh in enumerate(shots):
        if not isinstance(sh, dict):
            continue
        im, au = _chain_sets(sh)
        if not sh.get("is_continuation"):
            cur_i, cur_a = set(im), set(au)
            continue
        ui, ua = cur_i | im, cur_a | au
        if len(ui) <= img_cap and len(ua) <= aud_cap:
            cur_i, cur_a = ui, ua
            continue
        why = []
        if len(ui) > img_cap:
            why.append("整链图并集 %d>%d" % (len(ui), img_cap))
        if len(ua) > aud_cap:
            why.append("整链音并集 %d>%d" % (len(ua), aud_cap))
        why = "、".join(why)
        if _as_chain_head(shots, i, name_kind, name_label, name_url, img_cap):
            cur_i, cur_a = _chain_sets(sh)
            broken.append((i, why))
            sh.setdefault("_bind_warn", []).append(
                "整链素材装不下，本组已改为另起组（断开末帧接力、补回场景图）：%s" % why)
            print("[INFO] 链断点 shot#%s: %s" % (sh.get("shot_no"), why), flush=True)
        else:
            cur_i, cur_a = ui, ua
    return broken


def _enforce_visual_lock(shots, rows, script=None, video_model=None):
    





    for _sh in (shots if isinstance(shots, list) else []):
        if not isinstance(_sh, dict):
            continue
        _imgs = [str(n) for n in (_sh.get("images") or []) if n]
        _urls = list(_sh.get("images_urls") or [])
        _rest = [(n, _urls[k] if k < len(_urls) else None)
                 for k, n in enumerate(_imgs) if n != "tail"]
        if _sh.get("is_continuation"):
            _sh["images"] = ["tail"] + [n for n, _ in _rest]
            _sh["images_urls"] = ["tail"] + [u for _, u in _rest]
            if "上一段视频的最后一帧" not in (_sh.get("prompt") or ""):
                _sh["prompt"] = ("图1是上一段视频的最后一帧。请从这个镜头接着往下拍："
                                 + (_sh.get("prompt") or ""))
        elif len(_rest) != len(_imgs):
            _sh["images"] = [n for n, _ in _rest]
            _sh["images_urls"] = [u for _, u in _rest]
    label_ap, name_kind, name_label = {}, {}, {}
    for r in rows:
        if r.get("type") == "image":
            lbl = (r.get("label") or "").strip()
            own = (r.get("owner") or "").strip()
            ap_txt = _appearance_display(r.get("appearance") or "")
            if lbl:
                label_ap[lbl] = ap_txt
            if own and own != lbl:
                label_ap[own] = ap_txt
            _prim = lbl or own or r.get("name")
            name_kind[r["name"]] = r.get("kind")
            name_label[r["name"]] = _prim
    audio_labels = set()
    for r in rows:
        if r.get("type") == "audio":
            for k in (r.get("label"), r.get("owner")):
                if k and str(k).strip():
                    audio_labels.add(str(k).strip())


    _img_labels = set()
    for r in rows:
        if r.get("type") == "image" and r.get("url"):
            for _k in (r.get("owner"), r.get("label")):
                if _k and str(_k).strip():
                    _img_labels.add(str(_k).strip())

    label_posture = {}

    _name_labels = {}
    _name_url = {}
    _name_kind = {}
    for r in rows:
        if r.get("type") == "image":
            _n = r.get("name")
            _l = (r.get("label") or "").strip()
            _o = (r.get("owner") or "").strip()
            if _n:
                _name_labels.setdefault(_n, set()).add(_n)
                _name_kind.setdefault(_n, (r.get("kind") or "").strip())
                if r.get("url"):
                    _name_url[_n] = r.get("url")
                if _l:
                    _name_labels[_n].add(_l)
                if _o and _o != _l:
                    _name_labels[_n].add(_o)
        _p = (r.get("posture") or "").strip()
        if _p:
            for _k in (r.get("label"), r.get("owner"), r.get("name")):
                if _k and str(_k).strip():
                    label_posture[str(_k).strip()] = _p
    seg_by_no = {}
    if script:
        parts = _split_script_by_shot(script)
        for sh in shots:
            idx = (sh.get("shot_no") or 1) - 1
            seg_by_no[sh.get("shot_no")] = (parts[idx + 1] if 1 <= idx + 1 < len(parts) else (parts[0] if parts else script)) or ""
    for sh in shots:
        prompt = sh.get("prompt") or ""

        _normalize_images(sh, rows)
        sn = sh.get("shot_no")
        changed = False



        for c in (sh.get("characters") or []):
            lbl = (c.get("label") or "").strip()
            if not lbl or lbl not in label_ap:
                continue
            if lbl in _img_labels:

                _m = re.search(re.escape(lbl) + r"[（(](?!(?:音频\s*\d+))([\s\S]*?)[）)]", prompt)
                if _m and re.search(r"毛色|体型|服装|发型|帽|鞋|·|发带|开衫|裤|袍|衫|矮胖|虎斑|三花|橘", _m.group(1)):

                    new_p = prompt[:_m.start() + len(lbl)] + prompt[_m.end():]
                    new_p = re.sub(r"([，、；])\s*([，、；])+", r"\1", new_p)
                    if new_p != prompt:
                        prompt = new_p
                        changed = True
                continue

            if _appearance_span(prompt, lbl):
                continue
            sig = _concise_signature(label_ap[lbl]) or (label_ap[lbl] or "")[:40]
            if sig:
                new_p = _inject_appearance(prompt, lbl, sig, sh.get("dialogue"))
                if new_p != prompt:
                    prompt = new_p
                    c["appearance"] = sig
                    changed = True

        for c in (sh.get("characters") or []):
            _pl = (c.get("label") or "").strip()
            _pos = label_posture.get(_pl)
            if not _pos:
                continue
            _np = _inject_posture_everywhere(prompt, _pl, _pos, sh.get("dialogue"))
            if _np != prompt:
                prompt = _np
                changed = True



        speaking = []
        for d in (sh.get("dialogue") or []):
            ch = (d.get("character") or "").strip()
            line = (d.get("line") or "").strip()
            if ch and line and ch not in speaking:
                speaking.append(ch)
        audio_new = [c for c in speaking if c in audio_labels]
        _aud_cap = _ref_budget(video_model)[1]
        if len(audio_new) > _aud_cap:
            raise ShotBudgetViolation(
                "第 %s 组有 %d 个说话角色（%s），超过本模型单组音频上限 %d 段："
                "请在完整台词 / 动作收束处把该组拆为多个组，台词与镜头行一个不删。"
                % (sh.get("shot_no") or "?", len(audio_new), "、".join(audio_new), _aud_cap)
            )
        sh["audio"] = audio_new
        _url_by_owner = {r["owner"]: r["url"] for r in rows if r.get("type") == "audio" and r.get("owner")}
        _url_by_label = {r["label"]: r["url"] for r in rows if r.get("type") == "audio" and r.get("label")}
        sh["audio_urls"] = [
            (_url_by_owner.get(lbl) or _url_by_label.get(lbl))
            for lbl in audio_new
            if (_url_by_owner.get(lbl) or _url_by_label.get(lbl))
        ]





        if audio_new and (sh.get("images") or []):
            _img_chars = {}
            for _r in rows:
                if _r.get("type") == "image" and _r.get("name"):
                    _cands = set()
                    for _k in (_r.get("owner"), _r.get("label")):
                        if _k and str(_k).strip():
                            _cands.add(str(_k).strip())
                    if _cands:
                        _img_chars[_r["name"]] = _cands
            _imgs = list(sh.get("images") or [])
            _iurls = list(sh.get("images_urls") or [])
            _has_tail = bool(_imgs) and _imgs[0] == "tail"
            _head = [_imgs[0]] if _has_tail else []
            _head_u = [_iurls[0]] if _has_tail and _iurls else []
            _body_i = list(range(1 if _has_tail else 0, len(_imgs)))
            _bimgs = [_imgs[i] for i in _body_i]
            _bius = [_iurls[i] if i < len(_iurls) else None for i in _body_i]
            _new_b, _new_bu, _used = [], [], set()
            for _char in audio_new:
                for _j, _img in enumerate(_bimgs):
                    if _j in _used:
                        continue
                    if _char in _img_chars.get(_img, set()):
                        _new_b.append(_img)
                        _new_bu.append(_bius[_j])
                        _used.add(_j)
                        break
            for _j, _img in enumerate(_bimgs):
                if _j in _used:
                    continue
                _new_b.append(_img)
                _new_bu.append(_bius[_j])
            _new_images = _head + _new_b
            _new_urls = _head_u + _new_bu
            if _new_images != _imgs:
                sh["images"] = _new_images
                sh["images_urls"] = _new_urls
                changed = True





        _prompt_spans = _dialogue_spans(prompt, sh.get("dialogue"))
        _prompt_scan = _mask_spans(prompt, _prompt_spans)
        _img_cap = _ref_caps(video_model)[0]
        _imgs_cur = list(sh.get("images") or [])
        _mentioned_names = []
        _seen_n = set()
        for _nm, _cset in _name_labels.items():
            if _nm in _seen_n:
                continue
            _allc = set(_cset)
            _allc.add(_nm)
            for _cs in _allc:
                if _cs and re.search(re.escape(_cs), _prompt_scan):
                    _mentioned_names.append(_nm)
                    _seen_n.add(_nm)
                    break
        _new_imgs = list(_imgs_cur)
        _new_urls = list(sh.get("images_urls") or [])
        for _nm in _mentioned_names:
            if _nm in _new_imgs:
                continue
            _is_scene = _name_kind.get(_nm) == "scene"
            _has_scene = any(_name_kind.get(_e) == "scene" for _e in _new_imgs)
            if _is_scene and _has_scene:

                if len(_new_imgs) < _img_cap:
                    continue


                for _i, _e in enumerate(_new_imgs):
                    if _name_kind.get(_e) == "scene" and not _explicitly_anchored(_prompt_scan, _e, _name_labels):
                        _new_imgs[_i] = _nm
                        _new_urls[_i] = _name_url.get(_nm)
                        print(f"[INFO] 方案B场景换绑 shot#{sh.get('shot_no')}: 图{_i+1} 由[{_e}]换为[{_nm}]", flush=True)
                        break
                continue
            if len(_new_imgs) >= _img_cap:


                continue
            _new_imgs.append(_nm)
            _new_urls.append(_name_url.get(_nm))
        if _new_imgs != _imgs_cur:
            sh["images"] = _new_imgs
            sh["images_urls"] = _new_urls
            changed = True



        _final_imgs = list(sh.get("images") or [])
        _np, _inj = _inject_ref_tokens(prompt, _final_imgs, audio_new, _name_labels, sh.get("dialogue"), label_posture)
        if _np != prompt:
            prompt = _np
            changed = True
        print(f"[INFO] 引用注入 shot#{sh.get('shot_no')}: 图{_inj['img']} 音频{_inj['aud']}", flush=True)





        for _spk in speaking:
            if _spk not in audio_new:
                sh.setdefault("_bind_warn", []).append("声线未登记：说话角色[%s]无音频引用" % _spk)
        new_p = re.sub(r'([，。、；])\s*([，。、；])+', r'\1', prompt)
        if new_p != prompt:
            prompt = new_p
            changed = True




        st = dict(sh.get("scene") or {})
        if not (st.get("text") or "").strip():
            seg = seg_by_no.get(sh.get("shot_no"), "")
            first = (seg.strip().split("\n")[0][:60] if seg.strip() else "")
            st["text"] = first or "（场景描述缺失，请补充）"
            changed = True
        sh["scene"] = st
        if changed:
            sh["prompt"] = prompt


        _max_iref = max([int(x) for x in re.findall(r'图(\d+)', prompt)] or [0])
        if _max_iref > len(sh.get("images") or []):
            _msg = "提示词引用图%d但images仅%d张" % (_max_iref, len(sh.get("images") or []))
            print(f"[WARN] 绑定自检(方案C) shot#{sh.get('shot_no')}: {_msg}", flush=True)
            sh.setdefault("_bind_warn", []).append(_msg)
        _max_aref = max([int(x) for x in re.findall(r'音频(\d+)', prompt)] or [0])
        if _max_aref > len(sh.get("audio") or []):
            _msg = "提示词引用音频%d但audio仅%d个" % (_max_aref, len(sh.get("audio") or []))
            print(f"[WARN] 绑定自检(方案C) shot#{sh.get('shot_no')}: {_msg}", flush=True)
            sh.setdefault("_bind_warn", []).append(_msg)


        sh["unresolved_images"] = [
            k for k in (sh.get("images") or []) if k != "tail" and k not in _name_url
        ]




    _icap = _ref_budget(video_model)[0]
    for _i, _sh in enumerate(shots):
        if not isinstance(_sh, dict) or _sh.get("is_continuation"):
            continue
        _imgs = [str(n) for n in (_sh.get("images") or [])]
        if "tail" in _imgs:
            continue
        _scn = _pick_scene_anchor(shots, _i, _sh, _name_kind, name_label, _name_url)
        if not _scn or _scn in _imgs:
            continue
        if len(_imgs) >= _icap:
            _sh.setdefault("_bind_warn", []).append(
                "另起组缺场景图：图位已满 %d，未删任何素材" % _icap)
            continue
        _sh["images"] = _imgs + [_scn]
        _sh["images_urls"] = list(_sh.get("images_urls") or []) + [_name_url[_scn]]
        if isinstance(_sh.get("scene"), dict):
            _sh["scene"] = dict(_sh["scene"], style_anchor=_scn)
        _sh["prompt"] = ("%s场景中，" % (name_label.get(_scn) or _scn).strip()
                         + (_sh.get("prompt") or "").lstrip("，, "))
        _np, _ = _inject_ref_tokens(_sh["prompt"], _sh["images"], _sh.get("audio") or [],
                                    _name_labels, _sh.get("dialogue"), label_posture)
        _sh["prompt"] = _np
        _sh["unresolved_images"] = [
            k for k in _sh["images"] if k != "tail" and k not in _name_url]
        _sh.setdefault("_bind_warn", []).append("另起组缺场景图，已补回并追加到 images 末尾")



    for _i, _why in _break_overfull_chains(shots, video_model, _name_kind, name_label, _name_url):
        _sh = shots[_i]
        _np, _ = _inject_ref_tokens(_sh.get("prompt") or "", _sh.get("images") or [],
                                    _sh.get("audio") or [], _name_labels,
                                    _sh.get("dialogue"), label_posture)
        _sh["prompt"] = _np
        _sh["unresolved_images"] = [
            k for k in (_sh.get("images") or []) if k != "tail" and k not in _name_url
        ]
    return shots


def _inject_posture_everywhere(prompt, lbl, pos, dialogue=None):
    
    pre = pos
    spans = _dialogue_spans(prompt, dialogue)

    pat = re.compile(r'(?<!' + re.escape(pos) + r')' + re.escape(lbl))
    def _cb(m):
        if _overlaps_spans(m.start(), m.end(), spans):
            return m.group(0)
        return pre + m.group(0)
    return pat.sub(_cb, prompt)


_REF_IMGTOK_RE = re.compile(r'图\s*\d+的')
_REF_IMGTOK_PAREN_RE = re.compile(r'[（(]图\s*\d+[）)]')
_REF_IMGDECL_RE = re.compile(r'参考图\s*\d+是')
_REF_AUDTOK_RE = re.compile(r'[（(]音频\s*\d+[）)]')
_REF_LEGACY_AUDIO_RE = re.compile(
    r'角色[「\'\"]?[^」\'\"]{1,12}[」\'\"]?使用音频\s*\d+\s*发声[，、；]?')
_REF_MOUTH_RE = re.compile(r'[，、；]?\s*(?:嘴形与台词同步|口型随台词动)')





_REF_VOICE_PAREN_RE = re.compile(r'[（(][^）)]*(?:声线|嗓音)[^）)]*[）)]')
_REF_VOICE_BARE_RE = re.compile(r'[^\s，。、；：（）()]{0,14}(?:声线|嗓音)地')
















_QUOTE_CHARS = '"“”「」『』'


def _merge_spans(spans):
    
    if not spans:
        return []
    ss = sorted(spans)
    out = [list(ss[0])]
    for a, b in ss[1:]:
        if a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def _quoted_spans(text):
    
    text = text or ""
    marks = [i for i, ch in enumerate(text) if ch in _QUOTE_CHARS]
    return _merge_spans([(marks[k], marks[k + 1] + 1)
                         for k in range(0, len(marks) - 1, 2)])


def _dialogue_spans(text, dialogue=None):
    
    text = text or ""
    spans = list(_quoted_spans(text))
    _prefix = "[脚本片段中未找到具体台词] "
    for d in (dialogue or []):
        line = (d.get("line") or "").strip() if isinstance(d, dict) else ""
        if line.startswith(_prefix):
            line = line[len(_prefix):].strip()
        if len(line) < 4:
            continue
        start = 0
        while True:
            k = text.find(line, start)
            if k < 0:
                break
            spans.append((k, k + len(line)))
            start = k + 1
    return _merge_spans(spans)


def _overlaps_spans(s, e, spans):
    
    return any(a < e and s < b for a, b in spans)


def _mask_spans(text, spans):
    
    if not spans:
        return text
    out, last = [], 0
    for a, b in spans:
        out.append(text[last:a])
        out.append(" " * (b - a))
        last = b
    out.append(text[last:])
    return "".join(out)


def _strip_quoted_img_tokens(prompt, max_ref=None):
    
    prompt = prompt or ""
    spans = _quoted_spans(prompt)
    if not spans:
        return prompt

    def _cb(m):
        if max_ref is not None and int(m.group(1)) > max_ref:
            return m.group(0)
        return ""

    out, last = [], 0
    for a, b in spans:
        out.append(prompt[last:a])
        out.append(re.sub(r"图\s*(\d+)的", _cb, prompt[a:b]))
        last = b
    out.append(prompt[last:])
    return "".join(out)


def _strip_ref_tokens(prompt):
    
    p = _REF_IMGDECL_RE.sub('参考', prompt)
    p = _REF_IMGTOK_RE.sub('', p)
    p = _REF_IMGTOK_PAREN_RE.sub('', p)
    p = _REF_AUDTOK_RE.sub('', p)
    p = _REF_LEGACY_AUDIO_RE.sub('', p)
    p = _REF_MOUTH_RE.sub('', p)
    p = _REF_VOICE_PAREN_RE.sub('', p)
    p = _REF_VOICE_BARE_RE.sub('', p)
    return p


def _normalize_images(sh, rows):
    
    name_by_key, url_by_name = {}, {}
    for r in rows:
        if r.get("type") == "image":
            nm = r.get("name")
            if nm:
                url_by_name[nm] = r.get("url")
                for k in (nm, r.get("label"), r.get("owner")):
                    if k and str(k).strip():
                        name_by_key.setdefault(str(k).strip(), nm)
    imgs = sh.get("images") or []
    if not imgs:
        return
    new_imgs, seen, new_urls = [], set(), []
    for entry in imgs:
        e = (entry or "").strip()
        if e == "tail":
            new_imgs.append("tail"); new_urls.append(None); seen.add("tail"); continue
        if not e:
            continue
        fn = name_by_key.get(e, e)
        if fn in seen:
            continue
        new_imgs.append(fn)
        new_urls.append(url_by_name.get(fn))
        seen.add(fn)
    sh["images"] = new_imgs
    sh["images_urls"] = new_urls


def _inject_ref_tokens(prompt, images, audio, name_labels, dialogue=None, label_posture=None):
    
    text = _strip_ref_tokens(prompt)
    spans = _dialogue_spans(text, dialogue)


    occ = []
    for i, nm in enumerate(images or [], 1):
        if nm == "tail":
            continue
        for lb in sorted(name_labels.get(nm) or {nm}, key=len, reverse=True):
            for m in re.finditer(re.escape(lb), text):
                if _overlaps_spans(m.start(), m.end(), spans):
                    continue
                occ.append((m.start(), m.end(), lb, i))
    occ.sort(key=lambda t: (t[0], -(t[1] - t[0])))
    kept, last_end = [], -1
    for o in occ:
        if o[0] < last_end:
            continue
        kept.append(o)
        last_end = o[1]
    for (s, e, lb, i) in sorted(kept, key=lambda t: -t[0]):
        head = text[:s]
        ins = s

        mp = re.search(r'（姿态：[^）]*）的$', head)
        if mp:
            ins = mp.start()
        elif label_posture and label_posture.get(lb):


            _pos = label_posture.get(lb)
            _p = head.rfind(_pos)
            if _p != -1 and _p + len(_pos) == s:
                ins = _p
        text = text[:ins] + ("图%d的" % i) + text[ins:]



    n_aud = 0
    SPEAK_RE = re.compile(r'[说说道问答喊叫念唱叹回应]')
    inserts = []
    for i, spk in enumerate(audio or [], 1):
        spk = (spk or "").strip()
        if not spk:
            continue

        lines = [(d.get("line") or "").strip()
                 for d in (dialogue or [])
                 if (d.get("character") or "").strip() == spk and (d.get("line") or "").strip()]
        if not lines:
            print(f"[WARN] 音频注入: 说话角色[{spk}]无台词，音频{i}无锚点", flush=True)
            continue
        for line in lines:
            k = text.find(line[:8])
            if k < 0:
                continue

            q = -1
            for _oc in ('“', '「', '"'):
                _qq = text.rfind(_oc, 0, k)
                if _qq > q:
                    q = _qq
            if q < 0:
                continue

            seg_start = max(text.rfind("。", 0, q), text.rfind("”", 0, q),
                            text.rfind("」", 0, q), text.rfind('"', 0, q))
            seg = text[seg_start + 1: q]

            if spk not in seg:
                continue

            verbs = list(SPEAK_RE.finditer(seg))
            if not verbs:

                continue
            v = verbs[-1]
            verb_end = seg_start + 1 + v.end()
            inserts.append((verb_end, "（音频%d）" % i))
            n_aud += 1

    for pos, marker in sorted(inserts, key=lambda t: -t[0]):
        text = text[:pos] + marker + text[pos:]

    text = re.sub(r'([一-鿿])[，,]([说说道问答喊叫念唱叹回应])', r'\1\2', text)
    text = re.sub(r'（音频(\d)）\s*[，,]\s*(?=[「“"])', r'（音频\1）', text)
    return text, {"img": len(kept), "aud": n_aud}

def _post_with_retry(url, headers=None, json=None, timeout=120, max_retries=2, base_backoff=5):
    
    import requests.exceptions as _rex
    backoff = base_backoff
    last_exc = None
    for attempt in range(max_retries + 1):
        try:
            r = requests.post(url, headers=headers, json=json, timeout=timeout)
        except (_rex.ReadTimeout, _rex.ConnectionError) as e:
            last_exc = e
            if attempt < max_retries:
                print(f"[WARN] 优化器 POST 网络异常（{type(e).__name__}），{backoff}s 后重试 "
                      f"({attempt + 1}/{max_retries})")
                time.sleep(backoff)
                backoff *= 3
                continue
            raise
        except _rex.RequestException as e:

            raise

        if r.status_code >= 500:
            last_exc = RuntimeError(f"优化器 LLM 返回 {r.status_code}: {r.text[:300]}")
            if attempt < max_retries:
                print(f"[WARN] 优化器 LLM 5xx({r.status_code})，{backoff}s 后重试 "
                      f"({attempt + 1}/{max_retries})")
                time.sleep(backoff)
                backoff *= 3
                continue
            raise last_exc
        return r

    if last_exc:
        raise last_exc
    raise RuntimeError("优化器 POST 重试异常")





class _FakeResp:
    

    def __init__(self, status_code, body):
        self.status_code = status_code
        self._b = body
        self.text = json.dumps(body, ensure_ascii=False)

    def json(self):
        return self._b


def _ark_create_video(images_urls, audio_urls, prompt, seconds, mode="reference", size="720P", model=None,
                      seed=None, prompt_enhance=None, sound=None, dynamic_range=None):
    
    try:
        import server.ark_provider as _ark
    except Exception as e:
        return _FakeResp(500, {"error": {"message": f"方舟模块不可用：{e}"}})
    payload, err = _ark.to_ark_video_payload(
        {"model": model, "prompt": prompt, "mode": mode, "seconds": seconds, "size": size,
         "seed": seed, "prompt_enhance": prompt_enhance, "sound": sound,
         "dynamic_range": dynamic_range,
         "images": images_urls or [], "audios": audio_urls or []},
        b64_fn=_local_to_b64)
    if err:
        return _FakeResp(400, {"error": {"message": err}})
    key = _ark.get("api_key") or ""
    if not key:
        return _FakeResp(401, {"error": {"message": "方舟未配置访问密钥"}})
    base = (_ark.get("base_url") or "").rstrip("/")
    try:
        return requests.post(
            f"{base}/contents/generations/tasks",
            json=payload,
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            timeout=(60, 120),
        )
    except requests.RequestException as e:
        return _FakeResp(503, {"error": {"message": f"请求方舟失败：{e}"}})


def _ark_poll_video(video_id, timeout=600):
    
    import server.ark_provider as _ark
    base = (_ark.get("base_url") or "").rstrip("/")
    key = _ark.get("api_key") or ""
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            resp = requests.get(
                f"{base}/contents/generations/tasks/{video_id}",
                headers={"Authorization": f"Bearer {key}"},
                timeout=30,
            )
            body = resp.json()
        except Exception:
            time.sleep(8)
            continue
        st = str(body.get("status") or "").lower()
        if st == "succeeded":
            url = (body.get("content") or {}).get("video_url")
            return ("completed", url) if url else ("failed", None)
        if st in ("failed", "expired", "cancelled"):
            return "failed", None
        time.sleep(8)
    return "timeout", None


def _wan_create_video(images_urls, audio_urls, prompt, seconds, mode="reference",
                      size="720P", aspect_ratio="16:9", model=None,
                      seed=None, prompt_enhance=None, sound=None, dynamic_range=None):
    
    try:
        import server.wan_provider as _wan
    except Exception as e:
        return _FakeResp(500, {"error": {"message": f"百炼模块不可用：{e}"}})
    mdl = model or _wan.video_models()[0]
    try:
        payload, err = _wan.to_wan_video_payload(
            {"model": mdl, "prompt": prompt, "mode": mode, "seconds": seconds,
             "size": size, "aspect_ratio": aspect_ratio,
             "seed": seed, "prompt_enhance": prompt_enhance, "sound": sound,
             "dynamic_range": dynamic_range,
             "images": images_urls or [], "audios": audio_urls or []},
            b64_fn=_local_to_b64,
            oss_fn=lambda u, kind: _wan.upload_material(
                u, kind, _wan.resolve_video_model(mdl, mode)),
        )
    except Exception as e:
        return _FakeResp(400, {"error": {"message": f"参考素材上传失败：{e}"}})
    if err:
        return _FakeResp(400, {"error": {"message": err}})
    key = _wan.api_key()
    if not key:
        return _FakeResp(401, {"error": {"message": "百炼未配置 API Key"}})
    if not _wan.endpoint():
        return _FakeResp(400, {"error": {"message": "百炼未填写业务空间 ID（WorkspaceId）"}})
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json",
               "X-DashScope-Async": "enable"}
    if _wan.needs_oss_resource_resolve(payload):
        headers["X-DashScope-OssResourceResolve"] = "enable"
    try:
        return requests.post(_wan.create_url(), json=payload, headers=headers,
                             timeout=(60, 3600))
    except requests.RequestException as e:
        return _FakeResp(503, {"error": {"message": f"请求百炼失败：{e}"}})


def _wan_poll_video(video_id, timeout=600, should_stop=None):
    
    import server.wan_provider as _wan
    key = _wan.api_key()
    t0 = time.time()
    while time.time() - t0 < timeout:
        if should_stop and should_stop():
            return "cancelled", ""
        try:
            resp = requests.get(_wan.task_url(video_id),
                                headers={"Authorization": f"Bearer {key}"},
                                timeout=30)
            body = resp.json()
        except Exception:
            time.sleep(15)
            continue
        status, url, _err = _wan.parse_status(body)
        if status == "completed":
            return ("completed", url) if url else ("failed", None)
        if status == "failed":
            return "failed", None
        time.sleep(15)
    return "timeout", None


def _sand_create_video(images_urls, audio_urls, prompt, seconds, mode="reference",
                       size="1080P", aspect_ratio="adaptive", model=None,
                       seed=None, prompt_enhance=None, sound=None, dynamic_range=None):
    
    try:
        import server.sand_provider as _sand
    except Exception as e:
        return _FakeResp(500, {"error": {"message": f"Sand AI 模块不可用：{e}"}})
    try:
        payload, err = _sand.to_sand_video_payload(
            {"model": model, "prompt": prompt, "mode": mode, "seconds": seconds,
             "size": size, "aspect_ratio": aspect_ratio,
             "seed": seed, "prompt_enhance": prompt_enhance, "sound": sound,
             "dynamic_range": dynamic_range,
             "images": images_urls or [], "audios": audio_urls or []},
            b64_fn=_local_to_b64, asset_fn=_sand.upload_asset)
    except Exception as e:
        return _FakeResp(400, {"error": {"message": f"参考素材处理失败：{e}"}})
    if err:
        return _FakeResp(400, {"error": {"message": err}})
    key = _sand.api_key() or ""
    if not key:
        return _FakeResp(401, {"error": {"message": "Sand AI 未配置访问密钥"}})
    try:
        return requests.post(
            _sand.create_url(),
            json=payload,
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            timeout=(60, 120),
        )
    except requests.RequestException as e:
        return _FakeResp(503, {"error": {"message": f"请求 Sand AI 失败：{e}"}})


def _sand_poll_video(video_id, timeout=600, should_stop=None):
    
    import server.sand_provider as _sand
    key = _sand.api_key() or ""
    t0 = time.time()
    while time.time() - t0 < timeout:
        if should_stop and should_stop():
            return "cancelled", ""
        try:
            resp = requests.get(_sand.task_url(video_id),
                                headers={"Authorization": f"Bearer {key}"},
                                timeout=(10, 30))
            body = resp.json()
        except Exception:
            time.sleep(10)
            continue
        status, url, _err = _sand.parse_status(body)
        if status == "completed":
            return ("completed", url) if url else ("failed", None)
        if status == "failed":
            return "failed", None
        time.sleep(10)
    return "timeout", None


def _agnes_create_video(images_urls, audio_urls, prompt, seconds, attempt=0, mode="reference",
                      size="720P", aspect_ratio="16:9", model=None,
                      seed=None, prompt_enhance=None, sound=None, dynamic_range=None):
    
    if _is_sand_model(model):
        return _sand_create_video(images_urls, audio_urls, prompt, seconds, mode=mode, size=size,
                                  aspect_ratio=aspect_ratio, model=model,
                                  seed=seed, prompt_enhance=prompt_enhance, sound=sound,
                                  dynamic_range=dynamic_range)
    if _is_wan_model(model):
        return _wan_create_video(images_urls, audio_urls, prompt, seconds, mode=mode, size=size,
                                 aspect_ratio=aspect_ratio, model=model,
                                 seed=seed, prompt_enhance=prompt_enhance, sound=sound,
                                 dynamic_range=dynamic_range)
    if _is_ark_model(model):
        return _ark_create_video(images_urls, audio_urls, prompt, seconds, mode=mode, size=size, model=model,
                                 seed=seed, prompt_enhance=prompt_enhance, sound=sound,
                                 dynamic_range=dynamic_range)
    payload = {
        "model": model or _cfg_video_model(),
        "prompt": prompt,
        "seconds": str(int(seconds)),
        "mode": mode,
        "size": size,
        "aspect_ratio": aspect_ratio,
    }

    if seed not in (None, "") and str(seed).strip() not in ("-1",):
        try:
            payload["seed"] = int(seed)
        except (TypeError, ValueError):
            pass
    if mode == "reference":
        _img_cap, _aud_cap = _ref_caps(model)
        if images_urls:
            payload["images"] = [_local_to_b64(u) for u in images_urls[:_img_cap]]
        if audio_urls:
            payload["audios"] = [_local_to_b64(u) for u in audio_urls[:_aud_cap]]
    resp = requests.post(
        f"{_cfg_base()}/videos",
        headers={"Authorization": f"Bearer {_cfg_key()}", "Content-Type": "application/json"},
        json=payload, timeout=(60, 300),
    )
    return resp


def _agnes_poll(video_id, timeout=600, model=None, should_stop=None):
    
    if _is_sand_model(model):
        return _sand_poll_video(video_id, timeout, should_stop=should_stop)
    if _is_wan_model(model):
        return _wan_poll_video(video_id, timeout, should_stop=should_stop)
    if _is_ark_model(model):
        return _ark_poll_video(video_id, timeout)
    t0 = time.time()
    while time.time() - t0 < timeout:
        if should_stop and should_stop():
            return "cancelled", ""
        try:
            resp = requests.get(
                _cfg_poll(),
                params={"video_id": video_id, "model_name": model or _cfg_video_model()},
                headers={"Authorization": f"Bearer {_cfg_key()}"},
                timeout=30,
            )
            body = resp.json()
        except Exception:
            time.sleep(8)
            continue
        status = body.get("status") or body.get("task_status") or "processing"
        video_url = (
            (body.get("metadata") or {}).get("url")
            or body.get("video_url") or body.get("url")
            or (body.get("result") or {}).get("video_url")
        )
        if status in ("completed", "success", "done") and video_url:
            return "completed", video_url
        if status in ("failed", "error"):
            return "failed", None
        time.sleep(8)
    return "timeout", None


def _download(url, out_path):
    r = requests.get(url, timeout=300)
    r.raise_for_status()
    with open(out_path, "wb") as f:
        f.write(r.content)
    return len(r.content)





lv_bp = Blueprint("longvideo", __name__, url_prefix="/api")


def _archive_segment_video(job_id, seg_no, ver):
    
    if not ver or ver <= 0:
        return False
    out_dir = os.path.join(JOBS_DIR, job_id)
    main = os.path.join(out_dir, f"seg_{seg_no:02d}.mp4")
    if not os.path.isfile(main) or os.path.getsize(main) <= 0:
        print(f"[WARN] #260 跳过归档 job={job_id} seg#{seg_no}: 主画面不存在或为空", flush=True)
        return False
    dst = os.path.join(out_dir, f"seg_{seg_no:02d}_v{ver}.mp4")
    tmp = dst + ".tmp"
    try:

        shutil.copy2(main, tmp)
        os.replace(tmp, dst)
        print(f"[INFO] #260 归档 job={job_id} seg#{seg_no}: 旧画面复制到 v{ver}"
              f"（无上限，主画面保留至新片落盘）", flush=True)
        return True
    except Exception as e:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        print(f"[ERROR] #260 归档失败 job={job_id} seg#{seg_no} v{ver}: {e}", flush=True)
        return False


def _job_video_model(job_id):
    
    con = _db()
    try:
        row = con.execute(
            "SELECT gen_params_json FROM lv_jobs WHERE id=?", (job_id,)
        ).fetchone()
    finally:
        con.close()
    try:
        gp = json.loads(row["gen_params_json"]) if row and row["gen_params_json"] else {}
    except Exception:
        gp = {}
    return _norm_gen_params(gp if isinstance(gp, dict) else {}).get("model") or _cfg_video_model()


def _resume_segment(job_id, seg):
    
    video_id = seg["video_id"]
    seg_no = seg["seg_no"]
    print(f"[PIPE] seg#{seg_no} 断点恢复：按 video_id={video_id[:18]}… 继续追踪（不重复提交）", flush=True)
    from . import providers as _lvprov
    _sub = _lvprov.get_submitter(_job_video_model(job_id))
    status, video_url = _sub.poll(video_id, timeout=900, should_stop=lambda: _job_cancelled(job_id),
        on_state=lambda st: _set_job_qstate(job_id, st, seg_no=seg_no, mark_run=(st == "running")))
    if status == "cancelled":
        return False, None, None, "任务已停止（cancel），中止轮询"
    if status != "completed" or not video_url:
        return False, None, None, f"恢复追踪未完成: {status}"
    out_dir = os.path.join(JOBS_DIR, job_id)
    os.makedirs(out_dir, exist_ok=True)
    local = os.path.join(out_dir, f"seg_{seg_no:02d}.mp4")

    _set_seg_phase(job_id, seg_no, "downloading")
    try:
        _download(video_url, local)
    except Exception as e:
        return False, None, None, f"恢复下载失败 {type(e).__name__}: {e}"

    tail = None if getattr(_sub, "supports_native_multi_segment", False) else _extract_tail_frame(local)


    _register_segment_asset(job_id, seg_no, local,
                            extra_meta={"cost": getattr(_sub, "last_cost", None)})
    return True, local, tail, None


def _resume_group(job_id, group_segs):
    
    anchor = group_segs[0]
    seg_model = _job_video_model(job_id)
    is_paid = "flash" not in (seg_model or "")
    poll_timeout = 1200 if is_paid else 600
    video_id = anchor["video_id"]
    print(f"[PIPE] 续接组锚点 seg#{anchor['seg_no']} 断点恢复：按 video_id={str(video_id)[:18]}… "
          f"继续追踪（不重复提交）", flush=True)
    from . import providers as _lvprov



    _sub = _lvprov.get_submitter(seg_model)
    status, video_url = _sub.poll(
        video_id, timeout=poll_timeout, should_stop=lambda: _job_cancelled(job_id),
        on_state=lambda st: [_set_job_qstate(job_id, st, seg_no=_gs["seg_no"], mark_run=(st == "running")) for _gs in group_segs])
    if status == "cancelled":
        return False, None, None, "任务已停止（cancel），中止轮询"
    if status != "completed" or not video_url:
        return False, None, None, f"续接组恢复追踪未完成: {status}"
    out_dir = os.path.join(JOBS_DIR, job_id)
    os.makedirs(out_dir, exist_ok=True)
    local = os.path.join(out_dir, f"seg_{anchor['seg_no']:02d}.mp4")
    for _gs in group_segs:
        _set_seg_phase(job_id, _gs["seg_no"], "downloading")
    try:
        _download(video_url, local)
    except Exception as e:
        return False, None, None, f"恢复下载失败 {type(e).__name__}: {e}"

    _register_segment_asset(job_id, anchor["seg_no"], local,
                            extra_meta={"cost": getattr(_sub, "last_cost", None)})
    _update_seg(job_id, anchor["seg_no"], status="completed", local_path=_rel_to_root(local),
                video_id=video_id, tail_frame=None, finished_at=time.time())
    for s in group_segs[1:]:
        _update_seg(job_id, s["seg_no"], status="completed", local_path=_rel_to_root(local),
                    video_id=video_id, tail_frame=None, finished_at=time.time())
    return True, local, None, None


def _prov_meta(job_id, seg_no=None):
    
    import json as _json
    try:
        model, ratio, payload = "", "", {}
        con = _db()
        try:
            j = con.execute("SELECT script, gen_params_json, session_id FROM lv_jobs WHERE id=?",
                            (job_id,)).fetchone()
            script, sess = "", ""
            gp = {}
            if j:
                script = (j["script"] or "") if "script" in j.keys() else ""
                sess = str(j["session_id"] or "").strip() if "session_id" in j.keys() else ""
                if sess.lower() in ("none", "null"):
                    sess = ""
                try:
                    gp = _json.loads((j["gen_params_json"] if "gen_params_json" in j.keys() else "") or "{}")
                except Exception:
                    gp = {}
                if not isinstance(gp, dict):
                    gp = {}
            model = str(gp.get("model") or "").strip()
            job_ratio = str(gp.get("aspect_ratio") or "").strip()






            if str(gp.get("quality_tier") or "").strip():
                payload["quality_tier"] = gp["quality_tier"]
            _inst = str(gp.get("instance_tier") or "").strip().lower()
            if _inst:
                payload["instance"] = _inst
            if "accel" in gp:
                _ac = gp.get("accel")
                payload["accel"] = (_ac is True or str(_ac).strip().lower() in ("1", "true"))
            if gp.get("selflift"):
                payload["selflift"] = gp["selflift"]
            if gp.get("seed") not in (None, ""):
                payload["seed"] = gp["seed"]




            try:
                from server import caps_switch as _caps_sw
                from server.video_caps import model_limits as _mlimits
                _sw = _caps_sw.resolve(_mlimits(model) or {}, gp,
                                       size=str(gp.get("resolution") or ""))
                for _k in ("prompt_enhance", "sound", "dynamic_range"):
                    if _sw.get(_k) is not None:
                        payload[_k] = _sw[_k]
            except Exception:
                pass

            if seg_no is None:







                seg_rows = []
                try:
                    for r in con.execute(
                        "SELECT seg_no, prompt, seconds, real_seconds, images_urls, audio_urls "
                        "FROM lv_segments WHERE job_id=? AND status='completed' ORDER BY seg_no",
                        (job_id,),
                    ):
                        d = {"seg_no": r["seg_no"]}
                        if r["prompt"]:
                            d["prompt"] = r["prompt"]
                        sv = r["real_seconds"] if r["real_seconds"] is not None else r["seconds"]
                        if sv not in (None, ""):
                            d["seconds"] = sv
                        for src, dst in (("images_urls", "images"), ("audio_urls", "audios")):
                            try:
                                v = _json.loads(r[src] or "[]")
                            except Exception:
                                v = []
                            if isinstance(v, list) and v:
                                d[dst] = [x for x in v if x]
                        seg_rows.append(d)
                except Exception:
                    seg_rows = []
                if seg_rows:
                    payload["segments"] = seg_rows
                total = 0.0
                try:
                    for r in con.execute(
                        "SELECT real_seconds, seconds FROM lv_segments WHERE job_id=? AND local_path IS NOT NULL",
                        (job_id,),
                    ):
                        v = r["real_seconds"] if r["real_seconds"] is not None else r["seconds"]
                        try:
                            total += float(v or 0)
                        except (TypeError, ValueError):
                            pass
                except Exception:
                    total = 0.0
                if total > 0:
                    payload["seconds"] = round(total, 2)
                ratio = job_ratio



                if job_ratio:
                    payload["aspect_ratio"] = job_ratio
                if str(gp.get("resolution") or "").strip():
                    payload["size"] = str(gp.get("resolution")).strip()
            else:
                r = con.execute(
                    "SELECT prompt, seconds, aspect_ratio, resolution, mode, images_urls, audio_urls, "
                    "post_refine, post_face "
                    "FROM lv_segments WHERE job_id=? AND seg_no=?", (job_id, seg_no)).fetchone()
                if r:
                    if r["prompt"]:
                        payload["prompt"] = r["prompt"]
                    if r["seconds"] not in (None, ""):
                        payload["seconds"] = r["seconds"]
                    if r["resolution"]:
                        payload["size"] = r["resolution"]
                    if r["mode"]:
                        payload["mode"] = r["mode"]

                    for _src, _dst in (("post_refine", "refine"), ("post_face", "face")):
                        _v = r[_src]
                        if _v not in (None, "", "{}"):
                            try:
                                payload[_dst] = _json.loads(_v) if isinstance(_v, str) else _v
                            except Exception:
                                pass
                    ratio = str(r["aspect_ratio"] or "").strip() or job_ratio
                    for src, dst in (("images_urls", "images"), ("audio_urls", "audios")):
                        try:
                            v = _json.loads(r[src] or "[]")
                        except Exception:
                            v = []
                        if isinstance(v, list) and v:
                            payload[dst] = [x for x in v if x]
                if ratio:
                    payload["aspect_ratio"] = ratio
        finally:
            con.close()





        if payload:
            try:
                import server.core as _srvcore
                _caps = _srvcore._video_caps_for(model)
                payload = _assets_store.fit_payload(payload, _caps, _srvcore._video_param_cap())
            except Exception as _e:
                print(f"[warn] 长视频来历裁剪跳过 job={job_id} seg={seg_no}: {_e}", flush=True)
        return _assets_store.build_provenance(payload=payload or None, model=model, ratio=ratio), sess
    except Exception as e:
        print(f"[warn] 长视频来历组装失败 job={job_id} seg={seg_no}: {e}", flush=True)
        return None, ""


def _register_segment_asset(job_id, seg_no, local_path, extra_meta=None):
    
    if not local_path:
        return None
    try:
        meta, session_id = _prov_meta(job_id, seg_no)



        if isinstance(extra_meta, dict):
            for _k, _v in extra_meta.items():
                if _v not in (None, "", {}):
                    meta[_k] = _v
        return _assets_store.register(
            name="%s/seg_%02d.mp4" % (job_id, seg_no),
            url="/api/jobs/%s/segment/%d.mp4" % (job_id, seg_no),
            type="video",
            origin=_assets_store.ORIGIN_CREATED,
            origin_view=_assets_store.ORIGIN_VIEW_LONGVIDEO,
            job_id=job_id,
            origin_session=session_id or None,
            meta=meta,
        )
    except Exception as e:
        print(f"[warn] 视频片段入库失败 job={job_id} seg#{seg_no}: {e}", flush=True)
        return None


def _register_final_asset(job_id):
    
    if not job_id:
        return None
    try:
        meta, session_id = _prov_meta(job_id)
        return _assets_store.register(
            name="%s/final.mp4" % job_id,
            url="/api/jobs/%s/final.mp4" % job_id,
            type="video",
            origin=_assets_store.ORIGIN_CREATED,
            origin_view=_assets_store.ORIGIN_VIEW_LONGVIDEO,
            job_id=job_id,
            origin_session=session_id or None,
            meta=meta,
        )
    except Exception as e:
        print(f"[warn] 成片入库失败 job={job_id}: {e}", flush=True)
        return None


def _register_lv_outputs(job_id):
    
    if not job_id:
        return 0
    try:
        con = _db()
        try:
            segs = con.execute(
                "SELECT seg_no FROM lv_segments WHERE job_id=? AND status='completed'",
                (job_id,)).fetchall()
            job = con.execute("SELECT final_url FROM lv_jobs WHERE id=?", (job_id,)).fetchone()
        finally:
            con.close()
    except Exception as e:
        print(f"[warn] 长视频对账跳过（读任务失败 {type(e).__name__}: {e}）", flush=True)
        return 0
    n = 0
    for s in segs:
        try:
            no = int(s["seg_no"])
        except Exception:
            continue
        local = os.path.join(JOBS_DIR, job_id, "seg_%02d.mp4" % no)
        if not os.path.isfile(local):
            continue
        if _register_segment_asset(job_id, no, local):
            n += 1
    final_url = (job["final_url"] if job is not None and "final_url" in job.keys() else "") or ""
    if final_url:
        if _register_final_asset(job_id):
            n += 1
    if n:
        print(f"[info] 长视频对账入库：job={job_id} 登记 {n} 条", flush=True)
    return n


def _h3_post_opts(seg):
    
    def _obj(v):
        if isinstance(v, dict):
            return v
        if isinstance(v, str) and v.strip():
            try:
                x = json.loads(v)
                return x if isinstance(x, dict) else {}
            except Exception:
                return {}
        return {}

    pr = _obj(seg.get("post_refine"))
    pf = _obj(seg.get("post_face"))

    refine = {}
    for k in ("mode", "upscale_method", "mp", "passes", "steps", "denoise"):
        if pr.get(k) not in (None, ""):
            refine[k] = pr[k]
    if "on" in pr:
        if not pr.get("on"):
            refine["mode"] = "off"
        else:
            refine.setdefault("mode", "upscale")
    refine.setdefault("mode", "off")

    face = {"enabled": bool(pf.get("enabled") if "enabled" in pf else pf.get("on"))}
    for k in ("denoise", "steps", "confidence", "mask_dilation", "feather", "select", "paste_region"):
        if pf.get(k) not in (None, ""):
            face[k] = pf[k]
    return refine, face


def _h3_job_opts(job_id):
    
    con = _db()
    try:
        row = con.execute(
            "SELECT instance_tier, accel, quality_tier, gen_params_json FROM lv_jobs WHERE id=?",
            (job_id,),
        ).fetchone()
    except sqlite3.OperationalError:
        row = None
    finally:
        con.close()
    if not row:
        return {"instance": None, "accel": None, "quality_tier": None}


    try:
        gp = json.loads(row["gen_params_json"]) if row["gen_params_json"] else {}
    except Exception:
        gp = {}
    inst = (row["instance_tier"] or "").strip() or str(gp.get("instance_tier") or "").strip() or None
    tier = (row["quality_tier"] or "").strip() or str(gp.get("quality_tier") or "").strip() or None
    _a = row["accel"] if row["accel"] is not None else gp.get("accel")
    if _a is None:
        accel = None
    else:
        accel = str(_a).strip().lower() not in ("", "0", "false", "off")

    sl = gp.get("selflift") if isinstance(gp.get("selflift"), dict) else {}

    vsr = gp.get("vsr") if isinstance(gp.get("vsr"), dict) else {}

    return {"instance": inst, "accel": accel, "quality_tier": tier, "selflift": sl,
            "seed": gp.get("seed"), "vsr": vsr}


def _job_sw_opts(job_id):
    
    try:
        con = _db()
        try:
            row = con.execute("SELECT gen_params_json FROM lv_jobs WHERE id=?", (job_id,)).fetchone()
        finally:
            con.close()
        if not row or not row["gen_params_json"]:
            return {}
        gp = _norm_gen_params(json.loads(row["gen_params_json"]) or {})
    except Exception:
        return {}
    return {k: gp[k] for k in ("prompt_enhance", "sound", "dynamic_range") if k in gp}


def _mirror_h3_job_cols(con, job_id, gen_params):
    
    if not job_id or not isinstance(gen_params, dict):
        return
    keys = [k for k in ("instance_tier", "accel", "quality_tier") if k in gen_params]
    if not keys:
        return
    try:
        con.execute("UPDATE lv_jobs SET %s WHERE id=?" % ",".join(k + "=?" for k in keys),
                    [gen_params.get(k) for k in keys] + [job_id])
    except sqlite3.OperationalError:
        pass


def _gen_segment(job_id, seg, prev_tail_b64):
    






    _c0 = _db()
    try:
        _cur = _c0.execute(
            "SELECT started_at FROM lv_segments WHERE job_id=? AND seg_no=?", (job_id, seg["seg_no"])
        ).fetchone()
    finally:
        _c0.close()
    if not (_cur and _cur["started_at"]):
        _update_seg(job_id, seg["seg_no"], started_at=time.time())


    _update_seg(job_id, seg["seg_no"], model=_job_video_model(job_id))




    seg_model = _job_video_model(job_id)

    mode = "reference"








    _stored_imgs = seg.get("images_keys") or seg.get("images") or "[]"
    if isinstance(_stored_imgs, str):
        try:
            _stored_imgs = json.loads(_stored_imgs)
        except Exception:
            _stored_imgs = []
    _slot0_is_tail = bool(_stored_imgs) and _stored_imgs[0] == "tail"
    images_urls = []
    if seg["is_continuation"] and prev_tail_b64 and _slot0_is_tail:
        images_urls.append(prev_tail_b64)
    for u in (json.loads(seg["images_urls"] or "[]")):
        if u == "tail":

            continue
        if u is None:




            continue
        images_urls.append(u)
    audio_urls = json.loads(seg["audio_urls"] or "[]")





    _why = _ref_overflow(images_urls, audio_urls, seg_model)
    if _why:
        return False, None, None, (
            "本段参考素材超限，已中止提交：%s。上限取自该模型能力表；"
            "续接段尾帧占位按本模型的提交方式计入（串行模型占 1 张、H3 远端接力不计入）。"
            "请减少该镜参考素材或把镜头拆开后再单段重新生成。" % _why)


    if not images_urls and not audio_urls:
        mode = "text"

    prompt = seg["prompt"]




    prompt = re.sub(r"[​‌‍⁠﻿]", "", prompt)




    prompt = _strip_quoted_img_tokens(prompt, len(images_urls))







    if _slot0_is_tail and not (seg["is_continuation"] and prev_tail_b64):
        def _renum(m):
            _n = int(m.group(1))
            return "图%d" % (_n - 1) if _n > 1 else ""
        prompt = re.sub(r"图\s*(\d+)", _renum, prompt)
        prompt = re.sub(r"[（(]\s*[）)]", "", prompt)

    _audio_labels = json.loads(seg.get("audio") or "[]")
    if audio_urls and _audio_labels:




        prompt = re.sub(r"[（(]\s*音频\s*(\d+)\s*[)）]", r"<Audio \1>", prompt)




        prompt = re.sub(r"音频\s*(\d+)", r"<Audio \1>", prompt)


        prompt = re.sub(r"<Audio\s*(\d+)\s*>",
                        lambda m: m.group(0) if int(m.group(1)) <= len(audio_urls) else "",
                        prompt)








    if images_urls:
        prompt = re.sub(r"参考图\s*(\d+)", lambda m: f"<Picture {m.group(1)}>", prompt)
        prompt = re.sub(r"图\s*(\d+)", lambda m: f"<Picture {m.group(1)}>", prompt)

        prompt = re.sub(r"<Picture\s*(\d+)\s*>",
                        lambda m: m.group(0) if int(m.group(1)) <= len(images_urls) else "",
                        prompt)









    if seg["is_continuation"] and _slot0_is_tail and prev_tail_b64 and "<Picture 1>" not in prompt:
        prompt = "<Picture 1> " + prompt



    for _i in range(1, len(audio_urls) + 1):
        _tag = "<Audio %d>" % _i
        if _tag not in prompt:
            _who = _audio_labels[_i - 1] if _i - 1 < len(_audio_labels) else "?"
            print(f"[WARN] 音频未绑定 job={job_id} shot#{seg.get('shot_no')}: 音频{_i}[{_who}] "
                  f"已发送但提示词无 {_tag} 引用（需在提示词中提及该角色名，或写成规范的（音频{_i}））",
                  flush=True)

    _img_names = seg.get("images_keys") or seg.get("images") or []
    if isinstance(_img_names, str):
        try:
            _img_names = json.loads(_img_names)
        except Exception:
            _img_names = []
    for _i in range(1, len(images_urls) + 1):
        _tag = "<Picture %d>" % _i
        if _tag not in prompt:
            _who = _img_names[_i - 1] if _i - 1 < len(_img_names) else "?"
            print(f"[WARN] 图片未绑定 job={job_id} shot#{seg.get('shot_no')}: 图{_i}[{_who}] "
                  f"已发送但提示词无 {_tag} 引用（需在提示词中提及该素材名）",
                  flush=True)
    _lo, _hi = _seg_bounds(seg_model)
    seconds = max(_lo, min(_hi, int(seg["seconds"] or 5)))

    _res_list = _allowed_resolutions(seg_model)
    size = (seg.get("resolution") or "").strip() or (_res_list[0] if _res_list else "720P")
    aspect = (seg.get("aspect_ratio") or "").strip() or "16:9"



    is_paid = "flash" not in (seg_model or "")
    max_attempts = 3 if is_paid else 6
    poll_timeout = 1200 if is_paid else 600

    video_id = None
    _last_err = ""


    from . import providers as _lvprov
    _sub = _lvprov.get_submitter(seg_model)


    _rf, _fc = _h3_post_opts(seg)
    _req = {"images": images_urls, "audios": audio_urls, "prompt": prompt,
            "seconds": seconds, "size": size, "aspect_ratio": aspect, "mode": mode,
            "refine": _rf, "face": _fc}
    _req.update(_h3_job_opts(job_id))


    _req.update(_job_sw_opts(job_id))

    _set_seg_phase(job_id, seg["seg_no"], "submitting")
    for attempt in range(max_attempts):
        if _job_cancelled(job_id):
            return False, None, None, "任务已停止（cancel），中止提交"
        try:
            resp = _sub.submit(_req, attempt)
        except requests.RequestException as e:
            _last_err = f"网络异常 {type(e).__name__}: {e}"
            if _cancelable_sleep(job_id, SEG_GAP_SEC):
                return False, None, None, "任务已停止（cancel），中止重试提交"
            continue
        if resp.status_code == 429:
            _last_err = "429 限流"
            gap = min(_JOB_GAP.get(job_id, SEG_GAP_SEC) * 2, _GAP_MAX_SEC)
            _JOB_GAP[job_id] = gap

            _set_job_qstate(job_id, "retry", seg_no=seg["seg_no"], attempt=attempt + 1)
            wait = gap
            print(f"[WARN] 提交限流(429) job={job_id} seg#{seg['seg_no']} 第{attempt + 1}/{max_attempts}次，"
                  f"{wait}s 后重试（发射间隔自适应→{gap}s）", flush=True)
            if _cancelable_sleep(job_id, wait):
                return False, None, None, "任务已停止（cancel），中止重试提交"
            continue
        if resp.status_code >= 500:


            try:
                detail = resp.json()
            except Exception:
                detail = resp.text



            _fatal = _fatal_submit_error(detail)
            if _fatal:
                print(f"[ERROR] 确定性错误({resp.status_code}) job={job_id} seg#{seg['seg_no']} 不重试: {_fatal}",
                      flush=True)
                return False, None, None, f"生成服务拒绝（{_fatal}）：确定性错误，未重试"
            _last_err = f"生成服务 {resp.status_code}: {str(detail)[:200]}"
            gap = min(_JOB_GAP.get(job_id, SEG_GAP_SEC) * 2, _GAP_MAX_SEC)
            _JOB_GAP[job_id] = gap

            _set_job_qstate(job_id, "retry", seg_no=seg["seg_no"], attempt=attempt + 1)
            wait = gap
            print(f"[WARN] 平台瞬态({resp.status_code}) job={job_id} seg#{seg['seg_no']} "
                  f"第{attempt + 1}/{max_attempts}次，{wait}s 后重试（发射间隔自适应→{gap}s）: {str(detail)[:160]}", flush=True)
            if _cancelable_sleep(job_id, wait):
                return False, None, None, "任务已停止（cancel），中止重试提交"
            continue
        if resp.status_code != 200:

            try:
                detail = resp.json()
            except Exception:
                detail = resp.text
            return False, None, None, f"生成服务拒绝({resp.status_code}): {detail}"
        body = resp.json()


        _out = body.get("output") if isinstance(body.get("output"), dict) else {}
        video_id = (body.get("video_id") or body.get("id") or body.get("task_id")
                    or _out.get("task_id") or _out.get("video_id"))
        break
    if not video_id:
        return False, None, None, f"创建视频任务失败（已自动重试{max_attempts}次）：{_last_err or '限流/网络'}"


    _init_state, _init_run = _sub.accepted_state(video_id)
    _set_job_qstate(job_id, _init_state, seg_no=seg["seg_no"], mark_run=_init_run)


    _JOB_LAST_SUBMIT[job_id] = time.time()
    _JOB_GAP[job_id] = _submit_gap_base(seg_model)


    con = _db()
    try:
        con.execute("UPDATE lv_segments SET video_id=?, status='processing', updated_at=? WHERE job_id=? AND seg_no=?",
                    (video_id, time.time(), job_id, seg["seg_no"]))
        con.commit()
    finally:
        con.close()

    status, video_url = _sub.poll(video_id, timeout=poll_timeout,
                                  should_stop=lambda: _job_cancelled(job_id),
        on_state=lambda st: _set_job_qstate(job_id, st, seg_no=seg["seg_no"], mark_run=(st == "running")))
    if status == "cancelled":
        return False, None, None, "任务已停止（cancel），中止轮询"
    if status != "completed" or not video_url:
        return False, None, None, f"轮询未完成: {status}"

    out_dir = os.path.join(JOBS_DIR, job_id)
    os.makedirs(out_dir, exist_ok=True)
    local = os.path.join(out_dir, f"seg_{seg['seg_no']:02d}.mp4")



    _set_seg_phase(job_id, seg["seg_no"], "downloading")
    try:
        _download(video_url, local)
    except Exception as e:
        return False, None, None, f"下载失败: {e}"



    tail_b64 = None if getattr(_sub, "supports_native_multi_segment", False) else _extract_tail_frame(local)

    _register_segment_asset(job_id, seg["seg_no"], local,
                            extra_meta={"cost": getattr(_sub, "last_cost", None)})
    return True, local, tail_b64, None


def _real_refs(v):
    
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except Exception:
            v = []
    return [x for x in (v or []) if x not in ("tail", None)]






_NEUTRAL_CONT_LEAD = "接着上一段视频最后一帧继续往下拍："


def _neutralize_tail_lead(prompt):
    
    p = re.sub(r"[\u200b\u200c\u200d\u2060\ufeff]", "", prompt or "").lstrip()
    if not p:
        return p

    pat = re.compile(
        r"^图\s*1\s*(?:是|就是)?\s*(?:上一段|上一镜|前一段|上段)?(?:视频)?的?\s*(?:最后|末)\s*一?\s*帧"
        r"\s*[。，,、；;：:]?\s*"
        r"(?:请[^：:\n]{0,30}?(?:接着|继续)[^：:\n]{0,30}?[：:])?"
    )
    if pat.match(p):
        return _NEUTRAL_CONT_LEAD + pat.sub("", p, count=1).lstrip()

    m2 = re.match(r"^[^：:\n]{0,60}?(?:最后|末)\s*一?\s*帧[^：:\n]{0,60}?[：:]", p)
    if m2:
        return _NEUTRAL_CONT_LEAD + p[m2.end():].lstrip()

    m3 = re.match(r"^图\s*1\s*[的，,、。；;]?\s*", p)
    if m3:
        return _NEUTRAL_CONT_LEAD + p[m3.end():].lstrip()

    return p


def _shift_img_refs_down(prompt):
    
    def _renum(m):
        n = int(m.group(1))
        return "图%d" % (n - 1) if n > 1 else ""
    out = re.sub(r"图\s*(\d+)", _renum, prompt)
    out = re.sub(r"[（(]\s*[）)]", "", out)
    return out


def _slot0_is_tail(seg):
    
    keys = seg.get("images_keys") or seg.get("images") or "[]"
    if isinstance(keys, str):
        try:
            keys = json.loads(keys)
        except Exception:
            keys = []
    if keys and keys[0] == "tail":
        return True
    urls = seg.get("images_urls") or "[]"
    if isinstance(urls, str):
        try:
            urls = json.loads(urls)
        except Exception:
            urls = []
    return bool(urls) and urls[0] in ("tail", None)


def _translate_group_prompt(prompt, local_imgs, local_auds, global_imgs, global_auds,
                            slot0_is_tail=False):
    
    prompt = re.sub(r"[\u200b\u200c\u200d\u2060\ufeff]", "", prompt or "")


    prompt = _strip_quoted_img_tokens(prompt, len(local_imgs or []))
    if slot0_is_tail:
        prompt = _neutralize_tail_lead(prompt)
        prompt = _shift_img_refs_down(prompt)

    if local_imgs:
        prompt = re.sub(r"参考图\s*(\d+)", lambda m: "<Picture %s>" % m.group(1), prompt)
        prompt = re.sub(r"图\s*(\d+)", lambda m: "<Picture %s>" % m.group(1), prompt)

        def _rp(m):
            k = int(m.group(1))
            if 1 <= k <= len(local_imgs):
                g = global_imgs.index(local_imgs[k - 1]) + 1
                return "<Picture %d>" % g
            return ""
        prompt = re.sub(r"<Picture\s*(\d+)\s*>", _rp, prompt)

    _labels = json.loads("[]")
    if local_auds:
        prompt = re.sub(r"[（(]\s*音频\s*(\d+)\s*[)）]", r"<Audio \1>", prompt)
        prompt = re.sub(r"音频\s*(\d+)", r"<Audio \1>", prompt)
        def _ra(m):
            k = int(m.group(1))
            if 1 <= k <= len(local_auds):
                g = global_auds.index(local_auds[k - 1]) + 1
                return "<Audio %d>" % g
            return ""
        prompt = re.sub(r"<Audio\s*(\d+)\s*>", _ra, prompt)
    return prompt


def _gen_group(job_id, group_segs, common, sub):
    
    anchor = group_segs[0]
    anchor_no = anchor["seg_no"]
    seg_model = _job_video_model(job_id)

    _c0 = _db()
    try:
        _cur = _c0.execute(
            "SELECT started_at FROM lv_segments WHERE job_id=? AND seg_no=?", (job_id, anchor_no)
        ).fetchone()
    finally:
        _c0.close()
    if not (_cur and _cur["started_at"]):
        for s in group_segs:
            _update_seg(job_id, s["seg_no"], started_at=time.time())

    for s in group_segs:
        _update_seg(job_id, s["seg_no"], model=seg_model)

    _res_list = _allowed_resolutions(seg_model)
    anchor_size = (anchor.get("resolution") or "").strip() or (_res_list[0] if _res_list else "720P")
    anchor_aspect = (anchor.get("aspect_ratio") or "").strip() or "16:9"


    global_imgs, global_auds = [], []
    seg_payloads = []
    _lo, _hi = _seg_bounds(seg_model)
    for idx, s in enumerate(group_segs):
        _imgs = _real_refs(s.get("images_urls"))
        _auds = _real_refs(s.get("audio_urls"))
        for x in _imgs:
            if x not in global_imgs: global_imgs.append(x)
        for x in _auds:
            if x not in global_auds: global_auds.append(x)
        seconds = max(_lo, min(_hi, int(s["seconds"] or 5)))
        prompt = _translate_group_prompt(s["prompt"], _imgs, _auds, global_imgs, global_auds,
                                         slot0_is_tail=_slot0_is_tail(s))
        seg_payloads.append({
            "prompt": prompt, "seconds": seconds,
            "negative_prompt": s.get("negative_prompt") or "",
            "images": _imgs, "audios": _auds,
            "start_image": s.get("start_image"), "end_image": s.get("end_image"),
            "continuity": idx > 0,
        })
    mode = "reference" if (global_imgs or global_auds) else "text"





    _why = _ref_overflow(global_imgs, global_auds, seg_model)
    if _why:
        return False, None, None, (
            "同批各组参考素材超限，已中止提交（该批含组 %s）：%s。"
            "同批各组单独看可能都没超，是这条续接链的去重并集超出了该模型上限 —— "
            "整链必须一起提交，请重新生成分镜后再试。"
            % ("、".join(str(s["seg_no"]) for s in group_segs), _why))
    _common = dict(common or {})



    _common.update({"mode": mode, "aspect_ratio": anchor_aspect, "size": anchor_size,
                    "images": global_imgs, "audios": global_auds})

    is_paid = "flash" not in (seg_model or "")
    max_attempts = 3 if is_paid else 6
    poll_timeout = 1200 if is_paid else 600

    video_id = None
    _last_err = ""

    for _gs in group_segs:
        _set_seg_phase(job_id, _gs["seg_no"], "submitting")
    for attempt in range(max_attempts):
        if _job_cancelled(job_id):
            return False, None, None, "任务已停止（cancel），中止提交"
        try:
            resp = sub.submit_group(seg_payloads, _common)
        except Exception as e:
            _last_err = f"提交异常 {type(e).__name__}: {e}"
            if _cancelable_sleep(job_id, SEG_GAP_SEC):
                return False, None, None, "任务已停止（cancel），中止重试提交"
            continue
        if resp.status_code == 429:
            _last_err = "429 限流"
            gap = min(_JOB_GAP.get(job_id, SEG_GAP_SEC) * 2, _GAP_MAX_SEC)
            _JOB_GAP[job_id] = gap
            for _gs in group_segs:
                _set_job_qstate(job_id, "retry", seg_no=_gs["seg_no"], attempt=attempt + 1)
            if _cancelable_sleep(job_id, gap):
                return False, None, None, "任务已停止（cancel），中止重试提交"
            continue
        if resp.status_code >= 500:
            try:
                detail = resp.json()
            except Exception:
                detail = resp.text

            _fatal = _fatal_submit_error(detail)
            if _fatal:
                print(f"[ERROR] 确定性错误({resp.status_code}) job={job_id} 续接组seg#"
                      f"{[s['seg_no'] for s in group_segs]} 不重试: {_fatal}", flush=True)
                return False, None, None, f"生成服务拒绝（{_fatal}）：确定性错误，未重试"
            _last_err = f"生成服务 {resp.status_code}: {str(detail)[:200]}"
            gap = min(_JOB_GAP.get(job_id, SEG_GAP_SEC) * 2, _GAP_MAX_SEC)
            _JOB_GAP[job_id] = gap
            for _gs in group_segs:
                _set_job_qstate(job_id, "retry", seg_no=_gs["seg_no"], attempt=attempt + 1)
            if _cancelable_sleep(job_id, gap):
                return False, None, None, "任务已停止（cancel），中止重试提交"
            continue
        if resp.status_code != 200:
            try:
                detail = resp.json()
            except Exception:
                detail = resp.text
            return False, None, None, f"生成服务拒绝({resp.status_code}): {detail}"
        body = resp.json()
        video_id = body.get("video_id") or body.get("id") or body.get("task_id")
        break
    if not video_id:
        return False, None, None, f"创建续接组任务失败（已自动重试{max_attempts}次）：{_last_err or '限流/网络'}"


    _init_state, _init_run = sub.accepted_state(video_id)
    for _gs in group_segs:
        _set_job_qstate(job_id, _init_state, seg_no=_gs["seg_no"], mark_run=_init_run)


    _JOB_LAST_SUBMIT[job_id] = time.time()
    _JOB_GAP[job_id] = _submit_gap_base(seg_model)
    for s in group_segs:
        _update_seg(job_id, s["seg_no"], video_id=video_id, status="processing", updated_at=time.time())

    status, video_url = sub.poll(video_id, timeout=poll_timeout,
                                 should_stop=lambda: _job_cancelled(job_id),
        on_state=lambda st: [_set_job_qstate(job_id, st, seg_no=_gs["seg_no"], mark_run=(st == "running")) for _gs in group_segs])
    if status == "cancelled":
        return False, None, None, "任务已停止（cancel），中止轮询"
    if status != "completed" or not video_url:
        return False, None, None, f"续接组轮询未完成: {status}"

    out_dir = os.path.join(JOBS_DIR, job_id)
    os.makedirs(out_dir, exist_ok=True)
    local = os.path.join(out_dir, f"seg_{anchor_no:02d}.mp4")

    for _gs in group_segs:
        _set_seg_phase(job_id, _gs["seg_no"], "downloading")
    try:
        _download(video_url, local)
    except Exception as e:
        return False, None, None, f"下载失败: {e}"





    _register_segment_asset(job_id, anchor_no, local,
                            extra_meta={"cost": getattr(sub, "last_cost", None)})
    _update_seg(job_id, anchor_no, status="completed", local_path=_rel_to_root(local),
                video_id=video_id, tail_frame=None, finished_at=time.time(), phase="completed", phase_attempt=0)

    for s in group_segs[1:]:
        _update_seg(job_id, s["seg_no"], status="completed", local_path=_rel_to_root(local),
                    video_id=video_id, tail_frame=None, finished_at=time.time(), phase="completed", phase_attempt=0)
    return True, local, None, None



_JOB_THREADS = {}






_JOB_QSTATE = {}


def _set_job_qstate(job_id, state, seg_no=None, attempt=None, mark_run=False):
    
    if state in ("queued", "retry", "running", "submitting", "downloading"):
        _JOB_QSTATE[job_id] = state
    try:
        con = _db()
        try:
            con.execute("UPDATE lv_jobs SET phase_detail=? WHERE id=?", (state, job_id))
            if seg_no is not None:
                if attempt is not None:
                    con.execute("UPDATE lv_segments SET phase=?, phase_attempt=? WHERE job_id=? AND seg_no=?",
                                (state, int(attempt), job_id, seg_no))
                else:
                    con.execute("UPDATE lv_segments SET phase=? WHERE job_id=? AND seg_no=?",
                                (state, job_id, seg_no))


                if mark_run and state == "running":
                    con.execute(
                        "UPDATE lv_segments SET run_started_at=? "
                        "WHERE job_id=? AND seg_no=? AND (run_started_at IS NULL OR run_started_at=0)",
                        (time.time(), job_id, seg_no))
            con.commit()
        finally:
            con.close()
    except Exception:
        pass


def _fatal_submit_error(detail):
    
    if isinstance(detail, dict):
        code = str(detail.get("code", "") or "")
        msg = str(detail.get("msg") or detail.get("message") or detail.get("error") or "")

        if not msg and isinstance(detail.get("data"), dict):
            msg = str(detail["data"].get("msg") or detail["data"].get("error") or "")
    else:
        code, msg = "", str(detail)
    blob = (code + " " + msg).lower()

    fatal_kw = ("余额不足", "欠费", "积分不足", "额度不足", "付费积分", "insufficient balance",
                "insufficient credit", "insufficient quota", "out of credit", "out of balance",
                "balance is insufficient", "quota exceeded", "invalid api key", "api key is invalid",
                "unauthorized", "invalid token", "authentication failed")
    hit = any(k in blob for k in fatal_kw) or code in ("821",)
    if not hit:
        return None



    return (_human_error(msg) or _human_error(str(code)) or "确定性业务错误")[:300]


def _jobwide_fatal(err):
    
    t = str(err or "")
    if not t:
        return False
    import re as _re
    return bool(_re.search(
        r"确定性错误|未重试|余额不足|欠费|积分不足|额度不足|付费积分|insufficient|out of credit|"
        r"quota exceeded|unauthorized|invalid api key|invalid token|authentication failed|"
        r"密钥|鉴权|未配置|参数非法|invalid parameter", t, _re.I))


def _set_seg_phase(job_id, seg_no, phase, attempt=None):
    
    try:
        con = _db()
        try:
            if attempt is not None:
                con.execute("UPDATE lv_segments SET phase=?, phase_attempt=? WHERE job_id=? AND seg_no=?",
                            (phase, int(attempt), job_id, seg_no))
            else:
                con.execute("UPDATE lv_segments SET phase=? WHERE job_id=? AND seg_no=?",
                            (phase, job_id, seg_no))
            con.commit()
        finally:
            con.close()
    except Exception:
        pass





_JOB_LAST_SUBMIT = {}
_JOB_GAP = {}


def _resume_done_seg(seg, lp):
    
    return bool(seg.get("status") == "completed" and lp and os.path.exists(lp))


def _has_live_executor(job_id):
    
    for _k, _t in list(_JOB_THREADS.items()):
        _kj = _k[0] if isinstance(_k, tuple) else _k
        if _kj == job_id and getattr(_t, "is_alive", lambda: False)():
            return True
    return False


def _ensure_running(job_id, only_nos=None, prev_status=None):
    
    if _has_live_executor(job_id):
        return False
    th = threading.Thread(target=_run_job, args=(job_id, only_nos, prev_status), daemon=True)
    _JOB_THREADS[job_id] = th
    th.start()
    return True


def _run_job(job_id, only_nos=None, prev_status=None):
    
    _JOB_THREADS[job_id] = threading.current_thread()
    con = _db()
    try:



        _job_row = con.execute("SELECT * FROM lv_jobs WHERE id=?", (job_id,)).fetchone()
        job = dict(_job_row) if _job_row else None
        seg_list = [dict(r) for r in con.execute(
            "SELECT * FROM lv_segments WHERE job_id=? ORDER BY seg_no", (job_id,)
        ).fetchall()]
    finally:
        con.close()
    if not job:
        return


    _scope_tx = "全部段"
    if only_nos is not None:
        _only = set(int(x) for x in only_nos)
        seg_list = [s for s in seg_list if s["seg_no"] in _only]
        _scope_tx = "指定段 " + "/".join(str(n) for n in sorted(_only))
        print(f"[PIPE] 任务 {job_id} 单卡提交范围：{_scope_tx}（共 {len(seg_list)} 段，不顺带提交其它段）",
              flush=True)
        if not seg_list:
            _JOB_THREADS.pop(job_id, None)
            return

    out_dir = os.path.join(JOBS_DIR, job_id)
    os.makedirs(out_dir, exist_ok=True)
    tails = {}
    seg_paths = {}
    results = {}
    state = {"stop_emit": False, "cancelled": False}
    _JOB_GAP[job_id] = _submit_gap_base(_job_video_model(job_id))





    from . import providers as _lvprov
    _sub = _lvprov.get_submitter(_job_video_model(job_id))
    _supports_group = bool(getattr(_sub, "supports_native_multi_segment", False))









    for seg in seg_list:
        lp = _seg_path(seg.get("local_path"))
        if _resume_done_seg(seg, lp):



            if _supports_group:
                tails[seg["seg_no"]] = None
            else:
                tails[seg["seg_no"]] = seg.get("tail_frame") or _extract_tail_frame(lp)
            seg_paths[seg["seg_no"]] = lp

            _JOB_LAST_SUBMIT[job_id] = time.time() - SEG_GAP_SEC




    _common_base = dict(_h3_job_opts(job_id))
    _common_base["sessionId"] = (job.get("session_id") or "").strip() or None

    _seg_index = {s["seg_no"]: i for i, s in enumerate(seg_list)}
    units = []
    if _supports_group:



        buckets = []
        for s in seg_list:
            if buckets and s.get("is_continuation"):
                buckets[-1].append(s)
            else:
                buckets.append([s])
        for grp_segs in buckets:
            if len(grp_segs) > 1:
                _gc = dict(_common_base)
                _gc["refine"], _gc["face"] = _h3_post_opts(grp_segs[0])
                units.append({"type": "group", "segs": grp_segs,
                              "nos": [x["seg_no"] for x in grp_segs], "common": _gc})
            else:
                units.append({"type": "seg", "segs": grp_segs,
                              "nos": [grp_segs[0]["seg_no"]]})
    else:
        for s in seg_list:
            units.append({"type": "seg", "segs": [s], "nos": [s["seg_no"]]})

    def _cancelled():
        return _job_cancelled(job_id)

    def _gate():
        
        while not state["cancelled"]:
            now = time.time()
            anchor = _JOB_LAST_SUBMIT.get(job_id)
            if anchor is None:
                _JOB_LAST_SUBMIT[job_id] = now
                return
            wait = _JOB_GAP.get(job_id, SEG_GAP_SEC) - (now - anchor)
            if wait <= 0:
                _JOB_LAST_SUBMIT[job_id] = now
                return
            time.sleep(min(wait, 2.0))

    def _worker(unit, prev_tail=None):
        
        try:
            if unit["type"] == "group":
                anchor = unit["segs"][0]




                if anchor.get("video_id") and anchor.get("status") == "processing":
                    ok, local, tail, err = _resume_group(job_id, unit["segs"])
                else:
                    ok, local, tail, err = _gen_group(job_id, unit["segs"], unit["common"], _sub)
            else:
                seg = unit["segs"][0]


                if seg.get("video_id") and seg.get("status") == "processing":
                    ok, local, tail, err = _resume_segment(job_id, seg)
                else:
                    ok, local, tail, err = _gen_segment(job_id, seg, prev_tail)
        except Exception as e:
            ok, local, tail, err = False, None, None, f"生成线程异常 {type(e).__name__}: {e}"
        if ok:
            for s in unit["segs"]:
                tails[s["seg_no"]] = tail
                seg_paths[s["seg_no"]] = local
                results[s["seg_no"]] = {"ok": True, "local": local, "tail": tail, "err": None}


            if unit["type"] == "seg":
                seg = unit["segs"][0]
                _update_seg(job_id, seg["seg_no"], status="completed",
                            local_path=_rel_to_root(local), tail_frame=tail, finished_at=time.time(),
                            phase="completed", phase_attempt=0)
        else:
            _wide = _jobwide_fatal(err)
            for s in unit["segs"]:
                results[s["seg_no"]] = {"ok": False, "local": None, "tail": None, "err": err}

                if _cancelled():
                    _update_seg(job_id, s["seg_no"], status="cancelled", error=err, phase="cancelled")
                else:
                    _update_seg(job_id, s["seg_no"], status="failed", error=err, phase="failed")
                    if _wide:
                        state["stop_emit"] = True
            _nos_txt = "/".join(str(s["seg_no"]) for s in unit["segs"])
            if _cancelled():
                pass
            elif _wide:
                print(f"[PIPE] ⛔ 整链同因必败 job={job_id} seg#{_nos_txt}：停发剩余段"
                      f"（继续提交只会同样失败）: {err[:120]}", flush=True)
            else:


                print(f"[PIPE] ⚠ 单段失败（不影响其余镜头） job={job_id} seg#{_nos_txt}："
                      f"{err[:120]} —— 继续发射其余单元", flush=True)

    threads = []
    emitted = set()

    def _emit(unit, prev_tail=None):
        t = threading.Thread(target=_worker, args=(unit, prev_tail), daemon=True)
        threads.append(t)
        t.start()
        for n in unit["nos"]:
            emitted.add(n)
        _kind = "续接组" if unit["type"] == "group" else "单段"
        alive = sum(1 for x in threads if x.is_alive())
        print(f"[PIPE] 发射 {_kind}（seg#{'/'.join(str(n) for n in unit['nos'])}，"
              f"已处理 {len(emitted | set(seg_paths))}/{len(seg_list)}，在飞 {alive}）", flush=True)



    _last_hb = 0.0
    _idle = 0
    while not state["stop_emit"] and not state["cancelled"]:
        try:

            if time.time() - _last_hb >= 30:
                print(f"[PIPE] 心跳：已发射={sorted(emitted)} 完成={sorted(seg_paths)} "
                      f"stop_emit={state['stop_emit']}", flush=True)
                _last_hb = time.time()

            if len(emitted | set(seg_paths)) >= len(seg_list):
                break
            if _cancelled():
                state["cancelled"] = True
                print(f"[INFO] 任务 {job_id} 已 cancelled，中止后续段发射", flush=True)
                break
            picked = None
            for idx, unit in enumerate(units):

                if set(unit["nos"]) <= (emitted | set(seg_paths)):
                    continue
                if unit["type"] == "group":


                    picked = (unit, None)
                else:
                    seg = unit["segs"][0]
                    sidx = _seg_index[seg["seg_no"]]
                    if seg["is_continuation"] and sidx > 0:
                        dep_no = seg_list[sidx - 1]["seg_no"]
                        if dep_no not in tails:
                            continue
                        picked = (unit, tails[dep_no])
                    else:
                        picked = (unit, None)
                break
            if picked is None:



                if sum(1 for x in threads if x.is_alive()) == 0:
                    _idle += 1
                    if _idle >= 3:
                        print(f"[PIPE] 无可发射单元且在飞为 0（依赖段已失败）→ 结束调度 job={job_id}，"
                              f"未发射={sorted(set(x for u in units for x in u['nos']) - (emitted | set(seg_paths)))}",
                              flush=True)
                        break
                else:
                    _idle = 0
                time.sleep(2)
                continue
            _idle = 0
            unit, prev_tail = picked
            _gate()
            if state["stop_emit"] or state["cancelled"]:
                break
            _emit(unit, prev_tail)
        except Exception:


            import traceback as _tb
            print(f"[PIPE] ⚠️ 调度循环异常（已捕获继续）：\n{_tb.format_exc()}", flush=True)
            time.sleep(2)

    for t in threads:
        t.join()

    if state["cancelled"]:

        _JOB_THREADS.pop(job_id, None)
        _JOB_LAST_SUBMIT.pop(job_id, None); _JOB_GAP.pop(job_id, None)
        return





    _still_owned = True
    con = _db()
    try:
        _cur = con.execute("SELECT status FROM lv_jobs WHERE id=?", (job_id,)).fetchone()
        _still_owned = bool(_cur) and _cur["status"] == "processing"
    finally:
        con.close()
    if not _still_owned:
        print(f"[INFO] 任务 {job_id} 已非 processing（外部已重置/删除），本轮生成结果作废，不写终态",
              flush=True)
        _JOB_THREADS.pop(job_id, None)
        _JOB_LAST_SUBMIT.pop(job_id, None); _JOB_GAP.pop(job_id, None)
        return

    failed = [n for n, r in results.items() if not r["ok"]]
    ok = (not failed) and len(seg_paths) == len(seg_list)






    if ok and only_nos is not None:
        con = _db()
        try:
            _all_segs = con.execute(
                "SELECT seg_no,local_path,status FROM lv_segments WHERE job_id=?", (job_id,)
            ).fetchall()
        finally:
            con.close()
        _unfinished = [s for s in _all_segs
                       if s["status"] != "completed"
                       and not (s["local_path"] and os.path.exists(_seg_path(s["local_path"])))]
        if _unfinished:


            _back = prev_status if prev_status in ("draft", "failed", "cancelled", "completed") else "failed"
            _update_job(job_id, status=_back, error=None)
            print(f"[PIPE] 单镜提交收尾 job={job_id} seg#{sorted(_only) if only_nos else '-'}: "
                  f"全任务还有 {len(_unfinished)} 段未完成，不拼片，任务回 {_back}", flush=True)
            ok = False
            _JOB_THREADS.pop(job_id, None)
            _JOB_LAST_SUBMIT.pop(job_id, None); _JOB_GAP.pop(job_id, None)
            return
    if ok:




        ordered = list(dict.fromkeys(seg_paths[k] for k in sorted(seg_paths)))
        final_url = _concat_and_register(job_id, out_dir, ordered)
        _update_job(job_id, status="completed", final_url=final_url, error=None)


        _clear_tail_frames(job_id)










        _share = {}
        for p in seg_paths.values():
            _share[p] = _share.get(p, 0) + 1
        _probed = {}
        for k in sorted(seg_paths):
            p = seg_paths[k]
            if _share.get(p, 1) > 1:
                continue
            if p in _probed:
                d = _probed[p]
            else:
                d = _probe_duration(p)
                _probed[p] = d
            if d:
                con = _db()
                try:
                    con.execute("UPDATE lv_segments SET real_seconds=? WHERE job_id=? AND seg_no=?",
                                (d, job_id, k))
                    con.commit()
                finally:
                    con.close()
    else:



        _fail_err = ""
        for _n in sorted(failed)[:1]:
            _fail_err = str(results.get(_n, {}).get("err") or "")
        _update_job(job_id, status="failed", error=_fail_err or "部分片段生成失败")
    _JOB_THREADS.pop(job_id, None)
    _JOB_LAST_SUBMIT.pop(job_id, None); _JOB_GAP.pop(job_id, None)


def _update_seg(job_id, seg_no, **fields):
    fields["updated_at"] = time.time()
    cols = ", ".join(f"{k}=?" for k in fields)
    vals = list(fields.values()) + [job_id, seg_no]
    con = _db()
    try:
        con.execute(f"UPDATE lv_segments SET {cols} WHERE job_id=? AND seg_no=?", vals)
        con.commit()
    finally:
        con.close()


def _seg_jsonl(d, k):
    
    v = d.get(k) if isinstance(d, dict) else None
    if v is None or v == "":
        return []
    if isinstance(v, list):
        return v
    try:
        x = json.loads(v)
        return x if isinstance(x, list) else []
    except Exception:
        return []


def _update_job(job_id, **fields):





    _st = fields.get("status")
    if _st and "finished_at" not in fields:
        if _st == "processing":
            fields["finished_at"] = None
            if "started_at" not in fields:
                _c = _db()
                try:
                    _r = _c.execute("SELECT started_at FROM lv_jobs WHERE id=?", (job_id,)).fetchone()
                    if not (_r and _r["started_at"]):
                        fields["started_at"] = time.time()
                except sqlite3.OperationalError:
                    fields["started_at"] = time.time()
                finally:
                    _c.close()
        elif _st in ("completed", "failed", "cancelled"):
            fields["finished_at"] = time.time()
    fields["updated_at"] = time.time()
    cols = ", ".join(f"{k}=?" for k in fields)
    vals = list(fields.values()) + [job_id]
    con = _db()
    try:
        con.execute(f"UPDATE lv_jobs SET {cols} WHERE id=?", vals)
        con.commit()
    finally:
        con.close()




    if fields.get("status") == "completed":
        try:
            _register_lv_outputs(job_id)
        except Exception as e:
            print(f"[warn] 长视频对账登记失败（不影响任务）job={job_id}: {e}", flush=True)







_H3_GUIDE_DIR = os.path.join(_ROOT, "prompts", "h3-prompt-writing", "references")
_H3_GUIDES = {
    "ref": os.path.join(_H3_GUIDE_DIR, "ref-zh.txt"),
    "base": os.path.join(_H3_GUIDE_DIR, "base-zh.txt"),
}
_H3_OUTPUT_DIRECTIVE = (
    "请严格按 system 指南定义的结构与写法改写下面的分镜提示词。"
    "字段名、引用标签（<Picture N>/<Audio N>/<Video N>/<Subject N>）、时间戳格式，"
    "以及 <d> 内台词/歌词的原语言一律保持原样，不翻译、不改写；"
    "只输出指南规定的段落，不要附加任何说明或前后缀。"
)


def _h3_mode_directive(guide, mode):
    
    if guide == "ref":
        return "本次为全参考生成（Ref2VA）：只按 system 指南的六段结构输出。"
    if str(mode or "").strip().lower() == "keyframe":
        return ("本次为首尾帧生成（I2VA / FL2VA / L2VA）：只按 system 指南中与实际收到的"
                "首帧/尾帧相符的那一节输出；其它模式的对齐首行不得出现。")

    return ("本次为纯文字生成（T2VA）：没有参考素材，只按 system 指南中 T2VA 一节输出；"
            "图片对齐首行属于首尾帧模式，本次不得出现。")


def _h3_pick_guide(mode, materials):
    
    m = str(mode or "").strip().lower()
    if m == "ref":
        return "ref"
    if m == "keyframe" or m == "text":
        return "base"
    if m == "reference":
        return "ref" if materials else "base"
    return "ref" if materials else "base"


def _shot_opt_err(raw) -> str:
    
    s = " ".join(str(raw or "").split())
    low = s.lower()
    if "too many 500" in low or ("max retries" in low and "500" in low):
        tip = "文本模型上游连续返回 500，自动重试后仍失败（服务暂时不可用），请稍后重试"
    elif "429" in low or "rate limit" in low or "too many requests" in low:
        tip = "文本模型触发限流，请稍后重试或切换服务商设置里的服务商"
    elif "timeout" in low or "timed out" in low:
        tip = "文本模型请求超时，请稍后重试"
    elif "invalid image" in low or "image format" in low or "image_url" in low:
        tip = "文本模型拒绝了图片素材，请检查参考图是否可读取"
    elif "connection" in low or "ssl" in low or "certificate" in low:
        tip = "文本模型连接失败，请检查网络与服务商配置"
    else:
        tip = "文本模型调用失败"
    return tip + ("；原始信息：" + s[:180] if s else "")


def _h3_optimize_core(prompt, materials, on_delta=None, mode=None):
    
    import server.llm as _llm
    prompt = prompt or ""
    if not isinstance(prompt, str) or not prompt.strip():
        return None, "缺少待优化的提示词"
    _ok, _why = _llm.configured("storyboard")
    if not _ok:
        return None, (_why or "尚未配置文本模型访问密钥（服务商设置或 .env）")
    _guide = _h3_pick_guide(mode, materials)
    try:
        with io.open(_H3_GUIDES[_guide], encoding="utf-8") as f:
            sys_prompt = f.read()
    except OSError as e:
        return None, "H3 中文规约（%s）读取失败：%s" % (_guide, e)










    _KIND2TAG = {"image": "Picture", "audio": "Audio", "video": "Video"}
    lines = []
    imgs = []
    img_ids = []
    for m in (materials or []):
        if not isinstance(m, dict):
            continue
        kind = _KIND2TAG.get(str(m.get("kind") or ""), "Audio")
        idx = m.get("idx")
        label = m.get("label") or m.get("name") or ""
        note = ""
        if kind == "Picture":
            u = str(m.get("url") or "")
            b64 = _local_to_b64(u, max_side=1024) if u else ""
            ok_img = b64.startswith("data:image/") or (
                b64.startswith(("http://", "https://")) and not _unreachable_for_upstream(b64))
            if ok_img:
                imgs.append(b64)
                img_ids.append("<%s %s>" % (kind, idx))
            else:
                note = "（无可用真图，未附图）"
        lines.append("<%s %s> = %s%s" % (kind, idx, label, note))
    img_order = "、".join(img_ids) if img_ids else "（本次无可用真图）"
    user_text = (
        _H3_OUTPUT_DIRECTIVE + "\n\n" + _h3_mode_directive(_guide, mode) + "\n\n"
        "参考素材：\n" + ("\n".join(lines) or "（无）")
        + "\n\n附图按 " + img_order + " 的顺序排列；未列出的编号没有可用真图，"
        "按文字登记理解，不要臆造画面。\n\n分镜提示词：\n" + prompt
    )
    user_content = [{"type": "text", "text": user_text}]
    for b64 in imgs:
        user_content.append({"type": "image_url", "image_url": {"url": b64}})
    messages = [{"role": "system", "content": sys_prompt},
                {"role": "user", "content": user_content}]
    print("[SHOT-OPT] 输入=%d字 真图=%d张 规范=%s(mode=%s) 后端=%s 模型=%s" % (
        len(prompt), len(user_content) - 1, _guide, mode or "(缺省)",
        _llm.route("storyboard"), _llm.default_model("storyboard")), flush=True)
    if on_delta is None:

        try:
            r = _llm.chat("storyboard", messages=messages, temperature=0.2, timeout=(60, 900))
        except Exception as e:
            return None, _shot_opt_err(e)
        if r.status_code != 200:
            return None, "文本模型返回 %s；%s" % (r.status_code, _shot_opt_err(r.text[:300]))
        try:
            content = (r.json()["choices"][0]["message"].get("content") or "").strip()
        except Exception as e:
            return None, "文本模型回包解析失败：%s" % e
    else:


        try:
            r = _llm.chat("storyboard", messages=messages, temperature=0.2,
                          stream=True, timeout=(60, 900))
        except Exception as e:
            return None, _shot_opt_err(e)
        if r.status_code != 200:
            try:
                _raw = r.content[:300].decode("utf-8", errors="replace")
            except Exception:
                _raw = ""
            return None, "文本模型返回 %s；%s" % (r.status_code, _shot_opt_err(_raw))
        acc = ""
        try:
            for raw in r.iter_lines(decode_unicode=False):
                if not raw:
                    continue
                line = raw.decode("utf-8", errors="replace").strip()
                if not line.startswith("data:"):
                    continue
                chunk = line[5:].strip()
                if chunk == "[DONE]":
                    break
                try:
                    obj = json.loads(chunk)
                except Exception:
                    continue
                c = ((obj.get("choices") or [{}])[0].get("delta") or {}).get("content")
                if not c:
                    continue

                if acc and c.startswith(acc) and len(c) > len(acc):
                    inc = c[len(acc):]
                elif acc and c == acc and len(acc) >= 64:
                    inc = ""
                else:
                    inc = c
                if inc:
                    acc += inc
                    try:
                        on_delta(inc)
                    except Exception:
                        pass
        except Exception as e:
            return None, _shot_opt_err(e)
        content = acc.strip()
    if not content:
        return None, "文本模型返回空内容（疑似上游限流/过载），请重试"
    return content, None


def _h3_optimize_stream(prompt, materials, on_delta, mode=None):
    
    return _h3_optimize_core(prompt, materials, on_delta=on_delta, mode=mode)


@lv_bp.route("/optimize-shot-prompt", methods=["POST"])
def api_optimize_shot_prompt():
    
    data = request.get_json(silent=True) or {}
    prompt = data.get("prompt") or ""
    materials = data.get("materials") or []
    mode = data.get("mode")
    content, err = _h3_optimize_core(prompt, materials, mode=mode)
    if err:
        if err.startswith("缺少"):
            return jsonify(error=err), 400
        if "尚未配置" in err:
            return jsonify(error=err), 500
        return jsonify(error=err), 502
    return jsonify(prompt=content)


@lv_bp.route("/optimizer", methods=["POST"])
def api_optimizer():
    


    import server.llm as _llm
    try:
        _ok, _why = _llm.configured()
    except Exception:
        _ok, _why = (bool(_cfg_key()), "")
    if not _ok:
        return jsonify(error=_why or "尚未配置访问密钥（服务商设置或 .env）"), 500
    data = request.get_json(silent=True) or {}
    script = (data.get("script") or "").strip()
    job_id = (data.get("job_id") or "").strip() or None


    _req_id = (request.headers.get("X-Opt-Req-Id") or "").strip()
    def _progress(stage, detail=None):
        _opt_progress_set(_req_id, stage, detail)
    _progress("prepare", {})


    llm_model = _llm.default_model()
    print(f"[OPT-诊断] 统一模型后端={_llm.route()} -> 实际采用={llm_model!r}", flush=True)
    if not script:
        return jsonify(error="缺少 script"), 400




    video_model = (data.get("video_model") or "").strip() or None
    if video_model and video_model not in _cfg_video_models():
        print(f"[OPT-诊断] 分镜模型 {video_model!r} 不属于当前生效家，回落 {_cfg_video_model()!r}", flush=True)
        video_model = None
    rows = _load_registry_rows(job_id)
    try:


        result = _optimize_checked(script, rows, llm_model, video_model)
    except ShotBudgetViolation as e:
        _progress("error", {"error": str(e)[:200]})

        return jsonify(error=str(e)), 400
    except RuntimeError as e:
        _progress("error", {"error": str(e)[:200]})

        import traceback as _tb
        return jsonify(error=str(e),
                       detail="优化器调用失败：长脚本偶发（网络超时 / 模型未走工具）。请直接重试；"
                              "若反复出现可缩短脚本或拆段提交。",
                       trace=_tb.format_exc(limit=4)), 502
    except Exception as e:
        _progress("error", {"error": str(e)[:200]})
        import traceback as _tb
        return jsonify(error=f"优化失败：{e}", trace=_tb.format_exc(limit=4)), 500


    if isinstance(result, dict):
        result["llm_model"] = llm_model


        result["video_model"] = video_model or _cfg_video_model()
        result["sec_bounds"] = list(_seg_bounds(video_model))
        _assign_group_no(result.get("shots"), result["video_model"])
        _gate = _shot_budget_gate(result.get("shots"), result["video_model"])
        if _gate:
            _progress("error", {"error": _gate[:200]})
            return jsonify(error=_gate), 400
    _progress("done", {"shots": len(result.get("shots") or []) if isinstance(result, dict) else 0})
    return jsonify(result)


@lv_bp.route("/optimizer/progress", methods=["GET"])
def api_optimizer_progress():
    
    _rid = (request.args.get("req_id") or "").strip()
    if not _rid:
        return jsonify(error="缺少 req_id"), 400
    return jsonify(_opt_progress_get(_rid) or {"stage": "prepare", "detail": {}})


def _seg_submitted(row):
    
    if row is None:
        return False
    return (row["status"] or "") in ("processing", "completed")


@lv_bp.route("/jobs", methods=["POST"])
def api_create_job():
    
    if not _cfg_key():
        return jsonify(error="尚未配置访问密钥（服务商设置或 .env）"), 500
    data = request.get_json(silent=True) or {}
    script = (data.get("script") or "").strip()
    shots = data.get("shots")
    job_id = (data.get("job_id") or "").strip() or None


    _seg_nos_raw = data.get("seg_nos")
    try:
        seg_nos = set(int(x) for x in _seg_nos_raw) if isinstance(_seg_nos_raw, list) else None
    except (TypeError, ValueError):
        seg_nos = None
    full_rebuild = str(data.get("full", "")).lower() in ("1", "true", "yes")






    _raw_gp = data.get("gen_params")
    if _raw_gp is None and job_id:
        _gc = _db()
        try:
            _gr = _gc.execute("SELECT gen_params_json FROM lv_jobs WHERE id=?", (job_id,)).fetchone()
        finally:
            _gc.close()
        if _gr and _gr["gen_params_json"]:
            try:
                _raw_gp = json.loads(_gr["gen_params_json"])
            except Exception:
                _raw_gp = None
    gen_params = _norm_gen_params(_raw_gp)

    if not shots:
        if not script:
            return jsonify(error="需要 script 或 shots"), 400
        rows = _load_registry_rows(job_id)
        try:



            _sb_model = (gen_params["model"] if gen_params["model"] in _cfg_video_models()
                         else _cfg_video_model())
            opt = _optimize_checked(script, rows, video_model=_sb_model)
            shots = opt["shots"]
        except ShotBudgetViolation as e:
            return jsonify(error=str(e)), 400
        except Exception as e:
            return jsonify(error=f"优化失败：{e}"), 500
    if not shots:
        return jsonify(error="未产出分镜"), 400


    _assign_group_no(shots, gen_params["model"])


    _gate = _shot_budget_gate(shots, gen_params["model"])
    if _gate:
        return jsonify(error=_gate), 400

    assets_json = json.dumps(_pack_assets(data.get("assets", [])), ensure_ascii=False)
    shots_json = json.dumps(shots, ensure_ascii=False)
    gen_params_json = json.dumps(gen_params, ensure_ascii=False)




    _name_provided = "name" in data
    name = None
    _old_hist = {}
    _touched = 0
    _incremental = (seg_nos is not None)



    _prev_status = None
    con = _db()
    try:
        existing = job_id and con.execute(
            "SELECT id,status FROM lv_jobs WHERE id=?", (job_id,)
        ).fetchone()
        if existing:
            _prev_status = existing["status"]







            if existing["status"] == "processing":
                return jsonify(error="该任务正在生成中，请等待完成后再操作"), 409
            _proc = con.execute(
                "SELECT COUNT(*) c FROM lv_segments WHERE job_id=? AND status='processing'",
                (job_id,),
            ).fetchone()["c"]
            if _proc and full_rebuild:
                return jsonify(error=f"该任务有 {_proc} 个段落正在重提，请等待其完成后再重新生成全部"), 409


            for _r in con.execute(
                "SELECT seg_no,prompt,prompt_history FROM lv_segments WHERE job_id=? AND prompt_history IS NOT NULL",
                (job_id,),
            ):
                if _r["prompt_history"]:
                    _old_hist[_r["seg_no"]] = _r["prompt_history"]

            _existing_segs = {}
            for _r in con.execute("SELECT * FROM lv_segments WHERE job_id=?", (job_id,)):
                _existing_segs[_r["seg_no"]] = _r
            if full_rebuild:
                con.execute("DELETE FROM lv_segments WHERE job_id=?", (job_id,))
                _existing_segs = {}
            if _name_provided:
                name = (data.get("name") or "").strip()[:60] or None
            else:

                _cur = con.execute("SELECT name FROM lv_jobs WHERE id=?", (job_id,)).fetchone()
                name = _cur["name"] if _cur else None


            con.execute(
                "UPDATE lv_jobs SET status=?, stage=?, script=?, segment_count=?, assets_json=?, shots_json=?, gen_params_json=?, name=?, final_url=NULL, updated_at=? WHERE id=?",
                ("processing", "生成中", script, len(shots), assets_json, shots_json, gen_params_json, name, time.time(), job_id),
            )
        else:
            job_id = uuid.uuid4().hex[:12]
            if _name_provided:
                _ins_name = (data.get("name") or "").strip()[:60] or None
            else:
                _t = time.gmtime(time.time() + 8 * 3600)
                _ins_name = f"任务 {_t.tm_mon}/{_t.tm_mday} {_t.tm_hour:02d}:{_t.tm_min:02d}"
            con.execute(
                "INSERT INTO lv_jobs(id,script,status,stage,segment_count,assets_json,shots_json,gen_params_json,name,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (job_id, script, "processing", "生成中", len(shots), assets_json, shots_json, gen_params_json, _ins_name, time.time(), time.time()),
            )
            _existing_segs = {}



        con.execute(
            "UPDATE lv_jobs SET instance_tier=?, accel=?, quality_tier=? WHERE id=?",
            (gen_params.get("instance_tier"), gen_params.get("accel"), gen_params.get("quality_tier"), job_id),
        )

        seg_aspect = gen_params.get("aspect_ratio") or ""
        seg_resolution = gen_params.get("resolution") or ""



        for idx, s in enumerate(shots, start=1):

            if seg_nos is not None and idx not in seg_nos:
                continue
            _old = _existing_segs.get(idx)

            if _old is not None and _seg_submitted(_old):
                continue
            aspect = (s.get("aspect_ratio") or "").strip() or seg_aspect
            resolution = (s.get("resolution") or "").strip() or seg_resolution
            try:
                _sec = int(s.get("estimated_seconds") or 5)
            except (TypeError, ValueError):
                _sec = 5
            _post_refine = json.dumps(s.get("post_refine") or {}, ensure_ascii=False) if s.get("post_refine") else None
            _post_face = json.dumps(s.get("post_face") or {}, ensure_ascii=False) if s.get("post_face") else None
            _grp = str(s.get("group_no") or idx)
            if _old is not None:


                con.execute(
                    """UPDATE lv_segments SET shot_no=?,is_continuation=?,prompt=?,seconds=?,
                       images_keys=?,images_urls=?,audio_urls=?,audio=?,mode=?,aspect_ratio=?,resolution=?,
                       status='pending',started_at=0,run_started_at=0,error=NULL,video_id=NULL,video_url=NULL,
                       local_path=NULL,tail_frame=NULL,updated_at=?,post_refine=?,post_face=?,group_id=?
                       WHERE job_id=? AND seg_no=?""",
                    (
                        s.get("shot_no", idx), 1 if s.get("is_continuation") else 0,
                        s.get("prompt", ""), _sec,
                        json.dumps(s.get("images", []), ensure_ascii=False),
                        json.dumps(s.get("images_urls", []), ensure_ascii=False),
                        json.dumps(s.get("audio_urls", []), ensure_ascii=False),
                        json.dumps(s.get("audio", []), ensure_ascii=False),
                        s.get("mode", "reference"), aspect, resolution,
                        time.time(), _post_refine, _post_face, _grp, job_id, idx,
                    ),
                )
            else:
                con.execute(
                    """INSERT INTO lv_segments(job_id,seg_no,shot_no,is_continuation,prompt,seconds,
                       images_keys,images_urls,audio_urls,audio,mode,aspect_ratio,resolution,status,started_at,created_at,updated_at,prompt_history,
                       post_refine,post_face,group_id)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        job_id, idx, s.get("shot_no", idx),
                        1 if s.get("is_continuation") else 0,
                        s.get("prompt", ""), _sec,
                        json.dumps(s.get("images", []), ensure_ascii=False),
                        json.dumps(s.get("images_urls", []), ensure_ascii=False),
                        json.dumps(s.get("audio_urls", []), ensure_ascii=False),
                        json.dumps(s.get("audio", []), ensure_ascii=False),
                        s.get("mode", "reference"),
                        aspect, resolution,
                        "pending", 0.0, time.time(), time.time(),
                        _old_hist.get(idx),



                        _post_refine, _post_face, _grp,
                    ),
                )
            _touched += 1


        if _incremental and _touched == 0:
            con.execute("UPDATE lv_jobs SET status=? WHERE id=?", ("completed", job_id))

        if full_rebuild or not _existing_segs:




            try:
                _purge_stale_seg_files(job_id, len(shots))
            except Exception as e:
                logging.getLogger(__name__).warning("清理多余段文件异常 %s: %s", job_id, e)

        _sid = (data.get("session_id") or data.get("sessionId") or "").strip()
        if job_id and _sid:
            con.execute("UPDATE lv_jobs SET session_id=? WHERE id=?", (_sid, job_id))
        con.commit()
    finally:
        con.close()





    _run_scope = None if (seg_nos is None or full_rebuild) else set(seg_nos)
    if not (_incremental and _touched == 0):
        _ensure_running(job_id, _run_scope, _prev_status)

    return jsonify(segment_count=len(shots), status="processing",
                   **_job_state_payload(job_id))


@lv_bp.route("/jobs/draft", methods=["POST"])
def api_save_draft():
    
    data = request.get_json(silent=True) or {}
    job_id = data.get("job_id")
    stage = data.get("stage") or "素材登记"
    script = data.get("script", "")
    assets = data.get("assets", [])
    shots = data.get("shots", [])

    gen_params = _norm_gen_params(data.get("gen_params"))





    _has_name_in_payload = "name" in data
    if _has_name_in_payload:
        _new_name = (data.get("name") or "").strip()[:60] or None
    else:
        _new_name = None


    _assign_group_no(shots, gen_params["model"])
    _gate = _shot_budget_gate(shots, gen_params["model"])
    if _gate:
        return jsonify(error=_gate), 400
    assets_json = json.dumps(_pack_assets(assets), ensure_ascii=False)
    shots_json = json.dumps(shots, ensure_ascii=False)
    gen_params_json = json.dumps(gen_params, ensure_ascii=False)
    con = _db()
    try:
        row = job_id and con.execute("SELECT id FROM lv_jobs WHERE id=?", (job_id,)).fetchone()
        if row:
            if _has_name_in_payload:
                con.execute(
                    "UPDATE lv_jobs SET stage=?, script=?, assets_json=?, shots_json=?, segment_count=?, gen_params_json=?, name=?, updated_at=? WHERE id=?",
                    (stage, script, assets_json, shots_json, len(shots), gen_params_json, _new_name, time.time(), job_id),
                )
            else:
                con.execute(
                    "UPDATE lv_jobs SET stage=?, script=?, assets_json=?, shots_json=?, segment_count=?, gen_params_json=?, updated_at=? WHERE id=?",
                    (stage, script, assets_json, shots_json, len(shots), gen_params_json, time.time(), job_id),
                )
        else:
            job_id = uuid.uuid4().hex[:12]
            if _has_name_in_payload:
                _ins_name = _new_name
            else:

                _t = time.gmtime(time.time() + 8 * 3600)
                _ins_name = f"任务 {_t.tm_mon}/{_t.tm_mday} {_t.tm_hour:02d}:{_t.tm_min:02d}"
            con.execute(
                "INSERT INTO lv_jobs(id,script,status,stage,segment_count,assets_json,shots_json,gen_params_json,name,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (job_id, script, "draft", stage, len(shots), assets_json, shots_json, gen_params_json, _ins_name, time.time(), time.time()),
            )

        _sid = (data.get("session_id") or data.get("sessionId") or "").strip() if isinstance(data, dict) else ""
        if job_id and _sid:
            con.execute("UPDATE lv_jobs SET session_id=? WHERE id=?", (_sid, job_id))


        _mirror_h3_job_cols(con, job_id, gen_params)
        con.commit()
    finally:
        con.close()



    return jsonify(status="draft", stage=stage, gen_params=gen_params,
                   **_job_state_payload(job_id))


@lv_bp.route("/jobs/<job_id>", methods=["GET"])
def api_get_job(job_id):
    con = _db()
    try:
        job = con.execute("SELECT * FROM lv_jobs WHERE id=?", (job_id,)).fetchone()
        if not job:
            return jsonify(error="not found"), 404



        segs = con.execute(
            "SELECT " + _SEG_COLS + "FROM lv_segments WHERE job_id=? ORDER BY seg_no", (job_id,)
        ).fetchall()
    finally:
        con.close()
    def _jsonl(d, k):
        v = d.get(k)
        if v is None or v == "":
            return []
        if isinstance(v, list):
            return v
        try:
            return json.loads(v)
        except Exception:
            return []
    job = dict(job)
    _shots = _jsonl(job, "shots_json")
    _model = _stored_model(job.get("gen_params_json"))
    _assign_group_no(_shots, _model)
    seg_norm = []
    for s in segs:
        s = dict(s)
        s["audio"] = _jsonl(s, "audio")
        s["audio_urls"] = _jsonl(s, "audio_urls")
        s["images_keys"] = _jsonl(s, "images_keys")
        s["images_urls"] = [_norm_asset_url(u) for u in _jsonl(s, "images_urls")]
        s["audio_urls"] = [_norm_asset_url(u) for u in s.get("audio_urls") or []]
        s["prompt_history"] = _jsonl(s, "prompt_history")
        seg_norm.append(s)




    _amap = {}
    try:
        _acon = _db()
        try:
            for _r in _acon.execute("SELECT name, meta FROM assets WHERE job_id=?", (job_id,)):
                _fn = (_r["name"] or "").rsplit("/", 1)[-1]
                if not (_fn.startswith("seg_") and _fn.endswith(".mp4")):
                    continue
                try:
                    _m = json.loads(_r["meta"] or "{}")
                except Exception:
                    continue
                _pl = _m.get("payload") or {}
                _amap[_fn] = {"model": _m.get("model"),
                              "aspect_ratio": _m.get("ratio") or _pl.get("aspect_ratio"),
                              "resolution": _pl.get("size"),

                              "cost": _m.get("cost")}
        finally:
            _acon.close()
    except sqlite3.OperationalError:
        _amap = {}
    for _s in seg_norm:



        _lf = (_s.get("local_path") or "").replace("\\", "/").rsplit("/", 1)[-1]
        _info = (_amap.get(_lf) if _lf else None) or _amap.get("seg_%02d.mp4" % int(_s.get("seg_no") or 0))
        if _info:
            _s["model"] = _info["model"]
            _s["aspect_ratio"] = _info["aspect_ratio"]
            _s["resolution"] = _info["resolution"]

            _s["cost"] = _info["cost"]



    _qstate = _JOB_QSTATE.get(job_id) or job.get("phase_detail")



    _jstate = _job_state(job, seg_norm)


    _segments_with_state(job, seg_norm, job_id)






    try:
        _by_no = {}
        for _sg in seg_norm:
            try:
                _no = int(_sg.get("seg_no") or 0)
            except (TypeError, ValueError):
                _no = 0
            if _no:
                _by_no[_no] = _sg
        for _sh in _shots:
            if str(_sh.get("prompt") or "").strip():
                continue
            try:
                _no = int(_sh.get("shot_no") or 0)
            except (TypeError, ValueError):
                _no = 0
            _sg = _by_no.get(_no)
            if not _sg:
                continue
            if _sg.get("status") != "completed" or not (_sg.get("prompt") or "").strip():
                continue
            if not (_sg.get("local_path") or _sg.get("final_url")):
                continue
            _sh["prompt"] = _sg["prompt"]
    except Exception:
        pass
    return jsonify(
        job=job,
        segments=seg_norm,
        final_url=job.get("final_url"),
        script=job.get("script"),

        state=_jstate,

        stage=_jstate["label"],

        queue_state=_qstate,
        assets=_attach_appearance(json.loads(job.get("assets_json") or "[]")),
        shots=_shots,
        shots_budget_error=_shot_budget_gate(_shots, _model),
        gen_params=_norm_gen_params(json.loads(job.get("gen_params_json") or "{}")),
    )


_DRAFT_STAGES = ("素材登记", "分镜预览")


def _derive_stage(status, stored, seg_count=0):
    
    st = (status or "").strip()
    if st == "completed":
        return "成片预览"
    if st == "cancelled":
        return "已停止"
    if st == "failed":
        return "失败"
    if st in ("processing", "pending", "running"):
        return (stored or "").strip() or "生成中"
    _s = (stored or "").strip()
    if _s in _DRAFT_STAGES:
        return _s
    return "分镜预览" if seg_count else "素材登记"




















def _fmt_dur(sec):
    
    sec = max(0, int(sec or 0))
    m, s = divmod(sec, 60)
    return ("%d分%d秒" % (m, s)) if m else ("%d秒" % s)



_PHASE_LABEL = {
    "submitting": "提交中",
    "queued": "平台排队中",
    "running": "生成中",
    "downloading": "下载中",
    "retry": "退避重试",
    "failed": "失败",
    "completed": "已完成",
    "cancelled": "已停止",
}


def _human_error(raw):
    
    import re as _re
    txt = str(raw or "").strip()
    if not txt:
        return ""

    txt = _re.sub(r"\bRunningHub\b", "生成服务", txt, flags=_re.I)
    mark = "（确定性错误，未重试）" if _re.search(r"确定性错误|未重试", txt) else ""
    msg = ""

    try:
        o = json.loads(txt)
        if isinstance(o, dict):
            for k in ("msg", "message", "error"):
                v = o.get(k)
                if isinstance(v, str) and v.strip():
                    msg = v.strip()
                    break
    except Exception:
        pass

    if not msg:
        cands = _re.findall(r"[\"']msg[\"']\s*:\s*[\"']([^\"']{2,})[\"']", txt)
        if not cands:
            cands = _re.findall(r"[\"'](?:message|error)[\"']\s*:\s*[\"']([^\"']{2,})[\"']", txt)
        if cands:
            msg = min(cands, key=len)
    if msg:
        out = msg + mark
        return out[:240] + "…" if len(out) > 240 else out



    return txt[:300] + "…" if len(txt) > 300 else txt


def _seg_state(seg, job_status=None, group_head=None):
    
    seg = seg or {}
    st = (seg.get("status") or "pending")
    ph = (seg.get("phase") or "").strip()

    if st == "cancelled" or (job_status == "cancelled" and st == "pending"):
        label = "已停止"
        ph_eff = "cancelled"
    elif st == "completed":
        label, ph_eff = "已完成", "completed"
    elif st == "failed":
        label, ph_eff = "失败", "failed"
    elif st == "processing":


        if ph in _PHASE_LABEL and ph not in ("failed", "completed", "cancelled", "skipped"):
            if ph == "retry":
                n = seg.get("phase_attempt") or 1
                try:
                    n = max(1, int(n))
                except Exception:
                    n = 1
                label = "退避重试 %d/3" % n
            else:
                label = _PHASE_LABEL[ph]
            ph_eff = ph
        else:
            label, ph_eff = "生成中", "running"
    else:





        if job_status == "failed":
            label, ph_eff = "未生成（已中止）", "skipped"
        else:
            label, ph_eff = "排队中", "queued"

    _no = seg.get("seg_no")
    _member = bool(group_head) and group_head != _no
    _skipped = (st == "pending" and job_status == "failed")
    _retryable = st in ("failed", "cancelled") or _skipped

    _rlabel = ("重试本段" if st == "failed"
               else "生成本段" if _skipped
               else "重新生成本段" if st == "cancelled" else "")







    _dur_txt = ""
    _t0 = seg.get("run_started_at") or seg.get("started_at")
    if st == "completed":
        _e_at = seg.get("finished_at") or seg.get("updated_at") or 0
        if _t0 and _e_at >= _t0:
            _dur_txt = " · 耗时" + _fmt_dur(_e_at - _t0)
    elif st == "processing" and ph_eff == "running" and _t0:
        _dur_txt = " · 已" + _fmt_dur(time.time() - _t0)
    return {
        "status": st,
        "duration_text": _dur_txt,
        "phase": ph_eff,
        "phase_attempt": seg.get("phase_attempt"),
        "label": label,

        "detail": _human_error(seg.get("error")) if st in ("failed", "cancelled") else "",
        "error": seg.get("error"),

        "can_retry": bool(_retryable and not _member),
        "retry_label": ("" if _member else _rlabel),
        "skipped": _skipped,

        "can_regen": bool(not _member),
        "retry_owner": (group_head if _member else _no),
        "is_group_member": _member,
    }


def _job_state(job, segs=None):
    
    job = job or {}
    st = (job.get("status") or "draft").strip()
    phase = (job.get("phase_detail") or "").strip()
    segs = segs or []
    total = job.get("segment_count") or len(segs) or 0
    done = sum(1 for s in segs if (s.get("status") or "") == "completed")
    _fail_segs = [s for s in segs if (s.get("status") or "") == "failed"]
    _skip_segs = [s for s in segs if (s.get("status") or "") == "pending"]
    _fail_nos = sorted({int(s.get("seg_no")) for s in _fail_segs if s.get("seg_no")})
    if st == "completed":
        label, ph_eff = "已完成", "completed"
    elif st == "failed":
        label, ph_eff = "失败", "failed"
    elif st == "cancelled":
        label, ph_eff = "已停止", "cancelled"
    elif st in ("processing", "pending", "running"):
        if phase in _PHASE_LABEL and phase not in ("failed", "completed", "cancelled"):
            if phase == "retry":
                n = job.get("phase_attempt") or 1
                try:
                    n = max(1, int(n))
                except Exception:
                    n = 1
                label = "退避重试 %d/3" % n
            else:
                label = _PHASE_LABEL[phase]
            ph_eff = phase
        else:
            label, ph_eff = "生成中", "running"
    else:
        label = (job.get("stage") or "").strip()
        if label not in _DRAFT_STAGES:
            label = "分镜预览" if total else "素材登记"
        ph_eff = ""

    terminal = st in ("completed", "failed", "cancelled")
    _now = time.time()
    s_at = job.get("started_at") or 0
    f_at = job.get("finished_at") or 0
    if not s_at:
        _starts = [x.get("started_at") for x in segs if x.get("started_at")]
        s_at = min(_starts) if _starts else 0
    if terminal and not f_at:
        _fin = [(x.get("finished_at") or x.get("updated_at")) for x in segs
                if (x.get("finished_at") or x.get("updated_at"))]
        f_at = max(_fin) if _fin else (job.get("updated_at") or 0)












    _units = {}
    for x in segs:
        _xs = (x.get("status") or "").strip()
        _xp = (x.get("phase") or "").strip()
        _t0 = x.get("run_started_at") or x.get("started_at") or 0
        if not _t0:
            continue
        if _xs in ("completed", "failed", "cancelled"):
            _te = x.get("finished_at") or x.get("updated_at") or 0
            _is_term = True
        elif _xs in ("processing", "running") and _xp == "running":
            _te = _now
            _is_term = False
        else:
            continue
        if not _te:
            continue
        _key = (x.get("video_id") or "").strip() or ("seg:" + str(x.get("seg_no")))
        _u = _units.setdefault(_key, {"t0": _t0, "te": _te, "all_term": True})
        _u["t0"] = min(_u["t0"], _t0)
        _u["te"] = max(_u["te"], _te)
        _u["all_term"] = _u["all_term"] and _is_term
    _unit_prod = [max(0.0, u["te"] - u["t0"]) for u in _units.values()]
    elapsed = int(sum(_unit_prod))
    eta = None
    if st in ("processing", "pending", "running"):

        _done_units = [d for d, u in zip(_unit_prod, _units.values()) if u["all_term"]]
        _remain_units = max(0, len(_units) - len(_done_units))
        if _remain_units:
            avg = (sum(_done_units) / len(_done_units)) if _done_units else 95
            eta = int(_remain_units * avg)



    _detail = ""
    if st in ("failed", "cancelled"):
        _main = _human_error(job.get("error"))
        if st == "failed" and (not _main or _main.startswith("部分片段")):
            for _s in _fail_segs:
                _cand = _human_error(_s.get("error"))
                if _cand:
                    _main = _cand
                    break


        if _fail_nos:
            _head = "第 %s 段" % "、".join(str(n) for n in _fail_nos)
        else:
            _head = ""
        _detail = (_head + "：" + _main) if (_head and _main) else (_main or _head)
        if _skip_segs:
            _detail = (_detail + "；" if _detail else "") + "另有 %d 段未生成" % len(_skip_segs)
    return {





        "job_id": job.get("id"),
        "status": st,
        "phase": ph_eff,
        "label": label,
        "detail": _detail,
        "done": done,
        "total": total,

        "failed": len(_fail_segs),
        "skipped": len(_skip_segs),
        "error": job.get("error"),

        "started_at": s_at,
        "finished_at": f_at if terminal else None,
        "elapsed": elapsed,


        "eta": eta,
    }


def _segments_with_state(job, segs, job_id):
    
    _grp_head = {}
    try:
        _model = _job_video_model(job_id)
        if not _ref_budget(_model)[2]:
            for _unit in _group_units([dict(x) for x in segs], _model):
                _nos = [u.get("seg_no") for u in _unit if isinstance(u, dict) and u.get("seg_no")]
                if _nos:
                    for _n in _nos:
                        _grp_head[_n] = min(_nos)
    except Exception as _e:
        print(f"[warn] 组归属计算失败 job={job_id}: {_e}", flush=True)
    _jst = (job or {}).get("status")
    for _s in segs:
        _s["state"] = _seg_state(_s, _jst, _grp_head.get(_s.get("seg_no")))
    return segs


_SEG_COLS = (
    "seg_no,shot_no,is_continuation,prompt,seconds,status,local_path,video_id,video_url,error,mode,"
    "audio,audio_urls,images_keys,images_urls,started_at,finished_at,run_started_at,real_seconds,created_at,updated_at,prompt_history,"
    "post_refine,post_face,phase,phase_attempt,"




    "model,aspect_ratio,resolution,group_id,tail_frame "
)


def _job_state_payload(job_id):
    
    con = _db()
    try:
        _row = con.execute("SELECT * FROM lv_jobs WHERE id=?", (job_id,)).fetchone()
        if not _row:
            return {}
        job = dict(_row)
        segs = [dict(s) for s in con.execute(
            "SELECT " + _SEG_COLS + "FROM lv_segments WHERE job_id=? ORDER BY seg_no", (job_id,)
        ).fetchall()]
    finally:
        con.close()
    for _s in segs:
        for _k in ("audio", "audio_urls", "images_keys", "images_urls", "prompt_history"):
            _v = _s.get(_k)
            if isinstance(_v, str) and _v:
                try:
                    _s[_k] = json.loads(_v)
                except Exception:
                    _s[_k] = []
            elif _v is None:
                _s[_k] = []
    _segments_with_state(job, segs, job_id)


    return {"job_id": job_id, "state": _job_state(job, segs), "segments": segs}


@lv_bp.route("/jobs", methods=["GET"])
def api_list_jobs():
    
    import datetime as _dt
    con = _db()
    try:
        rows = con.execute(
            "SELECT id,status,stage,segment_count,created_at,updated_at,error,name,phase_detail "
            "FROM lv_jobs ORDER BY created_at DESC"
        ).fetchall()
        items = []
        for j in rows:
            j = dict(j)



            _segs = [dict(s) for s in con.execute(
                "SELECT " + _SEG_COLS + "FROM lv_segments WHERE job_id=? ORDER BY seg_no", (j["id"],)
            ).fetchall()]


            state = _job_state(j, _segs)


            _name = (j.get("name") or "").strip()
            if not _name:
                _local = _dt.datetime.utcfromtimestamp(j["created_at"]) + _dt.timedelta(hours=8)
                _name = f"任务 {_local.month}/{_local.day} {_local.hour:02d}:{_local.minute:02d}"
            items.append({
                "job_id": j["id"],
                "status": j["status"],
                "name": _name,
                "segment_count": state["total"],
                "created_at": j["created_at"],

                "state": state,

                "stage": state["label"],
                "done_count": state["done"],
                "error": j["error"],
            })
    finally:
        con.close()
    return jsonify(jobs=items)


@lv_bp.route("/jobs/<job_id>", methods=["PATCH"])
def api_patch_job(job_id):
    
    data = request.get_json(silent=True) or {}
    name = data.get("name")
    if not isinstance(name, str):
        return jsonify(error="name 必须是字符串"), 400
    name = name.strip()

    import logging as _lg
    _lg.warning(f"PATCH /api/jobs/{job_id} name_repr={name!r} len={len(name)}")


    if not name:
        return jsonify(error="任务名不能为空"), 400
    if len(name) > 60:
        return jsonify(error="name 长度需在 1–60 字符之间"), 400
    con = _db()
    try:
        row = con.execute("SELECT id FROM lv_jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            return jsonify(error="job not found"), 404
        con.execute("UPDATE lv_jobs SET name=?, updated_at=? WHERE id=?", (name, time.time(), job_id))
        con.commit()
    finally:
        con.close()
    return jsonify(ok=True, name=name)


@lv_bp.route("/jobs/<job_id>/resume", methods=["POST"])
def api_resume_job(job_id):
    
    con = _db()
    try:
        job = con.execute("SELECT id,status FROM lv_jobs WHERE id=?", (job_id,)).fetchone()
    finally:
        con.close()
    if not job:
        return jsonify(error="not found"), 404
    if job["status"] not in ("processing", "pending", "running"):
        return jsonify(ok=True, skipped=True, status=job["status"])
    _ensure_running(job_id)
    return jsonify(ok=True, **_job_state_payload(job_id))


@lv_bp.route("/jobs/<job_id>/cancel", methods=["POST"])
def api_cancel_job(job_id):
    
    con = _db()
    try:
        job = con.execute("SELECT id,status FROM lv_jobs WHERE id=?", (job_id,)).fetchone()
        if not job:
            return jsonify(error="not found"), 404
        if job["status"] in ("completed", "failed", "cancelled", "draft"):
            return jsonify(ok=True, skipped=True, status=job["status"])
        con.execute("UPDATE lv_jobs SET status='cancelled', updated_at=? WHERE id=?",
                    (time.time(), job_id))



        con.execute("UPDATE lv_segments SET status='cancelled', phase='cancelled', updated_at=? "
                    "WHERE job_id=? AND status='pending'", (time.time(), job_id))

        inflight = con.execute(
            "SELECT COUNT(*) c FROM lv_segments WHERE job_id=? AND status='processing'", (job_id,)
        ).fetchone()["c"]

        _vids = [r["video_id"] for r in con.execute(
            "SELECT DISTINCT video_id FROM lv_segments "
            "WHERE job_id=? AND status='processing' AND COALESCE(video_id,'')<>''", (job_id,))]
        con.commit()
    finally:
        con.close()




    remote_ok, remote_fail = 0, []
    remote_unsupported = 0
    _can_cancel = False
    if _vids:
        try:
            from . import providers as _lvprov
            _sub = _lvprov.get_submitter(_job_video_model(job_id))
            _can_cancel = bool(getattr(_sub, "supports_remote_cancel", False))
            for _v in _vids:
                if not _can_cancel:
                    remote_unsupported += 1
                    continue
                try:
                    _okc, _msg = _sub.cancel(_v)
                except Exception as _e:
                    _okc, _msg = False, f"{type(_e).__name__}: {_e}"
                if _okc:
                    remote_ok += 1
                else:
                    remote_fail.append({"video_id": _v, "error": _msg or "取消失败"})
        except Exception as _e:
            remote_fail.append({"video_id": "", "error": f"取消调用异常 {type(_e).__name__}: {_e}"})
    return jsonify(ok=True, status="cancelled", inflight=inflight,
                   remote_cancelled=remote_ok, remote_failed=remote_fail,
                   remote_unsupported=remote_unsupported,
                   cancel_supported=_can_cancel,
                   **_job_state_payload(job_id))


@lv_bp.route("/jobs/<job_id>/retry", methods=["POST"])
def api_retry_job(job_id):
    
    con = _db()
    try:
        job = con.execute("SELECT id,status FROM lv_jobs WHERE id=?", (job_id,)).fetchone()
        if not job:
            return jsonify(error="not found"), 404
        if job["status"] == "completed":
            return jsonify(ok=True, skipped=True, status="completed")


        _n_retry = con.execute(
            "SELECT COUNT(*) c FROM lv_segments WHERE job_id=? AND status IN ('failed','pending','cancelled')",
            (job_id,)
        ).fetchone()["c"]
        con.execute(
            "UPDATE lv_segments SET status='pending', error=NULL, started_at=0, run_started_at=0, video_id=NULL, "
            "phase=NULL, phase_attempt=0 "
            "WHERE job_id=? AND status IN ('failed','pending','cancelled')", (job_id,)
        )
        con.execute("UPDATE lv_jobs SET status='processing', error=NULL, phase_detail=NULL, updated_at=? WHERE id=?",
                    (time.time(), job_id))
        con.commit()
    finally:
        con.close()
    _ensure_running(job_id)
    return jsonify(ok=True, status="processing", retry_segments=_n_retry,
                   **_job_state_payload(job_id))







@lv_bp.route("/jobs/<job_id>/shots", methods=["POST"])
def api_save_shots(job_id):
    
    data = request.get_json(silent=True) or {}
    shots = data.get("shots")
    script = data.get("script")
    if not isinstance(shots, list) or not shots:
        return jsonify(error="shots 必须为非空数组"), 400
    con = _db()
    try:
        job = con.execute(
            "SELECT id, status, gen_params_json FROM lv_jobs WHERE id=?", (job_id,)
        ).fetchone()
        if not job:
            return jsonify(error="not found"), 404

        if job["status"] not in (None, "", "draft"):
            return jsonify(error="原任务已进入生成，迟到分镜不予写入"), 409

        _model = _stored_model(job["gen_params_json"])
        _assign_group_no(shots, _model)
        _gate = _shot_budget_gate(shots, _model)
        if _gate:
            return jsonify(error=_gate), 400
        if isinstance(script, str) and script:
            con.execute(
                "UPDATE lv_jobs SET shots_json=?, segment_count=?, stage=?, script=?, updated_at=? WHERE id=?",
                (json.dumps(shots, ensure_ascii=False), len(shots), "分镜预览", script, time.time(), job_id),
            )
        else:
            con.execute(
                "UPDATE lv_jobs SET shots_json=?, segment_count=?, stage=?, updated_at=? WHERE id=?",
                (json.dumps(shots, ensure_ascii=False), len(shots), "分镜预览", time.time(), job_id),
            )
        con.commit()
    finally:
        con.close()
    return jsonify(ok=True, job_id=job_id, shots=len(shots))









@lv_bp.route("/jobs/<job_id>/segment/<int:seg_no>/history/<int:idx>", methods=["DELETE"])
def api_delete_segment_history(job_id, seg_no, idx):
    
    data = request.get_json(silent=True) or {}
    video_ver = data.get("video_ver")
    ver = data.get("ver")
    con = _db()
    try:
        seg = con.execute(
            "SELECT prompt_history FROM lv_segments WHERE job_id=? AND seg_no=?",
            (job_id, seg_no),
        ).fetchone()
        if not seg:
            return jsonify(error="not found"), 404
        try:
            hist = json.loads(seg["prompt_history"] or "[]")
            if not isinstance(hist, list):
                hist = []
        except Exception:
            hist = []
        del_i = idx
        if ver is not None:
            del_i = next((i for i, h in enumerate(hist) if h.get("ver") == ver), idx)
        if del_i < 0 or del_i >= len(hist):
            return jsonify(error="版本不存在"), 404
        hist.pop(del_i)
        con.execute("UPDATE lv_segments SET prompt_history=? WHERE job_id=? AND seg_no=?",
                    (json.dumps(hist, ensure_ascii=False), job_id, seg_no))
        con.commit()
    finally:
        con.close()




    removed_video = None
    return jsonify(ok=True, removed_video=removed_video)



def _purge_stale_seg_files(job_id, keep_count):
    
    d = os.path.join(JOBS_DIR, job_id)
    if not os.path.isdir(d):
        return 0
    pat = re.compile(r"^seg_(\d+)(?:_v\d+)?\.mp4$")
    n = 0
    for f in os.listdir(d):
        m = pat.match(f)
        if not m:
            continue
        if int(m.group(1)) > keep_count:
            try:
                os.remove(os.path.join(d, f))
                n += 1
            except OSError as e:
                logging.getLogger(__name__).warning("清理多余段文件失败 %s: %s", f, e)
    if n:
        logging.getLogger(__name__).info("任务 %s：已清理 %d 个多余段文件（保留 %d 段）",
                                         job_id, n, keep_count)
    return n


def _seg_files(job_id, seg_no):
    
    d = os.path.join(JOBS_DIR, job_id)
    if not os.path.isdir(d):
        return []
    pat = re.compile(r"^seg_%02d(?:_v\d+)?\.mp4$" % seg_no)
    return [os.path.join(d, f) for f in os.listdir(d) if pat.match(f)]


def _remove_shot_data(job_id, index):
    
    try:
        index = int(index)
    except (TypeError, ValueError):
        return 400, {"error": "index 需为整数（被删镜头在 shots 中的下标，从 0 起）"}
    if index < 0:
        return 400, {"error": "index 不能为负"}
    drop_no = index + 1
    con = _db()
    try:
        job = con.execute("SELECT id,status FROM lv_jobs WHERE id=?", (job_id,)).fetchone()
        if not job:
            return 404, {"error": "not found", "job_id": job_id}
        if job["status"] != "draft":
            return 409, {"error": "已开始生成的任务不可删除镜头（请先「解锁编辑」）",
                         "status": job["status"]}
        rows = con.execute(
            "SELECT seg_no FROM lv_segments WHERE job_id=? ORDER BY seg_no", (job_id,)
        ).fetchall()
        seg_nos = [r["seg_no"] for r in rows]
        dropped_files = _seg_files(job_id, drop_no)
        if drop_no in seg_nos:
            con.execute("DELETE FROM lv_segments WHERE job_id=? AND seg_no=?", (job_id, drop_no))

        for n in [x for x in seg_nos if x > drop_no]:
            con.execute("UPDATE lv_segments SET seg_no=? WHERE job_id=? AND seg_no=?",
                        (n - 1, job_id, n))

        con.execute("UPDATE lv_jobs SET final_url=NULL, updated_at=? WHERE id=?", (time.time(), job_id))
        con.commit()
    finally:
        con.close()

    removed = 0
    try:
        for p in dropped_files:
            try:
                os.remove(p)
                removed += 1
            except OSError as e:
                logging.getLogger(__name__).warning("删除段文件失败 %s: %s", p, e)
        for n in sorted([x for x in seg_nos if x > drop_no]):
            for src in _seg_files(job_id, n):
                dst = re.sub(r"seg_%02d" % n, "seg_%02d" % (n - 1), os.path.basename(src))
                try:
                    os.replace(src, os.path.join(os.path.dirname(src), dst))
                except OSError as e:
                    logging.getLogger(__name__).warning("段文件改名失败 %s: %s", src, e)
        d = os.path.join(JOBS_DIR, job_id)
        for extra in ("final.mp4", "concat.txt"):
            p = os.path.join(d, extra)
            if os.path.isfile(p):
                try:
                    os.remove(p)
                except OSError:
                    pass
    except Exception as e:
        logging.getLogger(__name__).warning("删除镜头后的文件整理异常 %s: %s", job_id, e)
    return 200, {"ok": True, "job_id": job_id, "index": index,
                 "seg_no_dropped": drop_no, "files_removed": removed}


@lv_bp.route("/jobs/<job_id>/shots/remove", methods=["POST"])
def api_remove_shot(job_id):
    
    data = request.get_json(silent=True) or {}
    status, payload = _remove_shot_data(job_id, data.get("index"))
    return jsonify(payload), status







_APP_DB = os.environ.get("APP_DB_PATH") or os.path.join(_ROOT, "data", "app.db")


def _js_num_str(v):
    
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() else repr(v)
    return "" if v is None else str(v)


def _purge_session_refs(job_id):
    
    if not job_id or not os.path.isfile(_APP_DB):
        return 0
    removed = 0
    try:
        con = sqlite3.connect(_APP_DB, timeout=30)
        con.row_factory = sqlite3.Row
        try:
            for tbl in ("sessions", "agent_sessions"):
                try:
                    rows = con.execute("SELECT id, data FROM %s" % tbl).fetchall()
                except sqlite3.OperationalError:
                    continue
                for r in rows:
                    try:
                        obj = json.loads(r["data"] or "{}")
                    except Exception:
                        continue
                    msgs = obj.get("messages")
                    if not isinstance(msgs, list):
                        continue
                    idxs = [i for i, m in enumerate(msgs)
                            if isinstance(m, dict) and m.get("longvideoJob") == job_id]
                    if not idxs:
                        continue
                    hit = [msgs[i] for i in idxs]
                    _drop = set(idxs)
                    obj["messages"] = [m for i, m in enumerate(msgs) if i not in _drop]
                    obj.pop("deletedMsgs", None)
                    con.execute("UPDATE %s SET data=? WHERE id=?" % tbl,
                                (json.dumps(obj, ensure_ascii=False), r["id"]))
                    removed += len(hit)
            con.commit()
        finally:
            con.close()
    except Exception as e:
        logging.getLogger(__name__).warning("清理会话中的悬空任务引用失败 %s: %s", job_id, e)
    if removed:
        logging.getLogger(__name__).info("删除任务 %s：已清掉 %d 处会话引用气泡", job_id, removed)
    return removed


def _job_static_name(job_id, basename):
    
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", str(job_id))[:48]
    base = re.sub(r"[^A-Za-z0-9._-]", "_", str(basename))
    name = "%s__%s" % (safe, base)
    if os.path.exists(os.path.join(ASSETS_DIR, name)):
        stem, ext = os.path.splitext(name)
        name = "%s_%d%s" % (stem, int(time.time()), ext)
    return name


def _delete_job(job_id):
    
    con = _db()
    migrated, kept = 0, 0
    try:
        job = con.execute("SELECT id FROM lv_jobs WHERE id=?", (job_id,)).fetchone()
        if not job:
            return 404, {"error": "not found", "job_id": job_id}
        con.execute("DELETE FROM lv_segments WHERE job_id=?", (job_id,))

        priv = con.execute(
            "SELECT name,url FROM assets WHERE job_id=?", (job_id,)
        ).fetchall()
        dyn_prefix = "/api/jobs/%s/" % job_id
        for r in priv:
            u = r["url"] or ""
            new_url = None
            if u.startswith(dyn_prefix):

                src = os.path.join(JOBS_DIR, job_id, os.path.basename(u))
                static_name = _job_static_name(job_id, os.path.basename(u))
                if os.path.isfile(src):
                    try:
                        shutil.copy2(src, os.path.join(ASSETS_DIR, static_name))
                        new_url = "/assets/" + static_name
                        migrated += 1
                    except Exception as e:
                        logging.getLogger(__name__).warning(
                            "删除任务 %s：成片/分段迁移失败，保留原状 %s: %s", job_id, u, e)
            if new_url:
                con.execute("UPDATE assets SET job_id=NULL, url=? WHERE name=?",
                            (new_url, r["name"]))
            else:
                con.execute("UPDATE assets SET job_id=NULL WHERE name=?", (r["name"],))
                kept += 1
                logging.getLogger(__name__).info(
                    "删除任务 %s：资产 %s 已脱离任务，保留在资产库", job_id, r["name"])
        con.execute("DELETE FROM lv_jobs WHERE id=?", (job_id,))

        try:
            _assets_store.prune_orphan_subjects(con)
        except Exception:
            pass
        con.commit()
    finally:
        con.close()

    d = os.path.join(JOBS_DIR, job_id)
    if os.path.isdir(d):
        try:
            shutil.rmtree(d)
        except Exception as e:
            logging.getLogger(__name__).warning("删除任务目录失败 %s: %s", d, e)

    n_ref = _purge_session_refs(job_id)
    return 200, {"ok": True, "job_id": job_id, "sessionRefsRemoved": n_ref,
                 "assetsMigrated": migrated, "assetsKept": kept}


def sweep_orphan_job_dirs(jobs_dir=None, db_path=None, dry_run=True, verbose=True):
    
    root = jobs_dir or JOBS_DIR
    dbp = db_path or (os.getenv("APP_DB_PATH") or os.path.join(_ROOT, "data", "app.db"))
    if not os.path.isdir(root):
        return {"dirs": [], "count": 0, "dry_run": dry_run}
    live = set()
    try:
        con = sqlite3.connect("file:%s?mode=ro" % dbp.replace("\\", "/"), uri=True, timeout=30)
        try:
            live = {r[0] for r in con.execute("SELECT id FROM lv_jobs")}
        finally:
            con.close()
    except Exception as e:
        logging.getLogger(__name__).warning("扫孤儿任务目录：打不开库 %s: %s", dbp, e)
        return {"dirs": [], "count": 0, "dry_run": dry_run}
    root_real = os.path.realpath(root)
    orphans = []
    for name in sorted(os.listdir(root)):
        d = os.path.join(root, name)
        if not os.path.isdir(d):
            continue
        if name in live:
            continue
        if os.path.basename(d) != name:
            continue
        if os.path.dirname(os.path.realpath(d)) != root_real:
            continue
        orphans.append(name)
    if not dry_run:
        for name in orphans:
            d = os.path.join(root, name)
            try:
                shutil.rmtree(d)
            except Exception as e:
                logging.getLogger(__name__).warning("清孤儿任务目录失败 %s: %s", d, e)
    if verbose and orphans:
        print("  %s %d 个孤儿任务目录: %s"
              % ("[dry-run]" if dry_run else "[apply]", len(orphans), ", ".join(orphans[:8])))
    return {"dirs": orphans, "count": len(orphans), "dry_run": dry_run}


@lv_bp.route("/jobs/<job_id>", methods=["DELETE"])
def api_delete_job(job_id):
    
    status, payload = _delete_job(job_id)
    return jsonify(payload), status


@lv_bp.route("/jobs/delete_batch", methods=["POST"])
def api_delete_jobs_batch():
    
    data = request.get_json(silent=True) or {}
    ids = data.get("ids") or []
    if not isinstance(ids, list) or not ids:
        return jsonify(error="需要 ids 数组"), 400
    results = []
    for jid in ids:
        s, p = _delete_job(jid)
        results.append({"job_id": jid, "ok": s == 200, "error": p.get("error") if s != 200 else None})
    return jsonify(ok=sum(1 for r in results if r["ok"]), total=len(results), results=results)


def _regen_segment_worker(job_id, seg_no, seg, prev_tail, archive_ver=0, prev_status="failed"):
    



    _regen_key = (job_id, "regen", seg_no)
    _regen_me = threading.current_thread()
    _JOB_THREADS[_regen_key] = _regen_me
    try:




        if archive_ver and not _archive_segment_video(job_id, seg_no, archive_ver):
            _msg = "旧画面归档失败，已中止重新生成（旧视频未被覆盖，可重试）"
            _update_seg(job_id, seg_no, status="failed", error=_msg, phase="failed")
            _update_job(job_id, status="failed", error=_msg)
            print(f"[ERROR] 单段重提中止 job={job_id} seg#{seg_no}: {_msg}", flush=True)
            return
        success, local, tail, err = _gen_segment(job_id, seg, prev_tail)
        if not success:

            if _job_cancelled(job_id):
                _update_seg(job_id, seg_no, status="cancelled", error=err, phase="cancelled")
                print(f"[INFO] 单段重提随任务停止而中止 job={job_id} seg#{seg_no}", flush=True)
                return
            _update_seg(job_id, seg_no, status="failed", error=err, phase="failed")




            _update_job(job_id, status="failed", error=err)
            print(f"[INFO] 单段重提失败 job={job_id} seg#{seg_no}: {err}", flush=True)
            return
        _update_seg(job_id, seg_no, status="completed", local_path=_rel_to_root(local), tail_frame=tail,
                    finished_at=time.time(), phase="completed", phase_attempt=0)




        d = _probe_duration(local)
        if d:
            con = _db()
            try:
                con.execute("UPDATE lv_segments SET real_seconds=? WHERE job_id=? AND seg_no=?",
                            (d, job_id, seg_no))
                con.commit()
            finally:
                con.close()


        con = _db()
        try:
            unfinished = con.execute(
                "SELECT COUNT(*) c FROM lv_segments WHERE job_id=? AND status != 'completed'", (job_id,)
            ).fetchone()["c"]
        finally:
            con.close()
        if unfinished:

            _t = _JOB_THREADS.get(job_id)
            if _t and _t.is_alive():
                print(f"[INFO] 单段重提完成 job={job_id} seg#{seg_no}: 任务还有 {unfinished} 段未完成，成片待收尾", flush=True)
                return


            if not _job_cancelled(job_id) and prev_status in ("failed", "cancelled"):
                _update_job(job_id, status=prev_status)
            print(f"[INFO] 单段重提完成 job={job_id} seg#{seg_no}: 任务还有 {unfinished} 段未完成，"
                  f"主线已死 → 任务回 {prev_status}", flush=True)
            return
        con = _db()
        try:
            all_segs = con.execute(
                "SELECT seg_no,local_path,status FROM lv_segments WHERE job_id=? ORDER BY seg_no", (job_id,)
            ).fetchall()
        finally:
            con.close()
        out_dir = os.path.join(JOBS_DIR, job_id)
        seg_paths = {s["seg_no"]: _seg_path(s["local_path"]) for s in all_segs
                     if s["local_path"] and os.path.exists(_seg_path(s["local_path"]))}
        ordered = [seg_paths[k] for k in sorted(seg_paths)]
        final_url = _concat_and_register(job_id, out_dir, ordered)


        if not _job_cancelled(job_id):
            _update_job(job_id, status="completed", final_url=final_url, error=None)


        _clear_tail_frames(job_id)
        print(f"[INFO] 单段重提收尾 job={job_id}: 全部段完成，已重拼成片", flush=True)
    except Exception as e:

        try:
            _st = "cancelled" if _job_cancelled(job_id) else "failed"
            _update_seg(job_id, seg_no, status=_st, error=f"重提异常 {type(e).__name__}: {e}")
        except Exception:
            pass
        print(f"[ERROR] 单段重提异常 job={job_id} seg#{seg_no}: {type(e).__name__}: {e}", flush=True)
    finally:


        if _JOB_THREADS.get(_regen_key) is _regen_me:
            _JOB_THREADS.pop(_regen_key, None)


@lv_bp.route("/jobs/<job_id>/segment/<int:seg_no>/regen", methods=["POST"])
def api_regen_segment(job_id, seg_no):
    
    if not _cfg_key():
        return jsonify(error="尚未配置访问密钥（服务商设置或 .env）"), 500
    data = request.get_json(silent=True) or {}
    new_prompt = (data.get("prompt") or "").strip()
    con = _db()
    try:
        seg = con.execute(
            "SELECT * FROM lv_segments WHERE job_id=? AND seg_no=?", (job_id, seg_no)
        ).fetchone()
        if not seg:
            return jsonify(error="segment not found"), 404
        seg = dict(seg)
    finally:
        con.close()

    if seg["status"] == "processing":
        return jsonify(error="该段正在生成中，请稍候"), 409



    try:
        _rows = None
        con0 = _db()
        try:
            _rows = [dict(r) for r in con0.execute(
                "SELECT seg_no,is_continuation,group_id FROM lv_segments WHERE job_id=? ORDER BY seg_no",
                (job_id,)).fetchall()]
        finally:
            con0.close()
        if _rows and not _ref_budget(_job_video_model(job_id))[2]:
            for _u in _group_units(_rows, _job_video_model(job_id)):
                _nos = [x["seg_no"] for x in _u]
                if seg_no in _nos and min(_nos) != seg_no:
                    _h = min(_nos)
                    return jsonify(
                        error=f"第 {seg_no} 段属于续接组（整组一次提交，组首为第 {_h} 段），"
                              f"不能单独重提。请在第 {_h} 段卡片上重试整组。",
                        group_head=_h, seg_no=seg_no), 409
    except Exception as _e:
        print(f"[warn] 续接组重提校验跳过 job={job_id} seg={seg_no}: {_e}", flush=True)



    new_seconds = data.get("seconds")
    _sec_changed = False
    if new_seconds is not None:
        try:
            new_seconds = int(new_seconds)
        except (TypeError, ValueError):
            new_seconds = None
        _lo, _hi = _seg_bounds()
        if new_seconds is not None and _lo <= new_seconds <= _hi and new_seconds != seg["seconds"]:
            _sec_changed = True
    _prompt_changed = bool(new_prompt) and new_prompt != (seg.get("prompt") or "")








    _old_rf, _old_fc = _h3_post_opts(seg)
    _old_aspect = (seg.get("aspect_ratio") or "").strip()
    _old_res = (seg.get("resolution") or "").strip()
    _in_pr, _in_pf = data.get("post_refine"), data.get("post_face")
    _new_rf, _new_fc = _old_rf, _old_fc
    if _in_pr is not None or _in_pf is not None:

        _new_rf, _new_fc = _h3_post_opts({
            "post_refine": _old_rf if _in_pr is None else _in_pr,
            "post_face": _old_fc if _in_pf is None else _in_pf,
        })
    _new_aspect = (data.get("aspect_ratio") or "").strip() if isinstance(data.get("aspect_ratio"), str) else ""
    _new_res = (data.get("resolution") or "").strip().lower() if isinstance(data.get("resolution"), str) else ""


    _rm = _job_video_model(job_id)
    _new_res = _new_res if _new_res in _allowed_resolutions(_rm) else _old_res.lower()
    _new_aspect = _new_aspect if _new_aspect in _allowed_aspects(_rm, _new_res) else _old_aspect
    _param_changed = (_new_rf != _old_rf or _new_fc != _old_fc
                      or _new_aspect != _old_aspect or _new_res != _old_res.lower())






    _main_mp4 = os.path.join(JOBS_DIR, job_id, f"seg_{seg_no:02d}.mp4")
    _has_product = (seg.get("status") == "completed"
                    and os.path.isfile(_main_mp4) and os.path.getsize(_main_mp4) > 0)
    _archive_ver = 0
    if _has_product or _prompt_changed or _sec_changed or _param_changed:
        try:
            hist = json.loads(seg.get("prompt_history") or "[]")
            if not isinstance(hist, list):
                hist = []
        except Exception:
            hist = []








        _archive_gen_meta = _prov_meta(job_id, seg_no)[0]
        _snap_model = (seg.get("model") or "").strip()
        if _snap_model:
            _archive_gen_meta["model"] = _snap_model
        hist.append({
            "ver": max([h.get("ver") or 0 for h in hist] + [len(hist)]) + 1,
            "ts": time.time(),
            "prompt": seg.get("prompt") or "",
            "seconds": seg.get("seconds"),

            "images": _seg_jsonl(seg, "images_keys"),
            "images_urls": _seg_jsonl(seg, "images_urls"),
            "audio": _seg_jsonl(seg, "audio"),
            "audio_urls": _seg_jsonl(seg, "audio_urls"),



            "post_refine": _old_rf,
            "post_face": _old_fc,
            "aspect_ratio": _old_aspect,
            "resolution": _old_res,




            "model": (seg.get("model") or "").strip(),
            "mode": (seg.get("mode") or "").strip(),

            "job_opts": _h3_job_opts(job_id),










            "gen_meta": _archive_gen_meta,
        })
        _update_seg(job_id, seg_no, prompt_history=json.dumps(hist, ensure_ascii=False))

        _archive_ver = hist[-1]["ver"] if _has_product else 0
        print(f"[INFO] 重提留档 job={job_id} seg#{seg_no}: 稿 v{hist[-1]['ver']}，"
              f"画面归档={'是 v' + str(_archive_ver) if _archive_ver else '否（无产物）'}；"
              f"改稿={_prompt_changed} 改秒数={_sec_changed} 改参数={_param_changed}", flush=True)
    if new_prompt:
        seg["prompt"] = new_prompt
        _update_seg(job_id, seg_no, prompt=new_prompt)
    if _sec_changed:
        seg["seconds"] = new_seconds
        _update_seg(job_id, seg_no, seconds=new_seconds)



    if _param_changed:
        seg["post_refine"], seg["post_face"] = _new_rf, _new_fc
        seg["aspect_ratio"], seg["resolution"] = _new_aspect, _new_res
        _update_seg(job_id, seg_no,
                    post_refine=json.dumps(_new_rf, ensure_ascii=False),
                    post_face=json.dumps(_new_fc, ensure_ascii=False),
                    aspect_ratio=_new_aspect, resolution=_new_res)



    _gp_in = data.get("gen_params")
    if isinstance(_gp_in, dict) and _gp_in:
        _con_j = _db()
        try:
            _mirror_h3_job_cols(_con_j, job_id, _norm_gen_params(_gp_in))
            _con_j.commit()
        finally:
            _con_j.close()


    prev_tail = None
    if seg["is_continuation"]:
        con = _db()
        try:
            prev = con.execute(
                "SELECT tail_frame,local_path FROM lv_segments WHERE job_id=? AND seg_no<? ORDER BY seg_no DESC LIMIT 1",
                (job_id, seg_no),
            ).fetchone()
        finally:
            con.close()
        if prev:
            prev = dict(prev)
            prev_tail = prev.get("tail_frame") or (prev.get("local_path") and _extract_tail_frame(_seg_path(prev["local_path"])))



    _update_seg(job_id, seg_no, status="processing", error=None, started_at=time.time(),
                run_started_at=0, phase="submitting", phase_attempt=0)




    con = _db()
    try:
        _prev = con.execute("SELECT status FROM lv_jobs WHERE id=?", (job_id,)).fetchone()
        prev_status = _prev["status"] if _prev else "failed"
    finally:
        con.close()




    _update_job(job_id, status="processing", error=None, phase_detail=None)
    threading.Thread(target=_regen_segment_worker, args=(job_id, seg_no, seg, prev_tail, _archive_ver, prev_status), daemon=True).start()
    return jsonify(ok=True, seg_no=seg_no, status="processing",
                   **_job_state_payload(job_id))


@lv_bp.route("/jobs/<job_id>/segment/<int:seg_no>/history", methods=["GET"])
def api_segment_history(job_id, seg_no):
    
    con = _db()
    try:
        seg = con.execute(
            "SELECT prompt,seconds,images_keys,images_urls,audio,audio_urls,prompt_history,updated_at "
            "FROM lv_segments WHERE job_id=? AND seg_no=?",
            (job_id, seg_no),
        ).fetchone()
    finally:
        con.close()
    if not seg:
        return jsonify(error="segment not found"), 404
    seg = dict(seg)
    try:
        hist = json.loads(seg.get("prompt_history") or "[]")
        if not isinstance(hist, list):
            hist = []
    except Exception:
        hist = []

    for i, h in enumerate(hist):
        if not h.get("ver"):
            h["ver"] = i + 1
    current = {
        "prompt": seg.get("prompt") or "",
        "seconds": seg.get("seconds"),
        "updated_at": seg.get("updated_at"),
        "images": _seg_jsonl(seg, "images_keys"),
        "images_urls": _seg_jsonl(seg, "images_urls"),
        "audio": _seg_jsonl(seg, "audio"),
        "audio_urls": _seg_jsonl(seg, "audio_urls"),
    }


    out_dir = os.path.join(JOBS_DIR, job_id)
    videos = []
    _pat = re.compile(rf"seg_{seg_no:02d}_v(\d+)\.mp4$")
    if os.path.isdir(out_dir):
        for f in os.listdir(out_dir):
            m = _pat.search(f)
            if m:
                v = int(m.group(1))
                videos.append({"v": v, "url": f"/api/jobs/{job_id}/segment/{seg_no}/v/{v}.mp4"})
    videos.sort(key=lambda x: x["v"], reverse=True)
    return jsonify(history=hist, current=current, videos=videos)


@lv_bp.route("/jobs/<job_id>/segment/<int:seg_no>/v/<int:ver>.mp4")
def api_segment_version_mp4(job_id, seg_no, ver):
    
    if not (1 <= ver <= 99):
        return jsonify(error="bad version"), 400
    p = os.path.join(JOBS_DIR, job_id, f"seg_{seg_no:02d}_v{ver}.mp4")
    if not os.path.exists(p):
        return jsonify(error="not found"), 404
    from flask import send_file
    return send_file(p, mimetype="video/mp4")



def _deleted_job_asset_file(name):
    
    try:
        con = _db()
        try:
            row = con.execute("SELECT url FROM assets WHERE name=?", (name,)).fetchone()
        finally:
            con.close()
    except Exception:
        return None
    u = ((row["url"] if row else "") or "")
    if not u.startswith("/assets/"):
        return None
    p = os.path.join(ASSETS_DIR, os.path.basename(u))
    return p if os.path.isfile(p) else None


@lv_bp.route("/jobs/<job_id>/final.mp4")
def api_final_mp4(job_id):
    p = os.path.join(JOBS_DIR, job_id, "final.mp4")
    if not os.path.exists(p):

        gp = _deleted_job_asset_file("%s/final.mp4" % job_id)
        if not gp:
            return jsonify(error="not ready"), 404
        p = gp
    from flask import send_file
    return send_file(p, mimetype="video/mp4")



@lv_bp.route("/jobs/<job_id>/segment/<int:seg_no>.mp4")
def api_segment_mp4(job_id, seg_no):
    p = os.path.join(JOBS_DIR, job_id, f"seg_{seg_no:02d}.mp4")
    if not os.path.exists(p):
        gp = _deleted_job_asset_file("%s/seg_%02d.mp4" % (job_id, seg_no))
        if not gp:
            return jsonify(error="not ready"), 404
        p = gp
    from flask import send_file
    return send_file(p, mimetype="video/mp4")



@lv_bp.route("/jobs/<job_id>/segment/<int:seg_no>/thumb")
def api_segment_thumb(job_id, seg_no):
    try:
        return _api_segment_thumb_impl(job_id, seg_no)
    except Exception:
        import traceback
        traceback.print_exc()
        return jsonify(error="thumb failed"), 500






@lv_bp.route("/jobs/<job_id>/segment/<int:seg_no>/tail.png")
def api_segment_tail(job_id, seg_no):
    try:
        return _api_segment_tail_impl(job_id, seg_no)
    except Exception:
        import traceback
        traceback.print_exc()
        return jsonify(error="tail failed"), 500


def _api_segment_tail_impl(job_id, seg_no):
    
    con = _db()
    try:
        seg = con.execute(
            "SELECT is_continuation, status, tail_frame, local_path "
            "FROM lv_segments WHERE job_id=? AND seg_no=?",
            (job_id, seg_no),
        ).fetchone()
    finally:
        con.close()
    if not seg:
        return jsonify(error="no tail"), 404
    tail_raw = seg["tail_frame"]
    if not tail_raw:
        lp = _seg_path(seg["local_path"])
        if lp and os.path.isfile(lp):
            try:
                tail_raw = _extract_tail_frame(lp)
            except Exception as e:
                logging.getLogger(__name__).warning("按需重抽尾帧失败 %s#%s: %s", job_id, seg_no, e)
                tail_raw = None
    if not tail_raw:
        return jsonify(error="no tail"), 404

    try:
        b64 = tail_raw.split(",", 1)[1]
        png = base64.b64decode(b64)
    except Exception:
        return jsonify(error="decode failed"), 500
    if not png:
        return jsonify(error="empty"), 404

    try:
        if _ffmpeg():
            _p = subprocess.run(
                [_ffmpeg(), "-y", "-i", "pipe:0", "-vf", "scale=480:-1",
                 "-q:v", "5", "-f", "image2pipe", "-vcodec", "mjpeg",
                 "-loglevel", "error", "-"],
                input=png, capture_output=True, timeout=15,
            )
            if _p.returncode == 0 and _p.stdout:
                return send_file(io.BytesIO(_p.stdout), mimetype="image/jpeg")
    except Exception:
        pass

    return send_file(io.BytesIO(png), mimetype="image/png")

def _api_segment_thumb_impl(job_id, seg_no):
    con = _db()
    try:
        seg = con.execute(
            "SELECT status,local_path,tail_frame FROM lv_segments WHERE job_id=? AND seg_no=?",
            (job_id, seg_no),
        ).fetchone()
    finally:
        con.close()
    if not seg or seg["status"] != "completed":
        return jsonify(error="not ready"), 404
    png = None
    ff = _ffmpeg()
    _lp = _seg_path(seg["local_path"])
    if ff and _lp and os.path.exists(_lp):




        try:
            _p = subprocess.run(
                [ff, "-y", "-ss", "0.4", "-i", _lp,
                 "-frames:v", "1", "-vf", "scale=320:-1",
                 "-f", "image2pipe", "-vcodec", "png",
                 "-loglevel", "error", "-"],
                capture_output=True, timeout=30,
            )
            if _p.returncode == 0 and _p.stdout:
                png = _p.stdout
        except Exception:
            png = None
    if not png and seg["tail_frame"]:
        try:
            png = base64.b64decode(seg["tail_frame"].split(",", 1)[1])
        except Exception:
            png = None
    if not png:
        return jsonify(error="no thumb"), 404
    return send_file(io.BytesIO(png), mimetype="image/png")




@lv_bp.route("/longvideo_ui.js")
def ui_js():
    from .ui import build_ui_js
    try:
        js = build_ui_js()
    except Exception as e:
        return jsonify(error="ui build failed: %s" % e), 500
    return js, 200, {"Content-Type": "application/javascript"}


def _resume_stuck_jobs():
    
    try:
        con = _db()
        try:
            rows = con.execute(
                "SELECT id FROM lv_jobs WHERE status IN ('processing','pending','running')"
            ).fetchall()
        finally:
            con.close()
        for r in rows:
            jid = r["id"]
            logging.getLogger(__name__).info("启动续跑卡住任务 %s", jid)
            _ensure_running(jid)
    except Exception as e:
        logging.getLogger(__name__).warning("启动续跑扫描失败：%s", e)


def _reap_orphan_segments():
    
    con = _db()
    try:
        n = con.execute(
            "UPDATE lv_segments SET status='cancelled', updated_at=? "
            "WHERE status='processing' AND job_id IN ("
            "  SELECT id FROM lv_jobs "
            "  WHERE COALESCE(status,'') NOT IN ('processing','pending','running'))",
            (time.time(),),
        ).rowcount
        con.commit()
    finally:
        con.close()
    if n:
        logging.getLogger(__name__).info("启动对账：%d 个中断的在飞段已置为已停止", n)


def register_longvideo(app):
    
    app.register_blueprint(lv_bp)

    _reap_orphan_segments()

    _resume_stuck_jobs()
