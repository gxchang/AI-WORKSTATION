
import base64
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

_META_PREFIX = "wan:"
_LOCK = threading.RLock()


DEFAULTS = {
    "workspace_id": "",
    "region": "cn-beijing",
    "base_url": "",
    "uploads_url": "",
    "video_models": ["happywan", "happywan-prime", "happywan-prime-us",
                     "wan3.0-video", "wan3.0-video-prime"],

    "image_models": ["qwen-image-3.5", "qwen-image-3.0-pro", "qwen-image-3.0",
                     "qwen-image-2.1-pro", "qwen-image-2.1-turbo"],







    "audio_models": ["qwen-audio-3.1-tts-next", "qwen-audio-3.1-tts-plus", "qwen-audio-3.1-tts-flash"],
    "chat_models": ["qwen3.8-max", "qwen3.8-flash"],
    "chat_models_enabled": False,
    "chat_caps_tools": True,
    "chat_caps_vision": True,
    "chat_thinking": True,


    "chat_budget": "auto",
    "chat_max_output": "",
    "chat_ctx": "",
}




WRITABLE_KEYS = ("video_enabled", "enabled", "api_key", "workspace_id", "region",
                 "base_url", "uploads_url", "video_models", "image_models",
                 "audio_models", "audio_enabled",
                 "chat_models", "chat_models_enabled",
                 "chat_caps_tools", "chat_caps_vision", "chat_thinking", "chat_budget",
                 "chat_max_output", "chat_ctx")


_BOOL_LLM_KEYS = ("chat_caps_tools", "chat_caps_vision", "chat_thinking", "chat_models_enabled")
_BUDGET_KEYS = ("chat_budget",)

_BUDGET_LEVELS = {"auto": None, "low": "low", "medium": "medium", "high": "high"}
_INT_LLM_KEYS = ("chat_max_output", "chat_ctx")
_INT_LABELS = {"chat_max_output": "输出上限", "chat_ctx": "上下文上限"}

















