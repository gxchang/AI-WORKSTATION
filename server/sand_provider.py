
import os
import re
import sqlite3
import threading
import time


try:
    from . import ark_provider as _ark
except ImportError:
    import ark_provider as _ark


try:
    from . import caps_switch as _caps_switch
except ImportError:
    import caps_switch as _caps_switch



_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_DB_FILE = os.environ.get("APP_DB_PATH") or os.path.join(_ROOT, "data", "app.db")

_META_PREFIX = "sand:"
_LOCK = threading.RLock()

DEFAULTS = {
    "base_url": "https://api.sandai.cn/compatible/ark/api/v3",


    "video_models": ["magi-2-5", "magi-2"],
}


WRITABLE_KEYS = ("video_enabled", "base_url", "api_key", "video_models")











VIDEO_MODEL_LIMITS = {


    "magi-2-5": {
        "label": "MAGI-2.5",
        "sizes": ["1080p"],
        "min_seconds": 4, "max_seconds": 30,
        "max_images": 50, "max_audios": 10, "max_videos": 10, "allow_video": True,
        "max_total_refs": 70,
        "max_prompt_chars": 20000,
        "submit_gap_base": 10,
        "resolutions": ("1080P",), "default_resolution": "1080P",
        "ratios": ("adaptive", "21:9", "16:9", "4:3", "1:1", "3:4", "9:16"),
        "aspects": ("adaptive", "16:9", "9:16", "1:1", "4:3", "3:4", "21:9"),
        "default_aspect_ratio": "adaptive",
        "smart_duration_supported": True,
        "fixed_params": {"watermark": False},
        "prompt_enhance": {"label": "提示词增强", "param": "enhance_prompt",
                           "type": "bool", "default": True},
        "sound": {"label": "声音", "param": "generate_audio", "type": "bool", "default": True},
        "keyframe_exclusive": True,
        "note": "时长 4~30s 或 -1（智能）；仅 1080p；画幅 7 档（含自动）；参考图≤50 / 参考视频≤10 / "
                "参考音频≤10（合计≤70，视频音频各单段 2~30s 累计≤30s）；成片链接 1 小时有效自动转存",
    },
    "magi-2": {
        "label": "MAGI-2",
        "sizes": ["1080p"],
        "min_seconds": 4, "max_seconds": 30,
        "max_images": 10, "max_audios": 5, "max_videos": 5, "allow_video": True,
        "max_total_refs": 20,
        "max_prompt_chars": 20000,
        "max_content": 21,
        "submit_gap_base": 10,
        "resolutions": ("1080P",), "default_resolution": "1080P",
        "ratios": ("adaptive", "21:9", "16:9", "4:3", "1:1", "3:4", "9:16"),
        "aspects": ("adaptive", "16:9", "9:16", "1:1", "4:3", "3:4", "21:9"),
        "default_aspect_ratio": "adaptive",
        "smart_duration_supported": True,



        "fixed_params": {"watermark": False},
        "prompt_enhance": {"label": "提示词增强", "param": "enhance_prompt",
                           "type": "bool", "default": True},
        "sound": {"label": "声音", "param": "generate_audio", "type": "bool", "default": True},
        "keyframe_exclusive": True,
        "note": "时长 4~30s 或 -1（智能）；仅 1080p；画幅 7 档（含自动）；参考图≤10 / 参考视频≤5 / "
                "参考音频≤5（合计≤20，视频音频各单段 2~30s 累计≤30s）；成片链接 1 小时有效自动转存",
    },
}


_VIDEO_FALLBACK_LIMITS = {
    "label": "", "sizes": None,
    "min_seconds": None, "max_seconds": None,
    "max_images": 10, "max_audios": 5, "max_videos": 5, "allow_video": True,
    "max_total_refs": 20, "max_prompt_chars": 15000,
    "submit_gap_base": 10,
    "resolutions": None, "default_resolution": "1080P",
    "ratios": (), "default_aspect_ratio": "adaptive",
    "fixed_params": {"watermark": False},

    "prompt_enhance": {"label": "提示词增强", "param": "enhance_prompt",
                       "type": "bool", "default": True},
    "sound": {"label": "声音", "param": "generate_audio", "type": "bool", "default": True},
    "keyframe_exclusive": True,
    "note": "未识别的 Sand AI 模型：不限时长/档位；参考素材按已登记模型的一组（图10/音5/视5）",
}


