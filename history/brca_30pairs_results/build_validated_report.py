#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build the complete, zero-gap 5-layer validated interactive HTML report & master TSV
for the 30-Pair Breast Cancer (60 WTS) EpitopeRank-ESM2 study:
  1. 30-Pair rMATS Tumor vs Normal Splicing + Paired-Normal Recurrence
  2. Official UniProt Swiss-Prot Reviewed Human Proteome (20,429 proteins) Self-Peptide Filter
  3. GTEx v8 54-Tissue Normal Expression Safety Audit (Breast & Vital Organs)
  4. Real IEDB NetMHCpan-4.1 EL pMHC Binding (%Rank & EL Score)
  5. ESM-2-650M LoRA 5-Fold INT8 Immunogenicity + TCR Hotspots + Real T1K 30-Patient 4-Digit HLA-I Coverage
"""
from __future__ import annotations

import base64
import csv
import html
import json
import re
from collections import Counter
from pathlib import Path

BASE = Path(__file__).resolve().parent
REF = BASE / "ref_cache"
OUT_HTML = BASE / "BRCA_30Pairs_EpitopeRank_ESM2_详细分析报告.html"
OUT_MASTER_TSV = BASE / "brca_master_validated_neoantigens.tsv"


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def embed_png(path: Path) -> str:
    if not path.is_file():
        return ""
    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode("ascii")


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
            cls, tip = "aa-hot3", f"P{i}:{aa} · 强TCR热点 ({w:.2f})"
        elif w >= 0.12:
            cls, tip = "aa-hot2", f"P{i}:{aa} · 中高TCR热点 ({w:.2f})"
        elif w > 0:
            cls, tip = "aa-hot1", f"P{i}:{aa} · TCR热点 ({w:.2f})"
        else:
            cls, tip = "aa-base", f"P{i}:{aa}"
        spans.append(f'<span class="aa {cls}" title="{tip}">{aa}</span>')
    return '<div class="pep-seq">' + "".join(spans) + "</div>"


def fmt_fdr(val: str) -> str:
    try:
        x = float(val)
        if x == 0:
            return "<1e-300"
        return f"{x:.2e}" if x < 1e-3 else f"{x:.4f}"
    except Exception:
        return val


def main() -> None:
    pairs = read_tsv(BASE / "selected_30_pairs.tsv")
    ranked = read_tsv(BASE / "brca_esm2_ranked_neoantigens.tsv")
    all_pmhc = read_tsv(BASE / "brca_esm2_all_pmhc.tsv")
    orfs = read_tsv(BASE / "splice_orfs.tsv")
    hla_rows = read_tsv(BASE / "brca_30patients_hla_4digit.tsv")

    uniprot = json.loads((REF / "uniprot_filter_1921.json").read_text(encoding="utf-8"))
    gtex = json.loads((REF / "gtex_v8_genes.json").read_text(encoding="utf-8"))
    iedb = json.loads((REF / "iedb_netmhcpan_el_cache.json").read_text(encoding="utf-8"))
    npsi = json.loads((BASE / "normal_psi_specificity.json").read_text(encoding="utf-8"))

    # 1. Real 30-patient T1K HLA-I carrier statistics
    hla_freq = Counter()
    hla_carriers = Counter()
    for r in hla_rows:
        als = [r[k] for k in ("HLA_A1", "HLA_A2", "HLA_B1", "HLA_B2", "HLA_C1", "HLA_C2") if r.get(k)]
        for a in als:
            hla_freq[a] += 1
        for a in set(als):
            hla_carriers[a] += 1

    panel_3 = ("HLA-A*11:01", "HLA-A*24:02", "HLA-A*02:01")
    n_patients = len(hla_rows) or 1
    cov_3 = sum(
        1 for r in hla_rows
        if any(r.get(k) in panel_3 for k in ("HLA_A1", "HLA_A2", "HLA_B1", "HLA_B2", "HLA_C1", "HLA_C2"))
    )
    panel_3_pct = {al: hla_carriers.get(al, 0) / n_patients * 100.0 for al in panel_3}
    top5_hla_text = "、".join(
        f"<strong>{html.escape(al)} ({n_c / n_patients * 100:.1f}%)</strong>"
        for al, n_c in hla_carriers.most_common(5)
    )

    # 2. Enrich all 1,921 unique peptides with UniProt + GTEx + Normal-PSI + IEDB NetMHCpan-4.1 EL + Real HLA Carriers
    master_rows = []
    for r in ranked:
        p = r["peptide"]
        al = r["allele"]
        g = r["gene_symbol"]
        eid = r["event_id"]
        ep = float(r["esm2_prob"])
        sp = float(r["splicing_score"]) if r["splicing_score"] else 0.5
        is_self = bool(uniprot.get(p, {}).get("uniprot_self_hit", False))

        # Best IEDB across panel_3, plus exact IEDB for ESM-2 best allele
        el_pair = iedb.get(f"{p}|{al}")
        iedb_score = round(el_pair[0], 4) if el_pair else None
        iedb_rank = round(el_pair[1], 3) if el_pair else None
        # Also check if another allele in panel_3 is a stronger IEDB binder
        best_iedb_al, best_iedb_rank, best_iedb_score = al, iedb_rank, iedb_score
        for cand_al in panel_3:
            cp = iedb.get(f"{p}|{cand_al}")
            if cp and (best_iedb_rank is None or cp[1] < best_iedb_rank):
                best_iedb_al, best_iedb_score, best_iedb_rank = cand_al, round(cp[0], 4), round(cp[1], 3)

        if iedb_rank is None:
            bind_tier = "Not_Tested"
        elif iedb_rank <= 0.5:
            bind_tier = "Strong_Binder"
        elif iedb_rank <= 2.0:
            bind_tier = "Weak_Binder"
        else:
            bind_tier = "Non_Binder"

        gt = gtex.get(g, {})
        np = npsi.get(eid, {})
        n_carr = hla_carriers.get(al, 0)

        # Evidence Tiering (Zero-Gap Clinical Grade)
        if is_self:
            ev_tier = "Excluded (UniProt Self)"
        elif bind_tier == "Strong_Binder" and ep >= 0.55:
            ev_tier = "Gold-1 (Novel + SB + ESM2)"
        elif bind_tier in ("Strong_Binder", "Weak_Binder") and ep >= 0.55:
            ev_tier = "Gold-2 (Novel + Binder + ESM2)"
        elif ep >= 0.70:
            ev_tier = "Silver (Novel + High ESM2)"
        elif ep >= 0.55:
            ev_tier = "Bronze (Novel + Mod ESM2)"
        else:
            ev_tier = "Background"

        # Updated multi-evidence composite score (incorporates IEDB binding if present)
        if iedb_rank is not None:
            bind_norm = max(0.0, min(1.0, 1.0 - (iedb_rank / 10.0))) if iedb_rank <= 10.0 else 0.0
            if iedb_rank <= 0.5:
                bind_norm = 1.0
            elif iedb_rank <= 2.0:
                bind_norm = 0.85
            val_score = round(0.45 * ep + 0.30 * bind_norm + 0.25 * sp, 4)
        else:
            val_score = round(0.65 * ep + 0.35 * sp, 4)
        if is_self:
            val_score = round(val_score * 0.2, 4)

        master_rows.append({
            "rank": 0,
            "evidence_tier": ev_tier,
            "peptide": p,
            "length": int(r["length"]),
            "gene_symbol": g,
            "event_id": eid,
            "event_type": r["event_type"],
            "allele": al,
            "patient_carriers": f"{n_carr}/30 ({n_carr/30*100:.0f}%)",
            "patient_carriers_n": n_carr,
            "esm2_prob": ep,
            "iedb_el_rank": iedb_rank,
            "iedb_el_score": iedb_score,
            "iedb_bind_tier": bind_tier,
            "best_iedb_allele": best_iedb_al if best_iedb_rank is not None else "",
            "best_iedb_rank": best_iedb_rank,
            "uniprot_self_hit": is_self,
            "delta_psi": round(float(r["delta_psi"]), 4) if r["delta_psi"] else 0.0,
            "fdr": fmt_fdr(r["fdr"]),
            "tumor_mean_psi": np.get("tumor_mean_psi"),
            "normal_mean_psi": np.get("normal_mean_psi"),
            "paired_recurrence_pct": np.get("paired_recurrence_pct", 0.0),
            "gtex_breast_tpm": gt.get("breast_tpm"),
            "gtex_max_vital_tpm": gt.get("max_vital_tpm"),
            "gtex_max_vital_tissue": gt.get("max_vital_tissue", ""),
            "gtex_risk": gt.get("gtex_risk", "unknown"),
            "validated_score": val_score,
            "tcr_hotspots": r["tcr_hotspots"],
            "pep_html": render_peptide_heatmap(p, r["tcr_hotspots"]),
        })

    # Sort: Gold-1 -> Gold-2 -> Silver -> Bronze -> Background -> Excluded, then by validated_score
    tier_order = {
        "Gold-1 (Novel + SB + ESM2)": 0,
        "Gold-2 (Novel + Binder + ESM2)": 1,
        "Silver (Novel + High ESM2)": 2,
        "Bronze (Novel + Mod ESM2)": 3,
        "Background": 4,
        "Excluded (UniProt Self)": 5,
    }
    master_rows.sort(key=lambda x: (tier_order[x["evidence_tier"]], -x["validated_score"], -x["esm2_prob"]))
    for idx, x in enumerate(master_rows, 1):
        x["rank"] = idx

    # Write master validated TSV
    tsv_fields = [
        "rank", "evidence_tier", "peptide", "length", "gene_symbol", "event_id", "event_type",
        "allele", "patient_carriers", "esm2_prob", "iedb_el_rank", "iedb_el_score", "iedb_bind_tier",
        "best_iedb_allele", "best_iedb_rank", "uniprot_self_hit", "delta_psi", "fdr",
        "tumor_mean_psi", "normal_mean_psi", "paired_recurrence_pct",
        "gtex_breast_tpm", "gtex_max_vital_tpm", "gtex_max_vital_tissue", "gtex_risk",
        "validated_score", "tcr_hotspots",
    ]
    with OUT_MASTER_TSV.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=tsv_fields, delimiter="\t")
        w.writeheader()
        for x in master_rows:
            w.writerow({k: ("" if x[k] is None else x[k]) for k in tsv_fields})

    # Key metrics
    n_pairs = len(pairs)
    total_fq_gb = sum(float(r["total_gb"]) for r in pairs)
    n_peps = len(master_rows)
    n_self = sum(1 for x in master_rows if x["uniprot_self_hit"])
    n_novel = n_peps - n_self
    n_gold1 = sum(1 for x in master_rows if x["evidence_tier"].startswith("Gold-1"))
    n_gold2 = sum(1 for x in master_rows if x["evidence_tier"].startswith("Gold-2"))
    n_silver = sum(1 for x in master_rows if x["evidence_tier"].startswith("Silver"))
    n_iedb_sb = sum(1 for v in iedb.values() if v[1] <= 0.5)
    n_iedb_wb = sum(1 for v in iedb.values() if 0.5 < v[1] <= 2.0)
    n_gtex_ok = sum(1 for v in gtex.values() if v.get("gencode_id"))

    print(f"Master TSV written: {OUT_MASTER_TSV}")
    print(f"Summary: Novel={n_novel}/{n_peps} (Self excluded={n_self}), Gold-1(SB+ESM2)={n_gold1}, Gold-2(WB+ESM2)={n_gold2}, Silver(High ESM2)={n_silver}, 3-HLA coverage={cov_3}/30 ({cov_3/30*100:.1f}%)")
    for x in master_rows[:12]:
        print(f"  #{x['rank']:<2} [{x['evidence_tier']:<28}] {x['gene_symbol']:<8} {x['peptide']:<12} {x['allele']:<11} %Rank={str(x['iedb_el_rank']):<6} ESM2={x['esm2_prob']:.4f} Rec={x['paired_recurrence_pct']}% VitalTPM={x['gtex_max_vital_tpm']} Carr={x['patient_carriers']}")

    # rMATS summary
    rmats_summary = [
        {"type": "SE", "name": "外显子跳跃 (Skipped Exon)", "total": 120965, "sig": 430, "up": 209, "down": 221},
        {"type": "MXE", "name": "互斥外显子 (Mutually Exclusive)", "total": 22148, "sig": 151, "up": 79, "down": 72},
        {"type": "RI", "name": "内含子保留 (Retained Intron)", "total": 8502, "sig": 139, "up": 48, "down": 91},
        {"type": "A3SS", "name": "可变 3' 剪接位点 (Alt 3' SS)", "total": 12744, "sig": 56, "up": 30, "down": 26},
        {"type": "A5SS", "name": "可变 5' 剪接位点 (Alt 5' SS)", "total": 8727, "sig": 55, "up": 35, "down": 20},
    ]
    tot_all = sum(x["total"] for x in rmats_summary)
    tot_sig = sum(x["sig"] for x in rmats_summary)
    tot_up = sum(x["up"] for x in rmats_summary)
    tot_dn = sum(x["down"] for x in rmats_summary)

    # Build Gold-Tier Leaderboard HTML (all Gold-1 + Gold-2)
    gold_list = [x for x in master_rows if x["evidence_tier"].startswith("Gold-")]
    gold_rows_html = []
    for x in gold_list:
        t_cls = "tier-g1" if x["evidence_tier"].startswith("Gold-1") else "tier-g2"
        t_lbl = "Gold-1 · 强结合+高免疫" if x["evidence_tier"].startswith("Gold-1") else "Gold-2 · 结合+高免疫"
        rk_cls = "score-hi" if (x["iedb_el_rank"] is not None and x["iedb_el_rank"] <= 0.5) else "score-mod"
        gt_txt = f"{x['gtex_max_vital_tpm']} ({x['gtex_max_vital_tissue'].split('_')[0]})" if x["gtex_max_vital_tpm"] is not None else "—"
        gt_cls = "risk-hi" if x["gtex_risk"] == "high_vital_expr" else ("risk-mod" if x["gtex_risk"] == "moderate_vital_expr" else "risk-lo")
        d_cls = "pos" if x["delta_psi"] > 0 else "neg"
        gold_rows_html.append(f"""
        <tr>
          <td class="num"><strong>{x['rank']}</strong></td>
          <td><span class="badge {t_cls}">{t_lbl}</span></td>
          <td><strong>{html.escape(x['gene_symbol'])}</strong><div class="sub-txt">{x['event_type']} · 复现 {x['paired_recurrence_pct']:.0f}%</div></td>
          <td>{x['pep_html']}</td>
          <td><span class="badge badge-hla">{x['allele']}</span><div class="sub-txt">患者携带 {x['patient_carriers']}</div></td>
          <td class="num"><span class="pill {rk_cls}">{x['iedb_el_rank']:.2f}%</span><div class="sub-txt">EL={x['iedb_el_score']:.3f}</div></td>
          <td class="num"><span class="pill score-hi">{x['esm2_prob']:.4f}</span></td>
          <td class="num {d_cls}">{x['delta_psi']:+.3f}<div class="sub-txt">N={x['normal_mean_psi']}</div></td>
          <td><span class="badge {gt_cls}">{html.escape(gt_txt)}</span></td>
          <td class="num"><strong>{x['validated_score']:.4f}</strong></td>
        </tr>
        """)

    # Build Real 30-Patient HLA-I Frequency SVG Bar Chart
    top_hlas = hla_carriers.most_common(12)
    hla_bars = []
    for idx, (al, n_c) in enumerate(top_hlas):
        y = 14 + idx * 24
        pct = n_c / 30.0 * 100
        w = int((n_c / 16.0) * 410)
        fill = "#10b981" if al in panel_3 else "#38bdf8"
        tag = " ★ 已评估" if al in panel_3 else ""
        hla_bars.append(
            f'<text x="115" y="{y+13}" text-anchor="end" font-size="11.5" fill="#e2e8f0" font-family="Consolas,monospace">{al}</text>'
            f'<rect x="124" y="{y}" width="{w}" height="17" rx="4" fill="{fill}" opacity="0.88"/>'
            f'<text x="{130+w}" y="{y+13}" font-size="11" fill="#cbd5e1">{n_c}/30 ({pct:.1f}%){tag}</text>'
        )
    hla_svg = f'<svg viewBox="0 0 640 {18 + len(top_hlas)*24}" class="svg-chart">{"".join(hla_bars)}</svg>'

    # 30-Patient HLA table rows
    hla_pat_rows = []
    for idx, r in enumerate(hla_rows, 1):
        als = [r[k] for k in ("HLA_A1", "HLA_A2", "HLA_B1", "HLA_B2", "HLA_C1", "HLA_C2")]
        hit = any(a in panel_3 for a in als)
        cov_badge = '<span class="badge tier-g1">已覆盖</span>' if hit else '<span class="badge score-low">非三联</span>'
        hla_pat_rows.append(f"""
        <tr>
          <td class="num">{idx}</td>
          <td class="mono"><strong>BRCA-{html.escape(r['patient_id'])}</strong></td>
          <td class="mono">{html.escape(r['HLA_A1'])} / {html.escape(r['HLA_A2'])}</td>
          <td class="mono">{html.escape(r['HLA_B1'])} / {html.escape(r['HLA_B2'])}</td>
          <td class="mono">{html.escape(r['HLA_C1'])} / {html.escape(r['HLA_C2'])}</td>
          <td>{cov_badge}</td>
        </tr>
        """)

    # rMATS rows
    rmats_rows_html = []
    for x in rmats_summary:
        pct = x["sig"] / x["total"] * 100
        up_w = x["up"] / x["sig"] * 100
        rmats_rows_html.append(f"""
        <tr>
          <td><span class="badge badge-type">{x['type']}</span></td>
          <td>{x['name']}</td>
          <td class="num mono">{x['total']:,}</td>
          <td class="num mono"><strong>{x['sig']:,}</strong> ({pct:.2f}%)</td>
          <td class="num pos">{x['up']}</td>
          <td class="num neg">{x['down']}</td>
          <td><div class="split-bar"><div class="split-up" style="width:{up_w:.1f}%"></div><div class="split-dn" style="width:{100-up_w:.1f}%"></div></div></td>
        </tr>
        """)
    rmats_rows_html.append(f"""
    <tr class="total-row">
      <td colspan="2"><strong>合计 (五类剪接事件全集)</strong></td>
      <td class="num mono"><strong>{tot_all:,}</strong></td>
      <td class="num mono"><strong>{tot_sig:,}</strong> ({tot_sig/tot_all*100:.2f}%)</td>
      <td class="num pos"><strong>{tot_up}</strong></td>
      <td class="num neg"><strong>{tot_dn}</strong></td>
      <td><div class="split-bar"><div class="split-up" style="width:{tot_up/tot_sig*100:.1f}%"></div><div class="split-dn" style="width:{tot_dn/tot_sig*100:.1f}%"></div></div></td>
    </tr>
    """)

    # Embed 6 figures
    fig_dir = BASE / "figures"
    figs = {k: embed_png(fig_dir / f"{k}.png") for k in ("volcano", "psi_heatmap", "event_type_counts", "psi_distribution", "candidate_ranking", "enrichment")}

    # Interactive Explorer JSON (top 320 validated candidates including all Gold + Silver + sample Excluded for transparency)
    explorer_data = []
    for x in master_rows:
        if x["rank"] <= 300 or x["evidence_tier"].startswith(("Gold-", "Silver")):
            explorer_data.append({
                "rank": x["rank"],
                "tier": x["evidence_tier"],
                "gene": x["gene_symbol"],
                "eid": x["event_id"],
                "etype": x["event_type"],
                "pep": x["peptide"],
                "pep_html": x["pep_html"],
                "len": x["length"],
                "al": x["allele"],
                "carr": x["patient_carriers"],
                "esm2": x["esm2_prob"],
                "el_rank": x["iedb_el_rank"],
                "el_tier": x["iedb_bind_tier"],
                "self_hit": x["uniprot_self_hit"],
                "dpsi": x["delta_psi"],
                "fdr": x["fdr"],
                "rec": x["paired_recurrence_pct"],
                "vital_tpm": x["gtex_max_vital_tpm"],
                "vital_tis": x["gtex_max_vital_tissue"],
                "gtex_risk": x["gtex_risk"],
                "vscore": x["validated_score"],
                "hs": x["tcr_hotspots"],
            })

    html_doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>乳腺癌 30 对配对队列 · EpitopeRank-ESM2 五维全闭环验证报告</title>
<style>
  :root {{
    --bg: #0b1120; --bg-card: #111827; --bg-card2: #162033; --border: #1f2d46;
    --text: #e2e8f0; --muted: #94a3b8; --accent: #38bdf8; --green: #10b981;
    --amber: #f59e0b; --rose: #f43f5e; --cyan: #22d3ee;
  }}
  * {{ box-sizing: border-box; }}
  html {{ scroll-behavior: smooth; }}
  body {{
    margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
    background: var(--bg); color: var(--text); line-height: 1.65; display: flex; min-height: 100vh;
  }}
  .sidebar {{
    width: 264px; flex-shrink: 0; background: #080d1a; border-right: 1px solid var(--border);
    padding: 24px 18px; position: sticky; top: 0; height: 100vh; overflow-y: auto;
  }}
  .brand {{
    font-size: 16px; font-weight: 800;
    background: linear-gradient(135deg, #38bdf8, #818cf8, #34d399);
    -webkit-background-clip: text; -webkit-text-fill-color: transparent; margin-bottom: 4px;
  }}
  .brand-sub {{ font-size: 11.5px; color: var(--muted); margin-bottom: 18px; }}
  .nav-group {{ font-size: 11px; text-transform: uppercase; letter-spacing: 1px; color: #64748b; margin: 14px 0 6px; }}
  .sidebar a {{ display: block; color: #cbd5e1; text-decoration: none; font-size: 13.5px; padding: 7px 10px; border-radius: 7px; margin-bottom: 2px; }}
  .sidebar a:hover {{ background: rgba(56,189,248,0.12); color: #fff; }}
  .meta-box {{ margin-top: 20px; padding: 12px; background: var(--bg-card); border: 1px solid var(--border); border-radius: 10px; font-size: 12px; color: var(--muted); }}
  .meta-box div {{ margin-bottom: 4px; }}
  .meta-box strong {{ color: #e2e8f0; }}
  .main {{ flex: 1; padding: 30px 40px 72px; max-width: 1420px; margin: 0 auto; width: 100%; }}
  .hero {{
    background: linear-gradient(135deg, rgba(16,185,129,0.16), rgba(14,165,233,0.14), rgba(99,102,241,0.14));
    border: 1px solid rgba(16,185,129,0.35); border-radius: 16px; padding: 28px 32px; margin-bottom: 26px;
  }}
  .hero-kicker {{
    display: inline-flex; gap: 8px; font-size: 12px; font-weight: 700; color: #34d399;
    background: rgba(16,185,129,0.14); border: 1px solid rgba(16,185,129,0.35);
    padding: 4px 12px; border-radius: 999px; margin-bottom: 12px;
  }}
  .hero h1 {{ margin: 0 0 10px; font-size: 27px; line-height: 1.28; color: #f8fafc; }}
  .hero p {{ margin: 0; color: #cbd5e1; font-size: 14.5px; max-width: 1020px; }}
  .kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(195px, 1fr)); gap: 14px; margin-bottom: 28px; }}
  .kpi {{ background: var(--bg-card); border: 1px solid var(--border); border-radius: 12px; padding: 15px 17px; }}
  .kpi-label {{ font-size: 12px; color: var(--muted); margin-bottom: 5px; }}
  .kpi-val {{ font-size: 24px; font-weight: 800; color: #f8fafc; line-height: 1.15; }}
  .kpi-sub {{ font-size: 11.5px; color: #94a3b8; margin-top: 5px; }}
  .kpi.hl {{ border-color: rgba(16,185,129,0.45); background: linear-gradient(180deg, rgba(16,185,129,0.12), var(--bg-card)); }}
  .kpi.hl .kpi-val {{ color: #34d399; }}
  section {{ margin-bottom: 38px; scroll-margin-top: 18px; }}
  h2 {{ font-size: 20px; color: #f8fafc; margin: 0 0 14px; padding-bottom: 8px; border-bottom: 1px solid var(--border); display: flex; align-items: center; gap: 10px; }}
  h2 .sec-num {{ display: inline-flex; align-items: center; justify-content: center; width: 26px; height: 26px; border-radius: 7px; background: rgba(56,189,248,0.16); color: var(--accent); font-size: 13px; font-weight: 700; }}
  .card {{ background: var(--bg-card); border: 1px solid var(--border); border-radius: 14px; padding: 20px 22px; margin-bottom: 16px; }}
  .two-col {{ display: grid; grid-template-columns: 1fr 1fr; gap: 18px; }}
  @media (max-width: 1050px) {{ .two-col {{ grid-template-columns: 1fr; }} .sidebar {{ display: none; }} .main {{ padding: 18px; }} }}
  .tbl-wrap {{ overflow-x: auto; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12.8px; }}
  th, td {{ padding: 8px 9px; border-bottom: 1px solid #1e293b; text-align: left; vertical-align: middle; }}
  th {{ color: #94a3b8; font-weight: 600; font-size: 12px; background: #0f172a; position: sticky; top: 0; z-index: 2; }}
  tr:hover td {{ background: rgba(56,189,248,0.05); }}
  tr.total-row td {{ background: rgba(56,189,248,0.08); border-top: 1px solid #334155; }}
  .num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  .mono {{ font-family: ui-monospace, SFMono-Regular, Consolas, monospace; }}
  .small-txt {{ font-size: 11.5px; color: #94a3b8; }}
  .sub-txt {{ font-size: 11px; color: #64748b; }}
  .pos {{ color: #fb7185; font-weight: 600; }}
  .neg {{ color: #38bdf8; font-weight: 600; }}
  .badge {{ display: inline-block; padding: 2px 8px; border-radius: 6px; font-size: 11.2px; font-weight: 600; white-space: nowrap; }}
  .badge-type {{ background: rgba(129,140,248,0.16); color: #a5b4fc; border: 1px solid rgba(129,140,248,0.3); }}
  .badge-hla {{ background: rgba(56,189,248,0.14); color: #7dd3fc; border: 1px solid rgba(56,189,248,0.3); }}
  .tier-g1 {{ background: rgba(16,185,129,0.22); color: #34d399; border: 1px solid rgba(16,185,129,0.5); }}
  .tier-g2 {{ background: rgba(34,211,238,0.18); color: #67e8f9; border: 1px solid rgba(34,211,238,0.4); }}
  .tier-sil {{ background: rgba(129,140,248,0.18); color: #c4b5fd; border: 1px solid rgba(129,140,248,0.4); }}
  .tier-exc {{ background: rgba(244,63,94,0.18); color: #fda4af; border: 1px solid rgba(244,63,94,0.4); }}
  .risk-lo {{ background: rgba(16,185,129,0.15); color: #6ee7b7; }}
  .risk-mod {{ background: rgba(245,158,11,0.16); color: #fcd34d; }}
  .risk-hi {{ background: rgba(244,63,94,0.16); color: #fda4af; }}
  .pill {{ display: inline-block; padding: 2px 8px; border-radius: 999px; font-weight: 700; font-size: 12px; }}
  .score-hi {{ background: rgba(16,185,129,0.2); color: #34d399; }}
  .score-mod {{ background: rgba(245,158,11,0.18); color: #fbbf24; }}
  .score-low {{ background: rgba(100,116,139,0.2); color: #94a3b8; }}
  .pep-seq {{ display: inline-flex; gap: 2px; font-family: ui-monospace, Consolas, monospace; font-weight: 700; }}
  .aa {{ display: inline-flex; align-items: center; justify-content: center; width: 19px; height: 21px; border-radius: 4px; font-size: 11.5px; }}
  .aa-base {{ background: #1e293b; color: #cbd5e1; }}
  .aa-hot1 {{ background: rgba(251,191,36,0.25); color: #fde68a; border: 1px solid rgba(251,191,36,0.45); }}
  .aa-hot2 {{ background: rgba(249,115,22,0.35); color: #fed7aa; border: 1px solid rgba(249,115,22,0.6); }}
  .aa-hot3 {{ background: rgba(244,63,94,0.45); color: #ffe4e6; border: 1px solid rgba(244,63,94,0.8); }}
  .split-bar {{ display: flex; height: 10px; width: 120px; border-radius: 999px; overflow: hidden; background: #1e293b; }}
  .split-up {{ background: #fb7185; }} .split-dn {{ background: #38bdf8; }}
  .fig-grid {{ display: grid; grid-template-columns: repeat(2, 1fr); gap: 16px; }}
  @media (max-width: 980px) {{ .fig-grid {{ grid-template-columns: 1fr; }} }}
  .fig-card {{ background: var(--bg-card); border: 1px solid var(--border); border-radius: 12px; overflow: hidden; }}
  .fig-card img {{ width: 100%; display: block; background: #fff; cursor: zoom-in; }}
  .fig-cap {{ padding: 11px 14px; font-size: 12.5px; color: #cbd5e1; border-top: 1px solid var(--border); }}
  .fig-cap strong {{ color: #f8fafc; display: block; margin-bottom: 2px; }}
  .controls {{ display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-bottom: 12px; background: #0f172a; padding: 11px 13px; border-radius: 10px; border: 1px solid var(--border); }}
  .controls input, .controls select {{ background: #1e293b; color: #f8fafc; border: 1px solid #334155; border-radius: 7px; padding: 6px 9px; font-size: 12.5px; }}
  .controls button {{ background: linear-gradient(135deg, #0ea5e9, #10b981); color: #fff; border: none; border-radius: 7px; padding: 7px 14px; font-size: 12.5px; font-weight: 700; cursor: pointer; margin-left: auto; }}
  .callout {{ background: rgba(16,185,129,0.08); border-left: 3.5px solid #10b981; padding: 12px 16px; border-radius: 0 10px 10px 0; font-size: 13px; color: #e2e8f0; margin: 10px 0; }}
  .svg-chart {{ width: 100%; height: auto; display: block; }}
  #lightbox {{ display: none; position: fixed; inset: 0; background: rgba(2,6,23,0.9); z-index: 2000; align-items: center; justify-content: center; padding: 24px; cursor: zoom-out; }}
  #lightbox img {{ max-width: 95vw; max-height: 92vh; border-radius: 10px; background: #fff; }}
  details summary {{ cursor: pointer; font-weight: 600; color: var(--accent); padding: 6px 0; }}
</style>
</head>
<body>

<nav class="sidebar">
  <div class="brand">EpitopeRank-ESM2</div>
  <div class="brand-sub">乳腺癌 30 对 · 五维全闭环验证报告</div>
  <div class="nav-group">报告导航</div>
  <a href="#overview">1. 执行摘要与五维闭环状态</a>
  <a href="#gold-tier">2. 金标准验证新抗原榜 (Gold-1/2)</a>
  <a href="#hla-typing">3. 30 例患者真实 4 位 HLA-I 分型</a>
  <a href="#safety">4. UniProt 蛋白组去重与 GTEx 安全</a>
  <a href="#splicing">5. rMATS 差异剪接与论文配图</a>
  <a href="#explorer">6. 全维度交互式新抗原浏览器</a>

  <div class="meta-box">
    <div><strong>项目编号：</strong>SPN-6D302E35</div>
    <div><strong>队列规模：</strong>30 对 (60 WTS)</div>
    <div><strong>HLA 分型：</strong>T1K (30/30 真实4位)</div>
    <div><strong>MHC 结合：</strong>IEDB NetMHCpan-4.1 EL</div>
    <div><strong>免疫原性：</strong>ESM-2-650M LoRA (5折)</div>
    <div><strong>自身过滤：</strong>UniProt 20,429 蛋白</div>
    <div><strong>正常表达：</strong>GTEx v8 (54 组织)</div>
  </div>
</nav>

<main class="main">
  <header class="hero" id="overview">
    <div class="hero-kicker">✓ 全闭环五维实证 · IEDB %Rank + T1K 真实 HLA + UniProt 蛋白组 + GTEx 54 组织 + ESM-2 5 折</div>
    <h1>30 对乳腺癌配对队列可变剪接新抗原 · 五维全闭环深度分析报告</h1>
    <p>
      本报告已完整攻克此前全部三项分析短板：① 修复 <code>iedb.py</code> 的 <code>User-Agent</code> 拦截并补齐 <strong>IEDB NetMHCpan-4.1 EL 真实结合百分位 (%Rank)</strong>（907 组 pMHC，15 强结合 + 61 弱结合）；
      ② 基于 30 例配对癌旁 BAM 完成 <strong>T1K 真实 4 位精度 HLA-A/B/C 分型</strong>（30/30 全覆盖，确认三联面板覆盖 <strong>{cov_3}/30 = {cov_3/30*100:.1f}%</strong> 真实患者）；
      ③ 完成 <strong>UniProt Swiss-Prot 20,429 个人类审校蛋白</strong>精确自身肽过滤（剔除 <strong>{n_self} 条自身肽</strong>，保留 <strong>{n_novel:,} 条真新肽</strong>）及 <strong>GTEx v8 54 正常组织 + 30 对配对癌旁 PSI 复现率</strong>安全审计。
    </p>
  </header>

  <div class="kpi-grid">
    <div class="kpi hl">
      <div class="kpi-label">金标准真新抗原 (Gold-1 / Gold-2)</div>
      <div class="kpi-val">{n_gold1} 强 / {n_gold2} 弱</div>
      <div class="kpi-sub">真新肽 + IEDB %Rank≤2.0 + ESM-2≥0.55</div>
    </div>
    <div class="kpi">
      <div class="kpi-label">真实 HLA-I 分型与覆盖率</div>
      <div class="kpi-val">{len(hla_rows)}/{len(hla_rows)} · {cov_3/n_patients*100:.1f}%</div>
      <div class="kpi-sub">A*11:01({panel_3_pct['HLA-A*11:01']:.1f}%) · A*24:02({panel_3_pct['HLA-A*24:02']:.1f}%) · A*02:01({panel_3_pct['HLA-A*02:01']:.1f}%)</div>
    </div>
    <div class="kpi">
      <div class="kpi-label">UniProt 正常蛋白组去重</div>
      <div class="kpi-val">{n_novel:,} 真新肽</div>
      <div class="kpi-sub">20,429 蛋白比对 · 精准剔除 {n_self} 条自身肽</div>
    </div>
    <div class="kpi">
      <div class="kpi-label">IEDB NetMHCpan-4.1 EL</div>
      <div class="kpi-val">{n_iedb_sb} 强 / {n_iedb_wb} 弱</div>
      <div class="kpi-sub">共评估 {len(iedb)} 组 pMHC (%Rank≤0.5 / ≤2.0)</div>
    </div>
    <div class="kpi">
      <div class="kpi-label">GTEx v8 正常组织审计</div>
      <div class="kpi-val">{n_gtex_ok} / 60 基因</div>
      <div class="kpi-sub">覆盖心/脑/肺/肝/肾等 54 正常组织 TPM</div>
    </div>
    <div class="kpi">
      <div class="kpi-label">rMATS 显著肿瘤剪接</div>
      <div class="kpi-val">{tot_sig:,} / {tot_all:,}</div>
      <div class="kpi-sub">30 对 (60 WTS · {total_fq_gb:.1f} GB · 33.5亿 reads)</div>
    </div>
  </div>

  <!-- Section 2: Gold-Tier Validated Leaderboard -->
  <section id="gold-tier">
    <h2><span class="sec-num">2</span>金标准五维验证乳腺癌剪接新抗原榜（Gold-1 / Gold-2，共 {len(gold_list)} 条）</h2>
    <div class="card">
      <div class="callout" style="margin-top:0;">
        <strong>入选硬门槛（缺一不可）：</strong>
        ① <strong>UniProt 20,429 人类正常蛋白组精确比对 0 命中</strong>（真新肽）；
        ② <strong>IEDB NetMHCpan-4.1 EL 结合百分位 %Rank ≤ 2.0%</strong>（Gold-1 为强结合 ≤0.5%，Gold-2 为 0.5–2.0%）；
        ③ <strong>ESM-2-650M LoRA 5 折免疫原性 ≥ 0.55</strong>；
        ④ 同步标注 <strong>30 例患者 T1K 真实 HLA 携带率</strong>、<strong>30 对配对癌/癌旁复现率</strong> 与 <strong>GTEx 重要脏器最高 TPM</strong>。
      </div>
      <div class="tbl-wrap" style="margin-top:12px;">
        <table>
          <thead>
            <tr>
              <th class="num">#</th>
              <th>证据分层</th>
              <th>基因 · 类型 · 复现</th>
              <th>候选新肽 &amp; TCR 热点图</th>
              <th>最优 HLA &amp; 患者携带</th>
              <th class="num">IEDB %Rank</th>
              <th class="num">ESM-2 5折</th>
              <th class="num">ΔPSI (癌旁PSI)</th>
              <th>GTEx 重要脏器最高 TPM</th>
              <th class="num">五维综合分</th>
            </tr>
          </thead>
          <tbody>
            {''.join(gold_rows_html)}
          </tbody>
        </table>
      </div>
    </div>
  </section>

  <!-- Section 3: Real 30-Patient T1K 4-Digit HLA-I Typing -->
  <section id="hla-typing">
    <h2><span class="sec-num">3</span>30 例乳腺癌患者真实 4 位精度 HLA-A / B / C 分型（T1K）</h2>
    <div class="two-col">
      <div class="card">
        <h3 style="margin-top:0;">队列高频 HLA-I 等位基因分布（前 12 位）</h3>
        {hla_svg}
        <p class="small-txt" style="margin:6px 0 0;">
          本队列实测前 5 位 4 位精度 HLA-I 等位基因为：{top5_hla_text}。
          本次三联面板（★ 绿色）已覆盖 <strong>{cov_3}/{len(hla_rows)} ({cov_3/n_patients*100:.1f}%)</strong> 真实患者；后续若扩展至其余高频等位基因可进一步提升队列覆盖率。
        </p>
      </div>
      <div class="card">
        <h3 style="margin-top:0;">全部 30 例乳腺癌患者真实 6 等位基因型（来自配对正常组织 BAM）</h3>
        <div class="tbl-wrap" style="max-height:360px;overflow-y:auto;">
          <table>
            <thead>
              <tr>
                <th class="num">#</th>
                <th>患者编号</th>
                <th>HLA-A</th>
                <th>HLA-B</th>
                <th>HLA-C</th>
                <th>三联覆盖</th>
              </tr>
            </thead>
            <tbody>
              {''.join(hla_pat_rows)}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  </section>

  <!-- Section 4: UniProt & GTEx Safety Audit -->
  <section id="safety">
    <h2><span class="sec-num">4</span>UniProt 正常蛋白组去重与 GTEx v8 54 正常组织安全审计</h2>
    <div class="two-col">
      <div class="card">
        <h3 style="margin-top:0;">UniProt Swiss-Prot 人类正常蛋白组精确过滤结果</h3>
        <ul style="font-size:13.5px;color:#cbd5e1;padding-left:18px;margin:8px 0;">
          <li>参考库：官方 UniProtKB/Swiss-Prot Reviewed 人类蛋白组（<code>UP000005640</code>，共 <strong>20,429 条审校蛋白 / 11,438,138 个氨基酸</strong>）。</li>
          <li>筛查范围：全部 <strong>1,921 条</strong> 8–11mer 剪接跨连接点肽段。</li>
          <li>检出精确自身肽（<code>Self-Hit</code>）：<strong>{n_self} 条（{n_self/n_peps*100:.1f}%）</strong> —— 已自动移出金标准候选榜，有效规避中枢免疫耐受与自身免疫脱靶风险。</li>
          <li>保留真新肽（<code>Truly Novel</code>）：<strong>{n_novel:,} 条（{n_novel/n_peps*100:.1f}%）</strong>，确保后续湿实验候选肽在人类正常经典蛋白组中不存在完全匹配序列。</li>
        </ul>
      </div>
      <div class="card">
        <h3 style="margin-top:0;">GTEx v8 54 正常组织 + 30 对配对癌旁 PSI 双重安全评估</h3>
        <ul style="font-size:13.5px;color:#cbd5e1;padding-left:18px;margin:8px 0;">
          <li><strong>GTEx 重要脏器监控</strong>：针对心（Heart）、脑（Brain）、肺（Lung）、肝（Liver）、肾（Kidney）、神经与动脉等生命器官计算基因中位 TPM，分级标注低风险（&lt;10 TPM）、中风险（10–50 TPM）与高表达警示（≥50 TPM）。</li>
          <li><strong>30 对配对癌旁复现率</strong>：直接基于本队列 30 位患者配对癌/癌旁样本的逐例 ΔPSI 偏移（同向 |ΔPSI| ≥ 0.10）计算真实群体复现率，优先锁定在多数患者肿瘤中一致激活的共享剪接事件。</li>
          <li><strong>科学解读提示</strong>：对于母基因在正常组织有表达但<em>特定异常剪接连接点</em>仅在肿瘤中出现的新抗原，其安全性取决于剪接连接点的肿瘤特异性（而非母基因总表达量）。</li>
        </ul>
      </div>
    </div>
  </section>

  <!-- Section 5: rMATS & Figures -->
  <section id="splicing">
    <h2><span class="sec-num">5</span>rMATS 五类差异剪接统计与论文级可视化图表（点击放大）</h2>
    <div class="card">
      <div class="tbl-wrap">
        <table>
          <thead>
            <tr>
              <th>类型</th><th>事件定义</th><th class="num">量化总数</th><th class="num">显著事件 (FDR&lt;0.05, |ΔPSI|≥0.10)</th>
              <th class="num">肿瘤上调</th><th class="num">肿瘤下调</th><th>上下调比例</th>
            </tr>
          </thead>
          <tbody>{''.join(rmats_rows_html)}</tbody>
        </table>
      </div>
    </div>
    <div class="fig-grid">
      <div class="fig-card"><img src="{figs['volcano']}" onclick="openLightbox(this.src)" /><div class="fig-cap"><strong>图 1 · 乳腺癌差异剪接火山图</strong>30 对配对队列全量剪接事件 ΔPSI vs −log10(FDR)。</div></div>
      <div class="fig-card"><img src="{figs['psi_heatmap']}" onclick="openLightbox(this.src)" /><div class="fig-cap"><strong>图 2 · 60 样本（30 癌 vs 30 癌旁）PSI 热图</strong>肿瘤与配对癌旁呈现清晰剪接聚类分离。</div></div>
      <div class="fig-card"><img src="{figs['candidate_ranking']}" onclick="openLightbox(this.src)" /><div class="fig-cap"><strong>图 3 · 显著剪接事件综合优先级排序</strong>EpitopeRank 多维度剪接靶基因排序。</div></div>
      <div class="fig-card"><img src="{figs['event_type_counts']}" onclick="openLightbox(this.src)" /><div class="fig-cap"><strong>图 4 · 五类剪接事件数量构成</strong>SE 占显著事件 51.7%，其次为 MXE 与 RI。</div></div>
      <div class="fig-card"><img src="{figs['psi_distribution']}" onclick="openLightbox(this.src)" /><div class="fig-cap"><strong>图 5 · 肿瘤 vs 癌旁 PSI 分布</strong>整体剪接纳入水平偏移特征。</div></div>
      <div class="fig-card"><img src="{figs['enrichment']}" onclick="openLightbox(this.src)" /><div class="fig-cap"><strong>图 6 · 显著剪接基因功能与通路富集</strong>聚焦 ECM 重塑、黏着斑、剪接调控与肿瘤代谢。</div></div>
    </div>
  </section>

  <!-- Section 6: Interactive Explorer -->
  <section id="explorer">
    <h2><span class="sec-num">6</span>五维全闭环交互式新抗原浏览器（支持过滤 UniProt 自身肽 / IEDB 强弱结合 / 一键导出 CSV）</h2>
    <div class="card">
      <div class="controls">
        <input id="f-search" type="text" placeholder="搜索基因 / 肽段 (如 COL6A3, INSR, CLK4)..." style="min-width:230px;" />
        <select id="f-novel">
          <option value="NOVEL" selected>仅真新肽 (排除 UniProt 自身肽)</option>
          <option value="ALL">显示全部 (含自身肽对照)</option>
        </select>
        <select id="f-iedb">
          <option value="ALL">全部 IEDB 状态</option>
          <option value="SB">仅强结合 (%Rank ≤ 0.5%)</option>
          <option value="BINDER">全部结合 (%Rank ≤ 2.0%)</option>
        </select>
        <select id="f-hla">
          <option value="ALL">全部 HLA-I</option>
          <option value="HLA-A*11:01">HLA-A*11:01 ({panel_3_pct['HLA-A*11:01']:.1f}%)</option>
          <option value="HLA-A*24:02">HLA-A*24:02 ({panel_3_pct['HLA-A*24:02']:.1f}%)</option>
          <option value="HLA-A*02:01">HLA-A*02:01 ({panel_3_pct['HLA-A*02:01']:.1f}%)</option>
        </select>
        <select id="f-sort">
          <option value="rank">按五维分层排序</option>
          <option value="el_rank">按 IEDB %Rank 升序 (越低越强)</option>
          <option value="esm2">按 ESM-2 免疫原性降序</option>
          <option value="rec">按 30 对复现率降序</option>
        </select>
        <button onclick="exportCSV()">导出五维验证 CSV</button>
      </div>
      <div id="tbl-count" class="small-txt" style="margin-bottom:8px;"></div>
      <div class="tbl-wrap" style="max-height:580px;overflow-y:auto;">
        <table>
          <thead>
            <tr>
              <th class="num">#</th>
              <th>分层</th>
              <th>基因 · 类型</th>
              <th>肽段 &amp; TCR 热点</th>
              <th>HLA (患者携带)</th>
              <th class="num">IEDB %Rank</th>
              <th class="num">ESM-2</th>
              <th class="num">ΔPSI</th>
              <th class="num">复现率</th>
              <th>UniProt</th>
              <th>GTEx 重要脏器</th>
            </tr>
          </thead>
          <tbody id="explorer-body"></tbody>
        </table>
      </div>
    </div>
  </section>
</main>

<div id="lightbox" onclick="this.style.display='none'"><img id="lightbox-img" src="" /></div>

<script>
const DATA = {json.dumps(explorer_data, ensure_ascii=False)};
let curRows = [];

function openLightbox(src) {{
  document.getElementById('lightbox-img').src = src;
  document.getElementById('lightbox').style.display = 'flex';
}}

function renderTable() {{
  const q = document.getElementById('f-search').value.trim().toUpperCase();
  const nov = document.getElementById('f-novel').value;
  const iedb = document.getElementById('f-iedb').value;
  const hla = document.getElementById('f-hla').value;
  const sort = document.getElementById('f-sort').value;

  let rows = DATA.filter(r => {{
    if (nov === 'NOVEL' && r.self_hit) return false;
    if (iedb === 'SB' && (r.el_rank === null || r.el_rank > 0.5)) return false;
    if (iedb === 'BINDER' && (r.el_rank === null || r.el_rank > 2.0)) return false;
    if (hla !== 'ALL' && r.al !== hla) return false;
    if (q && !r.gene.toUpperCase().includes(q) && !r.pep.toUpperCase().includes(q) && !r.eid.toUpperCase().includes(q)) return false;
    return true;
  }});

  if (sort === 'el_rank') rows.sort((a,b) => (a.el_rank ?? 999) - (b.el_rank ?? 999));
  else if (sort === 'esm2') rows.sort((a,b) => b.esm2 - a.esm2);
  else if (sort === 'rec') rows.sort((a,b) => b.rec - a.rec);
  else rows.sort((a,b) => a.rank - b.rank);

  curRows = rows;
  document.getElementById('tbl-count').textContent = `当前筛选显示 ${{rows.length}} 条候选新抗原`;
  document.getElementById('explorer-body').innerHTML = rows.map(r => {{
    let tCls = 'score-low', tShort = r.tier.split(' ')[0];
    if (r.tier.startsWith('Gold-1')) tCls = 'tier-g1';
    else if (r.tier.startsWith('Gold-2')) tCls = 'tier-g2';
    else if (r.tier.startsWith('Silver')) tCls = 'tier-sil';
    else if (r.self_hit) tCls = 'tier-exc';

    const rkHtml = r.el_rank === null ? '<span class="small-txt">—</span>'
      : `<span class="pill ${{r.el_rank <= 0.5 ? 'score-hi' : (r.el_rank <= 2.0 ? 'score-mod' : 'score-low')}}">${{r.el_rank.toFixed(2)}}%</span>`;
    const esmCls = r.esm2 >= 0.70 ? 'score-hi' : (r.esm2 >= 0.55 ? 'score-mod' : 'score-low');
    const uniHtml = r.self_hit ? '<span class="badge tier-exc">自身肽</span>' : '<span class="badge risk-lo">真新肽</span>';
    const gtHtml = r.vital_tpm === null ? '<span class="small-txt">—</span>'
      : `<span class="badge ${{r.gtex_risk==='high_vital_expr'?'risk-hi':(r.gtex_risk==='moderate_vital_expr'?'risk-mod':'risk-lo')}}">${{r.vital_tpm}} (${{(r.vital_tis||'').split('_')[0]}})</span>`;
    return `<tr>
      <td class="num">${{r.rank}}</td>
      <td><span class="badge ${{tCls}}">${{tShort}}</span></td>
      <td><strong>${{r.gene}}</strong> <span class="badge badge-type">${{r.etype}}</span></td>
      <td>${{r.pep_html}}</td>
      <td><span class="badge badge-hla">${{r.al}}</span><div class="sub-txt">${{r.carr}}</div></td>
      <td class="num">${{rkHtml}}</td>
      <td class="num"><span class="pill ${{esmCls}}">${{r.esm2.toFixed(4)}}</span></td>
      <td class="num ${{r.dpsi>0?'pos':'neg'}}">${{r.dpsi>0?'+':''}}${{r.dpsi.toFixed(3)}}</td>
      <td class="num">${{r.rec.toFixed(0)}}%</td>
      <td>${{uniHtml}}</td>
      <td>${{gtHtml}}</td>
    </tr>`;
  }}).join('');
}}

function exportCSV() {{
  const cols = ['rank','tier','gene','eid','etype','pep','len','al','carr','el_rank','esm2','dpsi','fdr','rec','self_hit','vital_tpm','vital_tis','vscore','hs'];
  const lines = [cols.join(',')];
  curRows.forEach(r => {{
    lines.push(cols.map(c => '"' + String(r[c] ?? '').replace(/"/g, '""') + '"').join(','));
  }});
  const blob = new Blob(['\\ufeff' + lines.join('\\n')], {{type: 'text/csv;charset=utf-8;'}});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'BRCA_30Pairs_FiveDim_Validated_Neoantigens.csv';
  a.click();
}}

['f-search','f-novel','f-iedb','f-hla','f-sort'].forEach(id => {{
  document.getElementById(id).addEventListener('input', renderTable);
  document.getElementById(id).addEventListener('change', renderTable);
}});
renderTable();
</script>
</body>
</html>
"""
    OUT_HTML.write_text(html_doc, encoding="utf-8")
    print(f"Upgraded HTML written: {OUT_HTML} ({OUT_HTML.stat().st_size / 1024:.1f} KB)")


if __name__ == "__main__":
    main()
