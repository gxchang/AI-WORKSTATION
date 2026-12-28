
import json
import math
import re
import os
import sqlite3
import threading


CFG_ID = "comfyui"
MODEL_ID = "minimax-h3"
MODEL_LABEL = "MiniMax H3"





IMG_MODEL_ID = "comfyui-qwen-image"
IMG_MODEL_TURBO_ID = "comfyui-qwen-image-turbo"

IMG_MODEL_LABEL = "千问图片2.1"
IMG_MODEL_TURBO_LABEL = "千问图片2.1 Turbo"

IMG_ID_TO_NODE_MODEL = {
    IMG_MODEL_ID: "Qwen-Image-2.1",
    IMG_MODEL_TURBO_ID: "Qwen-Image-2.1-Turbo",
}
IMG_NODE = "1"

IMG_CANVAS_BY_RATIO = {
    "1:1":  "1:1 · 2048×2048",
    "4:3":  "4:3 · 2400×1792",
    "3:4":  "3:4 · 1792×2400",
    "3:2":  "3:2 · 2528×1696",
    "2:3":  "2:3 · 1696×2528",
    "16:9": "16:9 · 2752×1536",
    "9:16": "9:16 · 1536×2752",
}
IMG_RATIOS = tuple(IMG_CANVAS_BY_RATIO)






IMG_TIERS = ("2K", "4K", "8K")
IMG_UPSCALE_BY_TIER = {"1K": "关", "1.5K": "关", "2K": "关", "4K": "4K", "8K": "8K"}








AUD_NODE = "1"
AUD_CKPT = {

    "comfyui-qwen-tts-voice": (
        "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice", "预置音色", "preset"),
    "comfyui-qwen-tts-design": (
        "Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign", "文字造音色", "design"),
    "comfyui-qwen-tts-clone": (
        "Qwen/Qwen3-TTS-12Hz-1.7B-Base", "声音克隆", "clone"),
}
AUD_MODEL_LABELS = {
    "comfyui-qwen-tts-voice": "Qwen 官方配音",
    "comfyui-qwen-tts-design": "Qwen 自定义配音",
    "comfyui-qwen-tts-clone": "Qwen 参考配音",
}

AUD_SPEAKERS = ("Vivian", "Serena", "Uncle_Fu", "Dylan", "Eric",
                "Ryan", "Aiden", "Ono_Anna", "Sohee")

AUD_SAMPLE_RATES = ("24KHz", "48KHz")


AUD_LANGUAGES = ("Auto", "Chinese", "English", "Japanese", "Korean",
                 "German", "French", "Russian", "Portuguese", "Spanish", "Italian")
AUD_SR_FIXED = {"audiosr_model": "speech", "audiosr_steps": 50,
                "audiosr_guidance": 3.5, "audiosr_seed": 42}


N_MAIN_UNET = "1"
N_CLIP = "2"
N_VAE_VIDEO = "3"
N_VAE_AUDIO = "4"
N_CREATE = "6"
N_SAVE = "7"
N_PREVIEW = "8"
N_DIRECTOR = "12"
N_LORA_MAIN = "16"
N_PRE_CREATE = "19"
N_PRE_SAVE = "20"
N_REFINE_UNET = "23"
N_SAGE_KJ = "30"
N_SAGE_MEM = "31"
N_LORA_REFINE = "32"
N_REFINE_SCHED = "33"
N_FACE = "40"
N_FACE_CREATE = "41"
N_FACE_SAVE = "42"
N_SELFLIFT = "43"
N_REFINE = "45"
N_SIGMAS = "46"
N_ATTN = "49"
N_VSR = "50"
N_VSR_UNET = "51"
N_VSR_VAE = "52"


UNET_MAIN_REF2VA = "minimax_h3_ref2va_int8_convrot.safetensors"
UNET_MAIN_FL2VA = "minimax_h3_fl2va_int8_convrot.safetensors"
UNET_BY_MODE = {
    "reference": UNET_MAIN_REF2VA,
    "keyframe":  UNET_MAIN_FL2VA,
    "text":      UNET_MAIN_FL2VA,
    "i2v":       UNET_MAIN_FL2VA,
    "v2v":       UNET_MAIN_FL2VA,
    "rv2v":      UNET_MAIN_FL2VA,
}
LORA_ACCEL_REF2VA = "pika_h3_flex_ref2va_v1_bf16.safetensors"
LORA_ACCEL_FL2VA = "pika_h3_flex_fl2va_v1_bf16.safetensors"
LORA_ACCEL_BY_MODE = {
    "reference": LORA_ACCEL_REF2VA,
    "keyframe":  LORA_ACCEL_FL2VA,
    "text":      LORA_ACCEL_FL2VA,
    "i2v":       LORA_ACCEL_FL2VA,
    "v2v":       LORA_ACCEL_FL2VA,
    "rv2v":      LORA_ACCEL_FL2VA,
}
REFINE_UNET = "minimax_h3_hybrid_fl2va_ref2va_b25-49-int8.safetensors"
REFINE_LORA = "minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors"
LATENT_UPSCALER = "minimax_h3_latent_upscaler_3d_bf16.safetensors"
VSR_MODELS = {
    "x2": "relayvsr_x2_lightx2v_int8_convrot.safetensors",
    "x4": "relayvsr_x4_int8_convrot.safetensors",
}


VSR_VAE = {
    "x2": "relayvsr_flash_vae_x2_fp32.safetensors",
    "x4": "relayvsr_flash_vae_x4_fp32.safetensors",
}
VSR_SEED = 60789393598959





_STEPS_BY_TIER = {"fast": 6, "hq25": 25}






_REFINE_NODE_DEFAULTS = {
    "upscale_method": "h3_latent",
    "steps": 4,
    "denoise": 0.6,
}




_H3_ASPECTS = ["1:1", "2:3", "3:2", "3:4", "4:3", "9:16", "16:9", "21:9"]
_H3_MP_STEPS_16X9 = {
    0.2: [608, 352], 0.3: [736, 416], 0.4: [864, 480], 0.5: [960, 544],
    0.6: [1056, 608], 0.7: [1152, 640], 0.8: [1216, 672], 0.9: [1280, 736],
    0.98: [1344, 768], 1.0: [1376, 768], 1.2: [1504, 832], 1.5: [1664, 928],
    1.8: [1824, 1024], 2.0: [1920, 1088],
}
_H3_MP_STEPS = sorted(_H3_MP_STEPS_16X9.keys())
_H3_SIZES = [
    "352p", "416p", "480p", "544p", "608p", "640p", "672p", "736p",
    "768p·0.98", "768p·1.0", "832p", "928p", "1024p", "1088p",
]
_H3_SIZE_TO_MP = dict(zip(_H3_SIZES, _H3_MP_STEPS))
_H3_SIZE_TO_HW = dict(zip(_H3_SIZES, [_H3_MP_STEPS_16X9[m] for m in _H3_MP_STEPS]))
_H3_TASK_TYPES = {
    "reference": "r2v — 参考主体生视频(Reference to Video)",
    "text": "t2v — 文生视频(Text to Video)",
    "keyframe": "fl2v — 首尾帧生视频(First Last to Video)",
    "i2v": "i2v — 图生视频(Image to Video)",
    "v2v": "v2v — 视频生视频(Video to Video)",
    "rv2v": "rv2v — 参考视频生视频(Reference Video to Video)",
}