_SAND_STATUS = {"queued": "processing", "running": "processing",
                "succeeded": "completed", "failed": "failed",
                "expired": "failed", "cancelled": "failed"}



def _load_env_once():
    
    p = os.path.join(_ROOT, ".env")
    if not os.path.exists(p):
        return
    try:
        with open(p, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k, v = k.strip(), v.strip()
                if len(v) >= 2 and v[0] == v[-1] and v[0] in ("\"", "'", "`"):
                    v = v[1:-1]
                if k and k not in os.environ:
                    os.environ[k] = v
    except Exception:
        pass


_load_env_once()



def _conn():
    conn = sqlite3.connect(_DB_FILE, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def _ensure_meta_table():
    
    with _LOCK:
        conn = _conn()
        try:
            conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
            conn.commit()
        finally:
            conn.close()


def _meta_get(key, default=None):
    with _LOCK:
        conn = _conn()
        try:
            row = conn.execute("SELECT value FROM meta WHERE key=?", (_META_PREFIX + key,)).fetchone()
            return row["value"] if row else default
        except sqlite3.OperationalError:
            return default
        finally:
            conn.close()


def _meta_set(key, value):
    with _LOCK:
        conn = _conn()
        try:
            conn.execute(
                "INSERT INTO meta(key, value) VALUES(?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (_META_PREFIX + key, value),
            )
            conn.commit()
        finally:
            conn.close()


def _meta_del(key):
    with _LOCK:
        conn = _conn()
        try:
            conn.execute("DELETE FROM meta WHERE key=?", (_META_PREFIX + key,))
            conn.commit()
        finally:
            conn.close()



def _norm_url(u):
    
    if not u:
        return ""
    u = str(u).strip().rstrip("/")
    if u and not re.match(r"^https?://", u):
        u = "https://" + u
    return u


def mask_key(k):
    
    if not k:
        return ""
    k = str(k)
    if len(k) <= 8:
        return "****"
    return f"{k[:3]}…{k[-4:]}"


def _truthy(v):
    return str(v or "").strip().lower() in ("1", "true", "yes", "on")


def _split_models(raw):
    
    parts = re.split(r"[,，、\n]+", str(raw or ""))
    out = []
    for p in parts:
        p = p.strip()
        if p and p not in out:
            out.append(p)
    return out



def get(key):
    
    if key == "video_enabled":
        v = _meta_get("video_enabled", "")
        if v != "":
            return _truthy(v)
        return _truthy(os.environ.get("SAND_VIDEO_ENABLED"))
    if key == "api_key":
        v = _meta_get("api_key", "")
        if v:
            return v
        return os.environ.get("SAND_API_KEY", "")
    if key == "base_url":
        v = _meta_get("base_url", "")
        if v:
            return _norm_url(v)
        return _norm_url(os.environ.get("SAND_BASE_URL") or DEFAULTS["base_url"])
    if key == "video_models":
        v = _meta_get("video_models", "")
        if v:
            lst = _split_models(v)
            if lst:
                return lst
        lst = _split_models(os.environ.get("SAND_VIDEO_MODELS"))
        return lst or list(DEFAULTS["video_models"])
    return None


def api_key():
    return str(get("api_key") or "")


def video_enabled():
    return bool(get("video_enabled"))


def video_ready():
    
    return video_enabled() and bool(api_key())


def video_models():
    
    declared = [m for m in DEFAULTS["video_models"] if m in VIDEO_MODEL_LIMITS]
    for m in VIDEO_MODEL_LIMITS:
        if m not in declared:
            declared.append(m)
    custom = [m for m in (get("video_models") or []) if m and m not in declared]
    return declared + custom


def is_video_model(model):
    
    return str(model or "").strip() in set(video_models())


def video_limits(model):
    
    lim = VIDEO_MODEL_LIMITS.get(str(model or "").strip())
    if lim:
        return dict(lim)
    out = dict(_VIDEO_FALLBACK_LIMITS)
    out["label"] = str(model or "").strip()
    return out


def limits(model):
    
    return video_limits(model)


def active_state():
    
    en, key = video_enabled(), bool(api_key())
    if en and key:
        return True, ""
    if en and not key:
        return False, "尚未配置访问密钥。请点击左侧「服务商设置」填入密钥（或 .env 配置 SAND_API_KEY 后重启）。"
    return False, ""


def config_snapshot(masked=True):
    
    act, why = active_state()
    mdl = video_models()
    return {
        "video_enabled": video_enabled(),
        "active": act,
        "fallback_reason": why,
        "base_url": api_base(),
        "has_key": bool(api_key()),
        "hasKey": bool(api_key()),
        "api_key_masked": mask_key(api_key()) if masked else api_key(),
        "video_models": mdl,
        "video_models_text": ", ".join(mdl),
        "model_limits": {m: video_limits(m) for m in mdl},
        "defaults": DEFAULTS,
        "source": _source_map(),
    }


def _source_map():
    
    src = {}
    for k, env in (("video_enabled", "SAND_VIDEO_ENABLED"), ("base_url", "SAND_BASE_URL"),
                   ("api_key", "SAND_API_KEY"), ("video_models", "SAND_VIDEO_MODELS")):
        src[k] = "ui" if _meta_get(k, "") != "" else ("env" if os.environ.get(env) else "default")
    return src


def save(patch, keep_old_key=True):
    
    _ensure_meta_table()
    if not isinstance(patch, dict):
        raise ValueError("patch 必须是对象")
    for k in patch:
        if k not in WRITABLE_KEYS:
            raise ValueError(f"不支持的配置项：{k}")
    if "video_enabled" in patch:
        _meta_set("video_enabled", "1" if _truthy(patch["video_enabled"]) else "0")
    if "base_url" in patch:
        u = _norm_url(patch["base_url"])
        if u:
            _meta_set("base_url", u)
        else:
            _meta_del("base_url")
    if "video_models" in patch:
        lst = _split_models(patch["video_models"])
        if lst:
            _meta_set("video_models", ", ".join(lst))
        else:
            _meta_del("video_models")
    if "api_key" in patch:
        k = (patch["api_key"] or "").strip()
        if k:
            _meta_set("api_key", k)
        else:
            _meta_del("api_key")
    return config_snapshot(masked=True)



def api_base():
    
    b = _norm_url(get("base_url"))
    if not b:
        return ""
    m = re.match(r"^(https?://[^/]+)(/.*)?$", b)
    if not m:
        return b
    host, path = m.group(1), (m.group(2) or "").rstrip("/")
    if not path:
        return host + "/compatible/ark/api/v3"
    return host + path


def _origin_of(base):
    
    m = re.match(r"^(https?://[^/]+)", _norm_url(base) or "")
    return m.group(1) if m else ""


def origin():
    
    return _origin_of(api_base()) or "https://api.sandai.cn"


def create_url():
    return api_base().rstrip("/") + "/contents/generations/tasks"


def task_url(task_id):
    return api_base().rstrip("/") + "/contents/generations/tasks/" + str(task_id)


def asset_url():
    return origin() + "/v1/assets"


def balance_url():
    return origin() + "/v1/balance"



def upload_asset(src, api_key_override=None):
    
    import requests as _rq
    key = api_key_override or api_key()
    if not key:
        raise RuntimeError("Sand AI 未配置 API Key，无法上传参考素材。")
    try:
        from . import wan_provider as _wan
        blob, name = _wan._material_blob(src)
    except ImportError:
        import wan_provider as _wan
        blob, name = _wan._material_blob(src)
    if not blob:
        raise RuntimeError(f"素材内容为空：{src}")

    stem, ext = os.path.splitext(os.path.basename(name or ""))
    stem = re.sub(r"[^\w.\-]", "_", stem)[-60:] or "material"
    ext = re.sub(r"[^\w.]", "", ext.lower())[:10] or ".mp4"
    safe = stem + ext
    try:
        r = _rq.post(asset_url(), headers={"Authorization": f"Bearer {key}"},
                     files={"file": (safe, blob)}, timeout=(60, 600))
    except _rq.RequestException as e:
        raise RuntimeError(f"上传参考素材失败（网络错误）：{e}")
    if r.status_code != 200:
        raise RuntimeError(f"上传参考素材失败（{r.status_code}）：{(r.text or '')[:180]}")
    try:
        j = r.json()
    except Exception:
        raise RuntimeError(f"上传参考素材响应无法解析：{(r.text or '')[:180]}")
    aid = j.get("id") if isinstance(j, dict) else None
    if aid is None or str(aid).strip() == "":
        raise RuntimeError(f"上传参考素材响应缺少 id：{(r.text or '')[:180]}")
    return "asset://%s" % str(aid).strip()



def to_sand_video_payload(data, b64_fn=None, asset_fn=None):
    
    model = str(data.get("model") or "").strip() or video_models()[0]
    lim = video_limits(model)
    label = str(lim.get("label") or "该 Sand AI 视频模型")
    mode = str(data.get("mode") or "text").strip().lower()
    prompt = _ark.translate_prompt_marks(str(data.get("prompt") or ""))

    imgs = [u for u in (data.get("images") or []) if u]
    audios = [u for u in (data.get("audios") or []) if u]
    vids = [u for u in (data.get("videos") or []) if u]
    ff, lf = data.get("first_frame"), data.get("last_frame")


    for item_label, items, cap_key in (("参考图", imgs, "max_images"),
                                       ("参考视频", vids, "max_videos"),
                                       ("参考音频", audios, "max_audios")):
        n = int(lim.get(cap_key) or 0)
        if n and len(items) > n:
            return None, f"当前{label}{item_label}最多 {n} 份，你传了 {len(items)} 份。"

    _pmax = int(lim.get("max_prompt_chars") or 0)
    if _pmax and len(prompt) > _pmax:
        return None, "提示词过长：%s单条提示词最多 %d 个字符（当前 %d）。" % (label, _pmax, len(prompt))
    content = []
    if prompt:
        content.append({"type": "text", "text": prompt})

    try:
        if mode == "keyframe":

            if lim.get("keyframe_exclusive", True) and (imgs or audios or vids):
                return None, ("%s的首尾帧模式不能与参考图/视频/音频混用（官方素材组合规则）。"
                              "请改用「全能参考」模式，或移除多余素材。" % label)
            if not ff and not lf:
                return None, "首尾帧模式至少需要提供首帧或尾帧图片。"
            for role, u in (("first_frame", ff), ("last_frame", lf)):
                if u:
                    content.append({"type": "image_url", "role": role,
                                    "image_url": {"url": b64_fn(u) if b64_fn else u}})
        elif mode == "text":
            if ff or lf or imgs or audios or vids:
                return None, ("%s的文生视频只接收文字提示词，不接受参考素材；"
                              "如需参考图/视频/音频请用「全能参考」模式上传素材。" % label)
        else:

            if not imgs and not audios and not vids:
                return None, "全能参考模式至少需要提供一份参考素材。"
            total = len(imgs) + len(audios) + len(vids)


            cap = int(lim.get("max_total_refs") or 0) or (
                int(lim.get("max_images") or 0) + int(lim.get("max_audios") or 0)
                + int(lim.get("max_videos") or 0))
            if cap and total > cap:
                return None, f"当前{label}参考素材最多 {cap} 份（图+视频+音频合计），你传了 {total} 份。"
            for u in imgs:
                content.append({"type": "image_url", "role": "reference_image",
                                "image_url": {"url": b64_fn(u) if b64_fn else u}})
            for u in audios:
                content.append({"type": "audio_url", "role": "reference_audio",
                                "audio_url": {"url": b64_fn(u) if b64_fn else u}})
            for u in vids:

                if not asset_fn:
                    raise RuntimeError("本次调用没有提供参考视频上传回调（asset_fn），无法提交视频素材。")
                content.append({"type": "video_url", "role": "reference_video",
                                "video_url": {"url": asset_fn(u)}})
    except RuntimeError as e:
        return None, str(e)

    if not content:
        return None, "请填写提示词（prompt）。%s生成视频需要描述画面。" % label


    _cmax = int(lim.get("max_content") or 0)
    if _cmax and len(content) > _cmax:
        return None, ("当前%s的 content 数组最多 %d 项（含 1 条提示词，即参考素材合计最多 %d 份），"
                      "你提交了 %d 项。" % (label, _cmax, _cmax - 1, len(content)))


    try:
        dur = int(float(data.get("seconds") or 5))
    except (TypeError, ValueError):
        dur = 5
    lo, hi = lim.get("min_seconds"), lim.get("max_seconds")
    if bool(data.get("smart_duration")) and lim.get("smart_duration_supported"):
        duration = -1
    else:
        duration = max(int(lo), min(int(hi), dur)) if (lo and hi) else dur


    ratios = tuple(lim.get("ratios") or ())
    ratio = str(data.get("aspect_ratio") or "").strip()
    if ratios and ratio not in ratios:
        ratio = ""
    if not ratio:
        ratio = str(lim.get("default_aspect_ratio") or "adaptive")


    res = str(data.get("size") or "").strip().lower()
    allowed_res = tuple(str(r).lower() for r in (lim.get("resolutions") or ()))
    if not res or (allowed_res and res not in allowed_res):
        res = str(lim.get("default_resolution") or "1080P").lower()

    payload = {
        "model": model,
        "content": content,
        "duration": duration,
        "ratio": ratio,
        "resolution": res,
    }

    payload.update(lim.get("fixed_params") or {})


    for _ck in ("prompt_enhance", "sound"):
        _decl = lim.get(_ck)
        if not isinstance(_decl, dict):
            continue
        _v = _caps_switch.value(_decl, data.get(_ck))
        if _v is not None:
            payload[str(_decl.get("param") or _ck)] = _v

    if data.get("seed") not in (None, "", -1):
        try:
            s = int(data["seed"])
            if s >= 0:
                payload["seed"] = min(s, 4294967295)
        except (TypeError, ValueError):
            pass
    return payload, None


def parse_status(body):
    
    if not isinstance(body, dict):
        return "processing", None, None
    raw = str(body.get("status") or "").lower()
    status = _SAND_STATUS.get(raw, "processing")
    content = body.get("content") if isinstance(body.get("content"), dict) else {}
    url = content.get("video_url") or body.get("video_url")
    err = None
    if status == "failed":
        e = body.get("error")
        msg = (e.get("message") if isinstance(e, dict) else e) or ""
        err = str(msg) if msg else {
            "expired": "Sand AI 任务超时过期。",
            "cancelled": "Sand AI 任务已取消。",
        }.get(raw, f"Sand AI 生成失败（{raw or '未知状态'}）。")
    return status, url, err



def test_connection(base_url=None, api_key_=None):
    
    import requests as _rq
    key = api_key_ or api_key()
    base = _norm_url(base_url) or api_base()
    t0 = time.time()
    out = {"ok": False, "verdict": "unreachable", "detail": "", "latency_ms": 0,
           "tested_at": t0, "base_url": base}
    if not key:
        out.update(verdict="no_key",
                   detail="地址可达性无法验证：未配置密钥。请在「服务商设置 → Sand AI」填入 API Key。")
        return out
    origin_ = _origin_of(base)
    if not origin_:
        out.update(detail=f"接口地址无法解析出域名根（应形如 https://api.sandai.cn/compatible/ark/api/v3）：{base}")
        return out
    url = origin_ + "/v1/balance"
    try:
        r = _rq.get(url, headers={"Authorization": f"Bearer {key}"}, timeout=(8, 20))
    except Exception as e:
        out["latency_ms"] = int((time.time() - t0) * 1000)
        out.update(detail=f"无法连接到 {url}：{type(e).__name__}: {e}")
        return out
    out["latency_ms"] = int((time.time() - t0) * 1000)
    if r.status_code == 200:
        detail = f"Sand AI 接口可用，密钥有效（GET /v1/balance 200，延迟 {out['latency_ms']}ms）"
        try:
            b = r.json()
            if isinstance(b, dict) and b.get("availableBalance") is not None:
                detail += f"；可用余额 {b.get('availableBalance')} {b.get('currency') or ''}".rstrip()
        except Exception:
            pass
        out.update(ok=True, verdict="connected", detail=detail)
    elif r.status_code in (401, 403):
        out.update(verdict="reachable",
                   detail=f"地址可达，但密钥被拒绝（HTTP {r.status_code}）—— 请检查 Sand AI API Key 是否正确/已启用")
    else:
        out.update(verdict="reachable",
                   detail=f"地址可达，但返回 HTTP {r.status_code}（{(r.text or '')[:160]}）")
    return out
