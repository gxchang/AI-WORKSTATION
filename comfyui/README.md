# ComfyUI 自研插件与工作流

本目录是 **AI WORKSTATION 自研 ComfyUI 资产的唯一存放处**，与工作台代码（`server/` / `core/` / `src/`）物理隔离：节点代码不 import 工作台任何模块，工作台代码也不 import 这里。无论本地开发还是后续扩展，插件、自定义节点、导出的工作流**全部放这里**，不要散到项目其它目录。

```
comfyui/
├── README.md                       本说明
├── custom_nodes/
│   └── aigc_studio/                ← 整个目录复制到 ComfyUI 的 custom_nodes/ 下
│       ├── __init__.py             插件入口（图片+音频节点注册映射 + WEB_DIRECTORY）
│       ├── nodes.py                图片生成自研节点（AigcStudioGenius 一体节点，Qwen-Image 2.1）
│       ├── audio_nodes.py          音频生成五个自研节点（一体节点 + 4 个可组合节点，Qwen3-TTS + 可选 48KHz）
│       └── web/
│           ├── genius.js           前端：图片一体节点控件随 mode 显隐（只改渲染、不动 widget 数组）
│           └── audio_genius.js     前端：音频一体节点控件随 mode/48K 显隐（同构）
└── workflows/
    ├── Qwen图片生成节点工作流.json   ★ 图片一体节点工作流（画布只有一个节点，一个面板操作）
    ├── qwen3-TTS音频生成工作流.json  ★ 音频一体节点工作流（三模式 + 48K 全在一个面板）
    └── minimax_h3_导演台全能工作流 (Pika六步加速版) .json  H3 导演台工作流（第三方插件 AIMixer/ComfyUI_MiniMaxH3_Director，用户自备）
```

## 用哪个工作流

- **用 `Qwen图片生成节点工作流.json`**：画布上**只有一个 `AigcStudioGenius` 节点**，模式、提示词、画幅、最多 16 张参考图上传、seed、denoise、超分、提示词增强（PE）全在这一个面板上。模型在节点里选 `Qwen-Image-2.1` 或 `Qwen-Image-2.1-Turbo`（图生图吞参考图做编辑），不用手动换加载器、不用拖线。

## 安装

把 `custom_nodes/aigc_studio/` 整个目录复制到 ComfyUI 实例的 `custom_nodes/` 下，重启 ComfyUI。本地与云端（仙宫云）都是这个动作——云端本身已支持装第三方插件，无需改镜像。

- 无额外 Python 依赖：`torch` / `PIL` / `folder_paths` 由 ComfyUI 运行时提供。
- 不依赖工作台代码，拷出去即可独立运行。

## 自研节点

### ★ 一体节点 `AigcStudioGenius`（首选，`Qwen图片生成节点工作流.json`）

画布上唯一节点，一个面板覆盖全部操作，内部直接调用 ComfyUI 的加载/编码/采样函数完成全流程（缓存与显存仍由 ComfyUI 统一管理，不重造执行单元）。

**2026-12-06 换 Qwen-Image 2.1**：模型下拉可选官方 `Qwen-Image-2.1`（40 步）或 `Qwen-Image-2.1-Turbo`（8 步蒸馏 checkpoint）；两者采样器/调度器统一为官方 `euler` / `simple`（Comfy-Org 官方两份工作流模板的 KSampler 值），切换只联动步数。共用文本编码器与 VAE，原生 2K、官方 7 档画幅、cfg=1 / denoise=1，走模型内建 flow matching（不用 AuraFlow shift）。conditioning 走 `TextEncodeQwenImage21` 语义。详见 ADR-0096（旧采样配方口径已于 2026-12-07 修正，见 CHANGELOG）。

