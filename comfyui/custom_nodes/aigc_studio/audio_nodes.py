


import os


def _import_audiosr_offline():
    
    import huggingface_hub.constants as hc
    old = hc.HF_HUB_OFFLINE
    old_env = os.environ.get("HF_HUB_OFFLINE")
    hc.HF_HUB_OFFLINE = True
    os.environ["HF_HUB_OFFLINE"] = "1"
    try:
        from audiosr import build_model, super_resolution
        return build_model, super_resolution
    finally:
        hc.HF_HUB_OFFLINE = old
        if old_env is None:
            os.environ.pop("HF_HUB_OFFLINE", None)
        else:
            os.environ["HF_HUB_OFFLINE"] = old_env




QWEN_TTS_CHECKPOINTS = [
    "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
    "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice",
    "Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign",
    "Qwen/Qwen3-TTS-12Hz-1.7B-Base",
    "Qwen/Qwen3-TTS-12Hz-0.6B-Base",
]


SPEAKERS = [
    "Vivian",
    "Serena",
    "Uncle_Fu",
    "Dylan",
    "Eric",
    "Ryan",
    "Aiden",
    "Ono_Anna",
    "Sohee",
]


LANGUAGES = [
    "Auto", "Chinese", "English", "Japanese", "Korean",
    "German", "French", "Russian", "Portuguese", "Spanish", "Italian",
]

MODES = ("custom_voice", "voice_design", "clone")
MODE_HINT = {
    "custom_voice": "CustomVoice",
    "voice_design": "VoiceDesign",
    "clone": "Base",
}


OUTPUT_PREFIX = "aigc_"



_MODEL_CACHE = {}


class QwenTTSModelWrap:
    

    def __init__(self, model, checkpoint):
        self.model = model
        self.checkpoint = checkpoint


def _torch_dtype(name):
    import torch
    return {"bfloat16": torch.bfloat16, "float16": torch.float16,
            "float32": torch.float32}[name]


def _wav_to_audio(wav, sr):
    
    import numpy as np
    import torch
    if hasattr(wav, "detach"):
        wav = wav.detach().cpu().float().numpy()
    arr = np.asarray(wav, dtype=np.float32)
    ndim = len(arr.shape)
    if ndim == 1:
        arr = arr[None, :]
    elif ndim == 2 and arr.shape[0] >= arr.shape[1]:
        arr = arr.T
    elif ndim != 2:
        raise ValueError("无法识别的音频形状: %s" % (arr.shape,))
    return {"waveform": torch.from_numpy(arr).unsqueeze(0),
            "sample_rate": int(sr)}


def _save_audio(audio, filename_prefix=OUTPUT_PREFIX):
    

    import folder_paths
    import soundfile as sf

    prefix = str(filename_prefix or "").strip() or OUTPUT_PREFIX
    if not prefix.startswith(OUTPUT_PREFIX):
        prefix = OUTPUT_PREFIX + prefix

    out_dir = folder_paths.get_output_directory()
    os.makedirs(out_dir, exist_ok=True)
    i = 0
    while os.path.exists(os.path.join(out_dir, "%s_%05d.wav" % (prefix, i))):
        i += 1
    fname = "%s_%05d.wav" % (prefix, i)

    wf = audio["waveform"][0].detach().cpu().float().numpy().T
    sf.write(os.path.join(out_dir, fname), wf, int(audio["sample_rate"]))

    return {"ui": {"audio": [{"filename": fname, "subfolder": "", "type": "output"}]}}



AUDIOSR_TARGETS = ("关", "48K")
AUDIOSR_MODEL = "speech"
AUDIOSR_STEPS = 50
AUDIOSR_GUIDANCE = 3.5
_AUDIOSR_CACHE = {}


def _cuda_available():
    try:
        import torch
        return torch.cuda.is_available()
    except Exception:
        return False





