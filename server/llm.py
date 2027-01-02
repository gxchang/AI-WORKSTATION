
import os
import re
import json
import threading
import time

import requests
from urllib3.util.retry import Retry
from requests.adapters import HTTPAdapter





_USE_CASES = ("assistant", "storyboard")





try:
    from . import provider_names as _pn
except ImportError:
    import provider_names as _pn

LLM_PROVIDERS = (
    {"key": "custom", "label": _pn.name_of("custom")},
    {"key": "ms", "label": _pn.name_of("ms")},
    {"key": "agnes", "label": _pn.name_of("agnes")},
    {"key": "wan", "label": _pn.name_of("wan")},
)
LLM_PROVIDER_ORDER = tuple(p["key"] for p in LLM_PROVIDERS)
LLM_PROVIDER_LABELS = {p["key"]: p["label"] for p in LLM_PROVIDERS}

LLM_PROVIDER_HOSTS = tuple(k for k in LLM_PROVIDER_ORDER if k != "agnes")


_AGNES_MODEL_KEY = "chat_models"

_AGNES_DEFAULT_MODEL = ["agnes-3.1-flash", "agnes-3.1-pro", "agnes-3.0-flash", "agnes-2.5-flash"]


DEFAULT_MS_CHAT_MODEL = "ZhipuAI/GLM-5.3-Flash"

DEFAULT_MS_BUDGET = 4096

_LOCK = threading.RLock()



def _provider():
    
    import server.provider as _p
    return _p


def _ms():
    
    import server.ms_provider as _m
    return _m


def _custom():
    
    import server.custom_provider as _c
    return _c


def _wan():
    
    import server.wan_provider as _w
    return _w


def _host(key):
    
    return {"custom": _custom, "ms": _ms, "wan": _wan}.get(key, lambda: None)()






def _build_llm_session():
    s = requests.Session()
    retry = Retry(
        total=4,
        connect=4,
        read=4,
        status=3,
        backoff_factor=0.8,
        status_forcelist=(500, 502, 503, 504),
        allowed_methods=frozenset(["GET", "POST", "HEAD", "PUT", "DELETE"]),
        respect_retry_after_header=True,
    )
    adapter = HTTPAdapter(max_retries=retry, pool_connections=4, pool_maxsize=8)
    s.mount("https://", adapter)
    s.mount("http://", adapter)
    s.headers.update({"Connection": "keep-alive"})
    return s


_LLM_SESSION = _build_llm_session()



def resolve_llm_provider(use_case, enabled, ready, selected=None):
    
    en = [k for k in LLM_PROVIDER_ORDER
          if k in LLM_PROVIDER_HOSTS and k in set(enabled or ())]
    sel = str(selected or "").strip().lower()
    if sel not in LLM_PROVIDER_LABELS:
        sel = en[0] if en else "agnes"
    rd = {k: bool((ready or {}).get(k)) for k in LLM_PROVIDER_ORDER}
    winner = sel
    conflict = len(en) > 1
    if not rd.get(sel, False):
        note = "尚未配置访问密钥。请点击左侧「服务商设置」填入密钥（或 .env 配置 AGNES_API_KEY 后重启）。"
    elif conflict:
        note = ("检测到多家同时勾选（%s），当前按选中的「%s」生效；重新勾选一家即可收敛。"
                % ("、".join(LLM_PROVIDER_LABELS[k] for k in en), LLM_PROVIDER_LABELS[sel]))
    else:
        note = ""
    return {"winner": winner, "selected": sel, "enabled": en, "conflict": conflict,
            "fallback": False, "ready": rd, "note": note}


def _resolve_now(use_case=None):
    
    en = [k for k in LLM_PROVIDER_HOSTS if _host(k).chat_model_enabled()]
    ready = {}
    for k in LLM_PROVIDER_HOSTS:
        h = _host(k)
        ok = True
        if hasattr(h, "ready_state"):
            ok, _why = h.ready_state()
        ready[k] = bool(ok) and bool(h.chat_model())
    ready["agnes"] = bool(_provider().get("api_key"))
    return resolve_llm_provider(None, en, ready, _provider().get_choice("llm", en))


def route(use_case=None):
    
    if use_case is not None and use_case not in _USE_CASES:
        raise ValueError(f"未知 LLM 用例：{use_case!r}（应为 assistant / storyboard，合并后仅作兼容）")
    return _resolve_now()["winner"]


def provider_models_map():
    
    out = {}
    try:
        _a = list(_provider().get(_AGNES_MODEL_KEY) or [])
    except Exception:
        _a = []
    out["agnes"] = _a or list(_AGNES_DEFAULT_MODEL)
    for k in LLM_PROVIDER_HOSTS:
        h = _host(k)
        try:
            out[k] = list(h.chat_model() or [])
        except Exception:
            out[k] = []
    return out


