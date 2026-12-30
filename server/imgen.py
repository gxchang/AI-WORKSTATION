

import math
import re


try:
    from . import caps_switch as _caps_switch
except ImportError:
    import caps_switch as _caps_switch


try:
    from . import provider_names as _pn
except ImportError:
    import provider_names as _pn


PIXEL_TIERS = {"1K": 1048576, "1.5K": 2359296, "2K": 4194304,
               "3K": 9437184, "4K": 16777216}






AGNES_TIERS = ("1K", "2K", "3K", "4K")


_SNAP = 8


_RATIO_MIN, _RATIO_MAX = 1.0 / 16.0, 16.0
































MS_TIER_PRESETS_2K = {
    "1:1":  (2048, 2048),
    "4:3":  (2400, 1792),
    "3:4":  (1792, 2400),
    "3:2":  (2528, 1696),
    "2:3":  (1696, 2528),
    "16:9": (2752, 1536),
    "9:16": (1536, 2752),
}








MS_EDGE_HARD_MAX = 2048







_ARK_PE_STD_ONLY = {"label": "提示词增强", "param": "optimize_prompt_options.mode",
                    "type": "enum", "values": ("standard",),
                    "labels": {"standard": "标准"}, "default": "standard"}
_ARK_PE_STD_FAST = {"label": "提示词增强", "param": "optimize_prompt_options.mode",
                    "type": "enum", "values": ("standard", "fast"),
                    "labels": {"standard": "标准", "fast": "极速"}, "default": "standard"}

_WAN_PE = {"label": "提示词增强", "param": "prompt_extend", "type": "bool", "default": True}







_WAN_RGBA = {"label": "透明背景", "param": "force_rgba", "type": "bool", "default": False}

_COMFY_PE = {"label": "提示词增强", "param": "pe", "type": "bool", "default": False}
















_ARK_FMT_PNG = {"label": "图片格式", "param": "output_format", "type": "enum",
                "values": ("png", "jpeg"), "labels": {"png": "PNG", "jpeg": "JPEG"},
                "default": "png"}
_ARK_FMT_JPEG = {"label": "图片格式", "param": "output_format", "type": "enum",
                 "values": ("png", "jpeg"), "labels": {"png": "PNG", "jpeg": "JPEG"},
                 "default": "jpeg"}
_ARK_BG_55 = {"label": "透明背景", "param": "background", "type": "enum",
              "values": ("auto", "transparent", "opaque"),
              "labels": {"auto": "自动", "transparent": "透明", "opaque": "不透明"},
              "default": "auto",
              "forces": {"transparent": {"image_format": "png"}}}
_ARK_BG_50 = {"label": "透明背景", "param": "background", "type": "enum",
              "values": ("transparent", "opaque"),
              "labels": {"transparent": "透明", "opaque": "不透明"},
              "default": "opaque",
              "alpha_edit_only": True,
              "forces": {"transparent": {"image_format": "png"}}}

