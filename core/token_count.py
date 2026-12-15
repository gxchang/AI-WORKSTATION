
from functools import lru_cache

_ENCODING = "o200k_base"
_enc = None
_enc_tried = False


def _get_enc():
    
    global _enc, _enc_tried
    if _enc_tried:
        return _enc
    _enc_tried = True
    try:
        import tiktoken
        _enc = tiktoken.get_encoding(_ENCODING)
    except Exception:
        _enc = None
    return _enc


def encoding_name():
    
    return _ENCODING if _get_enc() is not None else None


def _count_uncached(text):
    enc = _get_enc()
    s = "" if text is None else str(text)
    if enc is None:
        return len(s)
    try:
        return len(enc.encode(s, disallowed_special=()))
    except Exception:
        return len(s)


@lru_cache(maxsize=4096)
def count_tokens(text):
    
    return _count_uncached(text)


def reset_cache():
    
    count_tokens.cache_clear()