GENIUS_MODES = ("预置音色", "文字造音色", "声音克隆")
GENIUS_MODE_DEFAULT_CKPT = {
    "预置音色": "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
    "文字造音色": "Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign",
    "声音克隆": "Qwen/Qwen3-TTS-12Hz-1.7B-Base",
}
GENIUS_MODE_KEY = {
    "预置音色": "custom_voice",
    "文字造音色": "voice_design",
    "声音克隆": "clone",
}
_DTYPES = ("bfloat16", "float16", "float32")
_DEVICES = ("auto", "cuda", "cpu")
_ATTNS = ("sdpa", "flash_attention_2", "eager")
_AUDIOSR_MODELS = ("speech", "basic")
_NO_REF = "（不使用）"


def _audio_ref_choices():
    
    try:
        import folder_paths
        input_dir = folder_paths.get_input_directory()
        files = [f for f in os.listdir(input_dir)
                 if os.path.isfile(os.path.join(input_dir, f))]
        filt = getattr(folder_paths, "filter_files_content_types", None)
        if callable(filt):
            files = filt(files, ["audio"])
        else:
            exts = (".wav", ".mp3", ".flac", ".ogg", ".m4a", ".aac", ".opus")
            files = [f for f in files if f.lower().endswith(exts)]
    except Exception:
        files = []
    return [_NO_REF] + sorted(
        f for f in files
        if f != _NO_REF and os.path.splitext(f)[0] != _NO_REF
    )


def _load_audio_ref(name):
    
    import soundfile as sf
    import torch
    import folder_paths
    base = os.path.realpath(folder_paths.get_input_directory())
    path = os.path.realpath(os.path.join(base, str(name or "")))
    if path == base or not path.startswith(base + os.sep):
        raise ValueError("参考音频必须位于 ComfyUI input 目录内: %s" % name)
    if not os.path.isfile(path):
        raise FileNotFoundError("参考音频不存在: %s" % name)
    data, sr = sf.read(path, dtype="float32", always_2d=True)
    return {"waveform": torch.from_numpy(data.T).unsqueeze(0),
            "sample_rate": int(sr)}


REF_SEP = "|"


def _split_ref_names(value):
    
    raw = str(value or "")
    return [s.strip() for s in raw.split(REF_SEP) if s.strip()]


def _ref_audio_tuple(name):
    
    import numpy as np
    ref = _load_audio_ref(name)
    arr = ref["waveform"][0].detach().cpu().float().numpy()
    if arr.ndim > 1:
        arr = np.mean(arr, axis=0).astype(np.float32)
    return (arr, int(ref["sample_rate"]))


def _split_instruct(value, n):
    
    parts = [ln.strip() for ln in str(value or "").splitlines()]
    if len(parts) < n:
        parts += [""] * (n - len(parts))
    return parts[:n]


def _concat_wavs(wavs, sr, gap_sec=0.3):
    
    import numpy as np
    segs = []
    gap = np.zeros(int(sr * gap_sec), dtype=np.float32)
    for i, w in enumerate(wavs):
        if hasattr(w, "detach"):
            w = w.detach().cpu().float().numpy()
        arr = np.asarray(w, dtype=np.float32)
        if arr.ndim == 2:
            arr = arr.reshape(-1)
        if i:
            segs.append(gap)
        segs.append(arr)
    return np.concatenate(segs) if segs else np.zeros(0, dtype=np.float32)


def _resolve_genius_mode(mode):
    m = str(mode or "").strip()
    if m in GENIUS_MODE_KEY:
        return GENIUS_MODE_KEY[m]

    low = m.lower()
    if low in MODES:
        return low
    raise ValueError("mode 只能是 %s，收到: %s" % (" / ".join(GENIUS_MODES), mode))