| 控件 | 作用 |
|---|---|
| `mode` | `文生图` / `图生图`。文生图直出、图生图吞参考图做编辑 |
| `prompt` | 正向提示词。文生图写画面描述、图生图写编辑指令。**没有负向提示词控件**：Qwen 官方 2.1 路径只用正向 prompt、cfg=1，负向 conditioning 在采样公式里被抵消，留控件只会误导（内部仍编码空负向供 KSampler 接口用） |
| `canvas` | Qwen-Image 2.1 官方 7 档原生画幅（原生即 2K，逐字取官方模型卡）；要 4K 用下面的超分档 |
| `image1_name` ~ `image16_name` | 图生图上传：内置下拉，点选图片或上传（2.1 最多 **16 张**，对应 `TextEncodeQwenImage21` 的 autogrow 上限）。`image1` 为主图，其余为参考图。切到图生图才显示这些槽位（前端脚本按 mode 显隐），文生图自动隐藏且强制不用 |
| `mask_name` | **局部编辑专用蒙版**：选一张黑白蒙版即强制走 inpaint，原图取 `image1_name`。**蒙版不占参考图槽位**。项目语义「白底=不动、纯黑=要改」，节点内反转成 ComfyUI 的 `noise_mask`（白=生效）；留空或 `（不使用）` 即为普通文生图/图生图 |
| `pe` | 提示词增强（Qwen3.5-9B，官方默认 **关**）：开=先用 PE 把提示词改写得更完整再出图，多一轮推理、更慢但通常更好。工作台/画布在「图片 + 千问图片 2.1 / Turbo」时发送行露出同名二态开关（亮=开、灰=关），开关状态随请求写入本字段、并在会话气泡与资产库「生成信息」显示 |
| `seed` / `denoise` | 随机种子 / 图生图降噪（默认 1.0，2.1 edit 官方值；文生图忽略） |
| `model` | `Qwen-Image-2.1`（官方 40 步）/ `Qwen-Image-2.1-Turbo`（官方 8 步蒸馏 checkpoint，非 LoRA 加速）。切换时自动联动采样参数，共用文本编码器与 VAE |
| `steps` / `cfg` | **暴露可调**：随模型联动（40 或 8 步）、CFG 恒 **1.0**（2.1 走内建 flow matching）；手动改立即生效不被覆盖 |
| `upscale` | 默认`关`（原生 2K 直出）；选 `4K` 才走 RealESRGAN x4 超分，再按官方 4K 尺寸表逐画幅缩放（约 16MP，如 1:1=4096²、16:9=5248×2944）。**没有 2K 档**——原生已是 2K |

| `sampler` / `scheduler` | 两模型统一官方 `euler`/`simple`（官方 ComfyUI t2i 与 image_edit 模板一致），切换模型不改这两项。2.1 不用 AuraFlow，**没有 shift 控件** |

**采样参数全部在面板上，改了立即生效**：后端一律以面板值为准。模型切换只联动官方配对值，之后手动改不被覆盖。图片线无 LoRA 加速档（2026-12-06 用户定）。

**图生图参考图对应关系（固定）**：`image1` 是**主图**（要编辑的那张），同时进 conditioning 与 latent 两条路——latent 决定保留谁的身份/构图/背景，conditioning 告诉模型照着它改什么；`image2`~`image16` 是**参考图**，只进 conditioning（借风格/物件），不进 latent。图生图必须选主图。前端 `web/genius.js` 只切换这些控件的**渲染显隐**，不增删 widget 数组、不改 `widgets_values` 顺序。

**局部编辑（`mask_name`）**：工作台「局部编辑」传原图 + 黑白蒙版两张图——原图进 `image1_name`，蒙版走独立的 `mask_name`，**不占参考图槽位**。节点检测到 `mask_name` 非空就强制 inpaint，把蒙版反转后写进 `latent.noise_mask`；只传蒙版不传原图直接报错。详见 ADR-0077。

**刻意不自研**的部分：`UNETLoader` / `CLIPLoader` / `VAELoader`（模型加载）、`QwenImage21Cache`、`KSampler`、`VAEDecode`，以及图片超分的 `UpscaleModelLoader` / `ImageUpscaleWithModel`（x4 放大）用 ComfyUI 原生节点——它们是执行单元，重写没有收益。conditioning 逻辑（`TextEncodeQwenImage21` 的 vision/latent 语义）在一体节点内部复刻。这些原生节点由一体节点内部直接调用，画布上只留一个 `AigcStudioGenius`。

## 画幅与分辨率（按模型，不按项目）

Qwen-Image 2.1 官方 `Supported Aspect Ratios`（`Qwen/Qwen-Image-2.1` README，**原生即 2K**，逐字照抄）：

| 画幅 | 官方原生分辨率（=「关」直出） |
|---|---|
| 1:1 | 2048×2048 |
| 4:3 | 2400×1792 |
| 3:4 | 1792×2400 |
| 3:2 | 2528×1696 |
| 2:3 | 1696×2528 |
| 16:9 | 2752×1536 |
| 9:16 | 1536×2752 |

