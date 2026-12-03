"""新抗原分析软件能力目录（capability catalog）与自研接入位。

为什么需要这个模块：对外提供新抗原分析服务，必须先有一张可审计的清单——
每个软件落在流程的哪一环、什么许可、以什么方式运行、怎样接进来。选型拍板
前按这张表裁剪，接入时按 ``Adapter`` 契约实现，避免"先写代码再补文档"。

设计约束：
- 目录是**纯数据**，不含网络与文件 IO，可被 API / 报告 / 文档生成器共用；
- 许可信息带 ``license_status``：``verified`` 表示已核对上游页面，
  ``pending`` 表示尚未核对，**不得**在对外材料中把 pending 当成已确认；
- :data:`SOFTWARE` 里 20 个条目是"可对外服务"的核心集合，
  :data:`RESERVE_POOL` 是同一环节的备选扩展，**不**计入核心数量；
- :func:`register_custom` 为自研软件（张英海团队）预留接入位，
  形态与外部软件完全一致，从而共享同一套编排、审计与报告链路。
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Iterable, Literal, Protocol, Sequence

#: 流程环节，顺序即新抗原分析的自然顺序。
STAGE_ORDER: tuple[str, ...] = (
    "cleavage",        # 蛋白酶体切割
    "tap",             # TAP 转运
    "presentation",    # HLA 呈递（洗脱配体组）
    "binding",         # pMHC 结合亲和力
    "stability",       # pMHC 复合物稳定性
    "immunogenicity",  # 免疫原性 / TCR 识别
    "pipeline",        # 端到端流程与候选优选
    "validation",      # 湿实验 / 质谱验证
)

#: 环节三语文案（繁中由前端 OpenCC 与文档生成器统一转换，此处只存简体与英文）。
STAGE_LABELS: dict[str, dict[str, str]] = {
    "cleavage": {"zh": "蛋白酶体切割", "en": "Proteasomal cleavage"},
    "tap": {"zh": "TAP 转运", "en": "TAP transport"},
    "presentation": {"zh": "HLA 呈递", "en": "HLA presentation"},
    "binding": {"zh": "结合亲和力", "en": "Binding affinity"},
    "stability": {"zh": "复合物稳定性", "en": "Complex stability"},
    "immunogenicity": {"zh": "免疫原性 / TCR 识别", "en": "Immunogenicity / TCR recognition"},
    "pipeline": {"zh": "端到端流程与优选", "en": "End-to-end pipeline"},
    "validation": {"zh": "实验与质谱验证", "en": "Experimental / MS validation"},
}

#: 接入状态。
STATUS_BUILTIN = "builtin"    # 平台已内置或已可调用
STATUS_PLANNED = "planned"    # 已排期，待接入
STATUS_RESERVED = "reserved"  # 预留位（自研软件 / 待拍板）

#: 许可类型：中文条目用 ``license`` 原文描述，英文材料用这里的规范标签，
#: 避免英文文档里混入中文许可说明。
_LICENSE_KINDS: dict[str, str] = {
    "netchop": "dtu",
    "netctlpan": "dtu",
    "netmhcpan": "dtu",
    "netmhcstabpan": "dtu",
    "netmhciipan": "dtu",
    "nettcr": "dtu",
    "bigmhc_el": "jhu-academic",
    "bigmhc_im": "jhu-academic",
    "mhcnuggets": "jhu-academic",
    "mhcflurry": "apache-2.0",
    "mixmhcpred": "academic-commercial",
    "prime": "academic-commercial",
    "iedb_immunogenicity": "iedb",
    "hlathena": "academic-request",
    "pvacseq": "bsd-3",
    "mhcquant2": "bsd-3",
    "neopredpipe": "lgpl-3.0",
    "neofox": "mit",
    "mopepgen": "mit",
    "neofuse": "mit",
    "epitopeprediction": "mit",
}

#: 许可类型的三语文案（繁中由 OpenCC 统一转换）。
LICENSE_LABELS: dict[str, dict[str, str]] = {
    "dtu": {
        "zh": "DTU 学术许可（非商业、单站点、禁止再分发）",
        "en": "DTU academic license (non-commercial, single site, no redistribution)",
    },
    "jhu-academic": {
        "zh": "Academic-NonCommercial (JHU)（严禁商用与随包分发）",
        "en": "Academic-NonCommercial (JHU) (no commercial use or redistribution)",
    },
    "academic-commercial": {
        "zh": "学术免费；商业用途需单独授权",
        "en": "Free for academic use; separate commercial license required",
    },
    "apache-2.0": {"zh": "Apache-2.0", "en": "Apache-2.0"},
    "mit": {"zh": "MIT", "en": "MIT"},
    "bsd-3": {"zh": "BSD-3-Clause", "en": "BSD-3-Clause"},
    "lgpl-3.0": {"zh": "LGPL-3.0", "en": "LGPL-3.0"},
    "iedb": {"zh": "IEDB 公共资源条款（免费）", "en": "IEDB public resource terms (free)"},
    "academic-request": {"zh": "学术使用，需向作者申请", "en": "Academic use, request from authors"},
    "repo": {"zh": "见仓库 LICENSE", "en": "See repository LICENSE"},
}


def license_label(entry: "SoftwareEntry", lang: str = "zh") -> str:
    """返回条目的规范许可标签；未知类型回退到条目原文。"""
    key = "en" if lang == "en" else "zh"
    label = LICENSE_LABELS.get(entry.license_kind, {}).get(key)
    return label or entry.license


@dataclass(frozen=True)
class ComplianceContract:
    """统一适配器合规契约（SG_T3 红线门禁元数据）。"""

    tool_id: str
    license_spdx: str
    redline_tier: Literal[
        "permissive_bundle_ok",
        "gpl_process_isolated",
        "academic_byob_only",
    ]
    execution_isolation: Literal["in_process", "subprocess_cli", "container_mount", "remote_https"]
    allow_bundle_in_repo_or_exe: bool
    allow_commercial_use: bool
    requires_license_ack: bool
    outbound_data_class: Literal[
        "none_local_only",
        "public_gene_or_query",
        "hgr_derivative_peptide_hla_coord",
        "forbidden_raw_or_pii",
    ]
    byob_only: bool = False
    # 中文维护说明：处理 as_dict；输入参数：无显式参数；具体约束见函数体及原有文档。
    def as_dict(self) -> dict[str, object]:
        return {
            "tool_id": self.tool_id,
            "license_spdx": self.license_spdx,
            "redline_tier": self.redline_tier,
            "execution_isolation": self.execution_isolation,
            "allow_bundle_in_repo_or_exe": self.allow_bundle_in_repo_or_exe,
            "allow_commercial_use": self.allow_commercial_use,
            "requires_license_ack": self.requires_license_ack,
            "outbound_data_class": self.outbound_data_class,
            "byob_only": self.byob_only,
        }


_ACADEMIC_BYOB_KINDS: frozenset[str] = frozenset({
    "dtu", "jhu-academic", "academic-commercial", "academic-request",
})
_GPL_KINDS: frozenset[str] = frozenset({"lgpl-3.0", "gpl-3.0", "gpl-2.0"})
_SPDX_BY_KIND: dict[str, str] = {
    "apache-2.0": "Apache-2.0",
    "mit": "MIT",
    "bsd-3": "BSD-3-Clause",
    "lgpl-3.0": "LGPL-3.0-only",
    "dtu": "Academic-NonCommercial (DTU)",
    "jhu-academic": "Academic-NonCommercial (JHU)",
    "academic-commercial": "Academic-NonCommercial",
    "academic-request": "Academic-NonCommercial",
    "iedb": "IEDB-Public-Resource",
}


def compliance_contract(entry: "SoftwareEntry") -> ComplianceContract:
    """推导条目的合规门禁契约（含红线等级、商用允许性、BYOB 标志与外发数据级别）。"""
    kind = entry.license_kind
    if kind in _ACADEMIC_BYOB_KINDS or entry.container_ready == "license-gated-binary":
        tier: Literal["permissive_bundle_ok", "gpl_process_isolated", "academic_byob_only"] = "academic_byob_only"
        allow_bundle = False
        allow_commercial = False
        requires_ack = True
        byob = True
    elif kind in _GPL_KINDS:
        tier = "gpl_process_isolated"
        allow_bundle = False
        allow_commercial = True
        requires_ack = False
        byob = False
    else:
        tier = "permissive_bundle_ok"
        allow_bundle = entry.runtime != "web-api"
        allow_commercial = True
        requires_ack = False
        byob = False

    if entry.runtime == "web-api":
        isolation: Literal["in_process", "subprocess_cli", "container_mount", "remote_https"] = "remote_https"
        outbound: Literal["none_local_only", "public_gene_or_query", "hgr_derivative_peptide_hla_coord", "forbidden_raw_or_pii"] = "hgr_derivative_peptide_hla_coord"
    elif entry.runtime == "container":
        isolation = "container_mount"
        outbound = "none_local_only"
    elif entry.runtime == "binary" or tier in {"gpl_process_isolated", "academic_byob_only"}:
        isolation = "subprocess_cli"
        outbound = "none_local_only"
    else:
        isolation = "in_process"
        outbound = "none_local_only"

    return ComplianceContract(
        tool_id=entry.key,
        license_spdx=_SPDX_BY_KIND.get(kind, entry.license),
        redline_tier=tier,
        execution_isolation=isolation,
        allow_bundle_in_repo_or_exe=allow_bundle,
        allow_commercial_use=allow_commercial,
        requires_license_ack=requires_ack,
        outbound_data_class=outbound,
        byob_only=byob,
    )


@dataclass(frozen=True)
class SoftwareEntry:
    """一个可接入的新抗原分析软件。"""

    key: str
    name: str
    stage: str
    version: str
    mhc_class: tuple[int, ...]
    runtime: str                 # python-package | binary | container | web-api | source
    install: str
    license: str
    license_status: str          # verified | pending
    url: str
    citation: str
    status: str = STATUS_PLANNED
    container_ready: str = "unknown"  # public-image-ok | license-gated-binary | pip-only | unknown
    adapter: str = ""            # 适配器实现位置（模块:函数），空表示未实现
    note_zh: str = ""
    note_en: str = ""
    self_developed: bool = False
    owner: str = ""              # 自研条目归属团队，外部软件留空

    def __post_init__(self) -> None:
        if self.stage not in STAGE_LABELS:
            raise ValueError(f"未知流程环节: {self.stage}")
        if not self.mhc_class:
            raise ValueError(f"{self.key} 必须声明支持的 MHC 类")
        if any(cls not in (1, 2) for cls in self.mhc_class):
            raise ValueError(f"{self.key} 的 MHC 类只能是 1 或 2")

    @property
    def stage_label_zh(self) -> str:
        return STAGE_LABELS[self.stage]["zh"]
    # 中文维护说明：处理 stage_label_en；输入参数：无显式参数；具体约束见函数体及原有文档。
    @property
    def stage_label_en(self) -> str:
        return STAGE_LABELS[self.stage]["en"]

    @property
    def license_kind(self) -> str:
        """许可类型枚举，供英文界面/文档给出规范化标签（中文沿用原文描述）。"""
        return _LICENSE_KINDS.get(self.key, "repo")

    @property
    def compliance(self) -> ComplianceContract:
        """返回该软件的统一合规契约与 BYOB 约束。"""
        return compliance_contract(self)

    @property
    def byob_only(self) -> bool:
        """是否严禁随仓库/EXE/镜像分发，仅允许用户自行申请挂载（BYOB）。"""
        return self.compliance.byob_only

    def as_dict(self) -> dict[str, object]:
        """序列化为 API/报告友好的字典。"""
        contract = self.compliance
        return {
            "key": self.key,
            "name": self.name,
            "stage": self.stage,
            "stage_zh": self.stage_label_zh,
            "stage_en": self.stage_label_en,
            "version": self.version,
            "mhc_class": list(self.mhc_class),
            "runtime": self.runtime,
            "install": self.install,
            "license": self.license,
            "license_status": self.license_status,
            "url": self.url,
            "citation": self.citation,
            "status": self.status,
            "container_ready": self.container_ready,
            "adapter": self.adapter,
            "note_zh": self.note_zh,
            "note_en": self.note_en,
            "self_developed": self.self_developed,
            "owner": self.owner,
            "byob_only": contract.byob_only,
            "compliance": contract.as_dict(),
        }


# ---------------------------------------------------------------------------
# 核心 20 个：覆盖切割 → 转运 → 呈递 → 亲和力 → 稳定性 → 免疫原性 → 流程 → 验证
# ---------------------------------------------------------------------------

SOFTWARE: tuple[SoftwareEntry, ...] = (
    # ---- 1. 蛋白酶体切割 ----
    SoftwareEntry(
        key="netchop",
        name="NetChop",
        stage="cleavage",
        version="3.1",
        mhc_class=(1,),
        runtime="binary",
        install="DTU 学术申请后解压；netchop-3.1/netchop -f <peptide_file> 逐条 peptide 打分",
        license="DTU Health Tech 学术许可（非商业、单站点、禁止再分发）",
        license_status="verified",
        url="https://services.healthtech.dtu.dk/services/NetChop-3.1/",
        citation="Nielsen et al., PLoS Comput Biol 2005 (NetChop); Kesmir et al., Immunogenetics 2002",
        status=STATUS_PLANNED,
        container_ready="license-gated-binary",
        note_zh="C 端切割概率决定表位末端是否真实产生；只吃单条肽段序列，需按 8–11 aa 窗口逐段喂入。",
        note_en="C-terminal cleavage probability; scores one peptide at a time, so windows must be fed per length.",
    ),
    # ---- 2. 切割 + TAP + 结合的整合模型 ----
    SoftwareEntry(
        key="netctlpan",
        name="NetCTLpan",
        stage="tap",
        version="1.1",
        mhc_class=(1,),
        runtime="binary",
        install="DTU 学术申请；netctlpan-1.1/Linux_x86_64/bin/netctlpan -f <fasta> -a <alleles> -l 9",
        license="DTU Health Tech 学术许可（非商业、单站点、禁止再分发）",
        license_status="verified",
        url="https://services.healthtech.dtu.dk/services/NetCTLpan-1.1/",
        citation="Stranzl et al., Immunogenetics 2010",
        status=STATUS_PLANNED,
        container_ready="license-gated-binary",
        note_zh="一次把蛋白酶体切割、TAP 转运效率与 NetMHCpan 结合统一加权，是本平台缺失的“上游加工”证据来源。",
        note_en="Single weighted score over cleavage, TAP transport and NetMHCpan binding; fills the upstream processing gap.",
    ),
    # ---- 3. 结合亲和力 + 洗脱配体（主力） ----
    SoftwareEntry(
        key="netmhcpan",
        name="NetMHCpan",
        stage="binding",
        version="4.2",
        mhc_class=(1,),
        runtime="binary",
        install="DTU 学术申请后解压；netMHCpan -p <peptide_file> -a <alleles> -BA -EL -l 8,9,10,11",
        license="DTU Health Tech 学术许可（非商业、单站点、禁止再分发；商业需单独授权）",
        license_status="verified",
        url="https://services.healthtech.dtu.dk/services/NetMHCpan-4.2/",
        citation="Reynisson et al., Nucleic Acids Res 2020 (NetMHCpan-4.1); DTU 4.2 更新说明",
        status=STATUS_BUILTIN,
        container_ready="license-gated-binary",
        adapter="epitoperank/peptide/iedb.py（IEDB NetMHCpan-4.1 通道，本地二进制待接入）",
        note_zh="行业基准，一次运行同时给出 %Rank_BA 与 %Rank_EL；许可禁止随镜像再分发，容器内须由使用方挂载自有二进制。",
        note_en="Field baseline emitting both %Rank_BA and %Rank_EL; the license forbids redistribution, so images must mount a user-supplied binary.",
    ),
    # ---- 4. 开源亲和力 + 呈递（离线备胎） ----
    SoftwareEntry(
        key="mhcflurry",
        name="MHCflurry",
        stage="binding",
        version="2.0",
        mhc_class=(1,),
        runtime="python-package",
        install="pip install mhcflurry && mhcflurry-downloads fetch",
        license="Apache-2.0（见仓库 LICENSE）",
        license_status="verified",
        url="https://github.com/openvax/mhcflurry",
        citation="O'Donnell et al., Cell Systems 2018; O'Donnell et al., 2020 (presentation)",
        status=STATUS_BUILTIN,
        container_ready="pip-only",
        adapter="epitoperank/peptide/local_models.py:predict_mhci",
        note_zh="已内置：Class1AffinityPredictor / Class1PresentationPredictor，可在无网络、无 DTU 许可的环境离线跑通。",
        note_en="Already wired: Class1AffinityPredictor / Class1PresentationPredictor, works offline without DTU licensing.",
    ),
    # ---- 5. 免疫肽组深度模型（呈递） ----
    SoftwareEntry(
        key="bigmhc_el",
        name="BigMHC-EL",
        stage="presentation",
        version="1.0 (2023-01 更新版)",
        mhc_class=(1,),
        runtime="python-package",
        install="用户自行按 JHU 学术许可安装：pip install git+https://github.com/karchinlab/bigmhc.git（严禁随包分发）",
        license="Academic-NonCommercial (JHU)（严禁商用与随包分发）",
        license_status="verified",
        url="https://github.com/karchinlab/bigmhc",
        citation="Albert et al., Nature Machine Intelligence 2023",
        status=STATUS_BUILTIN,
        container_ready="license-gated-binary",
        adapter="epitoperank/peptide/esm2_client.py（双引擎融合中的 EL 通道，商业部署须禁用）",
        note_zh="JHU 学术非商业许可，严禁商用与随仓库/EXE/镜像分发；商业部署须向 JHU 申请授权或剥离该分支。",
        note_en="JHU Academic-NonCommercial license; strictly forbidden for commercial use or bundling (BYOB only).",
    ),
    # ---- 6. 免疫原性（与 EL 同源但独立头） ----
    SoftwareEntry(
        key="bigmhc_im",
        name="BigMHC-IM",
        stage="immunogenicity",
        version="1.0 (2023-01 更新版)",
        mhc_class=(1,),
        runtime="python-package",
        install="用户自行按 JHU 学术许可安装：bigmhc_predict -i in.csv -m im -d cpu（严禁随包分发）",
        license="Academic-NonCommercial (JHU)（严禁商用与随包分发）",
        license_status="verified",
        url="https://github.com/karchinlab/bigmhc",
        citation="Albert et al., Nature Machine Intelligence 2023",
        status=STATUS_BUILTIN,
        container_ready="license-gated-binary",
        adapter="epitoperank/peptide/pipeline.py:_attach_esm2_scores（IM 头已参与融合打分，商业部署须禁用）",
        note_zh="JHU 学术非商业许可，严禁商用与随包分发；零泄露 Spearman ρ=0.2489 仅用于学术研究验证。",
        note_en="JHU Academic-NonCommercial license; strictly forbidden for commercial use or bundling (BYOB only).",
    ),
    # ---- 7. 基序法呈递预测 ----
    SoftwareEntry(
        key="mixmhcpred",
        name="MixMHCpred",
        stage="presentation",
        version="3.0",
        mhc_class=(1,),
        runtime="binary",
        install="从 GfellerLab 下载 MixMHCpred 包，解压后调用 MixMHCpred -i <peptides> -a <alleles> -o <out>",
        license="学术免费；商业用途需向 Ludwig / 上游申请",
        license_status="verified",
        url="https://github.com/GfellerLab/MixMHCpred",
        citation="Gfeller et al., Cell Systems 2023 (MixMHCpred2.2); Bassani-Sternberg et al., PNAS 2017",
        status=STATUS_PLANNED,
        container_ready="license-gated-binary",
        note_zh="基于 MS 洗脱配体训练的位置权重矩阵，速度快、可解释；同时是 PRIME 2.1 的必备依赖。",
        note_en="Motif-based, MS-trained and fast; also a hard dependency of PRIME 2.1.",
    ),
    # ---- 8. 免疫原性（TCR 识别倾向） ----
    SoftwareEntry(
        key="prime",
        name="PRIME",
        stage="immunogenicity",
        version="2.1",
        mhc_class=(1,),
        runtime="binary",
        install="解压 PRIME2.1.zip 并编译 lib/PRIME.cc；PRIME -i peptides.txt -o out.txt -a A0101,A0201,B0702",
        license="学术免费；商业用途需 Ludwig Institute 单独授权",
        license_status="verified",
        url="https://github.com/GfellerLab/PRIME",
        citation="Gfeller et al., Cell Systems 2023; Schmidt et al., Cell Rep Med 2021",
        status=STATUS_PLANNED,
        container_ready="license-gated-binary",
        note_zh="把结合倾向与 TCR 识别倾向相乘，是“能结合≠能激活”这条主线最直接的外部对照；必须与 MixMHCpred 同装。",
        note_en="Multiplies presentation by TCR-recognition propensity; the most direct external control for the binding-vs-activation gap, and requires MixMHCpred.",
    ),
    # ---- 9. 免疫原性（深度学习，社区常用） ----
    SoftwareEntry(
        key="deepimmuno",
        name="DeepImmuno-CNN",
        stage="immunogenicity",
        version="1.0",
        mhc_class=(1,),
        runtime="python-package",
        install="克隆仓库后用 TensorFlow 2.3 环境运行 deepimmuno-cnn.py（仅支持 9–10 mer）",
        license="见仓库 LICENSE",
        license_status="pending",
        url="https://github.com/JEstabrook/DeepImmuno",
        citation="Li et al., Briefings in Bioinformatics 2021",
        status=STATUS_PLANNED,
        container_ready="pip-only",
        note_zh="只接受 9/10 mer，其他长度会静默返回 0 分——接入层必须按长度分流，否则会污染排序。",
        note_en="Accepts only 9/10-mers and silently returns 0 otherwise, so the adapter must route by length.",
    ),
    # ---- 10. 免疫原性（IEDB 线性回归基准） ----
    SoftwareEntry(
        key="iedb_immunogenicity",
        name="IEDB Class I Immunogenicity",
        stage="immunogenicity",
        version="2.0 (web)",
        mhc_class=(1,),
        runtime="web-api",
        install="POST http://tools.iedb.org/immunogenicity/ 或走 IEDB API；无需本地安装",
        license="IEDB 公共资源使用条款（免费）",
        license_status="verified",
        url="http://tools.iedb.org/immunogenicity/",
        citation="Calis et al., PLoS Comput Biol 2012",
        status=STATUS_PLANNED,
        container_ready="public-image-ok",
        note_zh="最轻量的基线，适合做“新模型 vs 经典回归”的对外对照；调用需限速并缓存。",
        note_en="Lightest baseline for a new-model-vs-classic-regression comparison; needs rate limiting and caching.",
    ),
    # ---- 11. 稳定性 ----
    SoftwareEntry(
        key="netmhcstabpan",
        name="NetMHCstabpan",
        stage="stability",
        version="1.0",
        mhc_class=(1,),
        runtime="binary",
        install="DTU 学术申请；netMHCstabpan -p <peptides> -a <alleles>",
        license="DTU Health Tech 学术许可（非商业、单站点、禁止再分发）",
        license_status="verified",
        url="https://services.healthtech.dtu.dk/services/NetMHCstabpan-1.0/",
        citation="Rasmussen et al., J Immunol 2016",
        status=STATUS_PLANNED,
        container_ready="license-gated-binary",
        note_zh="半衰期（小时）与亲和力是不同量纲，报告里必须分列，不能合成一个“结合分”。",
        note_en="Half-life in hours is a different quantity from affinity; report separately, never merged into one binding score.",
    ),
    # ---- 12. 泛等位基因亲和力（学术非商用，覆盖冷门 HLA） ----
    SoftwareEntry(
        key="mhcnuggets",
        name="MHCnuggets",
        stage="binding",
        version="2.4",
        mhc_class=(1, 2),
        runtime="python-package",
        install="用户自行按 JHU 学术许可安装：pip install mhcnuggets（严禁随包分发）",
        license="Academic-NonCommercial (JHU)（严禁商用与随包分发；以仓库根目录 LICENSE 为准）",
        license_status="verified",
        url="https://github.com/KarchinLab/mhcnuggets",
        citation="Shao et al., Bioinformatics 2020",
        status=STATUS_PLANNED,
        container_ready="license-gated-binary",
        note_zh="JHU 学术非商业许可（注意 setup.py 元数据曾误标 Apache，实际以仓库根目录 LICENSE 为准），严禁商用与随包分发。",
        note_en="JHU Academic-NonCommercial license (repository root LICENSE overrides setup.py); no commercial use or bundling (BYOB only).",
    ),
    # ---- 13. 呈递（MS 训练，HLA 全覆盖） ----
    SoftwareEntry(
        key="hlathena",
        name="HLAthena",
        stage="presentation",
        version="1.0",
        mhc_class=(1,),
        runtime="web-api",
        install="hlathena.tools 网页提交或联系作者获取权重；无公开 pip 包",
        license="学术使用（需向作者申请）",
        license_status="pending",
        url="https://hlathena.tools/",
        citation="Sarkizova et al., Nat Biotechnol 2020",
        status=STATUS_PLANNED,
        container_ready="unknown",
        note_zh="覆盖数百个 HLA-I 等位基因的呈递模型；无离线包是主要落地障碍，建议只作外部对照。",
        note_en="Presentation model spanning hundreds of HLA-I alleles; no offline package, so use as an external comparator only.",
    ),
    # ---- 14. TCR 识别（免疫原性的机制侧证据） ----
    SoftwareEntry(
        key="nettcr",
        name="NetTCR",
        stage="immunogenicity",
        version="2.2",
        mhc_class=(1,),
        runtime="python-package",
        install="克隆 NetTCR-2.2 仓库并按 README 安装；输入为 CDR3α/β + 肽 + HLA",
        license="DTU 学术许可",
        license_status="pending",
        url="https://github.com/mnielLab/NetTCR-2.2",
        citation="Montemurro et al., Bioinformatics 2021; Jensen et al., 2023",
        status=STATUS_PLANNED,
        container_ready="pip-only",
        note_zh="需要患者 TCR  repertoire 才能跑；没有 TCR 数据的项目里不能作为默认环节，只能作为可选增项。",
        note_en="Requires patient TCR repertoire data; an optional add-on, not a default stage.",
    ),
    # ---- 15. 端到端流程（体细胞突变起点） ----
    SoftwareEntry(
        key="pvacseq",
        name="pVACtools (pVACseq)",
        stage="pipeline",
        version="5.x",
        mhc_class=(1, 2),
        runtime="python-package",
        install="pip install pvactools && pvacseq install 相关 IEDB/NetMHCpan 组件",
        license="BSD-3-Clause（见仓库 LICENSE）",
        license_status="pending",
        url="https://github.com/griffithlab/pVACtools",
        citation="Hundal et al., Cancer Immunol Res 2020",
        status=STATUS_PLANNED,
        container_ready="public-image-ok",
        note_zh="工业界最常用的 SNV/InDel 新抗原流程，可作本平台“剪接来源”之外的对照臂；内部依赖 NetMHCpan 需另行授权。",
        note_en="The de-facto SNV/InDel neoantigen pipeline; a useful non-splice comparison arm, but its NetMHCpan dependency needs separate licensing.",
    ),
    # ---- 16. 候选质量排序（自身相似度） ----
    SoftwareEntry(
        key="antigen_garnish",
        name="antigen.garnish",
        stage="pipeline",
        version="2.x (R)",
        mhc_class=(1, 2),
        runtime="source",
        install="R: remotes::install_github('andrewrech/antigen.garnish')",
        license="见仓库 LICENSE",
        license_status="pending",
        url="https://github.com/andrewrech/antigen.garnish",
        citation="Richman et al., Cell Systems 2019",
        status=STATUS_PLANNED,
        container_ready="public-image-ok",
        note_zh="“与自身蛋白组差异度”可量化，和本平台的正常 HLA 多肽组过滤互补：一个看序列相似度，一个看是否真被呈递。",
        note_en="Quantifies dissimilarity to the self-proteome and complements normal-immunopeptidome filtering: sequence novelty vs actual presentation.",
    ),
    # ---- 17. 候选注释与优选（规则引擎） ----
    SoftwareEntry(
        key="neofox",
        name="NeoFox",
        stage="pipeline",
        version="2.x",
        mhc_class=(1, 2),
        runtime="python-package",
        install="pip install neofox && neofox-conf 下载参考数据；neofox -c candidates.tsv -o out/",
        license="MIT（见仓库 LICENSE）",
        license_status="pending",
        url="https://github.com/TRON-Bioinformatics/neofox",
        citation="Lang et al., Cancer Immunol Immunother 2021",
        status=STATUS_PLANNED,
        container_ready="public-image-ok",
        note_zh="自带近百项注释与可配置打分，是本平台“6 维透明加权”最直接的对标实现。",
        note_en="Ships ~100 annotations plus configurable ranking; the closest reference implementation to the platform's transparent weighted scoring.",
    ),
    # ---- 18. 端到端流程（VCF + 识别潜力） ----
    SoftwareEntry(
        key="neopredpipe",
        name="NeoPredPipe",
        stage="pipeline",
        version="1.x",
        mhc_class=(1, 2),
        runtime="source",
        install="克隆仓库并配置 usr_paths.ini（ANNOVAR + NetMHCpan 路径）",
        license="LGPL-3.0（见仓库 LICENSE）",
        license_status="verified",
        url="https://github.com/MathOnco/NeoPredPipe",
        citation="Schenck et al., BMC Bioinformatics 2019",
        status=STATUS_PLANNED,
        container_ready="license-gated-binary",
        note_zh="含 recognition potential（Luksza 2017）打分，可作为“免疫编辑感知”排序的外部验证；流程重、依赖 ANNOVAR。",
        note_en="Includes recognition-potential scoring (Luksza 2017) for immunoediting-aware ranking; heavy, with an ANNOVAR dependency.",
    ),
    # ---- 19. 剪接新抗原识别（与本平台同赛道） ----
    SoftwareEntry(
        key="iris",
        name="IRIS",
        stage="pipeline",
        version="1.0",
        mhc_class=(1,),
        runtime="source",
        install="R 脚本 + NetMHCpan；输入 RNA-seq BAM/VCF 与 HLA 分型",
        license="见仓库 LICENSE",
        license_status="pending",
        url="https://github.com/irisproject/IRIS",
        citation="Pan et al., PNAS 2023 (IRIS)",
        status=STATUS_PLANNED,
        container_ready="license-gated-binary",
        note_zh="直接竞品，且是本平台基准队列之一；接入主要目的是同队列可比，而非替代自身流程。",
        note_en="A direct competitor and one of the platform's benchmark cohorts; integrate for like-for-like comparison, not replacement.",
    ),
    # ---- 20. 质谱验证（免疫肽组实测） ----
    SoftwareEntry(
        key="mhcquant2",
        name="MHCquant2",
        stage="validation",
        version="2.x",
        mhc_class=(1, 2),
        runtime="container",
        install="docker pull ghcr.io/nf-core/mhcquant 或 OpenMS 工作流；输入 mzML + FASTA",
        license="BSD-3-Clause（OpenMS 生态）",
        license_status="pending",
        url="https://github.com/nf-core/mhcquant",
        citation="Bichmann et al., Proteomics 2019; MHCquant2 2025 更新",
        status=STATUS_PLANNED,
        container_ready="public-image-ok",
        note_zh="把预测拉回实测：MS 鉴定的 HLA 配体既可用于验证候选，也可反哺正常多肽组过滤库。",
        note_en="Closes the loop to measured HLA ligands; MS output both validates candidates and feeds the normal-immunopeptidome filter.",
    ),
)


#: 同环节备选扩展池——不计入 20 个核心，选型时可替换同环节条目。
RESERVE_POOL: tuple[SoftwareEntry, ...] = (
    SoftwareEntry(
        key="netmhciipan",
        name="NetMHCIIpan",
        stage="binding",
        version="4.3",
        mhc_class=(2,),
        runtime="binary",
        install="DTU 学术申请；netMHCIIpan -f <fasta> -a <alleles>",
        license="DTU Health Tech 学术许可",
        license_status="verified",
        url="https://services.healthtech.dtu.dk/services/NetMHCIIpan-4.3/",
        citation="Racle et al., J Immunol 2019; Nilsson et al., 2023",
        status=STATUS_RESERVED,
        container_ready="license-gated-binary",
        note_zh="若对外服务扩展到 CD4+ 表位，用它替换 MHCnuggets 的 class II 通道。",
        note_en="Swap in for the class II arm when the service expands to CD4+ epitopes.",
    ),
    SoftwareEntry(
        key="mopepgen",
        name="MoPepGen",
        stage="pipeline",
        version="1.x",
        mhc_class=(1, 2),
        runtime="python-package",
        install="pip install mopepgen；mopepgen call-variant / call-noncanonical-peptides",
        license="MIT（见仓库 LICENSE）",
        license_status="pending",
        url="https://github.com/uclahs-cds/package-mopepgen",
        citation="Zhu et al., 2023",
        status=STATUS_RESERVED,
        container_ready="pip-only",
        note_zh="覆盖 circRNA / ncORF / 融合等非经典来源，可作为非经典肽段的扩展入口。",
        note_en="Covers circRNA, ncORF and fusion-derived non-canonical peptides; an extension path beyond splice junctions.",
    ),
    SoftwareEntry(
        key="neofuse",
        name="NeoFuse",
        stage="pipeline",
        version="1.x",
        mhc_class=(1, 2),
        runtime="container",
        install="nf-core/neofuse Nextflow 流程（Docker/Singularity）",
        license="MIT（见仓库 LICENSE）",
        license_status="pending",
        url="https://github.com/icbi-lab/NeoFuse",
        citation="Fotakis et al., 2023",
        status=STATUS_RESERVED,
        container_ready="public-image-ok",
        note_zh="融合基因来源的新抗原，是剪接来源之外最值得补的一类。",
        note_en="Fusion-derived neoantigens, the most worthwhile addition beyond splice-derived candidates.",
    ),
    SoftwareEntry(
        key="epitopeprediction",
        name="nf-core/epitopeprediction",
        stage="pipeline",
        version="2.x",
        mhc_class=(1, 2),
        runtime="container",
        install="nextflow run nf-core/epitopeprediction -profile docker",
        license="MIT（流程代码）",
        license_status="pending",
        url="https://github.com/nf-core/epitopeprediction",
        citation="Kraemer et al., 2023",
        status=STATUS_RESERVED,
        container_ready="public-image-ok",
        note_zh="把多个预测器编排进统一容器，适合作为批量对照臂的编排层；外部工具许可仍需逐项处理。",
        note_en="Orchestrates multiple predictors in one container, a convenient comparison harness; per-tool licensing still applies.",
    ),
)


# ---------------------------------------------------------------------------
# 自研软件接入位
# ---------------------------------------------------------------------------


class Adapter(Protocol):
    """预测器适配器契约。

    任何新接入的软件（外部或自研）只需满足本契约，即可复用平台的编排、
    审计字段与报告渲染，无需改动上游流程代码。
    """

    key: str

    def predict(self, peptides: Sequence[str], alleles: Sequence[str]) -> list[dict[str, object]]:
        """返回预测记录。

        每条记录至少包含 ``peptide`` / ``allele`` / ``mhc_class`` / ``method`` /
        ``method_label`` / ``score`` / ``percentile_rank``，与
        :mod:`epitoperank.peptide.iedb` 的记录结构一致。
        """
        ...


#: 运行时注册表；默认由 :data:`SOFTWARE` 与 :data:`RESERVE_POOL` 填充。
_CORE_KEYS: frozenset[str] = frozenset(entry.key for entry in SOFTWARE)
_REGISTRY: dict[str, SoftwareEntry] = {
    entry.key: entry for entry in (*SOFTWARE, *RESERVE_POOL)
}


def register_custom(
    *,
    key: str,
    name: str,
    stage: str,
    version: str = "0.0.0",
    mhc_class: Iterable[int] = (1,),
    owner: str = "",
    note_zh: str = "",
    note_en: str = "",
    adapter: str = "",
    status: str = STATUS_RESERVED,
) -> SoftwareEntry:
    """注册一条自研软件条目，占用与外部软件完全相同的接入位。

    默认 ``status=reserved``：登记位置但不参与对外服务承诺，直到适配器实现并
    通过回归测试后，再以 :func:`mark_status` 切换为 ``builtin``。
    """
    if key in _REGISTRY:
        raise ValueError(f"重复的软件 key: {key}")
    entry = SoftwareEntry(
        key=key,
        name=name,
        stage=stage,
        version=version,
        mhc_class=tuple(mhc_class),
        runtime="self-developed",
        install="平台内适配器直连（由所属团队提供权重与调用约定）",
        license="自有软件（内部授权，随服务条款约定）",
        license_status="verified",
        url="",
        citation=note_zh or name,
        status=status,
        container_ready="unknown",
        adapter=adapter,
        note_zh=note_zh,
        note_en=note_en,
        self_developed=True,
        owner=owner,
    )
    _REGISTRY[key] = entry
    return entry


def mark_status(key: str, status: str) -> SoftwareEntry:
    """更新接入状态（reserved → planned → builtin），返回更新后的条目。"""
    if key not in _REGISTRY:
        raise KeyError(f"未注册的软件 key: {key}")
    if status not in (STATUS_BUILTIN, STATUS_PLANNED, STATUS_RESERVED):
        raise ValueError(f"未定义的接入状态: {status}")
    _REGISTRY[key] = replace(_REGISTRY[key], status=status)
    return _REGISTRY[key]


def entry(key: str) -> SoftwareEntry:
    """按 key 取一条目录条目，缺失时抛 ``KeyError``。"""
    try:
        return _REGISTRY[key]
    except KeyError:
        raise KeyError(f"未注册的软件 key: {key}（可用: {', '.join(sorted(_REGISTRY))}）") from None


def all_entries(include_reserve: bool = False, include_custom: bool = True) -> list[SoftwareEntry]:
    """按流程顺序返回条目；``include_reserve`` 控制是否包含备选池。"""
    order = {stage: index for index, stage in enumerate(STAGE_ORDER)}
    rows = [
        item
        for item in _REGISTRY.values()
        if include_reserve or item.key in _CORE_KEYS or item.self_developed
    ]
    if not include_custom:
        rows = [item for item in rows if not item.self_developed]
    return sorted(rows, key=lambda item: (order[item.stage], item.key))


def by_stage(include_reserve: bool = False) -> dict[str, list[SoftwareEntry]]:
    """按环节分组，空环节也会出现（值为空列表），便于界面固定渲染。"""
    grouped: dict[str, list[SoftwareEntry]] = {stage: [] for stage in STAGE_ORDER}
    for item in all_entries(include_reserve=include_reserve):
        grouped[item.stage].append(item)
    return grouped


def coverage() -> dict[str, object]:
    """覆盖度摘要：核心条数、各环节条数、许可证待核对条数。"""
    core = all_entries(include_reserve=False)
    stages = by_stage()
    return {
        "core_total": len(core),
        "reserve_total": len(RESERVE_POOL),
        "custom_total": sum(1 for item in _REGISTRY.values() if item.self_developed),
        "per_stage": {stage: len(items) for stage, items in stages.items()},
        "license_pending": sorted({item.key for item in core if item.license_status != "verified"}),
        "uncovered_stages": [stage for stage, items in stages.items() if not items],
    }


def assert_catalog_sane(minimum: int = 20) -> None:
    """目录自检：条数下限、key 唯一、核心条目字段齐全。

    作为测试与 CI 的守门函数——清单被误删条目时立刻失败，而不是等到对外
    汇报才发现"说要 20 个，实际只有 17 个"。
    """
    if len(SOFTWARE) < minimum:
        raise AssertionError(f"核心清单仅 {len(SOFTWARE)} 条，少于约定的 {minimum} 条")
    keys = [item.key for item in (*SOFTWARE, *RESERVE_POOL)]
    duplicates = {key for key in keys if keys.count(key) > 1}
    if duplicates:
        raise AssertionError(f"重复 key: {sorted(duplicates)}")
    for item in SOFTWARE:
        missing = [
            field_name
            for field_name in ("version", "install", "license", "url", "citation")
            if not getattr(item, field_name)
        ]
        if missing:
            raise AssertionError(f"{item.key} 缺少字段: {missing}")
    if not any(item.self_developed for item in _REGISTRY.values()):
        # 预留位缺失属于配置问题，只提示不阻断：接入位可在部署时按团队注册。
        return