CAPS = {






    "doubao-seedream-5-5-261028": {
        "tiers": ["1K", "1.5K", "2K"], "min_px": 921600, "max_px": 4624220,
        "max_ref_images": 10,
        "sequential": False, "seed": False, "png": True,
        "can_t2i": True, "can_edit": True,



        "prompt_enhance": _ARK_PE_STD_ONLY,

        "image_format": _ARK_FMT_PNG, "background": _ARK_BG_55,
    },
    "doubao-seedream-5-0-pro-260628": {
        "tiers": ["1K", "1.5K", "2K"], "min_px": 921600, "max_px": 4624220,
        "max_ref_images": 10,
        "sequential": False, "seed": False, "png": True,
        "can_t2i": True, "can_edit": True,
        "prompt_enhance": _ARK_PE_STD_FAST,

        "image_format": _ARK_FMT_JPEG, "background": _ARK_BG_50,
    },





    "doubao-seedream-5-0-flash-260915": {
        "tiers": ["1K", "1.5K", "2K"], "min_px": 921600, "max_px": 4624220,
        "max_ref_images": 10,
        "sequential": False, "seed": False, "png": True,
        "can_t2i": True, "can_edit": True,
        "prompt_enhance": _ARK_PE_STD_ONLY,

        "image_format": _ARK_FMT_JPEG, "background": _ARK_BG_50,
    },



    "doubao-seedream-4-0-260415": {
        "tiers": ["1K", "2K", "4K"], "min_px": 921600, "max_px": 16777216,



        "max_ref_images": 14,
        "sequential": True, "seed": False, "png": False,
        "can_t2i": True, "can_edit": True,
        "prompt_enhance": _ARK_PE_STD_FAST,
    },









    "Qwen/Qwen-Image-2.1": {
        "edge_min": 64, "edge_max": 1664,
        "tier_presets": {"2K": MS_TIER_PRESETS_2K},
        "can_t2i": True, "can_edit": True, "seed": True,
        "ratios": ["1:1", "4:3", "3:4", "3:2", "2:3", "16:9", "9:16"],
    },


    "Qwen/Qwen-Image-Edit-2511": {
        "edge_min": 64, "edge_max": 1664,
        "tier_presets": {"2K": MS_TIER_PRESETS_2K},
        "can_t2i": False, "can_edit": True, "seed": True,
        "ratios": ["1:1", "4:3", "3:4", "3:2", "2:3", "16:9", "9:16"],
    },





















    "qwen-image-3.5": {
        "tiers": ["1K", "2K"], "min_px": 262144, "max_px": 4194304,
        "max_ref_images": 10,
        "sequential": False, "seed": True, "png": False,
        "can_t2i": True, "can_edit": True, "negative_prompt": False,
        "prompt_enhance": _WAN_PE,
        "background": _WAN_RGBA,
    },
    "qwen-image-3.0-pro": {
        "tiers": ["1K", "2K"], "min_px": 262144, "max_px": 4194304,
        "max_ref_images": 3,
        "sequential": False, "seed": True, "png": False,
        "can_t2i": True, "can_edit": True, "negative_prompt": True,
        "prompt_enhance": _WAN_PE,
    },
    "qwen-image-3.0": {
        "tiers": ["1K", "2K"], "min_px": 262144, "max_px": 4194304,
        "max_ref_images": 3,
        "sequential": False, "seed": True, "png": False,
        "can_t2i": True, "can_edit": True, "negative_prompt": True,
        "prompt_enhance": _WAN_PE,
    },
    "qwen-image-2.1-pro": {
        "tiers": ["1K", "2K"], "min_px": 262144, "max_px": 4194304,
        "max_ref_images": 10,
        "sequential": False, "seed": True, "png": False,
        "can_t2i": True, "can_edit": True, "negative_prompt": False,
        "prompt_enhance": _WAN_PE,
    },
    "qwen-image-2.1-turbo": {
        "tiers": ["1K", "2K"], "min_px": 262144, "max_px": 4194304,
        "max_ref_images": 10,
        "sequential": False, "seed": True, "png": False,
        "can_t2i": True, "can_edit": True, "negative_prompt": False,
        "prompt_enhance": _WAN_PE,
    },








    "comfyui-qwen-image": {
        "tiers": ["2K", "4K", "8K"],
        "ratios": ["1:1", "4:3", "3:4", "3:2", "2:3", "16:9", "9:16"],
        "max_ref_images": 16, "seed": True,
        "can_t2i": True, "can_edit": True,
        "prompt_enhance": _COMFY_PE,
    },


    "comfyui-qwen-image-turbo": {
        "tiers": ["2K", "4K", "8K"],
        "ratios": ["1:1", "4:3", "3:4", "3:2", "2:3", "16:9", "9:16"],
        "max_ref_images": 16, "seed": True,
        "can_t2i": True, "can_edit": True,
        "prompt_enhance": _COMFY_PE,
    },
}