_H3_BASE_LIMITS = {
    MODEL_ID: {
        "label": MODEL_LABEL,

        "default_aspect_ratio": "16:9",
        "default_megapixels": 0.4,
        "default_res": "864x480",
        "default_size": "480p",
        "aspect_ratios": _H3_ASPECTS,
        "aspect_ratio_values_confirmed": False,
        "mp_steps": _H3_MP_STEPS,
        "sizes": _H3_SIZES,
        "size_to_mp": _H3_SIZE_TO_MP,
        "size_to_hw": _H3_SIZE_TO_HW,
        "sizes_are_aspect_specific": "16:9",
        "non_16x9_pixels": "computed_by_us",
        "size_multiple": 32,

        "frame_rate": 24,
        "min_seconds": 1,
        "max_seconds": 20,
        "seconds_step": 1,
        "platform_seconds_limit_unknown": True,

        "max_images": 9, "max_audios": 3, "max_videos": 3,
        "allow_video": True,

        "modes_confirmed": ["reference"],
        "modes_assumed": ["text", "keyframe", "i2v", "v2v", "rv2v"],
        "unet_main_by_mode": {
            "reference": UNET_MAIN_REF2VA,
            "keyframe":  UNET_MAIN_FL2VA,
            "text":      UNET_MAIN_FL2VA,
        },
        "unet_main_note": "FL2V/T2V 用主模型 fl2va_bf16（不是精修链的 pruned_int8 采样模型）；I2V 暂不单独处理；节点21 出厂即 fl2va_pruned_int8，不随模式变",
        "native_audio": True,
        "multi_segment": True,

        "instance_tiers": {"default": "24G", "plus": "48G", "ultra": "84G"},
        "default_instance": "plus",






        "default_accel_off": True,
        "accel_sampler": "lcm",
        "default_allow_compile": False,
        "default_steps": 20,
        "steps_with_accel": 6,
        "shift_video_with_accel": 12,
        "shift_audio_with_accel": 3,
        "shift_travels_with_steps": True,


        "sampler": "res_multistep",
        "scheduler": "simple",

        "steps_by_tier": {"hq": 20, "hq25": 25, "fast": 6},

        "selflift": {
            "via": "workflow",










            "params": [
                {"key": "scale", "label": "低清倍率", "type": "number",
                 "min": 0.25, "max": 1.0, "step": 0.05, "default": 0.5},
                {"key": "latent_upsample", "label": "上采样插值", "type": "enum",
                 "choices": [{"v": "bilinear", "t": "双线性"},
                             {"v": "nearest", "t": "最近邻"}],
                 "default": "bilinear"},
            ],


            "highres_choices": {"fast": [1, 2, 3], "hq": [3, 5, 8], "hq25": [4, 6, 10]},
            "default": {"enabled": False, "scale": 0.5, "latent_upsample": "bilinear",
                        "highres": {"fast": 2, "hq": 5, "hq25": 6}},

            "scale_choices": [0.5, 0.75],

            "latent_upscale_model": "minimax_h3_latent_upscaler_3d_bf16.safetensors",
        },

        "cancel_api": {"endpoint": "/task/openapi/cancel", "supported": True},


        "instance_tiers": [
            {"v": "default", "label": "Default", "vram": "24G",
             "point_per_sec": 0.17, "yuan_per_hour": 6, "tip": "使用24G显存生成"},
            {"v": "plus",    "label": "Plus",    "vram": "48G",
             "point_per_sec": 0.23, "yuan_per_hour": 8, "tip": "使用48G显存生成"},
            {"v": "ultra",   "label": "Ultra",   "vram": "84G",
             "point_per_sec": 0.45, "yuan_per_hour": 16, "tip": "使用84G显存生成"},
        ],

        "account_api": {
            "endpoint": "/uc/openapi/accountStatus",
            "fields": {
                "api_type": "apiType",
                "coins": "remainCoins",
                "point": "remainPoint",
                "money": "remainMoney",
                "currency": "currency",
                "running": "currentTaskCounts",
            },


            "concurrency": {"enforce": False, "note": "官方接受即通过；被拒按错误翻译"},
            "note": "接口不提供会员等级（基础版/专业版），只有 apiType",
        },
        "usage": {
            "source": "task/openapi/outputs",




            "fields": {"settle": "settleMode", "point": "chargedPoint",
                       "coins": "consumeCoins", "seconds": "taskCostTime",
                       "money": "consumeMoney"},
            "point_unit": "积分",
            "coins_unit": "RH币",
            "money_unit": "¥",
            "show_in_meta": True,

        },


        "post_refine": {
            "via": "workflow",


















            "params": [



                {"key": "mode", "label": "模式", "type": "enum",
                 "choices": [{"v": "refine", "t": "仅精修"},
                             {"v": "upscale", "t": "放大+精修"},
                             {"v": "latent_upscale", "t": "仅放大"}],
                 "default": "upscale"},




                {"key": "upscale_method", "label": "放大算法", "type": "enum",
                 "choices": [{"v": "lanczos", "t": "Lanczos"},
                             {"v": "nvidia_rtx_vsr", "t": "RTX VSR"},
                             {"v": "h3_latent", "t": "H3 潜空间"}],
                 "default": "lanczos"},
                {"key": "mp", "label": "放大目标", "type": "number",
                 "min": 0.5, "max": 2.0, "step": 0.1, "default": 1.0, "unit": "MP",
                 "note": "例：一采 864×480（16:9）时 1.8MP → 1824×1024，最终结果以实际为准"},
















                {"key": "passes", "label": "二采次数", "type": "number",
                 "min": 1, "max": 15, "step": 1, "default": 1,
                 "note": "1 = 放大后精修 1 次；每多 1 次 = 多 1 次同分辨率精修"},
                {"key": "steps", "label": "二采步数", "type": "number",
                 "min": 1, "max": 30, "step": 1, "default": 3},


                {"key": "denoise", "label": "重绘幅度", "type": "number",
                 "min": 0.05, "max": 1.0, "step": 0.05, "default": 0.6},
            ],
            "default": {"mode": "upscale", "mp": 1.0, "passes": 1, "steps": 3,
                        "denoise": 0.6, "upscale_method": "lanczos"},

            "modes": ["refine", "upscale", "latent_upscale"],
            "mp_choices": [1.0, 1.8, 2.0],
            "passes_choices": [1, 2, 3],
            "steps_choices": [3, 6, 10],
            "denoise_choices": [0.2, 0.6, 1.0],
        },
        "post_face": {
            "via": "workflow",

























            "params": [
                {"key": "confidence", "label": "检测阈值", "type": "number",
                 "min": 0.1, "max": 0.9, "step": 0.05, "default": 0.35},
                {"key": "select", "label": "锁定对象", "type": "enum",
                 "choices": [{"v": "largest_face", "t": "最大脸"},
                             {"v": "centre_most", "t": "最靠中心"}],
                 "default": "largest_face"},
                {"key": "denoise", "label": "重绘幅度", "type": "number",
                 "min": 0.0, "max": 1.0, "step": 0.05, "default": 0.4},
                {"key": "steps", "label": "采样步数", "type": "number",
                 "min": 1, "max": 30, "step": 1, "default": 8},
                {"key": "paste_region", "label": "贴回范围", "type": "enum",
                 "choices": [{"v": "face_only", "t": "仅脸部"},
                             {"v": "face_ellipse", "t": "椭圆选区"},
                             {"v": "full_crop", "t": "整个裁剪框"}],
                 "default": "face_only"},
                {"key": "mask_dilation", "label": "贴回区外扩", "type": "number",
                 "min": 0, "max": 64, "step": 1, "default": 16},
                {"key": "feather", "label": "边缘羽化", "type": "number",
                 "min": 0, "max": 64, "step": 1, "default": 24},
            ],
            "default": {"enabled": False, "denoise": 0.4, "steps": 8, "confidence": 0.35,
                        "mask_dilation": 16, "feather": 24, "select": "largest_face",
                        "paste_region": "face_only"},

            "steps_choices": [6, 8, 12],
            "denoise_choices": [0.2, 0.4, 0.6],
        },
        "refine_megapixels": 1.0,
        "refine_steps_default": 3, "refine_steps_range": [1, 30],
        "face_steps_default": 8, "face_steps_range": [1, 30],
        "face_denoise_default": 0.4,
        "refine_denoise_default": 0.6,

        "base_unet_task": "ref2va",
        "refine_unet_task": "fl2va",
        "main_lora_cross_form": True,
        "post_sample_in_scope": ["refine_chain_18_24", "face_refine_27"],
        "post_sample_out_of_scope": ["selflift_26", "third_party_sampler"],
        "third_party_sampler": False,
        "submit_gap_base": 5,
        "note": "原生音画同步+多段一气呵成；r2v 已确认；加速可关（默认关+20步）；默认 plus 防 OOM；"
                "二次采样/脸部修复为生成后采样（走结果卡悬挂图标面板）",
    },
}

_H3_FALLBACK_LIMITS = {
    "label": "", "sizes": ["480p"],
    "min_seconds": 1, "max_seconds": 20,
    "max_images": 9, "max_audios": 3, "max_videos": 3, "allow_video": True,
    "submit_gap_base": 5,
    "note": "未识别的 H3 变体：口径按 H3 已登记表取（不发明数字）",
}


def _h3_limits(model):
    
    lim = _H3_BASE_LIMITS.get(str(model or "").strip())
    return dict(lim) if lim else dict(_H3_FALLBACK_LIMITS, label=str(model or "").strip())



def _h3_ceil32(x):
    return int(math.ceil(float(x) / 32.0) * 32)


def _h3_ratio_value(r):
    
    m = re.match(r"\s*(\d+(?:\.\d+)?)\s*[:：]\s*(\d+(?:\.\d+)?)", str(r or ""))
    if not m:
        return 16 / 9
    a, b = float(m.group(1)), float(m.group(2))
    return a / b if b else 16 / 9


def _h3_mp_to_pixels(mp, aspect_ratio):
    
    ar = str(aspect_ratio or "").strip()
    if ar in ("16:9", "16:9 (宽屏)"):
        hit = _H3_MP_STEPS_16X9.get(float(mp))
        if hit:
            return list(hit)
    r = _h3_ratio_value(ar)
    w = _h3_ceil32(math.sqrt(float(mp) * 1e6 * r))
    h = _h3_ceil32(float(mp) * 1e6 / w)
    return [w, h]



def _h3_task_type_for_mode(mode):
    
    return _H3_TASK_TYPES.get(str(mode or "reference").strip(), _H3_TASK_TYPES["reference"])


def _h3_clamp_seconds(sec, lim):
    
    lo = int(lim.get("min_seconds") or 1)
    hi = int(lim.get("max_seconds") or 15)
    try:
        v = int(round(float(sec)))
    except (TypeError, ValueError):
        v = 5
    return max(lo, min(hi, v))


def _h3_frame_count(duration_sec, frame_rate=24):
    return int(round(float(duration_sec) * int(frame_rate)))

