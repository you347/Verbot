#!/usr/bin/env python3
"""离线获取唤醒资产（不污染系统 Python、不拉 torch）：

1. Silero VAD ONNX 模型（约 2.3MB）：
   - 优先从 ``silero-vad`` wheel 中只提取 ``silero_vad.onnx`` 到 ``.run/models/silero_vad.onnx``；
   - 运行时 ``app.services.vad.model_path()`` 会优先读取 ``.run/models/silero_vad.onnx``。
2. sherpa-onnx 中文/中英双语 KWS 运行包与预训练模型（仅本地 KWS 模式 / POC 需要）：
   - 从 PyPI JSON 查询当前解释器匹配的 ``sherpa-onnx``（及其依赖 ``sherpa-onnx-core``）wheel，
     解压到 ``.run/kws-vendor/``（不进主 ``requirements.txt`` 强依赖、不改全局 site-packages）；
   - 下载官方预训练 KWS 模型压缩包并解压到 ``.run/kws-models/``。

用法（仓库根目录执行）：
    python scripts/ops/fetch-wake-assets.py --vad
    python scripts/ops/fetch-wake-assets.py --kws
    python scripts/ops/fetch-wake-assets.py --all
"""

from __future__ import annotations

import argparse
import io
import json
import platform
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
RUN_DIR = REPO_ROOT / ".run"
MODELS_DIR = RUN_DIR / "models"
KWS_VENDOR_DIR = RUN_DIR / "kws-vendor"
KWS_MODELS_DIR = RUN_DIR / "kws-models"

UA = "verbot-wake-assets/1.0"


def _http_get(url: str, timeout: float = 120.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def fetch_vad() -> Path:
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    target = MODELS_DIR / "silero_vad.onnx"
    if target.is_file() and target.stat().st_size > 500_000:
        print(f"[VAD] 已存在：{target} ({target.stat().st_size} bytes)")
        return target

    # 钉死 6.2.3：vad.py 按 silero v5 架构实现 64 采样上下文拼接，不能盲目跟 PyPI 最新版
    meta = json.loads(_http_get("https://pypi.org/pypi/silero-vad/6.2.3/json", timeout=30))
    wheel_url = None
    for item in meta.get("urls", []):
        fn = item.get("filename", "")
        if fn.endswith("py3-none-any.whl"):
            wheel_url = item["url"]
            break
    if not wheel_url:
        raise RuntimeError("在 PyPI 上找不到 silero-vad 纯 Python wheel")
    print(f"[VAD] 下载 wheel：{wheel_url}")
    raw = _http_get(wheel_url, timeout=120)
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        member = next(
            (n for n in zf.namelist() if n.endswith("data/silero_vad.onnx")), None
        )
        if not member:
            raise RuntimeError("silero-vad wheel 内未找到 data/silero_vad.onnx")
        target.write_bytes(zf.read(member))
    print(f"[VAD] 已提取：{target} ({target.stat().st_size} bytes)")
    return target


def _wheel_tag_score(filename: str) -> int:
    """给 wheel 文件名打分，挑当前解释器与平台可用的 wheel（排除 abi3 之外的纯 tag 干扰）。"""
    if not filename.endswith(".whl"):
        return -1
    tags = filename[:-4].split("-")[-3:]
    py_tags, abi_tags, plat_tags = tags[0].split("."), tags[1].split("."), tags[2].split(".")
    ver = f"cp{sys.version_info.major}{sys.version_info.minor}"
    score = 0
    if ver in py_tags:
        score += 100
    elif "py3" in py_tags and any(t.startswith("abi3") for t in abi_tags):
        score += 50
    else:
        return -1
    if ver in abi_tags or "abi3" in abi_tags or "none" in abi_tags:
        score += 20
    else:
        return -1
    if "win_amd64" in plat_tags and platform.system() == "Windows":
        score += 30
    elif "any" in plat_tags:
        score += 10
    else:
        return -1
    return score


def _install_package_from_pypi(package: str, target_dir: Path) -> list[str]:
    meta = json.loads(_http_get(f"https://pypi.org/pypi/{package}/json", timeout=30))
    candidates = [
        (sc, item)
        for item in meta.get("urls", [])
        if (sc := _wheel_tag_score(item.get("filename", ""))) > 0
    ]
    candidates.sort(key=lambda pair: pair[0], reverse=True)
    if not candidates:
        raise RuntimeError(f"{package} 没有匹配当前 Python/平台的 wheel")
    best = candidates[0][1]
    print(f"[PKG] 下载 {package} -> {best['filename']}")
    raw = _http_get(best["url"], timeout=300)
    target_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        zf.extractall(target_dir)
    deps = meta["info"].get("requires_dist") or []
    return [d for d in deps if not d.startswith(("torch", "onnxruntime", "numpy"))]


def fetch_kws_package() -> Path:
    # 清理旧的解压残留后重新解压（同版本幂等覆盖）
    KWS_VENDOR_DIR.mkdir(parents=True, exist_ok=True)
    deps = _install_package_from_pypi("sherpa-onnx", KWS_VENDOR_DIR)
    for dep in deps:
        name = dep.split(";")[0].split(">")[0].split("=")[0].split("<")[0].strip()
        if name and name != "sherpa-onnx":
            try:
                _install_package_from_pypi(name, KWS_VENDOR_DIR)
            except Exception as exc:  # noqa: BLE001
                print(f"[PKG] 可选依赖 {name} 跳过：{exc}")
    print(f"[PKG] sherpa-onnx 已就位：{KWS_VENDOR_DIR}")
    return KWS_VENDOR_DIR


DEFAULT_KWS_ARCHIVE = "sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20.tar.bz2"
DEFAULT_KWS_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/kws-models/" + DEFAULT_KWS_ARCHIVE
)


