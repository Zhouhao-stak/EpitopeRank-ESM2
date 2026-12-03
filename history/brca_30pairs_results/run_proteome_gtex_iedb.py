#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Local Windows script to perform:
1. Official UniProt Swiss-Prot Reviewed Human Proteome (UP000005640) self-peptide filtering
2. GTEx v10 / v8 54-tissue normal expression safety lookup (vital organs + breast)
3. IEDB NetMHCpan-4.1 EL real pMHC binding %Rank & score (with browser User-Agent!)
"""
from __future__ import annotations

import csv
import gzip
import json
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

BASE = Path(__file__).resolve().parent
REF_DIR = BASE / "ref_cache"
REF_DIR.mkdir(parents=True, exist_ok=True)
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}


def download_uniprot_human() -> Path:
    fa_gz = REF_DIR / "uniprot_human_reviewed.fasta.gz"
    if fa_gz.is_file() and fa_gz.stat().st_size > 2_000_000:
        print(f"[UniProt] Using cached {fa_gz} ({fa_gz.stat().st_size/1e6:.1f} MB)", flush=True)
        return fa_gz
    url = "https://rest.uniprot.org/uniprotkb/stream?compressed=true&format=fasta&query=(organism_id:9606)+AND+(reviewed:true)"
    print(f"[UniProt] Downloading official Human Swiss-Prot Reviewed Proteome...", flush=True)
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=120) as r, fa_gz.open("wb") as out:
        while True:
            chunk = r.read(1 << 16)
            if not chunk:
                break
            out.write(chunk)
    print(f"[UniProt] Downloaded {fa_gz.stat().st_size/1e6:.2f} MB", flush=True)
    return fa_gz


def run_proteome_filter(peptides: list[str]) -> dict[str, dict]:
    fa_gz = download_uniprot_human()
    # Index all 8-11mers present in human reviewed proteome? Faster: check substring via k-mer set of candidate lengths!
    # Wait: 20,400 human proteins ~11.4M aa -> building a set of 8-11mers uses ~2GB RAM; even faster:
    # Group candidate peptides by length and check against concatenated proteome OR use Aho-Corasick/sliding k-mer for 8-11mers
    # Actually 1,921 peptides against 20,400 proteins: concatenating proteome into one string (~11.4 MB) with '|' separator
    # makes `pep in full_proteome` in C take ~0.002s per peptide -> 1,921 peptides take ~3 seconds total!
    t0 = time.time()
    seqs = []
    cur = []
    n_prot = 0
    with gzip.open(fa_gz, "rt", encoding="utf-8", errors="ignore") as f:
        for line in f:
            if line.startswith(">"):
                if cur:
                    seqs.append("".join(cur))
                    cur = []
                n_prot += 1
            else:
                cur.append(line.strip())
        if cur:
            seqs.append("".join(cur))
    big_str = "|".join(seqs)
    print(f"[UniProt] Loaded {n_prot:,} reviewed human proteins ({len(big_str):,} aa) in {time.time()-t0:.1f}s", flush=True)

    t1 = time.time()
    res = {}
    n_self = 0
    for p in peptides:
        hit = p in big_str
        if hit:
            n_self += 1
        res[p] = {"uniprot_self_hit": hit}
    print(f"[UniProt] Screened {len(peptides)} peptides in {time.time()-t1:.1f}s: exact_self_hit={n_self}, truly_novel={len(peptides)-n_self}", flush=True)
    return res


def fetch_gtex_gene(symbol: str) -> tuple[str, dict]:
    # 1. Resolve gene symbol -> gencodeId via GTEx reference API
    url1 = f"https://gtexportal.org/api/v2/reference/gene?geneId={urllib.parse.quote(symbol)}&gencodeVersion=v26&genomeBuild=GRCh38%2Fhg38"
    try:
        with urllib.request.urlopen(urllib.request.Request(url1, headers=HEADERS), timeout=20) as r:
            d1 = json.loads(r.read().decode("utf-8"))
        items = d1.get("data") or []
        gid = None
        for it in items:
            if it.get("geneSymbol", "").upper() == symbol.upper():
                gid = it.get("gencodeId")
                break
        if not gid and items:
            gid = items[0].get("gencodeId")
        if not gid:
            return symbol, {"gencode_id": "", "breast_tpm": None, "max_vital_tpm": None, "max_vital_tissue": "", "max_normal_tpm": None, "max_normal_tissue": "", "gtex_risk": "unknown"}

        url2 = f"https://gtexportal.org/api/v2/expression/medianGeneExpression?gencodeId={urllib.parse.quote(gid)}&datasetId=gtex_v8&itemsPerPage=100"
        with urllib.request.urlopen(urllib.request.Request(url2, headers=HEADERS), timeout=20) as r:
            d2 = json.loads(r.read().decode("utf-8"))
        tissues = d2.get("data") or []
        vital_kw = ("Heart", "Brain", "Lung", "Liver", "Kidney", "Nerve", "Artery")
        breast_tpm = None
        max_vital = (-1.0, "")
        max_all = (-1.0, "")
        for t in tissues:
            tid = t.get("tissueSiteDetailId", "")
            val = float(t.get("median", 0.0))
            if "Breast" in tid:
                breast_tpm = round(val, 2)
            if val > max_all[0]:
                max_all = (round(val, 2), tid)
            if any(k in tid for k in vital_kw) and val > max_vital[0]:
                max_vital = (round(val, 2), tid)
        risk = "low"
        if max_vital[0] >= 50:
            risk = "high_vital_expr"
        elif max_vital[0] >= 10:
            risk = "moderate_vital_expr"
        return symbol, {
            "gencode_id": gid,
            "breast_tpm": breast_tpm,
            "max_vital_tpm": max_vital[0] if max_vital[0] >= 0 else None,
            "max_vital_tissue": max_vital[1],
            "max_normal_tpm": max_all[0] if max_all[0] >= 0 else None,
            "max_normal_tissue": max_all[1],
            "gtex_risk": risk,
        }
    except Exception as e:
        return symbol, {"gencode_id": "", "breast_tpm": None, "max_vital_tpm": None, "max_vital_tissue": "", "max_normal_tpm": None, "max_normal_tissue": "", "gtex_risk": f"err:{type(e).__name__}"}


def run_gtex_lookup(genes: list[str]) -> dict[str, dict]:
    cache = REF_DIR / "gtex_v8_genes.json"
    existing = json.loads(cache.read_text(encoding="utf-8")) if cache.is_file() else {}
    todo = [g for g in genes if g and g not in existing]
    if todo:
        print(f"[GTEx] Querying GTEx v8 54-tissue median TPM for {len(todo)} BRCA genes...", flush=True)
        with ThreadPoolExecutor(max_workers=6) as ex:
            for g, info in ex.map(lambda x: fetch_gtex_gene(x), todo):
                existing[g] = info
        cache.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")
    ok = sum(1 for g in genes if existing.get(g, {}).get("gencode_id"))
    print(f"[GTEx] Resolved {ok}/{len(genes)} genes across 54 GTEx normal tissues.", flush=True)
    return existing


def run_iedb_batch(peps_by_len: dict[int, list[str]], alleles: list[str]) -> dict[tuple[str, str], tuple[float, float]]:
    """Query IEDB NetMHCpan-4.1 EL cleanly in batches by length & allele."""
    cache_path = REF_DIR / "iedb_netmhcpan_el_cache.json"
    cache: dict[str, list[float]] = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.is_file() else {}

    tasks = []
    BATCH = 60
    for length, plist in sorted(peps_by_len.items()):
        for al in alleles:
            missing = [p for p in plist if f"{p}|{al}" not in cache]
            for i in range(0, len(missing), BATCH):
                tasks.append((length, al, missing[i:i+BATCH]))

    if tasks:
        print(f"[IEDB] Querying NetMHCpan-4.1 EL for {len(tasks)} batches ({sum(len(t[2]) for t in tasks)} pMHC pairs)...", flush=True)

        def call_one(task):
            length, al, chunk = task
            fasta = "".join(f">p{i}\n{p}\n" for i, p in enumerate(chunk))
            body = urllib.parse.urlencode({
                "method": "netmhcpan_el",
                "sequence_text": fasta,
                "allele": al,
                "length": str(length),
            }).encode("utf-8")
            for attempt in range(3):
                try:
                    req = urllib.request.Request(
                        "https://tools-cluster-interface.iedb.org/tools_api/mhci/",
                        data=body,
                        headers=HEADERS,
                    )
                    with urllib.request.urlopen(req, timeout=60) as r:
                        txt = r.read().decode("utf-8", errors="ignore")
                    out = {}
                    lines = [ln for ln in txt.splitlines() if ln.strip()]
                    if len(lines) >= 2:
                        hdr = lines[0].split("\t")
                        idx_p = hdr.index("peptide")
                        idx_s = hdr.index("score")
                        idx_r = hdr.index("percentile_rank")
                        for ln in lines[1:]:
                            cols = ln.split("\t")
                            if len(cols) > max(idx_p, idx_s, idx_r):
                                out[f"{cols[idx_p]}|{al}"] = [float(cols[idx_s]), float(cols[idx_r])]
                    return out
                except Exception as e:
                    if attempt == 2:
                        print(f"  [IEDB WARN] {al} len={length} failed: {e}", flush=True)
                        return {}
                    time.sleep(2 * (attempt + 1))
            return {}

        done = 0
        with ThreadPoolExecutor(max_workers=4) as ex:
            futs = [ex.submit(call_one, t) for t in tasks]
            for fut in as_completed(futs):
                cache.update(fut.result())
                done += 1
                if done % 10 == 0 or done == len(tasks):
                    print(f"  [IEDB] Completed {done}/{len(tasks)} batches (total cached={len(cache)})", flush=True)
        cache_path.write_text(json.dumps(cache), encoding="utf-8")

    return {tuple(k.split("|", 1)): (v[0], v[1]) for k, v in cache.items()}


def main() -> None:
    with (BASE / "brca_esm2_ranked_neoantigens.tsv").open(encoding="utf-8") as f:
        ranked = list(csv.DictReader(f, delimiter="\t"))

    all_peps = [r["peptide"] for r in ranked]
    all_genes = sorted({r["gene_symbol"] for r in ranked if r["gene_symbol"]})

    # 1. UniProt Swiss-Prot Reviewed Human Proteome self-peptide filter (all 1,921 peptides!)
    prot_res = run_proteome_filter(all_peps)
    (REF_DIR / "uniprot_filter_1921.json").write_text(json.dumps(prot_res), encoding="utf-8")

    # 2. GTEx v8 54-tissue normal expression lookup (all 67 genes!)
    run_gtex_lookup(all_genes)

    # 3. IEDB NetMHCpan-4.1 EL for top 300 novel peptides (including ALL 58 ESM-2 >= 0.70 + Top 250 combined)
    focus_peps = []
    seen = set()
    for r in ranked:
        if int(r["rank"]) <= 300 or float(r["esm2_prob"]) >= 0.60:
            p = r["peptide"]
            if p not in seen:
                seen.add(p)
                focus_peps.append(p)
    peps_by_len: dict[int, list[str]] = {}
    for p in focus_peps:
        peps_by_len.setdefault(len(p), []).append(p)

    iedb = run_iedb_batch(peps_by_len, ["HLA-A*02:01", "HLA-A*11:01", "HLA-A*24:02"])
    strong = sum(1 for v in iedb.values() if v[1] <= 0.5)
    weak = sum(1 for v in iedb.values() if 0.5 < v[1] <= 2.0)
    print(f"[IEDB SUMMARY] Total pMHC scored={len(iedb)}, Strong binders (%Rank<=0.5)={strong}, Weak binders (0.5-2.0)={weak}", flush=True)


if __name__ == "__main__":
    main()