def _h3_build_timeline_data(data, file_names=None):
    
    file_names = file_names or {}
    fn = file_names
    lim = _h3_limits(data.get("model"))
    mode = str(data.get("mode") or "reference").strip()
    seconds = _h3_clamp_seconds(data.get("seconds"), lim)
    frame_rate = int(lim.get("frame_rate") or 24)
    ar = str(data.get("aspect_ratio") or lim["default_aspect_ratio"]).strip()
    size_label = str(data.get("size") or "").strip()
    mp = _H3_SIZE_TO_MP.get(size_label)
    if mp is None:
        mp = float(data.get("megapixels") or lim["default_megapixels"])
    w, h = _h3_mp_to_pixels(mp, ar)


    segs_in = data.get("segments") or []
    segments = []
    cursor = 0
    if segs_in:
        for i, s in enumerate(segs_in):
            dur = _h3_clamp_seconds(s.get("seconds") or s.get("durationSec"), lim)
            fc = _h3_frame_count(dur, frame_rate)
            segments.append({
                "id": f"seg{i}",
                "start": cursor,
                "length": fc,
                "frameCount": fc,
                "durationSec": dur,
                "prompt": str(s.get("prompt") or ""),
                "negativePrompt": str(s.get("negative_prompt") or s.get("negativePrompt") or ""),
                "taskType": "",
                "refs": [], "refAudios": [], "refVideos": [],
                "genImage": {"imageFile": "", "fileName": ""},
                "startImage": s.get("start_image") or s.get("startImage"),
                "endImage": s.get("end_image") or s.get("endImage"),
                "continuityFromPrev": bool(cursor) and bool(s.get("continuity", True)),
                "refImageSize": "match",
                "loras": [],
            })
            cursor += fc
    else:
        fc = _h3_frame_count(seconds, frame_rate)
        segments.append({
            "id": "seg0",
            "start": 0,
            "length": fc,
            "frameCount": fc,
            "durationSec": seconds,
            "prompt": str(data.get("prompt") or ""),
            "negativePrompt": str(data.get("negative_prompt") or data.get("negativePrompt") or ""),
            "taskType": "",
            "refs": [], "refAudios": [], "refVideos": [],
            "genImage": {"imageFile": "", "fileName": ""},
            "startImage": None, "endImage": None,
            "continuityFromPrev": False,
            "refImageSize": "match",
            "loras": [],
        })
        cursor = fc





    keyframes = []
    ff = (fn.get("first_frame") or (data.get("first_frame") and "first_frame.png"))
    lf = (fn.get("last_frame") or (data.get("last_frame") and "last_frame.png"))
    if mode == "keyframe":
        for _img, _is_ff in ((ff, True), (lf, False)):
            if not _img:
                continue
            keyframes.append({
                "id": f"kf{len(keyframes)}", "imageFile": _img, "fileName": "",
                "width": w, "height": h,
                "start": 0, "length": cursor, "frameCount": cursor,
                "durationSec": cursor / float(frame_rate),


                "prompt": "",
                "negativePrompt": str(data.get("negative_prompt") or ""),
                "isStartFrame": _is_ff, "isEndFrame": not _is_ff,
            })

        if not segs_in and segments:
            segments[0]["startImage"] = ff or None
            segments[0]["endImage"] = lf or None










    fn = file_names or {}
    src_imgs = [x for x in (data.get("images") or []) if x]
    src_auds = [x for x in (data.get("audios") or []) if x]
    src_vids = [x for x in (data.get("videos") or []) if x]
    imgs = [f for f in (fn.get("images") or [f"image_{i + 1}.png" for i in range(len(src_imgs))]) if f][: int(lim["max_images"])]
    auds = [f for f in (fn.get("audios") or [f"audio_{i + 1}.wav" for i in range(len(src_auds))]) if f][: int(lim["max_audios"])]
    vids = [f for f in (fn.get("videos") or [f"video_{i + 1}.mp4" for i in range(len(src_vids))]) if f][: int(lim["max_videos"])]
    refs = [{"index": i, "imageFile": f, "fileName": "", "type": "input", "subfolder": ""}
            for i, f in enumerate(imgs)]


    ref_audios = [{"index": i, "audioFile": f, "fileName": "", "type": "input", "subfolder": ""}
                  for i, f in enumerate(auds)]
    ref_videos = [{"index": i, "videoFile": f, "fileName": "", "type": "input", "subfolder": ""}
                  for i, f in enumerate(vids)]


    for _seg in segments:
        _seg["refs"] = list(refs)
        _seg["refAudios"] = list(ref_audios)
        _seg["refVideos"] = list(ref_videos)



    cont_ref = bool(data.get("continue_from_video"))
    ref_vid_file = ""
    if cont_ref and src_vids:
        try:
            _ki = src_vids.index(data["continue_from_video"])
            ref_vid_file = vids[_ki] if _ki < len(vids) else (vids[0] if vids else "")
        except ValueError:
            ref_vid_file = vids[0] if vids else ""






    return {
        "version": 5,
        "editMode": "segment",
        "timelineMode": "segment",
        "totalFrames": cursor,
        "frameRate": frame_rate,
        "durationSec": cursor / float(frame_rate),
        "width": w, "height": h, "refMaxSize": max(w, h),
        "video": {"fileName": "", "videoFile": "", "subfolder": "", "type": "input",
                  "frames": [], "frameMap": []},




        "liveTaePreview": False,




        "segments": segments,
        "keyframes": keyframes,
        "global": {
            "taskType": _h3_task_type_for_mode(mode),


            "prompt": "",
            "refs": [], "refAudios": [], "refVideos": [],
            "referenceVideo": ({"videoFile": ref_vid_file, "fileName": "", "type": "input", "subfolder": ""}
                               if (cont_ref and ref_vid_file)
                               else {"videoFile": "", "fileName": "", "type": "input", "subfolder": ""}),

            "continuousReference": cont_ref,
            "genImage": {"imageFile": "", "fileName": ""},
            "sourceWidth": w, "sourceHeight": h,
            "commonEnabled": True, "commonCollapsed": False,
        },
        "output": {
            "mode": "fixed",
            "aspectRatio": ar,
            "megapixels": float(mp),
            "multiple": int(lim["size_multiple"]),
            "longEdge": max(w, h),
            "width": w, "height": h,
            "maxExportFrames": 0,
            "exportMode": "all",
            "audioMode": "generate",
            "exportSourceImages": False,
            "exportPreFaceRefine": False,
            "refImageSize": "match",

            "continuityEnabled": (len(segments) > 1) or cont_ref,
            "continuityOverlapFrames": 22,
            "continuityMode": "continue",
            "continuityRedraw": 0.1,
            "continuityKeepTail": True,
        },
    }




















def _h3_refine_node_fields(rf, lim, w=None, h=None):
    
    rf = rf or {}
    _rp = {p["key"]: p for p in (((lim or {}).get("post_refine") or {}).get("params") or [])}

    def _v(k):
        v = rf.get(k)
        if v is None or str(v).strip() == "":
            return (_rp.get(k) or {}).get("default")
        return v

    _m = str(_v("mode") or "upscale")
    _um = _v("upscale_method")









    _use_latent = (_m == "latent_upscale") or (str(_um) == "h3_latent")

    n18 = {"mode": _m}

    if _m in ("upscale", "latent_upscale"):
        n18["megapixels"] = float(_v("mp"))


    if _m in ("refine", "upscale"):
        n18["passes"] = max(1, int(_v("passes")))



    if _m == "upscale" and _um:
        n18["upscale_method"] = str(_um)





    n18["skip_fl2v"] = True
    if _m in ("upscale", "latent_upscale"):
        n18["enable_tiling"] = True
        if _use_latent:
            n18["enable_latent_chunking"] = True










            _lum = ((lim or {}).get("selflift") or {}).get("latent_upscale_model")
            n18["latent_upscale_model"] = (_lum or
                                           "minimax_h3_latent_upscaler_3d_bf16.safetensors")
        else:



            n18["enable_latent_chunking"] = False
    else:





        n18["enable_tiling"] = True







    if w and h:
        n18["width"] = int(w)
        n18["height"] = int(h)

    n20 = {}
    if _m in ("refine", "upscale"):
        n20["steps"] = int(_v("steps"))
        n20["denoise"] = float(_v("denoise"))
    return n18, n20


def _h3_face_node_fields(fc, lim):
    
    fc = fc or {}
    _fp = {p["key"]: p for p in (((lim or {}).get("post_face") or {}).get("params") or [])}

    def _v(k):
        v = fc.get(k)
        if v is None or str(v).strip() == "":
            return (_fp.get(k) or {}).get("default")
        return v

    out = {}
    for _k in ("steps", "mask_dilation", "feather"):
        _val = _v(_k)
        if _val is not None:
            out[_k] = int(_val)
    for _k in ("denoise", "confidence"):
        _val = _v(_k)
        if _val is not None:
            out[_k] = float(_val)
    for _k in ("select", "paste_region"):
        _val = _v(_k)
        if _val is not None:
            out[_k] = str(_val)
    return out


def _h3_seed_of(data, sampler=None):
    
    s = sampler or {}
    v = s.get("seed")
    if v is None:
        v = data.get("seed")
    if v is None or str(v).strip() == "":
        import random as _rnd
        v = _rnd.randint(1, 2 ** 31 - 1)
    return int(v)


def _caps():
    
    lim = dict(_H3_BASE_LIMITS[MODEL_ID])
    lim["label"] = MODEL_LABEL
    lim["base_url"] = ""

    lim["unet_main_by_mode"] = dict(UNET_BY_MODE)
    lim["unet_main_note"] = "int8_convrot 主模型：R2V=ref2va，FL2V/T2V/I2V=fl2va；hybrid 是精修链，不是主模型"

    lim["steps_by_tier"] = dict(_STEPS_BY_TIER)
    lim["default_steps"] = 25
    lim["steps_with_accel"] = 6
    lim["default_tier"] = "fast"
    lim["sampler"] = "res_multistep"
    lim["accel_sampler"] = "res_multistep"

    lim.pop("instance_tiers", None)
    lim.pop("account_api", None)
    lim.pop("usage", None)
    lim["no_account"] = True




    lim["post_vsr"] = {
        "via": "workflow",
        "params": [
            {"key": "model", "label": "超分模型", "type": "enum",
             "choices": [{"v": "off", "t": "关"}, {"v": "x2", "t": "2X"}, {"v": "x4", "t": "4X"}],
             "default": "off"},
        ],
        "default": {"model": "off"},
    }



    _pr = dict(lim.get("post_refine") or {})
    _pr["params"] = [dict(p) for p in (_pr.get("params") or [])]
    for _p in _pr["params"]:
        if _p.get("key") in _REFINE_NODE_DEFAULTS:
            _p["default"] = _REFINE_NODE_DEFAULTS[_p["key"]]
    _pr["default"] = dict(_pr.get("default") or {})
    _pr["default"].update(_REFINE_NODE_DEFAULTS)
    _pr["steps_choices"] = [4, 6, 10]
    _pr["denoise_choices"] = [0.2, 0.6, 1.0]
    lim["post_refine"] = _pr
    lim["refine_steps_default"] = _REFINE_NODE_DEFAULTS["steps"]
    lim["refine_denoise_default"] = _REFINE_NODE_DEFAULTS["denoise"]

    lim["refine_unet_task"] = "hybrid"
    lim["note"] = ("自建 ComfyUI · MiniMax H3 导演台（int8 主模型双模式 + 加速两档 + RelayVSR x2/x4 超分）；"
                   "质量档两档：快速6步（默认）/ 标准25步；二采默认 H3潜空间/4步/0.6")
    return lim

VIDEO_MODEL_LIMITS = {MODEL_ID: _caps()}

_FALLBACK_LIMITS = dict(VIDEO_MODEL_LIMITS[MODEL_ID])


def limits(model=None):
    lim = VIDEO_MODEL_LIMITS.get(str(model or "").strip())
    return dict(lim) if lim else dict(_FALLBACK_LIMITS)


def is_video_model(model):
    return str(model or "").strip() == MODEL_ID


def video_models():
    return [MODEL_ID]


def task_type_for_mode(mode):
    return _h3_task_type_for_mode(mode)



def build_timeline_data(data, file_names=None):
    return _h3_build_timeline_data(data, file_names)


def _seed_of(data, sampler=None):
    return _h3_seed_of(data, sampler)


def _clamp_seconds(sec, lim):
    return _h3_clamp_seconds(sec, lim)