**2.1 原生已达 2K，所以没有「2K 超分档」**——把 2048 超分再缩回 2048 纯属浪费且可能劣化。只有 `4K` 才走**图片超分**：

- 链路（一体节点内部）：选 `4K` 时调 `UpscaleModelLoader` → `ImageUpscaleWithModel`（x4 放大）→ 按官方 4K 尺寸表 Bicubic 缩到逐画幅目标尺寸（约 16MP，非长边 4096）；选 `关`（默认）原生 2K 直出、完全不碰超分。画布上不用摆这些节点。
- **只需下 1 个超分模型**：`RealESRGAN_x4plus.pth`，放 `ComfyUI/models/upscale_models/`。BSD-3-Clause（Copyright 2021 Xintao Wang，可商用）。下载直链：
  `https://github.com/xinntao/Real-ESRGAN/releases/download/v0.1.0/RealESRGAN_x4plus.pth`
- 用法：一体节点的「超分」下拉选 `4K` 即可，原生 2K → x4 → 按官方 4K 尺寸表逐画幅缩放。默认 `关`=原生直出。
- **超分算法与生图模型解耦**：RealESRGAN 是通用照片超分，换 2512→2.1 不影响这条链，它照样能放大 2.1 出的图。官方 2.1 模型卡/模板都没有任何超分节点，4K/8K 是本插件自己加的后处理，**不是 Qwen 官方原生能力**。
- **一处选画幅，超分按它联动**：画幅只在节点选一次，超分档只决定要不要放大，目标画幅跟着画幅走。各画幅实际输出尺寸（4K 逐字取官方 4K 表；8K=x4 原始输出不缩，约 67MP）：

  | 画幅 | 原生（关，2K） | 4K（官方表） | 8K（x4 不缩） |
  |---|---|---|---|
  | 1:1 | 2048×2048 | 4096×4096 | 8192×8192 |
  | 4:3 | 2400×1792 | 4608×3456 | 9600×7168 |
  | 3:4 | 1792×2400 | 3456×4608 | 7168×9600 |
  | 3:2 | 2528×1696 | 4992×3328 | 10112×6784 |
  | 2:3 | 1696×2528 | 3328×4992 | 6784×10112 |
  | 16:9 | 2752×1536 | 5248×2944 | 11008×6144 |
  | 9:16 | 1536×2752 | 2944×5248 | 6144×11008 |

- **8K 是超分放大、不是原生的**：x4 是图片域后处理，不重跑 2K 采样；细节来自 RealESRGAN 推断而非模型生成。显存 tiled 推理可跑 24G，但慢、PNG 几十 MB；跑不动需更高显存设备。

- **不要用视频超分模型**（如 RelayVSR，那是 H3 视频链路的节点）做图片超分——两者模型格式和链路完全不同，不能混用。

## PE 模型

| 用途 | 文件 | 放置目录 | 下载源 |
|---|---|---|---|
| 提示词增强 T2I（`pe=开` 且文生图） | `qwen3.5_9b_*_pe_t2i.int8_convrot.safetensors` | `models/text_encoders/` | `Comfy-Org/Qwen-Image-2.1` |
| 提示词增强 I2I（`pe=开` 且图生图） | `qwen3.5_9b_*_pe_i2i.int8_convrot.safetensors` | `models/text_encoders/` | `Comfy-Org/Qwen-Image-2.1` |

图片线不叠 LoRA（加速档已取消），默认 `Qwen-Image-2.1` 官方 40 步 / cfg=1；Turbo 档为官方独立 checkpoint（8 步）。PE 官方默认关，开时才加载对应模型并多跑一轮改写。

## 模型（Qwen-Image 2.1，2026-12-06 换装）

工作流里写的是**真实存在**的模型文件名（非占位），运行前先按下表装好。两档模型共用文本编码器与 VAE，只换 diffusion model：

| 用途 | 文件 | 放置目录 | 下载源 |
|---|---|---|---|
| `Qwen-Image-2.1` 主模型（文生图+图生图） | `qwen_image_2.1_int8_convrot.safetensors` | `models/diffusion_models/` | `Comfy-Org/Qwen-Image-2.1` |
| `Qwen-Image-2.1-Turbo` 主模型（按需，8 步） | `qwen_image_2.1_turbo_int8_convrot.safetensors` | `models/diffusion_models/` | `Comfy-Org/Qwen-Image-2.1` |
| 文本编码器 | `qwen3vl_8b_int8_convrot.safetensors` | `models/text_encoders/` | `Comfy-Org/Qwen-Image-2.1` |
| VAE | `qwen_image_2.1_vae_bf16.safetensors` | `models/vae/` | `Comfy-Org/Qwen-Image-2.1` |

