

from . import provider as _provider
from . import ark_provider as _arkprov
from . import runninghub_provider as _rhprov
from . import comfyui_provider as _xgprov
from . import wan_provider as _wanprov


def video_provider_state():
    



    legacy = []
    if bool(_arkprov.get("video_enabled")):
        legacy.append("ark")
    winner = _provider.get_choice("video", legacy)
    labels = {"agnes": "Agnes", "ark": "火山方舟", "runninghub": "RunningHub",
              "wan": "阿里云百炼", "comfyui": "ComfyUI"}
    keys = {
        "agnes": bool(_provider.get("api_key")),
        "ark": bool(_arkprov.get("api_key")),
        "runninghub": _rhprov.api_key(),
        "wan": _wanprov.api_key(),
        "comfyui": bool(_xgprov.base_url()),
    }
    conflict = len(legacy) > 1
    return {
        "winner": winner,
        "conflict": conflict,
        "label": labels.get(winner, winner),
        "providers": {k: {"selected": winner == k, "ready": bool(keys[k])}
                      for k in labels},
        "note": ("尚未配置访问密钥。请点击左侧「服务商设置」填入密钥。" if not keys.get(winner)
                 else ("多家视频开关同时打开 → 重新勾选一家即可收敛。"
                       if conflict else "")),
    }


def video_provider_models():
    
    st = video_provider_state()
    if st["winner"] == "ark":
        ms = list(_arkprov.video_models())
        return ms, {m: _arkprov.video_limits(m) for m in ms}
    if st["winner"] == "comfyui":
        ms = list(_xgprov.video_models())
        return ms, {m: _xgprov.limits(m) for m in ms}
    if st["winner"] == "runninghub":
        ms = list(_rhprov.video_models())
        return ms, {m: _rhprov.limits(m) for m in ms}
    if st["winner"] == "wan":
        ms = list(_wanprov.video_models())
        return ms, {m: _wanprov.video_limits(m) for m in ms}
    return list(_provider.get("video_models") or ["agnes-video-2.5-flash", "agnes-video-2.5"]), {}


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
        if _rhprov.is_video_model(m):
            return _rhprov.limits(m) or {}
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