_WF_TEMPLATE_JSON = r"""
{
 "1": {
  "inputs": {
   "unet_name": "minimax_h3_ref2va_int8_convrot.safetensors",
   "weight_dtype": "default"
  },
  "class_type": "UNETLoader",
  "_meta": {
   "title": "MiniMax H3 UNET",
   "cnr_id": "comfy-core",
   "ver": "0.33.1"
  }
 },
 "2": {
  "inputs": {
   "clip_name": "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
   "type": "minimax",
   "device": "default"
  },
  "class_type": "CLIPLoader",
  "_meta": {
   "title": "CLIP (minimax / Qwen3-VL)",
   "cnr_id": "comfy-core",
   "ver": "0.33.1"
  }
 },
 "3": {
  "inputs": {
   "vae_name": "minimax_h3_video_vae_fp16.safetensors"
  },
  "class_type": "VAELoader",
  "_meta": {
   "title": "Video VAE",
   "cnr_id": "comfy-core",
   "ver": "0.33.1"
  }
 },
 "4": {
  "inputs": {
   "vae_name": "minimax_h3_audio_vae_fp32.safetensors"
  },
  "class_type": "VAELoader",
  "_meta": {
   "title": "Audio VAE",
   "cnr_id": "comfy-core",
   "ver": "0.33.1"
  }
 },
 "6": {
  "inputs": {
   "fps": [
    "12",
    2
   ],
   "bit_depth": 8,
   "color_space": "sRGB",
   "chroma_subsampling": "none",
   "codec": "none",
   "images": [
    "12",
    0
   ],
   "audio": [
    "12",
    1
   ]
  },
  "class_type": "CreateVideo",
  "_meta": {
   "title": "创建视频",
   "cnr_id": "comfy-core",
   "ver": "0.33.1"
  }
 },
 "7": {
  "inputs": {
   "filename_prefix": "video/MiniMaxH3_Director",
   "format": "auto",
   "format.codec": "auto",
   "codec": "auto",
   "video-preview": "",
   "video": [
    "6",
    0
   ]
  },
  "class_type": "SaveVideo",
  "_meta": {
   "title": "保存视频",
   "cnr_id": "comfy-core",
   "ver": "0.33.1"
  }
 },
 "8": {
  "inputs": {
   "source": [
    "12",
    5
   ]
  },
  "class_type": "PreviewAny",
  "_meta": {
   "title": "Director 运行报告",
   "cnr_id": "comfy-core",
   "ver": "0.33.1"
  }
 },
 "12": {
  "inputs": {
   "task_type": "r2v — 参考主体生视频(Reference to Video)",
   "global_prompt": "",
   "bd_grp_sample": "采样设置",
   "cfg": 1,
   "seed": 666,
   "frame_rate": 24,
   "width": 864,
   "height": 480,
   "ref_max_size": 864,
   "total_frames": 243,
   "timeline_data": "{\"version\":5,\"editMode\":\"segment\",\"totalFrames\":243,\"frameRate\":24,\"video\":{\"fileName\":\"\",\"videoFile\":\"\",\"subfolder\":\"\",\"type\":\"input\",\"frames\":[],\"frameMap\":[],\"sourceFrameCount\":248,\"deletedSourceRanges\":[]},\"videoClips\":[],\"global\":{\"taskType\":\"r2v — 参考主体生视频(Reference to Video)\",\"prompt\":\"\",\"refs\":[],\"referenceVideo\":{\"videoFile\":\"\",\"fileName\":\"\",\"type\":\"input\",\"subfolder\":\"\"},\"continuousReference\":false,\"genImage\":{\"imageFile\":\"\"},\"sourceWidth\":768,\"sourceHeight\":1024,\"refAudios\":[],\"commonEnabled\":false,\"commonCollapsed\":true,\"refVideos\":[]},\"output\":{\"mode\":\"fixed\",\"aspectRatio\":\"16:9 (宽屏)\",\"megapixels\":0.4,\"multiple\":32,\"longEdge\":864,\"width\":864,\"height\":480,\"maxExportFrames\":0,\"exportMode\":\"all\",\"audioMode\":\"generate\",\"exportSourceImages\":false,\"exportPreFaceRefine\":true,\"refImageSize\":\"match\",\"continuityEnabled\":true,\"continuityOverlapFrames\":22,\"continuityMode\":\"continue\",\"continuityRedraw\":0.65,\"continuityKeepTail\":true},\"runSelectEnabled\":false,\"runSelection\":[],\"segments\":[{\"id\":\"msmp44em3oasd\",\"start\":0,\"length\":243,\"frameCount\":243,\"durationSec\":10,\"prompt\":\"\",\"negativePrompt\":\"\",\"taskType\":\"\",\"refs\":[{\"index\":0,\"imageFile\":\"agnes_c145dd04da33.png\",\"fileName\":\"\",\"type\":\"input\",\"subfolder\":\"\"}],\"refAudios\":[],\"refVideos\":[],\"genImage\":{\"imageFile\":\"\",\"fileName\":\"\"},\"startImage\":null,\"endImage\":null,\"continuityFromPrev\":false,\"refImageSize\":\"match\",\"audioOverride\":false,\"loras\":[]}],\"timelineMode\":\"prompt_batch\",\"width\":864,\"height\":480,\"refMaxSize\":864,\"gen\":{\"defaultFrameCount\":124},\"keyframes\":[{\"id\":\"mt9sd6cwfxlbr_s\",\"imageFile\":\"minimax_director_packs/eb64efdab4a5/extra/0059_d5f26b5f.png\",\"width\":768,\"height\":1024,\"start\":0,\"length\":62,\"frameCount\":62,\"durationSec\":5,\"prompt\":\"一个猴子在极速奔跑，跑的过程中裤子掉在地上，但他仍然继续奔跑。过程中伴随自然的跑步声\",\"negativePrompt\":\"bad video\",\"isStartFrame\":true,\"isEndFrame\":false,\"fileName\":\"0059_d5f26b5f.png\",\"type\":\"input\",\"subfolder\":\"minimax_director_packs/eb64efdab4a5/extra\",\"imageB64\":\"\"},{\"id\":\"mt9sd6cwfxlbr_e\",\"imageFile\":\"minimax_director_packs/eb64efdab4a5/extra/0060_4497f409.png\",\"width\":512,\"height\":682,\"start\":62,\"length\":62,\"frameCount\":62,\"durationSec\":5,\"prompt\":\"\",\"negativePrompt\":\"bad video\",\"isStartFrame\":false,\"isEndFrame\":true,\"fileName\":\"0060_4497f409.png\",\"type\":\"input\",\"subfolder\":\"minimax_director_packs/eb64efdab4a5/extra\",\"imageB64\":\"\"},{\"id\":\"mt9sdi7odrnaw_s\",\"imageFile\":\"minimax_director_packs/eb64efdab4a5/extra/0060_4497f409_1.png\",\"width\":512,\"height\":682,\"start\":124,\"length\":62,\"frameCount\":62,\"durationSec\":5,\"prompt\":\"猴子在快速奔跑，双臂自然摆动，跑到一个岩石旁，慢慢的坐下，随着时间的流逝，沙尘慢慢消失，漏出蓝天背景。过程中伴随自然的跑步、坐下时候产生的声音\",\"negativePrompt\":\"bad video\",\"isStartFrame\":true,\"isEndFrame\":false,\"fileName\":\"0060_4497f409_1.png\",\"type\":\"input\",\"subfolder\":\"minimax_director_packs/eb64efdab4a5/extra\",\"imageB64\":\"\"},{\"id\":\"mt9sdi7odrnaw_e\",\"imageFile\":\"minimax_director_packs/eb64efdab4a5/extra/0062_23075d4e.png\",\"width\":768,\"height\":1024,\"start\":186,\"length\":62,\"frameCount\":62,\"durationSec\":5,\"prompt\":\"\",\"negativePrompt\":\"bad video\",\"isStartFrame\":false,\"isEndFrame\":true,\"fileName\":\"0062_23075d4e.png\",\"type\":\"input\",\"subfolder\":\"minimax_director_packs/eb64efdab4a5/extra\",\"imageB64\":\"\"}],\"durationSec\":10,\"shots\":[{\"id\":\"mt9sd6cwfxlbr\",\"durationSec\":5,\"prompt\":\"一个猴子在极速奔跑，跑的过程中裤子掉在地上，但他仍然继续奔跑。过程中伴随自然的跑步声\",\"negativePrompt\":\"bad video\",\"startImage\":{\"imageFile\":\"minimax_director_packs/eb64efdab4a5/extra/0059_d5f26b5f_1.png\",\"width\":768,\"height\":1024,\"fileName\":\"0059_d5f26b5f_1.png\",\"type\":\"input\",\"subfolder\":\"minimax_director_packs/eb64efdab4a5/extra\",\"imageB64\":\"\"},\"endImage\":{\"imageFile\":\"minimax_director_packs/eb64efdab4a5/extra/0060_4497f409_2.png\",\"width\":512,\"height\":682,\"fileName\":\"0060_4497f409_2.png\",\"type\":\"input\",\"subfolder\":\"minimax_director_packs/eb64efdab4a5/extra\",\"imageB64\":\"\"},\"continuityFromPrev\":false},{\"id\":\"mt9sdi7odrnaw\",\"durationSec\":5,\"prompt\":\"猴子在快速奔跑，双臂自然摆动，跑到一个岩石旁，慢慢的坐下，随着时间的流逝，沙尘慢慢消失，漏出蓝天背景。过程中伴随自然的跑步、坐下时候产生的声音\",\"negativePrompt\":\"bad video\",\"startImage\":{\"imageFile\":\"minimax_director_packs/eb64efdab4a5/extra/0060_4497f409_3.png\",\"width\":512,\"height\":682,\"fileName\":\"0060_4497f409_3.png\",\"type\":\"input\",\"subfolder\":\"minimax_director_packs/eb64efdab4a5/extra\",\"imageB64\":\"\"},\"endImage\":{\"imageFile\":\"minimax_director_packs/eb64efdab4a5/extra/0062_23075d4e_1.png\",\"width\":768,\"height\":1024,\"fileName\":\"0062_23075d4e_1.png\",\"type\":\"input\",\"subfolder\":\"minimax_director_packs/eb64efdab4a5/extra\",\"imageB64\":\"\"},\"continuityFromPrev\":true}],\"liveTaePreview\":true,\"batchDetailMode\":\"solo\",\"batchWorkspaces\":{\"r2v\":{\"selectedIndex\":0,\"editMode\":\"segment\",\"runSelectEnabled\":false,\"runSelection\":[],\"segments\":[{\"id\":\"msmp44em3oasd\",\"start\":0,\"length\":243,\"frameCount\":243,\"durationSec\":10,\"prompt\":\"subject_definitions:<Subject 1> 是 <Picture 1> 中的红色火焰系兽耳少女，拥有橙色长发、头顶一对带白色绒毛的尖耳、金黄色瞳孔，身穿红色紧身拉链战斗服，外搭一件半落肩的红白相间夹克，腰间系有皮带。summary:[reference generation] 目标视频依据 <Picture 2> 生成一段高燃打斗场景，描绘 <Subject 1> 在狭窄城市街道中与黑化分身进行近身交锋、施展火焰连击，最终以蓄力重击引发球形火核爆发并定格于角色回望的画面。retention_analysis:<Subject 1>（出现于 [Shot 1]、[Shot 2]、[Shot 3]）：fully_preserved - 角色的外貌特征（橙发、兽耳、红瞳）、服装细节（红色紧身衣、半落肩夹克）以及热血桀骜的气质均完整保留。detailed_description:目标视频为动漫风格的高燃动作短片，光影对比强烈，色彩饱和度高，充满速度感与冲击力。[Shot 1] 镜头以低角度快速推近开始，画面位于一条狭窄的城市街道中，两侧是米色与灰色的建筑墙面。<Subject 1>——那位橙色长发、身着红色紧身战斗服的兽耳少女——正侧身闪避，反手一记直拳重重击中前方一个与她外形相同但色调阴暗的黑化身影。拳风接触的瞬间炸开一圈小型火环，地面砖石随之崩裂出蛛网状裂纹，空气中弥漫着高温扭曲的热浪。[Shot 2] 在 00:03.000，镜头切换为环绕视角并伴随高速剪辑节奏。<Subject 1> 发起连续攻势，她的踢击、转身鞭腿和肘击动作轨迹上全部燃起橙红色的烈焰，发丝与衣摆随风剧烈舞动。随着她的高速移动，画面中出现了明显的视觉残影，火焰特效在狭窄的街道空间中疯狂蔓延，照亮了周围的墙壁。[Shot 3] 在 00:07.000，镜头从低角度猛然拉升至俯视广角。<Subject 1> 在空中完成蓄力，随后将全身火焰能量集中于掌心，向地面释放出一记毁灭性的重击。接触点瞬间爆开一颗巨大的球形火核，强烈的冲击波裹挟着火焰向四周扩散，整个街道被热浪笼罩。烟尘散去后，镜头最后定格在 <Subject 1> 身上，她伫立在废墟中央，燃烧的长发飘动，眼神凌厉地回望镜头。overall_soundscape:激烈的拳脚撞击声、火焰燃烧的呼啸声、砖石碎裂声以及空气受热膨胀的低沉轰鸣声贯穿全片。non_diegetic_music:快节奏的电子摇滚配乐，鼓点密集且强劲，配合动作卡点，营造出紧张热血的战斗氛围。\\n\",\"negativePrompt\":\"\",\"taskType\":\"\",\"refs\":[{\"index\":0,\"imageFile\":\"agnes_c145dd04da33.png\",\"fileName\":\"\",\"type\":\"input\",\"subfolder\":\"\"}],\"refAudios\":[],\"refVideos\":[],\"genImage\":{\"imageFile\":\"\",\"fileName\":\"\"},\"continuityFromPrev\":false,\"refImageSize\":\"match\",\"audioOverride\":false,\"loras\":[],\"referenceVideo\":{\"videoFile\":\"\",\"fileName\":\"\",\"type\":\"input\",\"subfolder\":\"\"},\"_videoFrameCount\":243,\"previewFps\":24,\"previewLive\":true,\"previewStep\":4,\"previewTotalSteps\":4}],\"globalCommon\":{\"commonEnabled\":false,\"commonCollapsed\":true,\"prompt\":\"\\n\",\"refs\":[],\"refAudios\":[],\"refVideos\":[]}},\"t2v\":{\"selectedIndex\":0,\"editMode\":\"segment\",\"runSelectEnabled\":false,\"runSelection\":[],\"segments\":[{\"id\":\"mt9sce7qozsrk\",\"start\":0,\"length\":124,\"frameCount\":124,\"durationSec\":5,\"prompt\":\"\",\"negativePrompt\":\"\",\"taskType\":\"\",\"refs\":[],\"refAudios\":[],\"refVideos\":[],\"genImage\":{\"imageFile\":\"\",\"fileName\":\"\"},\"previewFps\":24,\"refImageSize\":\"match\",\"_videoFrameCount\":124,\"loras\":[]}],\"globalCommon\":{\"commonEnabled\":false,\"commonCollapsed\":false,\"prompt\":\"\",\"refs\":[],\"refAudios\":[],\"refVideos\":[]}},\"i2v\":{\"selectedIndex\":0,\"editMode\":\"segment\",\"runSelectEnabled\":false,\"runSelection\":[],\"segments\":[{\"id\":\"mt9schownt933\",\"start\":0,\"length\":124,\"frameCount\":124,\"durationSec\":5,\"prompt\":\"\",\"negativePrompt\":\"\",\"taskType\":\"\",\"refs\":[],\"refAudios\":[],\"refVideos\":[],\"genImage\":{\"imageFile\":\"\",\"fileName\":\"\"},\"previewFps\":24,\"refImageSize\":\"match\",\"_videoFrameCount\":124,\"loras\":[]}],\"globalCommon\":{\"commonEnabled\":false,\"commonCollapsed\":false,\"prompt\":\"\",\"refs\":[],\"refAudios\":[],\"refVideos\":[]}},\"mixed\":{\"selectedIndex\":0,\"editMode\":\"segment\",\"runSelectEnabled\":false,\"runSelection\":[],\"segments\":[{\"id\":\"muktb1cea6xuw\",\"start\":0,\"length\":124,\"frameCount\":124,\"durationSec\":5,\"prompt\":\"\",\"negativePrompt\":\"\",\"taskType\":\"t2v\",\"refs\":[],\"refAudios\":[],\"refVideos\":[],\"genImage\":{\"imageFile\":\"\",\"fileName\":\"\"},\"previewFps\":24,\"frameRate\":24,\"refImageSize\":\"match\",\"_videoFrameCount\":124,\"loras\":[]}],\"globalCommon\":{\"commonEnabled\":false,\"commonCollapsed\":true,\"prompt\":\"\",\"refs\":[],\"refAudios\":[],\"refVideos\":[],\"t2vCommon\":{\"enabled\":false,\"collapsed\":false,\"prompt\":\"\"}}}}}",
   "bd_grp_advanced": "高级采样",
   "steps": 25,
   "sampler": "res_multistep",
   "scheduler": "simple",
   "shift_video": 12,
   "shift_audio": 3,
   "export_source_images": false,
   "export_pre_face_refine": true,
   "bd_grp_perf": true,
   "clear_vram_between_segments": false,
   "clear_vram_before_refine": true,
   "clear_vram_before_face_refine": false,
   "cache_frames_codec": "",
   "cache_name": "",
   "clear_vram_before_decode": "",
   "minimax_director_ui": "",
   "model": [
    "49",
    0
   ],
   "video_vae": [
    "3",
    0
   ],
   "audio_vae": [
    "4",
    0
   ],
   "clip": [
    "2",
    0
   ],
   "selflift": [
    "43",
    0
   ],
   "refine": [
    "45",
    0
   ],
   "face_refine": [
    "40",
    0
   ],
   "sigmas": [
    "46",
    0
   ],
   "vsr": [
    "50",
    0
   ]
  },
  "class_type": "MiniMaxH3Director",
  "_meta": {
   "title": "MiniMaxH3Director",
   "cnr_id": "minimax-h3-director",
   "aux_id": "AIMixer/ComfyUI_MiniMaxH3_Director",
   "ver": "bdefc5f8037aad286ff1aa3d908dfb3cf13b080b"
  }
 },
 "16": {
  "inputs": {
   "lora_name": "pika_h3_flex_ref2va_v1_bf16.safetensors",
   "strength_model": 1,
   "model": [
    "1",
    0
   ]
  },
  "class_type": "LoraLoaderModelOnly",
  "_meta": {
   "title": "LoRA加载器（仅模型）",
   "cnr_id": "comfy-core",
   "ver": "0.33.1"
  }
 },
 "19": {
  "inputs": {
   "fps": [
    "12",
    2
   ],
   "bit_depth": 8,
   "color_space": "sRGB",
   "chroma_subsampling": "none",
   "codec": "none",
   "images": [
    "12",
    6
   ],
   "audio": [
    "12",
    1
   ]
  },
  "class_type": "CreateVideo",
  "_meta": {
   "title": "创建视频",
   "cnr_id": "comfy-core",
   "ver": "0.33.1"
  }
 },
 "20": {
  "inputs": {
   "filename_prefix": "video/MiniMaxH3_Director_pre",
   "format": "auto",
   "format.codec": "auto",
   "codec": "auto",
   "video-preview": "",
   "video": [
    "19",
    0
   ]
  },
  "class_type": "SaveVideo",
  "_meta": {
   "title": "保存视频",
   "cnr_id": "comfy-core",
   "ver": "0.33.1"
  }
 },
 "23": {
  "inputs": {
   "unet_name": "minimax_h3_hybrid_fl2va_ref2va_b25-49-int8.safetensors",
   "weight_dtype": "default"
  },
  "class_type": "UNETLoader",
  "_meta": {
   "title": "MiniMax H3 UNET",
   "cnr_id": "comfy-core",
   "ver": "0.33.1"
  }
 },
 "30": {
  "inputs": {
   "sage_attention": "auto",
   "allow_compile": false,
   "model": [
    "32",
    0
   ]
  },
  "class_type": "PathchSageAttentionKJ",
  "_meta": {
   "title": "Patch Sage Attention KJ",
   "cnr_id": "comfyui-kjnodes",
   "ver": "1.5.0"
  }
 },
 "31": {
  "inputs": {
   "model": [
    "30",
    0
   ]
  },
  "class_type": "MiniMaxH3MemoryEfficientSageAttentionPatch",
  "_meta": {
   "title": "MiniMax H3 Mem Eff Sage Attention Patch",
   "cnr_id": "comfyui-kjnodes",
   "ver": "1.5.0"
  }
 },
 "32": {
  "inputs": {
   "lora_name": "minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors",
   "strength_model": 1,
   "model": [
    "23",
    0
   ]
  },
  "class_type": "LoraLoaderModelOnly",
  "_meta": {
   "title": "LoRA加载器（仅模型）",
   "cnr_id": "comfy-core",
   "ver": "0.33.1"
  }
 },
 "33": {
  "inputs": {
   "scheduler": "beta",
   "steps": 4,
   "denoise": 0.2,
   "model": [
    "31",
    0
   ]
  },
  "class_type": "BasicScheduler",
  "_meta": {
   "title": "基本调度器",
   "cnr_id": "comfy-core",
   "ver": "0.33.1"
  }
 },
 "40": {
  "inputs": {
   "bd_grp_face_detect": "脸部检测设置",
   "detector": "face_yolov8m.pt",
   "confidence": 0.35,
   "crop_factor": 2.5,
   "canvas_width": 768,
   "canvas_height": 768,
   "canvas_mode": "manual",
   "select": "largest_face",
   "bd_grp_face_sample": "采样设置",
   "denoise": 0.4,
   "steps": 8,
   "sampler": "euler",
   "scheduler": "simple",
   "seed_mode": "inherit",
   "bd_grp_face_paste": "贴回设置",
   "paste_region": "face_only",
   "mask_dilation": 16,
   "feather": 24,
   "colour_match": 1,
   "blend": 1
  },
  "class_type": "MiniMaxH3DirectorFaceRefine",
  "_meta": {
   "title": "MiniMax H3 Director FaceRefine",
   "cnr_id": "minimax-h3-director",
   "aux_id": "aimixer/comfyui_minimaxh3_director",
   "ver": "04abbaf499e9e436fda25c7216d63161d281dd14"
  }
 },
 "41": {
  "inputs": {
   "fps": [
    "12",
    2
   ],
   "bit_depth": 8,
   "color_space": "sRGB",
   "chroma_subsampling": "none",
   "codec": "none",
   "images": [
    "12",
    7
   ],
   "audio": [
    "12",
    1
   ]
  },
  "class_type": "CreateVideo",
  "_meta": {
   "title": "创建视频",
   "cnr_id": "comfy-core",
   "ver": "0.31.1"
  }
 },
 "42": {
  "inputs": {
   "filename_prefix": "video/MiniMaxH3_Director_pre_face",
   "format": "auto",
   "format.codec": "auto",
   "codec": "auto",
   "video": [
    "41",
    0
   ]
  },
  "class_type": "SaveVideo",
  "_meta": {
   "title": "保存视频",
   "cnr_id": "comfy-core",
   "ver": "0.31.1"
  }
 },
 "43": {
  "inputs": {
   "bd_grp_selflift_sample": "渐进采样",
   "split_mode": "highres_steps",
   "highres_steps": 4,
   "transition_step": 6,
   "lowres_scale": 0.5,
   "sampler_mode": "euler",
   "native_low_carry": true,
   "bd_grp_selflift_lift": "提升 / 3D",
   "latent_upscale_model": "minimax_h3_latent_upscaler_3d_bf16.safetensors",
   "latent_upsample": "bilinear",
   "rho": 0,
   "w_min": 0.5,
   "w_max": 1,
   "enable_latent_chunking": false,
   "bd_grp_selflift_tile": "高清分块",
   "enable_tiling": false,
   "tile_count": 2,
   "tile_overlap": 128
  },
  "class_type": "MiniMaxH3DirectorSelfLift",
  "_meta": {
   "title": "MiniMax H3 Director SelfLift",
   "cnr_id": "minimax-h3-director",
   "aux_id": "aimixer/comfyui_minimaxh3_director",
   "ver": "4488602381cfaa422d24e9142a3af2281683675e"
  }
 },
 "45": {
  "inputs": {
   "mode": "upscale",
   "upscale_method": "h3_latent",
   "latent_upscale_model": "minimax_h3_latent_upscaler_3d_bf16.safetensors",
   "sampler": "euler",
   "passes": 1,
   "seed_mode": "inherit",
   "seed": 666895470410980,
   "aspect_ratio": "跟随导演台",
   "megapixels": 1,
   "width": 1280,
   "height": 720,
   "skip_fl2v": true,
   "confirm_first_pass": false,
   "enable_latent_chunking": false,
   "enable_tiling": false,
   "tile_count": 2,
   "tile_overlap": 128,
   "refine_model": [
    "31",
    0
   ],
   "sigmas": [
    "33",
    0
   ]
  },
  "class_type": "MiniMaxH3DirectorRefine",
  "_meta": {
   "title": "MiniMax H3 Director Refine",
   "cnr_id": "minimax-h3-director",
   "aux_id": "aimixer/comfyui_minimaxh3_director",
   "ver": "576424fb252b2b4a538e792027f7db1a5ef376e4"
  }
 },
 "46": {
  "inputs": {
   "sigmas": "1.0, 0.972973, 0.923077, 0.8, 0.571429, 0.333333, 0.0"
  },
  "class_type": "ManualSigmas",
  "_meta": {
   "title": "自定义Sigmas",
   "cnr_id": "comfy-core",
   "ver": "0.45.2"
  }
 },
 "49": {
  "inputs": {
   "attention": "comfy kitchen attention",
   "model": [
    "16",
    0
   ]
  },
  "class_type": "ModelAttentionBackend",
  "_meta": {
   "title": "模型注意力后端",
   "cnr_id": "comfy-core",
   "ver": "0.45.2"
  }
 },
 "50": {
  "inputs": {
   "seed": 60789393598959,
   "steps": 1,
   "cfg": 1,
   "sampler": "euler",
   "scheduler": "simple",
   "denoise": 1,
   "detail": 1,
   "model": [
    "51",
    0
   ],
   "vae": [
    "52",
    0
   ]
  },
  "class_type": "MiniMaxH3DirectorRelayVSR",
  "_meta": {
   "title": "MiniMax H3 Director RelayVSR",
   "cnr_id": "minimax-h3-director",
   "ver": "85c66f59d6b13bec71324271258fcae07a2a5898"
  }
 },
 "51": {
  "inputs": {
   "unet_name": "relayvsr_x2_lightx2v_int8_convrot.safetensors",
   "weight_dtype": "default"
  },
  "class_type": "UNETLoader",
  "_meta": {
   "title": "UNet加载器",
   "cnr_id": "comfy-core",
   "ver": "0.45.2"
  }
 },
 "52": {
  "inputs": {
   "vae_name": "relayvsr_flash_vae_x2_fp32.safetensors"
  },
  "class_type": "VAELoader",
  "_meta": {
   "title": "加载VAE",
   "cnr_id": "comfy-core",
   "ver": "0.45.2"
  }
 }
}
"""