def _genius_load_model(checkpoint, dtype, device, attn):
    
    key = (checkpoint, dtype, device, attn)
    if key in _MODEL_CACHE:
        return _MODEL_CACHE[key]
    try:
        from qwen_tts import Qwen3TTSModel
    except ImportError as e:
        raise ImportError(
            "音频节点需要官方 qwen-tts 包：pip install -U qwen-tts（建议 Python 3.12 独立环境）"
        ) from e
    model_id = checkpoint
    local_dir = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "models", "checkpoints", "qwen_tts", checkpoint.rsplit("/", 1)[-1],
    )
    if os.path.isfile(os.path.join(local_dir, "config.json")):
        model_id = local_dir
    try:
        loaded = Qwen3TTSModel.from_pretrained(
            model_id, device_map=device,
            dtype=_torch_dtype(dtype), attn_implementation=attn,
        )
    except Exception as e:

        if attn == "flash_attention_2":
            loaded = Qwen3TTSModel.from_pretrained(
                model_id, device_map=device, dtype=_torch_dtype(dtype),
                attn_implementation="sdpa",
            )
        else:
            raise
    _MODEL_CACHE[key] = QwenTTSModelWrap(loaded, checkpoint)
    return _MODEL_CACHE[key]


class AigcStudioAudioGenius:
    

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "mode": (GENIUS_MODES, {
                    "default": "预置音色",
                    "tooltip": "预置音色=官方9音色+语气；文字造音色=写描述造音色（1.7B）；声音克隆=上传一段参考音频",
                }),
                "text": ("STRING", {"multiline": True, "default": "",
                                    "tooltip": "要合成的文本；克隆档支持多句对话：每行一句，一个字也算一句，不设上限。第N句用第N段参考音频，不够则回退第一段"}),
                "checkpoint": (QWEN_TTS_CHECKPOINTS, {
                    "default": GENIUS_MODE_DEFAULT_CKPT["预置音色"],
                    "tooltip": "切模式会自动换到该模式的默认档；可手动改，但 mode 与 checkpoint 必须匹配（选错报错）",
                }),
                "language": (LANGUAGES, {"default": "Auto",
                                         "tooltip": "Auto=自动自适应；已知语种显式指定更稳"}),
                "speaker": (SPEAKERS, {"default": "Vivian",
                                       "tooltip": "预置音色专用：官方 9 个音色"}),
                "instruct": ("STRING", {"multiline": True, "default": "",
                                        "tooltip": "语气/音色描述：预置音色仅 1.7B 有效；文字造音色必填"}),



                "ref_audio_name": ("STRING", {
                    "default": "",
                    "audio_refs": _audio_ref_choices(),
                    "tooltip": "声音克隆专用：从 input 目录选参考音频，或用上传按钮多选（多段以 | 拼在值里，按行对应台词）；约 3 秒最佳，单句克隆时用第 1 段",
                }),
                "ref_text": ("STRING", {"multiline": True, "default": "",
                                        "tooltip": "声音克隆专用：参考音频逐字转录，填了相似度更高"}),
                "x_vector_only": ("BOOLEAN", {"default": False,
                                              "tooltip": "声音克隆专用：只取声纹 embedding，可省 ref_text，但克隆质量下降"}),
                "dtype": (_DTYPES, {"default": "bfloat16",
                                    "tooltip": "模型精度：bf16 最省显存、质量好；flash_attention_2 需 fp16/bf16"}),
                "device": (_DEVICES, {"default": "auto",
                                      "tooltip": "auto=自动选设备；可强制 cuda / cpu"}),
                "attn": (_ATTNS, {"default": "sdpa",
                                  "tooltip": "注意力实现：flash_attention_2 需另装 flash-attn，装不上自动回落 sdpa"}),
                "upscale": (AUDIOSR_TARGETS, {
                    "default": "关",
                    "tooltip": "关=原样透传原生 24kHz（默认，零 AudioSR 调用）；48K=用 AudioSR 超分到 48kHz",
                }),
                "audiosr_model": (_AUDIOSR_MODELS, {"default": "speech",
                                                    "tooltip": "AudioSR 档：speech=语音（默认）；basic=音乐/环境音"}),
                "audiosr_steps": ("INT", {"default": AUDIOSR_STEPS, "min": 10, "max": 200, "step": 1,
                                          "tooltip": "AudioSR 扩散步数，官方默认 50；越高越慢"}),
                "audiosr_guidance": ("FLOAT", {"default": AUDIOSR_GUIDANCE, "min": 1.0, "max": 20.0, "step": 0.1,
                                               "tooltip": "AudioSR 引导强度，官方默认 3.5"}),
                "audiosr_seed": ("INT", {"default": 42, "min": 0, "max": 999999, "step": 1,
                                         "tooltip": "AudioSR 随机种子，默认 42；固定可复现"}),
            },
        }

    RETURN_TYPES = ("AUDIO",)
    RETURN_NAMES = ("audio",)
    FUNCTION = "generate"
    CATEGORY = "AigcStudio"
    OUTPUT_NODE = True

    def generate(self, mode, text, checkpoint, language, speaker, instruct,
                 ref_audio_name, ref_text, x_vector_only, dtype, device, attn,
                 upscale, audiosr_model, audiosr_steps, audiosr_guidance, audiosr_seed):
        key_mode = _resolve_genius_mode(mode)
        ckpt = str(checkpoint)
        need = MODE_HINT[key_mode]
        if need not in ckpt:
            raise ValueError(
                "mode=%s 需要 checkpoint 含 %s，当前是 %s。请在 checkpoint 下拉换档。"
                % (key_mode, need, ckpt))
        lines = [ln.strip() for ln in str(text or "").splitlines() if ln.strip()]
        if not lines:
            raise ValueError("text 不能为空（每组一行台词）")
        n = len(lines)
        has_lang = language and language != "Auto"
        wrap = _genius_load_model(ckpt, dtype, device, attn)
        model = wrap.model

        if key_mode == "custom_voice":
            if "1.7B" not in ckpt and (instruct or "").strip():
                raise ValueError("0.6B-CustomVoice 官方未标指令控制：instruct 不生效。要语气控制换 1.7B-CustomVoice。")
            if n == 1:
                kw = {"text": lines[0], "speaker": speaker}
                if has_lang:
                    kw["language"] = language
                if (instruct or "").strip():
                    kw["instruct"] = instruct
                wavs, sr = model.generate_custom_voice(**kw)
            else:

                kw = {"text": lines, "speaker": speaker,
                      "instruct": _split_instruct(instruct, n)}
                if has_lang:
                    kw["language"] = language
                batch_wavs, sr = model.generate_custom_voice(**kw)
                wavs = [_concat_wavs(batch_wavs, sr)]

        elif key_mode == "voice_design":
            if n == 1:


                if not (instruct or "").strip():
                    raise ValueError("文字造音色（voice_design）必须填写至少一行的音色描述")
                kw = {"text": lines[0], "instruct": str(instruct or "")}
                if has_lang:
                    kw["language"] = language
                wavs, sr = model.generate_voice_design(**kw)
            else:
                descs = _split_instruct(instruct, n)
                if not any(d.strip() for d in descs):
                    raise ValueError("文字造音色（voice_design）必须填写至少一行的音色描述")
                kw = {"text": lines, "instruct": descs}
                if has_lang:
                    kw["language"] = language
                batch_wavs, sr = model.generate_voice_design(**kw)
                wavs = [_concat_wavs(batch_wavs, sr)]

        else:
            refs = _split_ref_names(ref_audio_name)
            if not refs or any(r == _NO_REF for r in refs):
                raise ValueError("声音克隆必须从参考音频下拉选一段或用上传按钮传多段")
            lines = [ln.strip() for ln in str(text or "").splitlines() if ln.strip()]
            if not lines:
                raise ValueError("声音克隆的文本不能为空（每行一句台词）")
            if len(lines) == 1:

                ref = _ref_audio_tuple(refs[0])
                use_xvec = bool(x_vector_only) or not (ref_text or "").strip()
                kw = {"text": lines[0], "ref_audio": ref, "x_vector_only_mode": use_xvec}
                if has_lang:
                    kw["language"] = language
                if not use_xvec:
                    kw["ref_text"] = ref_text
                wavs, sr = model.generate_voice_clone(**kw)
            else:



                pairs = [(refs[i] if i < len(refs) else refs[0], ln)
                         for i, ln in enumerate(lines)]
                kw = {
                    "text": [ln for _, ln in pairs],
                    "ref_audio": [_ref_audio_tuple(r) for r, _ in pairs],
                    "x_vector_only_mode": True,
                }
                if has_lang:
                    kw["language"] = language
                batch_wavs, sr = model.generate_voice_clone(**kw)
                wavs = [_concat_wavs(batch_wavs, sr)]

        audio = _wav_to_audio(wavs[0], sr)


        if str(upscale).strip() == "48K":
            audio = _genius_audio_sr(audio, audiosr_model, audiosr_steps,
                                     audiosr_guidance, audiosr_seed)

        saved = _save_audio(audio, OUTPUT_PREFIX)
        return {"ui": saved["ui"], "result": (audio,)}