VIDEO_MODEL_LIMITS = {
    "happywan": {
        "label": "HappyWan",
        "sizes": ["480p", "720p", "1080p"],
        "min_seconds": 2, "max_seconds": 45,
        "max_images": 50, "max_audios": 10, "max_videos": 10, "allow_video": True,
        "submit_gap_base": 15,
        "resolutions": ("480P", "720P", "1080P"), "default_resolution": "1080P",
        "ratios": ("adaptive", "21:9", "16:9", "4:3", "1:1", "3:4", "9:16"),
        "aspects": ("adaptive", "16:9", "9:16", "1:1", "4:3", "3:4", "21:9"),
        "default_aspect_ratio": "adaptive",
        "ratio_text_mode": "adaptive", "default_text_ratio": None,
        "modes": ("reference", "keyframe", "edit", "extend"),
        "reference_task_types": {"edit": "edit", "extend": "extend"},
        "adaptive_forced_modes": ("edit", "extend"),
        "smart_duration_forced_modes": ("edit",),
        "smart_duration_supported": True,
        "output_formats": ("mp4", "mov"), "default_output_format": "mp4",
        "media_types": {"first_frame": "first_frame", "last_frame": "last_frame",
                        "image": "reference_image", "video": "reference_video",
                        "audio": "reference_audio"},


        "sound": {"label": "声音", "param": "audio", "type": "bool", "default": True},
        "optional_params": (),
        "keyframe_exclusive": True,
        "note": "官方最长 45s、默认 24fps；参考图≤50 / 参考视频≤10 / 参考音频≤10（共≤70）；"
                "首尾帧与参考素材互斥；编辑/延长强制比例自适应；模型/Endpoint/Key 须同地域",
    },
    "happywan-prime": {
        "label": "HappyWan 优速版",


        "sizes": ["480p", "720p", "1080p", "4k"],
        "min_seconds": 2, "max_seconds": 45,
        "max_images": 50, "max_audios": 10, "max_videos": 10, "allow_video": True,
        "submit_gap_base": 15,
        "resolutions": ("480P", "720P", "1080P", "4K"), "default_resolution": "1080P",
        "ratios": ("adaptive", "21:9", "16:9", "4:3", "1:1", "3:4", "9:16", "UHD", "DCI"),
        "aspects": ("adaptive", "16:9", "9:16", "1:1", "4:3", "3:4", "21:9", "UHD", "DCI"),

        "ratio_only_at": {"UHD": "4k", "DCI": "4k"},
        "default_aspect_ratio": "adaptive",
        "ratio_text_mode": "adaptive", "default_text_ratio": None,
        "modes": ("reference", "keyframe", "edit", "extend"),
        "reference_task_types": {"edit": "edit", "extend": "extend"},
        "adaptive_forced_modes": ("edit", "extend"),
        "smart_duration_forced_modes": ("edit",),
        "smart_duration_supported": True,
        "output_formats": ("mp4", "mov"), "default_output_format": "mp4",
        "media_types": {"first_frame": "first_frame", "last_frame": "last_frame",
                        "image": "reference_image", "video": "reference_video",
                        "audio": "reference_audio"},


        "sound": {"label": "声音", "param": "audio", "type": "bool", "default": True},
        "dynamic_range": {"label": "动态范围", "param": "dynamic_range", "type": "enum",
                          "values": ("sdr", "hdr"),
                          "labels": {"sdr": "SDR", "hdr": "HDR"},
                          "default": "sdr", "only_at": {"hdr": "4k"}},
        "optional_params": (),
        "keyframe_exclusive": True,
        "note": "优速版：官方标注「任务完成速度更快，能力对齐标准版」；价格/速度差异待核；"
                "最长 45s；4K 仅本档（UHD/DCI 画幅与 HDR 动态范围也仅 4K 可用）；"
                "参考图≤50 / 视频≤10 / 音频≤10；编辑/延长强制比例自适应；模型/Endpoint/Key 须同地域",
    },



    "happywan-prime-us": {
        "label": "HappyWan 优速版（美国）",
        "sizes": ["480p", "720p", "1080p", "4k"],
        "min_seconds": 2, "max_seconds": 45,
        "max_images": 50, "max_audios": 10, "max_videos": 10, "allow_video": True,
        "submit_gap_base": 15,
        "resolutions": ("480P", "720P", "1080P", "4K"), "default_resolution": "1080P",
        "ratios": ("adaptive", "21:9", "16:9", "4:3", "1:1", "3:4", "9:16", "UHD", "DCI"),
        "aspects": ("adaptive", "16:9", "9:16", "1:1", "4:3", "3:4", "21:9", "UHD", "DCI"),
        "ratio_only_at": {"UHD": "4k", "DCI": "4k"},
        "default_aspect_ratio": "adaptive",
        "ratio_text_mode": "adaptive", "default_text_ratio": None,
        "modes": ("reference", "keyframe", "edit", "extend"),
        "reference_task_types": {"edit": "edit", "extend": "extend"},
        "adaptive_forced_modes": ("edit", "extend"),
        "smart_duration_forced_modes": ("edit",),
        "smart_duration_supported": True,
        "output_formats": ("mp4", "mov"), "default_output_format": "mp4",
        "media_types": {"first_frame": "first_frame", "last_frame": "last_frame",
                        "image": "reference_image", "video": "reference_video",
                        "audio": "reference_audio"},
        "sound": {"label": "声音", "param": "audio", "type": "bool", "default": True},
        "dynamic_range": {"label": "动态范围", "param": "dynamic_range", "type": "enum",
                          "values": ("sdr", "hdr"),
                          "labels": {"sdr": "SDR", "hdr": "HDR"},
                          "default": "sdr", "only_at": {"hdr": "4k"}},
        "optional_params": (),
        "keyframe_exclusive": True,



        "only_region": "us-east-1",
        "note": "美国地域专用 ID：能力同 HappyWan 优速版；模型 / Endpoint / Key 须**同在 US 地域**"
                "（配的是国内地域会让上游报模型不存在 / 无权限）",
    },
    "wan3.0-video": {
        "label": "万相 3.0",
        "sizes": ["480p", "720p", "1080p"],
        "min_seconds": 2, "max_seconds": 30,
        "max_images": 10, "max_audios": 5, "max_videos": 5, "allow_video": True,
        "submit_gap_base": 15,
        "resolutions": ("480P", "720P", "1080P"), "default_resolution": "1080P",
        "ratios": ("adaptive", "21:9", "16:9", "4:3", "1:1", "3:4", "9:16"),


        "aspects": ("adaptive", "16:9", "9:16", "1:1", "4:3", "3:4", "21:9"),
        "default_aspect_ratio": "adaptive",
        "smart_duration_supported": True,
        "ratio_text_mode": "adaptive", "default_text_ratio": None,
        "media_types": {"first_frame": "first_frame", "last_frame": "last_frame",
                        "image": "reference_image", "video": "reference_video",
                        "audio": "reference_audio"},


        "prompt_enhance": {"label": "提示词增强", "param": "prompt_extend",
                           "type": "bool", "default": True},
        "sound": {"label": "声音", "param": "audio", "type": "bool", "default": True},
        "optional_params": ("seed",),
        "keyframe_exclusive": True,
        "note": "时长 2~30s；参考图≤10 / 参考视频≤5 / 参考音频≤5；成片 24h 有效自动转存",
    },
    "wan3.0-video-prime": {
        "label": "万相 3.0 高速版",
        "sizes": ["480p", "720p", "1080p"],
        "min_seconds": 2, "max_seconds": 30,
        "max_images": 10, "max_audios": 5, "max_videos": 5, "allow_video": True,
        "submit_gap_base": 15,
        "resolutions": ("480P", "720P", "1080P"), "default_resolution": "1080P",
        "ratios": ("adaptive", "21:9", "16:9", "4:3", "1:1", "3:4", "9:16"),
        "aspects": ("adaptive", "16:9", "9:16", "1:1", "4:3", "3:4", "21:9"),
        "default_aspect_ratio": "adaptive",
        "smart_duration_supported": True,
        "ratio_text_mode": "adaptive", "default_text_ratio": None,
        "media_types": {"first_frame": "first_frame", "last_frame": "last_frame",
                        "image": "reference_image", "video": "reference_video",
                        "audio": "reference_audio"},
        "prompt_enhance": {"label": "提示词增强", "param": "prompt_extend",
                           "type": "bool", "default": True},
        "sound": {"label": "声音", "param": "audio", "type": "bool", "default": True},
        "optional_params": ("seed",),
        "keyframe_exclusive": True,
        "note": "高速版：官方标注「能力对齐标准版，端到端速度显著提升」；价格/速度差异待核",
    },





    "MiniMax/MiniMax-H3": {
        "label": "MiniMax H3",
        "sizes": ["768p", "2k"],
        "min_seconds": 4, "max_seconds": 15,
        "max_images": 9, "max_audios": 3, "max_videos": 3, "allow_video": True,
        "submit_gap_base": 15,
        "resolutions": ("768P", "2K"), "default_resolution": "768P",
        "ratios": ("adaptive", "21:9", "16:9", "4:3", "1:1", "3:4", "9:16"),
        "aspects": ("adaptive", "16:9", "9:16", "1:1", "4:3", "3:4", "21:9"),
        "default_aspect_ratio": "adaptive",
        "ratio_text_mode": "required", "default_text_ratio": "16:9",
        "media_types": {"first_frame": "first_frame", "last_frame": "last_frame",
                        "image": "image_url", "video": "feature", "audio": "driving_audio"},
        "fixed_params": {},
        "optional_params": (),
        "keyframe_exclusive": True,
        "note": "官方仅 cn-beijing；时长 4~15s；首帧≤1/尾帧≤1/参考图≤9/参考视频≤3/参考音频≤3；"
                "分辨率 768P/2K；图生视频与多模态参考互斥；video_url 30 天有效",
    },





























    "pixverse/pixverse-v7": {
        "label": "PixVerse V7",
        "sizes": ["480p", "720p", "1080p", "2k"],
        "default_size": "720p",
        "min_seconds": 3, "max_seconds": 60,
        "max_images": 30, "max_audios": 5, "max_videos": 5, "allow_video": True,
        "submit_gap_base": 15,
        "resolutions": ("480P", "720P", "1080P", "2K"), "default_resolution": "720P",
        "ratios": ("auto", "16:9", "4:3", "1:1", "3:4", "9:16", "3:2", "2:3", "21:9"),
        "aspects": ("auto", "16:9", "4:3", "1:1", "3:4", "9:16", "3:2", "2:3", "21:9"),
        "default_aspect_ratio": "auto",


        "ratio_text_mode": "required", "default_text_ratio": "16:9",
        "ratio_param": "aspect_ratio",
        "modes": ("reference", "keyframe"),
        "mode_labels": {"keyframe": "首帧模式"},
        "keyframe_first_only": True,
        "keyframe_no_aspect": True,
        "mode_models": {"text": "pixverse/pixverse-v7-t2v",
                        "reference": "pixverse/pixverse-v7-r2v",
                        "keyframe": "pixverse/pixverse-v7-it2v"},
        "mode_limits": {
            "text": {"max_images": 0, "max_audios": 0, "max_videos": 0, "allow_video": False,
                     "media_types": {},

                     "ratios": ("16:9", "4:3", "1:1", "3:4", "9:16", "3:2", "2:3", "21:9")},
            "keyframe": {"max_images": 1, "max_audios": 0, "max_videos": 0, "allow_video": False,
                         "media_types": {"first_frame": "image_url"},
                         "ratios": (), "no_last_frame": True},
            "reference": {"max_images": 30, "max_audios": 5, "max_videos": 5, "allow_video": True,
                          "media_types": {"image": "image_url", "video": "video_url",
                                          "audio": "audio_url"}},
        },
        "no_media_modes": ("text",),
        "media_types": {"first_frame": "image_url", "image": "image_url",
                        "video": "video_url", "audio": "audio_url"},
        "images_as_oss": True,


        "sound": {"label": "声音", "param": "audio", "type": "bool", "default": False},
        "optional_params": ("seed",),
        "keyframe_exclusive": True,
        "note": "官方仅 cn-beijing；一个入口按模式路由三个官方模型（文生 -t2v / 首帧 -it2v / 参考 -r2v）；"
                "时长 3~60s、480P/720P/1080P/2K；参考图≤30 / 视频≤5 / 音频≤5（视频/音频每段 3~30s、各合计≤30s）；"
                "V7 无首尾帧（只有首帧模式，不收尾帧、无画幅参数）；画幅 9 档、首档「自动」（auto，默认）；"
                "参考模式原样下发 auto，文生 t2v 无 auto 回落 16:9（多段视频时官方不允许 auto）；"
                "图片须公网 URL（本接入走 OSS 临时地址，真机待验）",
    },
}

