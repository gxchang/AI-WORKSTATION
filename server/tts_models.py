


try:
    from . import provider_names as _pn
except ImportError:
    import provider_names as _pn




TTS_PROVIDERS = (
    {"key": "mimo", "label": _pn.name_of("mimo")},
    {"key": "openrouter", "label": _pn.name_of("openrouter")},
    {"key": "wan", "label": _pn.name_of("wan")},


    {"key": "comfyui", "label": _pn.name_of("comfyui")},
)
TTS_PROVIDER_ORDER = tuple(p["key"] for p in TTS_PROVIDERS)
TTS_PROVIDER_LABELS = {p["key"]: p["label"] for p in TTS_PROVIDERS}

TTS_PROVIDER_HOSTS = tuple(k for k in TTS_PROVIDER_ORDER if k != "openrouter")

TTS_BASE_PROVIDER = "openrouter"


def resolve_tts_provider(enabled, ready, selected=None):
    
    en = [k for k in TTS_PROVIDER_ORDER
          if k in TTS_PROVIDER_HOSTS and k in set(enabled or ())]
    sel = str(selected or "").strip().lower()
    if sel not in TTS_PROVIDER_LABELS:
        sel = en[0] if en else "mimo"
    rd = {k: bool((ready or {}).get(k)) for k in TTS_PROVIDER_ORDER}
    winner = sel


    conflict = False
    if not rd.get(sel, False):
        note = "尚未配置访问密钥。请点击左侧「服务商设置」填入密钥（或 .env 配置 AGNES_API_KEY 后重启）。"
    else:
        note = ""
    return {"winner": winner, "selected": sel, "enabled": en,
            "conflict": conflict, "fallback": False, "ready": rd, "note": note}








_OPENROUTER_SPEED_VALUES = [round(0.25 * i, 2) for i in range(1, 17)]

_WAN_SPEED_VALUES = [0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0]


def _speed_options(values, with_instruction=False):
    return [{"value": v, "label": ("%g×" % v)} for v in values]









































_TAG_GROUPS_ALL = ("emotion", "emotion_plus", "tone", "timbre", "persona",
                   "dialect", "role", "pace", "state", "voice", "cry")




_TAG_GROUPS_SING = _TAG_GROUPS_ALL + ("sing",)




















_COMFYUI_TTS_SPEAKERS = (
    {"id": "Serena", "name": "苏瑶", "langs": ["中文"], "gender": "女", "demo": "https://qianwen-res.oss-cn-beijing.aliyuncs.com/Qwen3-TTS-0115/F05.wav"},
    {"id": "Uncle_Fu", "name": "福伯", "langs": ["中文"], "gender": "男", "demo": "https://qianwen-res.oss-cn-beijing.aliyuncs.com/Qwen3-TTS-0115/aopeng@m22.wav"},
    {"id": "Vivian", "name": "十三", "langs": ["中文"], "gender": "女", "demo": "https://qianwen-res.oss-cn-beijing.aliyuncs.com/Qwen3-TTS-0115/F062.wav"},
    {"id": "Aiden", "name": "艾登", "langs": ["英文"], "gender": "男", "demo": "https://qianwen-res.oss-cn-beijing.aliyuncs.com/Qwen3-TTS-0115/m11.wav"},
    {"id": "Ryan", "name": "甜茶", "langs": ["英文"], "gender": "男", "demo": "https://qianwen-res.oss-cn-beijing.aliyuncs.com/Qwen3-TTS-0115/qs_m36.wav"},
    {"id": "Ono_Anna", "name": "小野杏", "langs": ["日语"], "gender": "女", "demo": "https://qianwen-res.oss-cn-beijing.aliyuncs.com/Qwen3-TTS-0115/jp@f3001.wav"},
    {"id": "Sohee", "name": "素熙", "langs": ["韩语"], "gender": "女", "demo": "https://qianwen-res.oss-cn-beijing.aliyuncs.com/Qwen3-TTS-0115/ko@f02.wav"},
    {"id": "Dylan", "name": "晓东", "langs": ["中文方言-北京话"], "gender": "男", "demo": "https://qianwen-res.oss-cn-beijing.aliyuncs.com/Qwen3-TTS-0115/beijing_dialect@m325.wav"},
    {"id": "Eric", "name": "程川", "langs": ["中文方言-四川话"], "gender": "男", "demo": "https://qianwen-res.oss-cn-beijing.aliyuncs.com/Qwen3-TTS-0115/qwen-tts-b4672c28.wav"},
)

MIMO_PRESET_VOICES = (
    {"id": "mimo_default", "name": "MiMo-默认", "lang": "", "gender": "",
     "note": "实际音色随部署集群（中国集群为「冰糖」）"},
    {"id": "冰糖", "name": "冰糖", "lang": "中文", "gender": "女", "note": ""},
    {"id": "茉莉", "name": "茉莉", "lang": "中文", "gender": "女", "note": ""},
    {"id": "苏打", "name": "苏打", "lang": "中文", "gender": "男", "note": ""},
    {"id": "白桦", "name": "白桦", "lang": "中文", "gender": "男", "note": ""},
    {"id": "Mia", "name": "Mia", "lang": "英文", "gender": "女", "note": ""},
    {"id": "Chloe", "name": "Chloe", "lang": "英文", "gender": "女", "note": ""},
    {"id": "Milo", "name": "Milo", "lang": "英文", "gender": "男", "note": ""},
    {"id": "Dean", "name": "Dean", "lang": "英文", "gender": "男", "note": ""},
)



_WAN_DESIGN_PREVIEW_TEXT = "今天天气晴朗，适合外出散步，祝你度过愉快的一天。"











