


PROVIDER_NAMES = {
    "agnes": "Agnes",
    "ark": "火山方舟",
    "ms": "魔搭 ModelScope",
    "wan": "阿里云百炼",
    "comfyui": "ComfyUI",
    "sand": "Sand AI",
    "mimo": "小米 MiMo",
    "openrouter": "OpenRouter",
    "custom": "自定义 OpenAI",
}


def name_of(key, default=""):
    
    k = str(key or "").strip().lower()
    return PROVIDER_NAMES.get(k) or str(default or key or "")


def labels(keys=None):
    
    ks = list(PROVIDER_NAMES) if keys is None else list(keys)
    return {k: name_of(k) for k in ks}