_VIDEO_FALLBACK_LIMITS = {
    "label": "", "sizes": None,
    "min_seconds": None, "max_seconds": None,
    "max_images": 10, "max_audios": 5, "max_videos": 5,
    "allow_video": True, "submit_gap_base": 15,
    "resolutions": None, "default_resolution": "1080P", "ratios": (),
    "ratio_text_mode": "adaptive", "default_text_ratio": None,
    "media_types": {"first_frame": "first_frame", "last_frame": "last_frame",
                    "image": "reference_image", "video": "reference_video",
                    "audio": "reference_audio"},
    "fixed_params": {}, "optional_params": (), "keyframe_exclusive": True,
    "note": "未识别的百炼视频模型：不限时长/分辨率；参考素材按官方登记的逐类上限",
}
_TASK_STATUS = {"PENDING": "processing", "RUNNING": "processing",
                "SUCCEEDED": "completed", "FAILED": "failed",
                "CANCELED": "failed", "UNKNOWN": "failed"}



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











_URL_TAIL_PATHS = (
    "/compatible-mode/v1/chat/completions",
    "/compatible-mode/v1/images/generations",
    "/compatible-mode/v1",
    "/api/v1/services/aigc/video-generation/video-synthesis",
    "/api/v1/tasks",
    "/api/v1/uploads",
    "/api/v1",
)


def _norm_url(u):
    
    if not u:
        return ""
    u = str(u).strip()
    if u and not re.match(r"^https?://", u, re.I):
        u = "https://" + u
    changed = True
    while changed:
        changed = False
        u = u.rstrip("/")
        low = u.lower()
        for tail in _URL_TAIL_PATHS:
            if low.endswith(tail):
                u = u[: -len(tail)]
                changed = True
                break
    return u.rstrip("/")


def mask_key(k):
    if not k:
        return ""
    k = str(k)
    if len(k) <= 8:
        return "****"
    return f"{k[:3]}…{k[-4:]}"




_INT_SEPS = ",，_ \t\u00a0"


def _norm_int_token(v):
    
    if v is None:
        return ""
    s = "".join(ch for ch in str(v).strip() if ch not in _INT_SEPS)
    if not s:
        return ""
    try:
        n = int(s)
    except (TypeError, ValueError):
        return None
    return str(n) if n > 0 else None






_LEGACY_IMAGE_MODELS_4 = ("qwen-image-3.0-pro", "qwen-image-3.0",
                          "qwen-image-2.1-pro", "qwen-image-2.1-turbo")
_NEW_IMAGE_MODEL = "qwen-image-3.5"


