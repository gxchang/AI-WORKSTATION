
import os
import re
import sqlite3
import threading
import time


_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))




_DB_FILE = os.environ.get("APP_DB_PATH") or os.path.join(_ROOT, "data", "app.db")

_META_PREFIX = "provider:"
_LOCK = threading.RLock()


DEFAULTS = {
    "base_url": "https://api.agnes-ai.cn/v1",
    "poll_endpoint": "https://api.agnes-ai.cn/agnesapi",

    "video_models": ["agnes-video-2.5-flash", "agnes-video-2.5"],
    "image_models": ["agnes-image-2.1-flash", "agnes-image-2.5-flash"],



    "chat_models": ["agnes-3.1-flash", "agnes-3.1-pro", "agnes-3.0-flash", "agnes-2.5-flash"],

    "chat_caps_tools": True,
    "chat_caps_vision": True,
    "chat_thinking": True,

    "chat_budget": "auto",
    "chat_ctx": 512000,
    "chat_max_output": "",
}


WRITABLE_KEYS = ("base_url", "api_key", "poll_endpoint",
                 "video_models", "image_models", "chat_models",
                 "chat_caps_tools", "chat_caps_vision", "chat_thinking", "chat_budget",
                 "chat_ctx", "chat_max_output")

_BOOL_PROV_KEYS = ("chat_caps_tools", "chat_caps_vision", "chat_thinking")
_INT_PROV_KEYS = ("chat_ctx", "chat_max_output")











CHAT_MODEL_CAPS = {
    "agnes-3.1-flash": {"ctx": 1048576, "max_output": 65536,
                        "effort": ("none", "low", "high", "xhigh")},
    "agnes-3.1-pro":   {"ctx": 1000000, "max_output": 65536,
                        "effort": ("low", "medium", "xhigh")},
}

_BUDGET_LEVELS = ("auto", "none", "low", "medium", "high", "xhigh")







_INT_SEPS = ",，_ \t\u00a0"
_INT_LABELS = {
    "chat_ctx": "上下文上限",
    "chat_max_output": "输出上限",
}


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










CHOICE_ALLOWED = {


    "video": ("agnes", "ark", "wan", "comfyui", "sand"),

    "image": ("agnes", "ark", "ms", "wan", "comfyui"),

    "tts":   ("openrouter", "mimo", "wan", "comfyui"),

    "llm":   ("agnes", "ms", "custom", "wan"),
}
CHOICE_DEFAULTS = {"video": "wan", "image": "ms", "tts": "mimo", "llm": "agnes"}


def get_choice(kind, legacy=None):
    
    allowed = CHOICE_ALLOWED.get(kind) or ()
    v = str(_meta_get("choice_" + kind) or "").strip().lower()
    if v in allowed:
        return v
    v = ""
    for k in (legacy or ()):
        k = str(k).strip().lower()
        if k in allowed:
            v = k
            break
    if not v:
        v = CHOICE_DEFAULTS.get(kind, "")
    if v:
        try:
            _meta_set("choice_" + kind, v)
        except Exception:
            pass
    return v


def set_choice(kind, key):
    
    allowed = CHOICE_ALLOWED.get(kind) or ()
    k = str(key or "").strip().lower()
    if k not in allowed:
        raise ValueError("未知的 %s 生成家：%r（可选：%s）" % (kind, key, " / ".join(allowed)))
    _meta_set("choice_" + kind, k)
    return k






GEN_MODEL_KINDS = ("text", "image", "video")


def get_gen_model(kind):
    if kind not in GEN_MODEL_KINDS:
        return ""
    return str(_meta_get("gen_model_" + kind) or "").strip()


def set_gen_model(kind, model):
    if kind not in GEN_MODEL_KINDS:
        raise ValueError("未知的生成模型类型：%r" % kind)
    m = str(model or "").strip()
    if m:
        _meta_set("gen_model_" + kind, m)
    else:
        _meta_del("gen_model_" + kind)
    return m



def _truthy(v):
    
    return str(v or "").strip().lower() in ("1", "true", "yes", "on")


def _truthy(v):
    
    return str(v or "").strip().lower() in ("1", "true", "yes", "on")




def chat_thinking(use_case=None):
    
    return bool(get("chat_thinking"))


def chat_caps(kind, use_case=None):
    
    return bool(get("chat_caps_" + kind))


def chat_ctx_limit(use_case=None, model=None):
    
    c = chat_model_caps(model)
    if c and c.get("ctx"):
        return int(c["ctx"])
    return get("chat_ctx")


def chat_max_output(use_case=None, model=None):
    
    c = chat_model_caps(model)
    if c and c.get("max_output"):
        return int(c["max_output"])
    v = get("chat_max_output")
    return int(v) if v else None