FALLBACK_CAPS = {
    "ark": {"tiers": ["1K", "2K", "3K", "4K"], "min_px": 921600, "max_px": 16777216,
            "max_ref_images": 14,
            "sequential": False, "seed": False, "png": False,
            "can_t2i": True, "can_edit": True,
            "prompt_enhance": _ARK_PE_STD_FAST},
    "ms": {"edge_min": 64, "edge_max": 1664,
           "tier_presets": {"2K": MS_TIER_PRESETS_2K},
           "can_t2i": True, "can_edit": True, "seed": True},


    "wan": {"tiers": ["1K", "2K"], "min_px": 262144, "max_px": 4194304,
            "max_ref_images": 3,
            "sequential": False, "seed": True, "png": False,
            "can_t2i": True, "can_edit": True, "negative_prompt": False,
            "prompt_enhance": _WAN_PE},

    "comfyui": {"tiers": ["2K", "4K", "8K"],
                "ratios": ["1:1", "4:3", "3:4", "3:2", "2:3", "16:9", "9:16"],
                "max_ref_images": 16, "seed": True,
                "can_t2i": True, "can_edit": True,
                "prompt_enhance": _COMFY_PE},
}






_MODEL_PREFIX_PROVIDER = (("comfyui-", "comfyui"), ("Qwen/", "ms"), ("qwen-image-", "wan"),
                          ("agnes-image-", "agnes"))

MODEL_PROVIDER = {}
for _m in CAPS:
    MODEL_PROVIDER[_m] = next((p for pre, p in _MODEL_PREFIX_PROVIDER
                               if _m.startswith(pre)), "ark")


def provider_of_model(model, default=""):
    
    m = str(model or "").strip()
    if m in MODEL_PROVIDER:
        return MODEL_PROVIDER[m]
    for pre, p in _MODEL_PREFIX_PROVIDER:
        if m.startswith(pre):
            return p
    return str(default or "")


def _provider_of_model(model):
    
    return provider_of_model(model) or "ark"




PARAM_CAP = {





    "size": ("tiers", "tier_presets"),
    "aspect_ratio": "ratios",
    "ratio": "ratios",
    "seed": "seed",


    "prompt_enhance": "prompt_enhance",





    "output_format": "image_format",
    "image_format": "image_format",
    "background": "background",
    "force_rgba": "background",
}




NON_PARAM_CAPS = frozenset({"min_px", "max_px", "max_ref_images", "sequential",
                            "png", "can_t2i", "can_edit", "edge_max", "edge_min",
                            "size_policy", "tier_presets", "negative_prompt"})


def param_cap_map():
    
    return dict(PARAM_CAP)


def caps_for(model, provider=None):
    
    m = str(model or "").strip()
    if m in CAPS:
        return dict(CAPS[m])
    prov = provider or _provider_of_model(m)
    return dict(FALLBACK_CAPS.get(prov, FALLBACK_CAPS["ark"]))


def registered(model):
    
    return str(model or "").strip() in CAPS


def can_t2i(model):
    return bool(caps_for(model).get("can_t2i"))


def can_edit(model):
    return bool(caps_for(model).get("can_edit"))



















