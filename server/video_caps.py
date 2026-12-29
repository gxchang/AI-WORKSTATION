

from . import provider as _provider
from . import ark_provider as _arkprov
from . import comfyui_provider as _xgprov
from . import wan_provider as _wanprov
from . import sand_provider as _sandprov
from . import provider_names as _pn



VIDEO_PROVIDER_ORDER = ("agnes", "ark", "wan", "comfyui", "sand")
VIDEO_PROVIDER_LABELS = _pn.labels(VIDEO_PROVIDER_ORDER)


def video_provider_state():
    
    legacy = []
    if bool(_arkprov.get("video_enabled")):
        legacy.append("ark")
    winner = _provider.get_choice("video", legacy)
    labels = VIDEO_PROVIDER_LABELS
    keys = {
        "agnes": bool(_provider.get("api_key")),
        "ark": bool(_arkprov.get("api_key")),
        "wan": _wanprov.api_key(),
        "comfyui": bool(_xgprov.base_url()),
        "sand": _sandprov.api_key(),
    }
    conflict = len(legacy) > 1
    return {
        "winner": winner,
        "conflict": False,
        "label": labels.get(winner, winner),
        "providers": {k: {"selected": winner == k, "ready": bool(keys[k])}
                      for k in labels},
        "note": ("尚未配置访问密钥。请点击左侧「服务商设置」填入密钥。" if not keys.get(winner)
                 else ""),
    }


def _models_of(key):
    
    if key == "ark":
        ms = list(_arkprov.video_models())
        return ms, {m: _arkprov.video_limits(m) for m in ms}
    if key == "comfyui":
        ms = list(_xgprov.video_models())
        return ms, {m: _xgprov.limits(m) for m in ms}
    if key == "wan":
        ms = list(_wanprov.video_models())
        return ms, {m: _wanprov.video_limits(m) for m in ms}
    if key == "sand":
        ms = list(_sandprov.video_models())
        return ms, {m: _sandprov.video_limits(m) for m in ms}
    return list(_provider.get("video_models") or ["agnes-video-2.5-flash", "agnes-video-2.5"]), {}


def video_provider_models():
    
    st = video_provider_state()
    return _models_of(st["winner"] if st["winner"] in VIDEO_PROVIDER_ORDER else "agnes")


def video_provider_catalog():
    
    st = video_provider_state()
    order = [st["winner"]] + [k for k in VIDEO_PROVIDER_ORDER if k != st["winner"]]
    prov = st["providers"]
    out = []
    for k in order:
        if k not in VIDEO_PROVIDER_ORDER:
            continue
        ms, lim = _models_of(k)
        out.append({
            "key": k,
            "label": VIDEO_PROVIDER_LABELS.get(k, k),
            "default": k == st["winner"],
            "ready": bool((prov.get(k) or {}).get("ready")),
            "models": ms,
            "limits": lim,
        })
    return out


def video_all_models():
    
    out = []
    for ent in video_provider_catalog():
        for m in (ent.get("models") or []):
            if m not in out:
                out.append(m)
    return out


def video_provider_of(model):
    
    m = str(model or "").strip()
    if not m:
        return ""
    for ent in video_provider_catalog():
        if m in (ent.get("models") or []):
            return ent["key"]
    try:
        if _xgprov.is_video_model(m):
            return "comfyui"
        if _arkprov.is_video_model(m):
            return "ark"
        if _wanprov.is_video_model(m):
            return "wan"
        if _sandprov.is_video_model(m):
            return "sand"
    except Exception:
        pass
    return ""


def model_limits(model):
    
    m = str(model or "").strip()
    if not m:
        return {}
    try:
        if _xgprov.is_video_model(m):
            return _xgprov.limits(m) or {}
    except Exception:
        pass
    try:
        if _arkprov.is_video_model(m):
            return _arkprov.video_limits(m) or {}
    except Exception:
        pass
    try:
        if _wanprov.is_video_model(m):
            return _wanprov.video_limits(m) or {}
    except Exception:
        pass
    try:
        if _sandprov.is_video_model(m):
            return _sandprov.video_limits(m) or {}
    except Exception:
        pass
    from . import core as _core
    return (_core.MODEL_LIMITS.get(m) or {})


def ref_caps(model):
    
    m = str(model or "").strip()
    lim = model_limits(m) or {}
    is_ark = False
    try:
        is_ark = bool(_arkprov.is_video_model(m)) if m else False
    except Exception:
        is_ark = False
    try:
        mi = int(lim.get("max_images") or 5)
    except Exception:
        mi = 5
    try:
        ma = int(lim.get("max_audios") or (0 if is_ark else 3))
    except Exception:
        ma = 0 if is_ark else 3
    return (mi, ma)