def chat_model_caps(model):
    
    m = str(model or "").strip()
    return CHAT_MODEL_CAPS.get(m) if m else None


def chat_budget(model=None):
    
    return get("chat_budget")


def chat_budget_effort(model=None):
    
    lv = get("chat_budget")
    if not lv or lv == "auto":
        return None
    c = chat_model_caps(model)
    if not c or lv not in (c.get("effort") or ()):
        return None
    return lv


def chat_model(use_case=None):
    
    return list(get("chat_models") or [])


def _parse_models(raw):
    
    if not raw:
        return []
    if isinstance(raw, (list, tuple)):
        parts = [str(x).strip() for x in raw]
    else:
        parts = re.split(r"[,;\s]+", str(raw))
    out = []
    for p in parts:

        if p and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{1,79}", p) and p not in out:
            out.append(p)
    return out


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



def get(key):
    
    if key == "api_key":

        v = _meta_get("api_key", "")
        if v:
            return v
        return os.environ.get("AGNES_API_KEY", "")
    if key == "base_url":
        v = _meta_get("base_url", "")
        if v:
            return _norm_url(v)
        return (os.environ.get("AGNES_BASE_URL") or DEFAULTS["base_url"]).rstrip("/")
    if key == "poll_endpoint":
        v = _meta_get("poll_endpoint", "")
        if v:
            return _norm_url(v)
        env_v = os.environ.get("POLL_ENDPOINT")
        if env_v:
            return env_v.rstrip("/")
        return DEFAULTS["poll_endpoint"]
    if key in ("video_models", "image_models", "chat_models"):
        v = _meta_get(key, "")
        if v:
            parsed = _parse_models(v)
            if parsed:
                return parsed
        if key == "video_models":
            env_v = os.environ.get("AGNES_VIDEO_MODELS")
            if env_v:
                parsed = _parse_models(env_v)
                if parsed:
                    return parsed
        return list(DEFAULTS[key])
    if key in _BOOL_PROV_KEYS:
        v = _meta_get(key, "")
        if v != "":
            return _truthy(v)
        return _truthy(DEFAULTS.get(key))
    if key == "chat_budget":
        v = str(_meta_get(key, "") or "").strip().lower()
        return v if v in _BUDGET_LEVELS else DEFAULTS["chat_budget"]
    if key in _INT_PROV_KEYS:
        v = _meta_get(key, "")
        try:
            if str(v).strip():
                return int(v)
        except (TypeError, ValueError):
            pass
        d = DEFAULTS.get(key)
        try:
            return int(d) if str(d or "").strip() else None
        except (TypeError, ValueError):
            return None
    return None


def config_snapshot(masked=True):
    
    snap = {
        "base_url": get("base_url"),
        "has_key": bool(get("api_key")),
        "hasKey": bool(get("api_key")),
        "api_key_masked": mask_key(get("api_key")) if masked else get("api_key"),
        "poll_endpoint": get("poll_endpoint"),
        "video_models": get("video_models"),
        "image_models": get("image_models"),

        "chat_models": get("chat_models"),
        "chat_models_text": ", ".join(get("chat_models") or []),
        "chat_caps_tools": get("chat_caps_tools"),
        "chat_caps_vision": get("chat_caps_vision"),
        "chat_thinking": get("chat_thinking"),
        "chat_budget": get("chat_budget"),

        "chat_model_caps": {m: {"ctx": c.get("ctx"), "max_output": c.get("max_output"),
                                "effort": list(c.get("effort") or ())}
                            for m, c in CHAT_MODEL_CAPS.items()},
        "chat_ctx": get("chat_ctx") or "",
        "chat_max_output": get("chat_max_output") or "",
        "defaults": DEFAULTS,
        "source": _source_map(),
    }
    return snap


def _source_map():
    
    src = {}
    for k in ("base_url", "poll_endpoint"):
        if _meta_get(k, ""):
            src[k] = "ui"
        elif (k == "base_url" and os.environ.get("AGNES_BASE_URL")) or \
             (k == "poll_endpoint" and os.environ.get("POLL_ENDPOINT")):
            src[k] = "env"
        else:
            src[k] = "default"
    if _meta_get("api_key", ""):
        src["api_key"] = "ui"
    elif os.environ.get("AGNES_API_KEY"):
        src["api_key"] = "env"
    else:
        src["api_key"] = "default"
    for k in ("video_models", "image_models", "chat_models"):
        if _meta_get(k, ""):
            src[k] = "ui"
        else:
            src[k] = "default"
    return src