**许可口径**：2.1 权重来自 `Qwen/Qwen-Image-2.1`（Qwen Research 许可），Comfy-Org 的量化打包在 HF/魔搭公开分发。本项目按用户 2026-12-06 的决定采用 2.1；具体商用授权请自行向 Qwen 确认，本文不再替用户下"可/不可商用"的结论。远端实测：ComfyUI 0.46.2 原生节点齐备、RTX 4090D 24G `Qwen-Image-2.1` 40 步 / PE / 4K 超分端到端出图通过；Turbo 档需另行下载 7.26GB 权重后验证。

**下载源**：优先魔搭（`www.modelscope.cn/models/<下载源>/resolve/master/...`，实测约 65MB/s），HF 直链仅作备用（实测约 0.5MB/s）。

# 音频生成（Qwen3-TTS 开源权重）

## 用哪个工作流（和图片线同一原则）

- **用 `qwen3-TTS音频生成工作流.json`**：画布上**只有一个 `AigcStudioAudioGenius` 节点**，模式、文本、音色、模型档、精度、参考音频、48K 超分全在一个面板上，切模式自动换模型档，不用摆 loader / voice / gate 三节点、不用拖线。

### 一体节点 `AigcStudioAudioGenius`（17 个控件，全部可调）

| 控件 | 口径 |
|---|---|
| `mode` | 预置音色 / 文字造音色 / 声音克隆；切档自动换 `checkpoint` 默认档，**之后手改一律保留不被覆盖** |
| `checkpoint` | 官方 5 档；与 mode 强校验（CustomVoice / VoiceDesign / Base 不通用，选错报错） |
| `text` / `instruct` / `ref_audio_name` | **三模式统一对话组**的可视化承载框（前端隐藏原框、由对话组接管）：面板上一组一组，每组 = 台词 + 修饰项，默认 1 组、点「＋ 添加一组对话」逐组加（**无上限**）、每组可删。修饰项随模式变——预置音色=语气描述（`instruct` 仅 1.7B 有效）、文字造音色=音色描述（必填）、声音克隆=参考音频（`|` 拼在 `ref_audio_name` 值里，下拉选或该组「⬆ 上传」直接传）。多组走官方批量接口拼一条（句间静音 0.3s），单组走原单条逻辑；文字造音色单组额外遵循官方「音色复用」：台词是一整段带角色前缀时，音色描述整段多行原样传入、不按行截断，角色名不朗读。`language` Auto 自适应或显式指定 10 种语言 |
| `speaker` | 仅预置音色档露，官方 9 音色；多组时是全局音色，官方 batch 自动广播 |
| `ref_text` / `x_vector_only` | 仅克隆档露。`ref_text` 逐字转录只在**单组克隆**提高相似度，多组服务不了多角色、自动只用声纹；`x_vector_only` 勾上省转录但质量降，没填转录自动走此模式，多组时固定声纹、此开关不生效 |
| `dtype` / `device` / `attn` | **全部暴露**：bf16/auto/sdpa 默认；flash_attention_2 需另装 flash-attn，装不上自动回落 sdpa 不报错 |
| `upscale` | 48K 开关，默认关=原生 24kHz 直出、零 AudioSR 调用；开=才超分 |
| `audiosr_model` / `steps` / `guidance` / `seed` | 仅 48K 档露：speech/basic、50 步、3.5、42，全可调 |

三模式显隐由 `web/audio_genius.js` 负责（只改渲染、不动 widget 数组与 `widgets_values` 顺序），分类徽标"音频生成"。前端脚本与图片 `genius.js` 同构。

## 安装（音频节点需额外依赖）

图片节点无额外依赖；音频节点走阿里官方 `qwen-tts` 包（Qwen3-TTS 不是 ComfyUI 原生模型，没有官方 loader/sampler，加载与生成这层必须自研）：

