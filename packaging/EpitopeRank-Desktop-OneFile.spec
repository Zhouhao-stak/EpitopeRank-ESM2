# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller onefile spec for EpitopeRank-Desktop-ESM2.exe (windowed, no console)."""

from PyInstaller.utils.hooks import collect_data_files, collect_submodules
from PyInstaller.building.splash import Splash
import os

HERE = SPECPATH
ROOT = os.path.dirname(HERE)

_OPTIONAL_DATAS = [
    (os.path.join(ROOT, "config"), "config"),
    (os.path.join(ROOT, ".env.example"), "."),
    (os.path.join(ROOT, "THIRD_PARTY_NOTICES.md"), "."),
    (os.path.join(ROOT, "epitoperank", "interface", "opencc-cn2t.js"), "epitoperank/interface"),
    (os.path.join(ROOT, "epitoperank", "interface", "logo.png"), "epitoperank/interface"),
    (os.path.join(ROOT, "epitoperank", "interface", "OPENCC-JS-LICENSE.txt"), "epitoperank/interface"),
    (os.path.join(ROOT, "epitoperank", "interface", "OPENCC-DATA-LICENSE.txt"), "epitoperank/interface"),
    (os.path.join(ROOT, "epitoperank", "interface", "OPENCC-NOTICE.txt"), "epitoperank/interface"),
    (os.path.join(ROOT, "epitoperank", "peptide", "reference"), "epitoperank/peptide/reference"),
]
datas = [(src, dst) for src, dst in _OPTIONAL_DATAS if os.path.exists(src)]
datas += collect_data_files("matplotlib")
datas += collect_data_files("reportlab")

hiddenimports = []
for package in (
    "epitoperank",
    "autogen_agentchat",
    "autogen_agentchat.agents",
    "autogen_agentchat.teams",
    "autogen_core",
    "autogen_core.models",
    "autogen_ext",
    "autogen_ext.models",
    "autogen_ext.models.openai",
    "httpx",
    "httpcore",
    "jiter",
    "distro",
    "sniffio",
    "pymed",
    "uvicorn",
    "fastapi",
    "starlette",
    "python_multipart",
    "webview",
    "webview.platforms.winforms",
    "webview.platforms.edgechromium",
    "requests",
):
    try:
        hiddenimports += collect_submodules(package)
    except Exception:
        hiddenimports.append(package)

# 按需收集 openai 核心客户端与 chat/models 资源，避免 collect_submodules("openai")
# 拉入 1,800+ 未使用的 realtime/audio/video/cli 子模块。
hiddenimports += [
    "openai",
    "openai.resources",
    "openai.resources.chat",
    "openai.resources.chat.completions",
    "openai.resources.models",
    "openai.types.chat",
    "openai.lib._parsing",
    "openai.lib._parsing._completions",
    "matplotlib.backends.backend_agg",
    "matplotlib.backends.backend_svg",
    "matplotlib.backends.backend_pdf",
    "matplotlib.backends.backend_ps",
    "reportlab",
    "yaml",
    "httptools",
    "watchfiles",
    "websockets",
    "click",
    "dotenv",
    "multipart",
    "email",
    "mimetypes",
    "scipy",
    "scipy.stats",
    "openpyxl",
    "xlrd",
    "epitoperank.report",
    "epitoperank.report.generator",
    "epitoperank.splicing.orf_builder",
    "epitoperank.peptide.binding_tiers",
    "epitoperank.peptide.esm2_client",
    "epitoperank.web_fetch",
]

