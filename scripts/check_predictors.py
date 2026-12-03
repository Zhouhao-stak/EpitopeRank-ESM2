"""新抗原预测器体检：逐条探测 20 个核心软件在本机是否可用。

不联网、不安装、不改配置——只回答"现在这台机器上，哪些能跑、缺什么、下一步做什么"。

用法::

    python scripts/check_predictors.py            # 人类可读表格
    python scripts/check_predictors.py --json     # 机器可读
    python scripts/check_predictors.py --stage immunogenicity
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _load_catalog():
    """加载软件目录（依赖不全时按文件路径加载，与本目录其它脚本一致）。"""
    try:
        from epitoperank.peptide import software_catalog as module

        return module
    except ModuleNotFoundError:
        import importlib.util as ilu

        path = ROOT / "epitoperank" / "peptide" / "software_catalog.py"
        spec = ilu.spec_from_file_location("software_catalog", path)
        module = ilu.module_from_spec(spec)
        sys.modules.setdefault("software_catalog", module)
        spec.loader.exec_module(module)
        return module


catalog = _load_catalog()

#: 需要先加载的配置文件（与运行时一致：项目根 .env 优先，dist/.env 兜底）。
ENV_FILES = (ROOT / ".env", ROOT / "dist" / ".env")


def load_env_files() -> list[str]:
    """把 .env 里的键读进 os.environ（不覆盖已有变量）。

    体检必须看到与运行时一致的配置：不加载 .env 会把"已配置的云端服务"
    误报成未配置——之前就踩过这个坑。
    """
    loaded: list[str] = []
    for path in ENV_FILES:
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        for raw in text.splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and value:
                os.environ.setdefault(key, value)
        loaded.append(str(path))
    return loaded


#: 已核实的本机探测方式：key -> (类型, 候选值...)。
#: "ip" = 可导入的 Python 模块；"bin" = PATH 上的可执行文件；"env" = 环境变量；
#: "docker" = 容器运行时；"manual" = 只能人工申请/网页使用。
DETECTORS: dict[str, tuple[str, tuple[str, ...]]] = {
    "netchop": ("bin", ("netchop", "NetChop")),
    "netctlpan": ("bin", ("netctlpan", "NetCTLpan")),
    "netmhcpan": ("bin", ("netMHCpan", "netMHCpan-4.2", "netmhcpan", "netMHCpan-4.1")),
    "mhcflurry": ("ip", ("mhcflurry",)),
    "bigmhc_el": ("env", ("EPITOPERANK_ESM2_URL",)),
    "bigmhc_im": ("env", ("EPITOPERANK_ESM2_URL",)),
    "mixmhcpred": ("bin", ("MixMHCpred",)),
    "prime": ("bin", ("PRIME",)),
    "deepimmuno": ("ip", ("deepimmuno",)),
    "iedb_immunogenicity": ("manual", ()),
    "netmhcstabpan": ("bin", ("netMHCstabpan", "netMHCstabpan-1.0")),
    "mhcnuggets": ("ip", ("mhcnuggets",)),
    "hlathena": ("manual", ()),
    "nettcr": ("ip", ("nettcr",)),
    "pvacseq": ("bin", ("pvacseq",)),
    "antigen_garnish": ("bin", ("Rscript",)),
    "neofox": ("bin", ("neofox",)),
    "neopredpipe": ("bin", ("NeoPredPipe.py",)),
    "iris": ("bin", ("IRIS",)),
    "mhcquant2": ("docker", ("docker",)),
    "netmhciipan": ("bin", ("netMHCIIpan", "netMHCIIpan-4.3")),
    "mopepgen": ("bin", ("mopepgen",)),
    "neofuse": ("bin", ("nextflow",)),
    "epitopeprediction": ("bin", ("nextflow",)),
}

#: IEDB 通道：平台默认走云端，能联网即可用，不要求本机二进制。
IEDB_BACKED = {"netmhcpan", "iedb_immunogenicity"}
def _has_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False
# 中文维护说明：查找 _find_binary；输入参数：candidates；具体约束见函数体及原有文档。
def _find_binary(candidates: tuple[str, ...]) -> str:
    for name in candidates:
        found = shutil.which(name)
        if found:
            return found
    return ""


def probe(entry) -> dict[str, object]:
    """探测单条软件，返回状态与证据。"""
    kind, candidates = DETECTORS.get(entry.key, ("manual", ()))
    status = "missing"
    evidence = ""
    if kind == "ip":
        hit = [name for name in candidates if _has_module(name)]
        if hit:
            status, evidence = "ready", f"python 包 {hit[0]} 可导入"
        else:
            evidence = f"未安装 python 包 {candidates[0] if candidates else '?'}"
    elif kind == "bin":
        path = _find_binary(candidates)
        if path:
            status, evidence = "ready", path
        else:
            evidence = f"PATH 上没有 {candidates[0] if candidates else '?'}"
    elif kind == "env":
        for name in candidates:
            value = os.getenv(name, "").strip()
            if value:
                # 通过远端推理服务工作，标成"云端可用"而不是"本机可用"
                status, evidence = "cloud", f"经云端服务 {value}"
                break
        else:
            evidence = f"未设置 {candidates[0] if candidates else '?'}（推理服务未配置）"
    elif kind == "docker":
        path = _find_binary(candidates)
        status, evidence = ("ready", path) if path else ("missing", "未安装容器运行时")
    else:
        status = "manual"
        evidence = "需网页提交或向上游申请，无法本地探测"

    # IEDB 云端通道：本机没有二进制也算可用，但要标明"依赖联网"。
    if status == "missing" and entry.key in IEDB_BACKED:
        status = "cloud"
        evidence = "走 IEDB 云端 API（需联网，无需本地安装）"

    # 远程网关已配置：优先显示"云端可用"，不再误报成本地未安装。
    if status != "ready":
        remote_url = ""
        raw = os.getenv("EPITOPERANK_REMOTE_PREDICTORS", "").strip()
        if raw:
            try:
                parsed = json.loads(raw)
                spec = parsed.get(entry.key) if isinstance(parsed, dict) else None
                if isinstance(spec, dict):
                    remote_url = str(spec.get("url") or "")
                elif isinstance(spec, str):
                    remote_url = spec
            except (ValueError, TypeError):
                pass
        if not remote_url:
            suffix = entry.key.upper().replace("-", "_").replace(".", "_")
            remote_url = os.getenv(f"EPITOPERANK_REMOTE_{suffix}_URL", "").strip()
        if remote_url:
            status = "cloud"
            evidence = f"经云端网关 {remote_url}"
    return {
        "key": entry.key,
        "name": entry.name,
        "stage": entry.stage,
        "stage_zh": entry.stage_label_zh,
        "status": status,
        "evidence": evidence,
        "install": entry.install,
        "license": catalog.license_label(entry, "zh"),
        "license_status": entry.license_status,
    }
# 中文维护说明：收集 collect；输入参数：无显式参数；具体约束见函数体及原有文档。
def collect() -> list[dict[str, object]]:
    rows = [probe(entry) for entry in catalog.all_entries(include_reserve=False)]
    order = {stage: i for i, stage in enumerate(catalog.STAGE_ORDER)}
    rows.sort(key=lambda row: (order[row["stage"]], str(row["name"])))
    return rows


STATUS_LABEL = {
    "ready": "本机可用",
    "cloud": "云端可用",
    "manual": "需申请/网页",
    "missing": "未配置",
}
def render_text(rows: list[dict[str, object]]) -> str:
    lines = ["新抗原预测器体检（本机）", ""]
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    summary = "，".join(f"{STATUS_LABEL.get(k, k)} {v}" for k, v in counts.items())
    lines.append(f"共 {len(rows)} 个核心软件：{summary}")
    lines.append("")
    current = ""
    for row in rows:
        if row["stage_zh"] != current:
            current = str(row["stage_zh"])
            lines.append(f"[{current}]")
        mark = {"ready": "本机", "cloud": "云端", "manual": "申请", "missing": "缺  "}[str(row["status"])]
        lines.append(f"  {mark} {row['name']:<32} {row['evidence']}")
        if row["status"] in {"missing", "manual"}:
            lines.append(f"       下一步: {row['install']}")
    return "\n".join(lines)
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="探测新抗原预测器在本机的可用状态")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    parser.add_argument("--stage", default="", help="只看某个环节（如 immunogenicity）")
    args = parser.parse_args(argv)

    sources = load_env_files()

    rows = collect()
    if args.stage:
        rows = [row for row in rows if row["stage"] == args.stage]
    if args.json:
        print(json.dumps({"env_files": sources, "predictors": rows}, ensure_ascii=False, indent=1))
    else:
        print(render_text(rows))
        print("")
        print("读取的配置文件: " + (", ".join(sources) if sources else "无（未找到 .env）"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