PROVIDERS = {

    "ark": {
        "label": "方舟",
        "endpoint": "/images/generations",
        "async": False,
        "size_rule": "pixel_range",




        "input": {"max_px": 36000000},
        "fields": [
            {"to": "model", "kind": "model"},
            {"to": "prompt", "kind": "text", "from": "prompt", "default": ""},
            {"to": "size", "kind": "size"},
            {"to": "response_format", "kind": "const", "value": "url"},

            {"to": "watermark", "kind": "const", "value": False},
            {"to": "image", "kind": "media", "from": ["extra_body.image", "images"]},

            {"to": "seed", "kind": "cast_int", "from": "seed", "gate": "seed"},

            {"to": "sequential_image_generation", "kind": "const",
             "value": "disabled", "gate": "sequential"},



            {"to": "output_format", "kind": "cap", "cap": "image_format", "from": "image_format"},


            {"to": "background", "kind": "cap", "cap": "background", "from": "background"},



            {"to": "optimize_prompt_options", "kind": "cap", "cap": "prompt_enhance",
             "from": "prompt_enhance", "wrap": "mode"},
        ],
    },





    "ms": {
        "label": "魔搭",
        "endpoint": "/images/generations",
        "async": True,
        "size_rule": "edge_range",




        "input": {"edge_max": 2048},
        "fields": [
            {"to": "model", "kind": "model"},
            {"to": "prompt", "kind": "text", "from": "prompt", "default": ""},

            {"to": "image_url", "kind": "media", "from": ["extra_body.image", "images"]},
            {"to": "size", "kind": "size"},
            {"to": "seed", "kind": "cast_int", "from": "seed", "gate": "seed"},


            {"to": "loras", "kind": "loras", "from": "loras"},
        ],
    },






    "wan": {
        "label": "阿里云百炼",
        "endpoint": "/images/generations",
        "async": False,
        "size_rule": "pixel_range",



        "input": {"edge_max": 8000},
        "fields": [
            {"to": "model", "kind": "model"},
            {"to": "prompt", "kind": "text", "from": "prompt", "default": ""},
            {"to": "size", "kind": "size"},


            {"to": "image", "kind": "media", "from": ["extra_body.image", "images"]},

            {"to": "seed", "kind": "cast_int", "from": "seed", "gate": "seed"},



            {"to": "prompt_extend", "kind": "cap", "cap": "prompt_enhance",
             "from": "prompt_enhance"},



            {"to": "force_rgba", "kind": "cap", "cap": "background", "from": "background"},
            {"to": "watermark", "kind": "const", "value": False},




        ],
    },
}


AGNES_ENDPOINT = "/images/generations"















IMAGE_PROVIDERS = (
    {"key": "ark", "label": _pn.name_of("ark"), "patch_mask": True},
    {"key": "ms", "label": _pn.name_of("ms"), "patch_mask": True},











    {"key": "wan", "label": _pn.name_of("wan"), "patch_mask": True},



    {"key": "agnes", "label": _pn.name_of("agnes"), "patch_mask": False},




    {"key": "comfyui", "label": _pn.name_of("comfyui"), "patch_mask": True},
)
IMAGE_PROVIDER_ORDER = tuple(p["key"] for p in IMAGE_PROVIDERS)



IMAGE_PROVIDER_LABELS = {p["key"]: p["label"] for p in IMAGE_PROVIDERS}

IMAGE_PROVIDER_HOSTS = tuple(k for k in IMAGE_PROVIDER_ORDER if k != "agnes")
_PATCH_MASK_BY_KEY = {p["key"]: bool(p.get("patch_mask")) for p in IMAGE_PROVIDERS}


def media_key(prov):
    
    for f in (PROVIDERS.get(str(prov or "").lower()) or {}).get("fields") or []:
        if f.get("kind") == "media":
            return f.get("to") or "images"
    return "images"


def supports_patch_mask(prov):
    
    return _PATCH_MASK_BY_KEY.get(str(prov or "").lower(), False)


def resolve_image_provider(enabled, ready, selected=None):
    
    en = [k for k in IMAGE_PROVIDER_ORDER
          if k in IMAGE_PROVIDER_HOSTS and k in set(enabled or ())]
    sel = str(selected or "").strip().lower()
    if sel not in IMAGE_PROVIDER_LABELS:
        sel = en[0] if en else "ms"
    rd = {k: bool((ready or {}).get(k)) for k in IMAGE_PROVIDER_ORDER}
    winner = sel



    conflict = False
    if not rd.get(sel, False):
        note = "尚未配置访问密钥。请点击左侧「服务商设置」填入密钥（或 .env 配置 AGNES_API_KEY 后重启）。"
    else:
        note = ""
    return {"winner": winner, "selected": sel, "enabled": en, "conflict": conflict,
            "fallback": False, "ready": rd, "note": note}