excludes = [
    "streamlit",
    "pytest",
    "pandas",
    "seaborn",
    "plotly",
    "sqlalchemy",
    "PyQt5",
    "PySide2",
    "IPython",
    "notebook",
    "playwright",
    "pyee",
    # 深度学习 / 数据科学的重型依赖：本项目只用 numpy/scipy/matplotlib，
    # 这些包会顺着可选依赖链被拉进来，单个 torch 就让产物涨到 300 MB 量级。
    # CI 环境本来就没有它们；显式排除可让本地与 CI 打出的体积保持一致。
    "torch",
    "torchvision",
    "torchaudio",
    "pyarrow",
    "networkx",
    "sklearn",
    "scikit_learn",
    "tensorflow",
    "jax",
    "jaxlib",
    "numba",
    "llvmlite",
    "sympy",
    "transformers",
    "datasets",
    "accelerate",
    "cv2",
    "cupy",
    "line_profiler",
    "ipykernel",
    "jupyter",
    "jupyter_client",
    "jupyter_core",
    # 全仓 0 引用的膨胀依赖（经可选依赖链或 hook 传递拉入）
    "botocore",
    "boto3",
    "s3transfer",
    "gevent",
    "greenlet",
    "lxml",
    "gseapy",
    "sounddevice",
    "_sounddevice_data",
]

block_cipher = None

a = Analysis(
    [os.path.join(ROOT, "desktop_ui.py")],
    pathex=[ROOT],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[os.path.join(HERE, "rthook_runtime.py")],
    excludes=excludes,
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

_DROP_PREFIXES = (
    "playwright",
    "pyee",
    "botocore",
    "boto3",
    "s3transfer",
    "gevent",
    "greenlet",
    "lxml",
    "gseapy",
    "sounddevice",
    "_sounddevice_data",
)
# 中文维护说明：处理 _drop；输入参数：entries；具体约束见函数体及原有文档。
def _drop(entries):
    return [
        entry
        for entry in entries
        if not any(
            str(entry[0]).replace("\\", "/").lower() == p
            or str(entry[0]).replace("\\", "/").lower().startswith(p + "/")
            for p in _DROP_PREFIXES
        )
    ]


_FONT_KEEP_EXACT = {
    "dejavusans.ttf", "dejavusans-bold.ttf", "dejavusans-oblique.ttf",
    "dejavusans-boldoblique.ttf", "dejavusansdisplay.ttf",
    "dejavusansmono.ttf", "dejavusansmono-bold.ttf",
}
# 中文维护说明：处理 _keep_bundled_font；输入参数：name；具体约束见函数体及原有文档。
def _keep_bundled_font(name):
    lowered = name.replace("\\", "/").lower()
    normalized = "/" + lowered.lstrip("/")
    if "/mpl-data/fonts/" not in normalized and "/reportlab/fonts/" not in normalized:
        return True
    base = lowered.rsplit("/", 1)[-1]
    if "/reportlab/fonts/" in normalized:
        return base.endswith(".afm") or base.endswith(".txt")
    if base.startswith("license") or base.endswith((".afm", ".txt", ".map")):
        return True
    if base in _FONT_KEEP_EXACT:
        return True
    return base.startswith("dejavu") and base.endswith(".ttf")


_DROP_BINARY_HINTS = ("_avif", "_highspy")


def _drop_binaries(entries):
    """去掉与功能无关的大体积原生扩展：PIL 的 AVIF 解码（7 MB）与 scipy 的
    HiGHS 线性规划求解器（6 MB）。本项目只用到 PNG/PDF/SVG 出图与 scipy.stats。"""
    kept = []
    for entry in entries:
        name = str(entry[0]).replace("\\", "/").lower()
        base = name.rsplit("/", 1)[-1]
        if any(hint in name or hint in base for hint in _DROP_BINARY_HINTS):
            continue
        kept.append(entry)
    return kept


a.binaries = _drop_binaries(_drop(a.binaries))
a.datas = _drop(a.datas)
a.datas = [e for e in a.datas if _keep_bundled_font(str(e[0]))]

splash = Splash(
    os.path.join(HERE, "splash.png"),
    binaries=a.binaries,
    datas=a.datas,
    text_pos=None,
    always_on_top=True,
)

exe = EXE(
    pyz,
    a.scripts,
    splash,
    splash.binaries,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="EpitopeRank-Desktop-ESM2",
    icon=os.path.join(HERE, "icon.ico"),
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