def _genius_audio_sr(audio, model_name, steps, guidance, seed):
    
    try:
        build_model, super_resolution = _import_audiosr_offline()
    except ImportError as e:
        raise ImportError(
            "48KHz 需要 audiosr：pip install -U audiosr（MIT 可商用，权重 haoheliu/audiosr_speech 首次自动下载）"
        ) from e
    import numpy as np
    import soundfile as sf
    import tempfile

    wf = audio["waveform"][0].detach().cpu().float()
    sr = int(audio["sample_rate"])
    if wf.dim() == 1:
        wf = wf[None, :]
    if wf.shape[0] > 1:
        wf = wf.mean(dim=0, keepdim=True)
    src = wf[0].numpy()
    n_src = src.shape[0]

    device = "cuda" if _cuda_available() else "cpu"
    key = (model_name, device)
    if key not in _AUDIOSR_CACHE:
        local_ckpt = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
            "models", "checkpoints", "audiosr", "pytorch_model.bin",
        )
        if os.path.isfile(local_ckpt):
            import audiosr.pipeline as _audiosr_pipeline
            _orig = _audiosr_pipeline.download_checkpoint
            _audiosr_pipeline.download_checkpoint = lambda name, _p=local_ckpt: _p
            try:
                _AUDIOSR_CACHE[key] = build_model(device=device, model_name=model_name)
            finally:
                _audiosr_pipeline.download_checkpoint = _orig
        else:
            _AUDIOSR_CACHE[key] = build_model(device=device, model_name=model_name)

    tmp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    tmp.close()
    try:
        sf.write(tmp.name, src, sr)
        out = super_resolution(
            _AUDIOSR_CACHE[key], tmp.name,
            seed=int(seed), ddim_steps=int(steps), guidance_scale=float(guidance),
        )
    finally:
        os.unlink(tmp.name)

    if hasattr(out, "detach"):
        out = out.detach().cpu().float()
    arr = np.asarray(out)
    while arr.ndim > 2:
        arr = arr[0]
    if arr.ndim == 1:
        arr = arr[None, :]
    keep = max(1, int(round(n_src * 48000.0 / sr)))
    arr = arr[:, :keep]
    import torch
    return {"waveform": torch.from_numpy(arr).unsqueeze(0), "sample_rate": 48000}


NODE_CLASS_MAPPINGS = {
    "AigcStudioAudioGenius": AigcStudioAudioGenius,
}
NODE_DISPLAY_NAME_MAPPINGS = {
    "AigcStudioAudioGenius": "音频生成 · 一体节点（三模式/48K/全参数）",
}

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS"]