def fetch_kws_model(url: str = DEFAULT_KWS_URL) -> Path:
    KWS_MODELS_DIR.mkdir(parents=True, exist_ok=True)
    archive_name = url.rstrip("/").rsplit("/", 1)[-1]
    expected_dir = archive_name.removesuffix(".tar.bz2")
    model_dir = KWS_MODELS_DIR / expected_dir
    if model_dir.is_dir() and list(model_dir.glob("*.onnx")):
        print(f"[KWS] 模型已存在：{model_dir}")
        return model_dir

    print(f"[KWS] 下载模型压缩包：{url}")
    raw = _http_get(url, timeout=600)
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:bz2") as tf:
        # Python 3.12+ data 过滤器防路径穿越
        try:
            tf.extractall(KWS_MODELS_DIR, filter="data")
        except TypeError:
            tf.extractall(KWS_MODELS_DIR)
    onnx_files = list(KWS_MODELS_DIR.rglob("*.onnx"))
    if not onnx_files:
        raise RuntimeError("解压后未找到 .onnx 模型文件")
    dirs = {p.parent for p in onnx_files}
    model_dir = next((d for d in dirs if d.name == expected_dir), sorted(dirs, key=str)[0])
    print(f"[KWS] 模型已解压：{model_dir}")
    for f in sorted(model_dir.iterdir()):
        print(f"    {f.name} ({f.stat().st_size} bytes)")
    return model_dir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vad", action="store_true", help="仅提取 Silero VAD ONNX")
    parser.add_argument("--kws-pkg", action="store_true", help="仅安装 sherpa-onnx 到 .run/kws-vendor")
    parser.add_argument("--kws-model", action="store_true", help="仅下载 KWS 模型到 .run/kws-models")
    parser.add_argument("--kws", action="store_true", help="下载 sherpa-onnx 包 + KWS 模型")
    parser.add_argument("--all", action="store_true", help="VAD + KWS 全部")
    parser.add_argument("--url", default=DEFAULT_KWS_URL, help="自定义 KWS 模型压缩包 URL")
    args = parser.parse_args(argv)
    if not any([args.vad, args.kws_pkg, args.kws_model, args.kws, args.all]):
        args.vad = True  # 默认只拉最小必需项 VAD

    if args.vad or args.all:
        fetch_vad()
    if args.kws or args.all or args.kws_pkg:
        fetch_kws_package()
    if args.kws or args.all or args.kws_model:
        fetch_kws_model(args.url)
    return 0


if __name__ == "__main__":
    sys.exit(main())