```bash
pip install -U qwen-tts          # 建议 Python 3.12 独立环境（官方要求）

# 仅在节点 7 切到 48KHz 时需要（audiosr 0.0.7 依赖声明不全，以下经实测验证）
pip install --no-deps audiosr    # MIT 可商用；numpy<=1.23.5 与 Python3.12 冲突，必须 no-deps
apt-get install -y espeak espeak-ng                       # phonemizer 后端
pip install --no-deps phonemizer dlinfo torchlibrosa ftfy wcwidth timm einops torchcodec
```

`audiosr` 的 `pytorch_model.bin`（speech 档）约 6.18GB：放 `models/checkpoints/audiosr/pytorch_model.bin` 即走本地加载（节点优先读该路径），否则首次从 HuggingFace 下载。48K 默认关时，以上依赖一律不 import、不下载。

插件整目录复制、重启 ComfyUI 后，音频节点和图片节点一起出现。显存参考：0.6B 约 2.5GB、1.7B 约 4.3GB。精度/设备/attention 已作为控件暴露（bf16/auto/sdpa 默认，免装 flash-attn）。

## 自研节点（`audio_nodes.py`）

只有一体节点 `AigcStudioAudioGenius` 注册到画布：一个面板覆盖三模式 + 对话组 + 48K，17 个控件全可调；内部复用官方 qwen-tts 与 AudioSR，切模式自动换 checkpoint 默认档但不覆盖手改；`qwen3-TTS音频生成工作流.json` 只用这一个节点。旧的分散节点（ModelLoader / Voice / SRGate / Output）已移除——其核心逻辑保留为模块级私有函数供一体节点内部调用，节点面板与工作流只留一体节点。**刻意不自研**：`LoadAudio` / `PreviewAudio` / `SaveAudio` 用 ComfyUI 原生节点（执行单元，重写无收益）。

## 12Hz 是 token 帧率，不是采样率（最容易错的点）

- 模型名里的 **12Hz = 每秒 12.5 个声学帧、16 码本**（tokenizer 帧率）；实际输出是 **24kHz 单声道**。不是 12kHz。
- 24kHz 对 TTS 够用：语音能量集中在 8kHz 内，24kHz（奈奎斯特 12kHz）完整覆盖人声齿音与泛音。闭源默认也不是都 48k——ElevenLabs 默认 `mp3_44100_128`、`pcm_24000` 可选，OpenAI pcm 是 24k；很多标称 48k 只是插值上采样，12kHz 以上无新信息。
- 25Hz 单码本 + DiT 音质指标更高，但官方**只开源 12Hz 系列**，25Hz 尚未发布——不要找 25Hz 权重。
- 内容一致性上 12Hz 反而优于 25Hz；长文本 25Hz 更稳（WER 1.5 vs 2.4）。

## 三种模式切换（一体节点「模式」下拉）

| 模式 | checkpoint | 每组修饰项 | instruct / 转录 |
|---|---|---|---|
| 预置音色+语气 | `*-CustomVoice` | 语气描述 | 语气描述**仅 1.7B 有效**，0.6B 无效 |
| 文字造音色 | `*-VoiceDesign`（仅 1.7B） | 音色描述 | 必填 |
| 音色克隆 | `*-Base` | 参考音频（下拉 / 上传） | 单组可填 ref_text 提相似度；多组自动只用声纹 |

`language` 选 `Auto` 自动自适应；已知语种显式指定更稳（10 种：中英日韩德法俄葡西意）。9 个预置音色：Vivian/Serena/Uncle_Fu/Dylan(北京话)/Eric(四川话)/Ryan/Aiden/Ono_Anna(日语)/Sohee(韩语)。

## 语气控制（Qwen3-TTS 最强的点）

`instruct` 用自然语言描述，官方支持九个维度：音高、语速、音量、情绪、语调、韵律、音色质感、口音方言、角色人格。示例：

- `用特别愤怒的语气说`
- `撒娇稚嫩的萝莉女声，音调偏高且起伏明显`
- `中年男性，声音洪亮有激情，语速极快，用极具煽动性的语气`

**硬约束**：指令控制只有 **1.7B** 的 VoiceDesign / CustomVoice 支持；0.6B 和两个 Base 都不支持。节点已把这条做成校验，不会让人白调。

## 要 48kHz 成品？用一体节点的「48K 超分」开关（与图片 2K/4K 同一思路）

24kHz 是模型原生能力，**48kHz 是超采样率**：

- **默认「关」**：原样透传 24kHz，零 AudioSR 调用——不 import、不加载模型、不下载权重。
- **切到「48K」**：才用 `audiosr` 包的 speech 档把 24k→48k（latent diffusion，50 步，guidance 3.5，全部可调）。

