"""把 :mod:`epitoperank.peptide.software_catalog` 渲染成三语 Markdown 清单。

单一事实源原则：清单内容只维护在 ``software_catalog.py``，本脚本只负责排版。
简体与英文由目录里的 ``note_zh`` / ``note_en`` 直接生成；繁体由前端同款
OpenCC（``interface/opencc-cn2t.js``，经 Node 调用）转换，保证与 Web UI 的
用字一致，不手工维护第三份文案。

用法::

    python scripts/render_software_catalog.py            # 写 docs/SOFTWARE_CATALOG*.md
    python scripts/render_software_catalog.py --check    # 只校验文件是否已是最新
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _load_catalog():
    """加载软件目录模块。

    正常的 ``from epitoperank.peptide import software_catalog`` 会连带导入
    ``peptide/__init__``（requests / numpy / pandas）。文档渲染只需要纯标准库的
    目录数据，因此在依赖不全的机器上退回按文件路径加载，保证清单随时可再生成。
    """
    try:
        from epitoperank.peptide import software_catalog as module
        return module
    except ModuleNotFoundError:
        import importlib.util

        path = ROOT / "epitoperank" / "peptide" / "software_catalog.py"
        spec = importlib.util.spec_from_file_location("software_catalog", path)
        if spec is None or spec.loader is None:
            raise
        module = importlib.util.module_from_spec(spec)
        # dataclass 需要模块已登记在 sys.modules，否则解析注解时会拿到 None。
        sys.modules.setdefault("software_catalog", module)
        spec.loader.exec_module(module)
        return module


catalog = _load_catalog()

DOCS = ROOT / "docs"
OPENCC_JS = ROOT / "epitoperank" / "interface" / "opencc-cn2t.js"

#: 选型分批建议——属于"怎么排期"的判断，不写进数据模型。
BATCHES: dict[str, list[str]] = {
    "zh": [
        "**第一批（MVP，先跑通端到端）**：netmhcpan、mhcflurry、bigmhc_el、bigmhc_im、netchop、pvacseq",
        "**第二批（补全流程证据链）**：netctlpan、netmhcstabpan、mixmhcpred、prime、mhcnuggets、neofox",
        "**第三批（对照与验证臂）**：deepimmuno、iedb_immunogenicity、hlathena、antigen_garnish、neopredpipe、iris、nettcr、mhcquant2",
    ],
    "en": [
        "**Wave 1 (MVP, end-to-end first)**: netmhcpan, mhcflurry, bigmhc_el, bigmhc_im, netchop, pvacseq",
        "**Wave 2 (complete the evidence chain)**: netctlpan, netmhcstabpan, mixmhcpred, prime, mhcnuggets, neofox",
        "**Wave 3 (comparators and validation)**: deepimmuno, iedb_immunogenicity, hlathena, antigen_garnish, neopredpipe, iris, nettcr, mhcquant2",
    ],
}

TEXT: dict[str, dict[str, str]] = {
    "zh": {
        "title": "新抗原分析软件清单（可对外服务版）",
        "intro": (
            "本清单覆盖新抗原分析的完整链路：蛋白酶体切割 → TAP 转运 → HLA 呈递 → "
            "结合亲和力 → 复合物稳定性 → 免疫原性/TCR 识别 → 端到端流程 → 实验验证。"
            "核心 20 个软件用于对外服务的完整性承诺；备选池不计入数量，仅在选型替换时启用。"
        ),
        "howto": (
            "清单的唯一事实源是 `epitoperank/peptide/software_catalog.py`，本文件由 "
            "`scripts/render_software_catalog.py` 生成。修改软件条目请改代码后重新生成，"
            "不要直接编辑 Markdown。"
        ),
        "summary": "一、环节覆盖总览",
        "detail": "二、逐环节清单",
        "deploy": "三、部署与许可风险",
        "reserve": "四、备选扩展池",
        "custom": "五、自研软件接入位（张英海团队）",
        "decide": "六、需要拍板的事项",
        "batch": "七、选型分批建议",
        "col_stage": "环节",
        "col_count": "核心条数",
        "col_names": "软件",
        "total_line": "核心 **{core}** 条（对外服务承诺），备选 **{reserve}** 条（不计入核心数量）；许可待核对 **{pending}** 条。",
        "h_name": "软件",
        "h_ver": "版本",
        "h_mhc": "MHC",
        "h_runtime": "运行形态",
        "h_license": "许可",
        "h_status": "接入状态",
        "h_note": "在本平台中的角色",
        "license_pending": "许可**待核对**",
        "license_verified": "许可已核对",
        "status_builtin": "已内置",
        "status_planned": "待接入",
        "status_reserved": "预留",
        "deploy_notes": [
            "**DTU 系（NetMHCpan / NetChop / NetCTLpan / NetMHCstabpan）不可再分发**：镜像里不能打包二进制，"
            "部署时由使用方挂载自有安装目录，环境变量指向可执行文件；商用需单独向 `health-software@dtu.dk` 申请。",
            "**pip 类（MHCflurry / BigMHC / DeepImmuno / MHCnuggets）可入镜像**，但 BigMHC 仓库约 5 GB，"
            "需只保留 `models/` 与 `src/`，避免镜像膨胀。",
            "**网页/API 类（IEDB、HLAthena）**依赖外部网络与限速，必须在编排层加重试与缓存，否则批量任务会被限流中断。",
            "**R 与 Nextflow 类（antigen.garnish、NeoPredPipe、MHCquant2）**建议独立容器按需启动，不进入主进程依赖树。",
        ],
        "custom_body": [
            "自研软件与外部软件共用同一接入位，不需要修改上游流程代码：",
            "1. 调用 `register_custom(...)` 注册条目（`key` 唯一、`stage` 取自流程环节枚举），默认状态为 `reserved`，"
            "不进入对外服务承诺；",
            "2. 按 `software_catalog.Adapter` 契约实现 `predict(peptides, alleles)`，返回记录字段与 "
            "`epitoperank/peptide/iedb.py` 保持一致（`peptide`/`allele`/`mhc_class`/`method`/`method_label`/"
            "`score`/`percentile_rank`）；",
            "3. 回归测试通过后调用 `mark_status(key, 'builtin')` 正式纳入服务。",
            "预留槽位建议：`zhang_yinghai_*` 前缀分别占用 `presentation`、`immunogenicity`、`pipeline` 三个环节各一条，"
            "即「自研呈递模型」「自研免疫原性模型」「自研优选流程」，与该团队交付节奏对齐后再落具体名字。",
        ],
        "decide_body": [
            "1. 商用授权：若服务面向医院/企业收费，DTU 系与 PRIME 必须走商业许可，需先确认预算与采购路径。",
            "2. 深度学习推理资源：BigMHC（CPU 可跑）与自研 ESM-2 是否需要 GPU 节点，决定部署形态（单机 vs 推理服务）。",
            "3. 数据许可：HLA Ligand Atlas 与 IEDB 数据的再分发条款，决定正常 HLA 多肽组库能否随服务包一同交付。",
            "4. 对外口径：20 个软件中许可待核对的条目，在对外材料中只能写「已评估」，不能写「已商用授权」。",
        ],
        "footer": "生成时间：{date}｜条目数：核心 {core} + 备选 {reserve}｜待核对许可：{pending} 条",
    },
    "en": {
        "title": "Neoantigen Analysis Software Catalog (service-ready)",
        "intro": (
            "The catalog spans the full neoantigen chain: proteasomal cleavage -> TAP transport -> "
            "HLA presentation -> binding affinity -> complex stability -> immunogenicity/TCR recognition "
            "-> end-to-end pipelines -> experimental validation. The 20 core tools define the service "
            "completeness commitment; the reserve pool does not count toward that number."
        ),
        "howto": (
            "The single source of truth is `epitoperank/peptide/software_catalog.py`; this file is "
            "generated by `scripts/render_software_catalog.py`. Edit the code and regenerate rather "
            "than editing Markdown directly."
        ),
        "summary": "1. Stage coverage overview",
        "detail": "2. Per-stage catalog",
        "deploy": "3. Deployment and licensing risks",
        "reserve": "4. Reserve pool",
        "custom": "5. Slots for in-house software (Zhang Yinghai team)",
        "decide": "6. Decisions required",
        "batch": "7. Suggested rollout waves",
        "col_stage": "Stage",
        "col_count": "Core entries",
        "col_names": "Tools",
        "total_line": "**{core}** core entries (service commitment), **{reserve}** reserve entries (not counted); **{pending}** licenses pending review.",
        "h_name": "Tool",
        "h_ver": "Version",
        "h_mhc": "MHC",
        "h_runtime": "Runtime",
        "h_license": "License",
        "h_status": "Status",
        "h_note": "Role in this platform",
        "license_pending": "license **pending review**",
        "license_verified": "license verified",
        "status_builtin": "built in",
        "status_planned": "planned",
        "status_reserved": "reserved",
        "deploy_notes": [
            "**DTU family (NetMHCpan / NetChop / NetCTLpan / NetMHCstabpan) must not be redistributed**: "
            "images cannot bundle the binaries; mount a user-supplied install and point an env var at the executable. "
            "Commercial use requires a separate license from `health-software@dtu.dk`.",
            "**pip packages (MHCflurry / BigMHC / DeepImmuno / MHCnuggets) can ship in images**, but the BigMHC repo "
            "is about 5 GB, so keep only `models/` and `src/`.",
            "**Web/API tools (IEDB, HLAthena)** depend on external networks and rate limits; the orchestrator needs "
            "retries and caching or batch jobs will be throttled.",
            "**R and Nextflow tools (antigen.garnish, NeoPredPipe, MHCquant2)** should run in separate on-demand "
            "containers, not in the main process dependency tree.",
        ],
        "custom_body": [
            "In-house tools share the same slot as external ones, with no changes to pipeline code:",
            "1. Call `register_custom(...)` (unique `key`, `stage` from the stage enum); the default status is "
            "`reserved` and is not part of the external service commitment;",
            "2. Implement `predict(peptides, alleles)` per the `software_catalog.Adapter` protocol, returning records "
            "shaped like `epitoperank/peptide/iedb.py` (`peptide`/`allele`/`mhc_class`/`method`/`method_label`/"
            "`score`/`percentile_rank`);",
            "3. After regression tests pass, call `mark_status(key, 'builtin')` to include it in the service.",
            "Suggested slots: use the `zhang_yinghai_*` prefix to hold one entry each in `presentation`, "
            "`immunogenicity` and `pipeline`, i.e. the in-house presentation model, immunogenicity model and "
            "prioritization workflow, named once that team's deliverables are fixed.",
        ],
        "decide_body": [
            "1. Commercial licensing: a paid hospital/enterprise service requires commercial licenses for the DTU "
            "family and PRIME; confirm budget and procurement path first.",
            "2. Inference hardware: whether BigMHC (CPU-capable) and the in-house ESM-2 need GPU nodes determines the "
            "deployment shape (single host vs inference service).",
            "3. Data licensing: redistribution terms of HLA Ligand Atlas and IEDB data decide whether the normal "
            "immunopeptidome library can ship with the service package.",
            "4. External wording: entries with unverified licenses may only be described as \"evaluated\", never as "
            "\"commercially licensed\".",
        ],
        "footer": "Generated {date} | entries: {core} core + {reserve} reserve | licenses pending review: {pending}",
    },
}


def to_traditional(text: str) -> str:
    """调用前端同款 OpenCC 做 cn→t 转换（一次批量，避免逐行起进程）。"""
    return _convert_batch([text])[0]


def _convert_batch(lines: list[str]) -> list[str]:
    """批量繁简转换：把待转文本打包成 JSON 交给 Node，失败时抛错而不是静默降级。"""
    node = _node_binary()
    if node is None or not OPENCC_JS.exists():
        raise RuntimeError("未找到 Node 或 opencc-cn2t.js，无法生成繁体版本")
    payload = json.dumps(lines, ensure_ascii=False)
    script = (
        "const O=require(process.argv[1]);"
        "const c=O.Converter({from:'cn',to:'t'});"
        "const arr=JSON.parse(process.argv[2]);"
        "process.stdout.write(JSON.stringify(arr.map(s=>c(s))));"
    )
    result = subprocess.run(
        [node, "-e", script, str(OPENCC_JS), payload],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    return json.loads(result.stdout)


def _node_binary() -> str | None:
    """定位 Node：优先 PATH，其次 WorkBuddy 自带发行版。"""
    import shutil

    found = shutil.which("node")
    if found:
        return found
    candidates = sorted(
        (Path.home() / ".workbuddy" / "binaries" / "node" / "versions").glob("*/node.exe"),
        reverse=True,
    )
    return str(candidates[0]) if candidates else None


def _license_cell(entry, lang: str) -> str:
    """许可列：中文用条目原文（信息更全），英文用规范标签，均附核对状态。"""
    if lang == "en":
        flag = "license verified" if entry.license_status == "verified" else "license **pending review**"
        return f"{catalog.license_label(entry, 'en')} ({flag})"
    flag = "许可已核对" if entry.license_status == "verified" else "许可**待核对**"
    return f"{entry.license}（{flag}）"


def _status_cell(entry: catalog.SoftwareEntry) -> str:
    """接入状态中文标签（英文版会由转换前的文案替换处理）。"""
    return {
        catalog.STATUS_BUILTIN: "已内置",
        catalog.STATUS_PLANNED: "待接入",
        catalog.STATUS_RESERVED: "预留",
    }.get(entry.status, entry.status)


def _runtime_cell(entry: catalog.SoftwareEntry, lang: str) -> str:
    """运行形态列：把内部枚举翻成可读文案。"""
    mapping_zh = {
        "binary": "命令行二进制",
        "python-package": "Python 包",
        "container": "容器流程",
        "web-api": "网页/API",
        "source": "源码脚本",
        "self-developed": "自研适配器",
    }
    mapping_en = {
        "binary": "CLI binary",
        "python-package": "Python package",
        "container": "Container workflow",
        "web-api": "Web/API",
        "source": "Source scripts",
        "self-developed": "In-house adapter",
    }
    return (mapping_zh if lang != "en" else mapping_en).get(entry.runtime, entry.runtime)


def render(lang: str, *, today: str | None = None) -> str:
    """渲染单一语言版本的 Markdown 全文。"""
    key = "zh" if lang != "en" else "en"
    t = TEXT[key]
    entries = catalog.all_entries(include_reserve=False)
    grouped = catalog.by_stage()
    summary = catalog.coverage()
    pending = summary["license_pending"]

    lines: list[str] = [f"# {t['title']}", ""]
    lines += [t["intro"], ""]
    lines += [f"> {t['howto']}", ""]

    # 一、总览
    lines += [f"## {t['summary']}", ""]
    lines += [f"| {t['col_stage']} | {t['col_count']} | {t['col_names']} |", "|---|---:|---|"]
    for stage in catalog.STAGE_ORDER:
        items = grouped[stage]
        names = "、".join(item.name for item in items) if lang != "en" else ", ".join(item.name for item in items)
        label = catalog.STAGE_LABELS[stage]["zh" if lang != "en" else "en"]
        lines.append(f"| {label} | {len(items)} | {names} |")
    lines += ["", t["total_line"].format(
        core=summary["core_total"],
        reserve=len(catalog.RESERVE_POOL),
        pending=len(pending),
    ), ""]

    # 二、逐环节明细
    lines += [f"## {t['detail']}", ""]
    for stage in catalog.STAGE_ORDER:
        items = grouped[stage]
        if not items:
            continue
        label = catalog.STAGE_LABELS[stage]["zh" if lang != "en" else "en"]
        lines += [f"### {label}", ""]
        lines += [f"| {t['h_name']} | {t['h_ver']} | {t['h_mhc']} | {t['h_runtime']} | {t['h_license']} | {t['h_status']} | {t['h_note']} |",
                  "|---|---|---|---|---|---|---|"]
        for item in items:
            note = item.note_zh if lang != "en" else item.note_en
            mhc = "/".join(f"class {cls}" for cls in item.mhc_class) if lang == "en" else "/".join(f"{cls} 类" for cls in item.mhc_class)
            link = f"[{item.name}]({item.url})" if item.url else item.name
            status = _status_cell(item) if lang != "en" else {
                catalog.STATUS_BUILTIN: "built in",
                catalog.STATUS_PLANNED: "planned",
                catalog.STATUS_RESERVED: "reserved",
            }.get(item.status, item.status)
            lines.append(
                f"| {link} | {item.version} | {mhc} | {_runtime_cell(item, lang)} | "
                f"{_license_cell(item, lang)} | {status} | {note} |"
            )
        lines += ["", ]
        install_lbl = "Install / CLI: " if lang == "en" else "安装/调用："
        cite_lbl = "Citation: " if lang == "en" else "文献："
        for item in items:
            lines.append(f"- **{item.name}** {install_lbl}`{item.install}`")
            lines.append(f"  - {cite_lbl}{item.citation}")
        lines.append("")

    # 三、部署与许可
    lines += [f"## {t['deploy']}", ""]
    lines += [f"- {note}" for note in t["deploy_notes"]]
    lines.append("")

    # 四、备选池
    lines += [f"## {t['reserve']}", ""]
    lines += [f"| {t['h_name']} | {t['h_ver']} | {t['h_runtime']} | {t['h_license']} | {t['h_note']} |", "|---|---|---|---|---|"]
    for item in catalog.RESERVE_POOL:
        note = item.note_zh if lang != "en" else item.note_en
        link = f"[{item.name}]({item.url})" if item.url else item.name
        lines.append(f"| {link} | {item.version} | {_runtime_cell(item, lang)} | {_license_cell(item, lang)} | {note} |")
    lines.append("")

    # 五、自研接入位
    lines += [f"## {t['custom']}", ""]
    lines += [f"- {body}" for body in t["custom_body"]]
    lines.append("")

    # 六、待拍板
    lines += [f"## {t['decide']}", ""]
    lines += [f"- {body}" for body in t["decide_body"]]
    lines.append("")

    # 七、分批
    lines += [f"## {t['batch']}", ""]
    lines += [f"- {body}" for body in BATCHES[key]]
    lines.append("")

    lines += ["---", "", t["footer"].format(
        date=today or date.today().isoformat(),
        core=summary["core_total"],
        reserve=len(catalog.RESERVE_POOL),
        pending=len(pending),
    ), ""]
    return "\n".join(line for line in lines if line is not None)


def _split_for_translation(text: str) -> list[str]:
    """按行拆开便于批量转换（保持空行以便还原）。"""
    return text.split("\n")


def render_all(today: str | None = None) -> dict[str, str]:
    """生成三语内容：简体直接渲染，英文直接渲染，繁体由简体批量转换。"""
    zh = render("zh", today=today)
    en = render("en", today=today)
    converted = _convert_batch(_split_for_translation(zh))
    return {"zh": zh, "zh-TW": "\n".join(converted), "en": en}


TARGETS = {
    "zh": DOCS / "SOFTWARE_CATALOG.md",
    "zh-TW": DOCS / "SOFTWARE_CATALOG.zh-TW.md",
    "en": DOCS / "SOFTWARE_CATALOG.en.md",
}
# 中文维护说明：程序入口 main；输入参数：argv；具体约束见函数体及原有文档。
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="渲染新抗原软件清单元数据为三语 Markdown")
    parser.add_argument("--check", action="store_true", help="只检查文件是否已是最新，不写盘")
    args = parser.parse_args(argv)

    catalog.assert_catalog_sane()
    payloads = render_all()
    stale = [
        str(TARGETS[lang].relative_to(ROOT))
        for lang, body in payloads.items()
        if not TARGETS[lang].exists() or TARGETS[lang].read_text(encoding="utf-8") != body
    ]
    if args.check:
        if stale:
            print("需要重新生成: " + ", ".join(stale))
            return 1
        print("清单已是最新")
        return 0

    DOCS.mkdir(parents=True, exist_ok=True)
    for lang, body in payloads.items():
        TARGETS[lang].write_text(body, encoding="utf-8", newline="\n")
    print("已生成: " + ", ".join(str(path.relative_to(ROOT)) for path in TARGETS.values()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