def catalog():
    
    _def = route()
    _order = [_def] + [k for k in LLM_PROVIDER_ORDER if k != _def]
    _mm = provider_models_map()
    out = []
    for k in _order:
        ok, _why = configured(backend=k)
        out.append({"key": k, "label": LLM_PROVIDER_LABELS.get(k, k),
                    "default": k == _def, "ready": bool(ok),
                    "models": list(_mm.get(k) or [])})
    return out


def all_models():
    
    out = []
    for ent in catalog():
        for m in ent["models"]:
            if m not in out:
                out.append(m)
    return out


def provider_of_model(model, default=None):
    
    m = str(model or "").strip()
    if m:
        _mm = provider_models_map()
        for k in LLM_PROVIDER_ORDER:
            if m in (_mm.get(k) or []):
                return k
    return default if default is not None else route()


def any_configured():
    
    for k in LLM_PROVIDER_ORDER:
        try:
            if configured(backend=k)[0]:
                return True
        except Exception:
            continue
    return False


def models_for(use_case=None):
    
    be = route()
    if be == "ms":
        return list(_ms().chat_model() or [DEFAULT_MS_CHAT_MODEL])
    if be == "custom":
        return list(_custom().chat_model() or [])
    if be == "wan":
        return list(_wan().chat_model() or [])
    lst = _provider().get(_AGNES_MODEL_KEY) or []
    return list(lst) if lst else list(_AGNES_DEFAULT_MODEL)


def default_model(use_case=None):
    
    m = models_for()
    if m:
        return m[0]
    return DEFAULT_MS_CHAT_MODEL if route() == "ms" else _AGNES_DEFAULT_MODEL[0]



def configured(use_case=None, backend=None):
    
    be = str(backend or "").strip().lower() or route()
    if be == "ms":
        if not _ms().chat_model_enabled():
            return False, "已路由到魔搭，但未勾选「切换到魔搭接口」"
        if not _ms().chat_model():
            return False, "已路由到魔搭，但「魔搭」标签页未填模型（2026-11-14 起缺项只报错、不换家）"
        return True, ""
    if be == "custom":
        ok, why = _custom().ready_state()
        if not ok:
            return False, f"已路由到「自定义 OpenAI」，但{why}"
        return True, ""
    if be == "wan":
        ok, why = _wan().ready_state()
        if not ok:
            return False, f"已路由到「阿里云百炼」，但{why}"
        if not _wan().chat_model():
            return False, "已路由到「阿里云百炼」，但「百炼」标签页未填文本模型（2026-11-14 起缺项只报错、不换家）"
        return True, ""
    if not _provider().get("api_key"):
        return False, "尚未配置 Agnes 访问密钥（在「Agnes」标签页填写接口地址与密钥，或配置 .env）"
    return True, ""



def _thinking_params(backend, thinking, use_case=None, model=None):
    
    if thinking is None:
        thinking = True
    if backend == "ms":


        m = ""
        try:
            lst = _ms().chat_model() or []
            m = (lst[0] if lst else "")
        except Exception:
            m = ""
        if "qwen" in m.lower():
            return {"chat_template_kwargs": {"enable_thinking": bool(thinking)}}
        if not thinking:
            return {"thinking": {"type": "disabled"}}
        budget = None
        if hasattr(_ms(), "chat_budget_tokens"):
            budget = _ms().chat_budget_tokens()
        p = {"thinking": {"type": "enabled"}}
        if budget:
            p["thinking"]["budget_tokens"] = budget
        return p
    if backend == "custom":
        if not thinking:
            return {}
        effort = None
        if hasattr(_custom(), "chat_budget_effort"):
            effort = _custom().chat_budget_effort()
        return {"reasoning_effort": effort} if effort else {}
    if backend == "wan":



        p = {"enable_thinking": bool(thinking)}
        effort = None
        if thinking and hasattr(_wan(), "chat_budget_effort"):
            effort = _wan().chat_budget_effort()
        if effort:
            p["reasoning_effort"] = effort




        p["preserve_thinking"] = False
        return p




    p = {"chat_template_kwargs": {"enable_thinking": bool(thinking)}}
    if thinking:
        eff = None
        try:
            eff = _provider().chat_budget_effort(model)
        except Exception:
            eff = None
        if eff:


            p["reasoning_effort"] = eff
    return p


def thinking_params(use_case=None, backend=None, model=None):
    
    be = backend or route()
    host = _host(be)
    if be == "agnes" or host is None or not hasattr(host, "chat_thinking"):
        on = bool(_provider().chat_thinking())
    else:
        on = bool(host.chat_thinking())
    return _thinking_params(be, on, model=model)