def _migrate_image_models(lst):
    
    cur = [m for m in (lst or []) if m]
    if _NEW_IMAGE_MODEL in cur:
        return cur
    if len(cur) == len(_LEGACY_IMAGE_MODELS_4) and set(cur) == set(_LEGACY_IMAGE_MODELS_4):
        return [_NEW_IMAGE_MODEL] + cur
    return cur


def get(key):
    
    env_map = {
        "video_enabled": "WAN_VIDEO_ENABLED",
        "enabled": "WAN_IMAGE_ENABLED",
        "api_key": "WAN_API_KEY",
        "workspace_id": "WAN_WORKSPACE_ID",
        "region": "WAN_REGION",
        "base_url": "WAN_BASE_URL",
        "uploads_url": "WAN_UPLOADS_URL",
        "video_models": "WAN_VIDEO_MODELS",
        "image_models": "WAN_IMAGE_MODELS",
        "audio_models": "WAN_TTS_MODELS",
        "audio_enabled": "WAN_TTS_ENABLED",
        "chat_models": "WAN_CHAT_MODELS",
        "chat_models_enabled": "WAN_CHAT_MODELS_ENABLED",
    }
    if key in ("video_enabled", "enabled", "audio_enabled") or key in _BOOL_LLM_KEYS:
        v = _meta_get(key, "")
        if v != "":
            return _truthy(v)
        ev = os.environ.get(env_map.get(key, ""))
        if ev:
            return _truthy(ev)

        return _truthy(DEFAULTS.get(key, False))
    if key in ("video_models", "image_models", "audio_models", "chat_models"):
        v = _meta_get(key, "")
        if v:
            lst = _split_models(v)
            if lst:
                if key == "image_models":
                    lst = _migrate_image_models(lst)
                return lst
        lst = _split_models(os.environ.get(env_map[key]))
        return lst or list(DEFAULTS[key])
    if key in ("base_url", "uploads_url"):
        v = _meta_get(key, "")
        if v:
            return _norm_url(v)
        return _norm_url(os.environ.get(env_map[key]) or "")
    if key == "region":
        v = _meta_get(key, "")
        if v:
            return v.strip()
        return (os.environ.get(env_map[key]) or DEFAULTS["region"]).strip()
    if key in _BUDGET_KEYS:
        v = _meta_get(key, "")
        return v if v in _BUDGET_LEVELS else "auto"
    if key in _INT_LLM_KEYS:
        v = _meta_get(key, "")
        try:
            return int(v) if str(v).strip() else None
        except (TypeError, ValueError):
            return None
    if key in env_map:
        v = _meta_get(key, "")
        if v:
            return v.strip()
        return (os.environ.get(env_map[key]) or "").strip()
    return None


def api_key():
    return str(get("api_key") or "")


def video_enabled():
    return bool(get("video_enabled"))


def video_ready():
    return video_enabled() and bool(api_key())


def endpoint_region():
    
    b = _norm_url(get("base_url"))
    if b:
        host = b.split("://", 1)[-1].split("/", 1)[0].strip().lower()
        for rg, lg in _LEGACY_HOSTS.items():
            if host == lg:
                return rg
        m = _MAAS_HOST_RE.match(host)
        if m:
            return m.group(1).lower()
        return ""
    return str(get("region") or "").strip().lower() or DEFAULTS["region"]


def model_region_ok(model):
    
    lim = VIDEO_MODEL_LIMITS.get(str(model or "").strip()) or {}
    need = str(lim.get("only_region") or "").strip().lower()
    if not need:
        return True
    have = endpoint_region()
    return (not have) or have == need


def video_models():
    
    declared = [m for m in VIDEO_MODEL_LIMITS if model_region_ok(m)]
    custom = [m for m in (get("video_models") or [])
              if m and m not in VIDEO_MODEL_LIMITS]
    return declared + custom


def is_video_model(model):
    
    m = str(model or "").strip()
    return m in VIDEO_MODEL_LIMITS or m in (get("video_models") or [])


def video_limits(model):
    
    lim = VIDEO_MODEL_LIMITS.get(str(model or "").strip())
    if lim:
        return dict(lim)
    out = dict(_VIDEO_FALLBACK_LIMITS)
    out["label"] = str(model or "").strip()
    return out


def limits(model):
    
    return video_limits(model)


def resolve_video_model(model, mode=None):
    
    m = str(model or "").strip()
    lim = VIDEO_MODEL_LIMITS.get(m) or {}
    mm = lim.get("mode_models") or {}
    if not mm:
        return m
    md = str(mode or "text").strip().lower()
    return mm.get(md) or mm.get("reference") or m



def image_enabled():
    
    return bool(get("enabled"))


def image_ready():
    
    return image_enabled() and bool(api_key())


def image_models():
    return list(get("image_models") or DEFAULTS["image_models"])



def audio_enabled():
    return bool(get("audio_enabled"))


def audio_models():
    return list(get("audio_models") or DEFAULTS["audio_models"])


def is_image_model(model):
    return str(model or "").strip() in set(image_models())


def image_model_limits(model):
    
    try:
        from server import imgen as _imgen
    except ImportError:
        import imgen as _imgen
    return _imgen.caps_for(str(model or "").strip(), "wan")


def image_model_limits_map():
    
    try:
        from server import imgen as _imgen
    except ImportError:
        import imgen as _imgen
    return _imgen.model_limits_map("wan")


def image_active_state():
    
    if not image_enabled():
        return False, ""
    if not api_key():
        return False, "尚未配置百炼 API Key，请点击左侧「服务商设置」填入密钥。"
    if not endpoint():
        return False, _NO_ENDPOINT_HINT
    return True, ""





def chat_model(use_case=None):
    
    return list(get("chat_models") or DEFAULTS["chat_models"])


def chat_model_enabled(use_case=None):
    
    return bool(get("chat_models_enabled"))


def chat_caps(kind, use_case=None):
    
    return bool(get("chat_caps_" + kind))