def workflow_template():
    
    return json.loads(_WF_TEMPLATE_JSON)


def _inputs(wf, nid):
    return wf[str(nid)]["inputs"]


def prune_to_outputs(wf, roots=("7",)):
    
    keep, stack = set(), [str(r) for r in roots]
    while stack:
        nid = stack.pop()
        if nid in keep or nid not in wf:
            continue
        keep.add(nid)
        for v in (wf[nid].get("inputs") or {}).values():
            if isinstance(v, (list, tuple)) and len(v) == 2 and isinstance(v[0], str) and v[0] in wf:
                stack.append(v[0])
    return {k: v for k, v in wf.items() if k in keep}


def refine_node_fields(rf, w=None, h=None):
    
    lim = limits(MODEL_ID)
    n18, n20 = _h3_refine_node_fields(rf, lim, w, h)
    out = {}

    for k in ("mode", "upscale_method", "sampler", "passes", "seed_mode", "aspect_ratio",
              "megapixels", "width", "height", "skip_fl2v", "confirm_first_pass",
              "enable_latent_chunking", "enable_tiling", "tile_count", "tile_overlap",
              "latent_upscale_model"):
        if k in n18:
            out[k] = n18[k]
    out["confirm_first_pass"] = False




    out["enable_tiling"] = False
    out["enable_latent_chunking"] = False

    return out, n20