def caps(use_case, kind, model=None):
    
    be, _m = _cap_backend(model)
    h = _host(be)
    if h is None:
        h = _provider()
    if not hasattr(h, "chat_caps"):
        return True
    return bool(h.chat_caps(kind))


def active_model():
    
    try:
        m = _provider().get_gen_model("text")
    except Exception:
        m = ""
    if m:
        try:
            if m in (all_models() or []):
                return m
        except Exception:
            return m
    try:
        return default_model()
    except Exception:
        return ""


def _cap_backend(model=None):
    
    m = model or default_model()
    be = route()
    if m:
        be = provider_of_model(m, be)
    return be, m


def ctx_limit(use_case=None, model=None):
    
    be, m = _cap_backend(model)
    if be == "agnes":
        return _provider().chat_ctx_limit(model=m)
    h = _host(be)
    return h.chat_ctx_limit() if hasattr(h, "chat_ctx_limit") else None


def max_output_for(use_case=None, default=None, model=None):
    
    be, m = _cap_backend(model)
    if be == "agnes":
        v = _provider().chat_max_output(model=m)
        return int(v) if v else default
    h = _host(be)
    if h is not None:
        if hasattr(h, "chat_max_output"):
            v = h.chat_max_output()
            if v:
                return int(v)
        return default
    return default



def chat(use_case, messages, model=None, tools=None, tool_choice=None,
         stream=False, max_tokens=None, temperature=0.2,
         timeout=(60, 300)):
    
    if use_case is not None and use_case not in _USE_CASES:
        raise ValueError(f"未知 LLM 用例：{use_case!r}")



    be = route()
    if model:
        be = provider_of_model(model, be)
    host = _host(be)
    if be == "ms":
        base = _ms().get("base_url")
        key = _ms().get("api_key")
    elif be == "custom":
        base = _custom().get("base_url")
        key = _custom().get("api_key")
    elif be == "wan":
        base = _wan().compatible_base_url()
        key = _wan().api_key()
    else:
        base = _provider().get("base_url")
        key = _provider().get("api_key")

    if not key:
        raise RuntimeError(f"LLM 后端「{be}」未配置密钥，无法发起 chat 请求")


    _chosen_model = model or default_model()
    print(f"[llm.chat] use_case={use_case} backend={be} model={_chosen_model} url={base}/chat/completions", flush=True)

    model = _chosen_model
    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
    }
    if max_tokens is not None:



        payload["max_completion_tokens" if be == "wan" else "max_tokens"] = max_tokens
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = tool_choice or "auto"




    payload.update(thinking_params(backend=be, model=model))
    if stream:
        payload["stream"] = True



        payload["stream_options"] = {"include_usage": True}

    url = f"{base}/chat/completions"
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    _resp = _LLM_SESSION.post(url, headers=headers, json=payload, timeout=timeout, stream=stream)
    if stream and getattr(_resp, "status_code", None) == 400 and "stream_options" in payload:
        try:
            _body = _resp.get_data(as_text=True)
        except Exception:
            _body = ""

        if "stream_options" in _body or "unexpected" in _body.lower() or "extra" in _body.lower():
            print("[llm.chat] 上游不认 stream_options，去掉后重试一次（用量改本地兜底）", flush=True)
            payload.pop("stream_options", None)
            _resp = _LLM_SESSION.post(url, headers=headers, json=payload,
                                      timeout=timeout, stream=stream)
    return _resp



def describe(r):
    
    try:
        code = r.status_code
        if code == 200:
            d = r.json() or {}
            ch = (d.get("choices") or [{}])[0]
            u = d.get("usage") or {}
            if ch.get("finish_reason") is None and not u.get("total_tokens"):
                return ("上游返回了空响应（未产生任何 token）—— 疑似限流/过载，"
                        "请稍后重试；若反复出现请更换模型或服务商标签页。")
            if ch.get("finish_reason") == "length":
                return "输出因达到 max_tokens 上限被截断 —— 请调大输出上限或缩减任务。"
            return ""
        if code == 429:
            return "触发上游限流（HTTP 429）—— 请稍后重试，或降低调用频率。"
        if code in (401, 403):
            return "访问令牌被拒绝（HTTP %d）—— 请核对该标签页的 API Key。" % code
        if code == 400:
            return ("请求被上游拒绝（HTTP 400）—— 常见原因：模型名不存在/已下线，"
                    "或参数超出该模型限制。请核对模型清单与参数。")
        if code >= 500:
            return "上游服务故障（HTTP %d）—— 请稍后重试。" % code
        return ""
    except Exception:
        return ""