def chat_thinking(use_case=None):
    
    return bool(get("chat_thinking"))


def chat_budget(use_case=None):
    
    return get("chat_budget")


def chat_budget_effort(use_case=None):
    
    return _BUDGET_LEVELS.get(chat_budget())


def chat_max_output(use_case=None):
    
    return get("chat_max_output")


def chat_ctx_limit(use_case=None):
    
    return get("chat_ctx")


def chat_ready():
    
    if not api_key():
        return False, "尚未配置百炼 API Key，请点击左侧「服务商设置」填入密钥。"
    if not endpoint():
        return False, _NO_ENDPOINT_HINT
    return True, ""


def ready_state(use_case=None):
    
    return chat_ready()










OFFICIAL_REGIONS = ("cn-beijing", "ap-southeast-1", "cn-hongkong",
                    "us-east-1", "eu-central-1", "ap-northeast-1")



_LEGACY_HOSTS = {
    "cn-beijing": "dashscope.aliyuncs.com",
    "ap-southeast-1": "dashscope-intl.aliyuncs.com",
    "cn-hongkong": "cn-hongkong.dashscope.aliyuncs.com",
    "us-east-1": "dashscope-us.aliyuncs.com",
}
_LEGACY_HOST_SET = frozenset(_LEGACY_HOSTS.values())


_MAAS_HOST_RE = re.compile(
    r"^[a-z0-9-]+\.(" + "|".join(re.escape(r) for r in OFFICIAL_REGIONS) +
    r")\.maas\.aliyuncs\.com$", re.I)



_NO_ENDPOINT_HINT = (
    "尚未配置接入地址：填业务空间 ID，或在「接口地址」粘域名"
    "（如 https://dashscope.aliyuncs.com，免业务空间 / 地域）。")


def endpoint():
    
    b = _norm_url(get("base_url"))
    if b:
        return b
    ws, region = get("workspace_id"), get("region")
    if not ws:
        return ""
    return f"https://{ws}.{region}.maas.aliyuncs.com"


def uploads_host(base_url, region, workspace_id):
    
    b = _norm_url(base_url)
    if b:
        host = b.split("://", 1)[-1].split("/", 1)[0].strip().lower()
        if host in _LEGACY_HOST_SET:
            return host
        m = _MAAS_HOST_RE.match(host)
        if m:
            return _LEGACY_HOSTS.get(m.group(1).lower()) or host
        return host
    rg = str(region or "").strip().lower() or DEFAULTS["region"]
    lg = _LEGACY_HOSTS.get(rg)
    if lg:
        return lg
    ws = str(workspace_id or "").strip()
    if ws:
        return f"{ws}.{rg}.maas.aliyuncs.com"
    return _LEGACY_HOSTS[DEFAULTS["region"]]


def uploads_endpoint():
    
    u = _norm_url(get("uploads_url"))
    if u:
        return u
    return "https://" + uploads_host(get("base_url"), get("region"), get("workspace_id")) + "/api/v1/uploads"


def create_url():
    return endpoint() + "/api/v1/services/aigc/video-generation/video-synthesis"


def task_url(task_id):
    return endpoint() + "/api/v1/tasks/" + str(task_id)


def compatible_base_url():
    
    return endpoint() + "/compatible-mode/v1"


def image_base_url():
    
    return compatible_base_url()


def image_generate_url():
    
    return image_base_url() + "/images/generations"


def active_state():
    
    if not video_enabled():
        return False, ""
    if not api_key():
        return False, "尚未配置百炼 API Key，请点击左侧「服务商设置」填入密钥。"
    if not endpoint():
        return False, _NO_ENDPOINT_HINT
    return True, ""


def config_snapshot(masked=True):
    act, why = active_state()
    iact, iwhy = image_active_state()
    mdl = video_models()
    imdl = image_models()
    adl = audio_models()
    return {


        "enabled": image_enabled(),
        "video_enabled": video_enabled(),
        "image_enabled": image_enabled(),
        "active": act,
        "fallback_reason": why,
        "image_active": iact,
        "image_fallback_reason": iwhy,
        "base_url": endpoint(),



        "base_url_override": get("base_url"),
        "workspace_id": get("workspace_id"),
        "region": get("region"),
        "uploads_url": uploads_endpoint(),
        "image_url": image_generate_url(),
        "has_key": bool(api_key()),
        "hasKey": bool(api_key()),
        "api_key_masked": mask_key(api_key()) if masked else api_key(),
        "video_models": mdl,
        "video_models_text": ", ".join(mdl),
        "image_models": imdl,
        "image_models_text": ", ".join(imdl),

        "audio_models": adl,
        "audio_models_text": ", ".join(adl),
        "audio_enabled": audio_enabled(),

        "chat_models": chat_model(),
        "chat_models_text": ", ".join(chat_model()),
        "chat_models_enabled": chat_model_enabled(),
        "chat_caps_tools": chat_caps("tools"),
        "chat_caps_vision": chat_caps("vision"),
        "chat_thinking": chat_thinking(),
        "chat_budget": chat_budget(),
        "chat_max_output": chat_max_output() or "",
        "chat_ctx": chat_ctx_limit() or "",
        "chat_url": compatible_base_url() + "/chat/completions",
        "chat_ready": chat_ready()[0],
        "chat_fallback_reason": chat_ready()[1],
        "model_limits": {m: video_limits(m) for m in mdl},
        "image_model_limits": {m: image_model_limits(m) for m in imdl},
        "defaults": DEFAULTS,
        "source": _source_map(),
    }