def face_node_fields(fc):
    return _h3_face_node_fields(fc, limits(MODEL_ID))


def build_workflow(data, timeline, accel=None, quality=None, sampler=None,
                   refine=None, face=None, vsr=None, selflift=None):
    
    wf = workflow_template()
    lim = limits(MODEL_ID)
    mode = str(data.get("mode") or "reference").strip()
    accel = bool(accel)
    rf = refine or {}
    fc = face or {}
    vs = vsr or {}
    sl = selflift or {}


    _inputs(wf, N_MAIN_UNET)["unet_name"] = UNET_BY_MODE.get(mode, UNET_MAIN_REF2VA)


    _inputs(wf, N_LORA_MAIN)["lora_name"] = LORA_ACCEL_BY_MODE.get(mode, LORA_ACCEL_REF2VA)
    _inputs(wf, N_LORA_MAIN)["strength_model"] = 1


    _inputs(wf, N_REFINE_UNET)["unet_name"] = REFINE_UNET
    _inputs(wf, N_LORA_REFINE)["lora_name"] = REFINE_LORA
    _inputs(wf, N_LORA_REFINE)["strength_model"] = 1


    i12 = _inputs(wf, N_DIRECTOR)
    i12["task_type"] = task_type_for_mode(mode)
    _sampler = dict(sampler or {})


    tier = str(data.get("quality_tier") or lim.get("default_tier") or "fast")
    accel = (tier == "fast")
    step_map = lim.get("steps_by_tier") or _STEPS_BY_TIER
    if not _sampler.get("steps"):
        _sampler["steps"] = int(step_map.get(tier) or (6 if accel else 25))
    i12["steps"] = int(_sampler["steps"])
    i12["sampler"] = _sampler.get("sampler") or lim.get("sampler") or "res_multistep"
    i12["scheduler"] = _sampler.get("scheduler") or lim.get("scheduler") or "simple"
    i12["shift_video"] = _sampler.get("shift_video", 12)
    i12["shift_audio"] = _sampler.get("shift_audio", 3)
    i12["seed"] = _seed_of(data, _sampler)
    i12["cfg"] = _sampler.get("cfg", 1)




    if int(i12["steps"]) != 6:
        wf[N_SIGMAS] = {
            "class_type": "BasicScheduler",
            "inputs": {
                "model": ["49", 0],
                "scheduler": str(i12.get("scheduler") or lim.get("scheduler") or "simple"),
                "steps": int(i12["steps"]),
                "denoise": 1.0,
            },
            "_meta": {"title": "基础调度器（按质量档）", "cnr_id": "comfy-core"},
        }
    i12["timeline_data"] = json.dumps(timeline, ensure_ascii=False, separators=(",", ":"))
    i12["width"] = int(timeline.get("width") or 864)
    i12["height"] = int(timeline.get("height") or 480)
    i12["frame_rate"] = int(timeline.get("frameRate") or 24)
    i12["total_frames"] = int(timeline.get("totalFrames") or 0)
    i12["ref_max_size"] = int(timeline.get("refMaxSize") or max(i12["width"], i12["height"]))
    i12["global_prompt"] = ""


    if str(rf.get("mode") or "off") == "off":
        i12.pop("refine", None)
        for nid in (N_REFINE, N_REFINE_UNET, N_LORA_REFINE, N_SAGE_KJ, N_SAGE_MEM, N_REFINE_SCHED):
            wf.pop(str(nid), None)
    else:
        _f, _sched = refine_node_fields(rf, i12["width"], i12["height"])
        _inputs(wf, N_REFINE).update(_f)

        if _sched:
            _inputs(wf, N_REFINE_SCHED).update(_sched)
        i12["refine"] = [N_REFINE, 0]


    if not fc.get("enabled"):
        i12.pop("face_refine", None)
        for nid in (N_FACE, N_FACE_CREATE, N_FACE_SAVE):
            wf.pop(str(nid), None)
    else:
        _inputs(wf, N_FACE).update(face_node_fields(fc))
        i12["face_refine"] = [N_FACE, 0]


    vm = str(vs.get("model") or "off").strip().lower()
    if vm not in VSR_MODELS:
        i12.pop("vsr", None)
        for nid in (N_VSR, N_VSR_UNET, N_VSR_VAE):
            wf.pop(str(nid), None)
    else:
        _inputs(wf, N_VSR_UNET)["unet_name"] = VSR_MODELS[vm]
        _inputs(wf, N_VSR_VAE)["vae_name"] = VSR_VAE[vm]
        i12["vsr"] = [N_VSR, 0]


    if not sl.get("enabled"):
        i12.pop("selflift", None)
        wf.pop(N_SELFLIFT, None)
    else:








        _sl_cap = (lim.get("selflift") or {})
        _hires = (sl.get("highres") or {})
        _hr = _hires.get(tier)
        if _hr is None:
            _hr = (((_sl_cap.get("default") or {}).get("highres") or {}).get(tier))
        _n43 = _inputs(wf, N_SELFLIFT)
        if _hr is not None:
            _n43["highres_steps"] = int(_hr)
        if sl.get("scale") is not None:
            _n43["lowres_scale"] = float(sl["scale"])
        if sl.get("latent_upsample"):
            _n43["latent_upsample"] = str(sl["latent_upsample"])
        if _sl_cap.get("latent_upscale_model"):
            _n43["latent_upscale_model"] = str(_sl_cap["latent_upscale_model"])
        if _sl_cap.get("sampler_mode"):
            _n43["sampler_mode"] = str(_sl_cap["sampler_mode"])












    return prune_to_outputs(wf, roots=(N_SAVE, N_PRE_SAVE, N_FACE_SAVE))



