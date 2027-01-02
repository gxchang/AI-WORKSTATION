
import json
import os
import re
import time
import unicodedata
from urllib.parse import unquote

import requests
from flask import request, jsonify, send_file, send_from_directory, Response, abort, make_response

import server.payload_media as _pm


import server.core as _core_mod
import server.provider as _provider
import server.tts_provider as _ttsprov
import server.tts_models as _ttsmodels
import server.ark_provider as _arkprov
import server.comfyui_provider as _xgprov
import server.wan_provider as _wanprov
import server.sand_provider as _sandprov
from server.video_caps import (
    video_provider_models as _video_provider_models,
    video_provider_state as _video_provider_state,
    video_provider_catalog as _video_provider_catalog,
    video_all_models as _video_all_models,
    video_provider_of as _video_provider_of,
)
import server.ms_provider as _msprov
import server.llm as _llm
import server.agent_runs as _runst
import server.imgen as _imgen
import server.caps_switch as _caps_switch
from core import token_count as _tokcnt
from core import media_gc as _mgc
from core import thumbs as _thumbs

import server.tts_client as _ttsclient
import server.msg_store as _msgst
import server.session_crud as _scrud
import assets_api.store as _assets_store
import server.depth as _depthmod
import server.depth_env as _depth_env
import server.depth_boot as _depth_boot










from server.core import (
    ALLOWED_EXTS, ASSETS_DIR, DOWNLOAD_ALLOW_HOSTS, FRONTEND_DIR, IMG_EXTS,
    MODEL_LIMITS, VID_EXTS,
    _AGNES_SESSION, _BOOT_ID, _DB_LOCK, _ROOT, _TASKS_LOCK,
    _cfg_base, _cfg_key, _cfg_poll, _create_task, _db_conn, _delete_agent_session,
    _ensure_db,
    _get_task, _infer_ext_and_mime, _llm_chat_completions, _load_agent_sessions,
    _load_history, _load_sessions, _load_tasks,
    _is_task_canceled, _mark_task_canceled, _persist_generated_video, _public_base,
    _register_generated_video,
    cancel_child_tasks,
    _safe_name, _save_agent_sessions, _save_history, _save_sessions,
    _sync_result_to_session, _to_b64_if_local,
    _task_stage, _queue_depth,
    _update_task,
    app,
)

import uuid, time
import queue as _queue, threading as _threading
from longvideo_api._core import _db as _lv_db, _h3_optimize_core, _h3_optimize_stream

@app.errorhandler(Exception)
def _api_json_error(e):
    
    from werkzeug.exceptions import HTTPException
    import traceback
    if isinstance(e, HTTPException):
        if str(request.path).startswith("/api/"):
            return jsonify({"error": e.description or str(e)}), e.code
        return e
    tb = traceback.format_exc()
    try:
        with open(os.path.join(_ROOT, "logs", "server_error.log"), "a", encoding="utf-8") as f:
            f.write("\n=== %s %s ===\n%s\n" % (request.method, request.path, tb))
    except Exception:
        pass
    print(tb)
    return jsonify({"error": "%s: %s" % (type(e).__name__, e)}), 500


@app.route("/<path:_any>", methods=["OPTIONS"])
def _preflight(_any):
    return ("", 204)
@app.route("/favicon.ico")
def _favicon():


    return ("", 204)
@app.route("/api/upload", methods=["POST"])
def api_upload():
    
    if "file" not in request.files:
        return jsonify({"error": "未找到上传文件。"}), 400
    f = request.files["file"]
    if not f or not f.filename:
        return jsonify({"error": "文件名为空。"}), 400
    ext = f.filename.rsplit(".", 1)[-1].lower() if "." in f.filename else ""
    if ext not in ALLOWED_EXTS:
        return jsonify({"error": f"不支持的文件类型 .{ext}（仅支持图片/音频/视频）"}), 400
    kind = "image" if ext in IMG_EXTS else ("video" if ext in VID_EXTS else "audio")

    if kind == "video":
        f.stream.seek(0, 2)
        _vsz = f.stream.tell()
        f.stream.seek(0)
        if _vsz > 256 * 1024 * 1024:
            return jsonify({"error": f"视频过大（{_vsz // (1024 * 1024)}MB），参考视频上限 256MB。"}), 400


    h = None
    try:
        from core import asset_index
        h = asset_index.content_hash(f)
        hit = asset_index.find_by_hash(h)
        if hit and os.path.isfile(os.path.join(ASSETS_DIR, hit["name"])):
            url = f"{_public_base()}/assets/{hit['name']}"


            _register_uploaded_asset(hit["name"], url, kind)
            return jsonify({"url": url, "kind": kind, "name": f.filename, "dedup": True})
    except Exception as e:
        print("[WARN] 素材内容索引不可用，回退直接上传:", e, flush=True)
        h = None

    short = uuid.uuid4().hex[:10]
    orig = _safe_name(f.filename.rsplit(".", 1)[0])
    final_name = f"{short}_{orig}.{ext}"
    f.save(os.path.join(ASSETS_DIR, final_name))
    url = f"{_public_base()}/assets/{final_name}"
    try:
        if h:
            from core import asset_index
            asset_index.remember(
                h, final_name, f"/assets/{final_name}",
                os.path.getsize(os.path.join(ASSETS_DIR, final_name)), ext,
            )
    except Exception as e:
        print("[WARN] 素材内容索引写入失败:", e, flush=True)


    _register_uploaded_asset(final_name, url, kind)
    return jsonify({"url": url, "kind": kind, "name": f.filename, "dedup": False})


def _register_uploaded_asset(name, url, kind):
    
    try:
        return _assets_store.register(
            name=name, url=url, type=kind,
            origin=_assets_store.ORIGIN_UPLOADED,
            origin_view=_assets_store.ORIGIN_VIEW_UPLOAD,
            label=os.path.splitext(os.path.basename(name))[0] or None,
        )
    except Exception as e:
        print("[WARN] 上传结果入库失败（不影响上传）:", e, flush=True)
        return None
def _resolve_asset_file(name):
    
    name = _safe_name(name)

    cands = [name]
    if "%" in name:
        try:
            cands.append(unquote(name))
        except Exception:
            pass
    try:
        cands.append(name.encode("latin-1").decode("utf-8"))
    except (UnicodeEncodeError, UnicodeDecodeError):
        pass
    cands.append(unicodedata.normalize("NFC", name))


    m = re.search(r"[0-9a-fA-F]{10}", name)
    if m:
        key = m.group(0)
        for fn in os.listdir(ASSETS_DIR):
            if key in fn:
                cands.append(fn)
                break

    target = unicodedata.normalize("NFC", name).lower()
    for fn in os.listdir(ASSETS_DIR):
        if unicodedata.normalize("NFC", fn).lower() == target:
            cands.append(fn)
            break
    for c in cands:
        full = os.path.join(ASSETS_DIR, _safe_name(c))
        if os.path.isfile(full):
            return full
    return None


@app.route("/api/media/poster")
def api_media_poster():
    
    u = (request.args.get("u") or "").strip()
    full = _tl_local(u)
    if not full or not os.path.isfile(full):
        abort(404)



    import hashlib as _hl
    _key = _hl.sha1(os.path.abspath(full).encode("utf-8")).hexdigest()[:16]
    poster = os.path.join(_thumbs.DIR, _key + ".poster.jpg")
    try:
        os.makedirs(_thumbs.DIR, exist_ok=True)
        if not (os.path.isfile(poster) and os.path.getmtime(poster) >= os.path.getmtime(full)):
            ff = _mt.ffmpeg()
            if not ff:
                abort(503)


            tmp = poster + ".tmp%d.jpg" % os.getpid()


            r = _tl_run([ff, "-y", "-ss", "0.1", "-i", _tl_ffpath(full),
                         "-f", "image2", "-update", "1",
                         "-vf", "scale=320:-1", "-frames:v", "1", "-q:v", "3", tmp], timeout=60)
            if r.returncode != 0 or not os.path.isfile(tmp):
                try:
                    if os.path.isfile(tmp):
                        os.remove(tmp)
                except Exception:
                    pass
                abort(502)
            os.replace(tmp, poster)
    except Exception:
        abort(500)
    return send_file(poster, mimetype="image/jpeg")


def _thumb_or_original(full):
    
    raw = request.args.get("w")
    if not raw:
        return full
    try:
        w = int(raw)
    except (TypeError, ValueError):
        return full
    if w <= 0 or w > 4096:
        return full
    return _thumbs.ensure(full, w) or full


@app.route("/assets/<path:name>")
def serve_asset(name):
    
    full = _resolve_asset_file(name)
    if not full:
        abort(404)
    return send_file(_thumb_or_original(full))

@app.route("/")
def index():
    resp = make_response(send_from_directory(FRONTEND_DIR, "index.html"))
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    resp.headers["Pragma"] = "no-cache"
    resp.headers["Expires"] = "0"
    return resp
def _derive_caps():
    
    st = _depth_env.probe()
    depth = {
        "ok": bool(st["ok"]),
        "via": "local",
        "reason": st["reason"],


        "accel": bool(st["accel"]),

        "setup": "" if st["ok"] else st["setup_cmd"],
        "shorts": [518, 700],
    }
    if not st["ok"]:
        depth["boot"] = _depth_boot.status()
    return {
        "depth": depth,
        "frame": {"ok": True},
        "audio": {"ok": True},
    }


@app.route("/api/config")
def api_config():


    _vm = _provider.get("video_models") or ["agnes-video-2.5-flash", "agnes-video-2.5"]







    _img_st = _img_provider_state()
    _img_prov = _img_st["winner"]
    _img_src = _IMG_PROV_SRC.get(_img_prov, _IMG_PROV_SRC["agnes"])
    _img_label = _imgen.IMAGE_PROVIDER_LABELS.get(_img_prov, "Agnes")


    _img_cat = _img_catalog()
    _img_models = _img_all_models()
    _img_limits = {}
    for _ie in _img_cat:
        _img_limits.update(_img_limits_of(_ie.get("key")))









    _vp_st = _video_provider_state()



    _v_catalog = _video_provider_catalog()
    _vm_out, _vp_limits = _video_all_models(), {}
    _video_limits = dict(MODEL_LIMITS)
    for _vent in _v_catalog:
        _video_limits.update(_vent.get("limits") or {})



    _lv0 = _video_limits.get(_vm_out[0]) or {}
    _lv_sec_bounds = [int(_lv0.get("min_seconds") or 4), int(_lv0.get("max_seconds") or 12)]





    def _img_prov_block(key):
        return {
            "enabled": bool(_IMG_ENABLED_SRC[key]()),
            "ready": bool(_img_st["ready"].get(key)),
            "selected": _img_st["selected"] == key,
            "active": _img_prov == key,
        }




    _tts_st = _tts_provider_state()
    _tts_prov = _tts_st["winner"]


    _tts_cat = _tts_catalog()
    _tts_models = _tts_all_models()
    _tts_caps = {m: _ttsmodels.caps_for(m, _tts_provider_of_model(m)) for m in _tts_models}


    _tts_labels = {m: _ttsmodels.model_label(m, _tts_provider_of_model(m)) for m in _tts_models}


    try:
        _llm_winner = _llm.route()
    except Exception:
        _llm_winner = "agnes"

    def _tts_prov_block(key):
        return {
            "enabled": bool(_TTS_ENABLED_SRC[key]()),
            "ready": bool(_tts_st["ready"].get(key)),
            "selected": _tts_st["selected"] == key,
            "active": _tts_prov == key,

            "hasKey": bool(_ttsprov.get("api_key", key)),
            "fallbackReason": _ttsprov.active_state(key)[1],
        }





    def _gen_model_effective(kind, allowed):
        m = _provider.get_gen_model(kind)
        if m and m in (allowed or []):
            return m
        if m:
            _provider.set_gen_model(kind, "")
        return ""

    _llm_cat = _llm.catalog()
    _llm_all = _llm.all_models()
    _gen_model_now = {
        "text": _gen_model_effective("text", _llm_all),
        "image": _gen_model_effective("image", _img_models),
        "video": _gen_model_effective("video", _vm_out),
    }

    return jsonify({
        "model": _vm_out[0],
        "videoProvider": {
            "winner": _vp_st["winner"],
            "label": _vp_st["label"],
            "conflict": _vp_st["conflict"],
            "note": _vp_st["note"],
            "providers": _vp_st["providers"],
        },
        "free": True,
        "hasKey": bool(_cfg_key()),

        "derive": _derive_caps(),
        "sizes": ["720P", "1080P", "1K", "2K"],
        "modelLimits": _video_limits,
        "models": list(_video_limits.keys()),
        "lvSecBounds": _lv_sec_bounds,
        "bootId": _BOOT_ID,

        "provider": {
            "baseUrl": _cfg_base(),
            "hasKey": bool(_cfg_key()),
            "videoModels": _vm_out,


            "videoCatalog": _v_catalog,
            "imageModels": _img_models,

            "imageCatalog": _img_cat,






            "llmProvider": _llm_winner,

            "choice": {k: _provider.get_choice(k) for k in ("video", "image", "tts", "llm")},


            "genModel": _gen_model_now,
            "llmModels": _llm_all,

            "llmCatalog": _llm_cat,
            "assistantLlmModels": _llm_all,
            "storyboardLlmModels": _llm_all,
            "assistantReady": bool(_llm.any_configured()),
            "assistantVision": bool(_llm.caps(None, "vision", model=_agent_llm_model())),
            "assistantModel": _llm.default_model(),

            "imageProvider": _img_prov,
            "imageProviderLabel": _img_label,
            "imagePatchMask": _imgen.supports_patch_mask(_img_prov),

            "imageProviderSelected": _img_st["selected"],
            "imageProviderConflict": _img_st["conflict"],
            "imageProviderFallback": _img_st["fallback"],
            "imageProviderNote": _img_st["note"],

            "imageProviderChoices": [
                {"key": k, "label": _imgen.IMAGE_PROVIDER_LABELS[k],
                 "host": k != "agnes", "ready": bool(_img_st["ready"].get(k)),
                 "selected": _img_st["selected"] == k, "active": _img_prov == k}
                for k in _imgen.IMAGE_PROVIDER_ORDER
            ],
            "imageModelLimits": _img_limits,


            "imageModelPatchMask": {m: _imgen.supports_patch_mask(_img_provider_of_model(m))
                                    for m in (_img_models or [])},



            "imageSizeOptions": {m: _imgen.size_options_for(m, _img_provider_of_model(m))
                                 for m in (_img_models or [])},



            "ark": dict(_img_prov_block("ark"),
                        hasKey=bool(_arkprov.get("api_key")),
                        fallbackReason=_arkprov.active_state()[1]),
            "ms": dict(_img_prov_block("ms"),
                       hasKey=bool(_msprov.get("api_key")),
                       fallbackReason=_msprov.active_state()[1],


                       loras=_msprov.get("loras")),


            "wan": dict(_img_prov_block("wan"),
                        hasKey=bool(_wanprov.get("api_key")),
                        fallbackReason=_wanprov.image_active_state()[1]),

            "comfyui": dict(_img_prov_block("comfyui"),
                            hasKey=bool(_xgprov.api_key()),
                            fallbackReason="" if _xgprov.base_url() else "尚未填写 ComfyUI 服务地址"),



            "ttsProvider": _tts_prov,
            "ttsProviderLabel": _ttsmodels.TTS_PROVIDER_LABELS.get(_tts_prov, ""),
            "ttsProviderSelected": _tts_st["selected"],
            "ttsProviderConflict": _tts_st["conflict"],
            "ttsProviderFallback": _tts_st["fallback"],
            "ttsProviderNote": _tts_st["note"],
            "ttsProviderChoices": [
                {"key": k, "label": _ttsmodels.TTS_PROVIDER_LABELS[k],
                 "host": k in _ttsmodels.TTS_PROVIDER_HOSTS,
                 "ready": bool(_tts_st["ready"].get(k)),
                 "selected": _tts_st["selected"] == k, "active": _tts_prov == k}
                for k in _ttsmodels.TTS_PROVIDER_ORDER
            ],

            "ttsModels": _tts_models,

            "ttsCatalog": _tts_cat,







            "ttsModelCaps": _tts_caps,

            "ttsModelLabels": _tts_labels,

            "ttsTagGroups": _ttsmodels.all_tag_groups(),
            "mimo": _tts_prov_block("mimo"),

            "comfyuiTts": dict(_tts_prov_block("comfyui"),
                               hasKey=bool(_xgprov.api_key()),
                               fallbackReason="" if _xgprov.base_url() else "尚未填写 ComfyUI 服务地址"),
        },
    })


@app.route("/api/debug/llm_route")
def api_debug_llm_route():
    
    from flask import request
    use_case = request.args.get("use_case", "assistant")
    try:
        be = _llm.route()
        ok, reason = _llm.configured()
        res = _llm._resolve_now()
        return jsonify({
            "use_case": use_case,
            "backend": be,
            "configured": ok,
            "reason": reason,
            "models": _llm.models_for(),
            "default_model": _llm.default_model(),
            "resolve": res,
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 400










_VIDEO_SUBMIT_DEDUP = {}
_VIDEO_DEDUP_LOCK = _threading.Lock()
_VIDEO_DEDUP_WINDOW = 8.0


def _video_fingerprint(data):
    
    import hashlib as _hl

    def _brief(v):

        s = "" if v is None else str(v)
        return s if len(s) <= 160 else "%d:%s" % (len(s), s[:64])

    d = data or {}
    parts = [
        _brief(d.get("model")), _brief(d.get("mode")), _brief(d.get("prompt")),
        _brief(d.get("seconds")), _brief(d.get("size")), _brief(d.get("aspect_ratio")),
        _brief(d.get("seed")), _brief(d.get("sessionId")),
        _brief(d.get("images")), _brief(d.get("audios")), _brief(d.get("videos")),
        _brief(d.get("first_frame")), _brief(d.get("last_frame")),



        _brief(d.get("prompt_enhance")), _brief(d.get("sound")), _brief(d.get("dynamic_range")),
    ]
    return _hl.md5("|".join(parts).encode("utf-8")).hexdigest()


def _video_dedup_hit(data):
    
    fp = _video_fingerprint(data)
    with _VIDEO_DEDUP_LOCK:
        hit = _VIDEO_SUBMIT_DEDUP.get(fp)
        if hit and (time.time() - hit[1]) < _VIDEO_DEDUP_WINDOW:
            print(f"[generate] 命中重复提交指纹，复用已有任务（不重新提交、不计费）rid={hit[0].get('rid')}")
            return dict(hit[0]), 200
    return None


def _video_dedup_remember(data, resp):
    
    fp = _video_fingerprint(data)
    with _VIDEO_DEDUP_LOCK:
        _VIDEO_SUBMIT_DEDUP[fp] = (dict(resp), time.time())
        now = time.time()
        for k in [k for k, v in _VIDEO_SUBMIT_DEDUP.items()
                  if now - v[1] > _VIDEO_DEDUP_WINDOW * 4]:
            _VIDEO_SUBMIT_DEDUP.pop(k, None)


def _submit_video(data):
    
    model = str(data.get("model") or "").strip()
    if not model:

        model = (_video_provider_models()[0] or ["agnes-video-2.5-flash"])[0]



    _dest = _video_provider_of(model)
    _pin = str(data.get("provider") or "").strip().lower()
    if _pin and _pin != _dest:
        for _e in _video_provider_catalog():
            if _e.get("key") == _pin and model in (_e.get("models") or []):
                _dest = _pin
                break
    _dest = _dest or "agnes"
    _submit_fn = {"comfyui": _submit_video_to_comfyui, "ark": _submit_video_to_ark,
                  "wan": _submit_video_to_wan, "sand": _submit_video_to_sand,
                  "agnes": _submit_video_to_agnes}[_dest]


    _key_of = {"comfyui": lambda: _xgprov.base_url(),
               "ark": lambda: _arkprov.get("api_key"),
               "wan": lambda: _wanprov.api_key(),
               "sand": lambda: _sandprov.api_key(),
               "agnes": _cfg_key}
    if not (_key_of.get(_dest) or _key_of["agnes"])():
        _hint = ("请点击左侧「服务商设置」填入 ComfyUI 服务地址。" if _dest == "comfyui"
                 else "请点击左侧「服务商设置」填入密钥。")
        return {"error": "尚未配置" + ("服务地址" if _dest == "comfyui" else "访问密钥") + "。" + _hint}, 500
    _out = _submit_fn(data)

    if isinstance(_out, tuple) and len(_out) == 2 and _out[1] == 200:
        try:
            _video_dedup_remember({**data, "model": model}, _out[0])
        except Exception:
            pass
    return _out




_VIDEO_SWITCH_KEYS = (
    ("prompt_enhance", ("prompt_extend", "enhance_prompt")),
    ("sound", ("audio", "generate_audio")),
    ("dynamic_range", ("dynamic_range",)),
)


def _video_switch_record(params=None):
    
    out = {}
    src = params if isinstance(params, dict) else {}
    for canon, srcs in _VIDEO_SWITCH_KEYS:
        for k in srcs:
            v = src.get(k)
            if v is not None:
                out[canon] = v
                break
    return out


def _submit_video_to_ark(data):
    

    model = str(data.get("model") or "").strip() or (_arkprov.video_models()[0])
    payload, err = _arkprov.to_ark_video_payload({**data, "model": model}, b64_fn=_to_b64_if_local)
    if err:
        return {"error": err}, 400

    base = (_arkprov.get("base_url") or "").rstrip("/")
    key = _arkprov.get("api_key") or ""
    try:
        resp = requests.post(
            f"{base}/contents/generations/tasks",
            json=payload,
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            timeout=(60, 3600),
        )
    except requests.RequestException as e:
        return {"error": f"请求方舟 API 失败：{e}"}, 502
    if resp.status_code != 200:
        try:
            _e = resp.json().get("error")
            _code = (_e.get("code") if isinstance(_e, dict) else "") or ""
            msg = (_e.get("message") if isinstance(_e, dict) else _e) or resp.text[:160]
        except Exception:
            _code, msg = "", resp.text[:160]
        if _code == "ModelNotOpen":
            msg = f"模型 {model} 未在你的方舟账号开通。请到火山方舟控制台「开通管理」页开通该模型后重试（开通免费，生成按量计费）。"
        return {"error": f"方舟拒绝请求（{resp.status_code}）：{msg}"}, resp.status_code
    try:
        body = resp.json()
    except Exception:
        return {"error": f"无法解析方舟响应：{resp.text[:160]}"}, 502
    video_id = body.get("id") or body.get("task_id")
    if not video_id:
        return {"error": f"方舟响应缺少任务 ID：{str(body)[:160]}"}, 502


    rid = uuid.uuid4().hex[:12]
    record = {
        "id": rid,
        "video_id": video_id,
        "upstream": "ark",
        "sessionId": data.get("sessionId"),
        "origin_view": data.get("origin_view"),
        "model": model,
        "mode": data.get("mode", "text"),
        "prompt": str(data.get("prompt") or ""),
        "params": dict({
            "seconds": payload.get("duration"),
            "aspect_ratio": payload.get("ratio"),
            "size": payload.get("resolution"),
            "seed": payload.get("seed"),
        }, **_video_ref_media(data), **_video_switch_record(payload)),
        "assets": data.get("assets") or [],
        "created_at": time.time(),
        "video_url": None,
        "status": "processing",
    }
    rows = _load_history()
    rows.insert(0, record)
    _save_history(rows)
    return {"video_id": video_id, "rid": rid, "raw": body, "upstream": "ark"}, 200


def _submit_video_to_wan(data):
    

    ep = _wanprov.endpoint()
    if not ep:
        return {"error": "阿里云百炼未填写业务空间 ID（WorkspaceId），无法拼出 Endpoint。"}, 400
    model = str(data.get("model") or "").strip() or _wanprov.video_models()[0]
    payload, err = _wanprov.to_wan_video_payload(
        {**data, "model": model},
        b64_fn=_to_b64_if_local,
        oss_fn=lambda u, kind: _wanprov.upload_material(
            u, kind, _wanprov.resolve_video_model(model, data.get("mode"))),
    )
    if err:
        return {"error": err}, 400

    headers = {"Authorization": "Bearer " + _wanprov.api_key(),
               "Content-Type": "application/json",
               "X-DashScope-Async": "enable"}
    if _wanprov.needs_oss_resource_resolve(payload):
        headers["X-DashScope-OssResourceResolve"] = "enable"
    try:
        resp = requests.post(_wanprov.create_url(), json=payload, headers=headers,
                             timeout=(60, 3600))
    except requests.RequestException as e:
        return {"error": f"请求百炼 API 失败：{e}"}, 502
    if resp.status_code != 200:
        try:
            _b = resp.json()
            msg = _b.get("message") or _b.get("code") or resp.text[:160]
        except Exception:
            msg = resp.text[:160]
        return {"error": f"百炼拒绝请求（{resp.status_code}）：{msg}"}, resp.status_code
    try:
        body = resp.json()
    except Exception:
        return {"error": f"无法解析百炼响应：{resp.text[:160]}"}, 502
    video_id = (body.get("output") or {}).get("task_id") if isinstance(body.get("output"), dict) else None
    video_id = video_id or body.get("task_id")
    if not video_id:
        return {"error": f"百炼响应缺少 task_id：{str(body)[:160]}"}, 502

    rid = uuid.uuid4().hex[:12]
    record = {
        "id": rid,
        "video_id": video_id,
        "upstream": "wan",
        "sessionId": data.get("sessionId"),
        "origin_view": data.get("origin_view"),
        "model": model,
        "mode": data.get("mode", "text"),
        "prompt": str(data.get("prompt") or ""),
        "params": dict({
            "seconds": (payload.get("parameters") or {}).get("duration"),
            "aspect_ratio": (payload.get("parameters") or {}).get("ratio"),
            "size": (payload.get("parameters") or {}).get("resolution"),
            "seed": (payload.get("parameters") or {}).get("seed"),
        }, **_video_ref_media(data),

            **_video_switch_record(payload.get("parameters"))),
        "assets": data.get("assets") or [],
        "created_at": time.time(),
        "video_url": None,
        "status": "processing",
    }
    rows = _load_history()
    rows.insert(0, record)
    _save_history(rows)
    return {"video_id": video_id, "rid": rid, "raw": body, "upstream": "wan"}, 200


def _submit_video_to_sand(data):
    

    model = str(data.get("model") or "").strip() or (_sandprov.video_models()[0])
    payload, err = _sandprov.to_sand_video_payload(
        {**data, "model": model}, b64_fn=_to_b64_if_local, asset_fn=_sandprov.upload_asset)
    if err:
        return {"error": err}, 400

    try:
        resp = requests.post(
            _sandprov.create_url(),
            json=payload,
            headers={"Authorization": f"Bearer {_sandprov.api_key()}",
                     "Content-Type": "application/json"},
            timeout=(60, 3600),
        )
    except requests.RequestException as e:
        return {"error": f"请求 Sand AI API 失败：{e}"}, 502
    if resp.status_code != 200:
        try:
            _e = resp.json().get("error")
            _code = (_e.get("code") if isinstance(_e, dict) else "") or ""
            msg = (_e.get("message") if isinstance(_e, dict) else _e) or resp.text[:160]
        except Exception:
            _code, msg = "", resp.text[:160]
        if _code == "InsufficientBalance":
            msg = "账户余额不足，请先到 Sand AI 平台充值后重试（实时 API 0.5 元/秒）。"
        elif _code == "RateLimitExceeded":
            msg = "请求过于频繁（每组织默认 20 次/分，同时在线任务最多 5 个），请稍后重试。"
        elif _code in ("AuthenticationError", "AccessDenied"):
            msg = "API Key 无效或已被拒绝（请检查密钥是否启用、与所属组织是否一致）。"
        return {"error": f"Sand AI 拒绝请求（{resp.status_code}）：{msg}"}, resp.status_code
    try:
        body = resp.json()
    except Exception:
        return {"error": f"无法解析 Sand AI 响应：{resp.text[:160]}"}, 502
    video_id = body.get("id") or body.get("task_id")
    if not video_id:
        return {"error": f"Sand AI 响应缺少任务 ID：{str(body)[:160]}"}, 502

    rid = uuid.uuid4().hex[:12]
    record = {
        "id": rid,
        "video_id": str(video_id),
        "upstream": "sand",
        "sessionId": data.get("sessionId"),
        "origin_view": data.get("origin_view"),
        "model": model,
        "mode": data.get("mode", "text"),
        "prompt": str(data.get("prompt") or ""),
        "params": dict({
            "seconds": payload.get("duration"),
            "aspect_ratio": payload.get("ratio"),
            "size": payload.get("resolution"),
            "seed": payload.get("seed"),
        }, **_video_ref_media(data), **_video_switch_record(payload)),
        "assets": data.get("assets") or [],
        "created_at": time.time(),
        "video_url": None,
        "status": "processing",
    }
    rows = _load_history()
    rows.insert(0, record)
    _save_history(rows)
    return {"video_id": str(video_id), "rid": rid, "raw": body, "upstream": "sand"}, 200



def _xg_upload_materials(data):
    
    import base64
    import tempfile
    import requests as _rq
    out = {"images": [], "audios": [], "videos": [], "first_frame": None, "last_frame": None}

    def _save_one(src, kind, hint=""):
        if not src:
            return None
        s = str(src).strip()
        path = None
        ext = {"image": ".png", "audio": ".wav", "video": ".mp4"}.get(kind, ".bin")
        if s.startswith("data:"):
            try:
                _, b64 = s.split(",", 1)
                blob = base64.b64decode(b64)
                fd, path = tempfile.mkstemp(suffix=ext)
                with os.fdopen(fd, "wb") as f:
                    f.write(blob)
            except Exception as e:
                raise RuntimeError(f"解析 {hint or kind} base64 失败：{e}")
        elif s.startswith("/api/tts/file/"):

            rel = unquote(s[len("/api/tts/file/"):].split("?")[0]).replace("\\", "/").lstrip("/")
            if not _ttsclient.is_public_rel(rel):
                raise RuntimeError(f"音频地址不在站内白名单目录内：{s}")
            p = _ttsclient.abs_path(rel)
            if not p or not os.path.isfile(p) or not os.path.realpath(p).startswith(
                    os.path.realpath(_ttsclient._STORAGE)):
                raise RuntimeError(f"音频文件不存在：{s}")
            path = p
        elif s.startswith(("http://", "https://")):

            p = _pm.asset_local_path(s, ASSETS_DIR, _public_base())
            if p and os.path.isfile(p):
                path = p
            else:
                try:
                    r = _rq.get(s, timeout=(10, 600))
                    r.raise_for_status()
                except Exception as e:
                    raise RuntimeError(f"下载 {hint or kind} 失败：{e}")
                fd, path = tempfile.mkstemp(suffix=ext)
                with os.fdopen(fd, "wb") as f:
                    f.write(r.content)
        else:

            p = _pm.asset_local_path(s, ASSETS_DIR, _public_base())
            if p and os.path.isfile(p):
                path = p
            else:
                cand = [s, os.path.join(_ROOT, s.lstrip("/\\"))]
                path = next((x for x in cand if os.path.isfile(x)), None)
        if not path or not os.path.isfile(path):
            raise RuntimeError(f"素材不是本地可读文件：{s[:120]}（站内资产目录：{ASSETS_DIR}）")
        return _xgprov.upload_image(path)

    for u in (data.get("images") or []):
        if u:
            out["images"].append(_save_one(u, "image", "参考图"))
    for a in (data.get("audios") or []):
        if a:
            out["audios"].append(_save_one(a, "audio", "参考音"))
    for v in (data.get("videos") or []):
        if v:
            out["videos"].append(_save_one(v, "video", "参考视频"))
    out["first_frame"] = _save_one(data.get("first_frame"), "image", "首帧")
    out["last_frame"] = _save_one(data.get("last_frame"), "image", "尾帧")
    return out


def _submit_video_to_comfyui(data):
    
    model = str(data.get("model") or "").strip() or _xgprov.MODEL_ID
    base = _xgprov.base_url()


    if data.get("dryrun"):
        try:
            tline = _xgprov.build_timeline_data({**data, "model": model}, file_names=None)
            wf = _xgprov.build_workflow(
                {**data, "model": model}, tline,
                accel=data.get("accel"), quality=_h3_quality_from(data),
                sampler=_h3_sampler_from(data), refine=data.get("refine"),
                face=data.get("face"), vsr=data.get("vsr"), selflift=data.get("selflift"))
            return {"dryrun": True, "ok": True, "workflow": wf,
                    "nodes": len(wf), "upstream": "comfyui"}, 200
        except Exception as e:
            return {"error": f"dry-run 构造失败：{e}"}, 400

    if not base:
        return {"error": "尚未配置 ComfyUI 服务地址。"}, 500


    try:
        file_names = _xg_upload_materials(data)
    except Exception as e:
        return {"error": f"上传参考素材到 ComfyUI 失败：{e}"}, 400

    try:
        tline = _xgprov.build_timeline_data({**data, "model": model}, file_names=file_names)
        wf = _xgprov.build_workflow(
            {**data, "model": model}, tline,
            accel=data.get("accel"), quality=_h3_quality_from(data),
            sampler=_h3_sampler_from(data), refine=data.get("refine"),
            face=data.get("face"), vsr=data.get("vsr"), selflift=data.get("selflift"))
    except Exception as e:
        return {"error": f"构造 ComfyUI 工作流失败：{e}"}, 400


    try:
        prompt_id = _xgprov.submit(wf)
    except Exception as e:
        return {"error": str(e)}, 502

    rid = uuid.uuid4().hex[:12]
    _smp = _h3_sampler_from(data)
    record = {
        "id": rid,
        "video_id": prompt_id,
        "upstream": "comfyui",
        "sessionId": data.get("sessionId"),
        "origin_view": data.get("origin_view"),
        "model": model,
        "mode": data.get("mode", "text"),
        "prompt": str(data.get("prompt") or ""),
        "params": dict({
            "seconds": data.get("seconds"),
            "aspect_ratio": data.get("aspect_ratio"),
            "size": data.get("size"),
            "seed": _smp.get("seed") if _smp.get("seed") is not None else data.get("seed"),
            "accel": data.get("accel"),
            "quality_tier": data.get("quality_tier"),
            "vsr": data.get("vsr"),
            "refine": data.get("refine"),
            "face": data.get("face"),
            "selflift": data.get("selflift"),
            "sampler": _smp,
        }, **_video_ref_media(data)),
        "assets": data.get("assets") or [],
        "created_at": time.time(),
        "video_url": None,
        "status": "processing",
    }
    rows = _load_history()
    rows.insert(0, record)
    _save_history(rows)
    return {"video_id": prompt_id, "rid": rid, "raw": {"prompt_id": prompt_id},
            "upstream": "comfyui"}, 200


def _comfyui_video_status(prompt_id, model_name=""):
    
    st = _xgprov.poll_status(prompt_id)
    if st.get("status") == "error":
        return jsonify({"status": "failed", "video_url": None,
                        "error": st.get("error") or "ComfyUI 执行失败",
                        "message": st.get("error") or "ComfyUI 执行失败"}), 200
    if st.get("status") == "succeeded":
        items = _xgprov.parse_outputs(prompt_id, st.get("outputs"))
        if not items:
            return jsonify({"status": "failed", "video_url": None,
                            "error": "ComfyUI 任务完成但未找到成片文件。"}), 200
        main = items[0]
        url = _xgprov.view_url(main)
        url = _finalize_video_result(prompt_id, url, model_name or _xgprov.MODEL_ID,
                                     prefix="comfyui")
        return jsonify({"status": "completed", "video_url": url, "cost": None}), 200


    return jsonify({"status": "processing", "video_url": None,
                    "phase": st.get("phase") or "running"}), 200


def _h3_quality_from(data):
    
    q = data.get("quality") or {}
    out = {}
    if q.get("refine_steps") is not None:
        out["refine_steps"] = q["refine_steps"]
    if q.get("face_steps") is not None:
        out["face_steps"] = q["face_steps"]
    if q.get("refine_denoise") is not None:
        out["refine_denoise"] = q["refine_denoise"]
    if q.get("face_denoise") is not None:
        out["face_denoise"] = q["face_denoise"]
    if q.get("face_enabled") is not None:
        out["face_enabled"] = q["face_enabled"]
    return out


def _h3_sampler_from(data):
    
    s = data.get("sampler") or {}
    out = {}
    for k in ("steps", "shift_video", "shift_audio", "cfg", "seed", "sampler", "scheduler"):
        if s.get(k) is not None:
            out[k] = s[k]
    if out.get("seed") is None:
        _top = data.get("seed")
        if _top is not None and str(_top).strip() != "":
            out["seed"] = _top
        else:
            import random as _rnd
            out["seed"] = _rnd.randint(1, 2 ** 31 - 1)
    return out


def _comfyui_cfg_payload():
    return {
        "enabled": True,
        "video_enabled": _xgprov.video_enabled(),
        "image_enabled": _xgprov.image_enabled(),
        "base_url": _xgprov.base_url(),
        "hasKey": bool(_xgprov.api_key()),
        "models": _xgprov.video_models(),
        "limits": {m: _xgprov.limits(m) for m in _xgprov.video_models()},
        "video_provider": _video_provider_state(),
        "image_provider": _img_provider_state(),
        "note": "自建 ComfyUI（任何跑 ComfyUI 的机器皆可）：填 HTTP 地址如 http://127.0.0.1:8188；"
                "两个勾选框各自独立、各自与本类其它家互斥：视频=H3 导演台、生图=Qwen 一体节点",
    }


@app.route("/api/comfyui/provider", methods=["GET", "POST"])
def comfyui_provider_cfg():
    
    if request.method == "POST":
        patch = request.get_json(silent=True) or {}
        try:
            _xgprov.save(patch)
        except Exception as e:
            return jsonify(error=f"保存失败：{e}"), 500

        if patch.get("video_enabled"):
            try:
                _video_apply_exclusive("comfyui")
            except Exception as e:
                return jsonify(error=f"设为视频服务商失败：{e}"), 500
        if patch.get("image_enabled"):
            try:
                _img_apply_exclusive("comfyui")
            except Exception as e:
                return jsonify(error=f"设为生图服务商失败：{e}"), 500
        return jsonify(ok=True, **_comfyui_cfg_payload())
    return jsonify(**_comfyui_cfg_payload())


@app.route("/api/comfyui/provider/test", methods=["POST"])
def comfyui_provider_test():
    
    body = request.get_json(silent=True) or {}
    url = str(body.get("base_url") or _xgprov.base_url()).strip()
    if not url:
        return jsonify(ok=False, error="请先填写 ComfyUI 服务地址"), 400
    ok, msg, extra = _xgprov.test_connection(url)
    return jsonify(ok=ok, error="" if ok else msg, **extra), 200


@app.route("/api/video/cancel", methods=["POST"])
def video_cancel():
    
    data = request.get_json(silent=True) or {}
    tid = str(data.get("task_id") or "").strip()
    if not tid:
        return jsonify(ok=False, error="缺少 task_id"), 400
    rec = _find_history_by_video_id(tid) or {}
    up = rec.get("upstream") or ""
    model = str(rec.get("model") or "")
    if _xgprov.is_video_model(model) or up == "comfyui":
        ok, err = _xgprov.cancel(tid)
    else:
        return jsonify(ok=False, error="该视频上游没有远端取消接口"), 400
    if not ok:
        return jsonify(ok=False, error=err), 502
    return jsonify(ok=True)


def _submit_video_to_agnes(data):
    


    mode = data.get("mode", "text")


    allowed_models = _provider.get("video_models") or ["agnes-video-2.5-flash", "agnes-video-2.5"]
    model = data.get("model", allowed_models[0])
    if model not in allowed_models:
        model = allowed_models[0]

    payload = {
        "model": model,
        "prompt": data.get("prompt", ""),
        "seconds": str(data.get("seconds", "5")),
        "mode": mode,
    }



    if model == "agnes-video-2.5-flash":
        size = "720P"
    else:
        allowed = ["720P", "1080P", "1K", "2K"]
        size = (data.get("size") or "720P").upper()
        if size not in allowed:
            size = "720P"
    payload["size"] = size





    AR_RATIOS = {"16:9", "9:16", "1:1", "4:3", "3:4", "21:9"}
    ar = (data.get("aspect_ratio") or "").strip()
    if mode != "keyframe" and ar in AR_RATIOS:
        payload["aspect_ratio"] = ar
    if data.get("seed") is not None and data.get("seed") != "":
        try:
            payload["seed"] = int(data["seed"])
        except (TypeError, ValueError):
            pass

    if mode == "keyframe":
        if data.get("first_frame"):
            payload["first_frame"] = _to_b64_if_local(data["first_frame"])
        if data.get("last_frame"):
            payload["last_frame"] = _to_b64_if_local(data["last_frame"])
        if not payload.get("first_frame") and not payload.get("last_frame"):
            return {"error": "首尾帧模式至少需要提供首帧或尾帧图片 URL。"}, 400
    elif mode == "reference":
        images = [u for u in (data.get("images") or []) if u]
        audios = [u for u in (data.get("audios") or []) if u]
        videos = [u for u in (data.get("videos") or []) if u]
        if not images and not audios and not videos:
            return {"error": "全能参考模式至少需要提供一张参考图片、一个参考音频或一段参考视频 URL。"}, 400



        if model == "agnes-video-2.5-flash" and len(images) > 5:
            return {"error": f"当前模型（Agnes 2.5 Video Flash）参考图片最多 5 张，你传了 {len(images)} 张。"}, 400

        if model == "agnes-video-2.5-flash" and len(audios) > 3:
            return {"error": f"当前模型（Agnes 2.5 Video Flash）参考音频最多 3 段，你传了 {len(audios)} 段。请删减音频素材后重试。"}, 400

        if model == "agnes-video-2.5-flash" and videos:
            return {"error": "当前模型（Agnes 2.5 Video Flash）不支持参考视频，请切换到 Agnes 2.5 Video 标准版，或移除视频素材。"}, 400
        if images:
            payload["images"] = [_to_b64_if_local(u) for u in images]
        if audios:
            payload["audios"] = [_to_b64_if_local(u) for u in audios]
        if videos:

            payload["videos"] = [{"url": _to_b64_if_local(u)} for u in videos]



    if not payload.get("prompt"):
        return {"error": "请填写提示词（prompt）。Agnes 视频生成的「文生视频 / 全能参考 / 首尾帧」三种模式都需要提示词来描述画面。"}, 400


    try:
        _approx = len(json.dumps(payload).encode("utf-8"))
        imgs = len(images) if "images" in locals() else 0
        auds = len(audios) if "audios" in locals() else 0
        vids = len(videos) if "videos" in locals() else 0
        print(f"[generate] model={model} mode={mode} size={size} seconds={payload.get('seconds')} imgs={imgs} auds={auds} vids={vids} approxBody={_approx/1024:.1f}KB")
    except Exception:
        pass





    resp = None
    last_err = None
    for _att in range(1, 4):
        try:
            resp = requests.post(
                f"{_cfg_base()}/videos",
                headers={
                    "Authorization": f"Bearer {_cfg_key()}",
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=(60, 3600),
            )
            break
        except requests.exceptions.ReadTimeout as e:

            last_err = e
            print(f"[generate] 读超时（请求已送达服务端，不重试以免重复生成计费）：{e}")
            break
        except (requests.ConnectionError, requests.exceptions.ConnectTimeout) as e:

            last_err = e
            print(f"[generate] Agnes 连接失败/连接超时（第 {_att} 次）：{type(e).__name__}: {e}" + ("" if _att >= 3 else "，2s 后重试…"))
            if _att < 3:
                time.sleep(2)
        except requests.RequestException as e:

            last_err = e
            print(f"[generate] requests.post 异常（第 {_att} 次）：{type(e).__name__}: {e}" + ("" if _att >= 3 else "，2s 后重试…"))
            if _att < 3:
                time.sleep(2)
    if resp is None:
        print(f"[generate] 3 次重试后仍失败：{type(last_err).__name__}: {last_err}")
        return {"error": f"请求 Agnes API 失败：{last_err}"}, 502

    if resp.status_code != 200:
        try:
            detail = resp.json()
        except Exception:
            detail = resp.text

        if isinstance(detail, dict):
            msg = detail.get("detail") or (detail.get("error") or {}).get("message") or detail
        else:
            msg = detail
        return {"error": f"Agnes 拒绝请求（{resp.status_code}）：{msg}"}, resp.status_code

    body = resp.json()
    video_id = body.get("video_id") or body.get("id") or body.get("task_id")


    rid = uuid.uuid4().hex[:12]
    record = {
        "id": rid,
        "video_id": video_id,
        "upstream": "agnes",
        "sessionId": data.get("sessionId"),


        "origin_view": data.get("origin_view"),
        "model": model,
        "mode": mode,
        "prompt": payload["prompt"],
        "params": dict({
            "seconds": payload.get("seconds"),
            "aspect_ratio": payload.get("aspect_ratio"),
            "size": payload.get("size"),
            "seed": payload.get("seed"),
        }, **_video_ref_media(data)),
        "assets": data.get("assets") or [],
        "created_at": time.time(),
        "video_url": None,
        "status": "processing",
    }
    rows = _load_history()
    rows.insert(0, record)
    _save_history(rows)

    return {"video_id": video_id, "rid": rid, "raw": body}, 200

def _clean_origin_view(data):
    
    v = (data or {}).get("origin_view")
    if v in _assets_store.ORIGIN_VIEWS:
        return v
    if v:
        print("[warn] 未知的 origin_view（%r），按未记录处理" % (v,), flush=True)
    return None


@app.route("/api/generate", methods=["POST"])
def api_generate():
    data = request.get_json(silent=True) or {}
    data["origin_view"] = _clean_origin_view(data)



    _hit = _video_dedup_hit(data)
    if _hit is not None:
        return jsonify(_hit[0]), _hit[1]
    body, code = _submit_video(data)
    return jsonify(body), code
def _src_wh(v):
    
    m = re.match(r"^\s*(\d{1,5})\s*[xX×]\s*(\d{1,5})\s*$", str(v or ""))
    if not m:
        return 0, 0
    w, h = int(m.group(1)), int(m.group(2))
    if 1 <= w <= 99999 and 1 <= h <= 99999:
        return w, h
    return 0, 0


def _image_pixel_size(url):
    
    if not url or not isinstance(url, str):
        return None, None
    try:
        from PIL import Image as _PIL
        import io as _io
        import base64 as _b64
        if url.startswith("data:"):
            _m = re.match(r"^data:[^;]+;base64,(.+)$", url, re.S)
            if not _m:
                return None, None
            with _PIL.open(_io.BytesIO(_b64.b64decode(_m.group(1)))) as im:
                return im.size
        full = _pm.asset_local_path(url, ASSETS_DIR, _public_base())
        if not full:
            return None, None
        with _PIL.open(full) as im:
            return im.size
    except Exception:
        return None, None













_IMG_SUBMIT_DEDUP = {}
_IMG_DEDUP_LOCK = _threading.Lock()
_IMG_DEDUP_WINDOW = 8.0
def _img_fingerprint(model, prompt, images, size, ratio, seed, session_id, upstream, lora=None,
                     prompt_enhance=None, image_format=None, background=None):
    import hashlib as _hl





    parts = [str(model), str(prompt), str(tuple(images or [])), str(size),
             str(ratio), str(seed), str(session_id), str(upstream), str(lora),
             str(prompt_enhance), str(image_format), str(background)]
    return _hl.md5("|".join(parts).encode("utf-8")).hexdigest()


def _submit_image_task(data):
    




    _req_model = str(data.get("model") or "").strip()
    _prov = (_img_provider_of_model(_req_model, data.get("provider")) if _req_model
             else _img_provider_now())
    use_ark = (_prov == "ark")
    use_ms = (_prov == "ms")
    use_wan = (_prov == "wan")
    use_comfyui = (_prov == "comfyui")



    _key_of = {"ark": lambda: _arkprov.get("api_key"),
               "ms": lambda: _msprov.get("api_key"),
               "wan": lambda: _wanprov.get("api_key"),
               "agnes": lambda: _cfg_key(),
               "comfyui": lambda: _xgprov.base_url()}
    if not (_key_of.get(_prov) or _key_of["agnes"])():
        if use_comfyui:
            return {"error": "尚未配置 ComfyUI 服务地址。请到「服务商设置 → ComfyUI」填写 Base URL。"}, 500
        return {"error": "尚未配置访问密钥。请点击左侧「服务商设置」填入密钥（或 .env 配置 AGNES_API_KEY 后重启）。"}, 500


    if use_wan and not _wanprov.endpoint():
        return {"error": "尚未填写业务空间 ID（WorkspaceId），百炼 Endpoint 无法拼出。"
                         "请到「服务商设置 → 阿里云百炼」补齐（或填接口地址整体覆盖）。"}, 400





    _src = _IMG_PROV_SRC.get(_prov) or _IMG_PROV_SRC["agnes"]
    allowed_models = _src["models"]()
    _caps_of = _src["caps"]

    _ref_imgs = [u for u in (data.get("images") or []) if u]
    model = str(data.get("model") or "").strip()
    if model not in allowed_models:
        model = ""
    if not model:




        if _caps_of:
            _want = "can_edit" if _ref_imgs else "can_t2i"
            _cands = [m for m in allowed_models if _caps_of(m).get(_want)]
            if not _cands:
                _what = "带参考图的编辑" if _ref_imgs else "文生图"
                return {"error": f"当前生图服务商下没有可用于「{_what}」的模型，"
                                 f"请在「服务商设置」里补充合适的模型（或关掉该服务商回落 Agnes）。"}, 400
            model = _cands[0]
        else:
            model = allowed_models[0]


    size = (data.get("size") or "1K").upper()
    if use_ark:

        size = _arkprov.resolve_tier(size, _arkprov.model_limits(model))
    elif use_wan:


        size = _imgen.resolve_tier(size, _wanprov.image_model_limits(model))
    elif use_comfyui:

        size = _imgen.resolve_tier(size, _xgprov.image_limits(model))
    elif size not in _imgen.AGNES_TIERS:
        size = "1K"
    ratio = (data.get("ratio") or data.get("aspect_ratio") or "").strip()


    if use_comfyui and ratio and ratio not in _xgprov.IMG_RATIOS:
        ratio = "16:9"
    images = _ref_imgs




    if use_wan and images:
        _ref_cap = (_wanprov.image_model_limits(model) or {}).get("max_ref_images")
        if _ref_cap and len(images) > _ref_cap:
            return {"error": f"当前模型「{model}」最多支持 {_ref_cap} 张参考图，本次传了 "
                             f"{len(images)} 张。请减少参考图，或改用支持更多张的 "
                             f"qwen-image-2.1 系列模型。"}, 400
    if use_comfyui and images:


        _c_ref_cap = (_xgprov.image_limits(model) or {}).get("max_ref_images")
        if _c_ref_cap and len(images) > _c_ref_cap:
            return {"error": f"Qwen 图片一体节点最多支持 {_c_ref_cap} 张参考图，"
                             f"本次传了 {len(images)} 张。请减少参考图后重试。"}, 400







    src_size = ""
    if images and not (data.get("size") or "").strip():
        _w = _h = 0


        _cw, _ch = _src_wh(data.get("src_size"))
        if _cw and _ch:
            _w, _h = _cw, _ch
        else:
            _w, _h = _image_pixel_size(images[0])
        if _w and _h:
            src_size = "%dx%d" % (_w, _h)



            if not ratio:
                ratio = "%d:%d" % (_w, _h)


    prompt = (data.get("prompt") or "").strip()
    if not prompt and not images:
        return {"error": "请填写提示词，或在图生图模式下上传至少一张参考图片。"}, 400










    if images:
        try:
            from PIL import Image as _PIL
            import io as _io
            import base64 as _b64
            import re as _re
            MIN_EDGE = 256
            for idx, u in enumerate(images):
                b = None
                if u.startswith("data:"):
                    m = _re.match(r"^data:[^;]+;base64,(.+)$", u, _re.S)
                    if m: b = _b64.b64decode(m.group(1))
                else:
                    continue
                if not b: continue
                im = _PIL.open(_io.BytesIO(b))
                w, h = im.size
                if w < MIN_EDGE or h < MIN_EDGE:
                    return {"error": f"参考图 {idx+1} 尺寸过小（{w}×{h}，至少需要 {MIN_EDGE}×{MIN_EDGE}）。请换一张更大的图，或在图片编辑器里放大后再上传。"}, 400
        except Exception:
            pass


    payload = {"model": model, "prompt": prompt}
    if use_comfyui and data.get("_patch_mask"):



        payload["prompt"] = str(data.get("_user_prompt") or prompt).strip()
        payload["_patch_mask"] = True
    if src_size:
        payload["src_size"] = src_size





    if src_size and not (use_ark or use_ms or use_wan or use_comfyui):
        payload["size"] = _imgen.solve_size(size, ratio, "tier_string", None,
                                            src_px=_imgen.parse_src_size(src_size),
                                            allowed_tiers=_imgen.AGNES_TIERS)
    else:
        payload["size"] = size
    if ratio:


        _r = ratio if (use_ark or use_ms or use_wan or use_comfyui) else _agnes_ratio(ratio)
        if _r:
            payload["ratio"] = _r
    if data.get("seed") not in (None, ""):
        try:
            payload["seed"] = int(data["seed"])
        except (TypeError, ValueError):
            pass






    if use_ms and data.get("lora") is not None:
        payload["lora"] = bool(data.get("lora"))





    try:
        _pe_decl = ((_caps_of(model) if _caps_of else _imgen.caps_for(model, _prov)) or {}).get("prompt_enhance")
    except Exception:
        _pe_decl = None
    _pe_sent = _caps_switch.value(_pe_decl, data.get("prompt_enhance")) if _pe_decl else None
    if use_comfyui:

        payload["pe"] = "开" if (_pe_sent is True) else "关"
        if _pe_decl is not None:
            _pe_sent = bool(_pe_sent)
    elif _pe_sent is not None:


        payload["prompt_enhance"] = _pe_sent



    _img_sw = _caps_switch.resolve(
        ((_caps_of(model) if _caps_of else None) or _imgen.caps_for(model, _prov) or {}),
        {"image_format": data.get("image_format", data.get("output_format")),
         "background": data.get("background")})
    _fmt_sent = _img_sw.get("image_format")
    _bg_sent = _img_sw.get("background")



    if _bg_sent == "transparent" and use_ark:
        _bg_decl = (_imgen.caps_for(model, "ark") or {}).get("background")
        if isinstance(_bg_decl, dict) and _bg_decl.get("alpha_edit_only"):
            if not images:
                return {"error": "Seedream 5.0 的透明背景仅支持图生图（官方限制）：请上传 1 张带透明通道的 PNG 作参考图，或把「透明背景」改为「不透明」。"
                                 "（文生图透明背景请改用 Seedream 5.5）"}, 400
            if len(images) != 1:
                return {"error": "Seedream 5.0 的透明背景只支持 1 张参考图（官方限制，且该图须为带透明通道的 PNG）："
                                 "本次传了 %d 张，请减为 1 张或把「透明背景」改为「不透明」。" % len(images)}, 400
    if _fmt_sent is not None:

        payload["image_format"] = _fmt_sent
    if _bg_sent is not None:
        payload["background"] = _bg_sent


    extra = {"response_format": "url"}
    if images:




        extra["image"] = list(images)
    payload["extra_body"] = extra

    upstream = None
    if use_ark:


        _ref_cap = (_arkprov.model_limits(model) or {}).get("max_ref_images")
        if _ref_cap and isinstance(payload.get("image"), list) and len(payload["image"]) > _ref_cap:
            payload["image"] = payload["image"][:_ref_cap]
        payload = _arkprov.to_ark_payload(payload)
        upstream = "ark"
    elif use_ms:



        payload = _msprov.to_ms_payload(payload)
        upstream = "ms"
    elif use_wan:



        payload = _wanprov.to_wan_image_payload(payload)
        upstream = "wan"
    elif use_comfyui:


        upstream = "comfyui"




    _up_size = size if (data.get("size") or "").strip() else ""
    _user_params = {
        "model": model,


        "prompt": (data.get("_user_prompt") or prompt or "").strip(),
        "seed": data.get("seed"),
    }




    for _dk in ("cameraCtl", "colorGrade", "movieStyle", "movieMove"):
        if isinstance(data.get(_dk), dict):
            _user_params[_dk] = data[_dk]
    if _up_size:
        _user_params["size"] = _up_size
    elif data.get("src_size"):
        _user_params["resolution"] = str(data.get("src_size")).strip()
    if ratio:
        _user_params["ratio"] = str(ratio).strip()
    if images:






        _user_params["images"] = [images[0]] if data.get("_patch_mask") else list(images)





    _sent_loras = (payload or {}).get("loras") if isinstance(payload, dict) else None
    if _sent_loras:
        _user_params["loras"] = _sent_loras


    if _pe_sent is not None:
        _user_params["prompt_enhance"] = _pe_sent


    if _fmt_sent is not None:
        _user_params["image_format"] = _fmt_sent
    if _bg_sent is not None:
        _user_params["background"] = _bg_sent
    _user_params = {k: v for k, v in _user_params.items() if v not in (None, "", [])}



    _fp = _img_fingerprint(model, prompt, images, size, ratio,
                           data.get("seed"), data.get("sessionId"), upstream,

                           data.get("lora"),


                           _pe_sent, _fmt_sent, _bg_sent)
    with _IMG_DEDUP_LOCK:
        _now = time.time()
        _dup = _IMG_SUBMIT_DEDUP.get(_fp)
        if _dup and (_now - _dup[1]) < _IMG_DEDUP_WINDOW:
            return {"task_id": _dup[0], "status": "processing", "dedup": True,
                    "message": "已复用本次提交的生成任务"}, 200

        tid, _ = _create_task("image", model, payload, media_hint="image",
                              session_id=data.get("sessionId"), upstream=upstream,
                              ratio=ratio,
                              user_params=_user_params,
                              patch_mask=bool(data.get("_patch_mask")),
                              origin_view=data.get("origin_view"),


                              parent_run_id=data.get("_parent_run_id"))
        _IMG_SUBMIT_DEDUP[_fp] = (tid, _now)

        if len(_IMG_SUBMIT_DEDUP) > 256:
            _exp = _now - _IMG_DEDUP_WINDOW
            for _k in [k for k, v in _IMG_SUBMIT_DEDUP.items() if v[1] < _exp]:
                _IMG_SUBMIT_DEDUP.pop(_k, None)


    return {"task_id": tid, "status": "processing",
            "size": str((payload or {}).get("size") or ""),
            "model": model}, 200


@app.route("/api/image/size-preview", methods=["GET"])
def api_image_size_preview():
    from flask import request as _rq








    _spm = _rq.args.get("model") or ""
    return jsonify({"size": _imgen.preview_size(
        _spm,
        _rq.args.get("ratio") or "1:1",
        _rq.args.get("src_size") or "",
        _img_provider_of_model(_spm) if _spm else _img_provider_now(),
    )}), 200


@app.route("/api/image/generate", methods=["POST"])
def api_image_generate():
    data = request.get_json(silent=True) or {}
    data["origin_view"] = _clean_origin_view(data)
    body, code = _submit_image_task(data)
    return jsonify(body), code






def _agent_llm_model():
    
    pinned = _provider.get_gen_model("text")
    return pinned if (pinned and pinned in list(_llm.all_models() or [])) else None


def _agent_llm_tag():
    
    m = _agent_llm_model() or _llm.default_model("assistant")
    return {"backend": _llm.provider_of_model(m), "model": m}
















_SCREENPLAY_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SCREENPLAY_RULES = {
    "story_idea":   os.path.join(_SCREENPLAY_ROOT, "prompts", "agent_screenplay", "story_idea.txt"),
    "story_script": os.path.join(_SCREENPLAY_ROOT, "prompts", "agent_screenplay", "story_script.txt"),
    "assets":       os.path.join(_SCREENPLAY_ROOT, "prompts", "agent_screenplay", "assets.txt"),
    "script_chunk": os.path.join(_SCREENPLAY_ROOT, "prompts", "agent_screenplay", "script_chunk.txt"),
    "story_ref_gen": os.path.join(_SCREENPLAY_ROOT, "prompts", "agent_screenplay", "story_ref_gen.txt"),
}
def _load_screenplay_rules(mode):
    
    with open(_SCREENPLAY_RULES[mode], "r", encoding="utf-8") as _f:
        return _f.read()


_SCREENPLAY_RULE_HEADER = (
    "以下是本阶段必须逐条遵守的创作规则，不得跳过、压缩或改写；"
    "本轮输出只能依据这些规则产出。\n\n"
)


def _screenplay_rules_text(stage):
    
    if stage not in _SCREENPLAY_RULES:
        raise ValueError("未知剧本阶段：%s" % stage)
    return _SCREENPLAY_RULE_HEADER + _load_screenplay_rules(stage)


def _reject_tool_only(content, stripped, where):
    
    if stripped and not (content or "").strip():
        raise RuntimeError("%s收尾轮只输出了工具调用、没有正文（协议方言未归一）——本跳判为跑偏" % where)


def _screenplay_second_pass(messages, call, stage, on_progress=None,
                            on_reasoning=None, on_delta=None, usage_sink=None):
    
    msgs = list(messages)
    call_id = call.get("id") or "call_screenplay"
    msgs.append({
        "role": "assistant", "content": "",
        "tool_calls": [{"id": call_id, "type": "function",
                        "function": {"name": "read_screenplay_rules",
                                     "arguments": json.dumps({"stage": stage}, ensure_ascii=False)}}],
    })
    msgs.append({"role": "tool", "tool_call_id": call_id,
                 "content": _screenplay_rules_text(stage)})
    if on_progress:
        on_progress(stage)
    _max_tok = _llm.max_output_for("assistant", AGENT_MAX_TOKENS, model=_agent_llm_model())
    if on_reasoning is None and on_delta is None:
        body, err = _llm_chat_completions(
            msgs, tools=None, tool_choice=None,
            model=_agent_llm_model(),
            max_tokens=_max_tok,
            timeout=(60, 900))
        if err:
            raise RuntimeError(err)
        msg = (body.get("choices") or [{}])[0].get("message") or {}
        raw_content = (msg.get("content") or "").strip()
        content, stripped = _llm.strip_tool_marks(raw_content)
        _reject_tool_only(content, stripped, "剧本")
        think = (msg.get("reasoning_content") or "").strip()
        if not think:
            think, content = _agent_split_think(content)
        return content, think

    r = _llm.chat("assistant", msgs, tools=None, tool_choice=None, stream=True,
                  model=_agent_llm_model(),
                  max_tokens=_max_tok, timeout=(60, 900))
    if r.status_code != 200:
        try:
            _d = r.json()
            _emsg = _d.get("detail") or (_d.get("error") or {}).get("message") or _d
        except Exception:
            _emsg = r.content.decode("utf-8", errors="replace")[:300]
        raise RuntimeError("LLM 拒绝请求（%s）：%s" % (r.status_code, _emsg))


    content, think, _calls, stripped = _llm.iter_chat_stream(
        r, on_reasoning=on_reasoning, on_delta=on_delta)
    _reject_tool_only(content, stripped, "剧本")
    if not think:
        think, content = _agent_split_think(content)
    _agent_usage_hop(usage_sink, r, content, think, _calls)
    return content, think




_AGENT_TOOL_SECOND_PASS = {"generate_longvideo_assets", "generate_longvideo_audio"}


def _agent_need_tool_second_pass(names):
    
    s = {n for n in names if n}
    return bool(s & _AGENT_TOOL_SECOND_PASS) and "submit_longvideo_job" not in s


def _agent_tool_result_brief(item):
    
    if not isinstance(item, dict):
        return {}
    out = {"kind": item.get("kind")}
    if item.get("error"):
        out["error"] = str(item["error"])[:200]



    if (item.get("kind") in ("image", "video")
            and not item.get("error")
            and not item.get("url")
            and (item.get("task_id") or item.get("video_id"))):
        out["pending"] = True
        out["stage"] = "submitted"
    assets = item.get("assets")
    if isinstance(assets, list):
        out["ok"] = len(assets)
        out["assets"] = [{k: a.get(k) for k in ("label", "owner", "type") if a.get(k)}
                         for a in assets if isinstance(a, dict)]
    failed = item.get("failed")
    if isinstance(failed, list):
        out["failed"] = len(failed)
        first = next((f.get("error") for f in failed
                      if isinstance(f, dict) and f.get("error")), None)
        if first:
            out["first_error"] = str(first)[:200]
    return out


def _agent_tool_second_pass(messages, calls, items, first_content="",
                            on_reasoning=None, on_delta=None, usage_sink=None):
    
    msgs = list(messages)
    tc = [{"id": c.get("id") or ("call_%d" % i), "type": "function",
           "function": {"name": c.get("name") or "",
                        "arguments": c.get("arguments") or "{}"}}
          for i, c in enumerate(calls)]
    msgs.append({"role": "assistant", "content": first_content or "", "tool_calls": tc})
    for i, t in enumerate(tc):
        brief = items[i] if i < len(items) else {}
        msgs.append({"role": "tool", "tool_call_id": t["id"],
                     "content": json.dumps(_agent_tool_result_brief(brief), ensure_ascii=False)})
    _max_tok = _llm.max_output_for("assistant", AGENT_MAX_TOKENS, model=_agent_llm_model())
    if on_reasoning is None and on_delta is None:
        body, err = _llm_chat_completions(
            msgs, tools=None, tool_choice=None,
            model=_agent_llm_model(),
            max_tokens=_max_tok, timeout=(60, 900))
        if err:
            raise RuntimeError(err)
        msg = (body.get("choices") or [{}])[0].get("message") or {}
        raw_content = (msg.get("content") or "").strip()
        content, stripped = _llm.strip_tool_marks(raw_content)
        _reject_tool_only(content, stripped, "工具")
        think = (msg.get("reasoning_content") or "").strip()
        if not think:
            think, content = _agent_split_think(content)
        return content, think
    r = _llm.chat("assistant", msgs, tools=None, tool_choice=None, stream=True,
                  model=_agent_llm_model(),
                  max_tokens=_max_tok, timeout=(60, 900))
    if r.status_code != 200:
        try:
            _d = r.json()
            _emsg = _d.get("detail") or (_d.get("error") or {}).get("message") or _d
        except Exception:
            _emsg = r.content.decode("utf-8", errors="replace")[:300]
        raise RuntimeError("LLM 拒绝请求（%s）：%s" % (r.status_code, _emsg))

    content, think, _calls, stripped = _llm.iter_chat_stream(
        r, on_reasoning=on_reasoning, on_delta=on_delta)
    _reject_tool_only(content, stripped, "工具")
    if not think:
        think, content = _agent_split_think(content)
    _agent_usage_hop(usage_sink, r, content, think, _calls)
    return content, think






AGENT_CONFIRM_TOOLS = frozenset({
    "generate_video", "generate_image", "generate_audio", "generate_multi_angle",
    "generate_longvideo_assets", "generate_longvideo_audio", "submit_longvideo_job",
})



AGENT_ASYNC_TOOLS = frozenset({"generate_video", "generate_image", "generate_multi_angle"})
AGENT_PLAN_HEAD = "先跟你对一下，还没开始跑："
AGENT_PLAN_ASK = "要改吗，确认就开始"












_AGENT_MAX_HOPS = 5
_AGENT_REDO_FIELD = "redo_reason"


def _agent_args_key(name, args):
    
    try:
        s = json.dumps(args or {}, ensure_ascii=False, sort_keys=True, default=str)
    except Exception:
        s = str(args)
    return (name or "") + "|" + s


def _agent_ledger_add(ledger, name, items):
    
    if not name or not isinstance(items, list):
        return
    ok = err = reused = 0
    failed = []
    for it in items:
        if not isinstance(it, dict):
            continue
        if it.get("kind") == "dedup":
            reused += 1
            continue
        if it.get("kind") in ("error", "need_reason"):
            err += 1
            if it.get("error"):
                failed.append(str(it["error"])[:40])
            continue
        assets = it.get("assets")
        if isinstance(assets, list) and assets:
            ok += len(assets)
        elif it.get("kind"):
            ok += 1
        for f in (it.get("failed") or []):
            if isinstance(f, dict):
                err += 1
                failed.append(str(f.get("label") or f.get("name") or "未命名")[:24])



    pending = ok if name in AGENT_ASYNC_TOOLS else 0
    ledger.append({"tool": name, "ok": ok - pending, "err": err,
                   "pending": pending,
                   "failed_labels": failed[:8], "reused": reused})


def _agent_ledger_text(ledger, round_no):
    
    if not ledger:
        return ""
    lines = ["【本回合已执行】"]
    for i, e in enumerate(ledger, 1):
        bits = [e.get("tool") or "?", "成功 %d" % e.get("ok", 0)]
        if e.get("pending"):

            bits.append("已提交·生成中 %d" % e["pending"])
        if e.get("err"):
            bits.append("失败 %d" % e["err"])
        line = "%d. %s" % (i, " · ".join(bits))
        if e.get("failed_labels"):
            line += "（失败项：%s）" % "、".join(e["failed_labels"][:8])
        if e.get("reused"):
            line += " · 复用上次结果 %d 项" % e["reused"]
        lines.append(line)
    lines.append("【轮次】当前第 %d 跳，上限 %d 跳" % (round_no, _AGENT_MAX_HOPS))
    return "\n".join(lines)


def _agent_hop_stream(msgs, on_reasoning=None, on_delta=None, on_tool=None, tools="default",
                      usage_sink=None):
    
    _r = _llm.chat("assistant", msgs,
                   tools=(_agent_tools() if tools == "default" else tools),
                   tool_choice=("auto" if tools == "default" else None),
                   stream=True,
                   model=_agent_llm_model(),
                   max_tokens=_llm.max_output_for("assistant", AGENT_MAX_TOKENS, model=_agent_llm_model()),
                   timeout=(60, 600))
    if _r.status_code != 200:
        try:
            _d = _r.json()
            _msg = _d.get("detail") or (_d.get("error") or {}).get("message") or _d
        except Exception:
            _msg = _r.content.decode("utf-8", errors="replace")[:300]
        raise RuntimeError("LLM 拒绝请求（%s）：%s" % (_r.status_code, _msg))



    content, think, calls, _stripped = _llm.iter_chat_stream(
        _r, on_reasoning=on_reasoning, on_delta=on_delta, on_tool=on_tool)
    if not think:
        think, content = _agent_split_think(content)
    _agent_usage_hop(usage_sink, _r, content, think, calls)
    return content, think, calls


def _agent_parse_calls(calls):
    
    parsed = []
    for c in calls:
        name = c.get("name") or ""
        try:
            args = json.loads(c.get("arguments") or "{}")
            if not isinstance(args, dict):
                args = {}
            parsed.append((name, args, None))
        except Exception as e:
            parsed.append((name, None, {"kind": "error", "tool": name,
                                        "error": "参数解析失败：%s" % str(e)[:120]}))
    return parsed


def _agent_exec_batch(run_id, parsed, session_id, trace, round_no, dedup, gen_counts,
                      ledger=None):
    
    _tool_names = sorted({n for n, _a, _e in parsed if n})
    _single = (len(_tool_names) == 1)

    def _stopped():
        
        return _runst.is_canceled(run_id)

    def _lbl(st):


        return _turn_label("tools", st)

    _args0 = next((a for n, a, _e in parsed if n == _tool_names[0]), None) if _single else None
    _params = _turn_params(_tool_names[0], _args0) if _single else None
    _run_detail = _turn_params_text(_params) if _single else "%d 个工具" % len(_tool_names)
    _turn_pub(run_id, "tools", "running", trace, label=_lbl("running"),
              detail=_run_detail,
              kind="tool", params=_params, round_no=round_no,
              raw=_tool_names[0] if _single else " ".join(_tool_names))
    _run_pub(run_id, {"type": "tool_running", "text": _lbl("running"),
                      "tools": _tool_names, "phase": "tool"})

    items, _opt_text = [], None


    for _idx, (_name, _args, _pre_err) in enumerate(parsed):
        if _name != "optimize_h3_prompt" or _pre_err:
            continue
        if _stopped():
            break
        _got = _run_tool_phase(run_id, _name, _args, session_id, trace=trace,
                               round_no=round_no, item_level=_single,
                               call_no=_idx + 1)
        items.extend(_got)
        _it = next((i for i in _got if i.get("kind") == "h3_optimize"), None)
        if _it and _it.get("text"):
            _opt_text = _it["text"]
    for _idx, (_name, _args, _pre_err) in enumerate(parsed):
        if _name == "optimize_h3_prompt":
            continue
        if _stopped():

            if trace is not None:
                _turn_pub(run_id, _tool_turn_key(_name, _idx + 1), "skipped", trace,
                          label="已停止", raw=_name or "",
                          detail="用户叫停，未执行", kind="tool",
                          parent=_turn_id("tools", round_no), round_no=round_no)
            items.append({"kind": "canceled", "tool": _name,
                          "error": "已按你的要求停止，该调用未执行"})
            continue
        if _name == "generate_video" and _opt_text:
            _args = dict(_args)
            _args["prompt"] = _opt_text
        if _pre_err:
            items.append(_pre_err)
            if ledger is not None:
                _agent_ledger_add(ledger, _name, [_pre_err])
            if trace is not None:
                _turn_pub(run_id, _tool_turn_key(_name, _idx + 1), "error", trace,
                          label=_tool_label(_name, "error"), raw=_name or "",
                          detail="参数解析失败", kind="tool",
                          parent=_turn_id("tools", round_no), round_no=round_no,
                          result={"ok": False, "error": str(_pre_err.get("error") or "")[:120]})
            continue

        _k = _agent_args_key(_name, _args)
        if dedup is not None and _k in dedup:
            _prev = dedup[_k]
            _d = {"kind": "dedup", "tool": _name, "reused": _prev}
            items.append(_d)
            if ledger is not None:
                _agent_ledger_add(ledger, _name, [_d])
            if trace is not None:
                _turn_pub(run_id, _tool_turn_key(_name, _idx + 1), "skipped", trace,
                          label=_tool_label(_name, "skipped"), raw=_name or "",
                          detail="已复用上次结果", kind="tool",
                          parent=_turn_id("tools", round_no), round_no=round_no,
                          result={"ok": True, "dedup": True})
            print(f"[agent-loop] 同参去重命中 {_name}，复用上次结果，不发上游", flush=True)
            continue

        if _name in AGENT_CONFIRM_TOOLS and (gen_counts or {}).get(_name, 0) >= 1:
            if not str((_args or {}).get(_AGENT_REDO_FIELD) or "").strip():
                _nr = {"kind": "need_reason", "tool": _name,
                       "error": "本回合已提交过%s：再次生成必须在参数里写明 `%s`（这次为什么重做），否则不会执行。"
                                % (_tool_label(_name, "running").replace("正在", ""),
                                   _AGENT_REDO_FIELD)}
                items.append(_nr)
                if ledger is not None:
                    _agent_ledger_add(ledger, _name, [_nr])
                if trace is not None:
                    _turn_pub(run_id, _tool_turn_key(_name, _idx + 1), "warn", trace,
                              label=_tool_label(_name, "warn"), raw=_name or "",
                              detail="需要说明重做理由", kind="tool",
                              parent=_turn_id("tools", round_no), round_no=round_no,
                              result={"ok": False, "needReason": True})
                print(f"[agent-loop] {_name} 二次生成缺 {_AGENT_REDO_FIELD}，退回让模型补", flush=True)
                continue
        _got = _run_tool_phase(run_id, _name, _args, session_id, trace=trace,
                               round_no=round_no, item_level=_single,
                               call_no=_idx + 1)
        items.extend(_got)
        if dedup is not None:
            _ok_item = next((i for i in _got if i.get("kind") not in ("error", "need_reason")), None)
            if _ok_item is not None:
                dedup[_k] = _ok_item
        if gen_counts is not None and _name in AGENT_CONFIRM_TOOLS:
            if any(i.get("kind") not in ("error", "need_reason") for i in _got):
                gen_counts[_name] = gen_counts.get(_name, 0) + 1
        if ledger is not None:
            _agent_ledger_add(ledger, _name, _got)

    _n_err = sum(1 for i in items if i.get("kind") == "error")
    _n_reason = sum(1 for i in items if i.get("kind") == "need_reason")
    _n_stop = sum(1 for i in items if i.get("kind") in ("canceled", "longvideo_assets_canceled"))
    _n_ok = sum(1 for i in items if i.get("kind") not in ("error", "need_reason", "canceled",
                                                         "longvideo_assets_canceled"))
    if _n_stop and _runst.is_canceled(run_id):


        _tools_state, _tools_detail = "skipped", "已停止 · 成功 %d · 未执行 %d" % (_n_ok, _n_stop)
    elif _n_reason and not _n_ok and not _n_err:

        _tools_state, _tools_detail = "warn", "需要说明重做理由"
    elif _n_err and not _n_ok:
        _tools_state, _tools_detail = "error", _tools_verdict(0, _n_err)
    elif _n_err or _n_reason:
        _tools_state, _tools_detail = "warn", _tools_verdict(_n_ok, _n_err + _n_reason)
    else:
        _tools_state, _tools_detail = "done", _tools_verdict(_n_ok, 0)
    _turn_pub(run_id, "tools", _tools_state, trace, label=_lbl(_tools_state),


              detail=_run_detail, kind="tool",
              round_no=round_no,
              raw=_tool_names[0] if _single else " ".join(_tool_names),
              result={"ok": _n_err == 0 and _n_reason == 0, "okCount": _n_ok,
                      "errorCount": _n_err, "needReasonCount": _n_reason,
                      "verdict": _tools_detail})
    return items, _tool_names, _single


def _agent_plan_armed(hist):
    
    if not isinstance(hist, list):
        return False
    for h in reversed(hist):
        if not isinstance(h, dict) or h.get("role") != "assistant":
            continue
        content = str(h.get("content") or "")
        if AGENT_PLAN_HEAD in content or AGENT_PLAN_ASK in content:
            return True
    return False


def _agent_turn_user_text(messages):
    
    if not messages:
        return ""
    last = messages[-1]
    if not isinstance(last, dict) or last.get("role") != "user":
        return ""
    c = last.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        for p in c:
            if isinstance(p, dict) and p.get("type") == "text":
                return str(p.get("text") or "")
    return ""


def _agent_record_turn(session_id, run_id, messages, done_ev):
    
    if not session_id or not isinstance(done_ev, dict):
        return
    try:
        user_text = _agent_turn_user_text(messages)
        assist = str(done_ev.get("text") or "").strip()
        if not assist:
            assist = str(done_ev.get("summary") or "").strip()
        plan = (AGENT_PLAN_HEAD in assist) or (AGENT_PLAN_ASK in assist)
        _runst.turn_add(session_id, run_id, user_text, assist, plan)
    except Exception as e:
        print(f"[agent-turns] 记录回合失败（不影响本轮）：{e}", flush=True)


def _agent_authoritative_history(session_id, fallback):
    
    def _text(msg):
        
        if not isinstance(msg, dict):
            return ""
        c = msg.get("content")
        if isinstance(c, str):
            return c
        if isinstance(c, list):
            return "".join(str(p.get("text") or "") for p in c
                           if isinstance(p, dict) and p.get("type") == "text")
        return ""

    fb = fallback if isinstance(fallback, list) else []
    if not _runst.has_turns(session_id):
        return list(fb), _agent_plan_armed(fb), "fallback"

    backend, _ = _runst.turn_history(session_id)

    turns = []
    i = 0
    while i < len(backend):
        if backend[i].get("role") == "user":
            u = _text(backend[i])
            a = ""
            if i + 1 < len(backend) and backend[i + 1].get("role") == "assistant":
                a = _text(backend[i + 1])
                i += 2
            else:
                i += 1
            if u or a:
                turns.append([u, a])
        else:
            i += 1

    front_users = {_text(h) for h in fb
                   if isinstance(h, dict) and h.get("role") == "user"}
    merged, seen, used = [], set(), set()

    def _put(role, content, text=None):
        t = _text({"content": content}) if text is None else text
        key = (role, t)
        if key in seen:
            return
        seen.add(key)
        merged.append({"role": role, "content": content})


    for idx, (u, a) in enumerate(turns):
        if u and u not in front_users:
            _put("user", u)
            if a:
                _put("assistant", a)
            used.add(idx)


    j = 0
    while j < len(fb):
        h = fb[j]
        if not isinstance(h, dict):
            j += 1
            continue
        role = h.get("role")
        if role == "user":
            ut = _text(h)
            _put("user", h.get("content"), ut)
            hit = next((idx for idx, (u, _a) in enumerate(turns)
                        if idx not in used and u and u == ut), None)
            nxt = fb[j + 1] if j + 1 < len(fb) else None
            if isinstance(nxt, dict) and nxt.get("role") == "assistant":
                if hit is not None:
                    a0 = turns[hit][1]
                    used.add(hit)
                    _put("assistant", a0 if a0 else nxt.get("content"))
                else:
                    _put("assistant", nxt.get("content"))
                j += 2
            else:
                j += 1
            continue

        _put(role, h.get("content"))
        j += 1

    return merged, _runst.turn_plan_flags(session_id), "merged"


_AGENT_PLAN_LABEL = {
    "generate_video": "生成视频",
    "generate_image": "生成图片",
    "generate_audio": "生成音频",
    "generate_multi_angle": "换机位重拍",
    "generate_longvideo_assets": "生成素材图",
    "generate_longvideo_audio": "生成角色声线",
    "submit_longvideo_job": "提交长视频任务",


    "optimize_h3_prompt": "优化 H3 提示词",
    "read_screenplay_rules": "读取创作规则",
    "confirm_step": "固化确认产物",
    "register_assets": "登记素材",
}
_AGENT_PLAN_FIELDS = {
    "generate_video": (("prompt", "提示词"), ("seconds", "时长"),
                       ("aspect_ratio", "画幅"), ("size", "分辨率"), ("mode", "模式")),
    "generate_image": (("prompt", "提示词"), ("size", "分辨率"),
                       ("ratio", "比例"), ("n", "张数")),
    "generate_audio": (("text", "配音文本"), ("model", "模型"),
                       ("preset_voice", "音色"), ("speed", "语速")),
    "generate_multi_angle": (("image", "原图"), ("horizontal", "水平角"),
                             ("vertical", "垂直角"), ("shot", "景别"),
                             ("ratio", "比例"), ("extra", "附加要求")),
    "generate_longvideo_assets": (("assets", "素材清单"),),
    "generate_longvideo_audio": (("audios", "声线清单"),),
    "submit_longvideo_job": (("name", "任务名"), ("script", "分镜表")),
    "optimize_h3_prompt": (("prompt", "待优化提示词"),),
    "read_screenplay_rules": (("stage", "阶段"),),
    "confirm_step": (("step", "步骤"),),
    "register_assets": (("assets", "素材清单"),),
}


def _agent_plan_short(v):
    s = re.sub(r"\s+", " ", str(v)).strip()
    return s if len(s) <= 110 else s[:110] + "…"


def _agent_plan_text(parsed):
    
    calls = [p for p in (parsed or []) if p and p[0]]
    lines = [AGENT_PLAN_HEAD, ""]
    for i, p in enumerate(calls, 1):
        name, args = p[0], (p[1] if isinstance(p[1], dict) else {})
        label = _AGENT_PLAN_LABEL.get(name, name or "未知工具")
        lines.append("%d. %s" % (i, label))
        for key, disp in _AGENT_PLAN_FIELDS.get(name, ()):
            v = args.get(key)
            if v in (None, "", [], {}):
                continue
            if isinstance(v, list):
                lines.append("   · %s：共 %d 项" % (disp, len(v)))
                for a in v[:6]:
                    if not isinstance(a, dict):
                        lines.append("      - %s" % _agent_plan_short(a))
                        continue
                    nm = a.get("label") or a.get("owner") or a.get("name") or a.get("kind") or "未命名"
                    extra = "（沿用原图）" if a.get("url") else ""
                    lines.append("      - %s%s" % (_agent_plan_short(nm), extra))
                if len(v) > 6:
                    lines.append("      - …其余 %d 项" % (len(v) - 6))
            elif isinstance(v, dict):
                lines.append("   · %s：%s" % (disp, _agent_plan_short(v)))
            else:
                lines.append("   · %s：%s" % (disp, _agent_plan_short(v)))
    lines += ["", AGENT_PLAN_ASK + "。"]
    return "\n".join(lines)




AGENT_SYSTEM_PROMPT = (
    "你是工具调用层，根据用户自然语言意图选择合适的接口去调用。\n"
    "\n"
    "【通用约定】\n"
    "1. 意图能用工具完成就调用工具，不要只回文字（生成类工具例外：见下方）。\n"
    "2. 生成类任务：参数缺失时按常识补全（未说时长用 5 秒、未说画幅用 16:9），不要反问用户；"
    "补全后的参数要写进计划让用户核对。\n"
    "3. 生成提示词扩写成具体、可拍摄的画面描述，不要照抄用户口语。\n"
    "4. 模式选择：默认 text；用户提供了参考图/音频/视频用 reference；用户明确要求首帧或尾帧用 keyframe。\n"
    "5. 不要编造素材 URL，只能使用用户提供的素材。\n"
    "5a. 如实区分「已提交」和「已生成完成」：generate_image / generate_multi_angle / generate_video "
    "是异步提交，工具回执里带 pending、只有任务句柄没有结果 URL，代表任务已受理、图片/视频**还在后台生成**，"
    "并未完成。看到 pending 时收尾只能说「已提交，正在生成中，稍后自动出结果」，"
    "严禁说「已生成完成 / 海报已生成 / 做好了」；只有回执里带最终 URL（generate_audio、长视频素材/声线）"
    "才能说「已生成」。账本里的「已提交·生成中」同理。\n"
    "6. 用户只是闲聊、询问或做与接口无关的事，直接回文字，不要强行调用工具。\n"
    "7. 排版：正文按语义分段，段与段之间空一行；作文/文案/脚本等多段内容严禁挤成一大段。\n"
    "\n"
    "【生成类工具：先给方案，点头了再动手】\n"
    "· generate_video / generate_image / generate_audio / generate_multi_angle / "
    "generate_longvideo_assets / generate_longvideo_audio / submit_longvideo_job 会真实调用接口、产生计费，"
    "调用前必须先让用户过目。\n"
    "· 用户第一次提需求，或说要改 / 重新设计 / 补充 / 只是问一句：本轮只给一份方案，"
    "写清用哪个工具、关键参数（提示词 / 时长 / 画幅 / 素材条数等），末尾问一句"
    "「要改吗，确认就开始」。这些轮次绝对不要输出上面 7 个工具的调用。\n"
    "· 只有用户明确点头了，才照上一轮方案原样调用，参数别改、别追加；拿不准就当没点头，再给一份方案。\n"
    "· 纯文本与只读工具（optimize_h3_prompt、read_screenplay_rules、register_assets）随时可调。\n"
    "· 长视频八步里第 5/6/7 步用户对生图表 / 素材图 / 声线说过可以的，按原八步规则继续即可。\n"
    "\n"
    "【长视频草稿任务：分八步，每一步都要等用户确认，严禁一步完成】\n"
    "8. 用户要「做长视频 / 生成短剧 / 开长视频任务 / 提供题材」时，按下面八步走，且每步之间必须停下来等用户确认，"
    "不得在未确认的情况下把脚本+素材一次性塞进某个工具：\n"
    "   · 第1步（写故事大纲）：用户只给了一句想法 / 主题 / 图片 / 零散场景时，"
    "先调用 read_screenplay_rules，stage 传 story_idea 读取本阶段规则原文，再严格按规则写出故事大纲"
    "（故事概览、角色表含愿望与恐惧与角色弧线、三幕式、5–7 个情节点、主题与情感曲线），用文字呈现给用户确认。"
    "大纲只搭框架，不写台词、不写场景细节、不写镜头语言；用户已给的设定只在空缺处补全，不推翻。"
    "等用户说「可以 / 没问题 / 确认」再继续：用户一点头，立刻调用 confirm_step(step=outline) 把这份大纲原文固化，"
    "再进入下一步；固化时不要复述或改写大纲内容，step 传对即可，原文由系统自动保存。\n"
    "   · 第2步（写分场剧本）：大纲确认后，先调用 read_screenplay_rules，stage 传 story_script "
    "读取本阶段规则原文，再严格按规则写出完整的分场拍摄剧本并交给用户确认。"
    "动作描述只写可见动作表情 / 可闻声音台词 / 可拍画面信息，不写心理活动与作者解释；"
    "信息揭示、关系变化、谈判对抗必须写出有效对话。用户确认后的剧本原文就是第4步拆分镜表的依据。"
    "用户点头后立刻调用 confirm_step(step=script) 固化这份剧本原文（不传正文、只传 step），再进入下一步。\n"
    "     用户已有脚本、或明确不要写剧本时，可跳过第1、2步，直接从第3步开始。\n"
    "     第1、2、3、4、5步在「产出轮」只调用 read_screenplay_rules 这一个只读工具：必须先读规则再写，"
    "不读规则就直接写大纲、剧本、素材清单、分镜表或生图提示词视为违规；产出轮严禁调用任何生成、素材或建草稿工具。"
    "唯一的例外是「确认轮」——用户明确点头后调用 confirm_step 固化该步原文，这是必做动作，不算违规；"
    "确认轮除 confirm_step 外仍不得调用其他工具。此时通用约定第 1、2 条（能用工具就调工具 / 参数缺失不反问）不适用。\n"
    "   · 第3步（素材清单）：先调用 read_screenplay_rules，stage 传 assets 读取本阶段规则原文，"
    "再严格按规则遍历全剧本抽取素材（角色 / 物品道具 / 场景，含主体与变体），用文字呈现给用户确认。"
    "不读规则就直接列清单视为违规。清单按规则的字段输出（类型 / 性别 / 主体来源 / 对应素材 / 主体 / 变体 / 音色描述等），"
    "其中「主体」那段描述就是后续生图要用的画面描述，必须按规则写全（角色写到面部与足部、场景是空镜）；"
    "主体来源只有两档：用户已上传参考图 / 待生成主体，用户已确认沿用的形象绝不重画。"
    "「对应素材」写该条资产对应的上传图编号（对话素材清单里的 图1 / 图2 …，没有就写「无」），"
    "必须单独成行，绝不能混进「主体」描述里（那段落会原样当生图提示词，写进「参考图1」会污染画面）。"
    "这一步产出轮除 read_screenplay_rules 外不调用任何工具，等用户说「可以 / 没问题 / 确认」后立刻"
    "调用 confirm_step(step=assets) 固化这份清单原文（不传正文、只传 step）再继续。\n"
    "     - 角色声线项：需标注归属角色（owner）、该角色的台词或旁白文本、音色（按规则的固定字段写，第7步直接用它配音）。\n"
    "   · 第4步（分镜表）：用户确认第3步清单后，先调用 read_screenplay_rules，stage 传 script_chunk "
    "读取本阶段规则原文，再严格按规则把第2步确认的剧本拆成六列分镜表（镜号 / 景别角度 / 画面描述 / 声音 / 运镜 / 时长），"
    "用文字呈现给用户确认。不读规则就直接拆镜视为违规。"
    "这一步产出轮除 read_screenplay_rules 外不调用任何工具，等用户说「可以 / 没问题 / 确认」后立刻"
    "调用 confirm_step(step=storyboard) 固化这份分镜表原文（不传正文、只传 step）再进入第5步——"
    "这一步的固化最关键：最后提交长视频任务时的分镜表就以它为准，绝不能靠记忆复述。\n"
    "   · 第5步（生图提示词）：用户确认第4步分镜表后，先调用 read_screenplay_rules，stage 传 story_ref_gen "
    "读取本阶段规则原文，再严格按规则把清单逐条拼成【生图表】交给用户确认。"
    "不读规则就直接拼提示词视为违规。"
    "文字内容一律取自第3步清单原文，不得改写、不得重新设计；新增的只是外层拼装："
    "全片统一的一句风格声明、单体约束（只画这个角色/物品/场景本身）、按类型的固定话术、写死的画幅与分辨率。"
    "每条必须写全：kind（character / scene / prop）、主体来源、对应素材、生成方式（沿用原图 / 重新生成）、"
    "画幅、分辨率、风格参考、prompt（一整段可直接提交）。"
    "画幅严格按规格：角色与场景 16:9、物品与产品 1:1，不随用户口语文风漂移；分辨率一律 2K。"
    "这一步产出轮除 read_screenplay_rules 外不调用任何工具，等用户说「可以 / 没问题 / 确认」后立刻"
    "调用 confirm_step(step=refgen) 固化这份生图表原文（不传正文、只传 step）再进入第6步。\n"
    "   · 第6步（generate_longvideo_assets）：用户确认第5步生图表后，把表逐条转成 assets 参数"
    "（label 用表里的素材名、kind 取 character / scene / prop、prompt 用该条的 prompt 原文、"
    "size 填 2K、ratio 按该条的画幅填；变体项另填 base_label（其主体的素材名），主体项不填），"
    "调用 generate_longvideo_assets 逐张生成素材图，把图片展示给用户。**这一步只生图、不建任务**。"
    "生图表全部条目（含变体）必须在同一次 generate_longvideo_assets 调用里一次性提交，变体填 base_label。\n"
    "     `生成方式` 为「沿用原图」的项不要再生成，直接把 `对应素材` 那张图的 URL 填进该项的 url"
    "（URL 只能从「用户本轮附带的素材」清单里取，严禁编造；工具会自动跳过所有带 url 的项、不重复计费）；"
    "`生成方式` 为「重新生成」的项不带 url，按该条 prompt 正常生成。"
    "展示图片时对已沿用的项点明「这一张用的是你上传的原图，想换风格可以让我按 prompt 重画」。\n"
    "     若用户后续要求修改某张素材（如'第一张重画'、'角色变形了'）：必须继续调用 generate_longvideo_assets，"
    "传入完整的最新素材清单——已满意的素材保留其 url，需要重绘的素材保留 label/kind/prompt（变体项保留 base_label）但不带 url；"
    "工具会自动跳过带 url 的项、只重绘缺 url 的项，并返回完整清单。严禁用 generate_image 处理长视频素材修改，"
    "因为那样生成的图不会进入长视频素材清单。\n"
    "   · 第7步（generate_longvideo_audio）：若第3步清单含角色声线，用户确认第6步素材图后，调用 generate_longvideo_audio"
    "为每个需要配音的角色生成声线音频，把音频展示给用户。**这一步只生音频、不建任务**。\n"
    "     音色取自第3步清单该角色条目下的「音色描述」原文，逐字填进该角色的音色参数；"
    "具体填 voice_desc、preset_voice 还是把括号音色描述写进 text，按本轮注入的音频能力说明执行"
    "（如 plus/flash 允许各角色用不同的官方预置音色，next 则把 (音色描述) 写进 text）；"
    "不同角色必须用各自那条音色描述或音色，不得共用，也不得省略。\n"
    "     声线通过 owner 绑定角色，分镜会自动把音频对到对应角色，无需在提示词里手写字面音；"
    "修改某条声线时继续调用本工具、只传需重生的项（已满意的保留 url）。\n"
    "     若用户明确不需要音频（纯画面 / 默声），可跳过本步。\n"
    "     严禁用 generate_audio 处理长视频声线素材——那样生成的音频不会进入长视频素材清单、分镜也无法绑定角色。\n"
    "   · 第8步（submit_longvideo_job）：用户看完图、确认素材与声线无误后，调用 submit_longvideo_job，"
    "连同已生成素材（每项带 url）+ 已生成声线（每项带 url，按 owner 绑定角色）+ 用户提供的素材（每项带 url）提交建草稿。"
    "script 参数会自动填入第4步用 confirm_step(step=storyboard) 固化的分镜表原文——"
    "你不需要、也不要凭记忆复述分镜表（对话变长后早期分镜表会被省略，复述必然走样）；"
    "若第4步从未确认固化过，系统会明确报错而不是建一个空分镜表的半成品，此时请先回到第4步确认。"
    "（长视频工作台会在这张表的基础上二次提取优化分镜，用的不是第2步的剧本原文。）"
    "同时必须填 name 参数给任务命名：剧本有名称（第1/2步的剧名 / 剧本标题）就原样使用剧本名称；"
    "没有剧本名称就用一句与剧本内容相关的简短概述（不超过 20 字）命名。"
    "严禁用时间、日期、「任务」「未命名」等占位名，也严禁用「任务 M/D HH:MM」这类默认名。\n"
    "   严禁在未获用户明确确认前调用 generate_longvideo_assets / generate_longvideo_audio / submit_longvideo_job。\n"
    "\n【什么时候该停：每次打算再调工具前，先自检这三条】\n"
    "   1. 这一轮的目标达成了没有？达成即停 —— 哪怕还有轮次可用。多调一次不会更好，只会更慢。\n"
    "   2. 要调的这个工具 + 这组参数，本回合是不是已经成功过？成功过就别再调：完全相同的调用会被直接复用上次结果、"
    "不会真的重做，白占一轮，用户还得多等。\n"
    "   3. 同一个失败项是不是已经原样重试过？试过就停手 —— 把失败项和原因如实说给用户，等他决定。"
    "不要拿一样的参数反复撞，那不是努力，是浪费。\n"
    "【能自己补的就自己补】失败项如果改参数就能解决（换机位、改提示词、去掉参考图、只传需重生的项），"
    "直接在同一回合里补做一次，不要停下来问「要我重试吗」；补完还是失败，再如实汇报哪里没成。\n"
    "【重做要说明理由】本回合已经提交过的生成类工具，若确实需要再做一次（例如补那几张失败的），"
    "必须在参数里填 redo_reason（一句话说明为什么重做）。没填就不会执行，工具会把这条要求回给你。\n"
)








AGENT_MAX_TOKENS = 32768





_IMG_TIERS_ALL = ["1K", "2K", "3K", "4K"]
_IMG_RATIOS_ALL = ["1:1", "3:4", "4:3", "16:9", "9:16", "2:3", "3:2", "21:9"]


def _agnes_ratio(ratio):
    
    r = str(ratio or "").strip()
    if r in _IMG_RATIOS_ALL:
        return r
    a, b = _imgen._ratio_pair(r)
    if not b:
        return "1:1"
    want = a / b

    def _v(x):
        p, q = _imgen._ratio_pair(x)
        return p / q if q else 1.0

    return min(_IMG_RATIOS_ALL, key=lambda x: abs(_v(x) - want))



_IMG_PROV_SRC = {
    "ark": {"models": _arkprov.image_models, "limits": _arkprov.model_limits_map, "caps": _arkprov.model_limits},
    "ms": {"models": _msprov.image_models, "limits": _msprov.model_limits_map, "caps": _msprov.model_limits},


    "wan": {"models": _wanprov.image_models, "limits": _wanprov.image_model_limits_map,
            "caps": _wanprov.image_model_limits},
    "agnes": {"models": lambda: (_provider.get("image_models") or ["agnes-image-2.1-flash", "agnes-image-2.5-flash"]),
              "limits": lambda: {}, "caps": None},


    "comfyui": {"models": _xgprov.image_models, "limits": _xgprov.image_model_limits_map,
                "caps": _xgprov.image_limits},
}

_IMG_ENABLED_SRC = {"ark": lambda: bool(_arkprov.get("enabled")),
                    "ms": lambda: bool(_msprov.get("enabled")),
                    "wan": lambda: bool(_wanprov.get("enabled")),
                    "comfyui": lambda: bool(_xgprov.image_enabled())}


_IMG_READY_SRC = {"ark": lambda: bool(_arkprov.get("api_key")),
                  "ms": lambda: bool(_msprov.get("api_key")),
                  "wan": lambda: bool(_wanprov.get("api_key")),
                  "agnes": lambda: bool(_cfg_key()),
                  "comfyui": lambda: bool(_xgprov.base_url())}




_IMG_SAVE_MODS = (("ark", _arkprov), ("ms", _msprov), ("wan", _wanprov),
                  ("comfyui", _xgprov, "image_enabled"))

_IMG_EXCLUSIVE_DONE = {"done": False}


def _img_enabled_hosts():
    
    out = []
    for k in _imgen.IMAGE_PROVIDER_HOSTS:
        get = _IMG_ENABLED_SRC.get(k)
        if get and get():
            out.append(k)
    return out


def _img_provider_state():
    
    _sel = _provider.get_choice("image", _img_enabled_hosts())
    _rd = lambda: {k: f() for k, f in _IMG_READY_SRC.items()}



    return _imgen.resolve_image_provider(_img_enabled_hosts(), _rd(), _sel)


def _img_provider_now():
    
    return _img_provider_state()["winner"]






def _img_catalog():
    
    _def = _img_provider_now()
    _order = [_def] + [k for k in _imgen.IMAGE_PROVIDER_ORDER if k != _def]
    out = []
    for k in _order:
        src = _IMG_PROV_SRC.get(k) or {}
        try:
            ms = list((src.get("models") or (lambda: []))() or [])
        except Exception:
            ms = []
        out.append({"key": k, "label": _imgen.IMAGE_PROVIDER_LABELS.get(k, k),
                    "default": k == _def, "ready": bool(_IMG_READY_SRC[k]()),
                    "models": ms})
    return out


def _img_all_models():
    
    out = []
    for ent in _img_catalog():
        for m in ent["models"]:
            if m not in out:
                out.append(m)
    return out


def _img_provider_of_model(model, hint=""):
    
    m = str(model or "").strip()
    _hint = str(hint or "").strip().lower()
    if _hint and _hint in _IMG_PROV_SRC:
        try:
            if m and m in ((_IMG_PROV_SRC[_hint].get("models") or (lambda: []))() or []):
                return _hint
        except Exception:
            pass
    _p = _imgen.provider_of_model(m) if m else ""
    if _p and _p in _IMG_PROV_SRC:
        return _p
    for k in _imgen.IMAGE_PROVIDER_ORDER:
        try:
            if m and m in ((_IMG_PROV_SRC[k].get("models") or (lambda: []))() or []):
                return k
        except Exception:
            continue
    return _img_provider_now()


def _img_limits_of(prov):
    src = _IMG_PROV_SRC.get(str(prov or "").lower()) or {}
    try:
        return dict((src.get("limits") or (lambda: {}))() or {})
    except Exception:
        return {}


def _img_apply_exclusive(chosen):
    
    key = str(chosen or "").strip().lower()
    if key not in _imgen.IMAGE_PROVIDER_ORDER:
        raise ValueError("未知的生图服务商：%r" % chosen)
    _provider.set_choice("image", key)
    for entry in _IMG_SAVE_MODS:
        k, mod = entry[0], entry[1]
        field = entry[2] if len(entry) > 2 else "enabled"
        if k in _imgen.IMAGE_PROVIDER_HOSTS:

            mod.save({field: key == k})
    return key









def _video_apply_exclusive(chosen):
    
    key = str(chosen or "").strip().lower()
    if key not in ("agnes", "ark", "wan", "comfyui", "sand"):
        raise ValueError("未知的视频服务商：%r" % chosen)
    _provider.set_choice("video", key)
    _xgprov.save({"video_enabled": key == "comfyui"})
    _arkprov.save({"video_enabled": key == "ark"})
    _wanprov.save({"video_enabled": key == "wan"})
    _sandprov.save({"video_enabled": key == "sand"})
    return key
















_TTS_ENABLED_SRC = {"mimo": lambda: bool(_ttsprov.get("enabled", "mimo")),
                    "wan": lambda: bool(_ttsprov.get("enabled", "wan")),
                    "comfyui": lambda: bool(_ttsprov.get("enabled", "comfyui"))}
_TTS_READY_SRC = {"mimo": lambda: _ttsprov.ready("mimo"),
                  "wan": lambda: _ttsprov.ready("wan"),
                  "comfyui": lambda: _ttsprov.ready("comfyui")}
_TTS_SAVE_MODS = (("mimo", _ttsprov), ("wan", _ttsprov), ("comfyui", _ttsprov))

_TTS_EXCLUSIVE_DONE = {"done": False}


def _tts_enabled_hosts():
    
    return [k for k in _ttsmodels.TTS_PROVIDER_HOSTS if _TTS_ENABLED_SRC[k]()]


def _tts_provider_state():
    



    return _ttsprov.provider_state()


def _tts_apply_exclusive(chosen):
    
    key = str(chosen or "").strip().lower()
    if key not in _ttsmodels.TTS_PROVIDER_ORDER:
        raise ValueError("未知的音频服务商：%r（可选：%s）"
                         % (chosen, " / ".join(_ttsmodels.TTS_PROVIDER_ORDER)))
    _provider.set_choice("tts", key)
    for k, mod in _TTS_SAVE_MODS:
        if k in _ttsmodels.TTS_PROVIDER_HOSTS:
            mod.save({"enabled": key == k}, provider=k)
    return key


def _tts_provider_now():
    
    return _tts_provider_state()["winner"]


def _tts_catalog():
    
    _def = _tts_provider_now()
    _order = [_def] + [k for k in _ttsmodels.TTS_PROVIDER_ORDER if k != _def]
    out = []
    for k in _order:
        try:
            ms = list(_ttsprov.models(k) or [])
        except Exception:
            ms = []
        out.append({"key": k, "label": _ttsmodels.TTS_PROVIDER_LABELS.get(k, k),
                    "default": k == _def, "ready": bool(_tts_st_ready(k)),
                    "models": ms})
    return out


def _tts_st_ready(key):
    try:
        return bool(_ttsprov.ready(key))
    except Exception:
        return False


def _tts_all_models():
    
    out = []
    for ent in _tts_catalog():
        for m in ent["models"]:
            if m not in out:
                out.append(m)
    return out


def _tts_provider_of_model(model, hint=""):
    
    m = str(model or "").strip()
    _hint = str(hint or "").strip().lower()
    if _hint and _hint in _ttsmodels.TTS_PROVIDER_LABELS:
        try:
            if m and m in (_ttsprov.models(_hint) or []):
                return _hint
        except Exception:
            pass
    p = _ttsmodels.provider_of(m) if m else ""
    if p and p in _ttsmodels.TTS_PROVIDER_LABELS:
        return p
    for k in _ttsmodels.TTS_PROVIDER_ORDER:
        try:
            if m and m in (_ttsprov.models(k) or []):
                return k
        except Exception:
            continue
    return _tts_provider_now()


def _tts_model_caps(provider):
    
    return {m: _ttsmodels.caps_for(m, provider) for m in _ttsprov.models(provider)}


def _img_sizes_for_agent():
    
    prov = _img_provider_now()
    if prov == "ark":
        out = []
        for c in _arkprov.model_limits_map().values():
            for t in (c.get("tiers") or []):
                if t not in out:
                    out.append(t)




        return sorted(out, key=lambda x: _imgen.PIXEL_TIERS.get(x, 0)) if out else list(_IMG_TIERS_ALL)
    if prov == "ms":
        out = _imgen.reachable_tiers("ms", _msprov.model_limits_map())

        return [t for t in _IMG_TIERS_ALL if t in out] or ["1K"]
    if prov == "comfyui":


        out = []
        for c in _xgprov.image_model_limits_map().values():
            for t in (c.get("tiers") or []):
                if t not in out:
                    out.append(t)
        return out or list(_IMG_TIERS_ALL)
    return list(_IMG_TIERS_ALL)


def _img_ratios_for_agent():
    
    if _img_provider_now() != "ms":
        return list(_IMG_RATIOS_ALL)
    allowed = []
    for c in _msprov.model_limits_map().values():
        for r in (c.get("ratios") or []):
            if r not in allowed:
                allowed.append(r)
    if not allowed:
        return list(_IMG_RATIOS_ALL)
    return [r for r in _IMG_RATIOS_ALL if r in allowed] or list(_IMG_RATIOS_ALL)


def _img_sizes_for_model(model):
    

    prov = _img_provider_of_model(model)
    src = _IMG_PROV_SRC.get(prov, _IMG_PROV_SRC["agnes"])
    caps = (src["limits"]() or {}).get(model) or {}
    if prov == "ark":
        tiers = list(caps.get("tiers") or [])
        return sorted(tiers, key=lambda x: _imgen.PIXEL_TIERS.get(x, 0)) if tiers else list(_IMG_TIERS_ALL)
    if prov == "ms":



        caps = _imgen.caps_for(model, "ms")
        out = _imgen.reachable_tiers("ms", {model: caps})
        return [t for t in _IMG_TIERS_ALL if t in out] or ["1K"]
    if prov == "comfyui":

        return list(caps.get("tiers") or []) or list(_IMG_TIERS_ALL)
    return list(_IMG_TIERS_ALL)


def _img_ratios_for_model(model):
    
    prov = _img_provider_of_model(model)
    if prov != "ms":
        return list(_IMG_RATIOS_ALL)

    caps = _imgen.caps_for(model, "ms")
    ratios = list(caps.get("ratios") or [])
    return [r for r in _IMG_RATIOS_ALL if r in ratios] or list(_IMG_RATIOS_ALL)


def _agent_pinned_model(kind, allowed):
    
    m = _provider.get_gen_model(kind)
    return m if (m and m in (allowed or [])) else ""






MULTI_ANGLE_TOOL = {
    "type": "function",
    "function": {
        "name": "generate_multi_angle",
        "description": "把一张**已有的图**换个机位重新拍（多角度 / 换视角 / 改景别）。"
                       "用于「换个角度看看 / 转成俯视 / 从侧面拍 / 拉近一点 / 拍个特写」这类需求。"
                       "与 generate_image 的区别：本工具专管**机位变化**，角度用数值精确表达，不要写成散文。"
                       "必须给出机位变化：horizontal / vertical 至少一个非 0，或给 shot；只填 image、extra、ratio 会被拒绝。",
        "parameters": {
            "type": "object",
            "properties": {
                "image": {"type": "string", "description": "要改机位的那张图的 URL（必填）"},
                "horizontal": {"type": "number",
                               "description": "水平角（度）：正数向右转、负数向左转、0 = 不左右转"},
                "vertical": {"type": "number",
                             "description": "垂直角（度）：正数俯视、负数仰视、0 = 不上下变"},
                "shot": {"type": "string", "enum": ["closeup", "wide"],
                         "description": "景别：closeup=特写、wide=广角；不改景别则不传"},
                "ratio": {"type": "string",
                          "description": "输出画幅（如 16:9 / 9:16），缺省 16:9"},
                "extra": {"type": "string",
                          "description": "额外的画面要求：写场景/内容约束，不要写机位角度（角度用上面的数值参数）"},
            },
            "required": ["image"],
        },
    },
}


def _agent_video_caps():
    
    models = _video_all_models()
    all_limits = dict(MODEL_LIMITS)
    for _vent in _video_provider_catalog():
        all_limits.update(_vent.get("limits") or {})
    model = (_agent_pinned_model("video", models)
             or (models or [])[0]
             or (_provider.get("video_models") or ["agnes-video-2.5-flash"])[0])
    return model, (all_limits.get(model) or {})


def _agent_capability_manifest():
    


    _imodels = _img_all_models()
    _imodel = _agent_pinned_model("image", _imodels) or (_imodels[0] if _imodels else "")
    _ip = _img_provider_of_model(_imodel) if _imodel else _img_provider_now()
    _icap = (_imgen.CAPS.get(_imodel) or {}) if _imodel else {}
    _parts = []
    if _icap.get("tiers"):
        _parts.append("档位 %s" % "/".join(_icap["tiers"]))
    if _icap.get("max_ref_images") is not None:
        _parts.append("参考图≤%s" % _icap["max_ref_images"])
    _modes = [x for x, ok in (("文生图", _icap.get("can_t2i")),
                              ("图生图", _icap.get("can_edit"))) if ok]
    if _modes:
        _parts.append("可" + "与".join(_modes))
    if _icap.get("seed"):
        _parts.append("支持 seed")
    _ihint = "；".join(_parts) if _parts else "档位、画幅与参考图张数见当前界面选项"


    _vp_state = _video_provider_state()
    _vmodel, _vlim = _agent_video_caps()
    _vhint = (_vlim or {}).get("note") or "时长、分辨率与参考素材上限见当前界面选项"

    _vprov_key = _video_provider_of(_vmodel) or _vp_state.get("winner") or ""
    _vprov_label = next((e.get("label") for e in _video_provider_catalog()
                         if e.get("key") == _vprov_key), _vp_state.get("label") or _vprov_key)


    _tmodels = _tts_all_models()
    _tmodel = _tmodels[0] if _tmodels else ""
    _tp = _tts_provider_of_model(_tmodel) if _tmodel else _tts_provider_now()
    _ahint = _ttsmodels.agent_hint_for(_tmodel, _tp)



    _amode_lines = []
    for _m in _tmodels:
        _c = (_ttsmodels.caps_for(_m, _tts_provider_of_model(_m) or _tp) or {})
        if _c.get("design"):
            _amt = "音色描述写 voice_desc（→%s，决定音色）" % (
                (_c["design"] or {}).get("field") or "design")
        elif (_c.get("preset") or {}).get("mode") == "list":
            _amt = "从 preset_voice 挑预置音色"
        elif (_c.get("ref") or {}).get("mode"):
            _amt = "用参考音频复刻音色"
        else:
            _amt = "音色随模型默认，不要填 voice_desc"
        _amode_lines.append("%s=%s" % (_m, _amt))
    if len(_amode_lines) > 1:
        _ahint += "；本家模型音色口径：" + "；".join(_amode_lines)

    return ("【本轮生效的生成能力】\n"
            "· 图像：%s / %s —— %s\n"
            "· 视频：%s / %s —— %s\n"
            "· 音频：%s / %s —— %s"
            % (_imgen.IMAGE_PROVIDER_LABELS.get(_ip, _ip), _imodel or "当前模型", _ihint,
               _vprov_label or _vp_state.get("winner") or "当前家",
               _vmodel or "当前模型", _vhint,
               _ttsmodels.TTS_PROVIDER_LABELS.get(_tp, _tp), _tmodel or "当前模型", _ahint))


def _agent_tools():
    
    tools = json.loads(json.dumps(AGENT_TOOLS, ensure_ascii=False))


    _img_all = _img_all_models()
    _pinned_img = _agent_pinned_model("image", _img_all)
    if _pinned_img:
        sizes, ratios = _img_sizes_for_model(_pinned_img), _img_ratios_for_model(_pinned_img)
    else:
        sizes, ratios = _img_sizes_for_agent(), _img_ratios_for_agent()
    for t in tools:
        fn = t.get("function") or {}
        if fn.get("name") == "generate_image":
            props = ((fn.get("parameters") or {}).get("properties")) or {}
            if isinstance(props.get("size"), dict):
                props["size"]["enum"] = sizes
                props["size"]["description"] = "分辨率，可选值随当前图像模型变化"
            if isinstance(props.get("ratio"), dict):
                props["ratio"]["enum"] = ratios





            if any(_e.get("key") == "ms" for _e in _img_catalog()):
                props["lora"] = {
                    "type": "boolean",
                    "description": "是否叠加魔搭设置页配置的 LoRA。默认且通常应为 false——除非用户本轮明确要求用 LoRA / 叠加 LoRA，否则一律不传或传 false，不要主动开启。"
                }
        if fn.get("name") == "generate_video":

            _vmodel, _vlim = _agent_video_caps()
            _lo, _hi = int(_vlim.get("min_seconds") or 4), int(_vlim.get("max_seconds") or 12)
            vprops = ((fn.get("parameters") or {}).get("properties")) or {}
            if isinstance(vprops.get("seconds"), dict):
                vprops["seconds"]["enum"] = [str(s) for s in range(_lo, _hi + 1)]
                vprops["seconds"]["description"] = "时长（秒），可选值与缺省随当前视频模型变化"
            if isinstance(vprops.get("size"), dict) and _vlim.get("sizes"):
                vprops["size"]["enum"] = list(_vlim["sizes"])


            _vcap_img, _vcap_aud = int(_vlim.get("max_images") or 5), int(_vlim.get("max_audios") or 0)
            _vcap_vid = int(_vlim["max_videos"]) if _vlim.get("max_videos") is not None \
                else (1 if _vlim.get("allow_video") else 0)
            for _k, _cap in (("images", _vcap_img), ("audios", _vcap_aud), ("videos", _vcap_vid)):
                if isinstance(vprops.get(_k), dict) and isinstance(vprops[_k].get("items"), dict):
                    vprops[_k]["maxItems"] = _cap
        if fn.get("name") in ("generate_audio", "generate_longvideo_audio"):



            _tmodels = _tts_all_models()
            _t0 = _tmodels[0] if _tmodels else ""
            _tprov = _tts_provider_of_model(_t0) if _t0 else _tts_provider_now()
            _tcaps = (_ttsmodels.caps_for(_t0, _tprov) if _t0 else {}) or {}
            aprops = ((fn.get("parameters") or {}).get("properties")) or {}
            if isinstance(aprops.get("model"), dict):
                aprops["model"]["enum"] = _tmodels
                if _t0:
                    aprops["model"]["description"] = "音频模型 id，可选值见 enum，缺省当前生效模型"





            _design_models = [m for m in _tmodels
                              if ((_ttsmodels.caps_for(m, _tts_provider_of_model(m) or _tprov)
                                   or {}).get("design"))]

            _voice_props = aprops
            if "voice_desc" not in _voice_props:
                _items0 = ((aprops.get("audios") or {}).get("items")) or {}
                _voice_props = ((_items0.get("properties")) or {}) or _voice_props
            if isinstance(_voice_props.get("voice_desc"), dict):
                if _design_models:
                    _vd = ("音色描述文字（年龄/性别/质感等）。本家支持文字造音色的模型：%s。"
                           "要自定义音色就填这里并选对应 model；不指定 model 时系统会按此描述自动选。"
                           % "、".join(_design_models))
                else:
                    _vd = "音色描述。当前音频服务商不支持该参数（音色由 text 括号写法或预置音色决定），不要填。"
                _voice_props["voice_desc"]["description"] = _vd
            _preset = (_tcaps.get("preset") or {})
            if _preset.get("mode") == "list" and isinstance(aprops.get("preset_voice"), dict):
                _pvs = [v.get("id") for v in (_preset.get("voices") or []) if v.get("id")]
                if _pvs:
                    aprops["preset_voice"]["enum"] = _pvs
                else:
                    aprops.pop("preset_voice", None)
            else:
                aprops.pop("preset_voice", None)
            _sp = _tcaps.get("speed")
            if _sp and isinstance(aprops.get("speed"), dict):
                _opts = _sp.get("options") or []
                aprops["speed"]["enum"] = list(_opts) if _opts else []
                aprops["speed"]["description"] = "语速，可选值见 enum"
            else:
                aprops.pop("speed", None)



            _ref_props = aprops
            if "reference_audios" not in _ref_props:
                _items = ((aprops.get("audios") or {}).get("items")) or {}
                _ref_props = ((_items.get("properties")) or {}) or _ref_props
            _max_refs = int(((_tcaps.get("ref") or {}).get("maxRefs")) or 0)
            if _max_refs > 1:
                if isinstance(_ref_props.get("reference_audios"), dict):
                    _ref_props["reference_audios"]["maxItems"] = _max_refs
                    _ref_props["reference_audios"]["description"] = (
                        "多条参考音频站内 URL，按引用顺序排列，最多 %d 条" % _max_refs)
            else:
                _ref_props.pop("reference_audios", None)



    if _multi_angle_available():
        _ma = json.loads(json.dumps(MULTI_ANGLE_TOOL, ensure_ascii=False))
        _maprops = ((_ma.get("function") or {}).get("parameters") or {}).get("properties") or {}
        if isinstance(_maprops.get("ratio"), dict):
            _maprops["ratio"]["enum"] = ratios




        if any(_e.get("key") == "ms" for _e in _img_catalog()):
            _maprops["lora"] = {
                "type": "boolean",
                "description": "是否叠加魔搭设置页配置的 LoRA。默认且通常应为 false——除非用户本轮明确要求用 LoRA / 叠加 LoRA，否则一律不传或传 false，不要主动开启。"
            }
        tools.append(_ma)


    if _video_provider_state().get("winner") != "comfyui":
        tools = [t for t in tools
                 if (t.get("function") or {}).get("name") != "optimize_h3_prompt"]



    for _t in tools:
        _fn = _t.get("function") or {}
        if _fn.get("name") in AGENT_CONFIRM_TOOLS:
            _props = _fn.setdefault("parameters", {}).setdefault("properties", {})
            if isinstance(_props, dict):
                _props[_AGENT_REDO_FIELD] = {
                    "type": "string",
                    "description": ("本回合已提交过本工具时必填：一句话说明这次为什么重做"
                                    "（例如：补 3 张失败的素材）。本回合首次调用不要填。"),
                }






    def _drop_empty_enum(o):
        if isinstance(o, dict):
            if o.get("enum") == []:
                del o["enum"]
            for _v in list(o.values()):
                _drop_empty_enum(_v)
        elif isinstance(o, list):
            for _v in o:
                _drop_empty_enum(_v)
    _drop_empty_enum(tools)
    return tools


def _angle_dest(n):
    
    if n > 100:
        return "到后方"
    if n >= 80:
        return "到侧面"
    return ""


def _angle_prompt(args):
    
    a = args or {}

    def _num(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return 0.0

    h, v = _num(a.get("horizontal")), _num(a.get("vertical"))
    shot = str(a.get("shot") or "").strip().lower()

    parts = []


    h = float(h) % 360.0



    if 0 < h <= 180:
        n = int(round(h))
        parts.append("将镜头向右转%d度%s" % (n, _angle_dest(n)))
    elif h > 180:
        n = int(round(360 - h))
        parts.append("将镜头向左转%d度%s" % (n, _angle_dest(n)))


    if abs(v) >= 1:
        if v > 0:
            parts.append("从上方%d度俯拍" % int(round(v)))
        else:
            parts.append("从下方%d度仰拍" % int(round(-v)))
    if shot == "closeup":
        parts.append("将镜头转为特写镜头")
    elif shot == "wide":
        parts.append("将镜头转为广角镜头")
    if not parts:
        return "", "没给出任何机位变化：horizontal / vertical 至少给一个非 0 的值，或给 shot=closeup|wide。"
    out = "，".join(parts)


    extra = str(a.get("extra") or "").strip()
    if extra:
        out += " " + extra
    return out, ""



















MS_ANGLE_MODEL = "Qwen/Qwen-Image-2.1"


def _multi_angle_available():
    


    for k in _imgen.IMAGE_PROVIDER_ORDER:
        src = _IMG_PROV_SRC.get(k, {})
        caps = src.get("caps")
        if not caps:

            if k == "agnes" and _cfg_key():
                return True
            continue
        try:
            if any(caps(m).get("can_edit") for m in (src["models"]() or [])):
                return True
        except Exception:
            continue
    return False


def _multi_angle_model():
    


    _order = [_img_provider_now()] + [k for k in _imgen.IMAGE_PROVIDER_ORDER
                                      if k != _img_provider_now()]
    for prov in _order:
        if prov == "agnes":
            continue
        src = _IMG_PROV_SRC.get(prov) or {}
        models, caps = src.get("models"), src.get("caps")
        if not models or not caps:
            continue
        models = models() or []
        if prov == "ms" and MS_ANGLE_MODEL in models:
            return MS_ANGLE_MODEL
        for m in models:
            if caps(m).get("can_edit"):
                return m
    return ""


def _multi_angle_submit(args, session_id, local_tid=None):
    
    if not _multi_angle_available():
        return {"kind": "error",
                "error": "当前生图服务商下没有可用于「带参考图的编辑」的模型，无法换机位。"
                         "请在「服务商设置」里补充合适的可编辑模型，或切换到有编辑能力的服务商。"}, False
    img = str(args.get("image") or "").strip()
    if not img:
        return {"kind": "error", "error": "generate_multi_angle 需要 image（要改机位的那张图的 URL）。"}, False

    prompt, err = _angle_prompt(args)
    if err:
        return {"kind": "error", "error": err}, False

    model = _multi_angle_model()





    payload = {
        "prompt": prompt,
        "images": [img],
        "sessionId": session_id,

        "_parent_run_id": local_tid,
    }
    if model:
        payload["model"] = model
    if args.get("ratio"):
        payload["ratio"] = args["ratio"]




    if model and _img_provider_of_model(model) == "ms":
        payload["lora"] = bool(args.get("lora"))
    body, code = _submit_image_task(payload)
    if code != 200:
        return {"kind": "image", "error": body.get("error") or "换机位提交失败", "code": code}, False

    return {"kind": "image",
            "task_id": body.get("task_id"),
            "status": body.get("status"),
            "prompt": prompt,
            "size": body.get("size") or payload.get("size"),
            "ratio": payload.get("ratio")}, True


AGENT_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "read_screenplay_rules",
            "description": "写故事大纲 / 分场剧本 / 列素材清单 / 拆分镜表 / 拼生图提示词之前必须先调用，读取该阶段的完整创作规则原文并严格按其执行。"
                           "第1步写大纲传 story_idea；第2步写分场剧本传 story_script；第3步抽素材清单传 assets；"
                           "第4步把剧本拆成六列分镜表传 script_chunk；第5步把清单拼成生图表传 story_ref_gen。"
                           "只用于这五步；调用后本轮为纯文本产出，不得再调用任何生成、素材或建草稿工具。",
            "parameters": {
                "type": "object",
                "properties": {
                    "stage": {"type": "string",
                              "enum": ["story_idea", "story_script", "assets", "script_chunk", "story_ref_gen"],
                              "description": "本轮阶段：第1步写故事大纲=story_idea，第2步写分场剧本=story_script，"
                                             "第3步抽角色/场景/道具素材清单=assets，"
                                             "第4步把剧本拆成六列分镜表=script_chunk，"
                                             "第5步按规格拼生图提示词=story_ref_gen"}
                },
                "required": ["stage"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "confirm_step",
            "description": "长视频八步里，用户明确说「可以 / 确认 / 没问题」后，立刻调用本工具把这一步刚确认的产物原文固化下来："
                           "第1步大纲=outline、第2步剧本=script、第3步素材清单=assets、第4步分镜表=storyboard、第5步生图表=refgen。"
                           "只需传 step，原文由后端自动从刚才那轮产物保存，严禁自己复述、改写或精简内容。"
                           "固化后即使对话变长、早期内容被省略，回退修改和最后提交都以这份原文为准，不会丢失或走样。"
                           "只在用户明确点头后调用，未确认不要调用；同一步重新确认会覆盖为最新版本。",
            "parameters": {
                "type": "object",
                "properties": {
                    "step": {"type": "string",
                             "enum": ["outline", "script", "assets", "storyboard", "refgen"],
                             "description": "被确认的步骤：第1步大纲=outline，第2步剧本=script，第3步素材清单=assets，第4步分镜表=storyboard，第5步生图表=refgen"}
                },
                "required": ["step"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "generate_video",
            "description": "根据提示词生成一段视频，返回可引用的视频素材。用于「生成视频 / 做一段短片 / 出片」这类需求。"
                           "生成模式、时长、分辨率、画幅，以及参考图/音频/视频与首尾帧是否可用、各多少条，"
                           "随当前视频模型变化，按本轮注入的能力说明填写。",
            "parameters": {
                "type": "object",
                "properties": {
                    "prompt": {"type": "string", "description": "扩写后的具体画面描述"},
                    "mode": {"type": "string", "enum": ["text", "reference", "keyframe"], "description": "生成模式（可选值随当前视频模型变化）"},
                    "seconds": {"type": "string", "enum": ["4", "5", "6", "7", "8", "9", "10", "11", "12"], "description": "时长（秒），可选值与缺省随当前视频模型变化"},
                    "size": {"type": "string", "enum": ["720P", "1080P", "1K", "2K"], "description": "分辨率（可选值随当前视频模型变化）"},
                    "aspect_ratio": {"type": "string", "enum": ["16:9", "9:16", "1:1", "4:3", "3:4", "21:9"], "description": "画幅（可选值随当前视频模型变化）"},
                    "images": {"type": "array", "items": {"type": "string"}, "description": "参考图 URL（是否支持及条数上限见本轮能力说明）"},
                    "audios": {"type": "array", "items": {"type": "string"}, "description": "参考音频 URL（是否支持及条数上限见本轮能力说明）"},
                    "videos": {"type": "array", "items": {"type": "string"}, "description": "参考视频 URL（是否支持及条数上限见本轮能力说明）"},
                    "first_frame": {"type": "string", "description": "首帧图 URL（是否支持见本轮能力说明）"},
                    "last_frame": {"type": "string", "description": "尾帧图 URL（是否支持见本轮能力说明）"}
                },
                "required": ["prompt"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "optimize_h3_prompt",
            "description": "（仅当当前视频模型是 MiniMax H3 时调用）把用户的需求提示词优化为 H3 官方格式。"
                           "在调用 generate_video 之前必须先调用本工具：把用户原始需求（可含 <Picture N>/<Audio N>/<Video N> 编号）传进 prompt，"
                           "本工具返回优化后的提示词。**返回结果会自动用于随后的 generate_video**（无需你再手工回填）；"
                           "全文由结果卡片直接展示给用户——调用后正文只做简短确认（如「已按 H3 格式优化，可以开始生成」），"
                           "**不要在正文里手写、复述或改写同一份内容**，避免与卡片重复且两份不一致；"
                           "若当前视频模型不是 H3（Agnes / 方舟），不要调用本工具。"
                           "mode 按「有没有真的素材」填，必须与随后 generate_video 的 mode 一致："
                           "materials 里有实际参考图/音频/视频 → mode=reference；"
                           "只有首帧/尾帧 → mode=keyframe（图放 first_frame/last_frame，materials 留空）；"
                           "没有实际素材 → mode=text。"
                           "**提示词正文里的 <Picture N>/<Audio N> 只是分镜稿占位标签，不代表有素材，不要据此填 reference**；"
                           "只按 materials 数组是否真有条目判断。",
            "parameters": {
                "type": "object",
                "properties": {
                    "prompt": {"type": "string", "description": "待优化的提示词（用户原始需求，尽量具体；可含素材编号）"},
                    "materials": {"type": "array", "items": {"type": "object"},
                                  "description": "可选：参考素材清单（每项含 kind/image/idx/label/url），用于附真图优化；助手通常留空"},
                    "mode": {"type": "string", "enum": ["text", "reference", "keyframe"],
                             "description": "生成模式，必须与随后 generate_video 的 mode 一致：reference=带参考素材、keyframe=首/尾帧、text=纯文字"}
                },
                "required": ["prompt"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "generate_image",
            "description": "根据提示词生成一张图片，返回可引用的图片素材。用于「画一张图 / 生成图片 / 出素材图」这类需求。"
                           "不用于长视频流程中的素材修改——长视频素材必须用 generate_longvideo_assets 生成或重绘。"
                           "分辨率、画幅、参考图张数随当前图像模型变化，按本轮注入的能力说明填写。",
            "parameters": {
                "type": "object",
                "properties": {
                    "prompt": {"type": "string", "description": "扩写后的画面描述"},
                    "size": {"type": "string", "enum": ["1K", "2K", "3K", "4K"], "description": "分辨率（可选值随当前图像模型变化）"},
                    "ratio": {"type": "string", "enum": ["1:1", "3:4", "4:3", "16:9", "9:16", "2:3", "3:2", "21:9"], "description": "画幅（可选值随当前图像模型变化）"},
                    "images": {"type": "array", "items": {"type": "string"}, "description": "参考图 URL（图生图；张数上限见本轮能力说明）"}
                },
                "required": ["prompt"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "generate_audio",
            "description": "根据文本生成一段语音，返回可直接引用的音频素材。"
                           "当分镜或剧本需要人物说话、旁白解说、演唱，或多角色对话、带场景环境音的音频时调用；"
                           "text 只填要念的正文与场景描述，不带角色名标记以外的动作描述。"
                           "本工具生成普通音频素材；长视频分镜里的角色声线必须用 generate_longvideo_audio，两者不可混用。"
                           "语气/情绪通过 tags 参数传，写法是把标签用括号括起来：`()`、`（）`、`[]` 三种写法任选，对任何标签通用，"
                           "如 `(压着火气)`、`（东北话）`、`[叹气]`；裸词不生效，只给裸词时工具会补括号。"
                           "标签不必照抄词表，可按角色气质自由描述（如「疲惫但强撑」）。"
                           "音色来源、可填参数，以及当前模型对 tags 的具体支持情况，全部按本轮注入的能力说明填写，不要凭经验猜参数。",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "要朗读的正文（只给正文，不带角色名和动作描述）；next 音色描述也写这里，须用括号括起来"},
                    "model": {"type": "string", "enum": [], "description": "音频模型 id，可选值见 enum，缺省当前生效模型"},
                    "voice_id": {"type": "string", "description": "音色库里的音色 id"},
                    "reference_audio": {"type": "string", "description": "参考音频站内 URL（单条）"},
                    "reference_audios": {"type": "array", "items": {"type": "string"},
                                         "description": "多条参考音频站内 URL，按引用顺序排列；"
                                                        "条数上限见本轮能力说明，仅声明多参考的模型支持"},
                    "preset_voice": {"type": "string", "enum": [], "description": "厂商预置音色 id，可选值见 enum"},
                    "voice_desc": {"type": "string", "description": "音色描述文字（年龄/性别/质感等）"},
                    "tags": {"type": "array", "items": {"type": "string"},
                             "description": "语气/风格标签；括号语法 `()`/`（）`/`[]`，裸词不生效；具体支持情况见本轮能力说明"},
                    "speed": {"type": "number", "enum": [], "description": "语速，可选值见 enum"}
                },
                "required": ["text"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "generate_longvideo_assets",
            "description": "（长视频流程第6步：须先与用户确认第5步的生图表）根据素材清单逐张生成素材图，并返回每张图的 URL 预览。**本工具只生图、不建任务**。生成后把图片展示给用户，等用户确认无误，再用 submit_longvideo_job 提交建草稿。支持局部修改：清单中已带 url 的项会被保留、不会重复生成；需要重绘的项保留 label/kind/prompt 但不带 url。用户要求修改某张素材时，必须继续调用本工具，严禁用 generate_image 处理长视频素材。",
            "parameters": {
                "type": "object",
                "properties": {
                    "assets": {
                        "type": "array",
                        "description": "素材清单（角色 / 场景 / 道具），每项生成一张图。",
                        "items": {
                            "type": "object",
                            "properties": {
                                "label": {"type": "string", "description": "素材名（角色名 / 场景名 / 道具名），须与脚本称呼一致"},
                                "kind": {"type": "string", "enum": ["character", "scene", "prop"], "description": "素材类型"},
                                "prompt": {"type": "string", "description": "生成该素材图的画面描述（扩写后的具体画面）"},
                                "owner": {"type": "string", "description": "归属角色 label（kind=character 时填，用于绑定声线）"},
                                "posture": {"type": "string", "description": "可选：姿态 / 外观描述"},
                                "size": {"type": "string", "description": "可选分辨率"},
                                "ratio": {"type": "string", "description": "可选画幅"},
                                "base_label": {"type": "string", "description": "仅变体项填：该变体所属主体在剧本里的素材名（与主体项的 label 完全一致）。工具会先出主体图，再把主体图作为参考图传给本项；主体项与无主体归属的项不填。不要用它改写 label。"},
                                "images": {"type": "array", "items": {"type": "string"}, "description": "可选参考图 URL（图生图）"}
                            },
                            "required": ["label", "kind", "prompt"]
                        }
                    }
                },
                "required": ["assets"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "generate_longvideo_audio",
            "description": (
                "（长视频流程第7步：须用户先看第6步素材图确认）为长视频草稿中的角色生成声线音频（配音），"
                "并返回每段音频的 URL 预览。本工具只生音频、不建任务。生成后把音频展示给用户，"
                "等用户确认无误，再用 submit_longvideo_job 一并提交。"
                "支持按角色绑定（owner）：声线会自动对到分镜中对应角色，无需在提示词里手写字面音。"
                "支持局部重生成：清单中已带 url 的项会保留、不重复生成；需重做的项保留 owner/text 及原音色参数但不带 url。"
                "用户要求修改某条声线时，必须继续调用本工具，严禁用 generate_audio 处理长视频声线素材"
                "（那样音频不会进入长视频素材清单、分镜也无法绑定角色）。"
                "语气标签格式同 generate_audio（括号语法，裸词不生效）；音色来源、可填参数与 tags 支持情况按本轮能力说明填写，"
                "不同角色必须各用自己那条音色描述，不得共用或省略。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "audios": {
                        "type": "array",
                        "description": "声线清单，每项生成一段音频，可绑定角色。",
                        "items": {
                            "type": "object",
                            "properties": {
                                "owner": {"type": "string", "description": "归属角色 label（须与素材清单里的角色 label 一致，用于分镜自动绑定声线）"},
                                "label": {"type": "string", "description": "声线名（可选，如「三花猫声音」；不填默认用 owner）"},
                                "text": {"type": "string", "description": "该角色的台词 / 旁白文本（只给正文，不带角色名和动作描述）"},
                                "preset_voice": {"type": "string", "enum": [], "description": "厂商预置音色 id，可选值见 enum"},
                                "voice_id": {"type": "string", "description": "音色库里的音色 id"},
                                "reference_audio": {"type": "string", "description": "参考音频站内 URL（单条）"},
                                "reference_audios": {"type": "array", "items": {"type": "string"},
                                                     "description": "多条参考音频站内 URL，按引用顺序排列；"
                                                                    "条数上限见本轮能力说明，仅声明多参考的模型支持"},
                                "voice_desc": {"type": "string", "description": "音色描述文字，填第3步素材清单该角色条目下「音色描述」的原文；不同角色必须各用自己那条，不得共用或省略；如何消费见本轮能力说明"},
                                "model": {"type": "string", "enum": [], "description": "音频模型 id，可选值见 enum，缺省当前生效模型"},
                                "tags": {"type": "array", "items": {"type": "string"}, "description": "语气/风格标签；括号语法 `()`/`（）`/`[]`，裸词不生效；是否支持见本轮能力说明"},
                                "speed": {"type": "number", "enum": [], "description": "语速，可选值见 enum"}
                            },
                            "required": ["owner", "text"]
                        }
                    }
                },
                "required": ["audios"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "submit_longvideo_job",
            "description": "（长视频流程第8步：须用户先看素材图确认）把第4步用户确认的六列分镜表 + 已生成的素材图（每项带 url）落成一个长视频草稿任务。用于用户确认素材无误后提交。返回任务 job_id，用户可在长视频工作台继续（点智能分镜接生成，工作台会在分镜表基础上二次提取优化分镜）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "script": {"type": "string", "description": "第4步用户确认的分镜表原文（六列 Markdown 表），不是第2步的剧本原文；这就是长视频工作台脚本框里的内容。可空，由用户在长视频侧补全。"},
                    "name": {"type": "string", "description": "长视频任务名称：剧本有名称（第1/2步的剧名、剧本标题）就原样用剧本名称；没有名称就用一句与剧本内容相关的简短概述（不超过 20 字）命名。禁止使用时间、日期、「任务」「未命名」等占位名，这个名称会显示在长视频工作台的任务列表和会话气泡里。"},
                    "job_id": {"type": "string", "description": "可选：已有草稿任务 id，传入则更新该任务（替换素材）而非新建。"},
                    "assets": {
                        "type": "array",
                        "description": "已生成的素材（每项须带 url，来自 generate_longvideo_assets 的结果）。",
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {"type": "string", "description": "素材唯一文件名（必须原样带回 generate_longvideo_assets 返回的 name 字段，不要改名或省略，否则分镜后图片无法被找到）"},
                                "label": {"type": "string", "description": "素材名"},
                                "kind": {"type": "string", "enum": ["character", "scene", "prop"], "description": "素材类型"},
                                "url": {"type": "string", "description": "素材图 URL（来自 generate_longvideo_assets 的结果）"},
                                "owner": {"type": "string", "description": "归属角色 label"},
                                "posture": {"type": "string", "description": "可选：姿态 / 外观描述"}
                            },
                            "required": ["label", "kind", "url"]
                        }
                    },
                    "audios": {
                        "type": "array",
                        "description": "已生成的声线音频（每项须带 url，来自 generate_longvideo_audio 的结果），按 owner 绑定角色。不需要音频时可省略。",
                        "items": {
                            "type": "object",
                            "properties": {
                                "owner": {"type": "string", "description": "归属角色 label（须与素材清单里的角色 label 一致）"},
                                "label": {"type": "string", "description": "声线名"},
                                "url": {"type": "string", "description": "音频 URL（来自 generate_longvideo_audio 的结果）"}
                            },
                            "required": ["owner", "url"]
                        }
                    }
                },
                "required": ["assets", "name"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "register_assets",
            "description": "把已知 URL 的素材追加登记到已有长视频任务（写 assets，name 与 jobs.assets_json 对齐）。一般补充素材用；多数场景 generate_longvideo_assets + submit_longvideo_job 两步完成即可。",
            "parameters": {
                "type": "object",
                "properties": {
                    "job_id": {"type": "string", "description": "目标草稿任务 id"},
                    "assets": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {"type": "string", "description": "素材名（与 jobs.assets_json 对齐）"},
                                "url": {"type": "string", "description": "素材图 URL"},
                                "label": {"type": "string", "description": "展示名"},
                                "kind": {"type": "string", "enum": ["character", "scene", "prop"]},
                                "owner": {"type": "string"},
                                "posture": {"type": "string"}
                            },
                            "required": ["name", "url", "kind"]
                        }
                    }
                },
                "required": ["job_id", "assets"]
            }
        }
    }
]


def _lv_upsert_assets(con, job_id, assets):
    
    written = []
    for a in (assets or []):
        name = a.get("name")
        url = a.get("url")
        if not name or not url:
            continue
        label = a.get("label") or name
        kind = a.get("kind") or "prop"
        owner = a.get("owner")
        posture = a.get("posture")
        typ = a.get("type") or "image"
        cur = con.execute("SELECT name, origin FROM assets WHERE name=?", (name,)).fetchone()
        origin = a.get("origin") or (cur[1] if cur else "")
        if not origin:
            _n = _assets_store.asset_name_of(url) or ""
            _row = _n and con.execute("SELECT origin FROM assets WHERE name=?", (_n,)).fetchone()
            origin = (_row[0] if _row else "") or _assets_store.ORIGIN_CREATED

        sid = _assets_store.sync_subject(con, owner=owner, kind=kind, label=a.get("label"))
        now = time.time()
        if cur:
            con.execute(
                "UPDATE assets SET label=?,kind=?,owner=?,posture=?,job_id=?,subject_id=?,updated_at=? "
                "WHERE name=?",
                (label, kind, owner, posture, job_id, sid, now, name),
            )
        else:
            con.execute(
                "INSERT INTO assets(name,url,type,label,kind,owner,posture,job_id,created_at,origin,subject_id,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (name, url, typ, label, kind, owner, posture, job_id, now, origin, sid, now),
            )
        written.append(name)
    con.commit()
    return written


def _lv_generate_assets(assets, on_progress=None, on_item=None, session_id=None,
                        local_tid=None, on_start=None, on_inflight=None):
    
    norm, failed = [], []
    _assets = list(assets or [])
    _total = len(_assets)
    if _total == 0:
        return norm, failed

    def _stopped():
        
        return bool(local_tid) and _is_task_canceled(local_tid)



    _prov = _img_provider_now()
    _psrc = _IMG_PROV_SRC.get(_prov, _IMG_PROV_SRC["agnes"])


    _caps = _psrc["caps"]
    _cands = [m for m in _psrc["models"]() if (_caps(m) if _caps else {}).get("can_t2i")] if _caps \
        else list(_psrc["models"]())


    _pinned_img = _agent_pinned_model("image", list(_psrc["models"]() or []))
    _img_model = _pinned_img or (_cands or _psrc["models"]() or [""])[0]






    _label_idx = {}
    for _j, _it in enumerate(_assets):
        if not isinstance(_it, dict):
            continue
        _lb = str(_it.get("label") or "").strip()
        if _lb and _lb not in _label_idx:
            _label_idx[_lb] = _j
    _dep = {}
    for _j, _it in enumerate(_assets):
        if not isinstance(_it, dict):
            continue
        _bl = str(_it.get("base_label") or "").strip()
        _bi = _label_idx.get(_bl) if _bl else None
        if _bi is not None and _bi != _j:
            _dep[_j] = _bi



    _order = []
    for _j in range(_total):
        _chain, _k = [], _j
        while _k is not None and _k not in _order and _k not in _chain:
            _chain.append(_k)
            _k = _dep.get(_k)
        for _x in reversed(_chain):
            if _x not in _order:
                _order.append(_x)
    _resolved = {}
    print(f"[lv-assets] 开始：共 {_total} 项，生效家={_prov}，模型={_img_model}，"
          f"变体接力 {len(_dep)} 项", flush=True)
    for _seq, _i in enumerate(_order):


        if _stopped():
            print(f"[lv-assets] 用户已停止：第 {_seq + 1}/{_total} 项起不再提交（已出图 "
                  f"{len(norm)} 张保留）", flush=True)
            break
        a = _assets[_i]
        label = a.get("label") or ""
        _t0 = time.time()
        print(f"[lv-assets] #{_i} 「{label}」进入循环 has_url={bool(a.get('url'))} "
              f"prompt_len={len(str(a.get('prompt') or ''))}", flush=True)



        if a.get("_resume_stalled"):
            print(f"[lv-assets] #{_i} 「{label}」重启前已提交（同步上游无续查句柄），不重提", flush=True)
            failed.append({"label": label,
                           "error": "服务重启前已提交该素材，但此上游没有可续查的任务号；"
                                    "为避免重复计费未重新提交，请检查上游是否已出图后再决定是否重试"})
            if on_progress:
                try:
                    on_progress(_seq + 1, _total, (label or "?") + "（重启待确认）")
                except Exception:
                    pass
            continue


        if a.get("url"):
            _resolved[_i] = a.get("url")
            norm.append({
                "name": a.get("name") or f"lv_{uuid.uuid4().hex[:10]}_{_safe_name(label or 'asset')}",
                "url": a.get("url"),
                "type": "image",
                "label": label,
                "kind": a.get("kind") or "prop",
                "owner": a.get("owner"),
                "posture": a.get("posture"),
                "created_at": a.get("created_at") or time.time(),

                "origin": _assets_store.ORIGIN_UPLOADED,
            })
            if on_progress:
                try:
                    on_progress(_seq + 1, _total, label or "已有素材")
                except Exception:
                    pass
            if on_item:
                try:
                    on_item(_i, norm[-1], _seq)
                except Exception:
                    pass
            print(f"[lv-assets] #{_i} 复用已有 url，跳过生成", flush=True)
            continue
        prompt = a.get("prompt") or label or ""
        if not prompt:
            failed.append({"label": label, "error": "素材缺少 prompt，无法生图"})
            if on_progress:
                try:
                    on_progress(_seq + 1, _total, (label or "?") + "（缺提示词，已跳过）")
                except Exception:
                    pass
            continue











        if on_start:
            try:
                on_start(_i, _seq)
            except Exception:
                pass
        print(f"[lv-assets] #{_i} 构造 payload …", flush=True)

        _refs = []
        _bi = _dep.get(_i)
        if _bi is not None and _resolved.get(_bi):
            _refs.append(_resolved[_bi])
        for _u in (a.get("images") or []):
            if _u and _u not in _refs:
                _refs.append(_u)
        if _bi is not None and not _resolved.get(_bi):
            print(f"[lv-assets] #{_i} 「{label}」的主体图尚不可用，本项按文生图处理", flush=True)


        _model = _img_model
        if _refs and _caps:
            _ed = [m for m in _psrc["models"]() if (_caps(m) or {}).get("can_edit")]
            if _ed:

                _model = (_pinned_img if _pinned_img in _ed else _ed[0])
        _payload = {"prompt": prompt, "model": _model}
        if _refs:


            _payload["extra_body"] = {"response_format": "url", "image": list(_refs)}




        _kind = str(a.get("kind") or "").strip().lower()
        _ratio = a.get("ratio") or ("1:1" if _kind == "prop" else "16:9")
        _size = a.get("size") or "2K"
        _payload["size"] = _size
        _payload["ratio"] = _ratio






        _user_payload = {k: v for k, v in _payload.items() if k != "extra_body"}
        if _refs:
            _user_payload["images"] = list(_refs)






        if _prov == "ms":
            _payload["lora"] = False
        _upstream = None


        print(f"[lv-assets] #{_i} 译码（{_prov}）… payload keys={sorted(_payload.keys())}", flush=True)
        if _prov == "ark":
            _payload = _arkprov.to_ark_payload(_payload)
            _upstream = "ark"
        elif _prov == "ms":
            _payload = _msprov.to_ms_payload(_payload)
            _upstream = "ms"
        elif _prov == "wan":

            _payload = _wanprov.to_wan_image_payload(_payload)
            _upstream = "wan"
        elif _prov == "comfyui":




            _upstream = "comfyui"
        print(f"[lv-assets] #{_i} 译码完成 upstream={_upstream} model={(_payload or {}).get('model')} "
              f"size={(_payload or {}).get('size')} keys={sorted((_payload or {}).keys())}", flush=True)
        try:








            _attempt = 0
            while True:
                if _stopped():
                    break



                _resume_id = a.get("_resume_task_id")
                if _resume_id and a.get("_resume_upstream") != _upstream:
                    print(f"[lv-assets] #{_i} 续查 task_id 的上游已变（{a.get('_resume_upstream')}"
                          f"→{_upstream}），不复用旧句柄", flush=True)
                    _resume_id = None



                def _on_submitted(_tid, _i=_i, _up=_upstream):
                    if on_inflight:
                        try:
                            on_inflight(_i, _up, _tid)
                        except Exception as e:
                            print(f"[warn] inflight 落库失败（task_id 已拿到，轮询继续）：{e}", flush=True)
                print(f"[lv-assets] #{_i} 提交（第 {_attempt + 1} 次尝试）→ {_upstream or 'agnes'} "
                      f"resume_tid={str(_resume_id)[:12] or '-'}", flush=True)

                ok, urls, err, _ms_tid = _core_mod._submit_image(
                    _payload, _upstream, _resume_id, on_submitted=_on_submitted,
                    local_tid=local_tid)
                print(f"[lv-assets] #{_i} 返回 ok={ok} urls={[str(u)[-24:] for u in (urls or [])][:2]} "
                      f"err={str(err)[:120] if err else ''} ms_tid={str(_ms_tid)[:12]}", flush=True)


                _tries = 0
                while (not ok) and _ms_tid and _tries < 60:
                    if _stopped():

                        err = err or "用户已停止"
                        break
                    time.sleep(3)
                    _tries += 1
                    ok, urls, err, _ms_tid = _core_mod._submit_image(
                        _payload, _upstream, _ms_tid, local_tid=local_tid)
                if ok:
                    break
                if _stopped():
                    break
                _transient = bool(err) and any(
                    k in str(err) for k in ("503", "502", "504", "429", "无可用渠道",
                                            "网络异常", "Timeout", "Connection"))
                if not _transient or _attempt >= 2:
                    break
                _attempt += 1
                time.sleep(3 * _attempt)
        except Exception as e:
            failed.append({"label": a.get("label"), "error": f"生成失败：{type(e).__name__}: {e}"})
            if on_progress:
                try:
                    on_progress(_seq + 1, _total, (label or "?") + "（失败）")
                except Exception:
                    pass
            continue
        if _stopped() and (not ok or not urls):



            print(f"[lv-assets] 已停止：#{_i} 未取得结果，不计入失败", flush=True)
            break
        if not ok or not urls:
            failed.append({"label": a.get("label"), "error": err})
            if on_progress:
                try:
                    on_progress(_seq + 1, _total, (label or "?") + "（失败）")
                except Exception:
                    pass
            continue

        _resolved[_i] = urls[0]
        nm = a.get("name") or f"lv_{uuid.uuid4().hex[:10]}_{_safe_name(a.get('label') or 'asset')}"
        norm.append({
            "name": nm,
            "url": urls[0],
            "type": "image",
            "label": a.get("label") or nm,
            "kind": a.get("kind") or "prop",
            "owner": a.get("owner"),
            "posture": a.get("posture"),
            "created_at": time.time(),

            "origin": _assets_store.ORIGIN_CREATED,
        })





        try:



            _prov_caps = _imgen.caps_for((_payload or {}).get("model") or "",
                                        "ark" if _upstream == "ark" else None)





            _prov_meta = _assets_store.build_provenance(
                payload=_assets_store.fit_payload(_user_payload, _prov_caps, _imgen.param_cap_map()),
                model=(_payload or {}).get("model"),
                ratio=a.get("ratio"))
            _assets_store.register(
                name=nm, url=urls[0], type="image",
                origin=_assets_store.ORIGIN_CREATED,
                origin_view=_assets_store.ORIGIN_VIEW_LONGVIDEO,
                label=a.get("label") or nm,
                kind=a.get("kind") or "prop",
                owner=a.get("owner"), posture=a.get("posture"),
                origin_session=session_id,
                meta=_core_mod._stamp_actual_resolution(_prov_meta, nm),
            )
        except Exception as _reg_e:
            print(f"[warn] 素材图登记失败（不影响生成）: {_reg_e}", flush=True)
        print(f"[lv-assets] #{_i} 「{label}」成功 落库={nm} 耗时 {time.time() - _t0:.1f}s", flush=True)
        if on_item:
            try:
                on_item(_i, norm[-1], _seq)
            except Exception:
                pass


        if on_progress:
            try:
                on_progress(_seq + 1, _total, a.get("label") or nm)
            except Exception:
                pass
    return norm, failed


def _lv_job_name(raw, script=""):
    
    nm = re.sub(r"\s+", " ", (raw or "").strip().strip("《》")).strip()
    _placeholder = (not nm
                    or re.match(r"^(?:任务\s*)?\d{1,2}/\d{1,2}\s+\d{1,2}:\d{2}$", nm)
                    or nm in ("任务", "未命名", "无标题", "新任务", "剧本"))
    if not _placeholder:
        return nm[:60]

    for line in (script or "").splitlines()[:6]:
        s = line.strip().lstrip("#").strip()
        if not s or s.startswith("|") or set(s) <= set("-:| "):
            continue
        m = re.match(r"^场景[^｜|]*[｜|]\s*([^｜|]+?)\s*[｜|]", s)
        cand = m.group(1).strip() if m else re.sub(r"(?:剧本|故事板|分镜表)\s*$", "", s).strip()
        cand = cand.split("(")[0].split("（")[0].strip(" —-·")
        if cand:
            return cand[:20]
        break
    t = time.gmtime(time.time() + 8 * 3600)
    return f"任务 {t.tm_mon}/{t.tm_mday} {t.tm_hour:02d}:{t.tm_min:02d}"


def _lv_submit_job(script, assets_with_url, job_id=None, session_id=None, name=None):
    
    con = _lv_db()
    try:




        for _a in (assets_with_url or []):
            if _a.get("url"):
                continue
            for _k in (_a.get("name"), _a.get("label")):
                if not _k:
                    continue
                _row = con.execute(
                    "SELECT name,url,type FROM assets WHERE (name=? OR label=?) "
                    "ORDER BY (type='image') DESC, (name=?) DESC, id DESC LIMIT 1",
                    (_k, _k, _k)).fetchone()
                if _row and _row["url"]:
                    _a["url"] = _row["url"]
                    if not _a.get("name"):
                        _a["name"] = _row["name"]
                    if not _a.get("type"):
                        _a["type"] = _row["type"] or "image"
                    break
        norm = [a for a in (assets_with_url or []) if a.get("url")]
        failed = [{"label": a.get("label"), "error": "素材缺少 url（未生成成功）"}
                  for a in (assets_with_url or []) if not a.get("url")]
        if not norm:
            return None, None, 0, failed




        for a in norm:
            if a.get("name"):
                continue
            _lb = a.get("label") or "asset"
            _u = (a.get("url") or "").split("?")[0]
            _e = _u.rsplit(".", 1)[-1].lower() if "." in _u else ""
            _ext = ("." + _e) if _e in ("png", "jpg", "jpeg", "webp", "gif") else ""
            a["name"] = f"lv_{uuid.uuid4().hex[:10]}_{_safe_name(_lb)}{_ext}"


        _names = [a.get("name") for a in norm if a.get("name")]
        _type_map = {}
        if _names:
            _rows = con.execute(
                f"SELECT name,type FROM assets WHERE name IN ({','.join('?'*len(_names))})", _names).fetchall()
            _type_map = {r["name"]: r["type"] for r in _rows}
        for a in norm:
            a["type"] = a.get("type") or _type_map.get(a.get("name")) or "image"
        default_name = _lv_job_name(name, script)
        assets_json = json.dumps(norm, ensure_ascii=False)
        existing = job_id and con.execute("SELECT id,name FROM lv_jobs WHERE id=?", (job_id,)).fetchone()
        if existing:

            if existing["name"]:
                default_name = existing["name"]
            con.execute(
                "UPDATE lv_jobs SET script=?, assets_json=?, stage=?, segment_count=?, updated_at=? WHERE id=?",
                (script or "", assets_json, "素材登记", 0, time.time(), job_id),
            )
            if norm:
                con.execute(
                    "DELETE FROM assets WHERE job_id=? AND name NOT IN "
                    "(SELECT json_extract(value,'$.name') FROM json_each(?))",
                    (job_id, assets_json),
                )
        else:
            job_id = uuid.uuid4().hex[:12]
            con.execute(
                "INSERT INTO lv_jobs(id,script,status,stage,segment_count,assets_json,shots_json,gen_params_json,name,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (job_id, script or "", "draft", "素材登记", 0, assets_json, "[]", "{}", default_name, time.time(), time.time()),
            )
        if norm:
            _lv_upsert_assets(con, job_id, norm)


        if job_id and session_id:
            try:
                con.execute("UPDATE lv_jobs SET session_id=? WHERE id=?", (session_id, job_id))
            except Exception as e:
                print(f"[warn] 写入长视频任务的 session_id 失败（不影响建任务）：{e}")
        con.commit()
    finally:
        con.close()
    return job_id, default_name, len(norm), failed


def _lv_generate_audio(audios, on_progress=None, on_item=None, session_id=None, local_tid=None,
                       on_start=None):
    
    norm, failed = [], []
    _audios = list(audios or [])
    _total = len(_audios)
    if _total == 0:
        return norm, failed
    _prov = _tts_provider_now()
    _models = list(_ttsprov.models(_prov) or [])
    print(f"[lv-audio] 开始：共 {_total} 项，生效家={_prov}", flush=True)





    for _seq, a in enumerate(_audios):
        _i = _seq
        _owner = a.get("owner") or ""
        _label = a.get("label") or _owner or ""

        if a.get("url"):
            norm.append({
                "name": a.get("name") or f"tts_out/{uuid.uuid4().hex[:10]}.mp3",
                "url": a.get("url"),
                "type": "audio",
                "label": _label,
                "kind": "audio",
                "owner": _owner,
                "text": a.get("text") or "",
                "spoken": a.get("spoken") or "",
                "model_id": a.get("model_id") or a.get("model") or "",
                "duration": a.get("duration"),
                "voice_desc": a.get("voice_desc") or "",
                "voice_name": a.get("voice_name") or "",
                "tags": a.get("tags") or [],
                "created_at": a.get("created_at") or time.time(),
            })
            if on_progress:
                try:
                    on_progress(_seq + 1, _total, _label or "已有声线")
                except Exception:
                    pass
            if on_item:
                try:
                    on_item(_i, norm[-1])
                except Exception:
                    pass
            continue
        _txt = str(a.get("text") or "").strip()
        if not _txt:
            failed.append({"label": _label, "error": "声线缺少 text（要朗读的文字）"})
            if on_progress:
                try:
                    on_progress(_seq + 1, _total, (_label or "?") + "（缺台词，已跳过）")
                except Exception:
                    pass
            continue
        _mid = str(a.get("model") or "").strip()

        _iprov = _tts_provider_of_model(_mid) if _mid else _prov
        _vdesc = str(a.get("voice_desc") or "").strip()
        _pvoice = str(a.get("preset_voice") or "").strip()
        _vid = str(a.get("voice_id") or "").strip()



        _ref_raw = str(a.get("reference_audio") or "").strip()
        _ref_many = a.get("reference_audios") or []
        if not isinstance(_ref_many, list):
            _ref_many = []
        _ref_many = [str(x).strip() for x in _ref_many if str(x).strip()]
        _ref_list = _ref_many if _ref_many else ([_ref_raw] if _ref_raw else [])



        if not _mid and _vdesc:
            _mid = next((m for m in _models
                         if ((_ttsmodels.caps_for(m, _prov) or {}).get("design"))), _mid)
            if _mid:
                _iprov = _tts_provider_of_model(_mid) or _prov
        try:
            _tmid = _mid or (_models[0] if _models else "")
            _tcaps = (_ttsmodels.caps_for(_tmid, _iprov) if _tmid else {}) or {}
        except Exception:
            _tcaps = {}
        _ref_mode = ((_tcaps.get("ref") or {}).get("mode") if _tcaps else None)



        _has_design = bool(_tcaps.get("design") and _vdesc)
        if _ref_mode == "required" and not (_vid or _ref_list or _pvoice or _has_design):
            failed.append({"label": _label,
                           "error": "该模型需要一种音色来源：voice_id、reference_audio / reference_audios、"
                                    "preset_voice 或 voice_desc 四者之一"})
            continue
        if (_tcaps.get("design") and not _vdesc):
            failed.append({"label": _label, "error": "自定义配音模型必须给 voice_desc"})
            continue
        _max_refs = int(((_tcaps.get("ref") or {}).get("maxRefs")) or 0)
        if _max_refs > 0 and len(_ref_list) > _max_refs:
            failed.append({"label": _label,
                           "error": "当前模型最多 %d 条参考音频，收到 %d 条" % (_max_refs, len(_ref_list))})
            continue
        _ref_path, _ref_data_url, _voice_name = "", "", "系统默认音色"
        _ref_paths, _ref_data_urls = [], []
        if _vid:
            try:
                _vrow = _ttsclient.get_voice_row(_vid)
            except Exception:
                _vrow = None
            if not _vrow:
                failed.append({"label": _label, "error": f"音色不存在：{_vid}"})
                continue
            _ref_path = _vrow.get("audio_path") or ""
            _voice_name = _vrow.get("name") or _voice_name
        elif _ref_list:
            _ref_paths, _ref_data_urls, _ref_err = _agent_ref_audios_payload(_ref_list, _max_refs)
            if _ref_err:
                failed.append({"label": _label, "error": _ref_err})
                continue
            _ref_path = _ref_paths[0] if _ref_paths else ""
            _ref_data_url = _ref_data_urls[0] if _ref_data_urls else ""
            _voice_name = "上传的参考音色"

        if _ref_path and not _ref_data_url:
            try:
                _ref_data_url = _ttsclient.file_to_data_url(_ref_path)
            except Exception:
                pass
        if _ref_data_url and not _ref_data_urls:
            _ref_data_urls = [_ref_data_url]
        _tags = [str(t).strip() for t in (a.get("tags") or []) if str(t).strip()]
        _txt_spoken = _txt
        if _tags:
            _txt_spoken, _bad, _allowed = _apply_tts_tags(_txt, _tags, _tcaps)
            if _bad:
                failed.append({"label": _label,
                               "error": f"当前模型不支持这些标签：{', '.join(_bad)}"})
                continue

        if local_tid and _is_task_canceled(local_tid):
            print(f"[lv-audio] 已按用户要求停止：剩 {_total - _seq} 条声线不再合成", flush=True)
            break


        if on_start:
            try:
                on_start(_i, _seq)
            except Exception:
                pass
        try:
            _c = _ttsclient.synthesize_candidate(
                _txt_spoken, speed=a.get("speed") or 1,
                reference_path=_ref_path,
                reference_data_url=_ref_data_url,
                reference_data_urls=_ref_data_urls,
                model_id=_mid,
                voice_desc=_vdesc, preset_voice=_pvoice,
                optimize_text_preview=False)
        except Exception as _e:
            failed.append({"label": _label, "error": f"音频生成失败：{type(_e).__name__}: {_e}"})
            continue
        try:
            _ttsclient._register_candidates_assets(
                [_c], job={"text": _txt_spoken, "voice_name": _voice_name,
                           "speed": a.get("speed") or 1, "preset_voice": _pvoice,
                           "voice_desc": _vdesc, "model_id": _mid, "tags": _tags, "count": 1,



                           "origin_view": _assets_store.ORIGIN_VIEW_LONGVIDEO})
        except Exception as _e:
            print(f"[warn] 长视频音频登记失败（不影响生成）: {_e}", flush=True)
        norm.append({
            "name": _c.get("path") or f"tts_out/{uuid.uuid4().hex[:10]}.mp3",
            "url": _c.get("url"),
            "type": "audio",
            "label": _label,
            "kind": "audio",
            "owner": _owner,
            "text": _txt,
            "spoken": _c.get("text") or "",
            "model_id": _c.get("model_id") or _mid,
            "duration": _c.get("duration"),
            "voice_desc": _vdesc,
            "voice_name": _voice_name,
            "tags": _tags,
            "created_at": time.time(),
        })
        if on_progress:
            try:
                on_progress(_seq + 1, _total, _label or "声线")
            except Exception:
                pass
        if on_item:
            try:
                on_item(_i, norm[-1])
            except Exception:
                pass
    return norm, failed


def _agent_tool_events(name, args, session_id, holder, on_item=None, local_tid=None,
                       on_start=None, on_inflight=None):
    
    q = _queue.Queue()


    _idle_hint = {
        "generate_longvideo_assets": "已提交素材生成，等待上游",
        "generate_audio": "已提交音频生成，等待上游",
        "submit_longvideo_job": "已提交视频任务，等待上游",
        "optimize_h3_prompt": "已提交提示词优化，等待上游",
    }.get(name, "已提交，等待上游")

    def _work():
        try:
            item, _ok = _agent_run_tool(
                name, args, session_id,
                on_progress=lambda done, total, label: q.put(("p", (done, total, label))),
                on_item=on_item,
                on_start=(lambda i, seq: q.put(("s", (i, seq)))) if on_start else None,
                on_inflight=on_inflight,
                on_delta=lambda inc: q.put(("d", inc)),
                local_tid=local_tid,
            )
            q.put(("r", item))
        except Exception as e:
            q.put(("e", f"{type(e).__name__}: {e}"))

    _threading.Thread(target=_work, daemon=True).start()




    while True:
        try:
            kind, payload = q.get(timeout=2.0)
        except _queue.Empty:



            yield {"type": "tool_progress", "text": _idle_hint, "keepalive": True}
            continue
        if kind == "p":
            done, total, label = payload
            txt = "正在生成素材 %d/%d" % (done, total) + ((" · " + label) if label else "")
            yield {"type": "tool_progress", "done": done, "total": total,
                   "label": label, "text": txt}
            continue
        if kind == "s":


            i, seq = payload
            yield {"type": "item_start", "index": i, "seq": seq}
            continue
        if kind == "d":

            yield {"type": "h3_delta", "text": payload}
            continue
        if kind == "e":
            holder["error"] = "%s失败：%s" % (_tool_label(name, "error"), payload)
        else:
            holder["item"] = payload
        return


def _agent_confirm_source(session_id):
    

    try:
        hist, _ = _runst.turn_history(session_id)
    except Exception:
        hist = []
    hist = hist or []
    last_u = next((i for i in range(len(hist) - 1, -1, -1)
                   if isinstance(hist[i], dict) and hist[i].get("role") == "user"), -1)
    for h in reversed(hist[:last_u] if last_u >= 0 else []):
        if not isinstance(h, dict) or h.get("role") != "assistant":
            continue
        c = str(h.get("content") or "").strip()
        if c and not c.startswith("[系统记录]"):
            return c, "backend"


    try:
        sessions = _load_agent_sessions().get("sessions") or []
    except Exception:
        sessions = []
    sess = next((s for s in sessions if isinstance(s, dict) and s.get("id") == session_id), None)
    msgs = (sess.get("messages") or []) if sess else []

    last_u = -1
    for i, m in enumerate(msgs):
        if isinstance(m, dict) and m.get("type") == "user":
            last_u = i
    for m in reversed(msgs[:last_u] if last_u >= 0 else []):
        if not isinstance(m, dict) or m.get("type") != "bot" or m.get("error"):
            continue
        c = str(m.get("text") or "").strip()
        if c and not c.startswith("[系统记录]"):
            return c, "session"
    return "", ""


def _agent_run_tool(name, args, session_id, on_progress=None, on_item=None, on_delta=None,
                    local_tid=None, on_start=None, on_inflight=None):
    
    def _st():
        
        return bool(local_tid) and _is_task_canceled(local_tid)

    def _canceled_item(what):
        return {"kind": "canceled", "tool": name,
                "error": "已按你的要求停止：%s未提交（未产生费用）" % what}, False

    if name == "generate_video":
        if _st():
            return _canceled_item("本次视频生成")
        payload = {
            "prompt": args.get("prompt") or "",
            "mode": args.get("mode") or "text",
            "seconds": args.get("seconds"),
            "size": args.get("size"),
            "aspect_ratio": args.get("aspect_ratio"),
            "images": args.get("images") or [],
            "audios": args.get("audios") or [],
            "videos": args.get("videos") or [],
            "first_frame": args.get("first_frame"),
            "last_frame": args.get("last_frame"),
            "sessionId": session_id,



            "origin_view": _assets_store.ORIGIN_VIEW_ASSISTANT,

            "model": _agent_video_caps()[0],
        }
        body, code = _submit_video(payload)
        if code == 200:



            _vid = body.get("video_id")
            if local_tid and _vid:
                try:
                    _st_row = _runst.get(local_tid) or {}
                    _vs = list(((_st_row.get("state") or {}).get("videos")) or [])
                    _vs.append({"video_id": _vid, "rid": body.get("rid"),
                                "model": payload.get("model") or "",
                                "upstream": body.get("upstream") or ""})
                    _runst.merge_state(local_tid, videos=_vs)
                except Exception as _e:
                    print(f"[warn] 记录回合视频任务失败（不影响生成）：{_e}", flush=True)
            return {
                "kind": "video",
                "video_id": body.get("video_id"),
                "rid": body.get("rid"),
                "prompt": payload["prompt"],
                "mode": payload["mode"],
                "seconds": payload.get("seconds") or "5",
                "aspect_ratio": payload.get("aspect_ratio"),
                "size": payload.get("size"),
            }, True
        return {"kind": "video", "error": body.get("error"), "code": code}, False

    if name == "optimize_h3_prompt":


        _op = str(args.get("prompt") or "").strip()
        _om = args.get("materials") or []
        _omode = args.get("mode")
        if not _op:
            return {"kind": "error", "error": "optimize_h3_prompt 需要 prompt（待优化的提示词）"}, False
        try:



            _ocontent, _oerr = (_h3_optimize_stream(_op, _om, on_delta, mode=_omode)
                                if on_delta is not None
                                else _h3_optimize_core(_op, _om, mode=_omode))
        except Exception as _e:
            return {"kind": "error", "error": "H3 提示词优化失败：%s" % _e}, False
        if _oerr:
            return {"kind": "error", "error": _oerr}, False
        return {"kind": "h3_optimize", "text": _ocontent, "prompt": _op}, True

    if name == "generate_image":
        if _st():
            return _canceled_item("本次生图")
        payload = {
            "prompt": args.get("prompt") or "",
            "size": args.get("size"),
            "ratio": args.get("ratio"),
            "images": args.get("images") or [],
            "sessionId": session_id,

            "origin_view": _assets_store.ORIGIN_VIEW_ASSISTANT,


            "_parent_run_id": local_tid,
        }


        _pim = _agent_pinned_model("image", _img_all_models())
        if _pim:
            payload["model"] = _pim





        _iprov_now = (_img_provider_of_model(payload["model"]) if payload.get("model")
                      else _img_provider_now())
        if _iprov_now == "ms":
            payload["lora"] = bool(args.get("lora"))
        body, code = _submit_image_task(payload)
        if code == 200:
            return {
                "kind": "image",
                "task_id": body.get("task_id"),
                "status": body.get("status"),
                "prompt": payload["prompt"],
                "size": payload.get("size"),
                "ratio": payload.get("ratio"),
            }, True
        return {"kind": "image", "error": body.get("error"), "code": code}, False

    if name == "generate_audio":




        if _st():
            return _canceled_item("本次配音")
        _txt = str(args.get("text") or "").strip()
        if not _txt:
            return {"kind": "error", "error": "generate_audio 需要 text（要朗读的文字）"}, False
        _mid = str(args.get("model") or "").strip()
        _vdesc = str(args.get("voice_desc") or "").strip()
        _pvoice = str(args.get("preset_voice") or "").strip()
        _vid = str(args.get("voice_id") or "").strip()




        if not _mid and _vdesc:
            try:


                _tp0 = _tts_provider_now()
                _cands_d = []
                for _e in _tts_catalog():
                    for _m in (_e.get("models") or []):
                        if ((_ttsmodels.caps_for(_m, _e.get("key")) or {}).get("design")):
                            _cands_d.append((_m, _e.get("key")))
                _pick = next((x for x in _cands_d if x[1] == _tp0), _cands_d[0] if _cands_d else None)
                if _pick:
                    _mid = _pick[0]
            except Exception:
                pass




        _ref_raw = str(args.get("reference_audio") or "").strip()
        _ref_many = args.get("reference_audios") or []
        if not isinstance(_ref_many, list):
            _ref_many = []
        _ref_many = [str(x).strip() for x in _ref_many if str(x).strip()]
        _ref_list = _ref_many if _ref_many else ([_ref_raw] if _ref_raw else [])


        try:

            _tp = _tts_provider_of_model(_mid) if _mid else _tts_provider_now()
            _tmid = _mid or ((_ttsprov.models(_tp) or [""])[0])
            _tcaps = (_ttsmodels.caps_for(_tmid, _tp) if _tmid else {}) or {}
        except Exception:
            _tcaps = {}
        _ref_mode = ((_tcaps.get("ref") or {}).get("mode") if _tcaps else None)



        _has_design = bool(_tcaps.get("design") and _vdesc)
        if _ref_mode == "required" and not (_vid or _ref_list or _pvoice or _has_design):
            return {"kind": "error",
                    "error": "该模型需要一种音色来源：voice_id（音色库音色）、"
                             "reference_audio / reference_audios（用户上传音频的站内 URL）、"
                             "preset_voice（官方预置音色）或 voice_desc（音色描述）四者之一。"}, False


        if (_tcaps.get("design") and not _vdesc):
            return {"kind": "error",
                    "error": "自定义配音模型必须给 voice_desc（如「低沉的老年男声，语速偏慢」）。"}, False
        _max_refs = int(((_tcaps.get("ref") or {}).get("maxRefs")) or 0)
        if _max_refs > 0 and len(_ref_list) > _max_refs:
            return {"kind": "error",
                    "error": "当前模型最多 %d 条参考音频，收到 %d 条；"
                             "请按 @voice1/2/3 的引用顺序只保留需要的几条。" % (_max_refs, len(_ref_list))}, False
        _ref_path, _ref_data_url, _voice_name = "", "", "系统默认音色"
        _ref_paths, _ref_data_urls = [], []
        if _vid:
            try:
                _vrow = _ttsclient.get_voice_row(_vid)
            except Exception as _e:
                _vrow = None
            if not _vrow:
                return {"kind": "error", "error": f"音色不存在：{_vid}"}, False
            _ref_path = _vrow.get("audio_path") or ""
            _voice_name = _vrow.get("name") or _voice_name
        elif _ref_list:

            _ref_paths, _ref_data_urls, _ref_err = _agent_ref_audios_payload(_ref_list, _max_refs)
            if _ref_err:
                return {"kind": "error", "error": _ref_err}, False
            _ref_path = _ref_paths[0] if _ref_paths else ""
            _ref_data_url = _ref_data_urls[0] if _ref_data_urls else ""
            _voice_name = "上传的参考音色"


        if _ref_path and not _ref_data_url:
            try:
                _ref_data_url = _ttsclient.file_to_data_url(_ref_path)
            except Exception:
                pass
        if _ref_data_url and not _ref_data_urls:
            _ref_data_urls = [_ref_data_url]

        _tags = [str(t).strip() for t in (args.get("tags") or []) if str(t).strip()]
        _txt_spoken = _txt
        if _tags:
            _txt_spoken, _bad_tags, _allowed = _apply_tts_tags(_txt, _tags, _tcaps)
            if _bad_tags:
                return {"kind": "error",
                        "error": "当前模型不支持这些标签：%s（当前模型可用样例：%s）。"
                                 "注意「唱歌」只有官方配音（mimo-v2.5-tts）支持。"
                                 % ("、".join(_bad_tags), "、".join(_allowed))}, False
        try:
            _c = _ttsclient.synthesize_candidate(
                _txt_spoken,
                speed=args.get("speed") or 1,
                reference_path=_ref_path,
                reference_data_url=_ref_data_url,
                reference_data_urls=_ref_data_urls,
                model_id=_mid,
                voice_desc=_vdesc,
                preset_voice=_pvoice,
                optimize_text_preview=False,
            )
        except Exception as _e:
            return {"kind": "error", "error": f"音频生成失败：{type(_e).__name__}: {_e}"}, False

        try:
            _ttsclient._register_candidates_assets(
                [_c], job={"text": _txt_spoken, "voice_name": _voice_name,
                           "speed": args.get("speed") or 1,
                           "preset_voice": _pvoice,
                           "voice_desc": _vdesc,
                           "model_id": _mid,
                           "tags": _tags,
                           "count": 1,




                           "origin_view": _assets_store.ORIGIN_VIEW_ASSISTANT})
        except Exception as _e:
            print(f"[warn] 音频登记失败（不影响生成）: {_e}", flush=True)
        return {"kind": "audio", "url": _c.get("url"), "name": _c.get("path"),
                "duration": _c.get("duration"), "model_id": _c.get("model_id"),
                "voice_name": _voice_name, "text": _txt,
                "spoken": (_txt_spoken if _txt_spoken != _txt else ""),
                "tags": _tags, "voice_desc": _vdesc}, True

    if name == "generate_multi_angle":



        if _st():
            return _canceled_item("本次换机位")
        return _multi_angle_submit(args, session_id, local_tid=local_tid)

    if name == "generate_longvideo_assets":
        assets = args.get("assets") or []


        if not assets:
            return {"kind": "error",
                    "error": "generate_longvideo_assets 需要非空的 assets 素材清单（每项含 label/kind/prompt）。"
                             "请先规划角色/场景/道具的生成提示词，待用户确认后再调用本工具，不要发空参数。"}, False
        norm, failed = _lv_generate_assets(assets, on_progress=on_progress, on_item=on_item,
                                           session_id=session_id, local_tid=local_tid,
                                           on_start=on_start, on_inflight=on_inflight)
        if local_tid and _is_task_canceled(local_tid):


            return {"kind": "longvideo_assets_canceled",
                    "assets": [{"url": a.get("url"), "label": a.get("label"),
                                "name": a.get("name"), "kind": a.get("kind")} for a in norm],
                    "done_count": len(norm),
                    "total": len(assets),
                    "error": "已按你的要求停止（已生成 %d/%d 张，其余未提交）"
                             % (len(norm), len(assets))}, False
        if not norm:
            first = next((f.get("error") for f in failed if f.get("error")), "未知原因")
            return {"kind": "error",
                    "error": f"{len(failed)} 个素材全部生成失败，未生成任何图片。首个原因：{first}"}, False

        item = {
            "kind": "longvideo_assets",
            "assets": [{"url": a.get("url"), "label": a.get("label"),
                        "name": a.get("name"), "kind": a.get("kind")} for a in norm],
            "failed": failed,
        }
        return item, True

    if name == "generate_longvideo_audio":
        audios = args.get("audios") or []

        if not audios:
            return {"kind": "error",
                    "error": "generate_longvideo_audio 需要非空的 audios 声线清单（每项含 owner/text）。"
                             "请先规划角色声线（归属角色 + 台词），待用户确认图后再调用本工具，不要发空参数。"}, False
        norm, failed = _lv_generate_audio(audios, on_progress=on_progress, on_item=on_item,
                                           session_id=session_id, local_tid=local_tid,
                                           on_start=on_start)
        if not norm:
            first = next((f.get("error") for f in failed if f.get("error")), "未知原因")
            return {"kind": "error",
                    "error": f"{len(failed)} 条声线全部生成失败，未生成任何音频。首个原因：{first}"}, False



        item = {
            "kind": "longvideo_assets",
            "assets": [{"url": a.get("url"), "label": a.get("label"),
                        "name": a.get("name"), "kind": a.get("kind"),
                        "type": a.get("type"), "owner": a.get("owner"),
                        "text": a.get("text"), "spoken": a.get("spoken"),
                        "model_id": a.get("model_id"), "duration": a.get("duration"),
                        "voice_desc": a.get("voice_desc"), "voice_name": a.get("voice_name"),
                        "tags": a.get("tags")} for a in norm],
            "failed": failed,
        }
        return item, True

    if name == "submit_longvideo_job":
        script = args.get("script") or ""





        _pinned = _runst.artifact_get(session_id, "storyboard")
        if _pinned and str(_pinned.get("content") or "").strip():
            script = _pinned["content"].strip()
        elif not script.strip():
            return {"kind": "error",
                    "error": "缺少第4步已确认的分镜表：请先在分镜表那一步说「确认」让我固化，"
                             "再提交长视频任务（不能提交空分镜表的半成品）。"}, False

        assets = list(args.get("assets") or [])
        for _ad in (args.get("audios") or []):
            _ad = dict(_ad)
            _ad["type"] = "audio"
            _ad["kind"] = _ad.get("kind") or "character"
            assets.append(_ad)
        if not assets:
            return {"kind": "error",
                    "error": "submit_longvideo_job 需要非空的 assets（每项须带 url，来自 generate_longvideo_assets 的结果）。"
                             "请先调用 generate_longvideo_assets 生成素材，等用户确认后再提交。"}, False

        missing = [a.get("label") or "?" for a in assets if not a.get("url")]
        if missing:
            return {"kind": "error",
                    "error": f"以下素材缺少 url，无法提交：{', '.join(missing)}。请先调用 generate_longvideo_assets / generate_longvideo_audio 生成它们。"}, False
        jid, jname, cnt, failed = _lv_submit_job(script, assets, args.get("job_id"),
                                                 session_id=session_id,
                                                 name=args.get("name"))
        if not jid:
            first = next((f.get("error") for f in failed if f.get("error")), "未知原因")
            return {"kind": "error",
                    "error": f"提交失败：{first}"}, False
        item = {
            "kind": "longvideo_job",
            "job_id": jid,
            "name": jname,
            "asset_count": cnt,
            "failed": failed,
        }
        return item, True

    if name == "register_assets":
        job_id = args.get("job_id")
        assets = args.get("assets") or []
        if not job_id:
            return {"kind": "longvideo_assets", "error": "缺少 job_id"}, False
        con = _lv_db()
        try:
            names = _lv_upsert_assets(con, job_id, assets)
        finally:
            con.close()
        return {"kind": "longvideo_assets", "job_id": job_id, "count": len(names)}, True

    if name == "confirm_step":




        step = str(args.get("step") or "").strip()
        if step not in _runst.ARTIFACT_STEPS:
            return {"kind": "artifact", "error": f"未知步骤：{step}"}, False
        src, src_from = _agent_confirm_source(session_id)
        if not src:
            return {"kind": "artifact", "step": step,
                    "error": "权威历史与会话历史里都还没有可固化的产物正文——本步尚未产出，无法确认。"}, False
        ok = _runst.artifact_save(session_id, step, src, local_tid)
        rec = _runst.artifact_get(session_id, step) or {}
        item = {"kind": "artifact", "step": step, "saved": bool(ok),
                "version": rec.get("version"), "chars": len(src),
                "source": src_from, "preview": src[:60]}
        return item, bool(ok)

    if name == "read_screenplay_rules":


        stage = str(args.get("stage") or "").strip()
        if stage not in _SCREENPLAY_RULES:
            return {"kind": "rules", "error": f"未知剧本阶段：{stage}"}, False
        return {"kind": "rules", "stage": stage, "text": _screenplay_rules_text(stage)}, True

    return {"kind": "unknown", "error": f"未知工具：{name}"}, False


def _agent_split_think(raw):
    
    t = (raw or "").strip()
    if not t.startswith("【思考】"):
        return "", t
    rest = t[4:].lstrip()
    nl = rest.find("\n")
    if nl < 0:
        return rest.strip(), ""
    return rest[:nl].strip(), rest[nl:].strip()










AGENT_HISTORY_RESERVE = 8192



AGENT_SUMMARY_TOKEN_BUDGET = 2048
AGENT_SUMMARY_KEEP_CHARS = 160
AGENT_SUMMARY_MARK = "[历史摘要"




AGENT_VISION_TOKENS_PER_IMAGE = 1024
AGENT_VISION_BUDGET_RATIO = 0.02
AGENT_VISION_BUDGET_CAP = 16384
AGENT_VISION_MAX_IMAGES = 12
AGENT_VISION_OVER_MARK = "张图超出视觉预算"




AGENT_CTX_WINDOW_TIERS = (300 * 1024, 600 * 1024, 1024 * 1024)
AGENT_CTX_OUTPUT_TIERS = (60 * 1024, 90 * 1024, 128 * 1024)



_AGENT_TOOLS_TOK_CACHE = None


def _agent_ctx_override(data):
    
    data = data or {}
    try:
        w = int(data.get("ctxWindow")) if data.get("ctxWindow") is not None else None
    except (TypeError, ValueError):
        w = None
    try:
        o = int(data.get("ctxMaxOutput")) if data.get("ctxMaxOutput") is not None else None
    except (TypeError, ValueError):
        o = None
    return (w if w in AGENT_CTX_WINDOW_TIERS else None,
            o if o in AGENT_CTX_OUTPUT_TIERS else None)


def _agent_tools_tokens():
    
    global _AGENT_TOOLS_TOK_CACHE
    try:
        _sig = (_img_provider_now(), _tts_provider_now(), _agent_video_caps()[0])
    except Exception:
        _sig = None
    _hit = _AGENT_TOOLS_TOK_CACHE
    if _sig is not None and _hit and _hit[0] == _sig:
        return _hit[1]
    try:
        _n = _tokcnt.count_tokens(json.dumps(_agent_tools(), ensure_ascii=False))
    except Exception:
        _n = 0
    if _sig is not None:
        _AGENT_TOOLS_TOK_CACHE = (_sig, _n)
    return _n


def _agent_history_budget(win=None, out=None):
    
    try:
        win = win if win is not None else _llm.ctx_limit("assistant", model=_agent_llm_model())
        out = out if out is not None else _llm.max_output_for("assistant", AGENT_MAX_TOKENS, model=_agent_llm_model())
    except Exception:
        return None
    if not win:
        return None
    return max(1, int(win) - int(out or 0) - AGENT_HISTORY_RESERVE - _agent_tools_tokens())


def _agent_est_tokens(content):
    
    if content is None:
        return 0
    if isinstance(content, str):
        return _tokcnt.count_tokens(content)
    return _tokcnt.count_tokens(str(content))


def _agent_pick_history(hist, win=None, out=None):
    
    if not isinstance(hist, list):
        return [], 0
    valid = [h for h in hist
             if isinstance(h, dict) and h.get("role") in ("user", "assistant") and h.get("content")]
    if not valid:
        return [], 0
    budget = _agent_history_budget(win, out)
    kept, used = [], 0
    for h in reversed(valid):
        t = _agent_est_tokens(h.get("content"))
        if budget is not None and kept and used + t > budget:
            break
        kept.append(h)
        used += t
    kept.reverse()
    return kept, len(valid) - len(kept)


def _agent_summarize_history(hist, kept, budget=None):
    
    valid = [h for h in (hist or [])
             if isinstance(h, dict) and h.get("role") in ("user", "assistant") and h.get("content")]
    n_kept = len(kept or [])
    dropped = valid[:max(0, len(valid) - n_kept)]
    if not dropped:
        return ""
    budget = budget if budget is not None else AGENT_SUMMARY_TOKEN_BUDGET
    lines, used = [], 0
    for h in reversed(dropped):
        role = "用户" if h.get("role") == "user" else "助手"
        txt = str(h.get("content") or "").strip().replace("\n", " ")
        txt = txt[:AGENT_SUMMARY_KEEP_CHARS]
        line = "- %s：%s" % (role, txt)
        t = _tokcnt.count_tokens(line)
        if lines and used + t > budget:
            break
        lines.append(line)
        used += t
    lines.reverse()
    head = "%s · 较早的 %d 条对话已压缩为要点，原文不再逐条发送]" % (AGENT_SUMMARY_MARK, len(dropped))
    return head + "\n" + "\n".join(lines)




AGENT_HISTORY_ASSET_LINES = 3
AGENT_HISTORY_ASSET_MAX = 10


def _agent_history_asset_manifest(h):
    
    items = h.get("assets") or []
    if not isinstance(items, list) or not items:
        return ""
    lines = []
    for i, a in enumerate(items[:AGENT_HISTORY_ASSET_MAX], 1):
        if not isinstance(a, dict):
            continue
        nm = str(a.get("name") or "").strip()
        url = str(a.get("url") or "").strip()
        if not (nm or url):
            continue
        lb = str(a.get("label") or "").strip()
        lines.append("%d. %s → %s%s" % (i, lb or nm or "素材", nm or "（未命名）",
                                        ("  URL: " + url) if url else ""))
    if not lines:
        return ""
    out = "\n\n[本条消息附带的素材（URL 可直接填进工具参数）]\n" + "\n".join(lines)
    more = len(items) - len(lines)
    if more > 0:
        out += "\n…（共 %d 个，其余未列出）" % len(items)
    return out


_ARTIFACT_STEP_LABEL = {
    "outline": "第1步·故事大纲", "script": "第2步·分场剧本",
    "assets": "第3步·素材清单", "storyboard": "第4步·分镜表",
    "refgen": "第5步·生图表",
}


def _agent_artifact_context_text(session_id):
    
    arts = _runst.artifact_all(session_id)
    if not arts:
        return ""
    lines = ["[已确认的创作产物 · 回退修改与最终提交一律以此原文为准，不受对话省略影响]"]
    for step, rec in arts.items():
        ver = rec.get("version") or 1
        label = _ARTIFACT_STEP_LABEL.get(step, step)
        lines.append("【%s（已确认 v%d）】\n%s" % (label, ver, rec["content"]))
    return "\n\n".join(lines)


def _agent_ctx_usage(messages, session_id=None, win=None, out=None, tools=None):
    
    def _kind(m):
        role = m.get("role")
        c = m.get("content")
        if role in ("user", "assistant"):
            return "history"
        if role != "system":
            return role
        t = c if isinstance(c, str) else ""
        if t.startswith("【本轮生效的生成能力】"):
            return "caps"
        if t.startswith("【用户本轮附带的素材】"):
            return "assets"
        if t.startswith("[已确认的创作产物"):
            return "pinned"
        if t.startswith(AGENT_SUMMARY_MARK) or t.startswith("[已省略较早的"):
            return "history"
        return "system"

    order = [("system", "系统设定"), ("caps", "能力清单"), ("tools", "工具定义"),
             ("assets", "素材清单"), ("history", "对话历史"), ("pinned", "钉住产物"),
             ("input", "本轮输入")]
    acc = {k: 0 for k, _ in order}
    n = len(messages)
    dropped = 0
    summary_tokens = 0
    for i, m in enumerate(messages):
        if not isinstance(m, dict):
            continue
        k = _kind(m)
        if i == n - 1 and m.get("role") == "user":
            k = "input"
        c = m.get("content")
        if isinstance(c, str):
            chars = _tokcnt.count_tokens(c)
        elif isinstance(c, list):



            chars = sum(_tokcnt.count_tokens(str(p.get("text") or "")) for p in c
                        if isinstance(p, dict) and p.get("type") == "text")
            for p in c:
                if isinstance(p, dict) and p.get("type") == "image_url":
                    acc["assets"] += AGENT_VISION_TOKENS_PER_IMAGE
        else:
            chars = 0
        if k in acc:
            acc[k] += chars

        if k == "history" and isinstance(c, str) and (
                c.startswith(AGENT_SUMMARY_MARK) or c.startswith("[已省略较早的")):
            import re as _re
            _m = _re.search(r"较早的\s*(\d+)\s*条", c)
            dropped = int(_m.group(1)) if _m else 0
            summary_tokens += chars


    if tools:
        try:
            acc["tools"] += _tokcnt.count_tokens(json.dumps(tools, ensure_ascii=False))
        except Exception:
            pass
    parts = [{"key": k, "label": lb, "chars": acc[k]} for k, lb in order if acc[k] > 0]
    total = sum(p["chars"] for p in parts)

    if win is not None:
        window = int(win)
    else:
        try:
            _w = _llm.ctx_limit("assistant", model=_agent_llm_model())
            window = int(_w) if _w else None
        except Exception:
            window = None
    if out is not None:
        max_output = int(out)
    else:
        try:
            _m = _llm.max_output_for("assistant", AGENT_MAX_TOKENS, model=_agent_llm_model())
            max_output = int(_m) if _m else None
        except Exception:
            max_output = None

    vision_images, vision_dropped = 0, 0
    if messages:
        _last = messages[-1]
        if isinstance(_last, dict) and isinstance(_last.get("content"), list):
            for _p in _last["content"]:
                if isinstance(_p, dict) and _p.get("type") == "image_url":
                    vision_images += 1
                if isinstance(_p, dict) and _p.get("type") == "text":
                    import re as _re
                    _vm = _re.search(r"(\d+)\s*" + AGENT_VISION_OVER_MARK, str(_p.get("text") or ""))
                    if _vm:
                        vision_dropped = int(_vm.group(1))
    return {"window": window, "maxOutput": max_output, "parts": parts,
            "total": total, "dropped": dropped, "unit": "token",
            "compressed": bool(dropped), "compressedCount": dropped,
            "summaryTokens": summary_tokens,
            "visionImages": vision_images, "visionDropped": vision_dropped}








_AGENT_RUN_USAGE = {}
_AGENT_RUN_USAGE_LOCK = _threading.Lock()



_AGENT_RUN_FINAL = {}
_AGENT_RUN_FINAL_LOCK = _threading.Lock()


_AGENT_RUN_CTXUSAGE = {}
_AGENT_RUN_CTXUSAGE_LOCK = _threading.Lock()


def _agent_usage_ctx_set(run_id, ctx_usage):
    with _AGENT_RUN_CTXUSAGE_LOCK:
        _AGENT_RUN_CTXUSAGE[run_id] = ctx_usage


def _agent_usage_ctx_take(run_id):
    with _AGENT_RUN_CTXUSAGE_LOCK:
        return _AGENT_RUN_CTXUSAGE.pop(run_id, None)


def _agent_usage_acc_new():
    
    return {"per_hop": []}


def _agent_usage_acc_set(run_id, acc):
    with _AGENT_RUN_USAGE_LOCK:
        _AGENT_RUN_USAGE[run_id] = acc


def _agent_usage_acc_pop(run_id):
    with _AGENT_RUN_USAGE_LOCK:
        return _AGENT_RUN_USAGE.pop(run_id, None)


def _agent_usage_hop(acc, response, content="", think="", calls=None):
    
    if not isinstance(acc, dict):
        return
    norm = getattr(response, "_agent_usage_norm", None)
    if not isinstance(norm, dict):
        norm = _llm.normalize_usage(getattr(response, "_agent_usage", None))
    up_in = int(norm.get("input") or 0)
    up_out = int(norm.get("output") or 0)

    loc = _tokcnt.count_tokens(str(content or "")) + _tokcnt.count_tokens(str(think or ""))
    for c in (calls or []):
        if isinstance(c, dict):
            loc += _tokcnt.count_tokens(str(c.get("name") or "") + str(c.get("arguments") or ""))
    acc.setdefault("per_hop", []).append({
        "up_in": up_in, "up_out": up_out, "local_out": loc,
        "cache_read": int(norm.get("cache_read") or 0),
        "cache_write": int(norm.get("cache_write") or 0),


        "up_video": int(norm.get("video") or 0),
    })


def _agent_usage_final(acc, input_tokens):
    
    hops = (acc or {}).get("per_hop") or []
    out = 0
    hop_in = 0
    cache_read = 0
    cache_write = 0
    video = 0
    in_srcs = set()
    srcs = set()
    for h in hops:
        ui = int(h.get("up_in") or 0)
        if ui:
            hop_in += ui
            in_srcs.add("upstream")
        uo = int(h.get("up_out") or 0)
        if uo:
            out += uo
            srcs.add("upstream")
        else:
            out += int(h.get("local_out") or 0)
            srcs.add("local_estimate")
        cache_read += int(h.get("cache_read") or 0)
        cache_write += int(h.get("cache_write") or 0)
        video += int(h.get("up_video") or 0)
    if not hops:
        srcs.add("local_estimate")
    source = ("upstream" if srcs == {"upstream"}
              else "local_estimate" if srcs <= {"local_estimate"} else "mixed")

    if hop_in > 0:
        inp = hop_in
        in_source = "upstream" if in_srcs == {"upstream"} else "mixed"
    else:
        inp = int(input_tokens or 0)
        in_source = "local_estimate"

    cache_read = min(cache_read, inp) if inp > 0 else 0
    fresh = max(0, inp - cache_read)
    return {"inputTokens": inp, "outputTokens": out, "totalTokens": inp + out,
            "usageSource": source, "inputSource": in_source, "hops": len(hops),
            "cacheReadTokens": cache_read, "cacheWriteTokens": cache_write,
            "freshInputTokens": fresh,

            "videoTokens": min(video, inp) if inp > 0 else 0,
            "cacheHitRate": (round(cache_read * 100.0 / inp, 1) if inp > 0 else 0.0)}


def _agent_usage_final_ev(run_id, ctx_usage):
    



    with _AGENT_RUN_FINAL_LOCK:
        cached = _AGENT_RUN_FINAL.get(run_id)
        if isinstance(cached, dict):
            return cached
        if not isinstance(ctx_usage, dict):
            ctx_usage = _agent_usage_ctx_take(run_id)
        if not isinstance(ctx_usage, dict):
            return None
        acc = _agent_usage_acc_pop(run_id)
        fin = _agent_usage_final(acc, ctx_usage.get("total", 0))
        fev = {"type": "ctx_usage_final", "phase": "final", "final": True,
               "runId": run_id,
               "inputTokens": fin["inputTokens"], "outputTokens": fin["outputTokens"],
               "totalTokens": fin["totalTokens"], "total": fin["totalTokens"],

               "cacheReadTokens": fin["cacheReadTokens"],
               "cacheWriteTokens": fin["cacheWriteTokens"],
               "freshInputTokens": fin["freshInputTokens"],
               "cacheHitRate": fin["cacheHitRate"],
               "window": ctx_usage.get("window"), "maxOutput": ctx_usage.get("maxOutput"),
               "unit": "token", "usageSource": fin["usageSource"],
               "inputSource": fin["inputSource"], "hops": fin["hops"],


               "videoTokens": fin.get("videoTokens", 0),
               "dropped": ctx_usage.get("dropped", 0),
               "compressed": False,
               "parts": ctx_usage.get("parts", [])}
        _AGENT_RUN_FINAL[run_id] = fev
        return fev


def _agent_usage_persist_final(run_id, ctx_usage):
    
    fev = _agent_usage_final_ev(run_id, ctx_usage)
    if not isinstance(fev, dict):
        return
    try:
        row = _runst.get(run_id)
        if not row:
            return
        result = dict(row.get("result") or {})
        result["ctxUsageFinal"] = fev
        _runst.mark(run_id, result=result)
    except Exception as e:
        print(f"[agent] 结束帧落库失败（不影响回合）：{e}", flush=True)


def _agent_history_messages(messages, hist, session_id=None, win=None, out=None):
    
    picked, dropped = _agent_pick_history(hist, win, out)
    if dropped:
        messages.append({"role": "system",
                         "content": _agent_summarize_history(hist, picked)})


    _with = [i for i, h in enumerate(picked)
             if h.get("role") == "user" and isinstance(h.get("assets"), list) and h.get("assets")]
    _keep = set(_with[-AGENT_HISTORY_ASSET_LINES:])
    for i, h in enumerate(picked):
        _c = h["content"]
        if i in _keep:
            _c = _c + _agent_history_asset_manifest(h)
        messages.append({"role": h["role"], "content": _c})


    if session_id:
        _art = _agent_artifact_context_text(session_id)
        if _art:
            messages.append({"role": "system", "content": _art})
    return dropped





def _agent_vision_limit(win=None):
    
    try:
        _w = int(win) if win else int(_llm.ctx_limit("assistant", model=_agent_llm_model()) or 0)
    except Exception:
        _w = 0
    budget = min(int(_w * AGENT_VISION_BUDGET_RATIO), AGENT_VISION_BUDGET_CAP) if _w else AGENT_VISION_BUDGET_CAP
    n = int(budget // AGENT_VISION_TOKENS_PER_IMAGE)
    return max(1, min(n, AGENT_VISION_MAX_IMAGES))


def _agent_normalize_assets(assets):
    
    out = []
    for a in assets or []:
        if not isinstance(a, dict):
            continue
        url = (a.get("url") or "").strip()
        if not url:
            continue
        kind = a.get("kind") or "image"
        if kind not in ("image", "audio", "video"):
            kind = "image"
        out.append({"kind": kind, "url": url, "name": (a.get("name") or "").strip()})
    return out


def _agent_local_asset_url(u):
    
    if not u or not isinstance(u, str):
        return False
    if u.startswith("/assets/"):
        return True
    try:
        from urllib.parse import urlparse as _urlparse
        p = _urlparse(u)
    except Exception:
        return False
    if p.scheme not in ("http", "https") or not p.path.startswith("/assets/"):
        return False
    host = (p.hostname or "").lower()
    if host in ("localhost", "127.0.0.1", "::1"):
        return True
    base = _public_base() or ""
    try:
        return bool(base) and p.netloc == _urlparse(base).netloc
    except Exception:
        return False


def _agent_missing_local_assets(assets):
    
    out = []
    for a in assets or []:
        if a.get("kind") not in ("image", "video"):
            continue
        u = (a.get("url") or "").strip()
        if not _agent_local_asset_url(u):
            continue
        full, name = _pm._resolve_local(u, ASSETS_DIR, _public_base())
        if full:
            continue
        nm = name or _pm.safe_name(u.rsplit("/", 1)[-1])
        out.append(nm or u)
    return out


def _agent_missing_assets_error(missing):
    
    _names = "、".join(missing[:3]) + ("…（共 %d 个）" % len(missing) if len(missing) > 3 else "")
    return ("这些素材的文件已不在磁盘上（素材记录还在，但文件被删除或清理了）：%s。"
            "请重新上传后再发送。" % _names)


def _agent_asset_manifest(assets):
    
    if not assets:
        return ""
    seq = {"image": 0, "audio": 0, "video": 0}
    tag = {"image": "图", "audio": "音", "video": "视"}
    rows = []
    for a in assets:
        seq[a["kind"]] += 1
        suffix = f"（{a['name']}）" if a["name"] else ""
        rows.append(f"{tag[a['kind']]}{seq[a['kind']]} = {a['url']}{suffix}")
    return (
        "【用户本轮附带的素材】\n" + "\n".join(rows) + "\n"
        "用法：当用户要求以这些素材作为参考时，直接把对应 URL 填进工具参数——"
        "图片填 generate_video.images 或 generate_image.images，"
        "音频填 generate_video.audios，视频填 generate_video.videos，"
        "并把 mode 设为 reference（首帧/尾帧诉求则填 first_frame / last_frame，mode=keyframe）。"
        "把上传的音频当作配音参考音色（复刻这段声音说话）时：普通配音填 generate_audio.reference_audio，"
        "长视频声线填 generate_longvideo_audio 的 audios[].reference_audio；"
        "二者都可直接填上面列出的音频 URL，与 voice_id 二选一。"
        "模型支持多参考时（本轮能力说明写明上限），用 reference_audios 数组一次填多条、"
        "按你要在 text 里 @voice1/@voice2/@voice3 引用的顺序排列；只传一条时用单条字段即可。"
        "长视频素材流程（第3～6步）另有专属填法：图片填 generate_longvideo_assets 的 assets[].images、"
        "沿用原图时填该项的 url；音频参考填 generate_longvideo_audio 的 audios[].reference_audio。"
        "长视频素材严禁改用 generate_image / generate_audio —— 那样生成的图 / 音频不进长视频素材清单，"
        "第8步 submit_longvideo_job 会因缺 url 被打回。"
        "只准使用上面列出的 URL，不要编造素材地址。"
    )


def _apply_tts_tags(text, tags, caps):
    
    _groups = set((caps or {}).get("tag_groups") or ())
    if not tags:
        return text, [], []
    tag_bracket, allowed = {}, []
    try:
        for g in _ttsmodels.TAG_GROUPS:
            if g.get("key") in _groups:
                for t in (g.get("tags") or []):
                    tag_bracket[t] = g.get("bracket") or "()"
                    allowed.append(t)
    except Exception:
        return text, [], []

    def _is_paren(v):
        return len(v) >= 2 and ((v[0] == "(" and v[-1] == ")") or (v[0] == "（" and v[-1] == "）"))

    def _is_bracket(v):
        return len(v) >= 2 and v[0] == "[" and v[-1] == "]"

    def _bare(v):
        return v[1:-1].strip() if (_is_paren(v) or _is_bracket(v)) else v


    if any(_bare(str(t).strip()) == "唱歌" for t in tags) and "sing" not in _groups:
        return text, ["唱歌"], allowed[:12]

    front, mid = [], []
    for raw in tags:
        v = str(raw or "").strip()
        if not v:
            continue

        if _bare(v) == "唱歌":

            front.append(v if (_is_paren(v) or _is_bracket(v)) else "(唱歌)")
            continue
        if _is_paren(v) or _is_bracket(v):

            (mid if _is_bracket(v) else front).append(v)
            continue

        b = tag_bracket.get(v, "()")
        (mid if b != "()" else front).append(("[%s]" % v) if b != "()" else ("(%s)" % v))

    front.sort(key=lambda _t: 0 if _bare(_t) == "唱歌" else 1)
    out = "".join(front) + text
    if mid:
        _ins = "".join(mid)
        _p = out.find("。")
        _pos = (_p + 1) if _p > 0 else len(out)
        out = out[:_pos] + _ins + out[_pos:]
    return out, [], allowed


def _media_url_to_bytes(url):
    
    u = str(url or "").strip()
    rel = ""
    if u.startswith("/assets/"):
        rel = os.path.join("storage", "assets", u[len("/assets/"):])
    elif u.startswith("/api/tts/file/"):
        rel = os.path.join("storage", u[len("/api/tts/file/"):].replace("/", os.sep))
    elif u.startswith("/api/media/"):
        rel = os.path.join("storage", u[len("/api/media/"):].replace("/", os.sep))
    if not rel or not os.path.isfile(rel):
        return None, ""
    _ext = os.path.splitext(rel)[1].lstrip(".").lower() or "mp3"
    try:
        with open(rel, "rb") as _f:
            return _f.read(), _ext
    except OSError:
        return None, ""


def _agent_ref_audio_payload(raw):
    
    raw = str(raw or "").strip()
    if not raw:
        return "", ""
    try:
        if raw.startswith("data:"):
            data, ext, _ = _ttsclient.parse_audio_payload(raw)
        else:
            data, ext = _media_url_to_bytes(raw)
            if not data:
                return "", ""
        rel = _ttsclient.create_reference(data, ext)
        return rel, _ttsclient.file_to_data_url(rel)
    except Exception as _e:
        print(f"[warn] 助手参考音频读取失败: {_e}", flush=True)
        return "", ""


def _agent_ref_audios_payload(items, max_refs=0):
    
    paths, urls = [], []
    for raw in (items or []):
        p, du = _agent_ref_audio_payload(raw)
        if not (p or du):
            return [], [], "reference_audios 里有条目读不到：须为本轮素材清单里的站内 URL 或 data URI"
        if p:
            paths.append(p)
        if du:
            urls.append(du)
        if max_refs > 0 and len(urls) >= max_refs:
            break
    return paths, urls, ""


def _agent_user_message(text, assets, win=None):
    
    imgs = [a["url"] for a in assets if a["kind"] == "image"]
    vids = [a["url"] for a in assets if a["kind"] == "video"]
    limit = _agent_vision_limit(win)
    kept, over = imgs[:limit], len(imgs) - limit
    if not kept and not vids:
        return text
    _txt = text
    if over > 0:
        _txt += "\n[说明：本轮有 %d %s，仍未喂给视觉、但已列在素材清单，可用其 URL 作工具参考图]" % (
            over, AGENT_VISION_OVER_MARK)
    parts = [{"type": "text", "text": _txt}]
    for u in kept:
        parts.append({"type": "image_url", "image_url": {"url": _to_b64_if_local(u)}})
    for u in vids:
        parts.append({"type": "video_url", "video_url": {"url": _to_b64_if_local(u)}})
    return parts


def _sse(obj):
    return "data: " + json.dumps(obj, ensure_ascii=False) + "\n\n"



_RUN_SUBS = {}
_RUN_SUBS_LOCK = _threading.Lock()


def _run_sub(run_id):
    q = _queue.Queue()
    with _RUN_SUBS_LOCK:
        _RUN_SUBS.setdefault(run_id, []).append(q)
    return q


def _run_unsub(run_id, q):
    with _RUN_SUBS_LOCK:
        lst = _RUN_SUBS.get(run_id) or []
        if q in lst:
            lst.remove(q)
        if not lst:
            _RUN_SUBS.pop(run_id, None)


def _run_pub(run_id, ev):
    
    with _RUN_SUBS_LOCK:
        subs = list(_RUN_SUBS.get(run_id) or [])
    for q in subs:
        try:
            q.put_nowait(ev)
        except Exception:
            pass
















_TURN_STEP_BASE = {
    "think":  "理解需求",



    "reason": "推理",
    "followup": "处理结果",





    "rules":  "读取规则",
    "read":   "读取规则",
    "plan":   "规划内容",





    "write":  ("处理", "完成"),
    "tools":  "执行工具",
    "finish": "生成回复",
}


def _turn_label(key, state):
    
    b = _TURN_STEP_BASE.get(key)
    if not b:
        return key
    doing, done_root = b if isinstance(b, tuple) else (b, b)
    if state in ("running", "pending"):
        return "正在" + doing
    if state == "done":
        return "已" + done_root
    return done_root


def _tool_label(name, state="done"):
    
    t = _AGENT_PLAN_LABEL.get(name or "") or "工具"
    if state in ("running", "pending"):
        return "正在" + t
    if state == "done":
        return "已" + t
    return t







_AGENT_PLAN_PREPARE = {
    "generate_video": "准备视频",
    "generate_image": "准备图片",
    "generate_audio": "准备音频",
    "generate_multi_angle": "准备机位重拍",
    "generate_longvideo_assets": "准备素材",
    "generate_longvideo_audio": "准备角色声线",
    "submit_longvideo_job": "准备提交视频任务",
}


def _tool_prepare_label(name):
    
    p = _AGENT_PLAN_PREPARE.get(name or "")
    return ("正在" + p) if p else None


def _tools_verdict(n_ok, n_err):
    
    if not n_err:
        return "全部成功"
    if not n_ok:
        return "全部失败"
    return "成功 %d · 失败 %d" % (n_ok, n_err)


_SCREENPLAY_STEP_NO = {"story_idea": (1, "写故事大纲"), "story_script": (2, "写分场剧本"),
                       "assets": (3, "素材清单"), "script_chunk": (4, "分镜表"),
                       "story_ref_gen": (5, "生图提示词")}
_SCREENPLAY_STEP_ACT = {"story_idea": "故事大纲", "story_script": "分场剧本",
                        "assets": "素材清单", "script_chunk": "分镜表",
                        "story_ref_gen": "生图提示词"}




_TURN_STATES = ("pending", "running", "done", "warn", "error", "skipped")



_TURN_MAX_NODES = 200


def _turn_id(key, round_no=1):
    
    return "r%d.%s" % (round_no, key)


def _tool_turn_key(name, call_no=None):
    
    return ("tool:%02d:%s" % (call_no, name or "?")) if call_no else ("tool:%s" % (name or "?"))


def _item_turn_key(index, call_no=None):
    
    return ("item:%02d:%d" % (call_no, index)) if call_no else ("item:%d" % index)


def _turn_ev(key, state, label=None, detail="", round_no=1, kind=None,
             params=None, result=None, parent=None, ts=None, raw=None):
    
    ev = {"type": "turn_step",
          "id": _turn_id(key, round_no),
          "key": key,
          "round": round_no,
          "state": state,
          "label": label or _turn_label(key, state),
          "detail": detail,
          "ts": ts if ts is not None else time.time()}
    if kind:
        ev["kind"] = kind
    if parent:
        ev["parent"] = parent
    if raw:
        ev["raw"] = raw
    if params is not None:
        ev["params"] = params
    if result is not None:
        ev["result"] = result
    return ev


def _turn_pub(run_id, key, state, trace, label=None, detail="", **kw):
    
    ev = _turn_ev(key, state, label, detail, **kw)
    if trace is not None:
        if len(trace) >= _TURN_MAX_NODES:
            if not any(isinstance(x, dict) and x.get("key") == "_truncated" for x in trace):
                note = _turn_ev("_truncated", "warn", "已截断",
                                "单回合上限 %d 步" % _TURN_MAX_NODES)
                trace.append(note)
                _run_pub(run_id, note)
            return ev
        trace.append(ev)
    _run_pub(run_id, ev)
    return ev


def _turn_detail_rules(stage):
    
    no, title = _SCREENPLAY_STEP_NO.get(stage, (0, ""))
    return ("第 %d 步 · %s" % (no, title)) if title else ""


def _fmt_zh_volume(n):
    
    try:
        n = int(n)
    except Exception:
        return ""
    if n <= 0:
        return ""
    if n < 1000:
        return "%d 字" % n
    return "%.1fK 字" % (n / 1000.0)


def _turn_detail_rules_done(stage):
    
    base = _turn_detail_rules(stage)
    vol = ""
    try:
        path = _SCREENPLAY_RULES.get(stage)
        if path and os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                vol = _fmt_zh_volume(len(f.read()))
    except Exception:
        vol = ""
    return " · ".join([x for x in (base, vol) if x])


def _turn_detail_plan(stage):
    
    _no, title = _SCREENPLAY_STEP_NO.get(stage, (0, ""))
    return ("按规则构思「%s」" % title) if title else ""


def _turn_detail_write(stage):
    
    _no, title = _SCREENPLAY_STEP_NO.get(stage, (0, ""))
    return ("产出：%s" % title) if title else ""


def _turn_result_write(text):
    
    n = len((text or "").strip())
    if not n:
        return None
    return {"ok": True, "chars": n}


def _turn_detail_input(messages):
    
    if not messages:
        return ""
    last = messages[-1] if isinstance(messages[-1], dict) else {}
    content = last.get("content")
    chars, imgs = 0, 0
    if isinstance(content, list):
        for p in content:
            if not isinstance(p, dict):
                continue
            if p.get("type") == "text":
                chars += len(str(p.get("text") or ""))
            elif p.get("type") == "image_url":
                imgs += 1
    else:
        chars = len(str(content or ""))
    parts = []
    if chars:
        parts.append("输入 %s" % _fmt_zh_volume(chars))
    if imgs:
        parts.append("%d 张图" % imgs)
    hist = 0
    for m in messages[:-1]:
        if isinstance(m, dict) and m.get("role") in ("user", "assistant"):
            hist += 1
    if hist:
        parts.append("历史 %d 条" % hist)
    return " · ".join(parts)


def _turn_detail_reason_done(chars):
    
    return ("推理 %s" % _fmt_zh_volume(chars)) if chars else ""


def _turn_detail_followup(items, round_no=2):
    
    try:
        n = len([i for i in (items or []) if isinstance(i, dict)])
    except Exception:
        n = 0
    err = 0
    try:
        err = len([i for i in (items or [])
                   if isinstance(i, dict) and (i.get("error") or i.get("kind") == "error")])
    except Exception:
        err = 0
    parts = ["第 %d 轮" % int(round_no or 2)]
    if n:
        parts.append("回收 %d 项结果" % n)
    if err:
        parts.append("失败 %d" % err)
    return " · ".join(parts)


def _turn_label_write(stage):
    return "正在撰写%s" % _SCREENPLAY_STEP_ACT.get(stage, "内容")


def _turn_label_write_done(stage):
    return "已撰写%s" % _SCREENPLAY_STEP_ACT.get(stage, "内容")


_SSE_HEADERS = {
    "Content-Type": "text/event-stream; charset=utf-8",
    "Cache-Control": "no-cache",
    "X-Accel-Buffering": "no",
}


def _run_snapshot_events(row):
    
    st = row.get("state") or {}
    status = row.get("status")
    evs = []


    _trace = (row.get("result") or {}).get("turn") or []
    for _e in _trace:
        if isinstance(_e, dict) and _e.get("type") == "turn_step":
            evs.append(dict(_e))
    if st.get("tool_running_text"):
        evs.append({"type": "tool_running", "phase": "tool", "text": st["tool_running_text"]})


    if st.get("manifest_items"):
        evs.append({"type": "tool_manifest", "items": st["manifest_items"]})
    elif st.get("manifest_labels"):
        evs.append({"type": "tool_manifest", "labels": st["manifest_labels"]})
    total = (st.get("progress") or {}).get("total") or 0
    done_items = st.get("items_done") or {}
    for i in sorted(done_items.keys(), key=lambda x: int(x) if str(x).isdigit() else 0):
        it = done_items[i] or {}
        _ev = {"type": "tool_progress", "done": int(i) + 1,
               "total": total or (int(i) + 1), "label": it.get("label") or ""}

        if it.get("url"):
            _ev["items"] = [{"index": int(i), "name": it.get("name"), "url": it.get("url"),
                             "label": it.get("label"), "kind": it.get("kind")}]
        evs.append(_ev)
    prog = st.get("progress") or {}
    if total and prog.get("done"):
        _lbl = prog.get("label") or ""
        evs.append({"type": "tool_progress", "done": prog.get("done"), "total": total,
                    "label": _lbl,
                    "text": "正在生成素材 %d/%d" % (prog.get("done"), total)
                            + ((" · " + _lbl) if _lbl else "")})



    _result = row.get("result") or {}
    _cuf = _result.get("ctxUsageFinal")
    if isinstance(_cuf, dict):
        evs.append({**_cuf, "replayed": True})
    if status == "done":


        evs.append({"type": "done", "replayed": True, **_result})
    elif status == "error":
        evs.append({"type": "error", "error": row.get("error") or "任务失败"})
    elif status == "interrupted":
        evs.append({"type": "error", "error": row.get("error") or "服务重启导致任务中断，请重新发送。"})
    elif status == "canceled":



        _cn = _result
        evs.append({"type": "canceled", "run_id": row.get("id"),
                    "text": "已按你的要求停止：后续不再提交、不再轮询上游"})
        if _cn:
            evs.append({"type": "done", "replayed": True, "canceled": True, **_cn})
    return evs


def _agent_think_join(*parts):
    
    segs = [str(p).strip() for p in parts if p is not None and str(p).strip()]
    return "\n\n".join(segs)


def _agent_done_payload(items, body, think):
    
    ok_items = [i for i in items if i.get("kind") in ("video", "image", "audio", "longvideo_job", "longvideo_assets", "h3_optimize")]
    if len(ok_items) == 1 and len(items) == 1:
        kind = ok_items[0]["kind"]
    elif ok_items:
        kind = "multi"
    elif items:
        kind = "error"
    else:
        kind = "text"

    if kind == "video":
        it = ok_items[0]
        summary = f"已提交视频生成（{it.get('mode') or 'text'} 模式 · {it.get('seconds') or '5'} 秒）。"
    elif kind == "image":
        summary = "已提交图片生成。"
    elif kind == "longvideo_job":
        it = ok_items[0]
        summary = f"已创建长视频任务《{it.get('name')}》，点击前往长视频工作台继续。"
    elif kind == "audio":
        it = ok_items[0]
        _d = it.get("duration")
        summary = "已生成音频" + (f"（{_d:.1f} 秒）" if isinstance(_d, (int, float)) else "") + "。"
    elif kind == "longvideo_assets":
        summary = f"已登记 {len(ok_items)} 批素材到长视频任务。"
    elif kind == "multi":

        _n = sum(1 for i in ok_items if i.get("kind") != "h3_optimize")
        summary = f"已提交 {_n} 个生成任务。" if _n else ""
    elif kind == "h3_optimize":
        summary = ""
    elif kind == "error":
        first_err = next((i.get("error") for i in items if i.get("error")), "工具执行失败")
        summary = f"生成失败：{first_err}"
    else:
        summary = ""
    return {"type": "done", "kind": kind, "text": body, "think": think,
            "summary": summary, "items": items, **_agent_llm_tag()}


_TURN_PARAM_KEYS = ("stage", "seconds", "size", "count", "resolution", "ratio",
                    "duration", "mode", "speed", "voice_name", "quality")


def _agent_canceled_payload(items, body, think, round_no=1, note=""):
    
    ev = _agent_done_payload(items, body, think)
    ev["canceled"] = True
    ev["hops"] = round_no
    ev["text"] = (body or "") if body else "已按你的要求停止。"
    if ev.get("kind") == "error":

        ev["kind"] = "canceled"
    _done_n = len([i for i in items
                   if i.get("kind") in ("video", "image", "audio", "longvideo_job",
                                        "longvideo_assets", "h3_optimize",
                                        "longvideo_assets_canceled")])
    ev["summary"] = note or ("已停止：本次已产出 %d 项，剩余不再提交（不再产生费用）" % _done_n
                             if _done_n else "已停止：后续不再提交、不再轮询上游")
    return ev


def _turn_params(name, args):
    
    if not isinstance(args, dict):
        return None
    out = {}
    for k in _TURN_PARAM_KEYS:
        v = args.get(k)
        if v in (None, "", [], {}):
            continue
        s = str(v)
        out[k] = s[:40] + "…" if len(s) > 40 else v
    for k in ("assets", "audios"):
        if isinstance(args.get(k), list):
            out[k] = len(args[k])
    p = args.get("prompt")
    if isinstance(p, str) and p.strip():
        p = p.strip()
        out["prompt"] = p[:40] + ("…" if len(p) > 40 else "")
    return out or None


def _turn_params_text(p):
    
    if not p:
        return ""
    parts = []
    if "assets" in p:
        parts.append("%d 张" % p["assets"])
    if "audios" in p:
        parts.append("%d 条" % p["audios"])
    for k in ("seconds", "size", "count", "resolution", "ratio", "duration"):
        if k in p:
            parts.append("%s=%s" % (k, p[k]))
    if "stage" in p:
        parts.append(str(p["stage"]))
    return " · ".join(parts)


def _run_tool_phase(run_id, name, args, session_id, trace=None, round_no=1,
                    parent_key="tools", item_level=False, call_no=None):
    
    _tools_parent = _turn_id(parent_key, round_no) if trace is not None else None
    _tool_key = _tool_turn_key(name, call_no)
    _parent = _turn_id(_tool_key, round_no) if trace is not None else None
    _params = _turn_params(name, args)
    _turn_pub(run_id, _tool_key, "running", trace,
              label=_tool_label(name, "running"), raw=name,
              detail=_turn_params_text(_params), round_no=round_no,
              kind="tool", parent=_tools_parent, params=_params)




    if trace is not None and _tool_prepare_label(name):
        _turn_pub(run_id, parent_key, "running", trace,
                  label=_tool_label(name, "running"), kind="tool", raw=name,
                  round_no=round_no)




    _asset_total = 0
    _manifest_items = None
    _item_keys = {}
    _item_done = set()
    if name == "generate_longvideo_assets" and isinstance(args.get("assets"), list):
        _assets = args["assets"]
        _asset_total = len(_assets)
        _manifest_items = []
        for i, a in enumerate(_assets):
            a = a or {}
            _manifest_items.append({
                "index": i,
                "label": str(a.get("label") or a.get("name") or f"素材{i+1}")[:32],
                "kind": a.get("kind") or "prop",
                "url": a.get("url") or "",
            })
        _runst.merge_state(run_id, manifest_items=_manifest_items, manifest_labels=[m["label"] for m in _manifest_items])
        _run_pub(run_id, {"type": "tool_manifest", "items": _manifest_items})
    elif name == "generate_longvideo_audio" and isinstance(args.get("audios"), list):
        _auds = args["audios"]
        _asset_total = len(_auds)
        _manifest_items = []
        for i, a in enumerate(_auds):
            a = a or {}
            _manifest_items.append({
                "index": i,
                "label": str(a.get("label") or a.get("owner") or f"声线{i+1}")[:32],
                "kind": "audio",
                "url": a.get("url") or "",
            })
        _runst.merge_state(run_id, manifest_items=_manifest_items, manifest_labels=[m["label"] for m in _manifest_items])
        _run_pub(run_id, {"type": "tool_manifest", "items": _manifest_items})

    if item_level and trace is not None and _manifest_items:


        for _m in _manifest_items:
            _k = _item_turn_key(_m["index"], call_no)
            _item_keys[_m["index"]] = _k
            _has = bool(_m.get("url"))
            if _has:
                _item_done.add(_m["index"])
            _turn_pub(run_id, _k, "skipped" if _has else "pending", trace,
                      label=_m["label"], detail="已复用" if _has else "排队中",
                      round_no=round_no, kind="item", parent=_parent)

    def _on_inflight(i, upstream, task_id):
        
        if not task_id:

            _runst.merge_state_sub(run_id, "inflight", str(i),
                                   {"upstream": upstream or "agnes", "task_id": None,
                                    "ts": time.time(), "sync": True})
            return
        _runst.merge_state_sub(run_id, "inflight", str(i),
                               {"upstream": upstream or "agnes", "task_id": task_id,
                                "ts": time.time()})

    def _on_start(i, seq=None):
        
        if trace is None or not item_level or not _manifest_items:
            return
        _ik = _item_keys.get(i) or _item_turn_key(i, call_no)
        _item_keys[i] = _ik
        _label = ""
        if 0 <= i < len(_manifest_items):
            _label = _manifest_items[i].get("label") or ""
        _turn_pub(run_id, _ik, "running", trace,
                  label=_label or ("素材%d" % ((seq if seq is not None else i) + 1)),
                  detail="生成中", round_no=round_no, kind="item", parent=_parent)

    def _on_item(i, it, seq=None):


        _runst.merge_state_sub(run_id, "items_done", str(i),
                               {"name": it.get("name"), "url": it.get("url"),
                                "label": it.get("label"), "kind": it.get("kind")})


        _runst.merge_state_sub(run_id, "inflight", str(i), None)


        _done = (seq if seq is not None else i) + 1

        if trace is not None and item_level:
            _ik = _item_keys.get(i) or _item_turn_key(i, call_no)
            _item_keys[i] = _ik
            _item_done.add(i)
            _turn_pub(run_id, _ik, "done", trace,
                      label=it.get("label") or ("素材%d" % (_done)),
                      detail="%d/%d" % (_done, _asset_total or _done),
                      round_no=round_no, kind="item", parent=_parent,
                      result={"url": it.get("url") or "", "name": it.get("name") or ""})

        _run_pub(run_id, {"type": "tool_progress", "done": _done, "total": _asset_total or _done,
                          "label": it.get("label") or "",
                          "text": "正在生成素材 %d/%d" % (_done, _asset_total or _done)
                                  + ((" · " + it["label"]) if it.get("label") else ""),
                          "items": [{"index": i, "name": it.get("name"), "url": it.get("url"),
                                     "label": it.get("label"), "kind": it.get("kind")}]})

    _holder = {}
    for _ev in _agent_tool_events(name, args, session_id, _holder, on_item=_on_item,
                                  local_tid=run_id, on_start=_on_start, on_inflight=_on_inflight):
        if _ev.get("type") == "item_start":


            _on_start(_ev.get("index"), _ev.get("seq"))
            continue
        _run_pub(run_id, _ev)
        if _ev.get("type") == "tool_progress" and _ev.get("total"):
            _runst.merge_state(run_id, progress={"done": _ev.get("done"), "total": _ev.get("total"),
                                                 "label": _ev.get("label")})
    item = _holder.get("item")
    if item is None:
        item = {"kind": "error",
                "error": _holder.get("error") or ("%s未返回结果" % _tool_label(name, "error"))}
    _failed = (item.get("kind") == "error")



    _canceled = bool(_runst.is_canceled(run_id)
                     or item.get("kind") == "longvideo_assets_canceled")
    if _canceled:
        _failed = False
    _err_text = str(item.get("error") or "")[:120]




    if trace is not None:
        _pt = _turn_params_text(_params)
        if _tool_key:
            _st = "skipped" if _canceled else ("error" if _failed else "done")
            _turn_pub(run_id, _tool_key, _st, trace,
                      label=("已停止" if _canceled
                             else _tool_label(name, "error" if _failed else "done")),
                      raw=name, kind="tool", parent=_tools_parent, params=_params,
                      detail=("已停止 · " + _pt) if _canceled and _pt
                             else ("已停止" if _canceled
                                   else ((("失败 · " + _pt) if _pt else "失败") if _failed else _pt)),
                      round_no=round_no,
                      result={"ok": not _failed,
                              **({"canceled": True} if _canceled else {}),
                              **({"error": _err_text} if _failed else {})})
        if item_level:


            for _idx, _k in _item_keys.items():
                if _idx in _item_done:
                    continue
                _turn_pub(run_id, _k,
                          "error" if _failed else "skipped", trace,
                          detail="失败" if _failed else ("已停止，未提交" if _canceled else "已跳过"),
                          round_no=round_no, kind="item", parent=_parent,
                          result={"ok": False, "error": _err_text} if _failed else None)



    item = dict(item)
    item.setdefault("item_id", uuid.uuid4().hex[:12])
    _run_pub(run_id, {"type": "tool_result", "item": item})
    return [item]


def _agent_run_pipeline(run_id, messages, session_id, plan_armed=False):
    
    trace = []

    _usage_acc = _agent_usage_acc_new()
    _agent_usage_acc_set(run_id, _usage_acc)
    try:
        _runst.mark(run_id, status="streaming")


        if not _llm.caps("assistant", "tools", model=_agent_llm_model()):
            msg = ("当前助手模型未声明支持工具调用 —— 猫灵助手依赖工具编排执行任务。"
                   "请在「服务商设置」更换支持工具调用的模型（或勾选该模型的能力声明）。")
            _turn_pub(run_id, "think", "error", trace, label="检查模型能力",
                      detail="模型不支持工具调用", result={"ok": False, "error": msg[:120]})
            _runst.mark(run_id, status="error", error=msg)
            _run_pub(run_id, {"type": "error", "error": msg})
            return




        _last = messages[-1] if messages else None
        _has_img = (isinstance(_last, dict) and isinstance(_last.get("content"), list)
                    and any(isinstance(p, dict) and p.get("type") == "image_url" for p in _last["content"]))
        if _has_img and not _llm.caps("assistant", "vision", model=_agent_llm_model()):
            msg = ("当前助手模型未声明支持视觉识别 —— 请在「服务商设置」勾选该模型的能力声明，"
                   "或去掉消息里的图片后重发。")
            _turn_pub(run_id, "think", "error", trace, label="检查模型能力",
                      detail="模型不支持视觉识别", result={"ok": False, "error": msg[:120]})
            _runst.mark(run_id, status="error", error=msg)
            _run_pub(run_id, {"type": "error", "error": msg})
            return




        _in_desc = _turn_detail_input(messages)
        _turn_pub(run_id, "think", "running", trace, detail=_in_desc)




        _out = {"reason": False, "delta": False}

        _think_len = [0]

        def _turn_close_prior():


            if _out["reason"]:
                _turn_pub(run_id, "reason", "done", trace,
                          detail=_turn_detail_reason_done(_think_len[0]))
            else:
                _turn_pub(run_id, "think", "done", trace, detail=_in_desc)

        def _hop1_delta(inc):
            if not _out["delta"]:


                _turn_close_prior()
                _out["delta"] = True
                _turn_pub(run_id, "write", "running", trace)
            _run_pub(run_id, {"type": "delta", "text": inc})

        def _hop1_reason(inc):
            if not _out["reason"] and not _out["delta"]:
                _out["reason"] = True

                _turn_pub(run_id, "think", "done", trace, detail=_in_desc)
                _turn_pub(run_id, "reason", "running", trace)
            _think_len[0] += len(inc or "")
            _run_pub(run_id, {"type": "reasoning", "text": inc})

        def _hop1_tool(name):



            if _out["delta"]:
                _turn_pub(run_id, "write", "done", trace)
            else:
                _turn_close_prior()

            if name == "read_screenplay_rules":





                _msg = _turn_label("rules", "running")
            else:




                _msg = _tool_prepare_label(name) or _tool_label(name, "running")
                _turn_pub(run_id, "tools", "running", trace,
                          label=_msg, kind="tool", raw=name)

            _run_pub(run_id, {"type": "tool_running", "phase": "tool", "text": _msg})


        try:
            body, think, _calls1 = _agent_hop_stream(messages, _hop1_reason,
                                                     _hop1_delta, _hop1_tool,
                                                     usage_sink=_usage_acc)
        except RuntimeError as e:
            _raw = str(e)
            _code = _raw.split("（", 1)[1].split("）", 1)[0] if "（" in _raw else ""
            _turn_pub(run_id, "think", "error", trace,
                      detail="模型请求被拒绝 · HTTP %s" % _code,
                      result={"ok": False, "error": _raw[:120]})
            _errmsg = "模型请求被拒绝 · HTTP %s：%s" % (_code, _raw)
            _runst.mark(run_id, status="error", error=_errmsg)
            _run_pub(run_id, {"type": "error", "error": _errmsg})
            return

        if not _calls1:
            if _out["delta"]:

                _turn_pub(run_id, "write", "done", trace,
                          result=_turn_result_write(body))
            else:
                _turn_pub(run_id, "reason" if _out["reason"] else "think", "done", trace,
                          detail=(_turn_detail_reason_done(_think_len[0])
                                  if _out["reason"] else _in_desc))
                _turn_pub(run_id, "finish", "done", trace)
            done_ev = _agent_done_payload([], body, think)
            done_ev["hops"] = 1
            done_ev["turn"] = trace
            _runst.mark(run_id, status="done", result=done_ev,
                        state={"text": body, "think": think, "turn_trace": trace})
            _run_pub(run_id, done_ev)
            return


        parsed = _agent_parse_calls(_calls1)




        _sp = next(((_n, _a) for _n, _a, _e in parsed
                    if _n == "read_screenplay_rules" and not _e), None)
        if _sp:
            try:
                _stage = str((_sp[1] or {}).get("stage") or "").strip()
                if _stage not in _SCREENPLAY_RULES:
                    raise ValueError("未知剧本阶段：%s" % _stage)
                _call = {"id": "call_screenplay", "type": "function",
                         "function": {"name": "read_screenplay_rules",
                                      "arguments": json.dumps({"stage": _stage}, ensure_ascii=False)}}
                _rules_file = os.path.basename(_SCREENPLAY_RULES[_stage])
                _rules_name = os.path.splitext(_rules_file)[0]
                _turn_pub(run_id, "rules", "running", trace,
                          detail=_turn_detail_rules(_stage), raw=_rules_name)



                _phase = {"reasoning": False, "delta": False}

                def _on_rules_loaded(st):





                    _turn_pub(run_id, "rules", "done", trace,
                              detail=_turn_detail_rules_done(_stage),
                              result={"ok": True})

                def _on_phase_reasoning(inc):
                    if not _phase["reasoning"]:
                        _phase["reasoning"] = True
                        _turn_pub(run_id, "plan", "running", trace,
                                  detail=_turn_detail_plan(_stage))
                    _run_pub(run_id, {"type": "reasoning", "text": inc})

                def _on_phase_delta(inc):
                    if not _phase["delta"]:
                        _phase["delta"] = True
                        if _phase["reasoning"]:
                            _turn_pub(run_id, "plan", "done", trace)
                        _turn_pub(run_id, "write", "running", trace,
                                  label=_turn_label_write(_stage),
                                  detail=_turn_detail_write(_stage))
                    _run_pub(run_id, {"type": "delta", "text": inc})

                _say, _think2 = _screenplay_second_pass(
                    messages, _call, _stage, _on_rules_loaded,

                    on_reasoning=_on_phase_reasoning,
                    on_delta=_on_phase_delta,
                    usage_sink=_usage_acc)
            except Exception as e:
                err = "读取创作规则失败：%s" % e


                _turn_pub(run_id, "rules", "error", trace, detail="失败",
                          result={"ok": False, "error": str(e)[:120]})
                _runst.mark(run_id, status="error", error=err)
                _run_pub(run_id, {"type": "error", "error": err})
                return

            if _phase["delta"]:
                _turn_pub(run_id, "write", "done", trace,
                          label=_turn_label_write_done(_stage),
                          result=_turn_result_write(_say))
            elif _phase["reasoning"]:
                _turn_pub(run_id, "plan", "done", trace)
            else:


                pass





            _think_all = _agent_think_join(think, _think2)
            done_ev = _agent_done_payload([], _say, _think_all)
            done_ev["hops"] = 1
            done_ev["stage"] = _stage
            done_ev["turn"] = trace
            _runst.mark(run_id, status="done", result=done_ev,
                        state={"text": _say, "think": _think_all, "turn_trace": trace})
            _run_pub(run_id, done_ev)
            return




        if any(n in AGENT_CONFIRM_TOOLS for n, _a, _e in parsed) and not plan_armed:
            _plan = _agent_plan_text(parsed)


            _turn_pub(run_id, "tools", "pending", trace, label="等待确认",
                      detail="%d 个工具待执行" % len([n for n, _a, _e in parsed if n]),
                      kind="tool")
            _turn_pub(run_id, "finish", "done", trace)
            done_ev = _agent_done_payload([], _plan, think)
            done_ev["hops"] = 1
            done_ev["turn"] = trace
            _runst.mark(run_id, status="done", result=done_ev,
                        state={"text": _plan, "think": think, "turn_trace": trace})
            _run_pub(run_id, done_ev)
            return

        _tool_names = sorted({n for n, _a, _e in parsed if n})
        _resumable = next(((n, a) for n, a, _e in parsed if n == "generate_longvideo_assets"), None)
        _single_tool = (len(_tool_names) == 1)
        _tool_msg = (_tool_label(_tool_names[0], "running") if _single_tool
                     else _turn_label("tools", "running"))

        _runst.mark(run_id, status="tooling", tool_name=",".join(_tool_names),
                    args=(_resumable[1] if _resumable else None),
                    state={"text": body, "think": think, "tool_running_text": _tool_msg,
                           "turn_trace": trace})

        _ledger, _dedup, _gen_counts = [], {}, {}
        _got1, _, _ = _agent_exec_batch(run_id, parsed, session_id, trace, 1,
                                        _dedup, _gen_counts, ledger=_ledger)
        items = list(_got1)




        if _runst.is_canceled(run_id):
            _turn_pub(run_id, "tools", "skipped", trace, label="已停止",
                      detail="用户叫停，剩余未执行", kind="tool", round_no=1)
            _turn_pub(run_id, "finish", "done", trace, round_no=1)
            _ev = _agent_canceled_payload(items, body, think, 1)
            _ev["turn"] = trace
            _runst.mark(run_id, status="canceled", result=_ev,
                        state={"text": body, "think": think, "turn_trace": trace})
            _run_pub(run_id, _ev)
            _runst.release_cancel(run_id)
            return




        _final_text, _finish_set = "", False
        _hop_calls, _hop_items = _calls1, _got1



        _think_parts = [think]
        _round = 1
        while _round < _AGENT_MAX_HOPS:
            _round += 1
            if _runst.is_canceled(run_id):


                print(f"[agent-loop] 第 {_round} 跳前发现用户已叫停，停止循环", flush=True)
                break
            _msgs = list(messages)
            _msgs.append({"role": "assistant", "content": body or "",
                          "tool_calls": [{"id": c["id"], "type": "function",
                                          "function": {"name": c["name"],
                                                       "arguments": c["arguments"]}}
                                         for c in _hop_calls]})
            for _i, c in enumerate(_hop_calls):
                _it = _hop_items[_i] if _i < len(_hop_items) else {}
                _msgs.append({"role": "tool", "tool_call_id": c["id"],
                              "content": json.dumps(_agent_tool_result_brief(_it),
                                                    ensure_ascii=False)})
            _led = _agent_ledger_text(_ledger, _round)
            if _led and len(_msgs) > 1:

                _msgs[-1]["content"] = _msgs[-1]["content"] + "\n\n" + _led

            _fb_desc = _turn_detail_followup(_hop_items, _round)
            _turn_pub(run_id, "followup", "running", trace, round_no=_round,
                      detail=_fb_desc)
            _hst = {"reason": False, "delta": False, "rl": 0}

            def _mk_hooks(_rnd, _hst):
                def _d(inc):
                    if not _hst["delta"]:
                        _hst["delta"] = True

                        _turn_pub(run_id, "reason" if _hst["reason"] else "followup",
                                  "done", trace, round_no=_rnd,
                                  detail=(_turn_detail_reason_done(_hst["rl"])
                                          if _hst["reason"] else _fb_desc))
                        _turn_pub(run_id, "write", "running", trace, round_no=_rnd)
                    _run_pub(run_id, {"type": "delta", "text": inc})

                def _r(inc):
                    if not _hst["reason"] and not _hst["delta"]:
                        _hst["reason"] = True
                        _turn_pub(run_id, "followup", "done", trace, round_no=_rnd,
                                  detail=_fb_desc)
                        _turn_pub(run_id, "reason", "running", trace, round_no=_rnd)
                    _hst["rl"] += len(inc or "")
                    _run_pub(run_id, {"type": "reasoning", "text": inc})

                def _t(name):
                    if _hst["delta"]:


                        _turn_pub(run_id, "write", "done", trace, round_no=_rnd)
                    else:
                        _turn_pub(run_id, "reason" if _hst["reason"] else "followup",
                                  "done", trace, round_no=_rnd,
                                  detail=(_turn_detail_reason_done(_hst["rl"])
                                          if _hst["reason"] else _fb_desc))
                return _d, _r, _t

            _d, _r, _t = _mk_hooks(_round, _hst)
            try:
                _txt, _thk, _calls_n = _agent_hop_stream(_msgs, _r, _d, _t,
                                                        usage_sink=_usage_acc)
            except RuntimeError as e:

                _finish_set = True
                _turn_pub(run_id, "finish", "warn", trace, round_no=_round,
                          detail="已降级为本地摘要",
                          result={"ok": True, "degraded": True, "error": str(e)[:120]})
                print(f"[agent-loop] 第 {_round} 跳失败，回退 summary：{e}", flush=True)
                break

            _think_parts.append(_thk)
            if not _calls_n:
                _final_text = _txt
                _finish_set = True
                if _hst["delta"]:


                    _turn_pub(run_id, "write", "done", trace, round_no=_round)
                else:
                    _turn_pub(run_id, "reason" if _hst["reason"] else "followup",
                              "done", trace, round_no=_round)
                    _turn_pub(run_id, "finish", "done", trace, round_no=_round)
                break

            _hop_calls = _calls_n
            _parsed_n = _agent_parse_calls(_calls_n)
            _got_n, _, _ = _agent_exec_batch(run_id, _parsed_n, session_id, trace,
                                            _round, _dedup, _gen_counts, ledger=_ledger)
            _hop_items = _got_n
            items.extend(_got_n)
            body = _txt or body
            if _runst.is_canceled(run_id):

                print(f"[agent-loop] 第 {_round} 跳工具执行中被叫停，停止循环", flush=True)
                break


        _think_all = _agent_think_join(*_think_parts)
        if _runst.is_canceled(run_id):

            _turn_pub(run_id, "tools", "skipped", trace, label="已停止",
                      detail="用户叫停，剩余未执行", kind="tool", round_no=_round)
            _turn_pub(run_id, "finish", "done", trace, round_no=_round)
            _ev = _agent_canceled_payload(items, _final_text or body, _think_all, _round)
            _ev["turn"] = trace
            _runst.mark(run_id, status="canceled", result=_ev,
                        state={"text": body, "think": _think_all, "turn_trace": trace})
            _run_pub(run_id, _ev)
            _runst.release_cancel(run_id)
            return

        if not _finish_set:

            _turn_pub(run_id, "finish", "running", trace, round_no=_round)
            _cap = "达到轮次上限 %d 跳" % _AGENT_MAX_HOPS
            try:
                _final_text, _thk_cap = _agent_tool_second_pass(
                    messages, _hop_calls, _hop_items, first_content=body,
                    on_reasoning=lambda inc: _run_pub(run_id, {"type": "reasoning", "text": inc}),
                    on_delta=lambda inc: _run_pub(run_id, {"type": "delta", "text": inc}),
                    usage_sink=_usage_acc)

                _think_all = _agent_think_join(_think_all, _thk_cap)
                _turn_pub(run_id, "finish", "warn", trace, round_no=_round,
                          detail=_cap + " · 已收尾",
                          result={"ok": True, "hopLimit": True})
            except Exception as e:
                _turn_pub(run_id, "finish", "warn", trace, round_no=_round,
                          detail=_cap + " · 已降级为本地摘要",
                          result={"ok": True, "hopLimit": True, "degraded": True,
                                  "error": str(e)[:120]})
                print(f"[agent-loop] 达到轮次上限后收尾失败，回退 summary：{e}", flush=True)
        done_ev = _agent_done_payload(items, _final_text or body, _think_all)
        done_ev["turn"] = trace
        done_ev["hops"] = _round
        _runst.mark(run_id, status="done", result=done_ev,
                    state={"text": body, "think": _think_all, "turn_trace": trace})


        _agent_record_turn(session_id, run_id, messages, done_ev)



        _run_pub(run_id, done_ev)
    except Exception as e:
        if _runst.is_canceled(run_id):


            print(f"[agent] 回合 {run_id} 在叫停过程中异常退出（按已停止处理）：{e}", flush=True)
            _run_pub(run_id, {"type": "canceled", "run_id": run_id,
                              "text": "已按你的要求停止"})
        else:
            err = f"助手任务异常：{type(e).__name__}: {e}"
            try:
                _runst.mark(run_id, status="error", error=err)
            except Exception:
                pass
            _run_pub(run_id, {"type": "error", "error": err})
    finally:



        _agent_usage_persist_final(run_id, None)
        _runst.release_cancel(run_id)
        _run_pub(run_id, None)


def _agent_run_resume(run_id):
    
    row = _runst.get(run_id)
    if not row:
        return


    if (row.get("status") or "") in _runst.TERMINAL:
        print(f"[agent-runs] 回合 {run_id} 已是终态（{row.get('status')}），不再续跑", flush=True)
        return
    st = row.get("state") or {}
    body, think = st.get("text") or "", st.get("think") or ""
    trace = list(st.get("turn_trace") or [])
    name = (row.get("tool_name") or "").split(",")[0].strip()
    args = row.get("args") or {}
    session_id = row.get("session_id")
    try:
        if name != "generate_longvideo_assets" or not isinstance(args.get("assets"), list):
            _runst.mark(run_id, status="interrupted",
                        error="服务重启导致任务中断（该工具不支持继续执行），请重新发送。")
            _run_pub(run_id, {"type": "error",
                              "error": "服务重启导致任务中断（该工具不支持继续执行），请重新发送。"})
            return
        done_items = st.get("items_done") or {}
        inflight = st.get("inflight") or {}
        resumed = 0
        rechecked = 0
        stalled = 0
        for i, a in enumerate(args["assets"]):
            if not isinstance(a, dict):
                continue

            a.pop("_resume_task_id", None)
            a.pop("_resume_upstream", None)
            a.pop("_resume_stalled", None)
            it = done_items.get(str(i)) or {}
            if it.get("url"):

                if not a.get("url"):
                    a["url"] = it["url"]
                resumed += 1
                continue
            if a.get("url"):

                resumed += 1
                continue

            inf = inflight.get(str(i)) or {}
            if inf.get("task_id"):
                a["_resume_task_id"] = inf["task_id"]
                a["_resume_upstream"] = inf.get("upstream")
                rechecked += 1
            elif inf.get("sync") or inf.get("ts"):


                a["_resume_stalled"] = True
                stalled += 1
        print(f"[agent-runs] 续跑 {run_id}：{resumed}/{len(args['assets'])} 张已完成跳过；"
              f"{rechecked} 张带旧 task_id 只轮询不重提；{stalled} 张同步上游标中断待确认",
              flush=True)
        _resume_detail = "继续执行 · 复用 %d 张" % resumed
        if rechecked:
            _resume_detail += " · %d 张续查旧任务（不重提）" % rechecked
        if stalled:
            _resume_detail += " · %d 张待确认（未重提）" % stalled
        _tool_msg2 = st.get("tool_running_text") or _tool_label(name, "running")
        _turn_pub(run_id, "tools", "running", trace, label=_tool_label(name, "running"),
                  detail=_resume_detail, kind="tool", raw=name)
        _run_pub(run_id, {"type": "tool_running", "phase": "tool", "text": _tool_msg2})


        items = _run_tool_phase(run_id, name, args, session_id, trace=trace,
                                round_no=1, item_level=True)
        _n_err = sum(1 for i in items if i.get("kind") == "error")
        _turn_pub(run_id, "tools", "error" if _n_err else "done", trace,
                  label=_tool_label(name, "error" if _n_err else "done"),
                  detail="继续执行失败" if _n_err else _resume_detail,
                  kind="tool", raw=name, result={"ok": _n_err == 0})
        _turn_pub(run_id, "finish", "done", trace)
        done_ev = _agent_done_payload(items, body, think)
        done_ev["hops"] = 1
        done_ev["turn"] = trace
        _runst.mark(run_id, status="done", result=done_ev)
        _run_pub(run_id, done_ev)
    except Exception as e:
        err = f"续跑失败：{type(e).__name__}: {e}"
        try:
            _runst.mark(run_id, status="error", error=err)
        except Exception:
            pass
        _run_pub(run_id, {"type": "error", "error": err})
    finally:
        _run_pub(run_id, None)


def _recover_agent_runs():
    
    def _go():
        time.sleep(2.0)
        try:
            n = _runst.interrupt_streaming()
            if n:
                print(f"[agent-runs] 服务重启：{n} 个思考期任务已标记中断", flush=True)
            for rid in _runst.claim_resumable():
                print(f"[agent-runs] 发现可续跑任务 {rid}，正在恢复…", flush=True)
                _threading.Thread(target=_agent_run_resume, args=(rid,), daemon=True,
                                  name=f"agent-resume-{rid}").start()
            _runst.prune(days=7)
        except Exception as e:
            print(f"[warn] agent_runs 恢复扫描失败：{e}", flush=True)
    _threading.Thread(target=_go, daemon=True, name="agent-runs-recovery").start()


_recover_agent_runs()


@app.route("/api/agent/ctx_budget", methods=["GET"])
def api_agent_ctx_budget():
    
    try:
        win = _llm.ctx_limit("assistant", model=_agent_llm_model())
        window = int(win) if win else None
    except Exception:
        window = None
    try:
        mo = _llm.max_output_for("assistant", AGENT_MAX_TOKENS, model=_agent_llm_model())
        max_output = int(mo) if mo else None
    except Exception:
        max_output = None
    return jsonify({"window": window, "maxOutput": max_output})


@app.route("/api/agent_stream", methods=["POST"])
def api_agent_stream():
    
    if not _cfg_key():
        return jsonify({"error": "尚未配置访问密钥。请点击左侧「服务商设置」填入接口地址与密钥。"}), 500
    _assist_ok, _assist_reason = _llm.configured("assistant")
    if not _assist_ok:
        return jsonify({"error": _assist_reason}), 500
    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()
    if not text:
        return jsonify({"error": "请输入内容。"}), 400
    session_id = data.get("sessionId")
    assets = _agent_normalize_assets(data.get("assets"))
    _missing_assets = _agent_missing_local_assets(assets)
    if _missing_assets:
        return jsonify({"error": _agent_missing_assets_error(_missing_assets)}), 400

    _ov_win, _ov_out = _agent_ctx_override(data)


    messages = [{"role": "system", "content": AGENT_SYSTEM_PROMPT}]
    messages.append({"role": "system", "content": _agent_capability_manifest()})
    manifest = _agent_asset_manifest(assets)
    if manifest:
        messages.append({"role": "system", "content": manifest})



    _hist, _plan_armed, _hsrc = _agent_authoritative_history(session_id, data.get("history"))
    print(f"[agent] 会话 {session_id} 上下文来源={_hsrc} 条数={len(_hist)} 闸门={_plan_armed}", flush=True)
    _agent_history_messages(messages, _hist, session_id, _ov_win, _ov_out)
    messages.append({"role": "user", "content": _agent_user_message(text, assets, _ov_win)})




    ctx_usage = _agent_ctx_usage(messages, session_id, _ov_win, _ov_out, tools=_agent_tools())

    run_id = _runst.create(session_id)
    _agent_usage_ctx_set(run_id, ctx_usage)
    q = _run_sub(run_id)
    _threading.Thread(target=_agent_run_pipeline,
                      args=(run_id, messages, session_id, _plan_armed),
                      daemon=True, name=f"agent-run-{run_id}").start()

    def gen():
        try:
            yield _sse({"type": "run", "id": run_id})
            yield _sse({"type": "ctx_usage", **ctx_usage})
            while True:
                try:
                    ev = q.get(timeout=2.0)
                except _queue.Empty:
                    yield ": ping\n\n"
                    continue
                if ev is None:
                    return
                if ev.get("type") in ("done", "error"):



                    _fev = _agent_usage_final_ev(run_id, ctx_usage)
                    if _fev:
                        yield _sse(_fev)
                yield _sse(ev)
                if ev.get("type") in ("done", "error"):
                    return
        finally:
            _run_unsub(run_id, q)

    return Response(gen(), headers=_SSE_HEADERS)


@app.route("/api/agent_run/<run_id>/cancel", methods=["POST"])
def api_agent_run_cancel(run_id):
    
    row = _runst.get(run_id)
    if not row:
        return jsonify({"error": "回合不存在或已过期"}), 404
    st = row.get("status")
    if st in _runst.TERMINAL:
        return jsonify({"ok": True, "status": st, "note": "回合已终结，无需叫停"})
    _runst.cancel(run_id)
    _mark_task_canceled(run_id)






    _kids = cancel_child_tasks(run_id)



    _state = ((_runst.get(run_id) or {}).get("state") or {})
    _remote = []
    for _v in list(_state.get("videos") or []):
        _vid, _m = _v.get("video_id"), str(_v.get("model") or "")
        if not _vid:
            continue
        try:
            if _xgprov.is_video_model(_m) or _v.get("upstream") == "comfyui":
                _ok, _err = _xgprov.cancel(_vid)
                _remote.append({"video_id": _vid, "upstream": "comfyui",
                                "ok": bool(_ok), "error": None if _ok else _err})
            else:
                _remote.append({"video_id": _vid, "upstream": _v.get("upstream") or _m,
                                "ok": False,
                                "error": "该视频上游没有任务撤回接口，已提交的那次无法收回"})
        except Exception as _e:
            _remote.append({"video_id": _vid, "upstream": _m, "ok": False,
                            "error": "%s: %s" % (type(_e).__name__, _e)})
    _n_pulled = sum(1 for r in _remote if r.get("ok"))
    _runst.mark(run_id, status="canceled", error="用户已停止（服务端已终止，不再提交新任务）")

    _run_pub(run_id, {"type": "canceled", "run_id": run_id,
                      "text": "已按你的要求停止：后续不再提交、不再轮询上游",
                      "children_canceled": [{"tid": _t, "kind": _k} for _t, _k in _kids],
                      "remote_cancel": _remote})
    return jsonify({"ok": True, "status": "canceled",
                    "children_canceled": [{"tid": _t, "kind": _k} for _t, _k in _kids],
                    "remote_cancel": _remote,
                    "remote_pulled": _n_pulled})


@app.route("/api/agent_run/<run_id>/stream", methods=["GET"])
def api_agent_run_stream(run_id):
    
    row = _runst.get(run_id)
    if not row:
        return jsonify({"error": "任务不存在或已过期"}), 404

    def gen():
        last_sig = None
        t0 = time.time()
        while True:
            row = _runst.get(run_id)
            if not row:
                yield _sse({"type": "error", "error": "任务记录已丢失"})
                return
            sig = json.dumps([row.get("status"), row.get("state")], ensure_ascii=False)
            if sig != last_sig:
                last_sig = sig
                for ev in _run_snapshot_events(row):
                    yield _sse(ev)
                    if ev.get("type") in ("done", "error"):
                        return
            if row.get("status") in _runst.TERMINAL:
                return
            if time.time() - t0 > 7200:
                yield _sse({"type": "error", "error": "任务跟踪超时，请刷新页面重试"})
                return
            time.sleep(1.5)
            yield ": ping\n\n"

    return Response(gen(), headers=_SSE_HEADERS)


@app.route("/api/agent_runs/active", methods=["GET"])
def api_agent_runs_active():
    
    sid = request.args.get("sessionId") or ""


    include_terminal = request.args.get("includeTerminal") in ("1", "true", "yes")
    row = _runst.active_by_session(sid, include_terminal=include_terminal)
    if not row:
        return jsonify({"run": None})
    return jsonify({"run": {"id": row["id"], "status": row["status"],
                            "tool_name": row.get("tool_name"),
                            "createdAt": row.get("created_at")}})
@app.route("/api/agent", methods=["POST"])
def api_agent():
    
    if not _cfg_key():
        return jsonify({"error": "尚未配置访问密钥。请点击左侧「服务商设置」填入接口地址与密钥。"}), 500
    _assist_ok, _assist_reason = _llm.configured("assistant")
    if not _assist_ok:
        return jsonify({"error": _assist_reason}), 500

    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()
    if not text:
        return jsonify({"error": "请输入内容。"}), 400

    session_id = data.get("sessionId")
    assets = _agent_normalize_assets(data.get("assets"))
    _missing_assets = _agent_missing_local_assets(assets)
    if _missing_assets:
        return jsonify({"error": _agent_missing_assets_error(_missing_assets)}), 400

    _ov_win, _ov_out = _agent_ctx_override(data)




    messages = [{"role": "system", "content": AGENT_SYSTEM_PROMPT}]
    messages.append({"role": "system", "content": _agent_capability_manifest()})
    manifest = _agent_asset_manifest(assets)
    if manifest:
        messages.append({"role": "system", "content": manifest})

    _hist, _plan_armed, _hsrc = _agent_authoritative_history(session_id, data.get("history"))
    print(f"[agent] 会话 {session_id} 上下文来源={_hsrc} 条数={len(_hist)} 闸门={_plan_armed}", flush=True)
    _agent_history_messages(messages, _hist, session_id, _ov_win, _ov_out)
    messages.append({"role": "user", "content": _agent_user_message(text, assets, _ov_win)})

    trace = [_turn_ev("think", "running")]




    _allow_tools = data.get("tools") is not False




    body, err = _llm_chat_completions(messages, tools=_agent_tools() if _allow_tools else None,
                                      tool_choice="auto" if _allow_tools else None,
                                      model=_agent_llm_model(),
                                      max_tokens=_llm.max_output_for("assistant", AGENT_MAX_TOKENS, model=_agent_llm_model()),
                                      timeout=(60, 900))
    if err:
        return jsonify({"error": err}), 502

    choice = (body.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    content = (msg.get("content") or "").strip()
    tool_calls = msg.get("tool_calls") or []

    think = (msg.get("reasoning_content") or "").strip()
    if not think:
        think, content = _agent_split_think(content)



    _sp = next((tc for tc in tool_calls
                if (tc.get("function") or {}).get("name") == "read_screenplay_rules"), None)
    if _sp:
        try:
            _raw = (_sp.get("function") or {}).get("arguments") or "{}"
            _args = json.loads(_raw) if isinstance(_raw, str) else (_raw or {})
            _stage = str(_args.get("stage") or "").strip()
            if _stage not in _SCREENPLAY_RULES:
                raise ValueError("未知剧本阶段：%s" % _stage)
            _rules_file = os.path.basename(_SCREENPLAY_RULES[_stage])
            _rules_name = os.path.splitext(_rules_file)[0]
            trace.append(_turn_ev("think", "done"))
            trace.append(_turn_ev("rules", "running", detail=_turn_detail_rules(_stage),
                                  raw=_rules_name))

            def _on_rules_loaded_nonstream(st):
                trace.append(_turn_ev("rules", "done"))
                trace.append(_turn_ev("write", "running", label=_turn_label_write(st)))

            _say, _think2 = _screenplay_second_pass(messages, _sp, _stage, _on_rules_loaded_nonstream)
        except Exception as e:
            return jsonify({"error": "读取创作规则失败：%s" % e}), 502


        trace.append(_turn_ev("write", "done", label=_turn_label_write_done(_stage)))
        return jsonify({"ok": True, "kind": "text", "text": _say,
                        "think": _think2, "summary": "", "items": [], "stage": _stage,
                        "turn": trace,
                        **_agent_llm_tag()})


    if not tool_calls:


        trace.append(_turn_ev("think", "done"))
        trace.append(_turn_ev("write", "done"))
        return jsonify({
            "ok": True, "kind": "text",
            "text": content or "（模型没有返回内容。若想生成，可把需求说得更具体，或切到手动模式。）",
            "think": think,
            "summary": "", "items": [], "turn": trace,
            **_agent_llm_tag(),
        })


    _names = [((tc.get("function") or {}).get("name") or "") for tc in tool_calls]
    trace.append(_turn_ev("think", "done"))
    trace.append(_turn_ev("tools", "running",
                          label=_turn_label("tools", "running"),
                          detail="%d 个工具" % len(tool_calls),
                          raw=" ".join(n for n in _names if n)))

    parsed = []
    for tc in tool_calls:
        fn = tc.get("function") or {}
        name = fn.get("name") or ""
        raw_args = fn.get("arguments") or "{}"
        try:
            args = json.loads(raw_args) if isinstance(raw_args, str) else (raw_args or {})
        except Exception:
            parsed.append((None, None, {"kind": "error",
                                        "error": f"参数解析失败：{str(raw_args)[:120]}"}))
            continue
        parsed.append((name, args, None))



    if any(n in AGENT_CONFIRM_TOOLS for n, _a, _e in parsed) \
            and not _plan_armed:
        _plan = _agent_plan_text(parsed)

        trace.append(_turn_ev("tools", "pending", label="等待确认", kind="tool",
                              detail="%d 个工具待执行" % len([n for n, _a, _e in parsed if n])))
        trace.append(_turn_ev("finish", "done"))
        return jsonify({"ok": True, "kind": "text", "text": _plan, "think": think,
                        "summary": "", "items": [], "turn": trace,
                        **_agent_llm_tag()})
    items = []
    _opt_text = None

    def _tool_call_ev(idx, name, args, pre_err=None):
        
        _key = _tool_turn_key(name, idx + 1)
        _parent = _turn_id("tools")
        _pt = _turn_params(name, args or {})
        if pre_err is not None:
            trace.append(_turn_ev(_key, "error", label=_tool_label(name, "error"),
                                  raw=name or "", detail="参数解析失败", kind="tool",
                                  parent=_parent,
                                  result={"ok": False,
                                          "error": str(pre_err.get("error") or "")[:120]}))
            return pre_err
        trace.append(_turn_ev(_key, "running", label=_tool_label(name, "running"),
                              raw=name or "", detail=_turn_params_text(_pt), kind="tool",
                              parent=_parent, params=_pt))
        _it, _ok = _agent_run_tool(name, args, session_id)
        _failed = (not _ok) or (isinstance(_it, dict) and _it.get("kind") == "error")
        _err = str((_it or {}).get("error") or "")[:120]
        trace.append(_turn_ev(_key, "error" if _failed else "done",
                              label=_tool_label(name, "error" if _failed else "done"),
                              raw=name or "",
                              detail=(("失败 · " + _turn_params_text(_pt)) if _pt else "失败")
                                     if _failed else _turn_params_text(_pt),
                              kind="tool", parent=_parent, params=_pt,
                              result={"ok": not _failed, "error": _err} if _failed
                                     else {"ok": True}))
        return _it


    for _idx, (_name, _args, _pre_err) in enumerate(parsed):
        if _name == "optimize_h3_prompt" and _pre_err is None:
            _it = _tool_call_ev(_idx, _name, _args)
            if _it and _it.get("kind") == "h3_optimize" and _it.get("text"):
                _opt_text = _it["text"]
            items.append(_it)
    for _idx, (_name, _args, _pre_err) in enumerate(parsed):
        if _name == "optimize_h3_prompt" and _pre_err is None:
            continue
        if _name == "generate_video" and _opt_text:
            _args = dict(_args)
            _args["prompt"] = _opt_text
        items.append(_tool_call_ev(_idx, _name, _args, _pre_err))

    _n_err = sum(1 for i in items if i.get("kind") == "error")
    _n_ok = sum(1 for i in items if i.get("kind") != "error")
    _t_state = "error" if (_n_err and not _n_ok) else ("warn" if _n_err else "done")
    _t_verdict = _tools_verdict(_n_ok, _n_err)
    trace.append(_turn_ev("tools", _t_state, detail="%d 个工具" % len(tool_calls), kind="tool",
                          label=_turn_label("tools", _t_state),
                          raw=" ".join(n for n in _names if n),
                          result={"ok": _n_err == 0, "okCount": _n_ok,
                                  "errorCount": _n_err, "verdict": _t_verdict}))

    _second_text = ""
    _finish_set = False
    if _agent_need_tool_second_pass(_names):
        _calls = [{"id": tc.get("id") or ("call_%d" % i),
                   "name": ((tc.get("function") or {}).get("name") or ""),
                   "arguments": ((tc.get("function") or {}).get("arguments") or "{}")}
                  for i, tc in enumerate(tool_calls)]
        trace.append(_turn_ev("finish", "running"))
        try:
            _second_text, _ = _agent_tool_second_pass(messages, _calls, items,
                                                      first_content=content)
        except Exception as e:
            _second_text = ""
            _finish_set = True
            trace.append(_turn_ev("finish", "warn", detail="已降级为本地摘要",
                                  result={"ok": True, "degraded": True, "error": str(e)[:120]}))
            print(f"[agent] 非流式工具轮第二跳失败，回退 summary：{e}", flush=True)
    if not _finish_set:
        trace.append(_turn_ev("finish", "done"))

    ok_items = [i for i in items if i.get("kind") in ("video", "image", "audio", "longvideo_job", "longvideo_assets", "h3_optimize")]
    if len(ok_items) == 1 and len(items) == 1:
        kind = ok_items[0]["kind"]
    elif ok_items:
        kind = "multi"
    else:
        kind = "error"


    if kind == "video":
        it = ok_items[0]
        summary = f"已提交视频生成（{it.get('mode') or 'text'} 模式 · {it.get('seconds') or '5'} 秒）。"
    elif kind == "image":
        summary = "已提交图片生成。"
    elif kind == "longvideo_job":
        it = ok_items[0]
        summary = f"已创建长视频任务《{it.get('name')}》，点击前往长视频工作台继续。"
    elif kind == "longvideo_assets":
        summary = f"已登记 {len(ok_items)} 批素材到长视频任务。"
    elif kind == "multi":

        _n = sum(1 for i in ok_items if i.get("kind") != "h3_optimize")
        summary = f"已提交 {_n} 个生成任务。" if _n else ""
    elif kind == "h3_optimize":
        summary = ""
    else:
        first_err = next((i.get("error") for i in items if i.get("error")), "工具执行失败")
        summary = f"生成失败：{first_err}"


    _agent_record_turn(session_id, "nostream_" + session_id + "_" + str(int(time.time())),
                       messages, {"text": _second_text or content, "summary": summary})
    return jsonify({"ok": True, "kind": kind, "text": _second_text or content, "think": think,
                    "summary": summary, "items": items, "turn": trace,
                    **_agent_llm_tag()})
@app.route("/api/agent_sessions", methods=["GET"])
def api_agent_sessions_get():
    
    return jsonify(_load_agent_sessions())
@app.route("/api/agent_sessions", methods=["POST"])
def api_agent_sessions_post():
    
    data = request.get_json(silent=True) or {}
    sessions = data.get("sessions")
    if not isinstance(sessions, list):
        return {"error": "sessions 必须是数组。"}, 400
    if not sessions and not bool(data.get("force")):
        if _load_agent_sessions().get("sessions"):
            return jsonify({"ok": True, "skipped": True, "reason": "refuse-empty-overwrite"})
    _save_agent_sessions({
        "sessions": [s for s in sessions if isinstance(s, dict) and "id" in s],
        "currentId": data.get("currentId"),
        "force": bool(data.get("force")),
    })
    return jsonify({"ok": True, "count": len(sessions)})
@app.route("/api/agent_sessions/<sid>", methods=["DELETE"])
def api_agent_delete_session(sid):
    
    res = _delete_agent_session(sid)
    if not res.get("existed"):

        return jsonify(dict(res, ok=True, note="already-gone"))
    return jsonify(res)
@app.route("/api/task/<tid>")
def api_task(tid):
    
    with _TASKS_LOCK:
        d = _load_tasks()
    rec = d.get("tasks", {}).get(tid)
    if not rec:
        return jsonify({"error": f"未找到任务 {tid}"}), 404
    return jsonify({
        "task_id": rec.get("id"),
        "kind": rec.get("kind"),
        "model": rec.get("model"),
        "status": rec.get("status"),
        "video_url": rec.get("video_url"),
        "image_urls": rec.get("image_urls"),
        "error": rec.get("error"),
        "video_id": rec.get("video_id"),
        "created_at": rec.get("created_at"),
        "finished_at": rec.get("finished_at"),



        "submitted_at": rec.get("submitted_at"),
        "stage": _task_stage(rec),
        "queue_pos": _queue_depth(tid),

        "busy_reason": rec.get("busy_reason"),
        "busy_count": int(rec.get("busy_count") or 0),


        "derive_url": rec.get("derive_url"),
        "derive_name": rec.get("derive_name"),
        "derive_type": rec.get("derive_type"),
        "derive_info": rec.get("derive_info"),
        "progress": rec.get("progress"),
    })
@app.route("/api/task/cancel", methods=["POST"])
def api_task_cancel():
    
    data = request.get_json(silent=True) or {}
    tid = str(data.get("task_id") or "").strip()
    if not tid:
        return jsonify({"error": "缺少 task_id"}), 400
    rec = _get_task(tid)
    if not rec:
        return jsonify({"error": f"未找到任务 {tid}"}), 404
    st = rec.get("status")
    if st in ("completed", "failed"):
        return jsonify({"ok": True, "status": st, "note": "任务已终结，无需取消"})
    _mark_task_canceled(tid)
    _update_task(tid, status="cancelled",
                 error="用户取消（服务端已收到，worker 不再继续）",
                 finished_at=time.time())
    return jsonify({"ok": True, "status": "cancelled"})





_DERIVE_KINDS = ("depth", "frame_head", "frame_tail", "audio", "frame_at")
_DERIVE_MODEL = {"depth": "depth-anything-v2-small", "frame_head": "ffmpeg",
                 "frame_tail": "ffmpeg", "audio": "ffmpeg", "frame_at": "ffmpeg"}


@app.route("/api/canvas/derive", methods=["POST"])
def api_canvas_derive():
    
    data = request.get_json(silent=True) or {}
    kind = str(data.get("kind") or "").strip()
    src_url = str(data.get("url") or data.get("src") or "").strip()
    if kind not in _DERIVE_KINDS:
        return jsonify({"error": f"未知的派生类型「{kind}」"}), 400
    name = _assets_store.asset_name_of(src_url)
    if not name:
        return jsonify({"error": "只能对本站素材做派生（源必须是 /assets/ 下的文件）"}), 400
    src_path = _resolve_asset_file(name)
    if not src_path:
        return jsonify({"error": "源素材文件不存在（可能已被删除）"}), 404

    payload = {"kind": kind, "src": "/assets/" + name}
    if kind == "frame_at":

        try:
            payload["at"] = float(data.get("at"))
        except (TypeError, ValueError):
            return jsonify({"error": "缺少取帧落点（at）"}), 400
    session_id = data.get("session_id")

    if kind != "depth":

        try:
            with _core_mod._DERIVE_SYNC_LOCK:
                out = _core_mod.derive_produce(kind, name, payload, session_id=session_id)
        except Exception as e:
            msg = str(e) or type(e).__name__

            code = "no_audio" if kind == "audio" and ("音轨" in msg or "audio" in msg.lower()) else None
            body = {"error": msg[:200]}
            if code:
                body["code"] = code
            return jsonify(body), (400 if code else 500)
        return jsonify({"ok": True, "sync": True, "kind": kind,
                        "url": out["url"], "name": out["name"], "type": out["type"]})



    st = _depth_env.probe()
    if not st["ok"]:
        return jsonify({"error": st["reason"], "code": "depth_unavailable"}), 503
    short = int(data.get("short") or 518)
    payload["short"] = short if short in (518, 700) else 518

    tid, _rec = _core_mod._create_task("derive", _DERIVE_MODEL.get(kind, "ffmpeg"),
                                       payload, media_hint="video",
                                       session_id=session_id)
    return jsonify({"ok": True, "task_id": tid, "kind": kind, "src": payload["src"]})



@app.route("/api/canvas/media-probe")
def api_canvas_media_probe():
    
    url = (request.args.get("url") or "").strip()
    name = _assets_store.asset_name_of(url)
    path = _resolve_asset_file(name) if name else None
    if not path:
        return jsonify({"ok": False, "error": "not_asset"})
    try:
        return jsonify(dict(_depthmod.probe_video(path), ok=True))
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)[:120]})


@app.route("/api/canvas/depth-status")
def api_canvas_depth_status():
    
    st = _depth_env.probe()
    return jsonify({
        "ok": bool(st["ok"]),
        "reason": st["reason"],
        "setup": "" if st["ok"] else st["setup_cmd"],
        "boot": _depth_boot.status(),
    })


@app.route("/api/tasks")
def api_tasks():
    
    with _TASKS_LOCK:
        d = _load_tasks()
    rows = []
    for tid, rec in d.get("tasks", {}).items():
        rows.append({
            "task_id": tid,
            "kind": rec.get("kind"),
            "status": rec.get("status"),
            "model": rec.get("model"),
            "video_id": rec.get("video_id"),
            "created_at": rec.get("created_at"),
            "finished_at": rec.get("finished_at"),

            "submitted_at": rec.get("submitted_at"),
            "stage": _task_stage(rec),
            "busy_count": int(rec.get("busy_count") or 0),
            "has_result": bool(rec.get("video_url") or rec.get("image_urls")),
        })

    rows.sort(key=lambda r: (r.get("created_at") or 0), reverse=True)
    return jsonify({"count": len(rows), "tasks": rows})
def _backfill_video_history(video_id, video_url, model_name):
    
    rows = _load_history()
    matched = None
    for r in rows:
        if r.get("video_id") == video_id:
            r["status"] = "completed"
            r["video_url"] = video_url

            r["finished_at"] = r.get("finished_at") or time.time()
            matched = r
            break
    _save_history(rows)

    if matched:
        _sync_result_to_session(
            session_id=matched.get("sessionId"),
            dedup_key=video_id,
            kind="video",
            model=matched.get("model") or model_name,
            media_url=video_url,
            prompt=matched.get("prompt", ""),
            params=matched.get("params"),
            assets=matched.get("assets"),
            started_at=matched.get("created_at"),
            finished_at=matched.get("finished_at"),
        )


def _find_history_by_video_id(video_id):
    
    for r in _load_history():
        if r.get("video_id") == video_id:
            return r
    return None


def _video_ref_media(data):
    
    out = {}
    for key in ("images", "audios", "videos"):
        v = (data or {}).get(key)
        if isinstance(v, (list, tuple)):
            lst = [str(x) for x in v if x]
        elif isinstance(v, str) and v.strip():
            lst = [v.strip()]
        else:
            lst = []
        if lst:
            out[key] = lst
    return out


def _video_provenance(row, model_name=None):
    
    row = row or {}
    prov = dict(row.get("params") or {})
    prov["prompt"] = row.get("prompt") or ""
    prov["model"] = row.get("model") or (model_name or "")
    if row.get("mode"):
        prov["mode"] = row["mode"]
    return prov


def _finalize_video_result(video_id, video_url, model_name, prefix="vid"):
    
    matched = _find_history_by_video_id(video_id)
    prior = (matched or {}).get("video_url") or ""
    if prior and _assets_store.asset_name_of(prior):
        local = prior
    else:
        local = _persist_generated_video(video_url, prefix=prefix)




    _register_generated_video(local,
                              payload=_video_provenance(matched, model_name),
                              session_id=(matched or {}).get("sessionId"),


                              origin_view=(matched or {}).get("origin_view"))
    _backfill_video_history(video_id, local, model_name)
    return local


def _ark_video_status(video_id, model_name):
    
    base = (_arkprov.get("base_url") or "").rstrip("/")
    key = _arkprov.get("api_key") or ""
    if not key:
        return jsonify({"error": "尚未配置访问密钥。请点击左侧「服务商设置」填入密钥（当前任务状态无法查询）。"}), 502
    try:
        resp = requests.get(
            f"{base}/contents/generations/tasks/{video_id}",
            headers={"Authorization": f"Bearer {key}"},
            timeout=(10, 30),
        )
    except requests.RequestException as e:
        return jsonify({"error": f"查询失败：{e}"}), 502
    try:
        body = resp.json()
    except Exception:
        return jsonify({"error": f"无法解析查询结果：{resp.text[:160]}"}), 502
    if resp.status_code == 404:
        return jsonify({"status": "failed", "video_url": None,
                        "error": "方舟任务不存在或已被清理（任务记录保留期有限）。", "raw": body})
    if resp.status_code != 200:
        try:
            _e = body.get("error")
            msg = (_e.get("message") if isinstance(_e, dict) else _e) or resp.text[:160]
        except Exception:
            msg = resp.text[:160]
        return jsonify({"error": f"方舟查询失败（{resp.status_code}）：{msg}"}), resp.status_code

    raw_status = str(body.get("status") or "").lower()
    status = {"queued": "processing", "running": "processing",
              "succeeded": "completed", "failed": "failed",
              "expired": "failed", "cancelled": "failed"}.get(raw_status, "processing")
    video_url = (body.get("content") or {}).get("video_url")
    err_msg = None
    if status == "failed":
        _e = body.get("error")
        err_msg = (_e.get("message") if isinstance(_e, dict) else _e) or {
            "expired": "方舟任务超时过期。", "cancelled": "方舟任务已取消。",
        }.get(raw_status, f"方舟生成失败（{raw_status or '未知状态'}）。")

    if status == "completed" and video_url:

        video_url = _finalize_video_result(video_id, video_url, model_name, prefix="ark")

    return jsonify({"status": status, "video_url": video_url, "error": err_msg, "raw": body})


def _wan_video_status(video_id, model_name):
    
    key = _wanprov.api_key()
    if not key:
        return jsonify({"error": "尚未配置访问密钥。请点击左侧「服务商设置」填入密钥（当前任务状态无法查询）。"}), 502
    try:
        resp = requests.get(_wanprov.task_url(video_id),
                            headers={"Authorization": f"Bearer {key}"},
                            timeout=(10, 30))
    except requests.RequestException as e:
        return jsonify({"error": f"查询失败：{e}"}), 502
    try:
        body = resp.json()
    except Exception:
        return jsonify({"error": f"无法解析查询结果：{resp.text[:160]}"}), 502
    if resp.status_code != 200:
        try:
            msg = body.get("message") or body.get("code") or resp.text[:160]
        except Exception:
            msg = resp.text[:160]
        return jsonify({"error": f"百炼查询失败（{resp.status_code}）：{msg}"}), resp.status_code
    status, video_url, err_msg = _wanprov.parse_status(body)
    if status == "completed" and video_url:
        video_url = _finalize_video_result(video_id, video_url, model_name, prefix="wan")
    return jsonify({"status": status, "video_url": video_url, "error": err_msg, "raw": body})


def _sand_video_status(video_id, model_name):
    
    key = _sandprov.api_key()
    if not key:
        return jsonify({"error": "尚未配置访问密钥。请点击左侧「服务商设置」填入密钥（当前任务状态无法查询）。"}), 502
    try:
        resp = requests.get(_sandprov.task_url(video_id),
                            headers={"Authorization": f"Bearer {key}"},
                            timeout=(10, 30))
    except requests.RequestException as e:
        return jsonify({"error": f"查询失败：{e}"}), 502
    try:
        body = resp.json()
    except Exception:
        return jsonify({"error": f"无法解析查询结果：{resp.text[:160]}"}), 502
    if resp.status_code == 404:
        return jsonify({"status": "failed", "video_url": None,
                        "error": "Sand AI 任务不存在或已被清理。", "raw": body})
    if resp.status_code != 200:
        try:
            _e = body.get("error")
            msg = (_e.get("message") if isinstance(_e, dict) else _e) or resp.text[:160]
        except Exception:
            msg = resp.text[:160]
        return jsonify({"error": f"Sand AI 查询失败（{resp.status_code}）：{msg}"}), resp.status_code
    status, video_url, err_msg = _sandprov.parse_status(body)
    if status == "completed" and video_url:
        video_url = _finalize_video_result(video_id, video_url, model_name, prefix="sand")
    return jsonify({"status": status, "video_url": video_url, "error": err_msg, "raw": body})


@app.route("/api/status")
def api_status():
    video_id = request.args.get("video_id")
    if not video_id:
        return jsonify({"error": "缺少 video_id 参数。"}), 400

    model_name = request.args.get(
        "model_name",
        (_provider.get("video_models") or ["agnes-video-2.5-flash"])[0],
    )




    if _arkprov.is_video_model(model_name) or str(video_id).startswith("cgt"):
        return _ark_video_status(video_id, model_name)


    if _xgprov.is_video_model(model_name) or (_find_history_by_video_id(video_id) or {}).get("upstream") == "comfyui":
        return _comfyui_video_status(video_id, model_name)



    if _wanprov.is_video_model(model_name) or (
            (_find_history_by_video_id(video_id) or {}).get("upstream") == "wan"):
        return _wan_video_status(video_id, model_name)



    if _sandprov.is_video_model(model_name) or (
            (_find_history_by_video_id(video_id) or {}).get("upstream") == "sand"):
        return _sand_video_status(video_id, model_name)

    try:
        resp = _AGNES_SESSION.get(
            _cfg_poll(),
            params={"video_id": video_id, "model_name": model_name},
            headers={"Authorization": f"Bearer {_cfg_key()}"},
            timeout=30,
        )
    except requests.RequestException as e:
        return jsonify({"error": f"查询失败：{e}"}), 502

    try:
        body = resp.json()
    except Exception:
        return jsonify({"error": f"无法解析查询结果：{resp.text}"}), 502

    status = body.get("status") or body.get("task_status") or "processing"

    video_url = (
        (body.get("metadata") or {}).get("url")
        or body.get("video_url")
        or body.get("url")
        or (body.get("result") or {}).get("video_url")
    )


    if status in ("completed", "success", "done") and video_url:
        video_url = _finalize_video_result(video_id, video_url, model_name)

    return jsonify({
        "status": status,
        "video_url": video_url,
        "error": body.get("error"),
        "raw": body,
    })
@app.route("/api/history")
def api_history():
    rows = _load_history()

    out = []
    for r in rows:
        out.append({
            "id": r.get("id"),
            "model": r.get("model"),
            "mode": r.get("mode"),
            "prompt": r.get("prompt"),
            "params": r.get("params"),
            "assets": r.get("assets"),
            "created_at": r.get("created_at"),
            "video_url": r.get("video_url"),
            "status": r.get("status"),
        })
    return jsonify(out)
@app.route("/api/result/<rid>")
def api_result(rid):
    rows = _load_history()
    for r in rows:
        if r.get("id") == rid:
            return jsonify({
                "id": r.get("id"),
                "model": r.get("model"),
                "mode": r.get("mode"),
                "prompt": r.get("prompt"),
                "params": r.get("params"),
                "assets": r.get("assets"),
                "created_at": r.get("created_at"),
                "video_url": r.get("video_url"),
                "status": r.get("status"),
            })
    return jsonify({"error": "未找到该生成记录。"}), 404
@app.route("/api/sessions", methods=["GET"])
def api_get_sessions():


    return jsonify(_load_sessions())
@app.route("/api/sessions", methods=["POST"])
def api_post_sessions():
    data = request.get_json(silent=True) or {}
    sessions = data.get("sessions")
    current_id = data.get("currentId")
    if not isinstance(sessions, list):
        return jsonify({"error": "sessions 必须是数组。"}), 400


    if not sessions and not bool(data.get("force")):
        if _load_sessions().get("sessions"):
            return jsonify({"ok": True, "skipped": True, "reason": "refuse-empty-overwrite"})
    clean = []
    _dropped_total, _big_total = 0, []
    for s in sessions:
        if not isinstance(s, dict) or "id" not in s:
            continue
        s.setdefault("name", "未命名会话")
        s.setdefault("createdAt", int(time.time() * 1000))
        s.setdefault("messages", [])





        s["messages"], _d, _b = _msgst.sanitize_messages(s.get("messages"))
        _dropped_total += _d
        _big_total.extend(_b)
        clean.append(s)
    if _big_total:
        print("[warn] 会话消息里出现过大的条目（未丢弃，仅告警）：%s" % (_big_total,))
    _save_sessions({"sessions": clean, "currentId": current_id})
    return jsonify({"ok": True, "count": len(clean)})
@app.route("/api/sessions/<sid>", methods=["DELETE"])
def api_delete_session(sid):
    
    _ensure_db()
    with_assets = str(request.args.get("with_assets") or "") in ("1", "true", "yes")
    _urls, _ntask, _nhist = [], 0, 0
    _child = {"image_jobs": 0, "asset_content": 0}
    _asset_names, _assets_res = [], None
    with _DB_LOCK:
        conn = _db_conn()
        try:
            before = conn.execute("SELECT data FROM sessions WHERE id=?", (sid,)).fetchone()
            if before:
                _urls = _mgc.urls_in(before["data"])

            if with_assets:
                _asset_names = [a["name"] for a in _assets_store.session_assets(sid)]

            tids = []
            for r in conn.execute("SELECT tid, data FROM tasks"):
                try:
                    if json.loads(r["data"] or "{}").get("session_id") == sid:
                        tids.append(r["tid"])
                except Exception:
                    continue
            for t in tids:
                conn.execute("DELETE FROM tasks WHERE tid=?", (t,))
            _ntask = len(tids)


            _child = _core_mod._purge_session_children(conn, sid, tids)

            _h0 = conn.execute("SELECT COUNT(*) AS c FROM history").fetchone()["c"]
            _urls.extend(_core_mod._purge_history_rows(conn, [sid]))
            _nhist = _h0 - conn.execute("SELECT COUNT(*) AS c FROM history").fetchone()["c"]
            conn.execute("DELETE FROM sessions WHERE id=?", (sid,))


            cur = conn.execute("SELECT value FROM meta WHERE key='currentId'").fetchone()
            new_cur = cur["value"] if cur else None
            if new_cur == sid:
                first = conn.execute(
                    "SELECT id FROM sessions ORDER BY created_at DESC LIMIT 1"
                ).fetchone()
                new_cur = first["id"] if first else None
                conn.execute(
                    "INSERT INTO meta(key, value) VALUES('currentId', ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (new_cur,),
                )
            conn.commit()
            existed = before is not None
        finally:
            conn.close()




    _freed, _freed_n = 0, 0


    if with_assets and _asset_names:
        try:
            _assets_res = _assets_store.delete_names(_asset_names)
        except Exception as e:
            print(f"[warn] 删会话时移除资产库条目失败（不影响删会话）：{e}")
    return jsonify({"ok": True, "deleted": existed, "currentId": new_cur,
                    "tasksRemoved": _ntask, "historyRemoved": _nhist,
                    "childrenRemoved": _child,
                    "filesRemoved": _freed_n, "bytesFreed": _freed,
                    "assetsRemoved": (_assets_res or {}).get("count", 0),
                    "assetsFilesPurged": (_assets_res or {}).get("purged_count", 0),
                    "assetsBytesFreed": (_assets_res or {}).get("bytes_freed", 0),
                    "assetsStillReferenced": (_assets_res or {}).get("still_referenced", {})})


@app.route("/api/media/reclaim", methods=["POST"])
def api_media_reclaim():
    
    data = request.get_json(silent=True) or {}
    urls = data.get("urls") or []
    if not isinstance(urls, list):
        return jsonify({"error": "urls 需为数组"}), 400
    try:
        r = _mgc.reclaim_urls(urls)
    except Exception as e:
        return jsonify({"error": f"回收失败：{type(e).__name__}: {e}"}), 500
    return jsonify({
        "ok": True,
        "removed": [{"kind": k, "name": n, "size": s} for k, n, s in r["removed"]],
        "kept": len(r["kept"]),
        "skipped": [{"kind": k, "name": n, "why": w} for k, n, w in r["skipped"]],
        "errors": [{"kind": k, "name": n, "why": w} for k, n, w in r["errors"]],
        "bytesFreed": sum(s for _k, _n, s in r["removed"]),
    })


def _rel_to_tts_url(rel):
    
    s = str(rel or "").replace("\\", "/").strip().lstrip("/")
    parts = [p for p in s.split("/") if p]
    if len(parts) >= 2 and parts[0] in ("voices", "tts_out", "tts_ref"):
        return "/api/tts/file/%s/%s" % (parts[0], os.path.basename(parts[1]))
    return ""


@app.route("/api/media/purge", methods=["POST"])
def api_media_purge():
    
    data = request.get_json(silent=True) or {}
    urls = data.get("urls") or []
    video_ids = data.get("videoIds") or []
    tts_job_ids = data.get("ttsJobIds") or []
    for v in (urls, video_ids, tts_job_ids):
        if not isinstance(v, list):
            return jsonify({"error": "urls / videoIds / ttsJobIds 均需为数组"}), 400
    _ensure_db()
    _cand = [u for u in urls if isinstance(u, str)]
    _vset = {str(x) for x in video_ids if x}
    _jset = {str(x) for x in tts_job_ids if x}
    _ntask = _nhist = _njob = 0
    with _DB_LOCK:
        conn = _db_conn()
        try:

            for tid in _vset:
                row = conn.execute("SELECT data FROM tasks WHERE tid=?", (tid,)).fetchone()
                if not row:
                    continue
                _cand.extend(_mgc.urls_in(row["data"]))
                conn.execute("DELETE FROM tasks WHERE tid=?", (tid,))
                _ntask += 1

            if _vset:
                dead = []
                for r in conn.execute("SELECT id, data FROM history"):
                    try:
                        d = json.loads(r["data"] or "{}")
                    except Exception:
                        continue
                    if str(d.get("video_id") or "") in _vset or str(r["id"] or "") in _vset:
                        _cand.extend(_mgc.urls_in(r["data"]))
                        dead.append(r["id"])
                for i in dead:
                    conn.execute("DELETE FROM history WHERE id=?", (i,))
                _nhist = len(dead)

            for jid in _jset:
                row = conn.execute("SELECT ref_path, candidates FROM jobs WHERE id=?", (jid,)).fetchone()
                if row:
                    _cand.append(_rel_to_tts_url(row["ref_path"]))
                    try:
                        for c in json.loads(row["candidates"] or "[]"):
                            if isinstance(c, dict):
                                _cand.append(c.get("url") or _rel_to_tts_url(c.get("path")))
                    except Exception:
                        pass
                    _njob += 1
                conn.execute("DELETE FROM jobs WHERE id=?", (jid,))
            conn.commit()
        finally:
            conn.close()

    try:
        r = _mgc.reclaim_urls(_cand)
    except Exception as e:
        return jsonify({"ok": True, "tasksRemoved": _ntask, "historyRemoved": _nhist,
                        "ttsJobsRemoved": _njob, "removed": [], "kept": 0, "bytesFreed": 0,
                        "warning": f"记录已删，但回收失败：{type(e).__name__}: {e}"})
    return jsonify({
        "ok": True,
        "tasksRemoved": _ntask,
        "historyRemoved": _nhist,
        "ttsJobsRemoved": _njob,
        "removed": [{"kind": k, "name": n, "size": s} for k, n, s in r["removed"]],
        "kept": len(r["kept"]),
        "bytesFreed": sum(s for _k, _n, s in r["removed"]),
    })


@app.route("/api/media/gc/scan", methods=["GET"])
def api_media_gc_scan():
    
    try:
        from core import orphan_gc
        rep = orphan_gc.scan(include_null=str(request.args.get("include_null") or "")
                             in ("1", "true", "yes"))
    except Exception as e:
        return jsonify({"error": "孤儿盘点失败：%s" % e}), 500
    return jsonify({"ok": True, "report": rep})


@app.route("/api/media/gc", methods=["POST"])
def api_media_gc():
    
    data = request.get_json(silent=True) or {}
    include_null = bool(data.get("include_null"))
    try:
        from core import orphan_gc
        res = orphan_gc.sweep_all(dry_run=False, include_null=include_null)
    except Exception as e:
        return jsonify({"ok": False, "error": "孤儿治理失败：%s" % e}), 500
    rep = res.get("report") or {}
    fr = res.get("files") or {}
    return jsonify({
        "ok": True,
        "removedRecords": res.get("removed_records", {}),
        "filesRemoved": fr.get("count", 0),
        "bytesFreed": fr.get("bytes", 0),
        "report": rep.get("counts", {}),
    })



_LV_JOBS_DIR = os.path.join(_ROOT, "storage", "longvideo_jobs")


@app.route("/api/download")
def api_download():
    url = request.args.get("url", "").strip()
    if not url:
        return jsonify({"error": "缺少 url 参数"}), 400
    try:
        from urllib.parse import urlparse
        p = urlparse(url)
    except Exception:
        return jsonify({"error": "无效的 url"}), 400



    if not p.scheme and url.startswith("/assets/"):
        _name = _safe_name(url[len("/assets/"):])
        _full = os.path.join(ASSETS_DIR, _name)
        if not os.path.isfile(_full):
            return jsonify({"error": "本地素材不存在"}), 404
        _ext, _mime = _infer_ext_and_mime(url, None)
        return send_file(_full, mimetype=_mime, as_attachment=True, download_name=_name)









    if not p.scheme and url.startswith("/api/tts/file/"):
        rel = url[len("/api/tts/file/"):].split("?")[0]
        full = _ttsclient.abs_path(rel)
        if not full or not os.path.isfile(full) or not os.path.realpath(full).startswith(
                os.path.realpath(_ttsclient._STORAGE)):
            return jsonify({"error": "音频不存在"}), 404
        _ext = os.path.splitext(full)[1].lower()
        _mime = {".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4",
                 ".ogg": "audio/ogg", ".flac": "audio/flac"}.get(_ext, "audio/mpeg")
        return send_file(full, mimetype=_mime, as_attachment=True,
                         download_name=os.path.basename(full))
    if not p.scheme and url.startswith("/api/jobs/"):
        target = _lv_job_disk_path(url)
        if target is None:
            return jsonify({"error": "不支持的任务产物路径"}), 400
        if not os.path.isfile(target):
            return jsonify({"error": "该版本文件不存在"}), 404
        return send_file(target, mimetype="video/mp4", as_attachment=True,
                         download_name=os.path.basename(target))
    host = (p.hostname or "").lower()
    if p.scheme not in ("http", "https") or not any(host == d or host.endswith("." + d) for d in DOWNLOAD_ALLOW_HOSTS):
        return jsonify({"error": "仅允许下载 Agnes 平台（agnes-ai.space）的文件；站内素材请直接使用 /assets/ 路径"}), 403

    import time as _time
    last_err = None
    r = None
    for _attempt in range(3):
        try:
            r = _AGNES_SESSION.get(url, stream=True, timeout=(10, 600))
            break
        except Exception as e:
            last_err = e
            _time.sleep(0.8 * (_attempt + 1))
    if r is None:
        return jsonify({"error": "下载失败：" + str(last_err)}), 502
    if r.status_code != 200:
        return jsonify({"error": "源文件不可用（HTTP %s）" % r.status_code}), 502

    from datetime import datetime
    ext, mime = _infer_ext_and_mime(url, r.headers.get("Content-Type"))
    fname = "Agnes_" + datetime.now().strftime("%Y%m%d_%H%M%S") + "." + ext
    headers = {
        "Content-Type": mime,
        "Content-Disposition": 'attachment; filename="%s"' % fname,
    }
    cl = r.headers.get("Content-Length")
    if cl:
        headers["Content-Length"] = cl

    def _gen():
        for chunk in r.iter_content(chunk_size=65536):
            if chunk:
                yield chunk

    return Response(_gen(), status=200, headers=headers)



_PACK_MAX_FILES = 300
_PACK_MAX_BYTES = 1024 * 1024 * 1024


@app.route("/api/download-pack", methods=["POST", "GET"])
def api_download_pack():
    
    import tempfile as _tempfile
    import zipfile as _zipfile
    from flask import after_this_request

    urls = []
    data = request.get_json(silent=True) or {}
    if isinstance(data.get("urls"), list):
        urls = [str(u) for u in data["urls"] if u]
    urls += [u for u in request.args.getlist("url") if u]

    seen, picked, skipped = set(), [], []
    for u in urls:
        if u in seen:
            continue
        seen.add(u)
        (picked if u.startswith("/assets/") else skipped).append(u)
    if not picked:
        return jsonify({"error": "没有可打包的站内产物（只支持 /assets/ 路径）"}), 400
    if len(picked) > _PACK_MAX_FILES:
        return jsonify({"error": "一次最多打包 %d 个文件（本次 %d 个），请分批下载" % (_PACK_MAX_FILES, len(picked))}), 400

    tmpdir = _tempfile.mkdtemp(prefix="dlpack_")
    tmp = os.path.join(tmpdir, "pack.zip")
    added, used, total = 0, {}, 0
    try:
        with _zipfile.ZipFile(tmp, "w", _zipfile.ZIP_DEFLATED) as z:
            for u in picked:
                name = _safe_name(u[len("/assets/"):])
                full = os.path.join(ASSETS_DIR, name)
                if not os.path.isfile(full):
                    skipped.append(u)
                    continue
                total += os.path.getsize(full)
                if total > _PACK_MAX_BYTES:
                    return jsonify({"error": "这批产物合计超过 %d MB，请分批下载" % (_PACK_MAX_BYTES // (1024 * 1024))}), 400
                arc, n = name, 2
                while arc in used:
                    stem, dot, ext = name.rpartition(".")
                    arc = (stem + "-" + str(n) + (dot + ext if dot else "")) if dot else (name + "-" + str(n))
                    n += 1
                used[arc] = 1
                z.write(full, arcname=arc)
                added += 1
    except Exception as e:
        _rm_tree(tmpdir)
        return jsonify({"error": "打包失败：%s" % e}), 500
    if not added:
        _rm_tree(tmpdir)
        return jsonify({"error": "这些产物在磁盘上都不存在", "skipped": len(skipped)}), 404

    @after_this_request
    def _cleanup(resp):
        _rm_tree(tmpdir)
        return resp

    resp = make_response(send_file(tmp, mimetype="application/zip",
                                   as_attachment=True, download_name="产物打包.zip"))
    resp.headers["X-Pack-Count"] = str(added)
    resp.headers["X-Pack-Skipped"] = str(len(skipped))
    return resp


def _rm_tree(path):
    
    try:
        for name in os.listdir(path):
            try:
                os.remove(os.path.join(path, name))
            except Exception:
                pass
        os.rmdir(path)
    except Exception:
        pass



@app.route("/api/base_style.css")
def base_style_css():
    
    f = os.path.join(_ROOT, "src", "base", "css", "base.css")
    if not os.path.exists(f):
        return jsonify(error="not found"), 404
    resp = make_response(send_file(f, mimetype="text/css"))
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    resp.headers["Pragma"] = "no-cache"
    resp.headers["Expires"] = "0"
    return resp

@app.route("/api/base_ui.js")
def base_ui_js():
    f = os.path.join(_ROOT, "src", "base", "js", "app.js")
    if not os.path.exists(f):
        return jsonify(error="not found"), 404
    resp = make_response(send_file(f, mimetype="application/javascript"))
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    resp.headers["Pragma"] = "no-cache"
    resp.headers["Expires"] = "0"
    return resp


@app.route("/api/imageedit_ui.js")
def imageedit_ui_js():
    
    f = os.path.join(_ROOT, "src", "base", "js", "imageedit.js")
    if not os.path.exists(f):
        return jsonify(error="not found"), 404
    resp = make_response(send_file(f, mimetype="application/javascript"))
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    resp.headers["Pragma"] = "no-cache"
    resp.headers["Expires"] = "0"
    return resp





@app.route("/api/provider", methods=["GET"])
def api_provider_get():
    return jsonify(_provider.config_snapshot(masked=True))

@app.route("/api/provider", methods=["POST"])
def api_provider_save():
    
    data = request.get_json(silent=True) or {}
    try:
        snap = _provider.save(data)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"ok": True, "config": snap})

@app.route("/api/provider/reset", methods=["POST"])
def api_provider_reset():
    
    return jsonify({"ok": True, "config": _provider.reset()})

@app.route("/api/provider/test", methods=["POST"])
def api_provider_test():
    
    data = request.get_json(silent=True) or {}
    draft_base = (data.get("base_url") or "").strip()
    draft_key = (data.get("api_key") or "").strip()

    if draft_key and "…" in draft_key:
        draft_key = ""
    result = _provider.test_connection(
        base_url=draft_base or None,
        api_key=draft_key or None,
    )
    return jsonify(result)






try:
    _ttsclient.init_audio_db()
except Exception as _e:
    print("[WARN] 音频表(voices/jobs)初始化失败:", _e, flush=True)



@app.route("/api/audio_ui.js")
def audio_ui_js():
    f = os.path.join(_ROOT, "src", "base", "js", "audio.js")
    if not os.path.exists(f):
        return jsonify(error="not found"), 404
    resp = make_response(send_file(f, mimetype="application/javascript"))
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    resp.headers["Pragma"] = "no-cache"
    resp.headers["Expires"] = "0"
    return resp





import server.canvas_store as _canvas_store


@app.route("/api/canvas/projects", methods=["GET"])
def api_canvas_projects_list():
    return jsonify({"projects": _canvas_store.list_projects()})


@app.route("/api/canvas/projects", methods=["POST"])
def api_canvas_projects_create():
    data = request.get_json(silent=True) or {}
    doc = _canvas_store.create_project(data.get("name"))
    return jsonify(doc)


@app.route("/api/canvas/projects/<pid>", methods=["GET"])
def api_canvas_project_get(pid):
    doc = _canvas_store.get_project(pid)
    if not doc:
        return jsonify(error="画布项目不存在"), 404
    return jsonify(doc)


@app.route("/api/canvas/projects/<pid>", methods=["PUT"])
def api_canvas_project_save(pid):
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(error="需要 JSON 文档"), 400
    doc = _canvas_store.save_project(pid, data)
    if doc is None:
        return jsonify(error="画布项目已删除，放弃写回"), 404
    return jsonify({"ok": True, "updated_at": doc["updated_at"]})


@app.route("/api/canvas/projects", methods=["DELETE"])
def api_canvas_projects_delete():
    data = request.get_json(silent=True) or {}
    n = _canvas_store.delete_projects(data.get("ids"))
    return jsonify({"deleted": n})


@app.route("/api/canvas_style.css")
def canvas_style_css():
    f = os.path.join(_ROOT, "src", "canvas", "css", "canvas.css")
    if not os.path.exists(f):
        return jsonify(error="not found"), 404
    resp = make_response(send_file(f, mimetype="text/css"))
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return resp


@app.route("/api/canvas_manager.js")
def canvas_manager_js():
    f = os.path.join(_ROOT, "src", "canvas", "js", "manager.js")
    if not os.path.exists(f):
        return jsonify(error="not found"), 404
    resp = make_response(send_file(f, mimetype="application/javascript"))
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return resp


@app.route("/api/canvas_stage.js")
def canvas_stage_js():
    f = os.path.join(_ROOT, "src", "canvas", "js", "stage.js")
    if not os.path.exists(f):
        return jsonify(error="not found"), 404
    resp = make_response(send_file(f, mimetype="application/javascript"))
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return resp


@app.route("/api/canvas_dagre.js")
def canvas_dagre_js():
    f = os.path.join(_ROOT, "src", "canvas", "js", "vendor", "dagre.min.js")
    if not os.path.exists(f):
        return jsonify(error="not found"), 404
    resp = make_response(send_file(f, mimetype="application/javascript"))
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return resp


@app.route("/api/canvas_timeline.js")
def canvas_timeline_js():
    
    f = os.path.join(_ROOT, "src", "canvas", "js", "timeline.js")
    if not os.path.exists(f):
        return jsonify(error="not found"), 404
    resp = make_response(send_file(f, mimetype="application/javascript"))
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return resp
















import subprocess as _subprocess
import shutil as _shutil
import tempfile as _tempfile
import json as _json
import array as _array
from core import media_tools as _mt


def _tl_kind_of(path):
    
    ext = os.path.basename(path).rsplit(".", 1)[-1].lower() if "." in os.path.basename(path) else ""
    if ext in IMG_EXTS:
        return "image"
    if ext in VID_EXTS:
        return "video"
    return "audio"


def _lv_job_disk_path(url):
    
    return _assets_store.lv_job_disk_path(url)


def _tl_local(url):
    
    u = (url or "").strip()
    pb = _public_base()
    name = None
    if u.startswith("/assets/"):
        name = u[len("/assets/"):]
    elif pb and u.startswith(pb + "/assets/"):
        name = u[len(pb) + len("/assets/"):]
    if name:
        try:
            name = name.split("?")[0]
        except Exception:
            pass
        return _resolve_asset_file(name)
    lv = _lv_job_disk_path(u)
    if lv and os.path.isfile(lv):
        return lv
    return None


def _tl_run(cmd, timeout=300):
    return _subprocess.run(cmd, stdout=_subprocess.PIPE, stderr=_subprocess.PIPE, timeout=timeout)


def _tl_ffpath(p):
    
    try:
        if os.name != "nt":
            return str(p)
        s = str(p)
        if s.isascii():
            return s
        import ctypes
        buf = ctypes.create_unicode_buffer(1024)
        n = ctypes.windll.kernel32.GetShortPathNameW(s, buf, 1024)
        return buf.value if n else s
    except Exception:
        return str(p)


def _tl_probe_av(full):
    
    src = _tl_ffpath(full)
    fp = _mt.ffprobe()
    if fp:
        try:
            r = _tl_run([fp, "-v", "error", "-show_entries", "stream=codec_type,width,height,duration",
                         "-show_entries", "format=duration", "-of", "json", src], timeout=60)
            j = _json.loads(r.stdout.decode("utf-8", "ignore") or "{}")
            try:
                dur = float((j.get("format") or {}).get("duration") or 0)
            except Exception:
                dur = 0.0
            w = h = 0
            ha = False
            sdur = 0.0
            for s in (j.get("streams") or []):

                try:
                    sdur = max(sdur, float(s.get("duration") or 0))
                except Exception:
                    pass
                if s.get("codec_type") == "video" and not w:
                    try:
                        w = int(s.get("width") or 0)
                        h = int(s.get("height") or 0)
                    except Exception:
                        w = h = 0
                elif s.get("codec_type") == "audio":
                    ha = True
            if dur <= 0:
                dur = sdur
            if dur > 0:
                return (dur, w, h, ha)
        except Exception:
            pass

    ff = _mt.ffmpeg()
    if ff:
        try:
            r = _tl_run([ff, "-v", "info", "-hide_banner", "-i", src, "-f", "null", "-"], timeout=120)
            txt = r.stderr.decode("utf-8", "ignore")
            m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", txt)
            if m:
                hh, mm, ss = m.groups()
                return (int(hh) * 3600 + int(mm) * 60 + float(ss), 0, 0, "Audio:" in txt)
        except Exception:
            pass
    return (0.0, 0, 0, False)


def _tl_image_size(full):
    
    try:
        from PIL import Image
        with Image.open(full) as im:
            return (int(im.size[0]), int(im.size[1]))
    except Exception:
        return (0, 0)


@app.route("/api/media/probe", methods=["POST"])
def api_media_probe():
    
    data = request.get_json(silent=True) or {}
    full = _tl_local(data.get("url"))
    if not full:
        return jsonify(error="素材不在站内资产库，无法解析"), 400
    kind = _tl_kind_of(full)
    if kind == "image":
        w, h = _tl_image_size(full)
        return jsonify({"kind": "image", "duration": 0.0, "width": w, "height": h})
    dur, w, h, ha = _tl_probe_av(full)
    if not dur:
        return jsonify(error="该视频源有问题，无法读取时长（未入线）"), 422
    return jsonify({"kind": kind, "duration": round(dur, 3), "width": w, "height": h, "has_audio": ha})


@app.route("/api/media/waveform", methods=["POST"])
def api_media_waveform():
    
    data = request.get_json(silent=True) or {}
    full = _tl_local(data.get("url"))
    if not full:


        u = (data.get("url") or "").strip()
        if u.startswith("/api/tts/file/"):
            rel = u[len("/api/tts/file/"):].replace("\\", "/").lstrip("/")
            if _ttsclient.is_public_rel(rel):
                p = _ttsclient.abs_path(rel)
                if p and os.path.isfile(p):
                    full = p
    if not full:
        return jsonify(error="素材不在站内资产库，无法解析"), 400
    try:
        buckets = int(data.get("buckets") or 600)
    except Exception:
        buckets = 600
    buckets = max(60, min(2000, buckets))
    ff = _mt.ffmpeg()
    if not ff:
        return jsonify(error="未找到 ffmpeg，无法生成波形"), 503
    try:
        r = _tl_run([ff, "-v", "error", "-i", _tl_ffpath(full), "-ac", "1", "-ar", "8000",
                     "-f", "s16le", "-"], timeout=180)
    except Exception as e:
        return jsonify(error="波形解析失败：" + str(e)), 500
    pcm = r.stdout or b""
    if len(pcm) < 4:
        return jsonify(error="该素材没有可解析的音频轨"), 422
    try:
        buf = _array.array("h")
        buf.frombytes(pcm[:len(pcm) // 2 * 2])
    except Exception:
        return jsonify(error="波形解码失败"), 500
    n = len(buf)
    step = max(1, int(n / buckets))
    peaks = []
    for i in range(0, n, step):
        mx = 0
        end = min(n, i + step)
        for j in range(i, end):
            v = buf[j]
            if v < 0:
                v = -v
            if v > mx:
                mx = v
        peaks.append(round(min(1.0, mx / 32768.0), 4))
        if len(peaks) >= buckets:
            break
    if not peaks:
        return jsonify(error="波形为空"), 422
    return jsonify({"peaks": peaks, "buckets": len(peaks), "duration": round(n / 8000.0, 3)})



_TL_VENC_CACHE = {"enc": None}


def _tl_pick_venc():
    
    if _TL_VENC_CACHE["enc"] is not None:
        return _TL_VENC_CACHE["enc"]
    ff = _mt.ffmpeg()
    enc = None
    if ff:
        try:
            r = _tl_run([ff, "-hide_banner", "-encoders"], timeout=60)
            txt = r.stdout.decode("utf-8", "ignore")
            for name in ("libopenh264", "h264_qsv", "mpeg4", "libvpx-vp9", "vp9_qsv"):
                if re.search(r"\b" + re.escape(name) + r"\b", txt):
                    enc = name
                    break
        except Exception:
            enc = None
    _TL_VENC_CACHE["enc"] = enc
    return enc


def _tl_even(v):
    v = int(v or 0)
    if v <= 0:
        return 0
    return v if v % 2 == 0 else v + 1


def _tl_silence_pcm(seconds, path, ar=44100):
    
    nbytes = int(max(0.05, float(seconds)) * ar) * 2
    with open(path, "wb") as f:
        f.write(b"\x00" * min(nbytes, ar * 2))
        left = nbytes - min(nbytes, ar * 2)
        chunk = b"\x00" * (ar * 2)
        while left > 0:
            w = min(left, len(chunk))
            f.write(chunk[:w])
            left -= w
    return path


def _tl_norm_video(seg, out_path, w, h, venc):
    
    ff = _mt.ffmpeg()
    vf = (f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
          f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=25")
    base = [ff, "-y"]
    src = _tl_ffpath(seg["path"])
    if seg.get("kind") == "image":
        base += ["-loop", "1", "-t", f"{float(seg['dur']):.3f}", "-i", src]
    else:
        base += ["-ss", f"{float(seg.get('start') or 0):.3f}", "-t", f"{float(seg['dur']):.3f}", "-i", src]
    base += ["-an", "-vf", vf, "-r", "25", "-c:v", venc, "-pix_fmt", "yuv420p", out_path]
    r = _tl_run(base, timeout=600)
    return r.returncode == 0 and os.path.exists(out_path) and os.path.getsize(out_path) > 0


def _tl_norm_audio(seg, out_path):
    
    ff = _mt.ffmpeg()
    if seg.get("kind") == "image":
        return False
    dur = f"{float(seg['dur']):.3f}"
    cmd = [ff, "-y", "-ss", f"{float(seg.get('start') or 0):.3f}", "-t", dur, "-i", _tl_ffpath(seg["path"]),
           "-vn", "-ac", "2", "-ar", "44100", "-c:a", "aac", out_path]
    r = _tl_run(cmd, timeout=600)
    if r.returncode == 0 and os.path.exists(out_path) and os.path.getsize(out_path) > 0:
        return True

    sil = os.path.join(os.path.dirname(out_path), "_sil_" + os.path.basename(out_path) + ".pcm")
    try:
        _tl_silence_pcm(float(seg["dur"]) or 0.05, sil)
        r2 = _tl_run([ff, "-y", "-f", "s16le", "-ar", "44100", "-ac", "1", "-i", sil,
                      "-t", dur, "-ac", "2", "-ar", "44100", "-c:a", "aac", out_path], timeout=600)
        ok = r2.returncode == 0 and os.path.exists(out_path) and os.path.getsize(out_path) > 0
    except Exception:
        ok = False
    try:
        if os.path.exists(sil):
            os.remove(sil)
    except Exception:
        pass
    return ok


def _tl_concat_list(paths, list_file):
    with open(list_file, "w", encoding="utf-8") as f:
        for p in paths:
            f.write("file '" + str(p).replace("'", "'\\''") + "'\n")
    return list_file


def _tl_cat(paths, out_path, has_audio_stream):
    
    ff = _mt.ffmpeg()
    lst = out_path + ".txt"
    _tl_concat_list(paths, lst)
    cmd = [ff, "-y", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy"]
    if not has_audio_stream:
        cmd += ["-an"]
    cmd += [out_path]
    r = _tl_run(cmd, timeout=600)
    try:
        if os.path.exists(lst):
            os.remove(lst)
    except Exception:
        pass
    return r.returncode == 0 and os.path.exists(out_path) and os.path.getsize(out_path) > 0


@app.route("/api/media/concat", methods=["POST"])
def api_media_concat():
    
    data = request.get_json(silent=True) or {}
    vsegs = [s for s in (data.get("video") or []) if isinstance(s, dict)]
    asegs = [s for s in (data.get("audio") or []) if isinstance(s, dict)]
    if not vsegs and not asegs:
        return jsonify(error="时间线为空，没有可导出的片段"), 400
    ff = _mt.ffmpeg()
    if not ff:
        return jsonify(error="未找到 ffmpeg，无法导出成片（见启动日志的修复指引）"), 503
    venc = _tl_pick_venc()
    if vsegs and not venc:
        return jsonify(error="当前 ffmpeg 没有可用的视频编码器，无法导出画面"), 503


    def _prep(seq):
        out = []
        for s in seq:
            full = _tl_local(s.get("url"))
            if not full:
                continue
            try:
                dur = float(s.get("dur") or 0)
            except Exception:
                dur = 0.0
            if dur <= 0:
                continue
            out.append({"path": full, "kind": (s.get("kind") or _tl_kind_of(full)),
                        "start": float(s.get("start") or 0), "dur": dur})
        return out

    vsegs, asegs = _prep(vsegs), _prep(asegs)
    if not vsegs and not asegs:
        return jsonify(error="没有可用的站内素材片段"), 400


    w = h = 0
    for s in vsegs:
        if s["kind"] == "image":
            iw, ih = _tl_image_size(s["path"])
        else:
            _, iw, ih, _ha = _tl_probe_av(s["path"])
        if iw and ih:
            w, h = _tl_even(iw), _tl_even(ih)
            break
    if not w or not h:
        w, h = 1280, 720
    else:


        k = min(1.0, 1280.0 / w, 720.0 / h)
        w, h = _tl_even(round(w * k)), _tl_even(round(h * k))

    work = _tempfile.mkdtemp(prefix="tl_concat_")
    try:
        vpaths, apaths, vaudio = [], [], []
        for i, s in enumerate(vsegs):
            vp = os.path.join(work, f"v{i}.mp4")
            if not _tl_norm_video(s, vp, w, h, venc):
                return jsonify(error=f"第 {i + 1} 个画面片段处理失败"), 500
            vpaths.append(vp)
            if s["kind"] != "image":
                ap = os.path.join(work, f"va{i}.m4a")
                if _tl_norm_audio(s, ap):
                    vaudio.append(ap)
        for i, s in enumerate(asegs):
            ap = os.path.join(work, f"a{i}.m4a")
            if _tl_norm_audio(s, ap):
                apaths.append(ap)

        vcat = os.path.join(work, "vcat.mp4")
        if vsegs:
            if len(vpaths) == 1:
                _shutil.copyfile(vpaths[0], vcat)
            elif not _tl_cat(vpaths, vcat, False):
                return jsonify(error="画面轨拼接失败"), 500


        atracks = []
        if vaudio:
            t1 = os.path.join(work, "vcat_a.m4a")
            if len(vaudio) == 1:
                _shutil.copyfile(vaudio[0], t1)
            elif _tl_cat(vaudio, t1, True):
                pass
            else:
                t1 = None
            if t1:
                atracks.append(t1)
        if apaths:
            t2 = os.path.join(work, "acat.m4a")
            if len(apaths) == 1:
                _shutil.copyfile(apaths[0], t2)
            elif _tl_cat(apaths, t2, True):
                pass
            else:
                t2 = None
            if t2:
                atracks.append(t2)

        short = uuid.uuid4().hex[:10]
        if vsegs:
            out_name = f"tl_{short}.mp4"
            kind_out = "video"
        else:
            out_name = f"tl_{short}.m4a"
            kind_out = "audio"
        final = os.path.join(ASSETS_DIR, out_name)
        cmd = [ff, "-y"]
        if vsegs:
            cmd += ["-i", vcat]
        for t in atracks:
            cmd += ["-i", t]
        if len(atracks) >= 2:
            fc = "".join(f"[{i + (1 if vsegs else 0)}:a]" for i in range(len(atracks)))
            cmd += ["-filter_complex", f"{fc}amix=inputs={len(atracks)}:duration=longest[a]",
                    "-map", "0:v:0", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-movflags", "+faststart"]
        elif len(atracks) == 1:
            if vsegs:
                cmd += ["-map", "0:v:0", "-map", f"{1}:a:0", "-c:v", "copy", "-c:a", "aac", "-movflags", "+faststart"]
            else:
                cmd += ["-map", "0:a:0", "-c:a", "copy"]
        else:
            cmd += ["-map", "0:v:0", "-c:v", "copy"]
        cmd += [final]
        r = _tl_run(cmd, timeout=900)
        if r.returncode != 0 or not os.path.exists(final) or os.path.getsize(final) <= 0:
            try:
                if os.path.exists(final):
                    os.remove(final)
            except Exception:
                pass
            return jsonify(error="成片合成失败：" + (r.stderr.decode("utf-8", "ignore")[-300:] or "未知错误")), 500
        url = f"{_public_base()}/assets/{out_name}"


        _reg_origin = _assets_store.ORIGIN_UPLOADED if data.get("origin") == _assets_store.ORIGIN_UPLOADED \
            else _assets_store.ORIGIN_CREATED
        _reg_label = (os.path.splitext(os.path.basename(out_name))[0] or None) \
            if _reg_origin == _assets_store.ORIGIN_UPLOADED else "时间线成片"
        try:
            _assets_store.register(name=out_name, url=url, type=kind_out,
                                   origin=_reg_origin,




                                   origin_view=_assets_store.ORIGIN_VIEW_CANVAS,
                                   label=_reg_label)
        except Exception as e:
            print("[WARN] 时间线成片入库失败（不影响成片）:", e, flush=True)
        return jsonify({"url": url, "name": out_name, "kind": kind_out})
    finally:
        try:
            _shutil.rmtree(work, ignore_errors=True)
        except Exception:
            pass


@app.route("/api/media/trim_range", methods=["POST"])
def api_media_trim_range():
    
    data = request.get_json(silent=True) or {}
    url = (data.get("url") or "").strip()
    if not url:
        return jsonify(error="缺少 url"), 400
    full = _tl_local(url)
    if not full or not os.path.exists(full):
        return jsonify(error="找不到原始视频文件（需为站内 /assets/ 资源）"), 422
    try:
        start = float(data.get("start") or 0)
        end = float(data.get("end") or 0)
    except Exception:
        return jsonify(error="start/end 不是合法数字"), 400
    dur0, iw, ih, _ha = _tl_probe_av(full)
    if dur0 <= 0:
        return jsonify(error="无法读取原片时长"), 422
    if start < 0 or end <= start:
        return jsonify(error="起止区间非法"), 400
    if end > dur0 + 0.05:
        end = dur0
    if end - start < 0.05:
        return jsonify(error="选区过短"), 400

    ff = _mt.ffmpeg()
    if not ff:
        return jsonify(error="未找到 ffmpeg"), 503
    venc = _tl_pick_venc()
    if not venc:
        return jsonify(error="当前 ffmpeg 没有可用的视频编码器"), 503

    short = uuid.uuid4().hex[:10]
    out_name = f"tlr_{short}.mp4"
    final = os.path.join(ASSETS_DIR, out_name)
    src = _tl_ffpath(full)



    cmd = [ff, "-y", "-ss", f"{start:.3f}", "-i", src,
           "-t", f"{end - start:.3f}",
           "-c:v", venc, "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", final]
    r = _tl_run(cmd, timeout=600)
    if r.returncode != 0 or not os.path.exists(final) or os.path.getsize(final) <= 0:
        try:
            if os.path.exists(final):
                os.remove(final)
        except Exception:
            pass
        return jsonify(error="截取失败：" + (r.stderr.decode("utf-8", "ignore")[-300:] or "未知错误")), 500

    out_url = f"{_public_base()}/assets/{out_name}"


    _reg_origin = _assets_store.ORIGIN_UPLOADED if data.get("origin") == _assets_store.ORIGIN_UPLOADED \
        else _assets_store.ORIGIN_CREATED
    _reg_label = (os.path.splitext(os.path.basename(out_name))[0] or None) \
        if _reg_origin == _assets_store.ORIGIN_UPLOADED else "续拍参考片段"
    try:
        _assets_store.register(name=out_name, url=out_url, type="video",
                               origin=_reg_origin,
                               origin_view=_assets_store.ORIGIN_VIEW_CANVAS,
                               label=_reg_label)
    except Exception as e:
        print("[WARN] 续拍参考片段入库失败（不影响截取）:", e, flush=True)
    return jsonify({"url": out_url, "name": out_name, "kind": "video"})


@app.route("/api/tts_upload.js")
def tts_upload_js():
    f = os.path.join(_ROOT, "src", "base", "js", "tts_upload.js")
    if not os.path.exists(f):
        return jsonify(error="not found"), 404
    resp = make_response(send_file(f, mimetype="application/javascript"))
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return resp






@app.route("/api/tts/provider", methods=["GET"])
def api_tts_provider_get():
    return jsonify(_ttsprov.config_snapshot(_ttsmodels.TTS_BASE_PROVIDER, masked=True))


@app.route("/api/tts/provider", methods=["POST"])
def api_tts_provider_save():
    
    return _tts_save_provider(_ttsmodels.TTS_BASE_PROVIDER)


@app.route("/api/tts/wan/provider", methods=["GET"])
def api_tts_wan_provider_get():
    
    return jsonify(_ttsprov.config_snapshot("wan", masked=True))


@app.route("/api/tts/wan/provider", methods=["POST"])
def api_tts_wan_provider_save():
    
    return _tts_save_provider("wan")


@app.route("/api/tts/mimo/provider", methods=["GET"])
def api_tts_mimo_provider_get():
    
    return jsonify(_ttsprov.config_snapshot("mimo", masked=True))


@app.route("/api/tts/mimo/provider", methods=["POST"])
def api_tts_mimo_provider_save():
    
    return _tts_save_provider("mimo")


def _tts_save_provider(provider):
    data = request.get_json(silent=True) or {}
    try:
        snap = _ttsprov.save(data, provider=provider)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"ok": True, "config": snap})


@app.route("/api/tts/provider/select", methods=["POST"])
def api_tts_provider_select():
    
    data = request.get_json(silent=True) or {}
    key = str(data.get("provider") or "").strip().lower()
    if key not in _ttsmodels.TTS_PROVIDER_ORDER:
        return jsonify({"error": "未知的音频服务商：%r（可选：%s）"
                                 % (data.get("provider"),
                                    " / ".join(_ttsmodels.TTS_PROVIDER_ORDER))}), 400
    try:
        _tts_apply_exclusive(key)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    st = _tts_provider_state()
    warn = st["note"] if st["fallback"] else ""
    return jsonify({"ok": True, "provider": key, "state": st, "warning": warn,
                    "label": _ttsmodels.TTS_PROVIDER_LABELS.get(key, key),
                    "activeLabel": _ttsmodels.TTS_PROVIDER_LABELS.get(st["winner"], st["winner"])})


@app.route("/api/tts/provider/test", methods=["POST"])
def api_tts_provider_test():
    
    data = request.get_json(silent=True) or {}
    prov = str(data.get("provider") or "").strip().lower() or _ttsmodels.TTS_BASE_PROVIDER
    if prov not in _ttsmodels.TTS_PROVIDER_ORDER:
        return jsonify({"error": "未知的音频服务商：%r" % data.get("provider")}), 400
    draft_base = (data.get("base_url") or "").strip()
    draft_key = (data.get("api_key") or "").strip()
    draft_model = (data.get("model") or "").strip()
    if draft_key and "…" in draft_key:
        draft_key = ""
    result = _ttsprov.test_connection(
        provider=prov,
        base_url=draft_base or None,
        api_key=draft_key or None,
        model=draft_model or None,
    )
    return jsonify(result)



@app.route("/api/ark/provider", methods=["GET"])
def api_ark_provider_get():
    return jsonify(_arkprov.config_snapshot(masked=True))


@app.route("/api/ark/provider", methods=["POST"])
def api_ark_provider_save():
    
    data = request.get_json(silent=True) or {}
    try:
        snap = _arkprov.save(data)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    if data.get("video_enabled"):
        _provider.set_choice("video", "ark")
        _xgprov.save({"video_enabled": False})
        _wanprov.save({"video_enabled": False})
        _sandprov.save({"video_enabled": False})
        snap = _arkprov.config_snapshot(masked=True)
    return jsonify({"ok": True, "config": snap})


@app.route("/api/ark/provider/test", methods=["POST"])
def api_ark_provider_test():
    
    data = request.get_json(silent=True) or {}
    draft_base = (data.get("base_url") or "").strip()
    draft_key = (data.get("api_key") or "").strip()
    draft_model = (data.get("model") or "").strip()
    if draft_key and "…" in draft_key:
        draft_key = ""
    result = _arkprov.test_connection(
        base_url=draft_base or None,
        api_key=draft_key or None,
        model=draft_model or None,
    )
    return jsonify(result)





@app.route("/api/wan/provider", methods=["GET"])
def api_wan_provider_get():
    return jsonify(_wanprov.config_snapshot(masked=True))


@app.route("/api/wan/provider", methods=["POST"])
def api_wan_provider_save():
    
    data = request.get_json(silent=True) or {}
    try:
        snap = _wanprov.save(data)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    if data.get("video_enabled"):
        _provider.set_choice("video", "wan")
        _xgprov.save({"video_enabled": False})
        _arkprov.save({"video_enabled": False})
        _sandprov.save({"video_enabled": False})
        snap = _wanprov.config_snapshot(masked=True)
    if data.get("enabled"):
        _img_apply_exclusive("wan")
        snap = _wanprov.config_snapshot(masked=True)
    if data.get("audio_enabled"):


        _tts_apply_exclusive("wan")
        snap = _wanprov.config_snapshot(masked=True)
    if data.get("chat_models_enabled"):
        _provider.set_choice("llm", "wan")
        _msprov.save({"chat_models_enabled": False})
        _customprov.save({"chat_models_enabled": False})
        snap = _wanprov.config_snapshot(masked=True)
    return jsonify({"ok": True, "config": snap})


@app.route("/api/wan/provider/test", methods=["POST"])
def api_wan_provider_test():
    
    data = request.get_json(silent=True) or {}
    draft_key = (data.get("api_key") or "").strip()
    if draft_key and "…" in draft_key:
        draft_key = ""
    result = _wanprov.test_connection(
        base_url=(data.get("base_url") or "").strip() or None,
        api_key_=draft_key or None,
        workspace_id=(data.get("workspace_id") or "").strip() or None,
        region=(data.get("region") or "").strip() or None,
    )
    return jsonify(result)





@app.route("/api/sand/provider", methods=["GET"])
def api_sand_provider_get():
    return jsonify(_sandprov.config_snapshot(masked=True))


@app.route("/api/sand/provider", methods=["POST"])
def api_sand_provider_save():
    
    data = request.get_json(silent=True) or {}
    try:
        snap = _sandprov.save(data)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    if data.get("video_enabled"):
        _video_apply_exclusive("sand")
        snap = _sandprov.config_snapshot(masked=True)
    return jsonify({"ok": True, "config": snap})


@app.route("/api/sand/provider/test", methods=["POST"])
def api_sand_provider_test():
    
    data = request.get_json(silent=True) or {}
    draft_key = (data.get("api_key") or "").strip()
    if draft_key and "…" in draft_key:
        draft_key = ""
    result = _sandprov.test_connection(
        base_url=(data.get("base_url") or "").strip() or None,
        api_key_=draft_key or None,
    )
    return jsonify(result)


@app.route("/api/ms/provider", methods=["GET"])
def api_ms_provider_get():
    return jsonify(_msprov.config_snapshot(masked=True))





@app.route("/api/provider/select", methods=["POST"])
def api_provider_select():
    data = request.get_json(silent=True) or {}
    kind = str(data.get("kind") or "").strip().lower()
    key = str(data.get("provider") or "").strip().lower()
    if kind not in _provider.CHOICE_ALLOWED:
        return jsonify({"error": "未知的生成类型：%r" % kind}), 400
    try:
        _provider.set_choice(kind, key)
        if kind == "image":
            _img_apply_exclusive(key)
        elif kind == "video":
            _video_apply_exclusive(key)
        elif kind == "tts":
            _tts_apply_exclusive(key)
        elif kind == "llm":
            _msprov.save({"chat_models_enabled": key == "ms"})
            _customprov.save({"chat_models_enabled": key == "custom"})
            _wanprov.save({"chat_models_enabled": key == "wan"})
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    st = {"video": _video_provider_state(), "image": _img_provider_state(),
          "tts": _tts_provider_state(), "llm": _llm._resolve_now()}[kind]
    return jsonify({"ok": True, "kind": kind, "provider": key, "state": st,
                    "warning": st.get("note") or ""})





@app.route("/api/gen_model/select", methods=["POST"])
def api_gen_model_select():
    data = request.get_json(silent=True) or {}
    kind = str(data.get("kind") or "").strip().lower()
    model = str(data.get("model") or "").strip()
    if kind not in _provider.GEN_MODEL_KINDS:
        return jsonify({"error": "未知的生成模型类型：%r" % kind}), 400
    if model:


        if kind == "text":
            allowed = list(_llm.all_models() or [])
        elif kind == "image":
            allowed = list(_img_all_models() or [])
        else:
            allowed = list(_video_all_models() or [])
        if model not in allowed:
            return jsonify({"error": "模型「%s」不在可选清单里" % model}), 400
    _provider.set_gen_model(kind, model)
    return jsonify({"ok": True, "kind": kind, "model": model})









@app.route("/api/image/provider", methods=["POST"])
def api_image_provider_set():
    
    data = request.get_json(silent=True) or {}
    key = str(data.get("provider") or "").strip().lower()
    if key not in _imgen.IMAGE_PROVIDER_ORDER:
        return jsonify({"error": "未知的生图服务商：%r（可选：%s）"
                                 % (data.get("provider"), " / ".join(_imgen.IMAGE_PROVIDER_ORDER))}), 400
    try:
        _img_apply_exclusive(key)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    st = _img_provider_state()

    warn = ""
    if st["fallback"]:
        warn = st["note"]
    return jsonify({"ok": True, "provider": key, "state": st, "warning": warn,
                    "label": _imgen.IMAGE_PROVIDER_LABELS.get(key, key),
                    "activeLabel": _imgen.IMAGE_PROVIDER_LABELS.get(st["winner"], st["winner"])})


@app.route("/api/ms/provider", methods=["POST"])
def api_ms_provider_save():
    
    data = request.get_json(silent=True) or {}
    try:
        snap = _msprov.save(data)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


    if data.get("chat_models_enabled"):
        _provider.set_choice("llm", "ms")
        _customprov.save({"chat_models_enabled": False})
        _wanprov.save({"chat_models_enabled": False})
    return jsonify({"ok": True, "config": snap})


@app.route("/api/ms/provider/test", methods=["POST"])
def api_ms_provider_test():
    
    data = request.get_json(silent=True) or {}
    draft_base = (data.get("base_url") or "").strip()
    draft_key = (data.get("api_key") or "").strip()
    draft_model = (data.get("model") or "").strip()
    if draft_key and "…" in draft_key:
        draft_key = ""
    result = _msprov.test_connection(
        base_url=draft_base or None,
        api_key=draft_key or None,
        model=draft_model or None,
    )
    return jsonify(result)






import server.custom_provider as _customprov


@app.route("/api/custom/provider", methods=["GET"])
def api_custom_provider_get():
    return jsonify(_customprov.config_snapshot(masked=True))


@app.route("/api/custom/provider", methods=["POST"])
def api_custom_provider_save():
    
    data = request.get_json(silent=True) or {}
    try:
        snap = _customprov.save(data)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    if data.get("chat_models_enabled"):
        _provider.set_choice("llm", "custom")
        _msprov.save({"chat_models_enabled": False})
        _wanprov.save({"chat_models_enabled": False})
    return jsonify({"ok": True, "config": snap})


@app.route("/api/custom/provider/test", methods=["POST"])
def api_custom_provider_test():
    
    data = request.get_json(silent=True) or {}
    draft_base = (data.get("base_url") or "").strip()
    draft_key = (data.get("api_key") or "").strip()
    if draft_key and "…" in draft_key:
        draft_key = ""
    return jsonify(_customprov.test_connection(
        base_url=draft_base or None, api_key=draft_key or None))


@app.route("/api/llm/provider", methods=["POST"])
def api_llm_provider_set():
    
    data = request.get_json(silent=True) or {}
    uc = str(data.get("use_case") or "").strip()
    key = str(data.get("provider") or "").strip().lower()
    if key not in _llm.LLM_PROVIDER_ORDER:
        return jsonify({"error": "未知的 LLM 后端：%r（可选：%s）"
                                 % (data.get("provider"), " / ".join(_llm.LLM_PROVIDER_ORDER))}), 400
    en_key = "chat_models_enabled"
    _provider.set_choice("llm", key)


    _msprov.save({en_key: key == "ms"})
    _customprov.save({en_key: key == "custom"})
    _wanprov.save({en_key: key == "wan"})
    st = _llm._resolve_now()
    warn = st.get("note") or ""
    if st["fallback"]:
        warn = st["note"]
    return jsonify({"ok": True, "use_case": uc, "provider": key, "resolve": st,
                    "label": _llm.LLM_PROVIDER_LABELS.get(key, key),
                    "activeLabel": _llm.LLM_PROVIDER_LABELS.get(st["winner"], st["winner"]),
                    "warning": warn})



@app.route("/api/tts/generate", methods=["POST"])
def api_tts_generate():
    
    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()
    if not text:
        return jsonify({"error": "请输入要合成的文字。"}), 400
    speed = data.get("speed", 1.0)
    try:
        count = int(data.get("count", 2))
    except (TypeError, ValueError):
        count = 2
    count = max(1, min(4, count))



    model_id = (data.get("model_id") or "").strip()


    _prov = (_tts_provider_of_model(model_id, data.get("provider")) if model_id
             else _tts_provider_state()["winner"])


    if _prov == "comfyui":
        if not _ttsprov.get("base_url", _prov):
            return jsonify({"error": "尚未配置 ComfyUI 服务地址。请点击左侧「服务商设置 → ComfyUI」填入地址。"}), 500
    elif not _ttsprov.get("api_key", _prov):
        return jsonify({"error": "尚未配置访问密钥。请点击左侧「服务商设置」填入密钥（或 .env 配置 AGNES_API_KEY 后重启）。"}), 500
    _allowed = _ttsprov.models(_prov)
    _mid = model_id or (_allowed[0] if _allowed else "")

    _caps_mid = _ttsmodels.caps_for(_mid, _prov) if _mid else {}
    _ref_mode = ((_caps_mid.get("ref") or {}).get("mode") if _mid else "optional")
    _preset = (_caps_mid.get("preset") or {}) if _mid else {}



    voice_id = (data.get("voice_id") or "").strip()
    reference_raw = data.get("reference_audio") or ""
    preset_voice = (data.get("preset_voice") or "").strip()


    reference_audios = data.get("reference_audios") or []
    if not isinstance(reference_audios, list):
        reference_audios = []
    _declared_max = ((_caps_mid.get("ref") or {}).get("maxRefs") or 0) if _caps_mid else 0
    if _declared_max > 0 and len(reference_audios) > _declared_max:
        return jsonify({"error": "参考音频最多 %d 段（当前模型「%s」的官方上限），收到 %d 段。"
                                 % (_declared_max, _mid, len(reference_audios)),
                        "code": "too_many_refs"}), 400


    voice_name = "系统默认音色"
    ref_path = ""
    ref_paths = []
    ref_url = ""
    ref_urls = []
    used_ref_source = "original"
    try:
        if _preset.get("mode") == "list":


            _pvs = _preset.get("voices") or []
            _pids = [v.get("id") for v in _pvs]




            if not preset_voice and not _preset.get("coexist"):


                preset_voice = _preset.get("default") or (_pids[0] if _pids else "")
            _enrolled = False
            if preset_voice and preset_voice not in _pids:





                _enrolled = bool(_prov == "wan" and _caps_mid.get("enroll")
                                 and _ttsclient.is_enrolled_voice(preset_voice, _mid))
                if not _enrolled:
                    return jsonify({
                        "error": "厂商预置音色里没有「%s」。可选：%s。"
                                 % (preset_voice, "、".join(_pids)),
                        "code": "bad_preset_voice"}), 400
            if preset_voice:
                voice_name = (_ttsclient.enrolled_voice_label(preset_voice) if _enrolled else
                              next((v.get("name") or v.get("id") for v in _pvs
                                    if v.get("id") == preset_voice), preset_voice))
        elif preset_voice:

            return jsonify({
                "error": "当前模型「%s」不接受厂商预置音色。" % _mid,
                "code": "bad_preset_voice"}), 400
        if voice_id:
            vrow = _ttsclient.get_voice_row(voice_id)
            if not vrow:
                return jsonify({"error": f"音色不存在：{voice_id}"}), 404
            ref_path = vrow["audio_path"]
            if not ref_path:
                return jsonify({"error": "该音色缺少参考音频文件。"}), 400
            ref_url = f"/api/tts/file/{ref_path}"
            voice_name = vrow.get("name") or voice_name
        elif reference_raw or reference_audios:


            _ref_list = reference_audios if reference_audios else [reference_raw]
            _ref_names = data.get("reference_names") or []
            if not isinstance(_ref_names, list):
                _ref_names = []
            _paths, _urls = [], []
            for _i, _raw in enumerate(_ref_list):
                if not _raw:
                    continue
                _data, _ext, _ = _ttsclient.parse_audio_payload(_raw)
                _p = _ttsclient.create_reference(_data, _ext)
                _paths.append(_p)
                _urls.append(f"/api/tts/file/{_p}")
            if not _paths:
                return jsonify({"error": "参考音频数据为空。", "code": "bad_reference"}), 400
            ref_paths = _paths
            ref_path = _paths[0]
            ref_urls = _urls
            ref_url = _urls[0]


            _first_name = (str(_ref_names[0]).strip() if _ref_names else "")
            voice_name = _first_name or (data.get("voice_name") or "").strip() or "参考音色"
            used_ref_source = "original"








        _voice_desc = (data.get("voice_desc") or "").strip()
        _has_design = bool(_caps_mid.get("design") and _voice_desc)
        if not ref_path and not preset_voice and not _has_design and _ref_mode == "required":
            return jsonify({
                "error": "当前音频服务商（%s）下的模型「%s」必须指定音色："
                         "请从音色库选一个音色、上传一段参考音频，或填写音色描述。"
                         % (_ttsmodels.TTS_PROVIDER_LABELS.get(_prov, _prov), _mid),
                "code": "bad_reference"}), 400





        if _ref_mode == "none" and (voice_id or reference_raw or reference_audios):
            _hint = ("该模型用的是厂商预置音色（在「官方音色」里选）"
                     if _preset.get("mode") == "list" else "该模型靠音色描述生成音色")
            return jsonify({
                "error": "当前模型「%s」不接受参考音频或音色库音色：%s。" % (_mid, _hint),
                "code": "bad_reference"}), 400








        optimize = data.get("optimize_text")
        opt_val = None
        if optimize is True or optimize == "true" or optimize == 1 or optimize == "1":
            opt_val = True
        elif optimize is False or optimize == "false" or optimize == 0 or optimize == "0":
            opt_val = False
        job = _ttsclient.create_job(text, speed=speed, voice_name=voice_name,
                                    ref_path=ref_path, ref_paths=ref_paths,
                                    count=count, model_id=_mid,
                                    voice_desc=(data.get("voice_desc") or "").strip(),
                                    preset_voice=preset_voice,


                                    origin_view=_clean_origin_view(data) or "",


                                    sample_rate=(data.get("sample_rate") or "").strip(),


                                    language=(data.get("language") or "").strip())

        _ttsclient.start_job(job["id"], count=count, optimize_text_preview=opt_val,
                             caps={"caps": _caps_mid, "param_cap": _ttsmodels.param_cap_map()})
        return jsonify({"ok": True, "job": job, "ref_url": ref_url, "ref_urls": ref_urls,
                        "voice_name": voice_name, "ref_source": used_ref_source,
                        "preset_voice": preset_voice,
                        "model_id": _mid, "provider": _prov,
                        "speed": _ttsclient._norm_speed(speed), "text": text})
    except _ttsclient.TtsError as e:
        return jsonify({"error": e.message, "code": e.code}), 400


@app.route("/api/tts/optimize", methods=["POST"])
def api_tts_optimize():
    
    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()
    if not text:
        return jsonify({"ok": True, "text": ""})
    model_id = (data.get("model_id") or "").strip()
    try:
        out = _ttsclient.optimize_preview(text, model_id=model_id)
    except Exception:
        out = ""
    return jsonify({"ok": True, "text": out or ""})


@app.route("/api/tts/job/<job_id>", methods=["GET"])
def api_tts_job(job_id):
    
    job = _ttsclient.get_job(job_id)
    if not job:
        return jsonify({"error": "任务不存在或已被清理。", "code": "no_job"}), 404
    return jsonify({"ok": True, "job": job})



@app.route("/api/tts/voices", methods=["GET"])
def api_tts_voices_list():
    voices = _ttsclient.list_voices(
        owner=request.args.get("owner") or None,
        gender=request.args.get("gender") or None,
        age=request.args.get("age") or None,
        dialect=request.args.get("dialect") or None,
    )
    return jsonify({"ok": True, "voices": voices,
                    "options": {"gender": list(_ttsclient._GENDER),
                                "age": list(_ttsclient._AGE),
                                "dialect": list(_ttsclient._DIALECT)}})


@app.route("/api/tts/enrolled_voices", methods=["GET"])
def api_tts_enrolled_voices():
    
    voices, cloud_error = _ttsclient.list_enrolled_voices_ex(
        model_id=request.args.get("model_id") or None)
    return jsonify({"ok": True, "voices": voices, "cloud_error": cloud_error})


@app.route("/api/tts/enrolled/preview/<path:voice_id>", methods=["GET"])
def api_tts_enrolled_preview(voice_id):
    
    try:
        data = _ttsclient.preview_enrolled_voice(
            voice_id, model_id=request.args.get("model_id") or "")
    except _ttsclient.TtsError as e:
        return jsonify({"error": e.message, "code": e.code}), 400
    resp = Response(data, mimetype="audio/mpeg")
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.route("/api/tts/enrolled_voices/<path:voice_id>", methods=["PATCH"])
def api_tts_enrolled_alias(voice_id):
    
    data = request.get_json(silent=True) or {}
    try:
        alias = _ttsclient.set_enrolled_voice_alias(voice_id, data.get("alias") or "")
    except _ttsclient.TtsError as e:
        return jsonify({"error": e.message, "code": e.code}), 400
    return jsonify({"ok": True, "alias": alias})


@app.route("/api/tts/enrolled_voices/<path:voice_id>", methods=["DELETE"])
def api_tts_enrolled_delete(voice_id):
    
    try:
        _ttsclient.delete_enrolled_voice(voice_id)
    except _ttsclient.TtsError as e:
        return jsonify({"error": e.message, "code": e.code}), 400
    return jsonify({"ok": True})


@app.route("/api/tts/enrolled_voices/<path:voice_id>/update", methods=["POST"])
def api_tts_enrolled_update(voice_id):
    
    data = request.get_json(silent=True) or {}
    audio = data.get("audio") or data.get("reference_audio") or ""
    try:
        _ttsclient.update_enrolled_voice_sample(voice_id, audio)
    except _ttsclient.TtsError as e:
        return jsonify({"error": e.message, "code": e.code}), 400
    return jsonify({"ok": True})


@app.route("/api/tts/voices", methods=["POST"])
def api_tts_voices_add():
    
    data = request.get_json(silent=True) or {}
    reference_raw = data.get("reference_audio") or ""
    if not reference_raw:
        return jsonify({"error": "请上传参考音频。"}), 400
    try:
        voice = _ttsclient.add_voice(
            reference_raw,
            name=(data.get("name") or "").strip(),
            gender=data.get("gender") or "",
            age=data.get("age") or "",
            dialect=data.get("dialect") or "",
            owner="mine",
        )
    except _ttsclient.TtsError as e:
        return jsonify({"error": e.message, "code": e.code}), 400
    return jsonify({"ok": True, "voice": voice})


@app.route("/api/tts/voices/<vid>", methods=["PATCH"])
def api_tts_voices_update(vid):
    
    data = request.get_json(silent=True) or {}
    try:
        voice = _ttsclient.update_voice(
            vid,
            name=data.get("name") if "name" in data else None,
            gender=data.get("gender") if "gender" in data else None,
            age=data.get("age") if "age" in data else None,
            dialect=data.get("dialect") if "dialect" in data else None,
        )
    except _ttsclient.TtsError as e:
        return jsonify({"error": e.message, "code": e.code}), 400
    if not voice:
        return jsonify({"error": "音色不存在。"}), 404
    return jsonify({"ok": True, "voice": voice})


@app.route("/api/tts/voices/<vid>", methods=["DELETE"])
def api_tts_voices_delete(vid):
    if not _ttsclient.delete_voice(vid):
        return jsonify({"error": "音色不存在。"}), 404
    return jsonify({"ok": True})


@app.route("/api/tts/file/<path:rel>")
def api_tts_file(rel):
    
    rel = (rel or "").replace("\\", "/").lstrip("/")
    if not _ttsclient.is_public_rel(rel):
        return jsonify({"error": "forbidden"}), 403
    p = _ttsclient.abs_path(rel)
    if not p or not os.path.isfile(p):
        return jsonify({"error": "not found"}), 404
    ext = os.path.splitext(p)[1].lstrip(".").lower()
    mime = _ttsclient._MIME_BY_EXT.get(ext, "application/octet-stream")
    resp = make_response(send_file(p, mimetype=mime, conditional=True))
    resp.headers["Accept-Ranges"] = "bytes"
    return resp









def _scrud_kind(kind_arg):
    
    return "agent" if str(kind_arg).lower() in ("agent", "assistant", "ag") else "main"


def _scrud_conn():
    _ensure_db()
    return _db_conn()


@app.route("/api/session/<kind>/create", methods=["POST"])
def api_scrud_create(kind):
    
    data = request.get_json(silent=True) or {}
    k = _scrud_kind(kind)
    sid = data.get("id") or (("ag_" if k == "agent" else "s_") +
                             time.strftime("%Y%m%d%H%M%S") + "_" + uuid.uuid4().hex[:4])
    with _DB_LOCK:
        conn = _scrud_conn()
        try:
            ok, doc = _scrud.create_session(conn, k, sid, data.get("name"),
                                            created_at=data.get("createdAt"))
            if not ok:
                return jsonify({"error": "会话 id 已存在。"}), 409
            conn.commit()
        finally:
            conn.close()
    return jsonify({"ok": True, "id": sid, "session": doc})


@app.route("/api/session/<kind>/<sid>/rename", methods=["PATCH"])
def api_scrud_rename(kind, sid):
    data = request.get_json(silent=True) or {}
    with _DB_LOCK:
        conn = _scrud_conn()
        try:
            ok = _scrud.rename_session(conn, _scrud_kind(kind), sid, data.get("name"))
            if ok:
                conn.commit()
        finally:
            conn.close()
    if not ok:
        return jsonify({"error": "会话不存在。"}), 404
    return jsonify({"ok": True})


@app.route("/api/session/<kind>/<sid>/current", methods=["PATCH"])
def api_scrud_set_current(kind, sid):
    with _DB_LOCK:
        conn = _scrud_conn()
        try:
            ok = _scrud.set_current_session(conn, _scrud_kind(kind), sid)
            if ok:
                conn.commit()
        finally:
            conn.close()
    if not ok:
        return jsonify({"error": "会话不存在。"}), 404
    return jsonify({"ok": True})


@app.route("/api/session/<kind>/<sid>/messages", methods=["POST"])
def api_scrud_append(kind, sid):
    
    data = request.get_json(silent=True) or {}
    msgs = data.get("messages")
    if not isinstance(msgs, list):
        return jsonify({"error": "messages 必须是数组。"}), 400
    with _DB_LOCK:
        conn = _scrud_conn()
        try:
            added = _scrud.append_messages(conn, _scrud_kind(kind), sid, msgs)
            if added is None:
                return jsonify({"error": "会话不存在。"}), 404
            conn.commit()
        finally:
            conn.close()
    return jsonify({"ok": True, "added": added})


@app.route("/api/session/<kind>/<sid>/messages/<int:index>", methods=["PATCH"])
def api_scrud_patch(kind, sid, index):
    
    data = request.get_json(silent=True) or {}
    patch = data.get("patch")
    if not isinstance(patch, dict):
        return jsonify({"error": "patch 必须是对象。"}), 400
    with _DB_LOCK:
        conn = _scrud_conn()
        try:
            ok = _scrud.patch_message(conn, _scrud_kind(kind), sid, index, patch, data.get("anchor"))
            if ok:
                conn.commit()
        finally:
            conn.close()
    if not ok:
        return jsonify({"error": "会话或消息不存在（或锚点不符）。"}), 404
    return jsonify({"ok": True})


@app.route("/api/session/<kind>/<sid>/messages/<int:index>", methods=["PUT"])
def api_scrud_replace(kind, sid, index):
    
    data = request.get_json(silent=True) or {}
    msg = data.get("message")
    if not isinstance(msg, dict):
        return jsonify({"error": "message 必须是对象。"}), 400
    with _DB_LOCK:
        conn = _scrud_conn()
        try:
            ok = _scrud.replace_message(conn, _scrud_kind(kind), sid, index, msg, data.get("anchor"))
            if ok:
                conn.commit()
        finally:
            conn.close()
    if not ok:
        return jsonify({"error": "会话或消息不存在（或锚点不符）。"}), 404
    return jsonify({"ok": True})


@app.route("/api/session/<kind>/<sid>/messages/delete", methods=["POST"])
def api_scrud_delete_msgs(kind, sid):
    
    data = request.get_json(silent=True) or {}
    indices = data.get("indices")
    if not isinstance(indices, list):
        return jsonify({"error": "indices 必须是数组。"}), 400
    with _DB_LOCK:
        conn = _scrud_conn()
        try:
            removed = _scrud.delete_messages(conn, _scrud_kind(kind), sid, indices, data.get("anchors"))
            if removed is None:
                return jsonify({"error": "会话不存在。"}), 404
            conn.commit()
        finally:
            conn.close()
    return jsonify({"ok": True, "removed": removed})




@app.route("/api/session/<kind>/<sid>/message/upsert", methods=["POST"])
def api_scrud_upsert_msg(kind, sid):
    
    data = request.get_json(silent=True) or {}
    msg = data.get("message")
    if not isinstance(msg, dict):
        return jsonify({"error": "message 必须是对象。"}), 400
    with _DB_LOCK:
        conn = _scrud_conn()
        try:
            result = _scrud.upsert_message_by_key(conn, _scrud_kind(kind), sid, msg)
            if result is None:
                return jsonify({"error": "会话不存在。"}), 404
            conn.commit()
        finally:
            conn.close()
    action, index = result
    return jsonify({"ok": True, "action": action, "index": index})


@app.route("/api/session/<kind>/<sid>/messages/sync", methods=["POST"])
def api_scrud_sync_msgs(kind, sid):
    
    data = request.get_json(silent=True) or {}
    msgs = data.get("messages")
    if not isinstance(msgs, list):
        return jsonify({"error": "messages 必须是数组。"}), 400
    with _DB_LOCK:
        conn = _scrud_conn()
        try:
            result = _scrud.sync_messages(conn, _scrud_kind(kind), sid, msgs)
            if result is None:
                return jsonify({"error": "会话不存在。"}), 404
            conn.commit()
        finally:
            conn.close()
    return jsonify({"ok": True, **result})


@app.route("/api/session/<kind>/<sid>/message/delete", methods=["POST"])
def api_scrud_delete_msg_by_key(kind, sid):
    
    data = request.get_json(silent=True) or {}
    key = data.get("key")
    if not isinstance(key, str) or not key:
        return jsonify({"error": "key 必须是非空字符串。"}), 400
    with _DB_LOCK:
        conn = _scrud_conn()
        try:
            removed = _scrud.delete_message_by_key(conn, _scrud_kind(kind), sid, key)
            if removed is None:
                return jsonify({"error": "会话不存在。"}), 404
            conn.commit()
        finally:
            conn.close()
    return jsonify({"ok": True, "removed": removed})


@app.route("/api/session/<kind>/<sid>/message/find", methods=["GET"])
def api_scrud_find_msg(kind, sid):
    
    key = request.args.get("key")
    if not key:
        return jsonify({"error": "缺 key 参数。"}), 400
    with _DB_LOCK:
        conn = _scrud_conn()
        try:
            index = _scrud.find_message_index(conn, _scrud_kind(kind), sid, key)
        finally:
            conn.close()
    if index is None:
        return jsonify({"error": "会话不存在。"}), 404
    return jsonify({"ok": True, "index": index})