def _source_map():
    src = {}
    for k, env in (("video_enabled", "WAN_VIDEO_ENABLED"), ("enabled", "WAN_IMAGE_ENABLED"),
                   ("api_key", "WAN_API_KEY"), ("workspace_id", "WAN_WORKSPACE_ID"),
                   ("region", "WAN_REGION"), ("base_url", "WAN_BASE_URL"),
                   ("uploads_url", "WAN_UPLOADS_URL"), ("video_models", "WAN_VIDEO_MODELS"),
                   ("image_models", "WAN_IMAGE_MODELS"), ("audio_models", "WAN_TTS_MODELS"),
                   ("audio_enabled", "WAN_TTS_ENABLED"),
                   ("chat_models", "WAN_CHAT_MODELS"),
                   ("chat_models_enabled", "WAN_CHAT_MODELS_ENABLED")):
        src[k] = "ui" if _meta_get(k, "") != "" else ("env" if os.environ.get(env) else "default")
    return src


def save(patch, keep_old_key=True):
    
    _ensure_meta_table()
    if not isinstance(patch, dict):
        raise ValueError("patch 必须是对象")
    for k in patch:
        if k not in WRITABLE_KEYS:
            raise ValueError(f"不支持的配置项：{k}")

    _int_patch = {}
    for k in _INT_LLM_KEYS:
        if k in patch:
            s = _norm_int_token(patch[k])
            if s is None:
                raise ValueError(
                    f"{_INT_LABELS.get(k, k)} 只能填正整数（如 8192），不要带单位或字母：{patch[k]!r}")
            _int_patch[k] = s



    for k in ("video_enabled", "enabled", "audio_enabled"):
        if k in patch:
            _meta_set(k, "1" if _truthy(patch[k]) else "0")
    for k in _BOOL_LLM_KEYS:
        if k in patch:
            _meta_set(k, "1" if _truthy(patch[k]) else "0")
    for k in ("api_key", "workspace_id", "region", "base_url", "uploads_url"):
        if k in patch:
            v = str(patch[k] or "").strip()
            if k in ("base_url", "uploads_url"):
                v = _norm_url(v)
            if v:
                _meta_set(k, v)
            else:
                _meta_del(k)
    for k in ("video_models", "image_models", "audio_models", "chat_models"):
        if k in patch:
            lst = _split_models(patch[k])
            if lst:
                _meta_set(k, ", ".join(lst))
            else:
                _meta_del(k)
    for k in _BUDGET_KEYS:
        if k in patch:
            v = str(patch[k] or "auto").strip()
            _meta_set(k, v if v in _BUDGET_LEVELS else "auto")
    for k, s2 in _int_patch.items():
        _meta_set(k, s2) if s2 else _meta_del(k)
    return config_snapshot(masked=True)



def to_wan_image_payload(p):
    
    try:
        from server import imgen as _imgen
    except ImportError:
        import imgen as _imgen
    first = (image_models() or DEFAULTS["image_models"])[0]
    return _imgen.build_payload("wan", p, first_model=first)