_WAN_PLUS_VOICES = (
    {"id": "longanlingxin_v3.1", "name": "龙安灵心_v3.1", "gender": "女", "langs": ["中文"], "note": "旗舰", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/zh/audios/6a4b3c2d1e0f9279.wav"},
    {"id": "xunanchuan_v3.1", "name": "许南川", "gender": "男", "langs": ["中文"], "note": "旗舰", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/zh/audios/6a4b3c2d1e0f927e.wav"},
    {"id": "longanhuan_v3.1", "name": "龙安欢_v3.1", "gender": "女", "langs": ["中文"], "note": "旗舰", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/zh/audios/6a4b3c2d1e0f9273.wav"},
    {"id": "longanfengyue_v3.1", "name": "龙安风悦_v3.1", "gender": "女", "langs": ["中文"], "note": "旗舰", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/zh/audios/6a4b3c2d1e0f9270.wav"},
)

_WAN_FLASH_VOICES = (
    {"id": "longanhuan_v3.1", "name": "龙安欢_v3.1", "gender": "女", "langs": ["重庆话", "宁波话", "韩语", "印尼语"], "note": "重庆话/宁波话/韩语/印尼语", "demo": {"重庆话": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9ced.wav", "宁波话": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9cec.wav", "韩语": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9ce3.wav", "印尼语": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9ce2.wav"}},
    {"id": "longanlingxin_v3.1", "name": "龙安灵心_v3.1", "gender": "女", "langs": ["云南话", "陕西话", "上海话", "法语", "意大利语"], "note": "云南话/陕西话/上海话/法语/意大利语", "demo": {"云南话": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9ce1.wav", "陕西话": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9ce0.wav", "上海话": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9ce7.wav", "法语": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9ce6.wav", "意大利语": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9ce5.wav"}},
    {"id": "longanfengyue_v3.1", "name": "龙安风悦_v3.1", "gender": "女", "langs": ["东北话", "越南语", "日语"], "note": "东北话/越南语/日语", "demo": {"东北话": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9ce4.wav", "越南语": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9cfb.wav", "日语": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9cfa.wav"}},
    {"id": "xunanchuan_v3.1", "name": "许南川", "gender": "男", "langs": ["甘肃话", "东北话", "法语", "葡萄牙语"], "note": "甘肃话/东北话/法语/葡萄牙语", "demo": {"甘肃话": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9cf9.wav", "东北话": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9cf8.wav", "法语": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9cff.wav", "葡萄牙语": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9cfe.wav"}},
    {"id": "yuxiaoyun_v3.1", "name": "于小云", "gender": "女", "langs": ["中文"], "note": "元气、亲切、自然", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9cfd.wav"},
    {"id": "qiaoxiaojiao_v3.1", "name": "乔小娇", "gender": "女", "langs": ["中文"], "note": "俏丽、可爱", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9cfc.wav"},
    {"id": "xiaxiaochen_v3.1", "name": "夏小晨", "gender": "女", "langs": ["中文"], "note": "元气、明亮", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9cf2.wav"},
    {"id": "anmingyuan_v3.1", "name": "安明远", "gender": "男", "langs": ["中文"], "note": "清亮、自然", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9cf1.wav"},
    {"id": "wenhuaiqing_v3.1", "name": "温怀清", "gender": "女", "langs": ["中文"], "note": "清亮、柔和", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9cf0.wav"},
    {"id": "anxiaolan_v3.1", "name": "安小岚", "gender": "女", "langs": ["中文"], "note": "清甜、纯净", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9cf7.wav"},
    {"id": "xieshurou_v3.1", "name": "谢舒柔", "gender": "女", "langs": ["中文"], "note": "柔和、自然、知性", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9cf5.wav"},
    {"id": "baiqinglan_v3.1", "name": "白清岚", "gender": "女", "langs": ["中文"], "note": "明亮、清纯", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c0b.wav"},
    {"id": "xuyuyuan_v3.1", "name": "许玉远", "gender": "女", "langs": ["中文"], "note": "知性、成熟、质感", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c0a.wav"},
    {"id": "anruorou_v3.1", "name": "安若柔", "gender": "女", "langs": ["中文"], "note": "气声、知性", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c09.wav"},
    {"id": "wenhuaizhi_v3.1", "name": "闻怀之", "gender": "女", "langs": ["中文"], "note": "稳重、成熟", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c08.wav"},
    {"id": "xiaoxingzhi_v3.1", "name": "萧行之", "gender": "女", "langs": ["中文"], "note": "端庄、贵气", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c0f.wav"},
    {"id": "guyunshu_v3.1", "name": "顾云舒", "gender": "女", "langs": ["中文"], "note": "成熟、稳重", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c0e.wav"},
    {"id": "huozhuoshi_v3.1", "name": "霍拙石", "gender": "男", "langs": ["中文"], "note": "清亮", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c0d.wav"},
    {"id": "yeqinghe_v3.1", "name": "叶清禾", "gender": "女", "langs": ["中文"], "note": "亲切、温柔", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c0c.wav"},
    {"id": "yunhuanhuan_v3.1", "name": "云欢欢", "gender": "女", "langs": ["中文"], "note": "高亢、热情", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c03.wav"},
    {"id": "xuxiaoqiao_v3.1", "name": "徐小俏", "gender": "女", "langs": ["中文"], "note": "自然、俏皮", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c02.wav"},
    {"id": "baianran_v3.1", "name": "白安然", "gender": "女", "langs": ["中文"], "note": "低沉、浑厚、气声", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c01.wav"},
    {"id": "xuyanchu_v3.1", "name": "许言初", "gender": "女", "langs": ["中文"], "note": "沉稳、磁性", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c00.wav"},
    {"id": "yezhiqing_v3.1", "name": "叶知晴", "gender": "女", "langs": ["中文"], "note": "轻快、自然", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c05.wav"},
    {"id": "andi_v3.1", "name": "安迪", "gender": "男", "langs": ["中文"], "note": "ABC口音", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c1b.wav"},
    {"id": "anyuqing_v3.1", "name": "安语晴", "gender": "女", "langs": ["中文"], "note": "甜妹", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c1a.wav"},
    {"id": "linxiaoling_v3.1", "name": "林小灵", "gender": "女", "langs": ["中文"], "note": "甜妹", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f93c1.wav"},
    {"id": "longfeifei_v3.1", "name": "龙菲菲_v3.1", "gender": "女", "langs": ["中文"], "note": "甜妹", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f93c0.wav"},
    {"id": "longjing_v3.1", "name": "龙婧_v3.1", "gender": "女", "langs": ["中文"], "note": "质感、沉稳", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f93c7.wav"},
    {"id": "longqiang_v3.1", "name": "龙嫱_v3.1", "gender": "女", "langs": ["中文"], "note": "浪漫、风情", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f93c6.wav"},
    {"id": "longyan_v3.1", "name": "龙颜_v3.1", "gender": "女", "langs": ["中文"], "note": "温暖、自然、亲切", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f93c5.wav"},
    {"id": "longxiaobai_v3.1", "name": "龙小白_v3.1", "gender": "女", "langs": ["中文"], "note": "磁性、质感", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f93c4.wav"},
    {"id": "longyue_v3.1", "name": "龙悦_v3.1", "gender": "女", "langs": ["中文"], "note": "温暖、磁性", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f93db.wav"},
    {"id": "longcheng_v3.1", "name": "龙橙_v3.1", "gender": "男", "langs": ["中文"], "note": "智慧、磁性", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f93da.wav"},
    {"id": "longlaotie_v3.1", "name": "龙老铁_v3.1", "gender": "男", "langs": ["中文"], "note": "东北、直率", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f93d9.wav"},
    {"id": "longshao_v3.1", "name": "龙邵_v3.1", "gender": "男", "langs": ["中文"], "note": "积极、元气", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f93d8.wav"},
    {"id": "longshu_v3.1", "name": "龙书_v3.1", "gender": "男", "langs": ["中文"], "note": "沉稳、磁性", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f93df.wav"},
    {"id": "longze_v3.1", "name": "龙泽_v3.1", "gender": "男", "langs": ["中文"], "note": "温暖、元气、自然", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f93de.wav"},
    {"id": "longhao_v3.1", "name": "龙浩_v3.1", "gender": "男", "langs": ["中文"], "note": "多情、忧郁", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f93dd.wav"},
    {"id": "longjin_v3.1", "name": "龙津_v3.1", "gender": "男", "langs": ["中文"], "note": "优雅、温润", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f93dc.wav"},
    {"id": "longnan_v3.1", "name": "龙楠_v3.1", "gender": "男", "langs": ["中文"], "note": "睿智", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f93d3.wav"},
    {"id": "longshuo_v3.1", "name": "龙硕_v3.1", "gender": "男", "langs": ["中文"], "note": "博才、干练", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f93d2.wav"},
    {"id": "longtian_v3.1", "name": "龙天_v3.1", "gender": "男", "langs": ["中文"], "note": "磁性、理智", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f93d1.wav"},
    {"id": "longxiaocheng_v3.1", "name": "龙小诚_v3.1", "gender": "男", "langs": ["中文"], "note": "磁性、低音", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f93d0.wav"},
    {"id": "longke_v3.1", "name": "龙可_v3.1", "gender": "儿童", "langs": ["中文"], "note": "懵懂", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f93d7.wav"},
    {"id": "loongbella_v3.1", "name": "Bella_v3.1", "gender": "女", "langs": ["中文"], "note": "干练、磁性、知性", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f93d6.wav"},
    {"id": "Emily_v3.1", "name": "Emily", "gender": "女", "langs": ["英语"], "note": "英式女声", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c19.wav"},
    {"id": "Luna_v3.1", "name": "Luna", "gender": "女", "langs": ["英语"], "note": "英式女声", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c18.wav"},
    {"id": "Eric_v3.1", "name": "Eric", "gender": "男", "langs": ["英语"], "note": "英式男声", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c1f.wav"},
    {"id": "Luca_v3.1", "name": "Luca", "gender": "男", "langs": ["英语"], "note": "英式男声", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c1e.wav"},
    {"id": "Abby_v3.1", "name": "Abby", "gender": "女", "langs": ["英语"], "note": "美式女声", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c1d.wav"},
    {"id": "Annie_v3.1", "name": "Annie", "gender": "女", "langs": ["英语"], "note": "美式女声", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c1c.wav"},
    {"id": "Ava_v3.1", "name": "Ava", "gender": "女", "langs": ["英语"], "note": "美式女声", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c13.wav"},
    {"id": "Beth_v3.1", "name": "Beth", "gender": "女", "langs": ["英语"], "note": "美式女声", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c12.wav"},
    {"id": "Betty_v3.1", "name": "Betty", "gender": "女", "langs": ["英语"], "note": "美式女声", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c11.wav"},
    {"id": "Cally_v3.1", "name": "Cally", "gender": "女", "langs": ["英语"], "note": "美式女声", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c10.wav"},
    {"id": "Cindy_v3.1", "name": "Cindy", "gender": "女", "langs": ["英语"], "note": "美式女声", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c17.wav"},
    {"id": "Donna_v3.1", "name": "Donna", "gender": "女", "langs": ["英语"], "note": "美式女声", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c16.wav"},
    {"id": "Andy_v3.1", "name": "Andy", "gender": "男", "langs": ["英语"], "note": "美式男声", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c15.wav"},
    {"id": "Brian_v3.1", "name": "Brian", "gender": "男", "langs": ["英语"], "note": "美式男声", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c14.wav"},
    {"id": "David_v3.1", "name": "David", "gender": "男", "langs": ["英语"], "note": "美式男声", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c2b.wav"},
    {"id": "longanyuanfei_v3.1", "name": "龙安元妃_v3.1", "gender": "女", "langs": ["中文"], "note": "高傲妃子音", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c2a.wav"},
    {"id": "longjielidou_v3.1", "name": "龙杰力豆_v3.1", "gender": "男", "langs": ["中文"], "note": "天真男童音", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c29.wav"},
    {"id": "longanlingxi_v3.1", "name": "龙安灵希_v3.1", "gender": "女", "langs": ["中文"], "note": "可爱甜美音", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c2f.wav"},
    {"id": "longhuohuo_v3.1", "name": "龙火火_v3.1", "gender": "男", "langs": ["中文"], "note": "顽皮少年音", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c28.wav"},
    {"id": "longyingtao_v3.1", "name": "龙应桃_v3.1", "gender": "女", "langs": ["中文"], "note": "温柔淡定女", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c2e.wav"},
    {"id": "longanya_v3.1", "name": "龙安雅_v3.1", "gender": "女", "langs": ["中文"], "note": "高雅气质女", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c2d.wav"},
    {"id": "longwan_v3.1", "name": "龙婉_v3.1", "gender": "女", "langs": ["中文"], "note": "细腻柔声女", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c2c.wav"},
    {"id": "longxing_v3.1", "name": "龙星_v3.1", "gender": "女", "langs": ["中文"], "note": "温婉邻家女", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c23.wav"},
    {"id": "longhua_v3.1", "name": "龙华_v3.1", "gender": "女", "langs": ["中文"], "note": "元气甜美女", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c22.wav"},
    {"id": "longhan_v3.1", "name": "龙寒_v3.1", "gender": "男", "langs": ["中文"], "note": "温暖痴情男", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c21.wav"},
    {"id": "longanzhi_v3.1", "name": "龙安智_v3.1", "gender": "男", "langs": ["中文"], "note": "睿智轻熟男", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c20.wav"},
    {"id": "longzhe_v3.1", "name": "龙哲_v3.1", "gender": "男", "langs": ["中文"], "note": "呆板大暖男", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c27.wav"},
    {"id": "longanyang_v3.1", "name": "龙安洋_v3.1", "gender": "男", "langs": ["中文"], "note": "阳光大男孩", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c26.wav"},
    {"id": "libai_v3.1", "name": "李白_v3.1", "gender": "男", "langs": ["中文"], "note": "古代诗仙男", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c25.wav"},
    {"id": "longling_v3.1", "name": "龙铃_v3.1", "gender": "女", "langs": ["中文"], "note": "稚气呆板女", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c24.wav"},
    {"id": "longniuniu_v3.1", "name": "龙牛牛_v3.1", "gender": "男", "langs": ["中文"], "note": "阳光男童声", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c3b.wav"},
    {"id": "longshanshan_v3.1", "name": "龙闪闪_v3.1", "gender": "男", "langs": ["中文"], "note": "戏剧化童声", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c3a.wav"},
    {"id": "longpaopao_v3.1", "name": "龙泡泡_v3.1", "gender": "女", "langs": ["中文"], "note": "飞天泡泡音", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c39.wav"},
    {"id": "loongstella_v3.1", "name": "loongstella_v3.1", "gender": "女", "langs": ["中文"], "note": "飒爽利落女", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c38.wav"},
    {"id": "longyuan_v3.1", "name": "龙媛_v3.1", "gender": "女", "langs": ["中文"], "note": "温暖治愈女", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c3f.wav"},
    {"id": "longmiao_v3.1", "name": "龙妙_v3.1", "gender": "女", "langs": ["中文"], "note": "抑扬顿挫女", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c3e.wav"},
    {"id": "longsanshu_v3.1", "name": "龙三叔_v3.1", "gender": "男", "langs": ["中文"], "note": "沉稳质感男", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c3d.wav"},
    {"id": "longanli_v3.1", "name": "龙安莉_v3.1", "gender": "女", "langs": ["中文"], "note": "利落从容女", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c3c.wav"},
    {"id": "longanwen_v3.1", "name": "龙安温_v3.1", "gender": "女", "langs": ["中文"], "note": "优雅知性女", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c33.wav"},
    {"id": "longanlang_v3.1", "name": "龙安朗_v3.1", "gender": "男", "langs": ["中文"], "note": "清爽利落男", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c32.wav"},
    {"id": "longxiaoxia_v3.1", "name": "龙小夏_v3.1", "gender": "女", "langs": ["中文"], "note": "沉稳权威女", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c31.wav"},
    {"id": "longanchong_v3.1", "name": "龙安冲_v3.1", "gender": "男", "langs": ["中文"], "note": "激情推销男", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9c30.wav"},
    {"id": "qwen-audio-3.1-tts-flash-zora_bg", "name": "Zora", "gender": "男", "langs": ["保加利亚语"], "note": "保加利亚语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f93fd.wav"},
    {"id": "qwen-audio-3.1-tts-flash-linde_nl", "name": "Linde", "gender": "男", "langs": ["荷兰语"], "note": "荷兰语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f93fe.wav"},
    {"id": "qwen-audio-3.1-tts-flash-hajnal_hu", "name": "Hajnal", "gender": "女", "langs": ["匈牙利语"], "note": "匈牙利语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f93ff.wav"},
    {"id": "qwen-audio-3.1-tts-flash-senin_ro", "name": "Senin", "gender": "男", "langs": ["罗马尼亚语"], "note": "罗马尼亚语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f93fc.wav"},
    {"id": "qwen-audio-3.1-tts-flash-birk_da", "name": "Birk", "gender": "男", "langs": ["丹麦语"], "note": "丹麦语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f93f3.wav"},
    {"id": "qwen-audio-3.1-tts-flash-lipa_hr", "name": "Lipa", "gender": "男", "langs": ["克罗地亚语"], "note": "克罗地亚语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f93f2.wav"},
    {"id": "qwen-audio-3.1-tts-flash-avgi_el", "name": "Avgi", "gender": "男", "langs": ["希腊语"], "note": "希腊语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f93f1.wav"},
    {"id": "qwen-audio-3.1-tts-flash-jitrenka_cs", "name": "Jitrenka", "gender": "男", "langs": ["捷克语"], "note": "捷克语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f93f0.wav"},
    {"id": "qwen-audio-3.1-tts-flash-solglimt_nn", "name": "Solglimt", "gender": "男", "langs": ["挪威语"], "note": "挪威语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f93f7.wav"},
    {"id": "qwen-audio-3.1-tts-flash-glimma_sv", "name": "Glimma", "gender": "女", "langs": ["瑞典语"], "note": "瑞典语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f93f6.wav"},
    {"id": "qwen-audio-3.1-tts-flash-svar_hi", "name": "Svar", "gender": "男", "langs": ["印地语"], "note": "印地语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f93f5.wav"},
    {"id": "qwen-audio-3.1-tts-flash-iskra_sk", "name": "Iskra", "gender": "女", "langs": ["斯洛伐克语"], "note": "斯洛伐克语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f93f4.wav"},
    {"id": "qwen-audio-3.1-tts-flash-aava_fi", "name": "Aava", "gender": "男", "langs": ["芬兰语"], "note": "芬兰语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f930b.wav"},
    {"id": "qwen-audio-3.1-tts-flash-sahar_ur", "name": "Sahar", "gender": "男", "langs": ["乌尔都语"], "note": "乌尔都语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f930a.wav"},
    {"id": "qwen-audio-3.1-tts-flash-jasna_sr", "name": "Jasna", "gender": "男", "langs": ["塞尔维亚语"], "note": "塞尔维亚语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9309.wav"},
    {"id": "qwen-audio-3.1-tts-flash-brisa_es_mx", "name": "Brisa", "gender": "女", "langs": ["墨西哥西班牙语"], "note": "墨西哥西班牙语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9308.wav"},
    {"id": "qwen-audio-3.1-tts-flash-ausra_lt", "name": "Ausra", "gender": "男", "langs": ["立陶宛语"], "note": "立陶宛语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f930f.wav"},
    {"id": "qwen-audio-3.1-tts-flash-rasa_lv", "name": "Rasa", "gender": "女", "langs": ["拉脱维亚语"], "note": "拉脱维亚语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f930e.wav"},
    {"id": "qwen-audio-3.1-tts-flash-deniz_tr", "name": "Deniz", "gender": "男", "langs": ["土耳其语"], "note": "土耳其语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f930d.wav"},
    {"id": "qwen-audio-3.1-tts-flash-ava_fa", "name": "Ava", "gender": "男", "langs": ["波斯语"], "note": "波斯语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f930c.wav"},
    {"id": "qwen-audio-3.1-tts-flash-or_he", "name": "Or", "gender": "男", "langs": ["希伯来语"], "note": "希伯来语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9303.wav"},
    {"id": "qwen-audio-3.1-tts-flash-ayalguu_mn", "name": "Ayalguu", "gender": "男", "langs": ["蒙古语"], "note": "蒙古语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9302.wav"},
    {"id": "qwen-audio-3.1-tts-flash-zarja_sl", "name": "Zarja", "gender": "男", "langs": ["斯洛文尼亚语"], "note": "斯洛文尼亚语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9301.wav"},
    {"id": "qwen-audio-3.1-tts-flash-ishiq_az", "name": "Ishiq", "gender": "男", "langs": ["阿塞拜疆语"], "note": "阿塞拜疆语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9300.wav"},
    {"id": "qwen-audio-3.1-tts-flash-zorza_pl", "name": "Zorza", "gender": "男", "langs": ["波兰语"], "note": "波兰语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9307.wav"},
    {"id": "qwen-audio-3.1-tts-flash-alba_ca", "name": "Alba", "gender": "男", "langs": ["加泰罗尼亚语"], "note": "加泰罗尼亚语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9306.wav"},
    {"id": "qwen-audio-3.1-tts-flash-romduol_km", "name": "Romduol", "gender": "男", "langs": ["高棉语"], "note": "高棉语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9305.wav"},
    {"id": "qwen-audio-3.1-tts-flash-aurora_pt_br", "name": "Aurora", "gender": "男", "langs": ["巴西葡萄牙语"], "note": "巴西葡萄牙语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9304.wav"},
    {"id": "qwen-audio-3.1-tts-flash-dao_lo", "name": "Dao", "gender": "男", "langs": ["老挝语"], "note": "老挝语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f931b.wav"},
    {"id": "qwen-audio-3.1-tts-flash-tsiskari_ka", "name": "Tsiskari", "gender": "男", "langs": ["格鲁吉亚语"], "note": "格鲁吉亚语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f931a.wav"},
    {"id": "qwen-audio-3.1-tts-flash-lente_af", "name": "Lente", "gender": "女", "langs": ["南非荷兰语"], "note": "南非荷兰语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9319.wav"},
    {"id": "qwen-audio-3.1-tts-flash-kiran_ne", "name": "Kiran", "gender": "男", "langs": ["尼泊尔语"], "note": "尼泊尔语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9318.wav"},
    {"id": "qwen-audio-3.1-tts-flash-zorka_be", "name": "Zorka", "gender": "女", "langs": ["白俄罗斯语"], "note": "白俄罗斯语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f931f.wav"},
    {"id": "qwen-audio-3.1-tts-flash-nilaav_ml", "name": "Nilaav", "gender": "女", "langs": ["马拉雅拉姆语"], "note": "马拉雅拉姆语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f931e.wav"},
    {"id": "qwen-audio-3.1-tts-flash-staer_lb", "name": "Staer", "gender": "女", "langs": ["卢森堡语"], "note": "卢森堡语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f931d.wav"},
    {"id": "qwen-audio-3.1-tts-flash-drita_sq", "name": "Drita", "gender": "男", "langs": ["阿尔巴尼亚语"], "note": "阿尔巴尼亚语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f931c.wav"},
    {"id": "qwen-audio-3.1-tts-flash-nila_ta", "name": "Nila", "gender": "女", "langs": ["泰米尔语"], "note": "泰米尔语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9313.wav"},
    {"id": "qwen-audio-3.1-tts-flash-aruna_si", "name": "Aruna", "gender": "男", "langs": ["僧伽罗语"], "note": "僧伽罗语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9312.wav"},
    {"id": "qwen-audio-3.1-tts-flash-vennela_te", "name": "Vennela", "gender": "男", "langs": ["泰卢固语"], "note": "泰卢固语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9311.wav"},
    {"id": "qwen-audio-3.1-tts-flash-sade_et", "name": "Sade", "gender": "女", "langs": ["爱沙尼亚语"], "note": "爱沙尼亚语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9310.wav"},
    {"id": "qwen-audio-3.1-tts-flash-bituon_ceb", "name": "Bituon", "gender": "男", "langs": ["宿务语"], "note": "宿务语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9317.wav"},
    {"id": "qwen-audio-3.1-tts-flash-vedrina_bs", "name": "Vedrina", "gender": "女", "langs": ["波斯尼亚语"], "note": "波斯尼亚语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9316.wav"},
    {"id": "qwen-audio-3.1-tts-flash-layaung_my", "name": "LaYaung", "gender": "男", "langs": ["缅甸语"], "note": "缅甸语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9315.wav"},
    {"id": "qwen-audio-3.1-tts-flash-luys_hy", "name": "Luys", "gender": "女", "langs": ["亚美尼亚语"], "note": "亚美尼亚语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9314.wav"},
    {"id": "qwen-audio-3.1-tts-flash-lumen_la", "name": "Lumen", "gender": "男", "langs": ["拉丁语"], "note": "拉丁语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f932b.wav"},
    {"id": "qwen-audio-3.1-tts-flash-birta_is", "name": "Birta", "gender": "男", "langs": ["冰岛语"], "note": "冰岛语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f932a.wav"},
    {"id": "qwen-audio-3.1-tts-flash-zerniq_mt", "name": "Zerniq", "gender": "女", "langs": ["马耳他语"], "note": "马耳他语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9329.wav"},
    {"id": "qwen-audio-3.1-tts-flash-nuru_sw", "name": "Nuru", "gender": "女", "langs": ["斯瓦希里语"], "note": "斯瓦希里语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9328.wav"},
    {"id": "qwen-audio-3.1-tts-flash-arai_kk", "name": "Arai", "gender": "男", "langs": ["哈萨克语"], "note": "哈萨克语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f932f.wav"},
    {"id": "qwen-audio-3.1-tts-flash-zetwal_crs", "name": "Zetwal", "gender": "女", "langs": ["塞舌尔克里奥尔语"], "note": "塞舌尔克里奥尔语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f932e.wav"},
    {"id": "qwen-audio-3.1-tts-flash-zoria_uk", "name": "Zoria", "gender": "男", "langs": ["乌克兰语"], "note": "乌克兰语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f932d.wav"},
    {"id": "qwen-audio-3.1-tts-flash-nagi_ja", "name": "Nagi", "gender": "男", "langs": ["日语"], "note": "日语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9062.wav"},
    {"id": "qwen-audio-3.1-tts-flash-haneul_ko", "name": "Haneul", "gender": "男", "langs": ["韩语"], "note": "韩语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9061.wav"},
    {"id": "qwen-audio-3.1-tts-flash-aube_fr", "name": "Aube", "gender": "女", "langs": ["法语"], "note": "法语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9060.wav"},
    {"id": "qwen-audio-3.1-tts-flash-lerche_de", "name": "Lerche", "gender": "女", "langs": ["德语"], "note": "德语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9067.wav"},
    {"id": "qwen-audio-3.1-tts-flash-veter_ru", "name": "Veter", "gender": "男", "langs": ["俄语"], "note": "俄语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f907b.wav"},
    {"id": "qwen-audio-3.1-tts-flash-rugiada_it", "name": "Rugiada", "gender": "女", "langs": ["意大利语"], "note": "意大利语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9066.wav"},
    {"id": "qwen-audio-3.1-tts-flash-albor_es", "name": "Albor", "gender": "男", "langs": ["西班牙语"], "note": "西班牙语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9065.wav"},
    {"id": "qwen-audio-3.1-tts-flash-farol_pt", "name": "Farol", "gender": "男", "langs": ["葡萄牙语"], "note": "葡萄牙语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9064.wav"},
    {"id": "qwen-audio-3.1-tts-flash-naseem_ar", "name": "Naseem", "gender": "男", "langs": ["阿拉伯语"], "note": "阿拉伯语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9079.wav"},
    {"id": "qwen-audio-3.1-tts-flash-embun_id", "name": "Embun", "gender": "男", "langs": ["印尼语"], "note": "印尼语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f907f.wav"},
    {"id": "qwen-audio-3.1-tts-flash-may_vi", "name": "May", "gender": "男", "langs": ["越南语"], "note": "越南语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f907a.wav"},
    {"id": "qwen-audio-3.1-tts-flash-bayu_ms", "name": "Bayu", "gender": "男", "langs": ["马来语"], "note": "马来语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f9078.wav"},
    {"id": "qwen-audio-3.1-tts-flash-sailom_th", "name": "Sailom", "gender": "男", "langs": ["泰语"], "note": "泰语", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f907e.wav"},
    {"id": "qwen-audio-3.1-tts-flash-hiraya_tl", "name": "Hiraya", "gender": "女", "langs": ["菲律宾语（他加禄语）"], "note": "菲律宾语（他加禄语）", "demo": "https://g-adoc.alcasset.com/media/maas_docs/sfm-cn/common/audios/6a4b3c2d1e0f907c.wav"},
)


TTS_MODELS = {




    "fish-audio/s2.1-pro-free:free": {
        "provider": "openrouter",
        "label": "通用配音",
        "agent_hint": (
            "通用配音模型。text 正文照常填台词；可给一条参考音频做声音复刻、不传则用模型内置说话人；"
            "支持 speed；不要传括号 tags，也不要传音色描述参数。"
        ),
        "caps": {

            "ref": {"mode": "optional", "formats": [], "maxBytes": 15 * 1024 * 1024},
            "preset": {"mode": "builtin"},
            "design": None,
            "speed": {"options": _speed_options(_OPENROUTER_SPEED_VALUES)},
            "tag_groups": (),
            "prompt_target": "assistant",
            "optimize_text_preview": False,
            "stream": False,
        },
    },







    "mimo-v2.5-tts": {
        "provider": "mimo",
        "label": "官方配音",
        "agent_hint": (
            "text 正文支持括号 tags 写法；从 preset_voice 挑音色；"
            "「唱歌」只有本模型支持，写作 (唱歌) 且置于 text 最开头；无 speed；voice_desc / 参考音频不适用。"
        ),
        "caps": {


            "ref": {"mode": "none", "formats": [], "maxBytes": 0},


            "preset": {"mode": "list", "voices": MIMO_PRESET_VOICES, "default": "mimo_default"},
            "design": None,
            "speed": None,
            "tag_groups": _TAG_GROUPS_SING,
            "prompt_target": "assistant",


            "optimize_text_preview": False,


            "stream": False,
        },
    },
    "mimo-v2.5-tts-voiceclone": {
        "provider": "mimo",
        "label": "参考配音",
        "agent_hint": (
            "text 正文支持括号 tags 写法；必须给 voice_id（音色库里的音色）或一条参考音频；"
            "不支持唱歌；无 speed。"
        ),
        "caps": {

            "ref": {"mode": "required", "formats": ["mp3", "wav"],
                    "maxBytes": 7400000, "maxB64": 10 * 1000 * 1000},
            "preset": None,
            "design": None,
            "speed": None,
            "tag_groups": _TAG_GROUPS_ALL,
            "prompt_target": "assistant",
            "optimize_text_preview": False,
            "stream": False,
        },
    },
    "mimo-v2.5-tts-voicedesign": {
        "provider": "mimo",
        "label": "自定义配音",
        "agent_hint": (
            "text 正文支持括号 tags 写法；音色描述写进 voice_desc，台词写 text；"
            "不支持唱歌；无 speed。"
        ),
        "caps": {

            "ref": {"mode": "none", "formats": [], "maxBytes": 0},
            "preset": None,
            "design": {"field": "prompt", "required": True},
            "speed": None,
            "tag_groups": _TAG_GROUPS_ALL,
            "prompt_target": "user",

            "optimize_text_preview": True,
            "stream": False,
        },
    },







    "qwen-audio-3.1-tts-next": {
        "provider": "wan",
        "label": "Qwen 音频 3.1 next",
        "agent_hint": (
            "音色描述要用括号括起来，和台词一起写在 text 里，如「(低沉的男声，语速偏慢)要念的正文」；"
            "语气标签同样用括号写在 text 里，`()`/`（）`/`[]` 任选，如 `(压着火气)`。"
            "text_prompt 是自然语言，除单段朗读外还支持多角色对话设计——可直接写多个角色的对白与各自说话方式；"
            "也支持复杂场景环境音设计——可写环境音、背景声、音效与声音层次，与对白一起组织进同一段 text_prompt。"
            "最多 3 条参考音频，在 text 里用 @voice1/@voice2 引用。"
            "无预置音色、音色不持久；speed 0.5~2.0；不要填 voice_desc / preset_voice。"
        ),
        "caps": {


            "ref": {"mode": "optional", "formats": [], "maxBytes": 10 * 1000 * 1000, "maxRefs": 3},
            "preset": None,
            "design": None,
            "speed": {"options": _speed_options(_WAN_SPEED_VALUES)},
            "tag_groups": (),
            "prompt_target": "assistant",
            "optimize_text_preview": False,
            "stream": False,
        },
    },









    "qwen-audio-3.1-tts-plus": {
        "provider": "wan",
        "label": "Qwen 音频 3.1 plus",
        "agent_hint": (
            "text 正文支持括号 tags 写法，如 `(温柔)要念的正文`。"
            "音色三选一：① preset_voice 从官方预置清单挑（本项目登记 4 个，不可跨模型混用）；"
            "② 给一条参考音频，合成前注册成云端音色、之后可复用；"
            "③ voice_desc 写音色描述，先注册成音色，台词照常填 text。支持 speed。"
        ),
        "caps": {
            "ref": {"mode": "required", "formats": [], "maxBytes": 10 * 1000 * 1000, "maxRefs": 1},




            "preset": {"mode": "list", "voices": _WAN_PLUS_VOICES, "coexist": True},



            "design": {"field": "voice_prompt", "preview_text": _WAN_DESIGN_PREVIEW_TEXT},
            "enroll": "wan_voice_clone",
            "speed": {"options": _speed_options(_WAN_SPEED_VALUES)},
            "tag_groups": (),
            "prompt_target": "assistant",
            "optimize_text_preview": False,
            "stream": False,
        },
    },
    "qwen-audio-3.1-tts-flash": {
        "provider": "wan",
        "label": "Qwen 音频 3.1 flash",
        "agent_hint": (
            "text 正文支持括号 tags 写法；同 plus，官方预置音色 153 个、覆盖多语种与方言；支持 speed。"
        ),
        "caps": {
            "ref": {"mode": "required", "formats": [], "maxBytes": 10 * 1000 * 1000, "maxRefs": 1},
            "preset": {"mode": "list", "voices": _WAN_FLASH_VOICES, "coexist": True},
            "design": {"field": "voice_prompt", "preview_text": _WAN_DESIGN_PREVIEW_TEXT},
            "enroll": "wan_voice_clone",
            "speed": {"options": _speed_options(_WAN_SPEED_VALUES)},
            "tag_groups": (),
            "prompt_target": "assistant",
            "optimize_text_preview": False,
            "stream": False,
        },
    },









    "comfyui-qwen-tts-voice": {
        "provider": "comfyui",
        "label": "Qwen 官方配音",
        "agent_hint": (
            "自建 ComfyUI · Qwen3-TTS 官方配音。text 正文照常填台词；从 preset_voice 挑官方 9 音色；"
            "专业模式音色描述写进 instruct（语气）。无 speed、无括号 tags。"
        ),
        "caps": {
            "ref": {"mode": "none", "formats": [], "maxBytes": 0},
            "preset": {"mode": "list", "voices": list(_COMFYUI_TTS_SPEAKERS),
                       "default": "Vivian"},
            "design": None,
            "speed": None,
            "tag_groups": (),
            "prompt_target": "assistant",
            "optimize_text_preview": False,
            "stream": False,
        },
    },
    "comfyui-qwen-tts-design": {
        "provider": "comfyui",
        "label": "Qwen 自定义配音",
        "agent_hint": (
            "自建 ComfyUI · Qwen3-TTS 自定义配音。text 正文填台词；音色描述写进「音色描述」框（→ instruct，必填）。"
            "无 speed、无括号 tags。"
        ),
        "caps": {
            "ref": {"mode": "none", "formats": [], "maxBytes": 0},
            "preset": None,
            "design": {"field": "instruct", "preview_text": ""},
            "speed": None,
            "tag_groups": (),
            "prompt_target": "assistant",
            "optimize_text_preview": False,
            "stream": False,
        },
    },
    "comfyui-qwen-tts-clone": {
        "provider": "comfyui",
        "label": "Qwen 参考配音",
        "agent_hint": (
            "自建 ComfyUI · Qwen3-TTS 参考配音。text 正文填台词；上传一段参考音频（3 秒最佳）；"
            "ref_text 不填、走声纹 ICL 模式。无 speed、无括号 tags。"
        ),
        "caps": {
            "ref": {"mode": "required", "formats": ["wav", "mp3"],
                    "maxBytes": 15 * 1024 * 1024, "maxRefs": 1},
            "preset": None,
            "design": None,
            "speed": None,
            "tag_groups": (),
            "prompt_target": "assistant",
            "optimize_text_preview": False,
            "stream": False,
        },
    },
}




PROVIDER_DEFAULT_CAPS = {
    "openrouter": {
        "provider": "openrouter",
        "label": "",
        "agent_hint": "该模型未登记能力，按本家最宽松口径执行；只传 text 与 speed，不要传音色参数；上游报错以实际返回为准。",
        "caps": {
            "ref": {"mode": "optional", "formats": [], "maxBytes": 15 * 1024 * 1024},
            "preset": {"mode": "builtin"},
            "design": None,
            "speed": {"options": _speed_options(_OPENROUTER_SPEED_VALUES)},
            "tag_groups": (),
            "prompt_target": "assistant",
            "optimize_text_preview": False,
            "stream": False,
        },
    },
    "mimo": {
        "provider": "mimo",
        "label": "",
        "agent_hint": "该模型未登记能力，按本家最宽松口径执行；只传 text，不要传音色参数；上游报错以实际返回为准。",
        "caps": {
            "ref": {"mode": "optional", "formats": ["mp3", "wav"],
                    "maxBytes": 7400000, "maxB64": 10 * 1000 * 1000},
            "preset": None,
            "design": None,
            "speed": None,
            "tag_groups": _TAG_GROUPS_ALL,
            "prompt_target": "assistant",
            "optimize_text_preview": False,
            "stream": False,
        },
    },
    "wan": {
        "provider": "wan",
        "label": "",
        "agent_hint": "该模型未登记能力，按百炼 audio-generation 最宽松口径执行；只传 text 与 speed，音色描述与参考音频写在 text 里；上游报错以实际返回为准。",
        "caps": {


            "ref": {"mode": "optional", "formats": [], "maxBytes": 10 * 1000 * 1000, "maxRefs": 3},
            "preset": None,
            "design": None,
            "speed": {"options": _speed_options(_WAN_SPEED_VALUES)},
            "tag_groups": (),
            "prompt_target": "assistant",
            "optimize_text_preview": False,
            "stream": False,
        },
    },
    "comfyui": {
        "provider": "comfyui",
        "label": "",
        "agent_hint": "自建 ComfyUI · Qwen3-TTS 未登记模型，按预置音色能力兜底；上游报错以实际返回为准。",
        "caps": {
            "ref": {"mode": "none", "formats": [], "maxBytes": 0},
            "preset": {"mode": "list", "voices": list(_COMFYUI_TTS_SPEAKERS), "default": "Vivian"},
            "design": None,
            "speed": None,
            "tag_groups": (),
            "prompt_target": "assistant",
            "optimize_text_preview": False,
            "stream": False,
        },
    },
}


def model_entry(model_id, provider):
    
    mid = str(model_id or "").strip()
    ent = TTS_MODELS.get(mid)
    if ent:
        return {"provider": ent["provider"], "label": ent.get("label") or mid,
                "caps": ent["caps"], "agent_hint": ent.get("agent_hint") or "",
                "registered": True}
    d = PROVIDER_DEFAULT_CAPS.get(str(provider or "").strip().lower()) \
        or PROVIDER_DEFAULT_CAPS[TTS_BASE_PROVIDER]
    return {"provider": d["provider"], "label": mid, "caps": d["caps"],
            "agent_hint": d.get("agent_hint") or "", "registered": False}





PARAM_CAP = {
    "speed": "speed",
    "voice_desc": "design",
    "preset_voice": "preset",
    "audio_url": "ref",
    "audio_urls": "ref",
}



NON_PARAM_CAPS = frozenset({"tag_groups", "prompt_target", "optimize_text_preview", "stream",
                            "enroll"})


def param_cap_map():
    
    return dict(PARAM_CAP)


def caps_for(model_id, provider):
    
    return model_entry(model_id, provider)["caps"]


def agent_hint_for(model_id, provider):
    
    return model_entry(model_id, provider)["agent_hint"]


def provider_of(model_id, default=""):
    
    mid = str(model_id or "").strip()
    ent = TTS_MODELS.get(mid)
    if ent:
        return ent.get("provider") or ""
    if mid:
        try:
            from . import tts_provider as _tp
        except ImportError:
            _tp = None
        if _tp is not None:
            for p in TTS_PROVIDER_ORDER:
                try:
                    if mid in (_tp.models(p) or []):
                        return p
                except Exception:
                    continue
    return str(default or "")


def model_label(model_id, provider):
    
    ent = TTS_MODELS.get(str(model_id or "").strip())
    return (ent.get("label") or "") if ent else ""


def tags_for(model_id, provider):
    
    allow = tuple(caps_for(model_id, provider).get("tag_groups") or ())
    return [{"key": g["key"], "label": g["label"], "bracket": g["bracket"],
             "tags": list(g["tags"])}
            for g in TAG_GROUPS if g["key"] in allow]


def all_tag_groups():
    
    return [{"key": g["key"], "label": g["label"], "bracket": g["bracket"],
             "tags": list(g["tags"])}
            for g in TAG_GROUPS]














TAG_GROUPS = (
    {"key": "emotion", "label": "基础情绪", "bracket": "()",
     "tags": ["开心", "悲伤", "愤怒", "恐惧", "惊讶", "兴奋", "委屈", "平静", "冷漠"]},
    {"key": "emotion_plus", "label": "复合情绪", "bracket": "()",
     "tags": ["怅然", "欣慰", "无奈", "愧疚", "释然", "嫉妒", "厌倦", "忐忑", "动情"]},
    {"key": "tone", "label": "整体语调", "bracket": "()",
     "tags": ["温柔", "高冷", "活泼", "严肃", "慵懒", "俏皮", "深沉", "干练", "凌厉"]},
    {"key": "timbre", "label": "音色定位", "bracket": "()",
     "tags": ["磁性", "醇厚", "清亮", "空灵", "稚嫩", "苍老", "甜美", "沙哑", "醇雅"]},
    {"key": "persona", "label": "人设腔调", "bracket": "()",
     "tags": ["夹子音", "御姐音", "正太音", "大叔音", "台湾腔"]},
    {"key": "dialect", "label": "方言", "bracket": "()",
     "tags": ["东北话", "四川话", "河南话", "粤语"]},
    {"key": "role", "label": "角色扮演", "bracket": "()",
     "tags": ["孙悟空", "林黛玉"]},





    {"key": "sing", "label": "唱歌", "bracket": "()",
     "tags": ["唱歌"]},



    {"key": "pace", "label": "语速与节奏", "bracket": "[]",
     "tags": ["吸气", "深呼吸", "叹气", "长叹一口气", "喘息", "屏息", "语速加快", "语速放慢"]},
    {"key": "state", "label": "情绪状态", "bracket": "[]",
     "tags": ["紧张", "害怕", "激动", "疲惫", "委屈", "撒娇", "心虚", "震惊", "不耐烦"]},
    {"key": "voice", "label": "语音特征", "bracket": "[]",
     "tags": ["颤抖", "声音颤抖", "变调", "破音", "鼻音", "气声", "沙哑"]},
    {"key": "cry", "label": "哭笑表达", "bracket": "[]",
     "tags": ["笑", "轻笑", "大笑", "冷笑", "抽泣", "呜咽", "哽咽", "嚎啕大哭"]},
)
