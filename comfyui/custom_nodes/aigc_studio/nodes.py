


import os






QWEN_CANVAS = {
    "1:1 · 2048×2048": (2048, 2048),
    "4:3 · 2400×1792": (2400, 1792),
    "3:4 · 1792×2400": (1792, 2400),
    "3:2 · 2528×1696": (2528, 1696),
    "2:3 · 1696×2528": (1696, 2528),
    "16:9 · 2752×1536": (2752, 1536),
    "9:16 · 1536×2752": (1536, 2752),
}
OUTPUT_PREFIX = "aigc_"
_NO_IMAGE = "（不使用）"






QWEN_4K_CANVAS = {
    "1:1 · 2048×2048": (4096, 4096),
    "4:3 · 2400×1792": (4608, 3456),
    "3:4 · 1792×2400": (3456, 4608),
    "3:2 · 2528×1696": (4992, 3328),
    "2:3 · 1696×2528": (3328, 4992),
    "16:9 · 2752×1536": (5248, 2944),
    "9:16 · 1536×2752": (2944, 5248),
}



QWEN_8K_CANVAS = {k: (w * 4, h * 4) for k, (w, h) in QWEN_CANVAS.items()}




UPSCALE_TARGETS = {"关": 0, "4K": 1, "8K": 2}


def _has_mask(mask_name):
    
    s = str(mask_name or "").strip()
    return bool(s) and s != _NO_IMAGE



def _input_path(name, kind):
    
    import folder_paths
    base = os.path.realpath(folder_paths.get_input_directory())
    path = os.path.realpath(os.path.join(base, str(name or "")))
    if path == base or not path.startswith(base + os.sep):
        raise ValueError("%s 必须位于 ComfyUI input 目录内: %s" % (kind, name))
    if not os.path.isfile(path):
        raise FileNotFoundError("%s 不存在: %s" % (kind, name))
    return path