def save(patch, keep_old_key=True):
    
    _ensure_meta_table()
    if not isinstance(patch, dict):
        raise ValueError("patch 必须是对象")
    for k in patch:
        if k not in WRITABLE_KEYS:
            raise ValueError(f"不支持的配置项：{k}")

    _int_patch = {}
    for k in _INT_PROV_KEYS:
        if k in patch:
            s = _norm_int_token(patch[k])
            if s is None:
                raise ValueError(
                    f"{_INT_LABELS.get(k, k)} 只能填正整数（如 8192），不要带单位或字母：{patch[k]!r}")
            _int_patch[k] = s
    if "base_url" in patch:
        u = _norm_url(patch["base_url"])
        if u:
            _meta_set("base_url", u)
        else:
            _meta_del("base_url")
    if "poll_endpoint" in patch:
        u = _norm_url(patch["poll_endpoint"])
        if u:
            _meta_set("poll_endpoint", u)
        else:
            _meta_del("poll_endpoint")
    if "api_key" in patch:
        k = (patch["api_key"] or "").strip()
        if k:
            _meta_set("api_key", k)
        else:
            _meta_del("api_key")
    for mk in ("video_models", "image_models", "chat_models"):
        if mk in patch:
            parsed = _parse_models(patch[mk])
            if parsed:
                _meta_set(mk, ",".join(parsed))
            else:
                _meta_del(mk)

    for k in _BOOL_PROV_KEYS:
        if k in patch:
            _meta_set(k, "1" if _truthy(patch[k]) else "0")
    if "chat_budget" in patch:

        lv = str(patch["chat_budget"] or "").strip().lower()
        _meta_set("chat_budget", lv if lv in _BUDGET_LEVELS else "auto")
    for k, s in _int_patch.items():
        _meta_set(k, s) if s else _meta_del(k)
    return config_snapshot(masked=True)


def reset():
    
    for k in WRITABLE_KEYS:
        _meta_del(k)

    for k in ("llm_models", "agent_models", "agent_caps_tools", "agent_caps_vision",
              "llm_caps_tools", "llm_caps_vision", "agent_thinking", "llm_thinking",
              "agent_ctx_limit", "llm_ctx_limit", "llm_max_output", "agent_max_output",
              "assistant_llm_backend", "storyboard_llm_backend"):
        _meta_del(k)
    return config_snapshot(masked=True)



def test_connection(base_url=None, api_key=None, poll_endpoint=None):
    
    import requests as _rq

    base = _norm_url(base_url) or get("base_url")
    key = api_key or get("api_key")
    t0 = time.time()
    out = {"ok": False, "verdict": "unreachable", "detail": "", "latency_ms": 0,
           "tested_at": time.time(), "base_url": base}


    addr_ok = False
    try:
        r = _rq.get(f"{base}/models",
                     headers={"Authorization": f"Bearer {key}"} if key else {},
                     timeout=(5, 15))
        out["latency_ms"] = int((time.time() - t0) * 1000)
        if r.status_code == 404:

            addr_ok = "chat_only"
        elif r.status_code < 500:
            addr_ok = True
        else:
            addr_ok = False
    except Exception as e:
        out["latency_ms"] = int((time.time() - t0) * 1000)
        out.update(ok=False, verdict="unreachable",
                   detail=f"无法连接到 {base}：{type(e).__name__}: {e}")
        return out






    try:
        import server.llm as _llm
        _think = _llm.thinking_params(backend="agnes")
    except Exception as _e:
        print(f"[provider.test_connection] 思考参数读取失败，按无附加参数探活：{_e}", flush=True)
        _think = {}
    try:
        r2 = _rq.post(
            f"{base}/chat/completions",
            headers={"Authorization": f"Bearer {key}"} if key else {},
            json={"model": (get("chat_models") or ["agnes-3.0-flash"])[0],
                  "messages": [{"role": "user", "content": "ping"}],
                  "max_tokens": 1, **_think},
            timeout=(5, 30),
        )
    except Exception as e:
        out.update(ok=False, verdict="unreachable",
                   detail=f"地址探活通过，但 chat 请求异常：{type(e).__name__}: {e}")
        return out

    if r2.status_code == 200:
        if key:
            out.update(ok=True, verdict="connected",
                       detail=f"地址可达，密钥有效（chat 鉴权面 200，延迟 {out['latency_ms']}ms）")
        else:

            out.update(ok=False, verdict="no_key",
                       detail="地址可达，但未配置密钥（该端点未拒绝匿名请求，无法验证密钥）")
    elif r2.status_code in (401, 403):
        out.update(ok=False, verdict="reachable",
                   detail=f"地址可达，但密钥被拒绝（HTTP {r2.status_code}）——请检查密钥是否正确/已过期")
    else:
        out.update(ok=False, verdict="reachable",
                   detail=f"地址可达（{'chat探活' if addr_ok=='chat_only' else '/models'}），"
                          f"但 chat 返回 HTTP {r2.status_code}——该端点可能不是 Agnes 契约"
                          f"（需支持 /videos + 轮询 + Bearer），请确认地址与模型名")
    return out
