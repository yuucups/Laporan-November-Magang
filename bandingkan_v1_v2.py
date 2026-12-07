import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

TINGKAT = ["Ringan", "Sedang", "Tinggi", "Kritis"]

BATAS_SEDANG = 0.5   
BATAS_TINGGI = 1.75   
BATAS_KRITIS = 2.5   
MIN_BARIS = 5       


def tingkat_v2(skor: float) -> int:
    if skor < BATAS_SEDANG:
        return 0
    if skor < BATAS_TINGGI:
        return 1
    if skor < BATAS_KRITIS:
        return 2
    return 3


def persen(a, b):
    return f"{100 * a / b:.0f}% ({a}/{b})" if b else "-"


def kappa(gold, pred):
    n = len(gold)
    if n == 0:
        return float("nan")
    po = sum(g == p for g, p in zip(gold, pred)) / n
    cg, cp = Counter(gold), Counter(pred)
    pe = sum(cg[k] * cp[k] for k in range(4)) / (n * n)
    return (po - pe) / (1 - pe) if pe < 1 else float("nan")


def baca_hasil(path: Path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        baris = list(csv.DictReader(f))
    wajib = {"id", "urutan", "gold_tingkat", "pred_tingkat", "skor", "ragu", "error"}
    if not baris:
        sys.exit("File hasil kosong.")
    kurang = wajib - set(baris[0].keys())
    if kurang:
        sys.exit(f"Kolom tidak ditemukan: {sorted(kurang)}")
    out = []
    for b in baris:
        if b["urutan"] != "normal" or b["error"] or b["skor"] in ("", None):
            continue
        out.append({
            "id": int(b["id"]),
            "gold": TINGKAT.index(b["gold_tingkat"]),
            "v1": TINGKAT.index(b["pred_tingkat"]),
            "skor": float(b["skor"]),
            "ragu": str(b["ragu"]).strip().lower() in ("true", "1", "ya"),
            "teks": b.get("isi_keluhan", ""),
        })
    for h in out:
        h["v2"] = tingkat_v2(h["skor"])
    return out


def matriks(hasil, kunci):
    hit = Counter((h["gold"], h[kunci]) for h in hasil)
    L = ["| Kunci \\ Jev | " + " | ".join(TINGKAT) + " |", "|---|" + "---|" * 4]
    for g in range(4):
        L.append(f"| {TINGKAT[g]} | " + " | ".join(str(hit.get((g, p), 0)) for p in range(4)) + " |")
    return L


def laporan(hasil, nama):
    n = len(hasil)
    gold = [h["gold"] for h in hasil]
    L = [f"# Perbandingan V1 (argmax) dan V2 (ambang skor) pada {nama}", ""]
    L.append(f"Jumlah ulasan: {n}. Batas V2: Ringan di bawah {BATAS_SEDANG}, Tinggi mulai {BATAS_TINGGI}, "
             f"Kritis mulai {BATAS_KRITIS}. Jenis keluhan tidak berubah antara V1 dan V2.")
    L += ["", "V1 dan V2 dihitung dari jawaban Jev yang sama (satu kali jalan), sehingga selisihnya murni karena aturan penentuan tingkat.", ""]

    mayor_idx, mayor_n = Counter(gold).most_common(1)[0]
    ok1 = sum(h["v1"] == h["gold"] for h in hasil)
    ok2 = sum(h["v2"] == h["gold"] for h in hasil)
    m1 = sum(abs(h["v1"] - h["gold"]) <= 1 for h in hasil)
    m2 = sum(abs(h["v2"] - h["gold"]) <= 1 for h in hasil)
    pr_gold = sum(g >= 2 for g in gold)
    pr1 = sum(h["v1"] >= 2 for h in hasil)
    pr2 = sum(h["v2"] >= 2 for h in hasil)
    L += ["## Ringkasan", "", "| Ukuran | V1 | V2 | Tebakan mudah |", "|---|---|---|---|",
          f"| Tingkat tepat | {persen(ok1, n)} | {persen(ok2, n)} | semua \"{TINGKAT[mayor_idx]}\": {persen(mayor_n, n)} |",
          f"| Meleset paling jauh 1 tingkat | {persen(m1, n)} | {persen(m2, n)} | - |",
          f"| Kesepakatan di luar kebetulan (kappa) | {kappa(gold, [h['v1'] for h in hasil]):.2f} | {kappa(gold, [h['v2'] for h in hasil]):.2f} | - |",
          f"| Masuk jalur prioritas (Tinggi+Kritis) | {pr1} | {pr2} | kunci: {pr_gold} |", ""]
    for kunci, nm in (("v1", "V1"), ("v2", "V2")):
        naik = sum(h[kunci] > h["gold"] for h in hasil)
        turun = sum(h[kunci] < h["gold"] for h in hasil)
        L.append(f"- {nm}: {naik} kesalahan menilai lebih parah, {turun} menilai lebih ringan.")
    L.append("")

    L += ["## Ketepatan per tingkat (kunci jawaban)", "",
          "| Kunci | Jumlah | V1 benar | V2 benar | Catatan |", "|---|---|---|---|---|"]
    for k in range(4):
        sub = [h for h in hasil if h["gold"] == k]
        cat = "belum bisa disimpulkan (kurang dari 5 baris)" if len(sub) < MIN_BARIS else ""
        L.append(f"| {TINGKAT[k]} | {len(sub)} | {persen(sum(h['v1'] == k for h in sub), len(sub))} | "
                 f"{persen(sum(h['v2'] == k for h in sub), len(sub))} | {cat} |")
    L.append("")

    L += ["## Matriks V1 (baris = kunci, kolom = Jev)", ""] + matriks(hasil, "v1")
    L += ["", "## Matriks V2", ""] + matriks(hasil, "v2")

    L += ["", "## Baris yakin vs ragu (ragu = ditandai di kunci)", "", "| Kelompok | V1 tepat | V2 tepat |", "|---|---|---|"]
    for nm, sub in (("Yakin", [h for h in hasil if not h["ragu"]]), ("Ragu", [h for h in hasil if h["ragu"]])):
        L.append(f"| {nm} | {persen(sum(h['v1'] == h['gold'] for h in sub), len(sub))} | "
                 f"{persen(sum(h['v2'] == h['gold'] for h in sub), len(sub))} |")

    ubah = [h for h in hasil if h["v1"] != h["v2"]]
    L += ["", f"## Baris yang berubah dari V1 ke V2 ({len(ubah)} baris)", "",
          "| id | Kunci | V1 | V2 | Skor | Hasil V2 |", "|---|---|---|---|---|---|"]
    for h in sorted(ubah, key=lambda x: x["id"]):
        s = "membaik" if h["v2"] == h["gold"] else ("memburuk" if h["v1"] == h["gold"] else "sama-sama salah")
        L.append(f"| {h['id']} | {TINGKAT[h['gold']]} | {TINGKAT[h['v1']]} | {TINGKAT[h['v2']]} | {h['skor']:.2f} | {s} |")
    L += ["", "## Catatan", "",
          "- Jumlah baris di bawah 5 per kelas tidak boleh disimpulkan.",
          "- Batas V2 dicari dari 60 ulasan set pengembangan. Jangan diubah setelah melihat hasil ini; bila V2 tidak lebih baik, laporkan apa adanya.",
          "- Bila dijalankan pada set pengembangan sendiri, angka V2 terlalu optimis karena batasnya dicari dari data yang sama."]
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser(description="Bandingkan V1 (argmax) dan V2 (ambang skor)")
    ap.add_argument("hasil", help="file hasil dari uji_triase_iconnet.py, misalnya hasil_uji_v1.csv")
    ap.add_argument("--keluar", default="bandingan_v1_v2", help="awalan nama file keluaran")
    ap.add_argument("--nama", default="data yang diuji", help="nama set untuk judul laporan")
    args = ap.parse_args()
    hasil = baca_hasil(Path(args.hasil))
    if not hasil:
        sys.exit("Tidak ada baris yang bisa dibandingkan (semua error atau skor kosong).")
    teks = laporan(hasil, args.nama)
    Path(f"{args.keluar}.md").write_text(teks, encoding="utf-8")
    print(teks)
    print(f"\nTersimpan: {args.keluar}.md")


if __name__ == "__main__":
    main()
