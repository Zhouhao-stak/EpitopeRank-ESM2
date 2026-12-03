#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate a comprehensive, self-contained interactive HTML report for the
30-Pair Breast Cancer (60 WTS) EpitopeRank-ESM2 Splice Neoantigen Discovery study.
"""
from __future__ import annotations

import base64
import csv
import html
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

BASE = Path(__file__).resolve().parent
OUT_HTML = BASE / "BRCA_30Pairs_EpitopeRank_ESM2_详细分析报告.html"


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def embed_png(path: Path) -> str:
    if not path.is_file():
        return ""
    b64 = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:image/png;base64,{b64}"


def parse_hotspots(s: str) -> dict[int, float]:
    out: dict[int, float] = {}
    for m in re.finditer(r"P(\d+):[A-Z]\(([0-9.]+)\)", s or ""):
        out[int(m.group(1))] = float(m.group(2))
    return out


def render_peptide_heatmap(pep: str, hotspot_str: str) -> str:
    hm = parse_hotspots(hotspot_str)
    spans = []
    for i, aa in enumerate(pep, 1):
        w = hm.get(i, 0.0)
        if w >= 0.16:
            cls = "aa-hot3"
            tip = f"P{i}:{aa} · 强TCR热点 ({w:.2f})"
        elif w >= 0.12:
            cls = "aa-hot2"
            tip = f"P{i}:{aa} · 中高TCR热点 ({w:.2f})"
        elif w > 0:
            cls = "aa-hot1"
            tip = f"P{i}:{aa} · TCR热点 ({w:.2f})"
        else:
            cls = "aa-base"
            tip = f"P{i}:{aa}"
        spans.append(f'<span class="aa {cls}" title="{tip}">{aa}</span>')
    return '<div class="pep-seq">' + "".join(spans) + "</div>"


def fmt_fdr(val: str) -> str:
    try:
        x = float(val)
        if x == 0:
            return "<1e-300"
        if x < 1e-3:
            return f"{x:.2e}"
        return f"{x:.4f}"
    except Exception:
        return val


def main() -> None:
    pairs = read_tsv(BASE / "selected_30_pairs.tsv")
    ranked = read_tsv(BASE / "brca_esm2_ranked_neoantigens.tsv")
    all_pmhc = read_tsv(BASE / "brca_esm2_all_pmhc.tsv")
    orfs = read_tsv(BASE / "splice_orfs.tsv")

    # Summary statistics
    n_pairs = len(pairs)
    n_samples = n_pairs * 2
    total_fq_gb = sum(float(r["total_gb"]) for r in pairs)
    n_orfs = len(orfs)
    n_peps = len(ranked)
    n_pmhc = len(all_pmhc)

    esm2_vals = [float(r["esm2_prob"]) for r in ranked]
    n_high = sum(1 for x in esm2_vals if x >= 0.70)
    n_mod = sum(1 for x in esm2_vals if 0.55 <= x < 0.70)
    n_low = sum(1 for x in esm2_vals if x < 0.55)
    max_esm2 = max(esm2_vals)
    mean_esm2 = sum(esm2_vals) / len(esm2_vals)

    # Distributions for high-immunogenicity (ESM-2 >= 0.70) & all
    allele_high = Counter(r["allele"] for r in ranked if float(r["esm2_prob"]) >= 0.70)
    allele_all = Counter(r["allele"] for r in ranked)
    type_high = Counter(r["event_type"] for r in ranked if float(r["esm2_prob"]) >= 0.70)
    len_high = Counter(int(r["length"]) for r in ranked if float(r["esm2_prob"]) >= 0.70)

    # Per-allele stats across all 5,763 pMHC
    allele_pmhc_stats = {}
    for al in ("HLA-A*11:01", "HLA-A*24:02", "HLA-A*02:01"):
        vals = [float(r["esm2_prob"]) for r in all_pmhc if r["allele"] == al]
        allele_pmhc_stats[al] = {
            "total": len(vals),
            "ge70": sum(1 for v in vals if v >= 0.70),
            "ge60": sum(1 for v in vals if v >= 0.60),
            "mean": round(sum(vals) / len(vals), 4) if vals else 0.0,
            "max": round(max(vals), 4) if vals else 0.0,
        }

    # Histogram bins (0.00 to 1.00 step 0.05)
    bins = [0] * 20
    for v in esm2_vals:
        idx = min(19, max(0, int(v * 20)))
        bins[idx] += 1

    # Distinct genes top 25
    gene_best: list[dict[str, str]] = []
    gene_counts = Counter(r["gene_symbol"] for r in ranked if float(r["esm2_prob"]) >= 0.70)
    gene_total_peps = Counter(r["gene_symbol"] for r in ranked)
    seen_genes: set[str] = set()
    for r in ranked:
        g = r["gene_symbol"]
        if g not in seen_genes:
            seen_genes.add(g)
            gene_best.append(r)

    # rMATS cohort summary (verified from run)
    rmats_summary = [
        {"type": "SE", "name": "外显子跳跃 (Skipped Exon)", "total": 120965, "sig": 430, "up": 209, "down": 221},
        {"type": "MXE", "name": "互斥外显子 (Mutually Exclusive)", "total": 22148, "sig": 151, "up": 79, "down": 72},
        {"type": "RI", "name": "内含子保留 (Retained Intron)", "total": 8502, "sig": 139, "up": 48, "down": 91},
        {"type": "A3SS", "name": "可变 3' 剪接位点 (Alt 3' SS)", "total": 12744, "sig": 56, "up": 30, "down": 26},
        {"type": "A5SS", "name": "可变 5' 剪接位点 (Alt 5' SS)", "total": 8727, "sig": 55, "up": 35, "down": 20},
    ]

    # Hallmark BRCA gene biological annotations
    hallmarks = [
        {
            "gene": "CAMKK2",
            "role": "乳腺癌代谢与钙信号激酶 · 最高免疫原性",
            "bio": "Ca2+/钙调蛋白依赖性蛋白激酶激酶 2，调控 AMPK/mTOR 与乳腺癌脂质/能量代谢重编程，促进肿瘤生长与免疫微环境抑制。本次 30 对队列中 SE 事件显著上调（ΔPSI = +0.2364, FDR = 3.73e-06），产生多条高免疫原性新肽，其中 SAPGNLLTGQK 达到全队列最高 ESM-2 免疫原性得分 0.8033。",
            "tag": "代谢激酶 · Top ESM-2 (0.8033)",
        },
        {
            "gene": "INSR",
            "role": "胰岛素受体 Exon 11 跳跃 (IR-A / IR-B 经典致癌切换)",
            "bio": "INSR 外显子 11 剪接切换是乳腺癌最具代表性的经典可变剪接标志之一：肿瘤中偏向产生缺乏外显子 11 的促增殖异构体 IR-A，激活 IGF-II/MAPK 信号轴并驱动内分泌治疗耐药。本次在 30 对患者中稳定复现（ΔPSI = +0.2005, FDR = 5.62e-05），其跨连接点肽 FVPRPSRK 在 HLA-A*11:01 上获 ESM-2 = 0.8004 高分。",
            "tag": "经典乳腺癌剪接标志 · ESM-2 0.8004",
        },
        {
            "gene": "COL6A3",
            "role": "实体瘤细胞外基质 (ECM) 特异性剪接靶标",
            "bio": "VI 型胶原 α3 链在乳腺癌、结直肠癌等实体瘤基质重塑中广泛发生肿瘤特异性外显子剪接，已被多篇研究列为极具潜力的实体瘤共享剪接新抗原来源。本队列检出多个极显著 SE 事件（FDR 低至 3.78e-28 与 2.22e-16），其中 RTLSGTPEESK（HLA-A*11:01）免疫原性高达 0.7970，综合排名第 3。",
            "tag": "共享 ECM 新抗原 · ESM-2 0.7970",
        },
        {
            "gene": "CLK1 & CLK4",
            "role": "SR 剪接因子磷酸化主控激酶家族（双基因共中靶）",
            "bio": "CDC2 样激酶 CLK1 与 CLK4 直接磷酸化 SRSF 家族蛋白调控全基因组可变剪接，其自身也受自调控可变剪接控制，是乳腺癌（尤其是三阴性乳腺癌）剪接异常的核心驱动节点。CLK1（ΔPSI = -0.3910, FDR = 6.38e-23）综合排名第 1；CLK4 同时产生 HLA-A*11:01（RSMKSWTLWVK, 0.7811）与 HLA-A*02:01（SMKSWTLWV, 0.7638）双等位基因高分新肽。",
            "tag": "剪接调控核心 · 双HLA覆盖",
        },
        {
            "gene": "SPAG9",
            "role": "肿瘤-睾丸抗原 (CTA / JLP) · 免疫原性天然优势",
            "bio": "精子相关抗原 9（JLP/MAPK8IP4）是已知乳腺癌高表达的肿瘤-睾丸抗原（CTA），参与 JNK/p38 MAPK 支架信号转导及肿瘤侵袭转移。本队列中 SPAG9 SE 事件在肿瘤组织显著上调（ΔPSI = +0.3614, FDR = 3.06e-15），跨连接点新肽 TNKTSGVPGNR（HLA-A*11:01, ESM-2 = 0.7174）综合排名第 2。",
            "tag": "肿瘤-睾丸抗原 · 综合第 2",
        },
        {
            "gene": "PXN & NUMA1 & TSC2",
            "role": "黏着斑转移 / 有丝分裂纺锤体 / mTOR 通路靶标",
            "bio": "PXN（桩蛋白，A3SS ΔPSI = -0.2473）调控乳腺癌黏着斑与上皮-间质转化（EMT），贡献 3 条 HLA-A*24:02 高分新肽（DFKGSWPL 0.7557，色氨酸 P6:W 热点权重 0.22）；NUMA1（SE ΔPSI = +0.2402, FDR = 2.12e-10）是经典的 ESRP1/RBFOX2 调控乳腺癌剪接基因；TSC2（SE, ESM-2 = 0.7734）与染色质重塑亚基 SMARCC2（A5SS, FDR = 2.80e-20）均贡献高置信候选表位。",
            "tag": "转移/周期/mTOR 通路富集",
        },
    ]

    # Map gene -> best row for hallmark cards
    gene_map = {r["gene_symbol"]: r for r in gene_best}

    # Prepare interactive scatter data (top 400 + all high >= 0.70)
    scatter_rows = []
    seen_p = set()
    for r in ranked:
        ep = float(r["esm2_prob"])
        if ep >= 0.60 or int(r["rank"]) <= 300:
            if r["peptide"] not in seen_p:
                seen_p.add(r["peptide"])
                try:
                    dpsi = float(r["delta_psi"])
                except Exception:
                    dpsi = 0.0
                scatter_rows.append({
                    "rank": int(r["rank"]),
                    "pep": r["peptide"],
                    "gene": r["gene_symbol"],
                    "type": r["event_type"],
                    "al": r["allele"],
                    "esm2": ep,
                    "comb": float(r["combined_score"]),
                    "dpsi": round(dpsi, 4),
                    "abs_dpsi": round(abs(dpsi), 4),
                    "fdr": fmt_fdr(r["fdr"]),
                    "hs": r["tcr_hotspots"],
                })

    # Prepare interactive table data (all high >=0.70 + top 250 by combined_score)
    table_rows = []
    seen_t = set()
    for r in ranked:
        if int(r["rank"]) <= 250 or float(r["esm2_prob"]) >= 0.70:
            if r["peptide"] not in seen_t:
                seen_t.add(r["peptide"])
                table_rows.append({
                    "rank": int(r["rank"]),
                    "peptide": r["peptide"],
                    "length": int(r["length"]),
                    "allele": r["allele"],
                    "esm2": float(r["esm2_prob"]),
                    "tier": r["model_tier"],
                    "comb": float(r["combined_score"]),
                    "gene": r["gene_symbol"],
                    "event_id": r["event_id"],
                    "event_type": r["event_type"],
                    "dpsi": round(float(r["delta_psi"]), 4) if r["delta_psi"] else 0.0,
                    "fdr": fmt_fdr(r["fdr"]),
                    "splicing_score": round(float(r["splicing_score"]), 4) if r["splicing_score"] else 0.0,
                    "hotspots": r["tcr_hotspots"],
                    "pep_html": render_peptide_heatmap(r["peptide"], r["tcr_hotspots"]),
                })

    # Embed all 6 figures
    fig_dir = BASE / "figures"
    figs = {
        "volcano": embed_png(fig_dir / "volcano.png"),
        "psi_heatmap": embed_png(fig_dir / "psi_heatmap.png"),
        "event_type_counts": embed_png(fig_dir / "event_type_counts.png"),
        "psi_distribution": embed_png(fig_dir / "psi_distribution.png"),
        "candidate_ranking": embed_png(fig_dir / "candidate_ranking.png"),
        "enrichment": embed_png(fig_dir / "enrichment.png"),
    }

    # Build Hallmark HTML cards
    hallmark_cards_html = []
    for h in hallmarks:
        gkey = h["gene"].split(" ")[0]
        rec = gene_map.get(gkey)
        pep_block = ""
        if rec:
            pep_block = f"""
            <div class="hm-pep-box">
              <div class="hm-pep-meta">
                <span>代表新肽：<strong>{rec['peptide']}</strong></span>
                <span class="badge badge-hla">{rec['allele']}</span>
                <span class="badge badge-esm">ESM-2 {float(rec['esm2_prob']):.4f}</span>
                <span class="badge badge-type">{rec['event_type']} · ΔPSI {float(rec['delta_psi']):+.3f}</span>
              </div>
              {render_peptide_heatmap(rec['peptide'], rec['tcr_hotspots'])}
              <div class="hm-hs-txt">TCR 注意力热点：{html.escape(rec['tcr_hotspots'])}</div>
            </div>
            """
        hallmark_cards_html.append(f"""
        <div class="hallmark-card">
          <div class="hm-head">
            <div>
              <div class="hm-gene">{html.escape(h['gene'])}</div>
              <div class="hm-role">{html.escape(h['role'])}</div>
            </div>
            <span class="hm-tag">{html.escape(h['tag'])}</span>
          </div>
          <p class="hm-bio">{html.escape(h['bio'])}</p>
          {pep_block}
        </div>
        """)

    # Build Top 20 Distinct Genes table rows
    top20_gene_rows = []
    for idx, r in enumerate(gene_best[:20], 1):
        ep = float(r["esm2_prob"])
        dpsi = float(r["delta_psi"])
        dpsi_cls = "pos" if dpsi > 0 else "neg"
        esm_cls = "score-hi" if ep >= 0.70 else ("score-mod" if ep >= 0.55 else "score-low")
        n_hi_g = gene_counts.get(r["gene_symbol"], 0)
        n_tot_g = gene_total_peps.get(r["gene_symbol"], 0)
        top20_gene_rows.append(f"""
        <tr>
          <td class="num">{idx}</td>
          <td><strong>{html.escape(r['gene_symbol'])}</strong><div class="sub-txt">{n_hi_g} 高分 / {n_tot_g} 肽</div></td>
          <td><span class="badge badge-type">{r['event_type']}</span></td>
          <td>{render_peptide_heatmap(r['peptide'], r['tcr_hotspots'])}</td>
          <td><span class="badge badge-hla">{r['allele']}</span></td>
          <td class="num"><span class="pill {esm_cls}">{ep:.4f}</span></td>
          <td class="num"><strong>{float(r['combined_score']):.4f}</strong></td>
          <td class="num {dpsi_cls}">{dpsi:+.4f}</td>
          <td class="num mono">{fmt_fdr(r['fdr'])}</td>
          <td class="mono small-txt">{html.escape(r['tcr_hotspots'])}</td>
        </tr>
        """)

    # Build 30-patient cohort table rows
    cohort_rows_html = []
    for idx, r in enumerate(pairs, 1):
        cohort_rows_html.append(f"""
        <tr>
          <td class="num">{idx}</td>
          <td class="mono"><strong>BRCA-{html.escape(r['patient_id'])}</strong></td>
          <td class="mono">{html.escape(r['patient_id'])}TR</td>
          <td class="mono">{html.escape(r['patient_id'])}NR</td>
          <td class="num">{r['tr1_gb']} / {r['tr2_gb']} GB</td>
          <td class="num">{r['nr1_gb']} / {r['nr2_gb']} GB</td>
          <td class="num"><strong>{r['total_gb']} GB</strong></td>
          <td><span class="status-ok">STAR + rMATS 完成</span></td>
        </tr>
        """)

    # Build rMATS summary table rows
    rmats_rows_html = []
    tot_all = sum(x["total"] for x in rmats_summary)
    tot_sig = sum(x["sig"] for x in rmats_summary)
    tot_up = sum(x["up"] for x in rmats_summary)
    tot_dn = sum(x["down"] for x in rmats_summary)
    for x in rmats_summary:
        pct = x["sig"] / x["total"] * 100
        up_w = x["up"] / x["sig"] * 100 if x["sig"] else 0
        dn_w = 100 - up_w
        rmats_rows_html.append(f"""
        <tr>
          <td><span class="badge badge-type">{x['type']}</span></td>
          <td>{x['name']}</td>
          <td class="num mono">{x['total']:,}</td>
          <td class="num mono"><strong>{x['sig']:,}</strong> ({pct:.2f}%)</td>
          <td class="num pos">{x['up']}</td>
          <td class="num neg">{x['down']}</td>
          <td>
            <div class="split-bar" title="肿瘤上调 {x['up']} ({up_w:.1f}%) / 下调 {x['down']} ({dn_w:.1f}%)">
              <div class="split-up" style="width:{up_w:.1f}%"></div>
              <div class="split-dn" style="width:{dn_w:.1f}%"></div>
            </div>
          </td>
        </tr>
        """)
    rmats_rows_html.append(f"""
    <tr class="total-row">
      <td colspan="2"><strong>合计 (五类剪接事件全集)</strong></td>
      <td class="num mono"><strong>{tot_all:,}</strong></td>
      <td class="num mono"><strong>{tot_sig:,}</strong> ({tot_sig/tot_all*100:.2f}%)</td>
      <td class="num pos"><strong>{tot_up}</strong></td>
      <td class="num neg"><strong>{tot_dn}</strong></td>
      <td>
        <div class="split-bar">
          <div class="split-up" style="width:{tot_up/tot_sig*100:.1f}%"></div>
          <div class="split-dn" style="width:{tot_dn/tot_sig*100:.1f}%"></div>
        </div>
      </td>
    </tr>
    """)

    # Build HLA summary rows
    hla_rows_html = []
    for al in ("HLA-A*11:01", "HLA-A*24:02", "HLA-A*02:01"):
        st = allele_pmhc_stats[al]
        hla_rows_html.append(f"""
        <tr>
          <td><span class="badge badge-hla">{al}</span></td>
          <td class="num mono">{st['total']:,}</td>
          <td class="num"><strong>{st['ge70']}</strong> ({st['ge70']/st['total']*100:.2f}%)</td>
          <td class="num">{st['ge60']} ({st['ge60']/st['total']*100:.2f}%)</td>
          <td class="num"><strong>{allele_high.get(al, 0)}</strong></td>
          <td class="num mono">{st['mean']:.4f}</td>
          <td class="num mono"><strong>{st['max']:.4f}</strong></td>
        </tr>
        """)

    # Pure SVG Histogram of ESM-2 scores
    max_bin = max(bins) if bins else 1
    svg_bars = []
    bar_w = 28
    gap = 4
    chart_h = 190
    for i, cnt in enumerate(bins):
        x = 46 + i * (bar_w + gap)
        h_px = int((cnt / max_bin) * (chart_h - 28)) if max_bin else 0
        y = chart_h - h_px
        lo = i * 0.05
        if lo >= 0.70:
            fill = "#10b981"
        elif lo >= 0.55:
            fill = "#f59e0b"
        else:
            fill = "#64748b"
        svg_bars.append(
            f'<rect x="{x}" y="{y}" width="{bar_w}" height="{h_px}" rx="3" fill="{fill}" opacity="0.9">'
            f'<title>ESM-2 分数区间 [{lo:.2f}, {lo+0.05:.2f}): {cnt} 条肽</title></rect>'
        )
        if cnt > 0:
            svg_bars.append(
                f'<text x="{x + bar_w/2:.1f}" y="{max(12, y - 4)}" text-anchor="middle" font-size="9.5" fill="#cbd5e1">{cnt}</text>'
            )
        if i % 2 == 0:
            svg_bars.append(
                f'<text x="{x + bar_w/2:.1f}" y="{chart_h + 16}" text-anchor="middle" font-size="10" fill="#94a3b8">{lo:.1f}</text>'
            )
    # Threshold line at 0.70 (bin 14)
    thresh_x = 46 + 14 * (bar_w + gap) - 2
    hist_svg = f"""
    <svg viewBox="0 0 700 225" class="svg-chart" role="img" aria-label="ESM-2 免疫原性分数分布直方图">
      <line x1="42" y1="{chart_h}" x2="688" y2="{chart_h}" stroke="#334155" stroke-width="1"/>
      <line x1="{thresh_x}" y1="10" x2="{thresh_x}" y2="{chart_h}" stroke="#10b981" stroke-width="1.5" stroke-dasharray="4 3"/>
      <text x="{thresh_x + 5}" y="20" font-size="10.5" fill="#34d399" font-weight="600">高免疫原性阈值 ≥ 0.70 (n={n_high})</text>
      {''.join(svg_bars)}
      <text x="365" y="220" text-anchor="middle" font-size="11" fill="#94a3b8">ESM-2-650M LoRA 5 折集成免疫原性概率（每条唯一新肽取 3 个 HLA 最高分）</text>
    </svg>
    """

    html_doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>乳腺癌 30 对配对队列 · EpitopeRank-ESM2 可变剪接新抗原深度分析报告</title>
<style>
  :root {{
    --bg: #0b1120;
    --bg-card: #111827;
    --bg-card2: #162033;
    --border: #1f2d46;
    --text: #e2e8f0;
    --muted: #94a3b8;
    --accent: #38bdf8;
    --accent2: #818cf8;
    --green: #10b981;
    --amber: #f59e0b;
    --rose: #f43f5e;
    --cyan: #22d3ee;
  }}
  * {{ box-sizing: border-box; }}
  html {{ scroll-behavior: smooth; }}
  body {{
    margin: 0;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
    background: var(--bg);
    color: var(--text);
    line-height: 1.65;
    display: flex;
    min-height: 100vh;
  }}
  /* Sidebar */
  .sidebar {{
    width: 260px;
    flex-shrink: 0;
    background: #080d1a;
    border-right: 1px solid var(--border);
    padding: 24px 18px;
    position: sticky;
    top: 0;
    height: 100vh;
    overflow-y: auto;
  }}
  .brand {{
    font-size: 16px;
    font-weight: 800;
    letter-spacing: .3px;
    background: linear-gradient(135deg, #38bdf8, #818cf8, #34d399);
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
    margin-bottom: 4px;
  }}
  .brand-sub {{ font-size: 11.5px; color: var(--muted); margin-bottom: 20px; }}
  .nav-group {{ font-size: 11px; text-transform: uppercase; letter-spacing: 1px; color: #64748b; margin: 16px 0 8px; }}
  .sidebar a {{
    display: block;
    color: #cbd5e1;
    text-decoration: none;
    font-size: 13.5px;
    padding: 7px 10px;
    border-radius: 7px;
    margin-bottom: 3px;
    transition: all .15s;
  }}
  .sidebar a:hover {{ background: rgba(56, 189, 248, 0.12); color: #fff; }}
  .meta-box {{
    margin-top: 22px;
    padding: 12px;
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: 10px;
    font-size: 12px;
    color: var(--muted);
  }}
  .meta-box div {{ margin-bottom: 4px; }}
  .meta-box strong {{ color: #e2e8f0; }}

  /* Main */
  .main {{
    flex: 1;
    padding: 32px 42px 72px;
    max-width: 1380px;
    margin: 0 auto;
    width: 100%;
  }}
  .hero {{
    background: linear-gradient(135deg, rgba(14,165,233,0.16), rgba(99,102,241,0.14), rgba(16,185,129,0.10));
    border: 1px solid rgba(56,189,248,0.28);
    border-radius: 16px;
    padding: 30px 34px;
    margin-bottom: 28px;
  }}
  .hero-kicker {{
    display: inline-flex;
    gap: 8px;
    align-items: center;
    font-size: 12px;
    font-weight: 600;
    color: var(--cyan);
    background: rgba(34,211,238,0.12);
    border: 1px solid rgba(34,211,238,0.3);
    padding: 4px 12px;
    border-radius: 999px;
    margin-bottom: 12px;
  }}
  .hero h1 {{
    margin: 0 0 10px;
    font-size: 28px;
    line-height: 1.28;
    color: #f8fafc;
  }}
  .hero p {{ margin: 0; color: #cbd5e1; font-size: 14.5px; max-width: 960px; }}

  /* KPI grid */
  .kpi-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(195px, 1fr));
    gap: 14px;
    margin-bottom: 30px;
  }}
  .kpi {{
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 16px 18px;
  }}
  .kpi-label {{ font-size: 12px; color: var(--muted); margin-bottom: 6px; }}
  .kpi-val {{ font-size: 26px; font-weight: 800; color: #f8fafc; line-height: 1.15; }}
  .kpi-sub {{ font-size: 12px; color: #94a3b8; margin-top: 5px; }}
  .kpi.hl {{ border-color: rgba(16,185,129,0.45); background: linear-gradient(180deg, rgba(16,185,129,0.10), var(--bg-card)); }}
  .kpi.hl .kpi-val {{ color: #34d399; }}

  section {{ margin-bottom: 40px; scroll-margin-top: 20px; }}
  h2 {{
    font-size: 20px;
    color: #f8fafc;
    margin: 0 0 14px;
    padding-bottom: 8px;
    border-bottom: 1px solid var(--border);
    display: flex;
    align-items: center;
    gap: 10px;
  }}
  h2 .sec-num {{
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 26px;
    height: 26px;
    border-radius: 7px;
    background: rgba(56,189,248,0.16);
    color: var(--accent);
    font-size: 13px;
    font-weight: 700;
  }}
  h3 {{ font-size: 15.5px; color: #e2e8f0; margin: 18px 0 10px; }}

  .card {{
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: 14px;
    padding: 20px 22px;
    margin-bottom: 18px;
  }}
  .two-col {{ display: grid; grid-template-columns: 1fr 1fr; gap: 18px; }}
  @media (max-width: 1050px) {{
    .two-col {{ grid-template-columns: 1fr; }}
    .sidebar {{ display: none; }}
    .main {{ padding: 20px; }}
  }}

  /* Pipeline flow */
  .pipe-flow {{
    display: grid;
    grid-template-columns: repeat(5, 1fr);
    gap: 10px;
    margin-top: 10px;
  }}
  @media (max-width: 980px) {{ .pipe-flow {{ grid-template-columns: 1fr; }} }}
  .pipe-step {{
    background: var(--bg-card2);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 14px;
    position: relative;
  }}
  .pipe-step .step-idx {{ font-size: 11px; color: var(--cyan); font-weight: 700; text-transform: uppercase; }}
  .pipe-step .step-title {{ font-size: 14px; font-weight: 700; color: #f8fafc; margin: 4px 0 6px; }}
  .pipe-step .step-desc {{ font-size: 12px; color: var(--muted); }}

  /* Tables */
  .tbl-wrap {{ overflow-x: auto; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  th, td {{ padding: 9px 10px; border-bottom: 1px solid #1e293b; text-align: left; vertical-align: middle; }}
  th {{ color: #94a3b8; font-weight: 600; font-size: 12px; background: #0f172a; position: sticky; top: 0; z-index: 2; }}
  tr:hover td {{ background: rgba(56,189,248,0.05); }}
  tr.total-row td {{ background: rgba(56,189,248,0.08); border-top: 1px solid #334155; }}
  .num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  .mono {{ font-family: ui-monospace, SFMono-Regular, Consolas, monospace; }}
  .small-txt {{ font-size: 11.5px; color: #94a3b8; }}
  .sub-txt {{ font-size: 11px; color: #64748b; }}
  .pos {{ color: #fb7185; font-weight: 600; }}
  .neg {{ color: #38bdf8; font-weight: 600; }}

  /* Badges & Pills */
  .badge {{
    display: inline-block;
    padding: 2px 8px;
    border-radius: 6px;
    font-size: 11.5px;
    font-weight: 600;
    white-space: nowrap;
  }}
  .badge-type {{ background: rgba(129,140,248,0.16); color: #a5b4fc; border: 1px solid rgba(129,140,248,0.3); }}
  .badge-hla {{ background: rgba(56,189,248,0.14); color: #7dd3fc; border: 1px solid rgba(56,189,248,0.3); }}
  .badge-esm {{ background: rgba(16,185,129,0.16); color: #6ee7b7; border: 1px solid rgba(16,185,129,0.35); }}
  .pill {{ display: inline-block; padding: 2px 8px; border-radius: 999px; font-weight: 700; font-size: 12px; }}
  .score-hi {{ background: rgba(16,185,129,0.2); color: #34d399; }}
  .score-mod {{ background: rgba(245,158,11,0.18); color: #fbbf24; }}
  .score-low {{ background: rgba(100,116,139,0.2); color: #94a3b8; }}
  .status-ok {{ color: #34d399; font-size: 12px; font-weight: 600; }}

  /* Peptide TCR hotspot heatmap */
  .pep-seq {{ display: inline-flex; gap: 2px; font-family: ui-monospace, Consolas, monospace; font-weight: 700; }}
  .aa {{
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 20px;
    height: 22px;
    border-radius: 4px;
    font-size: 12px;
    cursor: default;
  }}
  .aa-base {{ background: #1e293b; color: #cbd5e1; }}
  .aa-hot1 {{ background: rgba(251,191,36,0.25); color: #fde68a; border: 1px solid rgba(251,191,36,0.45); }}
  .aa-hot2 {{ background: rgba(249,115,22,0.35); color: #fed7aa; border: 1px solid rgba(249,115,22,0.6); }}
  .aa-hot3 {{ background: rgba(244,63,94,0.45); color: #ffe4e6; border: 1px solid rgba(244,63,94,0.8); }}

  /* Split bar */
  .split-bar {{ display: flex; height: 10px; width: 130px; border-radius: 999px; overflow: hidden; background: #1e293b; }}
  .split-up {{ background: #fb7185; }}
  .split-dn {{ background: #38bdf8; }}

  /* Figures */
  .fig-grid {{ display: grid; grid-template-columns: repeat(2, 1fr); gap: 18px; }}
  @media (max-width: 980px) {{ .fig-grid {{ grid-template-columns: 1fr; }} }}
  .fig-card {{
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: 12px;
    overflow: hidden;
  }}
  .fig-card img {{
    width: 100%;
    display: block;
    background: #fff;
    cursor: zoom-in;
    transition: transform .15s;
  }}
  .fig-card img:hover {{ opacity: 0.96; }}
  .fig-cap {{ padding: 12px 15px; font-size: 12.5px; color: #cbd5e1; border-top: 1px solid var(--border); }}
  .fig-cap strong {{ color: #f8fafc; display: block; margin-bottom: 3px; }}

  /* Hallmarks */
  .hm-grid {{ display: grid; grid-template-columns: repeat(2, 1fr); gap: 16px; }}
  @media (max-width: 980px) {{ .hm-grid {{ grid-template-columns: 1fr; }} }}
  .hallmark-card {{
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: 13px;
    padding: 18px 20px;
  }}
  .hm-head {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 10px; margin-bottom: 10px; }}
  .hm-gene {{ font-size: 18px; font-weight: 800; color: #f8fafc; }}
  .hm-role {{ font-size: 12.5px; color: var(--cyan); }}
  .hm-tag {{ font-size: 11px; padding: 3px 9px; border-radius: 999px; background: rgba(16,185,129,0.14); color: #6ee7b7; border: 1px solid rgba(16,185,129,0.3); white-space: nowrap; }}
  .hm-bio {{ font-size: 13px; color: #cbd5e1; margin: 0 0 12px; }}
  .hm-pep-box {{ background: #0f172a; border: 1px solid #1e293b; border-radius: 9px; padding: 10px 12px; }}
  .hm-pep-meta {{ display: flex; flex-wrap: wrap; gap: 6px; align-items: center; font-size: 12px; margin-bottom: 8px; }}
  .hm-hs-txt {{ font-size: 11.5px; color: #94a3b8; margin-top: 6px; font-family: ui-monospace, Consolas, monospace; }}

  /* Interactive controls */
  .controls {{
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    align-items: center;
    margin-bottom: 14px;
    background: #0f172a;
    padding: 12px 14px;
    border-radius: 10px;
    border: 1px solid var(--border);
  }}
  .controls input, .controls select {{
    background: #1e293b;
    color: #f8fafc;
    border: 1px solid #334155;
    border-radius: 7px;
    padding: 6px 10px;
    font-size: 13px;
  }}
  .controls button {{
    background: linear-gradient(135deg, #0ea5e9, #6366f1);
    color: #fff;
    border: none;
    border-radius: 7px;
    padding: 7px 14px;
    font-size: 13px;
    font-weight: 600;
    cursor: pointer;
    margin-left: auto;
  }}
  .controls button:hover {{ opacity: .92; }}
  .svg-chart {{ width: 100%; height: auto; display: block; }}
  .scatter-wrap {{ position: relative; }}
  #scatter-tip {{
    position: fixed;
    display: none;
    pointer-events: none;
    background: rgba(15,23,42,0.96);
    border: 1px solid #38bdf8;
    border-radius: 8px;
    padding: 8px 11px;
    font-size: 12px;
    color: #f8fafc;
    z-index: 999;
    box-shadow: 0 8px 24px rgba(0,0,0,0.45);
  }}
  .callout {{
    background: rgba(245,158,11,0.08);
    border-left: 3.5px solid #f59e0b;
    padding: 13px 16px;
    border-radius: 0 10px 10px 0;
    font-size: 13px;
    color: #e2e8f0;
    margin: 12px 0;
  }}
  .callout.info {{
    background: rgba(56,189,248,0.08);
    border-left-color: #38bdf8;
  }}
  /* Lightbox */
  #lightbox {{
    display: none;
    position: fixed;
    inset: 0;
    background: rgba(2,6,23,0.9);
    z-index: 2000;
    align-items: center;
    justify-content: center;
    padding: 24px;
    cursor: zoom-out;
  }}
  #lightbox img {{ max-width: 95vw; max-height: 92vh; border-radius: 10px; background: #fff; }}
  details summary {{ cursor: pointer; font-weight: 600; color: var(--accent); padding: 6px 0; }}
</style>
</head>
<body>

<nav class="sidebar">
  <div class="brand">EpitopeRank-ESM2</div>
  <div class="brand-sub">乳腺癌 30 对真实队列实战报告</div>

  <div class="nav-group">报告目录</div>
  <a href="#overview">1. 执行摘要与核心指标</a>
  <a href="#methods">2. 技术路线与计算架构</a>
  <a href="#splicing">3. 差异可变剪接图谱 (rMATS)</a>
  <a href="#figures">4. 论文级剪接可视化图表</a>
  <a href="#esm2">5. ESM-2 免疫原性分布与 HLA 偏好</a>
  <a href="#hallmarks">6. 乳腺癌核心靶标深度解读</a>
  <a href="#top-genes">7. Top-20 候选基因总览</a>
  <a href="#explorer">8. 交互式新抗原候选浏览器</a>
  <a href="#cohort">9. 30 对乳腺癌患者样本清单</a>
  <a href="#limitations">10. 科学边界与湿实验验证路线</a>

  <div class="meta-box">
    <div><strong>项目编号：</strong>SPN-6D302E35</div>
    <div><strong>队列规模：</strong>30 对 (60 WTS)</div>
    <div><strong>参考基因组：</strong>GRCh38-2024-A</div>
    <div><strong>免疫原性引擎：</strong>ESM-2-650M LoRA (5折 INT8)</div>
    <div><strong>HLA-I 面板：</strong>A*02:01 / A*11:01 / A*24:02</div>
    <div><strong>生成日期：</strong>2026-11-30</div>
  </div>
</nav>

<main class="main">
  <header class="hero" id="overview">
    <div class="hero-kicker">EpitopeRank-ESM2 · Real-World BRCA Cohort Study</div>
    <h1>30 对乳腺癌癌/癌旁转录组可变剪接图谱与 ESM-2-650M LoRA 剪接新抗原深度分析报告</h1>
    <p>
      本研究在 128 核计算节点上，对真实临床乳腺癌队列（<code>/opt/data/hpc/common/zwm_BRCA/wty/wts/raw_fq</code>）精选的
      <strong>30 对配对癌/癌旁全转录组（60 个 PE100 WTS 样本，268.6 GB 压缩数据，33.5 亿条 reads）</strong>完成了
      STAR 2.7.2a 比对、rMATS-turbo v4.4.0 五类可变剪接量化、本地 GRCh38 跨连接点 ORF 重建，以及
      <strong>ESM-2-650M LoRA 5 折集成（INT8 量化 + AttentionPoolHead TCR 热点定位）</strong>免疫原性预测，
      系统挖掘出 <strong>58 条高免疫原性（ESM-2 ≥ 0.70）</strong>乳腺癌肿瘤特异性剪接新抗原候选肽。
    </p>
  </header>

  <div class="kpi-grid">
    <div class="kpi">
      <div class="kpi-label">配对乳腺癌队列</div>
      <div class="kpi-val">{n_pairs} 对 ({n_samples} 样本)</div>
      <div class="kpi-sub">总计 {total_fq_gb:.1f} GB FASTQ · 33.5 亿 reads</div>
    </div>
    <div class="kpi">
      <div class="kpi-label">量化可变剪接事件</div>
      <div class="kpi-val">{tot_all:,}</div>
      <div class="kpi-sub">覆盖 SE / MXE / RI / A3SS / A5SS 五类</div>
    </div>
    <div class="kpi">
      <div class="kpi-label">显著肿瘤差异剪接</div>
      <div class="kpi-val">{tot_sig:,}</div>
      <div class="kpi-sub">FDR &lt; 0.05 &amp; |ΔPSI| ≥ 0.10</div>
    </div>
    <div class="kpi">
      <div class="kpi-label">重建异常 ORF / 新肽</div>
      <div class="kpi-val">{n_orfs} / {n_peps:,}</div>
      <div class="kpi-sub">Top-100 显著事件 → 1,921 条唯一 8–11mer</div>
    </div>
    <div class="kpi">
      <div class="kpi-label">ESM-2 5 折评估 pMHC</div>
      <div class="kpi-val">{n_pmhc:,}</div>
      <div class="kpi-sub">HLA-A*02:01 / A*11:01 / A*24:02</div>
    </div>
    <div class="kpi hl">
      <div class="kpi-label">高免疫原性候选新抗原</div>
      <div class="kpi-val">{n_high} 条</div>
      <div class="kpi-sub">ESM-2 ≥ 0.70（最高 {max_esm2:.4f}，中高 {n_mod} 条）</div>
    </div>
  </div>

  <!-- Section 2: Methods -->
  <section id="methods">
    <h2><span class="sec-num">2</span>技术路线与端到端计算架构</h2>
    <div class="card">
      <p style="margin-top:0;color:#cbd5e1;font-size:13.5px;">
        整套分析完全基于 <strong>EpitopeRank-ESM2（<code>SpliceGAIP_ESM2</code>）</strong> 与 128 核 / 503 GB RAM 服务器执行，各环节严格保证参考基因组版本一致（GRCh38-2024-A）与可审计复现：
      </p>
      <div class="pipe-flow">
        <div class="pipe-step">
          <div class="step-idx">Stage 1 · 比对</div>
          <div class="step-title">STAR 2.7.2a 并行比对</div>
          <div class="step-desc">6 路并发 × 16 线程（96 核），匹配 GRCh38 <code>sjdbOverhang=100</code> 索引，输出 60 个坐标排序 BAM（零失败）。</div>
        </div>
        <div class="pipe-step">
          <div class="step-idx">Stage 2 · 剪接</div>
          <div class="step-title">rMATS-turbo v4.4.0</div>
          <div class="step-desc">30 Tumor vs 30 Normal（64 线程计数 + 32 线程 <code>rMATSexe</code> 似然比检验），检出 173,086 事件与 831 显著差异事件。</div>
        </div>
        <div class="pipe-step">
          <div class="step-idx">Stage 3 · ORF</div>
          <div class="step-title">本地 GRCh38 ORF 重建</div>
          <div class="step-desc">调用 <code>orf_builder.LocalReference</code> 读取本地 <code>genes.gtf</code> + <code>genome.fa</code>，重建 67 个跨连接点异常 CDS，切出 1,921 条新肽。</div>
        </div>
        <div class="pipe-step">
          <div class="step-idx">Stage 4 · 大模型</div>
          <div class="step-title">ESM-2-650M LoRA 5 折</div>
          <div class="step-desc">直连本机 <code>127.0.0.1:8090</code> INT8 5 折微服务，双序列联合编码肽段 + 34-aa HLA 伪序列，输出免疫原性与逐残基 TCR 注意力权重。</div>
        </div>
        <div class="pipe-step">
          <div class="step-idx">Stage 5 · 排序</div>
          <div class="step-title">多维融合综合排序</div>
          <div class="step-desc">融合 <code>0.65 × ESM-2 免疫原性 + 0.35 × 剪接统计综合分</code>，联动 EpitopeRank 多智能体统计与通路富集报告。</div>
        </div>
      </div>
    </div>
  </section>

  <!-- Section 3: Splicing -->
  <section id="splicing">
    <h2><span class="sec-num">3</span>30 对乳腺癌肿瘤 vs 癌旁差异可变剪接图谱（rMATS-turbo）</h2>
    <div class="card">
      <div class="tbl-wrap">
        <table>
          <thead>
            <tr>
              <th>类型</th>
              <th>可变剪接事件定义</th>
              <th class="num">量化总数</th>
              <th class="num">显著事件 (FDR&lt;0.05, |ΔPSI|≥0.10)</th>
              <th class="num">肿瘤上调 (ΔPSI&gt;0)</th>
              <th class="num">肿瘤下调 (ΔPSI&lt;0)</th>
              <th>上调 / 下调比例</th>
            </tr>
          </thead>
          <tbody>
            {''.join(rmats_rows_html)}
          </tbody>
        </table>
      </div>
      <div class="callout info" style="margin-top:14px;">
        <strong>核心剪接特征解读：</strong>
        (1) <strong>外显子跳跃（SE）</strong>占全部显著事件的 <strong>51.7%（430/831）</strong>，是最主要的肿瘤剪接新抗原来源（贡献了 48/58 条高免疫原性新肽）；
        (2) <strong>内含子保留（RI）</strong>呈现明显偏向肿瘤下调的趋势（肿瘤下调 91 vs 上调 48，占比 65.5%），与乳腺癌肿瘤细胞转录后剪接加工活跃度改变一致；
        (3) <strong>互斥外显子（MXE，151 个显著事件）</strong>与 <strong>A3SS/A5SS（111 个）</strong>同样贡献了 <code>PXN</code>、<code>SMARCC2</code>、<code>PIGN</code> 等高分新抗原靶标。
      </div>
    </div>
  </section>

  <!-- Section 4: Figures -->
  <section id="figures">
    <h2><span class="sec-num">4</span>EpitopeRank 论文级剪接可视化图表（点击图片可放大）</h2>
    <div class="fig-grid">
      <div class="fig-card">
        <img src="{figs['volcano']}" alt="Volcano Plot" onclick="openLightbox(this.src)" />
        <div class="fig-cap">
          <strong>图 1 · 乳腺癌癌/癌旁差异剪接火山图 (Volcano Plot)</strong>
          横轴为 ΔPSI（Tumor − Normal），纵轴为 −log10(FDR)，直观展示 COL6A3、FBLN2、CLK1、SPAG9、SMARCC2 等极显著剪接事件。
        </div>
      </div>
      <div class="fig-card">
        <img src="{figs['psi_heatmap']}" alt="PSI Heatmap" onclick="openLightbox(this.src)" />
        <div class="fig-cap">
          <strong>图 2 · 60 样本（30 癌 vs 30 癌旁）Top 差异事件 PSI 聚类热图</strong>
          清晰区分乳腺癌肿瘤组织（Tumor）与配对癌旁正常组织（Normal）的整体可变剪接模式。
        </div>
      </div>
      <div class="fig-card">
        <img src="{figs['candidate_ranking']}" alt="Candidate Ranking" onclick="openLightbox(this.src)" />
        <div class="fig-cap">
          <strong>图 3 · EpitopeRank 显著剪接事件多维综合优先级排序</strong>
          基于效应量 |ΔPSI|、统计显著性 FDR、队列复现一致性与编码影响综合排序的前列乳腺癌剪接靶基因。
        </div>
      </div>
      <div class="fig-card">
        <img src="{figs['event_type_counts']}" alt="Event Type Counts" onclick="openLightbox(this.src)" />
        <div class="fig-cap">
          <strong>图 4 · 五类可变剪接事件（SE / MXE / RI / A3SS / A5SS）数量分布</strong>
          对比全量量化事件与达到显著阈值的肿瘤特异性剪接事件结构组成。
        </div>
      </div>
      <div class="fig-card">
        <img src="{figs['psi_distribution']}" alt="PSI Distribution" onclick="openLightbox(this.src)" />
        <div class="fig-cap">
          <strong>图 5 · 肿瘤组与癌旁组 PSI 分布对比</strong>
          反映乳腺癌发生过程中剪接纳入水平（Inclusion Level）的整体偏移特征。
        </div>
      </div>
      <div class="fig-card">
        <img src="{figs['enrichment']}" alt="Pathway Enrichment" onclick="openLightbox(this.src)" />
        <div class="fig-cap">
          <strong>图 6 · 显著差异剪接基因功能与信号通路富集分析</strong>
          富集于细胞外基质重塑、黏着斑/细胞骨架、RNA 剪接调控及肿瘤代谢相关通路。
        </div>
      </div>
    </div>
  </section>

  <!-- Section 5: ESM-2 Landscape -->
  <section id="esm2">
    <h2><span class="sec-num">5</span>ESM-2-650M LoRA 5 折免疫原性分布与 HLA-I 等位基因偏好</h2>
    <div class="two-col">
      <div class="card">
        <h3 style="margin-top:0;">1,921 条唯一乳腺癌剪接新肽 ESM-2 免疫原性分布</h3>
        {hist_svg}
        <p class="small-txt" style="margin:8px 0 0;">
          均值 = <strong>{mean_esm2:.4f}</strong>，最高 = <strong>{max_esm2:.4f}</strong>（CAMKK2 · <code>SAPGNLLTGQK</code>）。
          呈典型的长尾尖峰分布：大多数随机剪接衍生肽段免疫原性偏低（&lt;0.55 共 {n_low:,} 条，占 {n_low/n_peps*100:.1f}%），仅 <strong>{n_high} 条（{n_high/n_peps*100:.2f}%）</strong>突破 0.70 高免疫原性门槛，体现了大模型的高特异性富集能力。
        </p>
      </div>
      <div class="card">
        <h3 style="margin-top:0;">三大中国人群高频 HLA-I 等位基因打分对比（共 5,763 组 pMHC）</h3>
        <div class="tbl-wrap">
          <table>
            <thead>
              <tr>
                <th>HLA-I 等位基因</th>
                <th class="num">评估 pMHC</th>
                <th class="num">ESM-2 ≥ 0.70</th>
                <th class="num">ESM-2 ≥ 0.60</th>
                <th class="num">最优归属 (≥0.70)</th>
                <th class="num">均值</th>
                <th class="num">最高分</th>
              </tr>
            </thead>
            <tbody>
              {''.join(hla_rows_html)}
            </tbody>
          </table>
        </div>
        <div class="callout info" style="margin-top:14px;">
          <strong>等位基因洞察：</strong>在东亚/中国人群最高频的 <code>HLA-A*11:01</code> 上富集出最多高免疫原性剪接新肽（43/58 条，C 端富含赖氨酸 K/精氨酸 R 锚定残基），其次为 <code>HLA-A*24:02</code>（12 条，偏好芳香族/疏水锚定残基如 F/L/W）与 <code>HLA-A*02:01</code>（3 条，如 CLK4 <code>SMKSWTLWV</code> 0.7638）。
        </div>
      </div>
    </div>

    <div class="card">
      <h3 style="margin-top:0;">交互式二维靶标筛选散点图：肿瘤剪接变化幅度 |ΔPSI| vs ESM-2 免疫原性概率</h3>
      <p class="small-txt" style="margin-top:0;">右上象限（高 |ΔPSI| + 高 ESM-2 免疫原性）为最优先的肿瘤特异性疫苗/TCR-T 候选靶点；鼠标悬停各点可查看详细肽段、基因、HLA 与 TCR 热点。</p>
      <div class="scatter-wrap">
        <svg id="scatter-svg" viewBox="0 0 960 360" class="svg-chart"></svg>
      </div>
    </div>
  </section>

  <!-- Section 6: Hallmarks -->
  <section id="hallmarks">
    <h2><span class="sec-num">6</span>乳腺癌核心剪接新抗原靶基因深度生物学解读</h2>
    <p class="small-txt" style="margin-top:-6px;margin-bottom:14px;">
      肽段残基色块由 ESM-2-650M LoRA 的 <code>AttentionPoolHead</code> 逐残基权重驱动：
      <span class="aa aa-hot3" style="width:auto;padding:0 6px;">强热点 ≥0.16</span>
      <span class="aa aa-hot2" style="width:auto;padding:0 6px;">中高热点 0.12–0.16</span>
      <span class="aa aa-hot1" style="width:auto;padding:0 6px;">次级热点</span>
      <span class="aa aa-base" style="width:auto;padding:0 6px;">背景残基</span>
    </p>
    <div class="hm-grid">
      {''.join(hallmark_cards_html)}
    </div>
  </section>

  <!-- Section 7: Top 20 Distinct Genes -->
  <section id="top-genes">
    <h2><span class="sec-num">7</span>Top-20 乳腺癌剪接新抗原候选基因总表（每基因展示最优代表肽）</h2>
    <div class="card">
      <div class="tbl-wrap">
        <table>
          <thead>
            <tr>
              <th class="num">#</th>
              <th>基因 (高分/总肽)</th>
              <th>类型</th>
              <th>候选新肽 &amp; TCR 注意力热点图</th>
              <th>最优 HLA</th>
              <th class="num">ESM-2 5 折</th>
              <th class="num">综合分</th>
              <th class="num">ΔPSI</th>
              <th class="num">FDR</th>
              <th>Top-3 TCR 接触位点</th>
            </tr>
          </thead>
          <tbody>
            {''.join(top20_gene_rows)}
          </tbody>
        </table>
      </div>
    </div>
  </section>

  <!-- Section 8: Interactive Explorer -->
  <section id="explorer">
    <h2><span class="sec-num">8</span>交互式乳腺癌剪接新抗原浏览器（支持检索、筛选、排序与 CSV 导出）</h2>
    <div class="card">
      <div class="controls">
        <input id="f-search" type="text" placeholder="搜索基因名或肽段序列 (如 COL6A3, INSR, CLK4)..." style="min-width:260px;" />
        <select id="f-hla">
          <option value="ALL">全部 HLA-I</option>
          <option value="HLA-A*11:01">HLA-A*11:01</option>
          <option value="HLA-A*24:02">HLA-A*24:02</option>
          <option value="HLA-A*02:01">HLA-A*02:01</option>
        </select>
        <select id="f-type">
          <option value="ALL">全部剪接类型</option>
          <option value="SE">SE</option>
          <option value="MXE">MXE</option>
          <option value="RI">RI</option>
          <option value="A3SS">A3SS</option>
          <option value="A5SS">A5SS</option>
        </select>
        <select id="f-min">
          <option value="0.70" selected>仅高免疫原性 (ESM-2 ≥ 0.70, n=58)</option>
          <option value="0.60">中高以上 (ESM-2 ≥ 0.60)</option>
          <option value="0.50">全部 ≥ 0.50</option>
          <option value="0">显示全部 Top-250</option>
        </select>
        <select id="f-sort">
          <option value="comb">按综合分降序</option>
          <option value="esm2">按 ESM-2 免疫原性降序</option>
          <option value="dpsi">按 |ΔPSI| 降序</option>
        </select>
        <button onclick="exportCSV()">导出当前筛选 CSV</button>
      </div>
      <div id="tbl-count" class="small-txt" style="margin-bottom:8px;"></div>
      <div class="tbl-wrap" style="max-height:560px;overflow-y:auto;">
        <table>
          <thead>
            <tr>
              <th class="num">排名</th>
              <th>基因</th>
              <th>事件 ID</th>
              <th>类型</th>
              <th>肽段 &amp; TCR 热点</th>
              <th class="num">长度</th>
              <th>最优 HLA</th>
              <th class="num">ESM-2 5 折</th>
              <th class="num">综合分</th>
              <th class="num">ΔPSI</th>
              <th class="num">FDR</th>
            </tr>
          </thead>
          <tbody id="explorer-body"></tbody>
        </table>
      </div>
    </div>
  </section>

  <!-- Section 9: Cohort -->
  <section id="cohort">
    <h2><span class="sec-num">9</span>30 对乳腺癌患者样本清单（共 60 个 WTS 样本）</h2>
    <div class="card">
      <details>
        <summary>点击展开全部 30 对乳腺癌配对患者（TR 癌组织 / NR 癌旁组织）测序数据量与处理状态</summary>
        <div class="tbl-wrap" style="margin-top:12px;">
          <table>
            <thead>
              <tr>
                <th class="num">#</th>
                <th>患者编号</th>
                <th>肿瘤样本 (Tumor)</th>
                <th>配对癌旁 (Normal)</th>
                <th class="num">Tumor R1/R2</th>
                <th class="num">Normal R1/R2</th>
                <th class="num">合计大小</th>
                <th>流程状态</th>
              </tr>
            </thead>
            <tbody>
              {''.join(cohort_rows_html)}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  </section>

  <!-- Section 10: Limitations & Next Steps -->
  <section id="limitations">
    <h2><span class="sec-num">10</span>科学边界审计与下一步验证建议</h2>
    <div class="card">
      <div class="callout">
        <strong>严格科学边界声明：</strong>
        <ul style="margin:6px 0 0;padding-left:20px;">
          <li><strong>IEDB 远程接口状态</strong>：服务器端访问美国 IEDB 集群（<code>tools-cluster-interface.iedb.org</code>）返回 <code>HTTP 403 Forbidden</code>，因此本轮排序由 <strong>rMATS 肿瘤特异性剪接证据 + 本地 GRCh38 跨连接点 ORF + ESM-2-650M LoRA 5 折免疫原性</strong>独立驱动；后续可在具备 IEDB 网络权限或本地 NetMHCpan/MHCflurry 环境中补齐 pMHC 结合百分位（%Rank）。</li>
          <li><strong>正常蛋白组与 GTEx 过滤</strong>：跨连接点新肽基于 GRCh38 参考转录本 ORF 重建，建议对 Top-58 高免疫原性候选肽进一步执行 <strong>UniProt 人类正常蛋白组精确比对</strong> 与 <strong>GTEx 多组织正常剪接连接点过滤</strong>，排除自身耐受与脱靶毒性风险。</li>
          <li><strong>患者个体 HLA 分型</strong>：本队列服务器同时存有配对 WES BAM（<code>/opt/data/hpc/common/zwm_BRCA/wty/wes_bam</code>），可结合 OptiType / ArcasHLA 提取每位患者真实 4 位精度 HLA-I 分型，实现个体化精准匹配。</li>
          <li><strong>湿实验验证闭环</strong>：计算预测的免疫原性不能直接等同于临床有效性，建议优先选取 Top 候选肽（如 <code>CAMKK2</code>、<code>INSR</code>、<code>COL6A3</code>、<code>CLK1/4</code>、<code>SPAG9</code>、<code>PXN</code>）开展 <strong>HLA 免疫肽组质谱（MS）确证</strong> 与 <strong>外周血 PBMC IFN-γ ELISpot / Tetramer 杀伤验证</strong>。</li>
        </ul>
      </div>
    </div>
  </section>
</main>

<div id="scatter-tip"></div>
<div id="lightbox" onclick="this.style.display='none'"><img id="lightbox-img" src="" alt="zoomed figure" /></div>

<script>
const SCATTER_DATA = {json.dumps(scatter_rows, ensure_ascii=False)};
const TABLE_DATA = {json.dumps(table_rows, ensure_ascii=False)};

function openLightbox(src) {{
  document.getElementById('lightbox-img').src = src;
  document.getElementById('lightbox').style.display = 'flex';
}}

// Render interactive scatter plot (|dPSI| vs ESM-2)
(function renderScatter() {{
  const svg = document.getElementById('scatter-svg');
  const tip = document.getElementById('scatter-tip');
  const W = 960, H = 360, padL = 62, padR = 26, padT = 22, padB = 46;
  const plotW = W - padL - padR, plotH = H - padT - padB;
  const maxDpsi = Math.max(0.45, ...SCATTER_DATA.map(d => d.abs_dpsi));
  const minEsm = 0.25, maxEsm = 0.85;
  const xOf = v => padL + (v / maxDpsi) * plotW;
  const yOf = v => padT + plotH - ((Math.max(minEsm, Math.min(maxEsm, v)) - minEsm) / (maxEsm - minEsm)) * plotH;

  let html = '';
  // Grid lines
  for (let e = 0.3; e <= 0.81; e += 0.1) {{
    const y = yOf(e);
    html += `<line x1="${{padL}}" y1="${{y}}" x2="${{W-padR}}" y2="${{y}}" stroke="#1e293b" stroke-width="1"/>`;
    html += `<text x="${{padL-8}}" y="${{y+4}}" text-anchor="end" font-size="11" fill="#94a3b8">${{e.toFixed(1)}}</text>`;
  }}
  for (let d = 0.1; d <= maxDpsi + 0.01; d += 0.05) {{
    const x = xOf(d);
    html += `<line x1="${{x}}" y1="${{padT}}" x2="${{x}}" y2="${{H-padB}}" stroke="#1e293b" stroke-width="1"/>`;
    html += `<text x="${{x}}" y="${{H-padB+18}}" text-anchor="middle" font-size="11" fill="#94a3b8">${{d.toFixed(2)}}</text>`;
  }}
  // Highlight priority quadrant: |dPSI| >= 0.20 & ESM-2 >= 0.70
  const qx = xOf(0.20), qy = yOf(0.70);
  html += `<rect x="${{qx}}" y="${{padT}}" width="${{W-padR-qx}}" height="${{qy-padT}}" fill="rgba(16,185,129,0.08)" stroke="rgba(16,185,129,0.35)" stroke-dasharray="4 3"/>`;
  html += `<text x="${{W-padR-8}}" y="${{padT+16}}" text-anchor="end" font-size="11.5" fill="#34d399" font-weight="700">优先新抗原象限 (|ΔPSI| ≥ 0.20 &amp; ESM-2 ≥ 0.70)</text>`;

  // Axes
  html += `<line x1="${{padL}}" y1="${{H-padB}}" x2="${{W-padR}}" y2="${{H-padB}}" stroke="#475569" stroke-width="1.2"/>`;
  html += `<line x1="${{padL}}" y1="${{padT}}" x2="${{padL}}" y2="${{H-padB}}" stroke="#475569" stroke-width="1.2"/>`;
  html += `<text x="${{padL + plotW/2}}" y="${{H-8}}" text-anchor="middle" font-size="12" fill="#cbd5e1">肿瘤特异性剪接变化幅度 |ΔPSI|</text>`;
  html += `<text x="18" y="${{padT + plotH/2}}" text-anchor="middle" font-size="12" fill="#cbd5e1" transform="rotate(-90 18 ${{padT + plotH/2}})">ESM-2-650M LoRA 免疫原性</text>`;

  const colorMap = {{ 'HLA-A*11:01': '#34d399', 'HLA-A*24:02': '#38bdf8', 'HLA-A*02:01': '#f59e0b' }};
  SCATTER_DATA.forEach((d, i) => {{
    const cx = xOf(d.abs_dpsi).toFixed(1);
    const cy = yOf(d.esm2).toFixed(1);
    const r = d.esm2 >= 0.70 ? 5.2 : 3.3;
    const fill = colorMap[d.al] || '#94a3b8';
    const op = d.esm2 >= 0.70 ? 0.92 : 0.45;
    html += `<circle class="pt" data-i="${{i}}" cx="${{cx}}" cy="${{cy}}" r="${{r}}" fill="${{fill}}" fill-opacity="${{op}}" stroke="#0b1120" stroke-width="0.6" style="cursor:pointer"/>`;
  }});

  // Label key hallmark points
  const labeled = new Set();
  SCATTER_DATA.filter(d => d.esm2 >= 0.75 || d.rank <= 5).slice(0, 14).forEach(d => {{
    if (labeled.has(d.gene)) return;
    labeled.add(d.gene);
    const cx = xOf(d.abs_dpsi), cy = yOf(d.esm2);
    html += `<text x="${{cx+7}}" y="${{cy+3}}" font-size="10.5" fill="#f8fafc" font-weight="600">${{d.gene}}</text>`;
  }});

  // Legend
  const lx = padL + 12, ly = padT + 14;
  [['HLA-A*11:01', '#34d399'], ['HLA-A*24:02', '#38bdf8'], ['HLA-A*02:01', '#f59e0b']].forEach(([lbl, col], idx) => {{
    html += `<circle cx="${{lx + idx*115}}" cy="${{ly}}" r="4.5" fill="${{col}}"/><text x="${{lx + idx*115 + 9}}" y="${{ly+4}}" font-size="11" fill="#cbd5e1">${{lbl}}</text>`;
  }});

  svg.innerHTML = html;
  svg.addEventListener('mousemove', e => {{
    const t = e.target;
    if (t && t.classList && t.classList.contains('pt')) {{
      const d = SCATTER_DATA[+t.dataset.i];
      tip.innerHTML = `<strong>${{d.gene}}</strong> (${{d.type}}) · <code>${{d.pep}}</code><br/>HLA: ${{d.al}} | ESM-2: <strong>${{d.esm2.toFixed(4)}}</strong> | 综合分: ${{d.comb.toFixed(4)}}<br/>ΔPSI: ${{d.dpsi > 0 ? '+' : ''}}${{d.dpsi}} | FDR: ${{d.fdr}}<br/>TCR热点: ${{d.hs}}`;
      tip.style.display = 'block';
      tip.style.left = Math.min(window.innerWidth - 310, e.clientX + 14) + 'px';
      tip.style.top = Math.max(10, e.clientY - 20) + 'px';
    }} else {{
      tip.style.display = 'none';
    }}
  }});
  svg.addEventListener('mouseleave', () => {{ tip.style.display = 'none'; }});
}})();

// Interactive table explorer
let currentFiltered = [];
function renderTable() {{
  const q = document.getElementById('f-search').value.trim().toUpperCase();
  const hla = document.getElementById('f-hla').value;
  const typ = document.getElementById('f-type').value;
  const minE = parseFloat(document.getElementById('f-min').value);
  const sortBy = document.getElementById('f-sort').value;

  let rows = TABLE_DATA.filter(r => {{
    if (hla !== 'ALL' && r.allele !== hla) return false;
    if (typ !== 'ALL' && r.event_type !== typ) return false;
    if (r.esm2 < minE) return false;
    if (q && !r.gene.toUpperCase().includes(q) && !r.peptide.toUpperCase().includes(q) && !r.event_id.toUpperCase().includes(q)) return false;
    return true;
  }});

  if (sortBy === 'esm2') rows.sort((a,b) => b.esm2 - a.esm2);
  else if (sortBy === 'dpsi') rows.sort((a,b) => Math.abs(b.dpsi) - Math.abs(a.dpsi));
  else rows.sort((a,b) => b.comb - a.comb);

  currentFiltered = rows;
  document.getElementById('tbl-count').textContent = `当前显示 ${{rows.length}} 条候选剪接新抗原（可点表头上方条件实时筛选，或一键导出 CSV）`;
  const tbody = document.getElementById('explorer-body');
  tbody.innerHTML = rows.map(r => {{
    const esmCls = r.esm2 >= 0.70 ? 'score-hi' : (r.esm2 >= 0.55 ? 'score-mod' : 'score-low');
    const dCls = r.dpsi > 0 ? 'pos' : 'neg';
    return `<tr>
      <td class="num">${{r.rank}}</td>
      <td><strong>${{r.gene}}</strong></td>
      <td class="mono small-txt">${{r.event_id}}</td>
      <td><span class="badge badge-type">${{r.event_type}}</span></td>
      <td>${{r.pep_html}}</td>
      <td class="num">${{r.length}}</td>
      <td><span class="badge badge-hla">${{r.allele}}</span></td>
      <td class="num"><span class="pill ${{esmCls}}">${{r.esm2.toFixed(4)}}</span></td>
      <td class="num"><strong>${{r.comb.toFixed(4)}}</strong></td>
      <td class="num ${{dCls}}">${{r.dpsi > 0 ? '+' : ''}}${{r.dpsi.toFixed(4)}}</td>
      <td class="num mono">${{r.fdr}}</td>
    </tr>`;
  }}).join('');
}}

function exportCSV() {{
  const headers = ['rank','gene_symbol','event_id','event_type','peptide','length','allele','esm2_prob','combined_score','delta_psi','fdr','tcr_hotspots'];
  const lines = [headers.join(',')];
  currentFiltered.forEach(r => {{
    lines.push([r.rank, r.gene, r.event_id, r.event_type, r.peptide, r.length, r.allele, r.esm2, r.comb, r.dpsi, r.fdr, '"' + (r.hotspots || '').replace(/"/g, '""') + '"'].join(','));
  }});
  const blob = new Blob(['\\ufeff' + lines.join('\\n')], {{type: 'text/csv;charset=utf-8;'}});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'BRCA_30Pairs_ESM2_Neoantigens_Filtered.csv';
  a.click();
}}

['f-search','f-hla','f-type','f-min','f-sort'].forEach(id => {{
  document.getElementById(id).addEventListener('input', renderTable);
  document.getElementById(id).addEventListener('change', renderTable);
}});
renderTable();
</script>
</body>
</html>
"""
    OUT_HTML.write_text(html_doc, encoding="utf-8")
    print(f"Generated: {OUT_HTML} ({OUT_HTML.stat().st_size / 1024:.1f} KB)")


if __name__ == "__main__":
    main()
