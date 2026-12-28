


_BOOL_TRUE = (True, 1, "1", "true", "True", "TRUE", "on", "开")
_BOOL_FALSE = (False, 0, "0", "false", "False", "FALSE", "off", "关")


def value(decl, raw=None, size=None):
    
    if not isinstance(decl, dict):
        return None
    t = str(decl.get("type") or "bool").strip().lower()
    if t == "enum":
        vals = [str(x) for x in (decl.get("values") or ())]
        only = decl.get("only_at") or {}
        sz = str(size or "").strip().lower()

        def _ok(v):
            if v not in vals:
                return False
            need = str(only.get(v) or "").strip().lower()
            return (not need) or (not sz) or (need == sz)

        v = str(raw).strip() if raw not in (None, "") else ""
        if v and _ok(v):
            return v
        dflt = str(decl.get("default") or (vals[0] if vals else "")).strip()
        if dflt and _ok(dflt):
            return dflt

        for c in vals:
            if _ok(c):
                return c
        return dflt or None

    if raw in _BOOL_TRUE:
        return True
    if raw in _BOOL_FALSE:
        return False
    d = decl.get("default")
    return True if d is None else bool(d)


def _decls(caps):
    
    out = {}
    for k, d in (caps or {}).items():
        if isinstance(d, dict) and str(d.get("type") or "").strip().lower() in ("bool", "enum"):
            out[k] = d
    return out


def resolve(caps, raw=None, size=None):
    
    raw = raw or {}
    ds = _decls(caps)
    vals = {k: value(d, raw.get(k), size=size) for k, d in ds.items()}
    for k, d in ds.items():
        rule = (d.get("forces") or {}).get(str(vals.get(k)))
        if isinstance(rule, dict):
            for pk, pv in rule.items():
                if pk in vals:
                    vals[pk] = pv
    return vals


def label_of(decl, v):
    
    if isinstance(decl, dict):
        labs = decl.get("labels") or {}
        if str(v) in labs:
            return str(labs[str(v)])
    return str(v)