import time
import uuid
import urllib.request
import urllib.error

_ENV_KEYS = {
    "base_url": "COMFYUI_BASE_URL",
    "api_key": "COMFYUI_API_KEY",
}
_META_PREFIX = "comfyui:"
_WRITABLE = ("base_url", "api_key", "enabled", "video_enabled", "image_enabled", "audio_enabled")
_DB_PATH = None


def _db():
    global _DB_PATH
    if _DB_PATH and os.path.exists(_DB_PATH):
        return _DB_PATH
    for p in (os.path.join(os.path.dirname(__file__), "..", "data", "app.db"),
              os.path.join(os.getcwd(), "data", "app.db")):
        p = os.path.abspath(p)
        if os.path.exists(p):
            _DB_PATH = p
            return p
    return None


def get(key):
    path = _db()
    if path:
        try:
            con = sqlite3.connect(path, timeout=5)
            row = con.execute("SELECT value FROM meta WHERE key=?", (_META_PREFIX + key,)).fetchone()
            con.close()
            if row and row[0] not in (None, ""):
                return row[0]
        except Exception:
            pass
    return os.environ.get(_ENV_KEYS.get(key, ""), "")


def save(patch):
    path = _db()
    if not path:
        return
    con = sqlite3.connect(path, timeout=5)
    try:
        con.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
        for k, v in (patch or {}).items():
            if k in _WRITABLE:
                con.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
                            (_META_PREFIX + k, "" if v is None else str(v)))
        con.commit()
    finally:
        con.close()


def base_url():
    return str(get("base_url") or "").strip().rstrip("/")


def api_key():
    return str(get("api_key") or "").strip()


def video_enabled():
    return str(get("video_enabled") or "").lower() in ("1", "true", "yes", "on")


def image_enabled():
    
    return str(get("image_enabled") or "").lower() in ("1", "true", "yes", "on")


def audio_enabled():
    
    return str(get("audio_enabled") or "").lower() in ("1", "true", "yes", "on")


def config_snapshot():
    return {"base_url": base_url(), "api_key": bool(api_key()),
            "enabled": str(get("enabled") or "1").lower() not in ("0", "false", "no"),
            "video_enabled": video_enabled(), "image_enabled": image_enabled(),
            "audio_enabled": audio_enabled()}


def _http(method, url, payload=None, timeout=60):
    
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if api_key():
        headers["Authorization"] = "Bearer " + api_key()
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except Exception as e:
        return 0, str(e).encode("utf-8")


def test_connection(url=None, timeout=15):
    u = (url or base_url()).rstrip("/")
    if not u:
        return False, "未配置 ComfyUI 地址", {}
    st, body = _http("GET", u + "/object_info", timeout=timeout)
    if st != 200:
        try:
            msg = json.loads(body.decode("utf-8", "replace")).get("error", "")
        except Exception:
            msg = body.decode("utf-8", "replace")[:120]
        return False, "连接失败（HTTP %s）%s" % (st, ("：" + msg) if msg else ""), {}
    try:
        info = json.loads(body.decode("utf-8"))
    except Exception:
        info = {}


    need_video = ["MiniMaxH3Director", "MiniMaxH3DirectorRefine", "MiniMaxH3DirectorRelayVSR"]
    need_image = ["AigcStudioGenius"]
    has_video = all(n in info for n in need_video)
    has_image = all(n in info for n in need_image)
    if not (has_video or has_image):
        return False, "缺少所需节点：视频需 %s，生图需 %s" % (
            "、".join(need_video), "、".join(need_image)), {"nodes": len(info)}
    ready = []
    if has_video:
        ready.append("视频 H3 就绪")
    if has_image:
        ready.append("图片 Qwen 一体节点就绪")
    return True, "连接正常（%s）" % "、".join(ready), {
        "nodes": len(info), "video": has_video, "image": has_image}