def _align16(v):
    
    return max(16, int(v) // 16 * 16)



def _encode_qwen21(clip, prompt, negative="", vae=None, images=None, resolution=1024):
    
    import math
    import comfy.utils
    import comfy.model_management
    import node_helpers
    import torch

    ref_latents = []
    images_vl = []
    images = [im for im in (images or []) if im is not None]
    for image in images:
        samples = image[:1].movedim(-1, 1)
        if resolution > 0:
            ratio = samples.shape[3] / float(samples.shape[2])
            width = round(math.sqrt(resolution * resolution * ratio) / 32) * 32
            height = round(math.sqrt(resolution * resolution / ratio) / 32) * 32
        else:
            width = round(samples.shape[3] / 32) * 32
            height = round(samples.shape[2] / 32) * 32
        width, height = max(32, width), max(32, height)
        if (width, height) == (samples.shape[3], samples.shape[2]):
            s = image[:1]
        else:
            s = comfy.utils.common_upscale(
                samples, width, height, "lanczos", "disabled").movedim(1, -1)
        rgb = s[:, :, :, :3]
        if s.shape[-1] > 3:
            rgb = rgb * s[:, :, :, 3:] + (1.0 - s[:, :, :, 3:])
        images_vl.append(rgb)
        if vae is not None:
            ref_latents.append(vae.encode(s))

    keep_vision = len(ref_latents) == 0
    pos_tokens = clip.tokenize(prompt, images=images_vl, keep_vision=keep_vision,
                               prevent_empty_text=True)
    neg_tokens = clip.tokenize(negative, images=images_vl, keep_vision=keep_vision,
                               prevent_empty_text=True)
    positive = clip.encode_from_tokens_scheduled(pos_tokens)
    negative_c = clip.encode_from_tokens_scheduled(neg_tokens)
    if ref_latents:
        positive = node_helpers.conditioning_set_values(
            positive, {"reference_latents": ref_latents}, append=True)
        negative_c = node_helpers.conditioning_set_values(
            negative_c, {"reference_latents": ref_latents}, append=True)
    return positive, negative_c


def _latent_for_qwen21(width, height, first_ref=None):
    
    import nodes as cn
    if first_ref is not None:
        h, w = int(first_ref.shape[1]), int(first_ref.shape[2])
        w = max(32, w // 32 * 32)
        h = max(32, h // 32 * 32)
    else:
        w, h = int(width), int(height)
    return cn.EmptyLatentImage().generate(w, h, 1)[0]


def _target_wh(canvas, tier):
    
    t = str(tier).strip()
    key = str(canvas).strip()
    if t == "4K":
        return QWEN_4K_CANVAS.get(key, QWEN_4K_CANVAS["1:1 · 2048×2048"])
    if t == "8K":
        return QWEN_8K_CANVAS.get(key, QWEN_8K_CANVAS["1:1 · 2048×2048"])
    return None


def _select_upscale(native_image, upscaled_image, canvas, target):
    

    if str(target).strip() == "8K":
        return (upscaled_image,)
    wh = _target_wh(canvas, target)
    if wh is None:
        return (native_image,)
    import torch
    import torch.nn.functional as F
    tw, th = wh
    x = upscaled_image.permute(0, 3, 1, 2)
    y = F.interpolate(x, size=(th, tw), mode="bicubic", align_corners=False)
    return (y.permute(0, 2, 3, 1),)


def _save_images(images, filename_prefix=OUTPUT_PREFIX):
    

    import folder_paths
    import numpy as np
    from PIL import Image

    prefix = str(filename_prefix or "").strip() or OUTPUT_PREFIX
    if not prefix.startswith(OUTPUT_PREFIX):
        prefix = OUTPUT_PREFIX + prefix

    output_dir = folder_paths.get_output_directory()
    full_folder, filename, counter, subfolder, _ = folder_paths.get_save_image_path(
        prefix, output_dir, images[0].shape[1], images[0].shape[0])

    results = []
    for i, img in enumerate(images):
        arr = img.detach().cpu().numpy() if hasattr(img, "detach") else np.asarray(img)
        arr = np.clip(arr * 255.0, 0, 255).astype(np.uint8)
        fname = "%s_%05d_.png" % (filename, counter + i)
        Image.fromarray(arr).save(os.path.join(full_folder, fname), compress_level=4)
        results.append({"filename": fname, "subfolder": subfolder, "type": "output"})
    return {"ui": {"images": results}}











ALLINONE_MODELS = {
    "Qwen-Image-2.1": {
        "unet": "qwen_image_2.1_int8_convrot.safetensors",
        "steps": 40, "cfg": 1.0, "sampler": "euler", "scheduler": "simple",
    },
    "Qwen-Image-2.1-Turbo": {
        "unet": "qwen_image_2.1_turbo_int8_convrot.safetensors",




        "steps": 8, "cfg": 1.0, "sampler": "euler", "scheduler": "simple",
    },
}
ALLINONE_CLIP = "qwen3vl_8b_int8_convrot.safetensors"
ALLINONE_CLIP_TYPE = "qwen_image"
ALLINONE_VAE = "qwen_image_2.1_vae_bf16.safetensors"
ALLINONE_UPSCALE_MODEL = "RealESRGAN_x4plus.pth"
ALLINONE_CACHE_DEVICE = "auto"
ALLINONE_CACHE_DTYPE = "default"



PE_T2I = "qwen3.5_9b_qwen_image_2.1_pe_t2i_w4a8.safetensors"
PE_I2I = "qwen3.5_9b_qwen_image_2.1_pe_i2i_w4a8.safetensors"
PE_MAX_LENGTH = 4096



SAMPLERS = (
    "euler", "euler_cfg_pp", "euler_ancestral", "euler_ancestral_cfg_pp",
    "heun", "heunpp2", "exp_heun_2_x0", "exp_heun_2_x0_sde",
    "dpm_2", "dpm_2_ancestral", "lms", "dpm_fast", "dpm_adaptive",
    "dpmpp_2s_ancestral", "dpmpp_2s_ancestral_cfg_pp", "dpmpp_sde", "dpmpp_sde_gpu",
    "dpmpp_2m", "dpmpp_2m_cfg_pp", "dpmpp_2m_sde", "dpmpp_2m_sde_gpu",
    "dpmpp_2m_sde_heun", "dpmpp_2m_sde_heun_gpu", "dpmpp_3m_sde", "dpmpp_3m_sde_gpu",
    "ddpm", "lcm", "ipndm", "ipndm_v", "deis", "cfgpp_ud10_ab",
    "res_multistep", "res_multistep_cfg_pp", "res_multistep_ancestral",
    "res_multistep_ancestral_cfg_pp", "gradient_estimation", "gradient_estimation_cfg_pp",
    "er_sde", "seeds_2", "seeds_3", "sa_solver", "sa_solver_pece",
    "ddim", "uni_pc", "uni_pc_bh2",
)
SCHEDULERS = (
    "simple", "sgm_uniform", "karras", "exponential", "ddim_uniform",
    "beta", "normal", "linear_quadratic", "kl_optimal",
)


def _input_image_choices():
    
    try:
        import os
        import folder_paths
        input_dir = folder_paths.get_input_directory()
        files = [f for f in os.listdir(input_dir)
                 if os.path.isfile(os.path.join(input_dir, f))]
        filt = getattr(folder_paths, "filter_files_content_types", None)
        if callable(filt):
            files = filt(files, ["image"])
        else:
            exts = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff")
            files = [f for f in files if f.lower().endswith(exts)]
    except Exception:
        files = []

    return [_NO_IMAGE] + sorted(
        f for f in files
        if f != _NO_IMAGE and os.path.splitext(f)[0] != _NO_IMAGE
    )


def _load_input_image(name):
    
    import torch
    import numpy as np
    from PIL import Image
    path = _input_path(name, "参考图")
    img = Image.open(path).convert("RGB")
    arr = np.asarray(img).astype(np.float32) / 255.0
    return torch.from_numpy(arr)[None, ]


class AigcStudioGenius:
    

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "mode": (["文生图", "图生图"], {
                    "default": "文生图",
                    "tooltip": "Qwen-Image 2.1：文生图直出；图生图吞参考图做编辑",
                }),
                "model": (list(ALLINONE_MODELS), {
                    "default": "Qwen-Image-2.1",
                    "tooltip": "Qwen-Image-2.1=官方 40 步；Qwen-Image-2.1-Turbo=官方 8 步蒸馏 checkpoint。两模型采样器/调度器统一为官方 euler/simple，切换只联动步数；共用文本编码器与 VAE",
                }),
                "prompt": ("STRING", {
                    "multiline": True, "dynamicPrompts": True,
                    "tooltip": "正向提示词。图生图下写编辑指令（如：把头发改成红蓝渐变，其他不变）",
                }),
                "canvas": (list(QWEN_CANVAS), {
                    "default": "1:1 · 2048×2048",
                    "tooltip": "Qwen-Image 2.1 官方 7 档原生画幅（原生即 2K）。要 4K 用下方超分档",
                }),
                "seed": ("INT", {
                    "default": 0, "min": 0, "max": 0xffffffffffffffff,
                    "control_after_generate": True, "tooltip": "随机种子",
                }),
                "steps": ("INT", {
                    "default": 40, "min": 1, "max": 100,
                    "tooltip": "采样步数。Qwen-Image 2.1 官方 40 步",
                }),
                "cfg": ("FLOAT", {
                    "default": 1.0, "min": 0.0, "max": 30.0, "step": 0.1,
                    "tooltip": "官方推荐 cfg=1",
                }),
                "sampler": (list(SAMPLERS), {
                    "default": "euler", "tooltip": "采样器，默认 euler",
                }),
                "scheduler": (list(SCHEDULERS), {
                    "default": "simple", "tooltip": "调度器，默认 simple",
                }),
            },
            "optional": {
                "image1_name": (_input_image_choices(), {
                    "image_upload": True, "default": _NO_IMAGE,
                    "tooltip": "图生图主图：点下拉选图或上传；文生图下忽略",
                }),
                "image2_name": (_input_image_choices(), {
                    "image_upload": True, "default": _NO_IMAGE,
                    "tooltip": "参考图 2（可选，2.1 最多 16 张）",
                }),
                "image3_name": (_input_image_choices(), {
                    "image_upload": True, "default": _NO_IMAGE,
                    "tooltip": "参考图 3（可选，2.1 最多 16 张）",
                }),
                "image4_name": (_input_image_choices(), {
                    "image_upload": True, "default": _NO_IMAGE,
                    "tooltip": "参考图 4（可选）",
                }),
                "image5_name": (_input_image_choices(), {
                    "image_upload": True, "default": _NO_IMAGE,
                    "tooltip": "参考图 5（可选）",
                }),
                "image6_name": (_input_image_choices(), {
                    "image_upload": True, "default": _NO_IMAGE,
                    "tooltip": "参考图 6（可选）",
                }),
                "image7_name": (_input_image_choices(), {
                    "image_upload": True, "default": _NO_IMAGE,
                    "tooltip": "参考图 7（可选）",
                }),
                "image8_name": (_input_image_choices(), {
                    "image_upload": True, "default": _NO_IMAGE,
                    "tooltip": "参考图 8（可选）",
                }),
                "image9_name": (_input_image_choices(), {
                    "image_upload": True, "default": _NO_IMAGE,
                    "tooltip": "参考图 9（可选）",
                }),
                "image10_name": (_input_image_choices(), {
                    "image_upload": True, "default": _NO_IMAGE,
                    "tooltip": "参考图 10（可选）",
                }),
                "image11_name": (_input_image_choices(), {
                    "image_upload": True, "default": _NO_IMAGE,
                    "tooltip": "参考图 11（可选）",
                }),
                "image12_name": (_input_image_choices(), {
                    "image_upload": True, "default": _NO_IMAGE,
                    "tooltip": "参考图 12（可选）",
                }),
                "image13_name": (_input_image_choices(), {
                    "image_upload": True, "default": _NO_IMAGE,
                    "tooltip": "参考图 13（可选）",
                }),
                "image14_name": (_input_image_choices(), {
                    "image_upload": True, "default": _NO_IMAGE,
                    "tooltip": "参考图 14（可选）",
                }),
                "image15_name": (_input_image_choices(), {
                    "image_upload": True, "default": _NO_IMAGE,
                    "tooltip": "参考图 15（可选）",
                }),
                "image16_name": (_input_image_choices(), {
                    "image_upload": True, "default": _NO_IMAGE,
                    "tooltip": "参考图 16（可选）",
                }),
                "mask_name": (_input_image_choices(), {
                    "image_upload": True, "default": _NO_IMAGE,
                    "tooltip": "局部编辑蒙版：白底=不动、纯黑=要改；非空时强制走 inpaint，原图取 image1_name",
                }),
                "pe": (["关", "开"], {
                    "default": "关",
                    "tooltip": "提示词增强（Qwen3.5-9B，官方默认关）：开=先用 PE 把提示词改写得更完整再出图，多一轮推理、更慢但通常更好",
                }),
                "denoise": ("FLOAT", {
                    "default": 1.0, "min": 0.0, "max": 1.0, "step": 0.01,
                    "tooltip": "图生图降噪强度，默认 1.0（真机实测 0.6 不听指令，低 denoise 会压住编辑）；文生图下忽略",
                }),
                "upscale": (list(UPSCALE_TARGETS), {
                    "default": "关",
                    "tooltip": "关=原生 2K 直出；4K=RealESRGAN x4 后按官方 4K 表逐画幅缩放（1:1=4096²、16:9=5248×2944，约16MP）；8K=x4 结果原样不缩（1:1=8192²、16:9=11008×6144，约67MP，需更高显存）",
                }),
            },
        }

    RETURN_TYPES = ("IMAGE",)
    RETURN_NAMES = ("image",)
    FUNCTION = "generate"
    CATEGORY = "AigcStudio"
    OUTPUT_NODE = True

    def generate(self, mode, model, prompt, canvas, seed, steps=40, cfg=1.0,
                 sampler="euler", scheduler="simple",
                 image1_name=_NO_IMAGE,
                 image2_name=_NO_IMAGE,
                 image3_name=_NO_IMAGE,
                 image4_name=_NO_IMAGE,
                 image5_name=_NO_IMAGE,
                 image6_name=_NO_IMAGE,
                 image7_name=_NO_IMAGE,
                 image8_name=_NO_IMAGE,
                 image9_name=_NO_IMAGE,
                 image10_name=_NO_IMAGE,
                 image11_name=_NO_IMAGE,
                 image12_name=_NO_IMAGE,
                 image13_name=_NO_IMAGE,
                 image14_name=_NO_IMAGE,
                 image15_name=_NO_IMAGE,
                 image16_name=_NO_IMAGE,
                 mask_name=_NO_IMAGE, denoise=1.0, upscale="关", pe="关"):
        import nodes as cn
        from comfy_extras.nodes_upscale_model import UpscaleModelLoader, ImageUpscaleWithModel
        from comfy_extras.nodes_qwen import QwenImage21Cache

        inpaint = _has_mask(mask_name)
        is_i2i = (str(mode).strip() == "图生图") or inpaint
        preset = ALLINONE_MODELS.get(str(model).strip(), ALLINONE_MODELS["Qwen-Image-2.1"])
        w, h = QWEN_CANVAS.get(canvas, QWEN_CANVAS["1:1 · 2048×2048"])
        steps = max(1, int(steps))
        cfg = float(cfg)
        sampler = str(sampler)
        scheduler = str(scheduler)



        model, = cn.UNETLoader().load_unet(preset["unet"], "default")
        _cache_out = QwenImage21Cache().execute(
            model, ALLINONE_CACHE_DEVICE, ALLINONE_CACHE_DTYPE)
        model = _cache_out[0]
        clip, = cn.CLIPLoader().load_clip(
            ALLINONE_CLIP, ALLINONE_CLIP_TYPE, "default")
        vae, = cn.VAELoader().load_vae(ALLINONE_VAE)



        if str(pe).startswith("开"):



            from comfy_extras.nodes_textgen import TextGenerate
            pe_name = PE_I2I if is_i2i else PE_T2I


            pe_clip, = cn.CLIPLoader().load_clip(pe_name, ALLINONE_CLIP_TYPE, "default")
            sampling = {"sampling_mode": "on", "temperature": 1.0, "top_k": 20,
                        "top_p": 0.95, "min_p": 0.0, "presence_penalty": 1.5,
                        "repetition_penalty": 1.0, "seed": int(seed)}
            out = TextGenerate.execute(
                pe_clip, prompt, PE_MAX_LENGTH, sampling,
                thinking=True, use_default_template=True)
            rewritten = out[0] if out else ""
            prompt = str(rewritten or prompt).strip() or prompt




        refs = []
        if is_i2i:

            slots = (image1_name, image2_name, image3_name, image4_name, image5_name, image6_name, image7_name, image8_name, image9_name, image10_name, image11_name, image12_name, image13_name, image14_name, image15_name, image16_name)
            for nm in slots:
                if nm and nm != _NO_IMAGE:
                    refs.append(_load_input_image(nm))
            if not refs:
                raise ValueError("图生图/局部编辑必须选一张主图（image1_name 下拉），文生图请在模式里切换")



        positive, negative_cond = _encode_qwen21(
            clip, prompt, "", vae, refs, resolution=1024)


        latent = _latent_for_qwen21(w, h, first_ref=(refs[0] if refs else None))


        if inpaint:
            import torch
            import torch.nn.functional as F
            from PIL import Image
            import numpy as np
            path = _input_path(mask_name, "蒙版")
            mimg = Image.open(path).convert("L")
            marr = np.asarray(mimg).astype(np.float32) / 255.0
            mask = 1.0 - torch.from_numpy(marr)[None, ].to(
                latent["samples"].device)
            lh, lw = latent["samples"].shape[2], latent["samples"].shape[3]
            mask = F.interpolate(mask[None, ], size=(lh, lw), mode="nearest")[0]
            latent["noise_mask"] = mask




        out_latent, = cn.KSampler().sample(
            model, int(seed), steps, cfg, sampler, scheduler,
            positive, negative_cond, latent, 1.0)
        image, = cn.VAEDecode().decode(vae, out_latent)


        if str(upscale).strip() != "关":
            up_model, = UpscaleModelLoader().load_model(ALLINONE_UPSCALE_MODEL)
            up_img, = ImageUpscaleWithModel().upscale(up_model, image)
            image, = _select_upscale(image, up_img, canvas, upscale)


        saved = _save_images(image, OUTPUT_PREFIX)
        return {"ui": saved["ui"], "result": (image,)}


NODE_CLASS_MAPPINGS = {
    "AigcStudioGenius": AigcStudioGenius,
}
NODE_DISPLAY_NAME_MAPPINGS = {
    "AigcStudioGenius": "图片生成 · 一体节点（模式/上传/超分全在这）",
}

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS"]
