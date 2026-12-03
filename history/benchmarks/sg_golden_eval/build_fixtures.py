# -*- coding: utf-8 -*-
"""Generate 100% synthetic, offline, mathematically exact Golden Set fixtures (G01-G15).

All coordinates strictly follow:
- FASTA / GTF: 1-based inclusive [start, end]
- rMATS-turbo: 0-based half-open [start_0base, end)  (so start_0base = gtf_start - 1, end = gtf_end)
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
FIXTURES_DIR = BASE_DIR / "fixtures"

COMPLEMENT = str.maketrans("ACGTNacgtn", "TGCANtgcan")
AA_TO_CODON = {
    "A": "GCT", "C": "TGC", "D": "GAC", "E": "GAA", "F": "TTC",
    "G": "GGT", "H": "CAC", "I": "ATC", "K": "AAG", "L": "CTG",
    "M": "ATG", "N": "AAC", "P": "CCG", "Q": "CAG", "R": "CGT",
    "S": "TCT", "T": "ACC", "V": "GTT", "W": "TGG", "Y": "TAC",
    "*": "TAA",
}
CODON_TO_AA = {
    a + b + c: aa
    for (a, b, c), aa in zip(
        ((x, y, z) for x in "TCAG" for y in "TCAG" for z in "TCAG"),
        "FFLLSSSSYY**CC*WLLLLPPPPHHQQRRRRIIIMTTTTNNKKSSRRVVVVAAAADDEEGGGG",
    )
}


def revcomp(seq: str) -> str:
    return seq.translate(COMPLEMENT)[::-1]


def aa_to_dna(aa_seq: str) -> str:
    return "".join(AA_TO_CODON[ch] for ch in aa_seq)


def translate_dna(dna: str) -> str:
    dna = dna[: len(dna) // 3 * 3]
    aa = "".join(CODON_TO_AA[dna[i : i + 3]] for i in range(0, len(dna), 3))
    return aa.split("*", 1)[0]


def expected_junction_9mers(ref_cds: str, alt_cds: str, junction_nt: int) -> list[str]:
    ref_p = translate_dna(ref_cds)
    alt_p = translate_dna(alt_cds)
    left_aa = (junction_nt - 1) // 3
    right_aa = junction_nt // 3
    if right_aa >= len(alt_p):
        return []
    out = []
    for start in range(max(0, right_aa - 9 + 1), min(left_aa, len(alt_p) - 9) + 1):
        pep = alt_p[start : start + 9]
        if len(pep) == 9 and pep not in ref_p:
            out.append(pep)
    return out


def expected_downstream_9mers(ref_cds: str, alt_cds: str, junction_nt: int) -> list[str]:
    """Non-junction-spanning novel 9-mers strictly downstream of junction_nt."""
    ref_p = translate_dna(ref_cds)
    alt_p = translate_dna(alt_cds)
    right_aa = junction_nt // 3
    out = []
    for start in range(right_aa + 1, len(alt_p) - 9 + 1):
        pep = alt_p[start : start + 9]
        if len(pep) == 9 and pep not in ref_p:
            out.append(pep)
    return out


class SyntheticGenomeBuilder:
    """Append synthetic gene loci onto chr1 with clean spacer padding."""

    def __init__(self) -> None:
        self.chunks: list[str] = ["A" * 100]  # 1..100 padding
        self.pos = 100
        self.gtf_rows: list[str] = []

    def pad(self, n: int = 100, base: str = "A") -> None:
        self.chunks.append(base * n)
        self.pos += n

    def add_seq(self, seq: str) -> tuple[int, int]:
        """Append genomic + strand sequence; return 1-based inclusive (start, end)."""
        start = self.pos + 1
        self.chunks.append(seq)
        self.pos += len(seq)
        return start, self.pos

    def add_cds_gtf(
        self,
        chrom: str,
        start: int,
        end: int,
        strand: str,
        phase: int,
        gene_id: str,
        gene_name: str,
        transcript_id: str,
    ) -> None:
        attrs = (
            f'gene_id "{gene_id}"; transcript_id "{transcript_id}"; '
            f'gene_name "{gene_name}"; gene_biotype "protein_coding"; '
            f'transcript_biotype "protein_coding";'
        )
        self.gtf_rows.append(
            "\t".join([chrom, "synthetic", "CDS", str(start), str(end), ".", strand, str(phase), attrs])
        )

    def write(self, fasta_path: Path, gtf_path: Path) -> None:
        seq = "".join(self.chunks)
        lines = [">chr1"] + [seq[i : i + 80] for i in range(0, len(seq), 80)]
        fasta_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        gtf_path.write_text("\n".join(self.gtf_rows) + "\n", encoding="utf-8")


def write_rmats_table(path: Path, headers: list[str], rows: list[list[object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(headers)
        for r in rows:
            w.writerow(r)


def main() -> None:
    FIXTURES_DIR.mkdir(parents=True, exist_ok=True)
    gb = SyntheticGenomeBuilder()
    cases: dict[str, dict] = {}

    # ------------------------------------------------------------------
    # G01: SE (+ strand, in-frame)
    # ------------------------------------------------------------------
    e1_dna = aa_to_dna("MAAAACCCCGGG")        # 36 nt (12 aa)
    e2_dna = aa_to_dna("DDDDDEEEEE")          # 30 nt (10 aa) - skipped exon
    e3_dna = aa_to_dna("FFFFFHHHHHKK")        # 36 nt (12 aa)
    g01_e1 = gb.add_seq(e1_dna)
    gb.pad(40, "C")
    g01_e2 = gb.add_seq(e2_dna)
    gb.pad(40, "G")
    g01_e3 = gb.add_seq(e3_dna)
    for seg in (g01_e1, g01_e2, g01_e3):
        gb.add_cds_gtf("chr1", seg[0], seg[1], "+", 0, "ENSG00000900001", "GENE_SE_POS", "ENST00000900001.1")
    write_rmats_table(
        FIXTURES_DIR / "rmats_g01_se" / "SE.MATS.JC.txt",
        [
            "ID", "GeneID", "geneSymbol", "chr", "strand",
            "exonStart_0base", "exonEnd", "upstreamES", "upstreamEE", "downstreamES", "downstreamEE",
            "IJC_SAMPLE_1", "SJC_SAMPLE_1", "IJC_SAMPLE_2", "SJC_SAMPLE_2",
            "IncFormLen", "SkipFormLen", "PValue", "FDR", "IncLevel1", "IncLevel2", "IncLevelDifference",
        ],
        [[
            1, "ENSG00000900001", "GENE_SE_POS", "chr1", "+",
            g01_e2[0] - 1, g01_e2[1], g01_e1[0] - 1, g01_e1[1], g01_e3[0] - 1, g01_e3[1],
            "10,12", "45,50", "55,60", "5,6",
            120, 90, "1e-6", "0.001", "0.18,0.19", "0.90,0.89", "-0.71",
        ]],
    )
    g01_ref = e1_dna + e2_dna + e3_dna
    g01_alt = e1_dna + e3_dna
    cases["G01"] = {
        "id": "G01",
        "name": "SE (+ strand) 跨新连接 9-mer 精确生成",
        "event_type": "SE",
        "strand": "+",
        "event_id": "SE:1",
        "rmats_dir": "fixtures/rmats_g01_se",
        "expected_junction_nt": 36,
        "expected_9mers": expected_junction_9mers(g01_ref, g01_alt, 36),
    }

    # ------------------------------------------------------------------
    # G02: RI (- strand, in-frame intron retention)
    # On - strand, Exon 1 (5' in transcript) has HIGHER genomic coordinates than Exon 2.
    # ------------------------------------------------------------------
    gb.pad(100, "A")
    ri_e1_coding = aa_to_dna("MLLLLNNNNPPP")  # 36 nt (12 aa) -> placed at HIGHER genomic coords
    ri_intron_coding = aa_to_dna("QQQQQRRRR") # 27 nt (9 aa)  -> retained intron
    ri_e2_coding = aa_to_dna("SSSSSTTTTTVV")  # 36 nt (12 aa) -> placed at LOWER genomic coords
    # Genomic order (ascending): e2_genomic, intron_genomic, e1_genomic
    g02_e2 = gb.add_seq(revcomp(ri_e2_coding))
    g02_intron = gb.add_seq(revcomp(ri_intron_coding))
    g02_e1 = gb.add_seq(revcomp(ri_e1_coding))
    gb.add_cds_gtf("chr1", g02_e1[0], g02_e1[1], "-", 0, "ENSG00000900002", "GENE_RI_NEG", "ENST00000900002.1")
    gb.add_cds_gtf("chr1", g02_e2[0], g02_e2[1], "-", 0, "ENSG00000900002", "GENE_RI_NEG", "ENST00000900002.1")
    # Standard rMATS RI coordinates: upstreamES/EE = lower genomic exon, downstreamES/EE = higher genomic exon
    write_rmats_table(
        FIXTURES_DIR / "rmats_g02_ri" / "RI.MATS.JC.txt",
        [
            "ID", "GeneID", "geneSymbol", "chr", "strand",
            "riExonStart_0Base", "riExonEnd", "upstreamES", "upstreamEE", "downstreamES", "downstreamEE",
            "IJC_SAMPLE_1", "SJC_SAMPLE_1", "IJC_SAMPLE_2", "SJC_SAMPLE_2",
            "IncFormLen", "SkipFormLen", "PValue", "FDR", "IncLevel1", "IncLevel2", "IncLevelDifference",
        ],
        [[
            2, "ENSG00000900002", "GENE_RI_NEG", "chr1", "-",
            g02_e2[0] - 1, g02_e1[1], g02_e2[0] - 1, g02_e2[1], g02_e1[0] - 1, g02_e1[1],
            "40,42", "10,11", "5,6", "50,55",
            127, 100, "1e-5", "0.002", "0.78,0.77", "0.09,0.10", "0.68",
        ]],
    )
    g02_ref = ri_e1_coding + ri_e2_coding
    g02_alt = ri_e1_coding + ri_intron_coding + ri_e2_coding
    cases["G02"] = {
        "id": "G02",
        "name": "RI (- strand) 跨新连接 9-mer 精确生成",
        "event_type": "RI",
        "strand": "-",
        "event_id": "RI:2",
        "rmats_dir": "fixtures/rmats_g02_ri",
        "expected_junction_nt": 36,
        "expected_9mers": expected_junction_9mers(g02_ref, g02_alt, 36),
    }

    # ------------------------------------------------------------------
    # G03: A5SS (+ strand, long exon shortened by 12 nt = 4 aa)
    # ------------------------------------------------------------------
    gb.pad(100, "A")
    a5_short = aa_to_dna("MWWWWYYYYCCC")     # 36 nt (12 aa)
    a5_diff = aa_to_dna("KKKK")              # 12 nt (4 aa) - removed in short form
    a5_flank = aa_to_dna("IIIIIMMMMMGG")     # 36 nt (12 aa)
    g03_e1_long = gb.add_seq(a5_short + a5_diff)
    g03_e1_short_end = g03_e1_long[0] + len(a5_short) - 1
    gb.pad(40, "T")
    g03_flank = gb.add_seq(a5_flank)
    gb.add_cds_gtf("chr1", g03_e1_long[0], g03_e1_long[1], "+", 0, "ENSG00000900003", "GENE_A5SS_POS", "ENST00000900003.1")
    gb.add_cds_gtf("chr1", g03_flank[0], g03_flank[1], "+", 0, "ENSG00000900003", "GENE_A5SS_POS", "ENST00000900003.1")
    write_rmats_table(
        FIXTURES_DIR / "rmats_g03_a5ss" / "A5SS.MATS.JC.txt",
        [
            "ID", "GeneID", "geneSymbol", "chr", "strand",
            "longExonStart_0base", "longExonEnd", "shortES", "shortEE", "flankingES", "flankingEE",
            "IJC_SAMPLE_1", "SJC_SAMPLE_1", "IJC_SAMPLE_2", "SJC_SAMPLE_2",
            "IncFormLen", "SkipFormLen", "PValue", "FDR", "IncLevel1", "IncLevel2", "IncLevelDifference",
        ],
        [[
            3, "ENSG00000900003", "GENE_A5SS_POS", "chr1", "+",
            g03_e1_long[0] - 1, g03_e1_long[1], g03_e1_long[0] - 1, g03_e1_short_end,
            g03_flank[0] - 1, g03_flank[1],
            "15,14", "45,48", "55,58", "8,9",
            112, 100, "2e-5", "0.003", "0.22,0.20", "0.86,0.85", "-0.65",
        ]],
    )
    g03_ref = a5_short + a5_diff + a5_flank
    g03_alt = a5_short + a5_flank
    cases["G03"] = {
        "id": "G03",
        "name": "A5SS (+ strand) 跨新连接 9-mer 精确生成",
        "event_type": "A5SS",
        "strand": "+",
        "event_id": "A5SS:3",
        "rmats_dir": "fixtures/rmats_g03_a5ss",
        "expected_junction_nt": 36,
        "expected_9mers": expected_junction_9mers(g03_ref, g03_alt, 36),
    }

    # ------------------------------------------------------------------
    # G04: A3SS (- strand, downstream exon 5' end shortened by 12 nt)
    # On - strand, Exon 1 (flanking) is at HIGHER genomic coords; Exon 2 (long/short) at LOWER.
    # Long Exon 2 extends further toward HIGHER genomic coords (which is 5' in - strand transcript).
    # ------------------------------------------------------------------
    gb.pad(100, "A")
    a3_flank_coding = aa_to_dna("MPPPPQQQQRRR")  # 36 nt (12 aa) - Exon 1 (higher genomic coords)
    a3_diff_coding = aa_to_dna("EEEE")           # 12 nt (4 aa)  - 5' extension of Exon 2 (higher genomic end of Exon 2)
    a3_short_coding = aa_to_dna("TTTTTVVVVVWW")  # 36 nt (12 aa) - shared core of Exon 2 (lower genomic coords)
    # Genomic order for Exon 2 long = revcomp(a3_diff_coding + a3_short_coding)
    # Note: revcomp(diff + short) = revcomp(short) + revcomp(diff)
    g04_e2_long = gb.add_seq(revcomp(a3_diff_coding + a3_short_coding))
    g04_e2_short_end = g04_e2_long[0] + len(a3_short_coding) - 1
    gb.pad(40, "C")
    g04_flank = gb.add_seq(revcomp(a3_flank_coding))
    gb.add_cds_gtf("chr1", g04_flank[0], g04_flank[1], "-", 0, "ENSG00000900004", "GENE_A3SS_NEG", "ENST00000900004.1")
    gb.add_cds_gtf("chr1", g04_e2_long[0], g04_e2_long[1], "-", 0, "ENSG00000900004", "GENE_A3SS_NEG", "ENST00000900004.1")
    write_rmats_table(
        FIXTURES_DIR / "rmats_g04_a3ss" / "A3SS.MATS.JC.txt",
        [
            "ID", "GeneID", "geneSymbol", "chr", "strand",
            "longExonStart_0base", "longExonEnd", "shortES", "shortEE", "flankingES", "flankingEE",
            "IJC_SAMPLE_1", "SJC_SAMPLE_1", "IJC_SAMPLE_2", "SJC_SAMPLE_2",
            "IncFormLen", "SkipFormLen", "PValue", "FDR", "IncLevel1", "IncLevel2", "IncLevelDifference",
        ],
        [[
            4, "ENSG00000900004", "GENE_A3SS_NEG", "chr1", "-",
            g04_e2_long[0] - 1, g04_e2_long[1], g04_e2_long[0] - 1, g04_e2_short_end,
            g04_flank[0] - 1, g04_flank[1],
            "12,13", "40,44", "52,50", "6,7",
            112, 100, "3e-5", "0.004", "0.21,0.20", "0.88,0.87", "-0.67",
        ]],
    )
    g04_ref = a3_flank_coding + a3_diff_coding + a3_short_coding
    g04_alt = a3_flank_coding + a3_short_coding
    cases["G04"] = {
        "id": "G04",
        "name": "A3SS (- strand) 跨新连接 9-mer 精确生成",
        "event_type": "A3SS",
        "strand": "-",
        "event_id": "A3SS:4",
        "rmats_dir": "fixtures/rmats_g04_a3ss",
        "expected_junction_nt": 36,
        "expected_9mers": expected_junction_9mers(g04_ref, g04_alt, 36),
    }

    # ------------------------------------------------------------------
    # G05: MXE (+ strand, mutually exclusive exons swapped)
    # ------------------------------------------------------------------
    gb.pad(100, "A")
    mxe_e1 = aa_to_dna("MGGGGHHHHHII")       # 36 nt (12 aa)
    mxe_2a = aa_to_dna("AAAAADDDDD")         # 30 nt (10 aa) - in reference transcript
    mxe_2b = aa_to_dna("YYYYYWWWWW")         # 30 nt (10 aa) - alternative mutually exclusive exon
    mxe_e3 = aa_to_dna("NNNNNPPPPPQQ")       # 36 nt (12 aa)
    g05_e1 = gb.add_seq(mxe_e1)
    gb.pad(30, "C")
    g05_2a = gb.add_seq(mxe_2a)
    gb.pad(30, "T")
    g05_2b = gb.add_seq(mxe_2b)
    gb.pad(30, "G")
    g05_e3 = gb.add_seq(mxe_e3)
    for seg in (g05_e1, g05_2a, g05_e3):
        gb.add_cds_gtf("chr1", seg[0], seg[1], "+", 0, "ENSG00000900005", "GENE_MXE_POS", "ENST00000900005.1")
    write_rmats_table(
        FIXTURES_DIR / "rmats_g05_mxe" / "MXE.MATS.JC.txt",
        [
            "ID", "GeneID", "geneSymbol", "chr", "strand",
            "1stExonStart_0base", "1stExonEnd", "2ndExonStart_0base", "2ndExonEnd",
            "upstreamES", "upstreamEE", "downstreamES", "downstreamEE",
            "IJC_SAMPLE_1", "SJC_SAMPLE_1", "IJC_SAMPLE_2", "SJC_SAMPLE_2",
            "IncFormLen", "SkipFormLen", "PValue", "FDR", "IncLevel1", "IncLevel2", "IncLevelDifference",
        ],
        [[
            5, "ENSG00000900005", "GENE_MXE_POS", "chr1", "+",
            g05_2a[0] - 1, g05_2a[1], g05_2b[0] - 1, g05_2b[1],
            g05_e1[0] - 1, g05_e1[1], g05_e3[0] - 1, g05_e3[1],
            "10,12", "48,50", "50,54", "8,7",
            120, 120, "1e-6", "0.001", "0.17,0.19", "0.86,0.88", "-0.69",
        ]],
    )
    g05_ref = mxe_e1 + mxe_2a + mxe_e3
    g05_alt = mxe_e1 + mxe_2b + mxe_e3
    cases["G05"] = {
        "id": "G05",
        "name": "MXE (+ strand) 跨新连接 9-mer 精确生成",
        "event_type": "MXE",
        "strand": "+",
        "event_id": "MXE:5",
        "rmats_dir": "fixtures/rmats_g05_mxe",
        "expected_junction_nt": 36,
        "expected_9mers": expected_junction_9mers(g05_ref, g05_alt, 36),
    }

    # ------------------------------------------------------------------
    # G06: Frameshift event (SE skipping 31 nt -> frameshift_downstream peptides)
    # ------------------------------------------------------------------
    gb.pad(100, "A")
    fs_e1 = aa_to_dna("MCCCCDDDDDEE")         # 36 nt (12 aa)
    fs_e2 = aa_to_dna("FFFFFGGGGG") + "G"     # 31 nt (non-multiple of 3 -> frameshift!)
    # Exon 3 starts with 2 nt to finish the split codon in reference, followed by 24 aa in ref frame;
    # In altered CDS (after skipping 31 nt), Exon 3 is read in +0 frame starting from its 1st nucleotide!
    # Choose Exon 3 nucleotides so BOTH reference frame AND shifted frame have NO stop codons!
    # Using only G/C-rich codons (GCT=A, GCC=A, GGT=G, CCG=P, CGT=R, CTG=L) guarantees no TAA/TAG/TGA in any frame.
    fs_e3_shifted_aa = "AGPRLAGPRLAGPRLAGPRLAGPR"  # 24 aa = 72 nt in shifted frame
    fs_e3 = aa_to_dna(fs_e3_shifted_aa) + "CC"     # 74 nt total -> ref total = 36+31+74 = 141 nt (47 aa)
    g06_e1 = gb.add_seq(fs_e1)
    gb.pad(30, "C")
    g06_e2 = gb.add_seq(fs_e2)
    gb.pad(30, "C")
    g06_e3 = gb.add_seq(fs_e3)
    gb.add_cds_gtf("chr1", g06_e1[0], g06_e1[1], "+", 0, "ENSG00000900006", "GENE_FS_POS", "ENST00000900006.1")
    gb.add_cds_gtf("chr1", g06_e2[0], g06_e2[1], "+", 0, "ENSG00000900006", "GENE_FS_POS", "ENST00000900006.1")
    gb.add_cds_gtf("chr1", g06_e3[0], g06_e3[1], "+", 2, "ENSG00000900006", "GENE_FS_POS", "ENST00000900006.1")
    write_rmats_table(
        FIXTURES_DIR / "rmats_g06_fs" / "SE.MATS.JC.txt",
        [
            "ID", "GeneID", "geneSymbol", "chr", "strand",
            "exonStart_0base", "exonEnd", "upstreamES", "upstreamEE", "downstreamES", "downstreamEE",
            "IJC_SAMPLE_1", "SJC_SAMPLE_1", "IJC_SAMPLE_2", "SJC_SAMPLE_2",
            "IncFormLen", "SkipFormLen", "PValue", "FDR", "IncLevel1", "IncLevel2", "IncLevelDifference",
        ],
        [[
            6, "ENSG00000900006", "GENE_FS_POS", "chr1", "+",
            g06_e2[0] - 1, g06_e2[1], g06_e1[0] - 1, g06_e1[1], g06_e3[0] - 1, g06_e3[1],
            "8,9", "50,55", "60,62", "5,4",
            121, 90, "1e-6", "0.001", "0.14,0.14", "0.92,0.94", "-0.79",
        ]],
    )
    g06_ref = fs_e1 + fs_e2 + fs_e3
    g06_alt = (fs_e1 + fs_e3)[: (len(fs_e1) + len(fs_e3)) // 3 * 3]
    cases["G06"] = {
        "id": "G06",
        "name": "移码事件连接点下游非跨点新肽 (frameshift_downstream) 检出",
        "event_type": "SE",
        "strand": "+",
        "event_id": "SE:6",
        "rmats_dir": "fixtures/rmats_g06_fs",
        "reference_cds": g06_ref,
        "altered_cds": g06_alt,
        "junction_nt": 36,
        "expected_junction_9mers": expected_junction_9mers(g06_ref, g06_alt, 36),
        "expected_downstream_9mers": expected_downstream_9mers(g06_ref, g06_alt, 36),
    }

    # ------------------------------------------------------------------
    # G07: PTC / NMD risk truncation accuracy
    # Altered CDS introduces a stop codon (TAA) 4 aa after junction_nt=36,
    # followed by 60 nt of readthrough sequence, with last_junction_nt > 55 nt downstream.
    # ------------------------------------------------------------------
    ptc_ref = aa_to_dna("MAAAACCCCGGG" + "DDDDDEEEEE" + "FFFFFHHHHHKKKKKKKKKKKKKKK")
    ptc_alt = aa_to_dna("MAAAACCCCGGG" + "YYYY*WWWWWWWWWWWWWWWWWWWW")  # stop at aa 16 (nt 48..51)
    # junction_nt = 36 -> left_aa = 11, right_aa = 12; protein len = 16 (indices 0..15)
    # Only 9-mers ending at or before index 15 (start in 7..7 -> 'CCGGGYYYY' and start 4..7 -> 4 peptides)
    cases["G07"] = {
        "id": "G07",
        "name": "提前终止密码子 (PTC / NMD) 截断准确性",
        "event_id": "SE:7",
        "reference_cds": ptc_ref,
        "altered_cds": ptc_alt,
        "junction_nt": 36,
        "last_junction_nt": 115,  # >55 nt downstream of PTC at nt 48 -> NMD candidate
        "expected_protein": "MAAAACCCCGGGYYYY",
        "expected_9mers": expected_junction_9mers(ptc_ref, ptc_alt, 36),
        "forbidden_readthrough_motif": "WWWW",
    }

    # ------------------------------------------------------------------
    # G08: Multi-coding-transcript isoform ambiguity annotation
    # 2 distinct coding transcripts on the same gene covering the same SE event.
    # ------------------------------------------------------------------
    gb.pad(100, "A")
    mt_e1a = aa_to_dna("MHHHHIIIIKKK")       # 36 nt - Transcript 1 Exon 1
    mt_e1b = aa_to_dna("MLLLLMMMMNNN")       # 36 nt - Transcript 2 Exon 1
    mt_e2 = aa_to_dna("PPPPQQQQRR")          # 30 nt - Shared skipped exon
    mt_e3 = aa_to_dna("SSSSSTTTTTYY")        # 36 nt - Shared Exon 3
    g08_e1a = gb.add_seq(mt_e1a)
    gb.pad(25, "C")
    g08_e1b = gb.add_seq(mt_e1b)
    gb.pad(25, "G")
    g08_e2 = gb.add_seq(mt_e2)
    gb.pad(25, "T")
    g08_e3 = gb.add_seq(mt_e3)
    for seg in (g08_e1a, g08_e2, g08_e3):
        gb.add_cds_gtf("chr1", seg[0], seg[1], "+", 0, "ENSG00000900008", "GENE_MULTI_TX", "ENST00000900008.1")
    for seg in (g08_e1b, g08_e2, g08_e3):
        gb.add_cds_gtf("chr1", seg[0], seg[1], "+", 0, "ENSG00000900008", "GENE_MULTI_TX", "ENST00000900008.2")
    write_rmats_table(
        FIXTURES_DIR / "rmats_g08_multi_tx" / "SE.MATS.JC.txt",
        [
            "ID", "GeneID", "geneSymbol", "chr", "strand",
            "exonStart_0base", "exonEnd", "upstreamES", "upstreamEE", "downstreamES", "downstreamEE",
            "IJC_SAMPLE_1", "SJC_SAMPLE_1", "IJC_SAMPLE_2", "SJC_SAMPLE_2",
            "IncFormLen", "SkipFormLen", "PValue", "FDR", "IncLevel1", "IncLevel2", "IncLevelDifference",
        ],
        [[
            8, "ENSG00000900008", "GENE_MULTI_TX", "chr1", "+",
            g08_e2[0] - 1, g08_e2[1], g08_e1a[0] - 1, g08_e1a[1], g08_e3[0] - 1, g08_e3[1],
            "10,12", "45,48", "50,55", "6,8",
            120, 90, "1e-5", "0.002", "0.18,0.20", "0.89,0.87", "-0.69",
        ]],
    )
    cases["G08"] = {
        "id": "G08",
        "name": "同基因多编码转录本异构体歧义标注",
        "event_type": "SE",
        "event_id": "SE:8",
        "rmats_dir": "fixtures/rmats_g08_multi_tx",
        "candidate_transcripts": ["ENST00000900008.1", "ENST00000900008.2"],
    }

    # ------------------------------------------------------------------
    # G09-G14: Contract / HLA / Dedup / ESM2 / Self-filter / Offline cases
    # ------------------------------------------------------------------
    cases["G09"] = {
        "id": "G09",
        "name": "HLA-I 3/4-field 标准化与 HLA-II 双轨隔离",
        "hla_inputs_4field": ["HLA-A*02:01:01:01", "HLA-A*02:01:01"],
        "expected_normalized": "HLA-A*02:01",
        "hla_class2": ["HLA-DRB1*01:01", "HLA-DPA1*01:03/DPB1*04:01"],
    }
    cases["G10"] = {
        "id": "G10",
        "name": "同源预测器 (IEDB netmhcpan_el-4.1 vs netmhcpan) 防重复计分",
        "peptide": "ACCCCGGGF",
        "allele": "HLA-A*02:01",
        "methods": ["netmhcpan_el-4.1", "netmhcpan"],
    }
    cases["G11"] = {
        "id": "G11",
        "name": "ESM-2 不支持的 HLA-C/HLA-II 返回显式不支持状态（非 0.0）",
        "peptide": "ACCCCGGGF",
        "unsupported_alleles": ["HLA-C*07:02", "HLA-DRB1*01:01"],
    }

    # G12 reference proteome FASTA
    ref_proteome = FIXTURES_DIR / "ref_proteome.fa"
    ref_proteome.write_text(
        ">sp|P00001|SYN_SELF_HUMAN Synthetic self protein\n"
        "MAAAACCCCGGGFFFFFHHHHHKK\n",
        encoding="utf-8",
    )
    cases["G12"] = {
        "id": "G12",
        "name": "参考蛋白组精确命中 (SELF_HIT) vs 未命中 (NOT_DETECTED_IN_REF)",
        "ref_proteome": "fixtures/ref_proteome.fa",
        "self_peptide": "ACCCCGGGF",
        "novel_peptide": "MWWWQYYYY",
    }

    cases["G13"] = {
        "id": "G13",
        "name": "离线总闸 EPITOPERANK_OFFLINE_MODE=true 阻断 IEDB/Ensembl/远程预测器",
        "env_var": "EPITOPERANK_OFFLINE_MODE",
    }
    cases["G14"] = {
        "id": "G14",
        "name": "predictor='none' 时禁止绕过触发 remote_predictor",
        "peptide": "ACCCCGGGF",
        "allele": "HLA-A*02:01",
    }

    # ------------------------------------------------------------------
    # G15: Deliberate Negative Control (start > end & invalid HLA-Z*99:99)
    # ------------------------------------------------------------------
    write_rmats_table(
        FIXTURES_DIR / "rmats_g15_invalid" / "SE.MATS.JC.txt",
        [
            "ID", "GeneID", "geneSymbol", "chr", "strand",
            "exonStart_0base", "exonEnd", "upstreamES", "upstreamEE", "downstreamES", "downstreamEE",
            "IJC_SAMPLE_1", "SJC_SAMPLE_1", "IJC_SAMPLE_2", "SJC_SAMPLE_2",
            "IncFormLen", "SkipFormLen", "PValue", "FDR", "IncLevel1", "IncLevel2", "IncLevelDifference",
        ],
        [[
            15, "ENSG00000900001", "GENE_SE_POS", "chr1", "+",
            5000, 4000, 100, 136, 200, 236,  # INVALID: exonStart_0base (5000) > exonEnd (4000)
            "10,12", "45,50", "55,60", "5,6",
            120, 90, "1e-6", "0.001", "0.18,0.19", "0.90,0.89", "-0.71",
        ]],
    )
    cases["G15"] = {
        "id": "G15",
        "name": "故意失败负向门禁 (start > end 非法坐标 + 非法 HLA-Z*99:99 + 评测器自检)",
        "rmats_dir": "fixtures/rmats_g15_invalid",
        "invalid_hla": "HLA-Z*99:99",
    }

    gb.write(FIXTURES_DIR / "synthetic_genome.fa", FIXTURES_DIR / "synthetic_genes.gtf")
    (BASE_DIR / "golden_cases.json").write_text(
        json.dumps(cases, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"Generated {len(cases)} golden cases and synthetic fixtures in {FIXTURES_DIR}")


if __name__ == "__main__":
    main()