def upload_image(path, filename=None, subfolder="", timeout=60):
    
    boundary = "----comfyui" + uuid.uuid4().hex
    name = filename or os.path.basename(path)
    with open(path, "rb") as f:
        blob = f.read()
    parts = []
    head = ('--%s\r\nContent-Disposition: form-data; name="image"; filename="%s"\r\n'
            'Content-Type: application/octet-stream\r\n\r\n' % (boundary, name))
    parts.append(head.encode("utf-8"))
    parts.append(blob)
    sub = ('\r\n--%s\r\nContent-Disposition: form-data; name="subfolder"\r\n\r\n%s\r\n'
           % (boundary, subfolder))
    parts.append(sub.encode("utf-8"))
    parts.append(("--%s--\r\n" % boundary).encode("utf-8"))
    body = b"".join(parts)
    headers = {"Content-Type": "multipart/form-data; boundary=" + boundary,
               "Accept": "application/json"}
    if api_key():
        headers["Authorization"] = "Bearer " + api_key()
    req = urllib.request.Request(base_url() + "/upload/image", data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            d = json.loads(r.read().decode("utf-8"))
            return d.get("name") or name
    except Exception as e:
        raise RuntimeError("上传素材失败：%s" % e)


def submit(workflow, client_id=None, timeout=60):
    
    payload = {"prompt": workflow, "client_id": client_id or uuid.uuid4().hex}
    st, body = _http("POST", base_url() + "/prompt", payload, timeout=timeout)
    if st != 200:
        try:
            d = json.loads(body.decode("utf-8"))
            msg = json.dumps(d.get("error") or d, ensure_ascii=False)


            ne = d.get("node_errors") or {}
            if isinstance(ne, dict) and ne:
                bits = []
                for nid, nd in ne.items():
                    cls = nd.get("class_type") or ""
                    for er in (nd.get("errors") or []):
                        det = er.get("details") or er.get("message") or ""
                        inp = (er.get("extra_info") or {}).get("input_name") or ""
                        bits.append("节点%s(%s) %s%s" % (
                            nid, cls, det, (" [" + inp + "]") if inp else ""))
                if bits:
                    msg += "；" + "；".join(bits[:8])
        except Exception:
            msg = body.decode("utf-8", "replace")[:300]
        raise RuntimeError("ComfyUI 提交失败（HTTP %s）：%s" % (st, msg))
    d = json.loads(body.decode("utf-8"))
    pid = d.get("prompt_id")
    if not pid:
        raise RuntimeError("ComfyUI 提交未返回 prompt_id：%s" % str(d)[:300])
    return pid


def poll_status(prompt_id, timeout=30):
    
    st, body = _http("GET", base_url() + "/history/" + urllib.parse.quote(str(prompt_id)), timeout=timeout)
    if st != 200:
        return {"status": "error", "error": "查询历史失败（HTTP %s）" % st}
    try:
        hist = json.loads(body.decode("utf-8"))
    except Exception as e:
        return {"status": "error", "error": "历史解析失败：%s" % e}
    entry = hist.get(str(prompt_id))
    if not entry:

        return {"status": "running", "phase": queue_state(prompt_id, timeout=timeout) or "running"}
    stt = entry.get("status") or {}
    status_str = str(stt.get("status_str") or "")
    if status_str.lower() in ("error", "failed"):
        msgs = stt.get("messages") or []
        err = ""
        for m in msgs:
            if isinstance(m, list) and len(m) > 1 and isinstance(m[1], dict):
                err = m[1].get("exception_message") or err
        return {"status": "error", "error": err or "ComfyUI 执行失败"}
    if stt.get("completed"):
        return {"status": "succeeded", "outputs": entry.get("outputs") or {}, "phase": "running"}
    return {"status": "running", "phase": queue_state(prompt_id, timeout=timeout) or "running"}


def queue_state(prompt_id, timeout=30):
    
    try:
        st, body = _http("GET", base_url() + "/queue", timeout=timeout)
        if st != 200:
            return None
        q = json.loads(body.decode("utf-8"))
    except Exception:
        return None
    pid = str(prompt_id)
    for item in (q.get("queue_running") or []):
        if isinstance(item, (list, tuple)) and len(item) > 1 and str(item[1]) == pid:
            return "running"
    for item in (q.get("queue_pending") or []):
        if isinstance(item, (list, tuple)) and len(item) > 1 and str(item[1]) == pid:
            return "queued"
    return None


def parse_outputs(prompt_id, outputs, prefix="comfyui"):
    
    found = []
    for nid, node in (outputs or {}).items():
        for key in ("images", "gifs", "videos"):
            for item in (node.get(key) or []):
                if isinstance(item, dict) and item.get("filename"):
                    found.append({
                        "filename": item["filename"],
                        "subfolder": item.get("subfolder") or "",
                        "type": item.get("type") or "output",
                        "node": nid,
                    })
    if not found:
        return []

    order = {N_SAVE: 0, N_PRE_SAVE: 1, N_FACE_SAVE: 2}
    found.sort(key=lambda x: order.get(str(x["node"]), 9))
    return found


def view_url(item):
    q = urllib.parse.urlencode({"filename": item["filename"],
                                "subfolder": item.get("subfolder") or "",
                                "type": item.get("type") or "output"})
    return base_url() + "/view?" + q


def cancel(prompt_id, timeout=30):
    st, body = _http("POST", base_url() + "/interrupt", None, timeout=timeout)
    return st == 200, ("已请求中断" if st == 200 else body.decode("utf-8", "replace")[:200])














IMG_MODEL_RECIPES = {




    "Qwen-Image-2.1":       {"steps": 40, "cfg": 1.0, "sampler": "euler", "scheduler": "simple"},
    "Qwen-Image-2.1-Turbo": {"steps": 8,  "cfg": 1.0, "sampler": "euler", "scheduler": "simple"},
}

_IMAGE_WF = {
    "1": {
        "inputs": {
            "mode": "文生图",
            "model": "Qwen-Image-2.1",
            "prompt": "",
            "canvas": "16:9 · 2752×1536",
            "seed": 0,
            "steps": 40,
            "cfg": 1,
            "sampler": "euler",
            "scheduler": "simple",
            "image1_name": "（不使用）",
            "image2_name": "（不使用）",
            "image3_name": "（不使用）",
            "image4_name": "（不使用）",
            "image5_name": "（不使用）",
            "image6_name": "（不使用）",
            "image7_name": "（不使用）",
            "image8_name": "（不使用）",
            "image9_name": "（不使用）",
            "image10_name": "（不使用）",
            "image11_name": "（不使用）",
            "image12_name": "（不使用）",
            "image13_name": "（不使用）",
            "image14_name": "（不使用）",
            "image15_name": "（不使用）",
            "image16_name": "（不使用）",


            "mask_name": "（不使用）",
            "denoise": 1,
            "upscale": "关",


            "pe": "关",
        },
        "class_type": "AigcStudioGenius",
        "_meta": {"title": "图片生成 · 一体节点"},
    }
}


def image_workflow_template():
    
    return json.loads(json.dumps(_IMAGE_WF, ensure_ascii=False))


def image_models():
    return [IMG_MODEL_ID, IMG_MODEL_TURBO_ID]


def image_limits(model=None):
    
    return {
        "label": (IMG_MODEL_TURBO_LABEL if str(model) == IMG_MODEL_TURBO_ID else IMG_MODEL_LABEL),
        "tiers": list(IMG_TIERS),
        "ratios": list(IMG_RATIOS),
        "max_ref_images": 16,
        "seed": True,
        "can_t2i": True, "can_edit": True,


        "prompt_enhance": {"label": "提示词增强", "param": "pe", "type": "bool", "default": False},
    }


def image_model_limits_map():
    
    return {m: image_limits(m) for m in image_models()}


def build_image_workflow(prompt, ratio=None, tier=None, seed=None,
                         ref_names=None, mask_name=None, pe=None, model=None):
    
    wf = image_workflow_template()
    inp = wf[IMG_NODE]["inputs"]
    inp["prompt"] = str(prompt or "").strip()



    m = str(model or "").strip()

    m = IMG_ID_TO_NODE_MODEL.get(m, m)
    if m not in IMG_MODEL_RECIPES:
        m = "Qwen-Image-2.1"
    rec = IMG_MODEL_RECIPES[m]
    inp["model"] = m
    inp["steps"] = rec["steps"]
    inp["cfg"] = rec["cfg"]
    inp["sampler"] = rec["sampler"]
    inp["scheduler"] = rec["scheduler"]

    r = str(ratio or "").strip()
    inp["canvas"] = IMG_CANVAS_BY_RATIO.get(r, IMG_CANVAS_BY_RATIO["16:9"])

    t = str(tier or "").strip().upper()
    inp["upscale"] = IMG_UPSCALE_BY_TIER.get(t, "关")

    names = [str(x) for x in (ref_names or []) if x]
    mask = str(mask_name or "").strip()
    if mask and mask != "（不使用）" and not names:
        raise ValueError("局部编辑必须有原图（ref_names[0]），不能只传蒙版")
    is_i2i = bool(names)
    inp["mode"] = "图生图" if is_i2i else "文生图"
    for i in range(16):
        inp["image%d_name" % (i + 1)] = names[i] if i < len(names) else "（不使用）"
    inp["mask_name"] = mask or "（不使用）"

    p = str(pe or "").strip()
    if p in ("开", "on", "true", "1"):
        inp["pe"] = "开"
    elif p in ("关", "off", "false", "0"):
        inp["pe"] = "关"
    if seed not in (None, ""):
        try:
            inp["seed"] = int(seed) & 0xffffffffffffffff
        except (TypeError, ValueError):
            pass
    return wf


def parse_image_outputs(outputs):
    
    found = []
    for _nid, node in (outputs or {}).items():
        for item in (node.get("images") or []):
            if isinstance(item, dict) and item.get("filename"):
                found.append({
                    "filename": item["filename"],
                    "subfolder": item.get("subfolder") or "",
                    "type": item.get("type") or "output",
                    "node": _nid,
                })
    return found








_AUDIO_WF = {
    "1": {
        "inputs": {
            "mode": "预置音色",
            "text": "",
            "checkpoint": "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
            "language": "Auto",
            "speaker": "Vivian",
            "instruct": "",
            "ref_audio_name": "（不使用）",
            "ref_text": "",
            "x_vector_only": False,
            "dtype": "bfloat16",
            "device": "auto",
            "attn": "sdpa",
            "upscale": "关",
            "audiosr_model": "speech",
            "audiosr_steps": 50,
            "audiosr_guidance": 3.5,
            "audiosr_seed": 42,
        },
        "class_type": "AigcStudioAudioGenius",
        "_meta": {"title": "音频生成 · 一体节点"},
    }
}


def audio_workflow_template():
    
    return json.loads(json.dumps(_AUDIO_WF, ensure_ascii=False))


def audio_models():
    return list(AUD_CKPT)


def audio_model_labels():
    return dict(AUD_MODEL_LABELS)


def audio_model_limits_map():
    
    out = {}
    for mid, (_ckpt, _mode, source) in AUD_CKPT.items():
        caps = {
            "label": AUD_MODEL_LABELS[mid],
            "ref": {"mode": "required" if source == "clone" else "none",
                    "formats": ["wav", "mp3"], "maxBytes": 15 * 1024 * 1024,
                    "maxRefs": 1},
            "preset": ({"mode": "list", "voices": list(AUD_SPEAKERS),
                        "default": "Vivian"} if source == "preset" else None),
            "speed": None,
            "tag_groups": (),
            "voice_source": source,
        }
        if source == "design":
            caps["design"] = {"preview_text": ""}
        out[mid] = caps
    return out


def build_audio_workflow(text, model_id="", ref_name="", preset_voice="",
                         voice_desc="", sample_rate="24KHz", language="Auto"):
    
    wf = audio_workflow_template()
    inp = wf[AUD_NODE]["inputs"]
    inp["text"] = str(text or "").strip()



    lang = str(language or "").strip()
    inp["language"] = lang if lang in AUD_LANGUAGES else "Auto"

    mid = str(model_id or "").strip()
    ckpt, mode, source = AUD_CKPT.get(mid, AUD_CKPT["comfyui-qwen-tts-voice"])
    inp["checkpoint"] = ckpt
    inp["mode"] = mode
    if source == "preset":
        spk = str(preset_voice or "").strip()
        inp["speaker"] = spk if spk in AUD_SPEAKERS else "Vivian"
    if source in ("preset", "design"):
        inp["instruct"] = str(voice_desc or "").strip()
    if source == "clone":
        name = str(ref_name or "").strip()
        inp["ref_audio_name"] = name if name else "（不使用）"

    if str(sample_rate or "").strip() == "48KHz":
        inp["upscale"] = "48K"
        inp.update(AUD_SR_FIXED)
    return wf


def upload_audio(path, filename=None, subfolder="", timeout=60):
    
    boundary = "----comfyui" + uuid.uuid4().hex
    name = filename or os.path.basename(path)
    with open(path, "rb") as f:
        blob = f.read()
    parts = []
    head = ('--%s\r\nContent-Disposition: form-data; name="audio"; filename="%s"\r\n'
            'Content-Type: application/octet-stream\r\n\r\n' % (boundary, name))
    parts.append(head.encode("utf-8"))
    parts.append(blob)
    sub = ('\r\n--%s\r\nContent-Disposition: form-data; name="subfolder"\r\n\r\n%s\r\n'
           % (boundary, subfolder))
    parts.append(sub.encode("utf-8"))
    parts.append(("--%s--\r\n" % boundary).encode("utf-8"))
    body = b"".join(parts)
    headers = {"Content-Type": "multipart/form-data; boundary=" + boundary,
               "Accept": "application/json"}
    if api_key():
        headers["Authorization"] = "Bearer " + api_key()
    req = urllib.request.Request(base_url() + "/upload/audio", data=body,
                                 headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            d = json.loads(r.read().decode("utf-8"))
            return d.get("name") or name
    except Exception as e:
        raise RuntimeError("上传参考音频失败：%s" % e)


def parse_audio_outputs(outputs):
    
    found = []
    for _nid, node in (outputs or {}).items():
        for key in ("audio", "audios", "images"):
            for item in (node.get(key) or []):
                if isinstance(item, dict) and item.get("filename"):
                    found.append({
                        "filename": item["filename"],
                        "subfolder": item.get("subfolder") or "",
                        "type": item.get("type") or "output",
                        "node": _nid,
                    })
    return found

