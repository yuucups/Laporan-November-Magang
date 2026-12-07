import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

URUT_TINGKAT = {"Kritis": 3, "Tinggi": 2, "Sedang": 1, "Ringan": 0}
STATUS = ["Baru", "Diverifikasi", "Ditugaskan", "Dalam proses", "Ditunda (selesaikan nanti)", "Selesai"]
KOLOM_WAJIB = {"id", "urutan", "isi_keluhan", "pred_jenis", "jenis_conf", "pred_tingkat", "skor", "sev_conf", "error"}
KOLOM_KUNCI = {"gold_jenis", "gold_tingkat"}


def baca(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        baris = list(csv.DictReader(f))
    if not baris:
        sys.exit("File hasil kosong.")
    kurang = KOLOM_WAJIB - set(baris[0].keys())
    if kurang:
        sys.exit("Kolom tidak ditemukan: %s" % sorted(kurang))
    ada_kunci = KOLOM_KUNCI <= set(baris[0].keys())
    data, dilewati = [], 0
    for b in baris:
        if b["urutan"] != "normal":
            continue                     
        if b["error"] or b["skor"] in ("", None):
            dilewati += 1
            continue
        d = {
            "id": int(b["id"]),
            "teks": b["isi_keluhan"],
            "jenis": b["pred_jenis"],
            "jenis_conf": float(b["jenis_conf"]),
            "tingkat": b["pred_tingkat"],
            "skor": float(b["skor"]),
            "tingkat_conf": float(b["sev_conf"]),
        }
        if ada_kunci:
            d["gold_jenis"], d["gold_tingkat"] = b["gold_jenis"], b["gold_tingkat"]
        data.append(d)
    return data, dilewati, ada_kunci


def urutkan(data):
    return sorted(data, key=lambda d: (-URUT_TINGKAT[d["tingkat"]], -d["skor"], d["id"]))


def tandai(d, ambang_jenis):
    alasan = []
    if d["jenis_conf"] < ambang_jenis:
        alasan.append("Jenis ragu (keyakinan %.2f): periksa jenis" % d["jenis_conf"])
    if d["tingkat"] in ("Tinggi", "Kritis"):
        alasan.append("Jalur prioritas: verifikasi sebelum ditugaskan")
    return alasan


def potong(teks, n=140):
    teks = " ".join(teks.split())
    return teks if len(teks) <= n else teks[: n - 1] + "…"


def tulis_csv(path, urut, ambang_jenis):
    kolom = ["urutan", "id", "tingkat", "jenis", "keyakinan_jenis", "keyakinan_tingkat", "skor",
             "perlu_dicek", "alasan_dicek", "ringkas_keluhan", "kelompok_pelanggan",
             "status", "petugas", "target_waktu", "catatan"]
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(kolom)
        for i, d in enumerate(urut, 1):
            alasan = tandai(d, ambang_jenis)
            w.writerow([i, d["id"], d["tingkat"], d["jenis"], "%.2f" % d["jenis_conf"],
                        "%.2f" % d["tingkat_conf"], "%.2f" % d["skor"],
                        "ya" if alasan else "tidak", "; ".join(alasan), potong(d["teks"]),
                        "(belum tersedia)", "Baru", "", "", ""])


def persen(a, b):
    return "%.0f%% (%d/%d)" % (100.0 * a / b, a, b) if b else "-"


def ringkasan(urut, dilewati, ada_kunci, pakai_kunci, ambang_jenis):
    n = len(urut)
    per_tingkat = Counter(d["tingkat"] for d in urut)
    per_jenis = Counter(d["jenis"] for d in urut)
    prioritas = [d for d in urut if d["tingkat"] in ("Tinggi", "Kritis")]
    ragu_jenis = [d for d in urut if d["jenis_conf"] < ambang_jenis]
    perlu = [d for d in urut if tandai(d, ambang_jenis)]
    L = ["# Laporan triase keluhan", "",
         "Dibuat dari hasil Jev. **Jev hanya memberi tanda awal.** Kolom status, petugas, dan target waktu "
         "diisi manusia atau teknisi di file CSV.", "",
         "Jumlah keluhan: %d%s." % (n, (" (%d dilewati karena error)" % dilewati) if dilewati else ""), "",
         "## Ringkasan", "", "| Tingkat (menurut Jev) | Jumlah |", "|---|---|"]
    for nama in ("Kritis", "Tinggi", "Sedang", "Ringan"):
        L.append("| %s | %d |" % (nama, per_tingkat.get(nama, 0)))
    L += ["", "| Jenis keluhan (menurut Jev) | Jumlah |", "|---|---|"]
    for nama, jml in per_jenis.most_common():
        L.append("| %s | %d |" % (nama, jml))
    L += ["", "- Jalur prioritas (Tinggi dan Kritis): %d keluhan, diperiksa petugas sebelum ditugaskan." % len(prioritas),
          "- Jenis ragu (keyakinan di bawah %.1f): %d keluhan, jenisnya diperiksa petugas." % (ambang_jenis, len(ragu_jenis)),
          "- Total yang perlu dicek petugas: %d dari %d keluhan." % (len(perlu), n),
          "- Sisanya (%d keluhan) bisa diproses dengan pengawasan ringan." % (n - len(perlu)), ""]
    L += ["## Status yang tersedia untuk petugas", "", "Isi kolom `status` dengan salah satu: " + ", ".join(STATUS) + ".", "",
          "- **Baru**: baru dilabeli Jev, belum disentuh petugas.",
          "- **Diverifikasi**: petugas sudah memeriksa jenis dan tingkatnya (boleh mengoreksi).",
          "- **Ditugaskan**: sudah dikirim ke teknisi.",
          "- **Dalam proses**: teknisi sedang menangani.",
          "- **Ditunda (selesaikan nanti)**: dijadwalkan, misalnya keluhan ringan.",
          "- **Selesai**: sudah tuntas.", ""]
    if pakai_kunci and ada_kunci:
        L += ["## Pemeriksaan terhadap kunci jawaban (hanya untuk data uji)", "",
              "Bagian ini memakai kunci jawaban, jadi tidak ada di laporan operasional.", ""]
        tdk_ragu = [d for d in urut if d["jenis_conf"] >= ambang_jenis]
        benar_j = lambda ds: sum(d["jenis"] == d["gold_jenis"] for d in ds)
        prior_benar = sum(d["gold_tingkat"] in ("Tinggi", "Kritis") for d in prioritas)
        gold_prior = [d for d in urut if d["gold_tingkat"] in ("Tinggi", "Kritis")]
        tertangkap = sum(d["tingkat"] in ("Tinggi", "Kritis") for d in gold_prior)
        L += ["| Pertanyaan | Hasil |", "|---|---|",
              "| Jenis benar pada keluhan yang keyakinannya cukup (tidak ditandai ragu) | %s |" % persen(benar_j(tdk_ragu), len(tdk_ragu)),
              "| Jenis benar pada keluhan yang ditandai ragu | %s |" % persen(benar_j(ragu_jenis), len(ragu_jenis)),
              "| Keluhan di jalur prioritas yang memang Tinggi atau Kritis menurut kunci | %s |" % persen(prior_benar, len(prioritas)),
              "| Keluhan Tinggi atau Kritis menurut kunci yang masuk jalur prioritas | %s |" % persen(tertangkap, len(gold_prior)), ""]
    L += ["## Catatan", "",
          "- Urutan memakai tingkat menurut Jev, lalu skor, lalu id (pengganti waktu masuk). Kelompok pelanggan belum dipakai karena data akun belum ada.",
          "- Tingkat Kritis sangat jarang di data uji, sehingga belum bisa dinilai.",
          "- Laporan ini membantu petugas, bukan pengganti keputusan petugas."]
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser(description="Laporan triase dari hasil Jev")
    ap.add_argument("hasil", help="file hasil dari uji_triase_iconnet.py, mis. hasil_uji_v1.csv")
    ap.add_argument("--keluar", default="laporan_triase", help="awalan nama file keluaran")
    ap.add_argument("--ambang-jenis", type=float, default=0.8, help="keyakinan jenis di bawah ini ditandai ragu")
    ap.add_argument("--dengan-kunci", action="store_true", help="tambahkan pemeriksaan terhadap kunci (data uji)")
    args = ap.parse_args()

    data, dilewati, ada_kunci = baca(Path(args.hasil))
    if not data:
        sys.exit("Tidak ada baris yang bisa dilaporkan.")
    if args.dengan_kunci and not ada_kunci:
        print("Peringatan: kolom kunci tidak ada, bagian pemeriksaan kunci dilewati.")
    urut = urutkan(data)
    tulis_csv(args.keluar + ".csv", urut, args.ambang_jenis)
    teks = ringkasan(urut, dilewati, ada_kunci, args.dengan_kunci, args.ambang_jenis)
    Path(args.keluar + ".md").write_text(teks, encoding="utf-8")
    print(teks)
    print("\nTersimpan: %s.csv dan %s.md" % (args.keluar, args.keluar))


if __name__ == "__main__":
    main()