def to_wan_video_payload(data, b64_fn=None, oss_fn=None):
    
    model = str(data.get("model") or "").strip() or video_models()[0]
    mode = str(data.get("mode") or "text").strip().lower()
    prompt = _ark.translate_prompt_marks(str(data.get("prompt") or ""))
    lim = video_limits(model)
    label = str(lim.get("label") or "该百炼视频模型")


    _need_rg = str(lim.get("only_region") or "").strip().lower()
    if _need_rg and not model_region_ok(model):
        _rg_cn = "美国" if _need_rg == "us-east-1" else _need_rg
        return None, ("%s仅%s地域（%s）可用：当前百炼接入地域为 %s —— 请到「服务商设置 → 阿里云百炼」"
                      "把地域（有覆盖接口地址的话也一并）与密钥切到该地域后重试。"
                      % (label, _rg_cn, _need_rg, endpoint_region() or "未识别"))



    _mode_models = lim.get("mode_models") or {}
    if _mode_models:
        if mode not in _mode_models:
            return None, "%s不支持「%s」模式。" % (label, mode)
        model = _mode_models[mode]
        _merged = dict(lim)
        _merged.update((lim.get("mode_limits") or {}).get(mode) or {})
        lim = _merged
    mtypes = lim.get("media_types") or {}


    task_types = lim.get("reference_task_types") or {}
    task_type = task_types.get(mode) if mode in ("edit", "extend") else None
    if mode in ("edit", "extend") and not task_type:
        return None, "%s不支持「%s」模式（官方未提供该任务类型）。" % (
            label, "视频编辑" if mode == "edit" else "视频延长")

    smart = bool(data.get("smart_duration")) or mode in (lim.get("smart_duration_forced_modes") or ())

    imgs = [u for u in (data.get("images") or []) if u]
    audios = [u for u in (data.get("audios") or []) if u]
    vids = [u for u in (data.get("videos") or []) if u]
    ff, lf = data.get("first_frame"), data.get("last_frame")


    for label_item, items, cap in (("参考图", imgs, "max_images"),
                                   ("参考视频", vids, "max_videos"),
                                   ("参考音频", audios, "max_audios")):
        n = int(lim.get(cap) or 0)
        if n and len(items) > n:
            return None, f"当前{label}{label_item}最多 {n} 份，你传了 {len(items)} 份。"


    if mode in (lim.get("no_media_modes") or ()) and (ff or lf or imgs or audios or vids):
        return None, ("%s的文生视频只接收文字提示词，不接受参考素材；"
                      "如需参考图/视频/音频请用「全能参考」模式上传素材。" % label)

    media = []

    def _img_url(u):


        if lim.get("images_as_oss"):
            return _oss_url(u, "image")
        return b64_fn(u) if b64_fn else u

    def _oss_url(u, kind):
        if not oss_fn:
            raise RuntimeError("存在需临时 URL 的参考素材（音视频或图片），但本次调用没有提供临时 URL 上传回调。")
        return oss_fn(u, kind)

    def _mtype(key):
        
        t = mtypes.get(key)
        if not t:
            raise RuntimeError("%s的能力表未声明 %s 对应的媒体类型，无法构造请求。" % (label, key))
        return t

    try:
        if mode == "keyframe":


            if lim.get("keyframe_exclusive", True) and (imgs or audios or vids):
                return None, ("%s的首帧/首尾帧模式不能与参考图/视频/音频混用（官方素材组合规则）。"
                              "请改用「参考生视频」模式，或移除多余素材。" % label)
            _kf_name = (lim.get("mode_labels") or {}).get("keyframe") or "首尾帧"

            if lim.get("no_last_frame"):
                if lf:
                    return None, "%s的「%s」只接受首帧图片，不支持尾帧（该模型没有尾帧参数）。" % (label, _kf_name)
                if not ff:
                    return None, "%s的「%s」需要提供一张首帧图片。" % (label, _kf_name)
            elif not ff and not lf:
                return None, "首尾帧模式至少需要提供首帧或尾帧图片。"
            if ff:
                media.append({"type": _mtype("first_frame"), "url": _img_url(ff)})
            if lf:
                media.append({"type": _mtype("last_frame"), "url": _img_url(lf)})
        else:


            if mode == "extend":

                if imgs or audios:
                    return None, "视频延长（extend）官方仅接受视频素材，请移除参考图片/音频后重试。"
                if not vids:
                    return None, "视频延长（extend）需要至少一段参考视频作为待延长的片段。"
            for u in imgs:
                media.append({"type": _mtype("image"), "url": _img_url(u)})
            for u in vids:
                media.append({"type": _mtype("video"), "url": _oss_url(u, "video")})
            for u in audios:
                media.append({"type": _mtype("audio"), "url": _oss_url(u, "audio")})
    except RuntimeError as e:
        return None, str(e)


    inp = {"prompt": prompt}
    if media:
        inp["media"] = media
    elif not prompt:
        return None, "请填写提示词（prompt）。%s文生视频需要提示词来描述画面。" % label



    try:
        dur = int(float(data.get("seconds") or 5))
    except (TypeError, ValueError):
        dur = 5
    lo, hi = lim.get("min_seconds"), lim.get("max_seconds")
    if smart and lim.get("smart_duration_supported"):
        duration = -1
    else:
        duration = max(int(lo), min(int(hi), dur)) if (lo and hi) else dur

    params = {
        "resolution": str(lim.get("default_resolution") or "1080P"),
        "duration": duration,
        "watermark": False,
    }

    params.update(lim.get("fixed_params") or {})

    resolutions = lim.get("resolutions")
    res = str(data.get("size") or "").upper()
    if res and (not resolutions or res in resolutions):
        params["resolution"] = res
    res = str(params["resolution"] or "")





    for _ck in ("prompt_enhance", "sound", "dynamic_range"):
        _decl = lim.get(_ck)
        if not isinstance(_decl, dict):
            continue
        _v = _caps_switch.value(_decl, data.get(_ck), size=res)
        if _v is not None:
            params[str(_decl.get("param") or _ck)] = _v

    ratio = str(data.get("aspect_ratio") or "").strip()
    ratios = tuple(lim.get("ratios") or ())


    _only = lim.get("ratio_only_at") or {}
    if ratio in _only and str(_only.get(ratio) or "").upper() != res:
        ratio = ""

    if ratio not in ratios:
        ratio = ""
    if mode == "text" and lim.get("ratio_text_mode") == "required" and ratio in ("", "adaptive"):
        ratio = str(lim.get("default_text_ratio") or "")


    if mode in (lim.get("adaptive_forced_modes") or ()):
        ratio = "adaptive"
    if ratio:

        params[str(lim.get("ratio_param") or "ratio")] = ratio


    if task_type:
        params["reference_task_type"] = task_type

    fmts = tuple(lim.get("output_formats") or ())
    fmt = str(data.get("output_format") or "").strip().lower()
    if fmt and fmts and fmt in fmts:
        params["output_format"] = fmt


    if "seed" in (lim.get("optional_params") or ()) and data.get("seed") not in (None, "", -1):
        try:
            s = int(data["seed"])
            if s >= 0:
                params["seed"] = min(s, 2147483647)
        except (TypeError, ValueError):
            pass

    return {"model": model, "input": inp, "parameters": params}, None


def needs_oss_resource_resolve(payload):
    
    try:
        media = (payload.get("input") or {}).get("media") or []
        return any(str(it.get("url") or "").startswith("oss://") for it in media if isinstance(it, dict))
    except Exception:
        return False


def parse_status(body):
    
    if not isinstance(body, dict):
        return "processing", None, None
    out = body.get("output") if isinstance(body.get("output"), dict) else {}
    raw = str(out.get("task_status") or body.get("task_status") or "").upper()
    status = _TASK_STATUS.get(raw, "processing")
    url = out.get("video_url") or body.get("video_url")
    err = None
    if status == "failed":
        err = (out.get("message") or out.get("code") or body.get("message")
               or {"FAILED": "百炼视频任务生成失败。", "CANCELED": "百炼视频任务已取消。",
                   "UNKNOWN": "任务不存在或已超过查询有效期。"}.get(raw, "百炼视频任务未完成。"))
    return status, url, err



_MIME_EXT = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp",
             "image/gif": "gif", "image/bmp": "bmp", "video/mp4": "mp4",
             "video/quicktime": "mov", "audio/mpeg": "mp3", "audio/wav": "wav",
             "audio/x-wav": "wav"}