依赖与许可（**本地开源包，不是云 API，不收费**）：

1. `pip install -U audiosr`（PyPI 0.0.7，MIT 许可可商用）
2. 权重 `haoheliu/audiosr_speech` 首次自动从 HuggingFace 下载；另有通用档 `basic`（音乐/环境音），TTS 用 speech 即可
3. 最低约 6GB 显存；输出定长 48kHz，节点会截回原时长

节点把 `关/48K` 做成单一开关，就是为了保证「原生 24kHz 不碰它、打开才用」——和图片超分下拉默认关是同一条纪律。

不装也能用，原生 24kHz 直接出。

## 模型下载（5 个 checkpoint，Apache 2.0 可商用）

| checkpoint repo | 用途 | 体积 |
|---|---|---|
| `Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice` | 预置音色+语气（质量最高） | 约 4.3GB |
| `Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice` | 预置音色（无指令控制） | 约 2.5GB |
| `Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign` | 文字造音色（唯一支持） | 约 4.3GB |
| `Qwen/Qwen3-TTS-12Hz-1.7B-Base` | 3 秒克隆（质量更高） | 约 4.3GB |
| `Qwen/Qwen3-TTS-12Hz-0.6B-Base` | 3 秒克隆（更省显存） | 约 2.5GB |

```bash
# ModelScope（国内推荐）
modelscope download --model Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice --local_dir ./Qwen3-TTS-12Hz-1.7B-CustomVoice
# Hugging Face（模型加载时也会自动下载，可提前下好）
huggingface-cli download Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice
```

不用全下：默认模板用 1.7B-CustomVoice，三种模式按需补 checkpoint。

**没有可商用的"画质 LoRA"**：官方 Fine Tuning 只指向 finetuning 文档，社区 LoRA 都是定制音色（换声音）而非提清晰度，故本插件不预置任何 LoRA。要提质感只有：用 1.7B、instruct 写具体、长文本分段（>1500 词会跳读/幻觉，需分段兜底）。

## 边界与约定

1. **不进更新机制**：`core/update_addon.py` 的白名单 `_DIRS` 不包含 `comfyui`——应用内更新只覆盖工作台代码，不会动这里的插件与工作流。本目录若要升级，按上面「安装」步骤整目录复制。
2. **不进工作台 import**：工作台后端（`server/` 等）不 import 本目录；调用走 ComfyUI HTTP API（`/upload/image` → `/prompt` → `/history`）。
3. **自审登记**：`scripts/audit.py` 第 14 项「根目录布局」白名单已登记 `comfyui/`，新增文件请放本目录对应子目录，不要放回项目根。
4. **工作流纪律**：图片生成、音频生成各只维护一个一体节点工作流——`Qwen图片生成节点工作流.json` 与 `qwen3-TTS音频生成工作流.json`。模式在各自文件内靠节点参数切，不再按文生图/图生图各建文件，也不再留分散版工作流。新增节点一律放 `custom_nodes/aigc_studio/`，并在本文件节点表补一行。
5. **改布局后的校验清单（缺一不可）**：① 节点两两重叠；② **组框两两重叠**（曾漏查，组1/组3 重叠 330×40 没发现）；③ 节点是否越出所属组框、是否有未分组节点；④ 节点距组顶 ≥70px（否则压住 ComfyUI 组标题栏）；⑤ 连线端点、`slot_index`、双向 `links` 一致。节点 `size` 要**按控件数估高**——控件多的节点 ComfyUI 加载时会按内容撑高，写小了必压到下方节点。
   **组框重叠算法必须这样算**：`bounding = [x, y, w, h]`，先转成矩形 `(x, y, x+w, y+h)` 再做相交判断。**曾把 `[x,y,w,h]` 当成 `[x1,y1,x2,y2]` 直接比较，导致组1与组2/组3 实际各重叠 10px 却报"零重叠"**——这是假阴性，比漏查更危险。节点矩形同理：`(pos[0], pos[1], pos[0]+size[0], pos[1]+size[1])`。
   **控件与 widgets_values 数量必须一致**：节点 `INPUT_TYPES()` 有几个非连接型控件，`widgets_values` 就必须有几个值。曾把加载器从 4 控件精简成 1 控件后漏改 `widgets_values`（仍是 4 个），会导致 ComfyUI 加载时控件错位。