_TOOL_MARK_RULES = (
    {"key": "dsml", "open": "<｜DSML｜", "close": "</｜DSML｜ calls>", "alias_close": "<｜DSML｜ calls>"},
    {"key": "hermes", "open": "<tool_call", "close": "</tool_call>"},
)

_TOOL_MARK_OPENERS = tuple(r["open"] for r in _TOOL_MARK_RULES)


def strip_tool_marks(text):
    
    s = text or ""
    cut = len(s)
    for op in _TOOL_MARK_OPENERS:
        i = s.find(op)
        if 0 <= i < cut:
            cut = i
    return s[:cut].strip(), (1 if cut < len(s) else 0)













_USAGE_CACHE_KEYS = ("cache_read_input_tokens", "cached_tokens", "cache_tokens",
                     "prompt_cache_hit_tokens")
_USAGE_CACHE_WRITE_KEYS = ("cache_creation_input_tokens", "prompt_cache_miss_tokens")


def _u_int(v):
    
    try:
        n = int(v)
    except Exception:
        return 0
    return n if n > 0 else 0


def normalize_usage(u):
    
    if not isinstance(u, dict):
        return {"input": 0, "output": 0, "total": 0, "cache_read": 0,
                "cache_write": 0, "video": 0}
    inp = _u_int(u.get("prompt_tokens"))
    if not inp:

        inp = (_u_int(u.get("input_tokens"))
               + _u_int(u.get("cache_read_input_tokens"))
               + _u_int(u.get("cache_creation_input_tokens")))
    out = _u_int(u.get("completion_tokens")) or _u_int(u.get("output_tokens"))
    total = _u_int(u.get("total_tokens")) or (inp + out)

    det = u.get("prompt_tokens_details")
    cread = _u_int(det.get("cached_tokens")) if isinstance(det, dict) else 0
    if not cread:
        for k in _USAGE_CACHE_KEYS:
            cread = _u_int(u.get(k))
            if cread:
                break
    cwrite = 0
    for k in _USAGE_CACHE_WRITE_KEYS:
        cwrite = _u_int(u.get(k))
        if cwrite:
            break

    cread = min(cread, inp)


    vid = _u_int(det.get("video_tokens")) if isinstance(det, dict) else 0
    if vid > inp:
        vid = inp
    return {"input": inp, "output": out, "total": total,
            "cache_read": cread, "cache_write": cwrite, "video": vid}


def iter_chat_stream(response, on_reasoning=None, on_delta=None, on_tool=None):
    
    acc = think_acc = ""
    stripped_any = False
    tc_buf = {}
    announced = False
    _on_r = on_reasoning or (lambda inc: None)
    _on_d = on_delta or (lambda inc: None)

    emitted = 0
    for raw in response.iter_lines(decode_unicode=False):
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






        _u = obj.get("usage")
        if isinstance(_u, dict) and _u:
            try:
                response._agent_usage = _u
                response._agent_usage_norm = normalize_usage(_u)
            except Exception:
                pass
            if not (obj.get("choices") or []):
                continue
        delta = ((obj.get("choices") or [{}])[0].get("delta") or {})
        rc = delta.get("reasoning_content")
        if rc:
            if think_acc and rc.startswith(think_acc) and len(rc) > len(think_acc):
                inc = rc[len(think_acc):]
            elif think_acc and rc == think_acc and len(think_acc) >= 64:
                inc = ""
            else:
                inc = rc
            if inc:
                think_acc += inc
                _on_r(inc)
        c = delta.get("content")
        if c:
            if acc and c.startswith(acc) and len(c) > len(acc):
                inc = c[len(acc):]
            elif acc and c == acc and len(acc) >= 64:
                inc = ""
            else:
                inc = c
            if inc:
                acc += inc
                clean, stripped = strip_tool_marks(acc)
                if stripped:
                    stripped_any = True


                if len(clean) > emitted:
                    _on_d(clean[emitted:])
                    emitted = len(clean)
        for tc in (delta.get("tool_calls") or []):
            idx = tc.get("index", 0)
            b = tc_buf.setdefault(idx, {"id": "", "name": "", "args": ""})
            if tc.get("id"):
                b["id"] = tc["id"]
            fn = tc.get("function") or {}
            if fn.get("name"):
                b["name"] = fn["name"]
                if not announced:
                    announced = True
                    if on_tool:
                        on_tool(fn["name"])
            if fn.get("arguments"):
                b["args"] += fn["arguments"]
    clean, _ = strip_tool_marks(acc)
    content = clean.strip()
    think = think_acc.strip()
    if not think:


        pass
    calls = [{"id": tc_buf[i].get("id") or ("call_%d" % i),
              "name": tc_buf[i].get("name") or "",
              "arguments": tc_buf[i].get("args") or "{}"}
             for i in sorted(tc_buf.keys())]
    return content, think, calls, stripped_any