def _material_blob(src):
    
    import requests as _rq
    from urllib.parse import unquote as _unquote
    try:
        import server.core as _core
        import server.tts_client as _ttsclient
        import server.payload_media as _pm
    except ImportError as e:
        raise RuntimeError(f"素材解析模块不可用：{e}")

    src = str(src or "").strip()
    if not src:
        raise RuntimeError("空的素材地址")


    if src.startswith("/api/tts/file/"):
        rel = _unquote(src[len("/api/tts/file/"):].split("?")[0]).replace("\\", "/").lstrip("/")
        if not _ttsclient.is_public_rel(rel):
            raise RuntimeError(f"音频地址不在站内白名单目录内：{src}")
        p = _ttsclient.abs_path(rel)
        if not p or not os.path.isfile(p) or not os.path.realpath(p).startswith(
                os.path.realpath(_ttsclient._STORAGE)):
            raise RuntimeError(f"音频文件不存在：{src}")
        with open(p, "rb") as f:
            return f.read(), os.path.basename(p)

    inline = _core._to_b64_if_local(src)
    if isinstance(inline, str) and inline.startswith("data:"):
        head, _, b64data = inline.partition(",")
        blob = base64.b64decode(b64data)
        mime = head[5:].split(";")[0].strip() or "application/octet-stream"
        ext = _MIME_EXT.get(mime) or (mime.split("/")[-1] if "/" in mime else "bin")
        name = os.path.basename(src.split("?")[0].rstrip("/")) or f"material.{ext}"
        if "." not in name:
            name = f"{name}.{ext}"
        return blob, name

    if src.startswith("http://") or src.startswith("https://"):
        r = _rq.get(src, timeout=(10, 600))
        r.raise_for_status()
        return r.content, os.path.basename(src.split("?")[0]) or "material.bin"

    cand = [src, os.path.join(_ROOT, src.lstrip("/\\"))]
    p = next((x for x in cand if os.path.exists(x)), None)
    if not p:
        raise RuntimeError(f"素材既不是站内文件也不是可下载外链，找不到：{src}")
    with open(p, "rb") as f:
        return f.read(), os.path.basename(p)


def upload_material(src, kind="video", model=None, api_key_override=None):
    
    import requests as _rq
    key = api_key_override or api_key()
    if not key:
        raise RuntimeError("百炼未配置 API Key，无法上传参考素材。")
    mdl = str(model or "").strip() or video_models()[0]
    blob, name = _material_blob(src)
    if not blob:
        raise RuntimeError(f"素材内容为空：{src}")


    safe = re.sub(r"[^\w.\-]", "_", name)[-80:] or f"{kind}.bin"
    safe = f"{int(time.time() * 1000) % 100000000}_{safe}"

    r = _rq.get(uploads_endpoint(),
                params={"action": "getPolicy", "model": mdl},
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                timeout=(10, 30))
    if r.status_code != 200:
        raise RuntimeError(f"获取上传凭证失败（{r.status_code}）：{r.text[:180]}")
    try:
        pol = (r.json().get("data") or {})
    except Exception:
        raise RuntimeError(f"上传凭证响应无法解析：{r.text[:180]}")
    host = str(pol.get("upload_host") or "").strip()
    udir = str(pol.get("upload_dir") or "").strip()
    if not host or not udir:
        raise RuntimeError("上传凭证缺少 upload_host / upload_dir。")
    obj_key = f"{udir}/{safe}"
    form = {
        "OSSAccessKeyId": (None, str(pol.get("oss_access_key_id") or "")),
        "Signature": (None, str(pol.get("signature") or "")),
        "policy": (None, str(pol.get("policy") or "")),
        "x-oss-object-acl": (None, str(pol.get("x_oss_object_acl") or "private")),
        "x-oss-forbid-overwrite": (None, str(pol.get("x_oss_forbid_overwrite") or "true")),
        "key": (None, obj_key),
        "success_action_status": (None, "200"),
        "file": (safe, blob),
    }

    up = _rq.post(host, files=form, timeout=(60, 600))
    if up.status_code != 200:
        raise RuntimeError(f"上传素材失败（{up.status_code}）：{up.text[:180]}")
    return f"oss://{obj_key}"



def test_connection(base_url=None, api_key_=None, workspace_id=None, region=None):
    
    import requests as _rq
    key = api_key_ or api_key()
    t0 = time.time()
    out = {"ok": False, "verdict": "unreachable", "detail": "", "latency_ms": 0,
           "tested_at": t0, "base_url": ""}
    if not key:
        out.update(verdict="no_key",
                   detail="未配置百炼 API Key。请在「服务商设置 → 阿里云百炼」填入密钥（或 .env 配置 WAN_API_KEY 后重启）。")
        return out

    b = _norm_url(base_url) if base_url else ""
    if not b:
        ws = str(workspace_id if workspace_id is not None else get("workspace_id") or "").strip()
        rg = str(region if region is not None else get("region") or "").strip() or "cn-beijing"
        b = f"https://{ws}.{rg}.maas.aliyuncs.com" if ws else endpoint()
    out["base_url"] = b.rstrip("/")
    if not b:
        out.update(verdict="unreachable",
                   detail=_NO_ENDPOINT_HINT)
        return out
    try:
        r = _rq.get(b.rstrip("/") + "/api/v1/tasks",
                    params={"page_no": 1, "page_size": 1},
                    headers={"Authorization": f"Bearer {key}"},
                    timeout=(8, 20))
        out["latency_ms"] = int((time.time() - t0) * 1000)
        if r.status_code == 200:
            out.update(ok=True, verdict="connected",
                       detail="密钥 / 业务空间 ID / 地域校验通过（只读查询任务列表，未创建任务、未产生费用）。")
        elif r.status_code in (401, 403):
            out.update(verdict="reachable",
                       detail="地址可达，但密钥被拒。请检查 API Key，以及它与 Endpoint 是否属于同一地域。")
        else:
            try:
                msg = (r.json().get("message") or r.text[:160])
            except Exception:
                msg = r.text[:160]
            out.update(verdict="reachable",
                       detail=f"地址可达，查询返回 {r.status_code}：{msg}")
    except _rq.RequestException as e:
        out["latency_ms"] = int((time.time() - t0) * 1000)
        out.update(verdict="unreachable", detail=f"无法连接百炼 Endpoint：{e}")
    return out