def input_caps(prov):
    
    spec = (PROVIDERS.get(str(prov or "").lower()) or {}).get("input")
    return dict(spec) if isinstance(spec, dict) else {}





def _ratio_pair(ratio):
    
    m = re.match(r"^\s*(\d+(?:\.\d+)?)\s*[:：xX*/]\s*(\d+(?:\.\d+)?)\s*$", str(ratio or ""))
    if not m:
        return (1.0, 1.0)
    a, b = float(m.group(1)), float(m.group(2))
    return (a, b) if a > 0 and b > 0 else (1.0, 1.0)


def _snap(v, up=None):
    
    v = int(v)
    if up is True:
        return max(_SNAP, ((v + _SNAP - 1) // _SNAP) * _SNAP)
    if up is False:
        return max(_SNAP, (v // _SNAP) * _SNAP)
    return max(_SNAP, int(round(v / float(_SNAP))) * _SNAP)


def _clamp_tier(size, tiers):
    
    tpx = float(PIXEL_TIERS.get(str(size).upper(), 0) or 0)
    best, bd = tiers[0], None
    for x in tiers:
        d = abs(math.log(PIXEL_TIERS[x] / tpx)) if tpx > 0 else 0
        if bd is None or d < bd:
            best, bd = x, d
    return best


def resolve_tier(size, caps):
    
    tiers = (caps or {}).get("tiers") or FALLBACK_CAPS["ark"]["tiers"]
    t = str(size or "").upper().strip()
    if t in tiers:
        return t
    if t in PIXEL_TIERS:
        return _clamp_tier(t, tiers)
    return tiers[0]


def nearest_tier_by_px(px, allowed=None):
    
    try:
        px = float(px)
    except (TypeError, ValueError):
        px = 0.0
    pool = [t for t in (allowed or PIXEL_TIERS) if t in PIXEL_TIERS] or list(PIXEL_TIERS)
    if px <= 0:
        return pool[0]
    best, bd = pool[0], None
    for t in pool:
        d = abs(math.log(PIXEL_TIERS[t] / px))
        if bd is None or d < bd:
            best, bd = t, d
    return best


def parse_src_size(v):
    
    m = re.match(r"^\s*(\d{1,5})\s*[xX×]\s*(\d{1,5})\s*$", str(v or ""))
    if not m:
        return None
    w, h = int(m.group(1)), int(m.group(2))
    return (w * h) if (w > 0 and h > 0) else None


def _size_by_pixel_range(tier, a, b, caps, src_px=None):
    
    if src_px:
        target = float(src_px)
    else:
        t = resolve_tier(tier, caps)
        target = float(PIXEL_TIERS[t])
    lo = float(caps.get("min_px") or FALLBACK_CAPS["ark"]["min_px"])
    hi = float(caps.get("max_px") or FALLBACK_CAPS["ark"]["max_px"])
    r = min(_RATIO_MAX, max(_RATIO_MIN, a / b))

    w = _snap(math.sqrt(target * r))
    h = _snap(math.sqrt(target / r))
    for _ in range(8):
        px = w * h
        if lo <= px <= hi:
            break
        grow = px < lo
        s = math.sqrt((lo if grow else hi) / px)
        w = _snap(w * s, grow)
        h = _snap(h * s, grow)
    return f"{w}x{h}"


def _size_by_edge_range(tier, a, b, caps, src_px=None, ratio=None):
    
    lo = float(caps.get("edge_min") or FALLBACK_CAPS["ms"]["edge_min"])
    hi = float(caps.get("edge_max") or FALLBACK_CAPS["ms"]["edge_max"])

    tkey = str(tier or "").upper().strip()
    presets = (caps.get("tier_presets") or {}).get(tkey) if (tkey and not src_px) else None
    if presets:
        hit = presets.get(str(ratio or "").strip())
        if hit:
            w, h = int(hit[0]), int(hit[1])




            hard = int(caps.get("edge_hard_max") or MS_EDGE_HARD_MAX)
            if max(w, h) > hard:
                if a >= b:
                    w, h = hard, int(_snap(hard * b / float(a)))
                else:
                    w, h = int(_snap(hard * a / float(b))), hard
            return "%dx%d" % (w, h)
        hi = max(hi, float(max(max(w, h) for w, h in presets.values())))
        target = float(PIXEL_TIERS.get(tkey) or PIXEL_TIERS["1K"])
    elif src_px:
        target = float(src_px)
    elif caps.get("size_policy") == "fill_max":




        target = hi * hi
    else:
        target = float(PIXEL_TIERS.get(tkey)
                       or PIXEL_TIERS["1K"])
    r = min(_RATIO_MAX, max(_RATIO_MIN, a / b))

    w0 = math.sqrt(target * r)
    h0 = math.sqrt(target / r)
    longest = max(w0, h0)
    if longest > hi:
        s = hi / longest
        w0 *= s
        h0 *= s
    shortest = min(w0, h0)
    if shortest < lo:
        s = lo / shortest
        w0 *= s
        h0 *= s

    w = _snap(w0)
    h = _snap(h0)
    w = int(max(lo, min(hi, w)))
    h = int(max(lo, min(hi, h)))
    return f"{w}x{h}"


def solve_size(tier, ratio, rule, caps, src_px=None, allowed_tiers=None):
    
    if rule == "tier_string":
        if src_px:
            return nearest_tier_by_px(src_px, allowed_tiers)
        return str(tier or "").upper().strip() or "1K"
    a, b = _ratio_pair(ratio)
    if rule == "edge_range":
        return _size_by_edge_range(tier, a, b, caps or {}, src_px=src_px, ratio=ratio)
    return _size_by_pixel_range(tier, a, b, caps or {}, src_px=src_px)


def tier_fits(tier, ratio, rule, caps):
    
    px = PIXEL_TIERS.get(str(tier or "").upper().strip())
    if not px:
        return False
    if rule == "tier_string":
        return True
    a, b = _ratio_pair(ratio)
    r = min(_RATIO_MAX, max(_RATIO_MIN, a / b))
    ideal_w = _snap(math.sqrt(px * r))
    ideal_h = _snap(math.sqrt(px / r))
    try:
        got = solve_size(tier, ratio, rule, caps)
        w, h = (int(x) for x in got.split("x"))
    except Exception:
        return False
    return abs(w - ideal_w) <= _SNAP and abs(h - ideal_h) <= _SNAP


def reachable_tiers(provider, caps_map, ratio="1:1"):
    



    rule = PROVIDERS.get(str(provider or "").lower(), {}).get("size_rule") or "edge_range"
    out = []
    for t in ("1K", "2K", "3K", "4K"):
        for c in (caps_map or {}).values():
            if c.get("tiers") and rule == "pixel_range":
                hit = t in c["tiers"]
            elif (c.get("tier_presets") or {}).get(t):
                hit = True
            elif t == "1K" and c.get("size_policy") == "fill_max":
                hit = True
            else:
                hit = tier_fits(t, ratio, rule, c)
            if hit:
                if t not in out:
                    out.append(t)
                break
    return out





def _pick(p, src):
    
    paths = [src] if isinstance(src, str) else list(src or [])
    for path in paths:
        cur = p
        for part in str(path).split("."):
            cur = cur.get(part) if isinstance(cur, dict) else None
            if cur is None:
                break
        if cur:
            return cur
    return None


def build_payload(provider, payload, first_model=None):
    
    spec = PROVIDERS.get(provider)
    if not spec:
        raise ValueError(f"未登记的生图服务商：{provider}")
    p = payload or {}

    model = str(p.get("model") or "").strip() or str(first_model or "").strip()
    caps = caps_for(model, provider)

    _cap_vals = _caps_switch.resolve(caps, p)

    out = {}
    for f in spec["fields"]:
        to = f["to"]
        kind = f["kind"]

        if kind == "const":
            if f.get("gate") and not caps.get(f["gate"]):
                continue
            out[to] = f["value"]
            continue

        if kind == "cap":


            decl = caps.get(f.get("cap") or to)
            if not isinstance(decl, dict):
                continue



            v = _cap_vals.get(f.get("cap") or to)
            if v is None:
                continue
            if f.get("wrap"):
                out[to] = {str(f["wrap"]): v}
            else:
                out[to] = v
            continue

        if kind == "model":
            if model:
                out[to] = model
            continue

        if kind == "size":

            out[to] = solve_size(p.get("size"), p.get("ratio"), spec["size_rule"], caps,
                                 src_px=parse_src_size(p.get("src_size")))
            continue

        if kind == "text":
            v = p.get(f.get("from") or to)
            out[to] = v if v not in (None, "") else f.get("default", "")
            continue

        if kind == "media":
            v = _pick(p, f.get("from") or to)
            if isinstance(v, str):
                v = [v]
            v = [x for x in (v or []) if x]
            if v:
                out[to] = v
            continue

        if kind == "cast_int":
            if f.get("gate") and not caps.get(f["gate"]):
                continue
            raw = _pick(p, f.get("from") or to)
            if raw in (None, ""):
                continue
            try:
                out[to] = int(raw)
            except (TypeError, ValueError):
                pass
            continue

        if kind == "loras":



            raw = _pick(p, f.get("from") or to)
            if raw in (None, "", [], {}):
                continue
            try:
                from server import ms_provider as _msp
            except ImportError:
                import ms_provider as _msp
            out[to] = _msp.loras_to_ms(raw)
            if out[to] is None:
                del out[to]
            continue

    return out


def model_limits_map(provider):
    
    out = {}
    for m, c in CAPS.items():
        if MODEL_PROVIDER.get(m) == provider:
            out[m] = dict(c)
    return out




IMAGE_RATIOS = ("1:1", "4:3", "3:4", "3:2", "2:3", "16:9", "9:16", "21:9")


def size_options_for(model, provider=None):
    
    c = caps_for(model, provider)
    prov = MODEL_PROVIDER.get(model, provider)
    rule = PROVIDERS.get(prov, {}).get("size_rule", "tier_string")



    if prov == "comfyui":
        tiers = list(c.get("tiers") or ["2K", "4K"])
        return {r: [{"v": t, "s": t} for t in tiers]
                for r in (c.get("ratios") or IMAGE_RATIOS)}
    out = {}
    for ratio in IMAGE_RATIOS:
        items = []
        if rule == "tier_string":
            for t in AGNES_TIERS:
                items.append({"v": t, "s": t})
        elif rule == "edge_range":
            if c.get("size_policy") == "fill_max":



                sz = solve_size(None, ratio, rule, c)
                items.append({"v": "1K", "s": sz})
            else:



                items.append({"v": "1K", "s": solve_size("1K", ratio, rule, c)})


            _seen = [it["v"] for it in items]
            for t in (c.get("tier_presets") or {}):
                if t not in _seen:
                    items.append({"v": t, "s": solve_size(t, ratio, rule, c)})
        else:
            for t in (c.get("tiers") or list(AGNES_TIERS)):
                items.append({"v": t, "s": solve_size(t, ratio, rule, c)})
        out[ratio] = items
    return out


def preview_size(model, ratio, src_size=None, provider=None):
    
    c = caps_for(model, provider)
    prov = MODEL_PROVIDER.get(model, provider)

    if prov == "comfyui":
        return str((c.get("tiers") or ["2K"])[0])
    rule = PROVIDERS.get(prov, {}).get("size_rule", "tier_string")
    tier = None
    if rule == "edge_range" and c.get("size_policy") != "fill_max":
        tier = "1K"
    if rule == "tier_string":
        tier = None
    return solve_size(tier, ratio, rule, c, src_px=parse_src_size(src_size) if src_size else None,
                      allowed_tiers=AGNES_TIERS)
