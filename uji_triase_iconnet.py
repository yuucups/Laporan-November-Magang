import argparse
import csv
import json
import os
import sys
import time
from collections import Counter, OrderedDict
from pathlib import Path

import requests

try:
    from uji_triase_jev import MODEL, baca_jawaban, panggil_jev
except ImportError:
    sys.exit("File uji_triase_jev.py harus ada di folder yang sama dengan skrip ini.")

JENIS = OrderedDict(
    [
        ("Gangguan Internet", "Internet mati, putus-putus, lambat, kecepatan tidak sesuai paket, atau modem bermasalah."),
        ("Tagihan dan Pembayaran", "Nominal tagihan, pembayaran tidak tercatat, layanan diputus padahal sudah bayar, atau proses bayar bermasalah."),
        ("Aplikasi", "Aplikasi tidak bisa dibuka, gagal masuk, ID pelanggan tidak ditemukan, atau fitur aplikasi tidak berfungsi."),
        ("Pemasangan dan Perubahan Layanan", "Pasang baru, jadwal pemasangan, pindah alamat, atau ganti paket."),
        ("Pelayanan dan Respons", "Chat atau call center lambat atau tidak membantu, janji teknisi tidak ditepati, atau laporan tidak ditindaklanjuti."),
        ("Lainnya", "Pujian, pertanyaan umum, saran, kritik umum tanpa isi, atau isi yang tidak jelas."),
    ]
)

TINGKAT = ["Ringan", "Sedang", "Tinggi", "Kritis"]
PITA = [
    "Ringan: gangguan kecil, tidak ada layanan yang terhenti (fitur kecil error, saran, kritik umum, pertanyaan).",
    "Sedang: layanan terganggu sebagian atau kadang-kadang (lambat, sering putus sebentar, aplikasi error), atau urusan administrasi yang perlu ditindaklanjuti.",
    "Tinggi: layanan tidak bisa dipakai sama sekali selama 1 sampai 6 hari, atau laporan berulang tidak ditanggapi, atau layanan diputus padahal sudah bayar.",
    "Kritis: layanan tidak bisa dipakai sama sekali 7 hari atau lebih, atau mati total dengan dampak berat yang jelas disebut (usaha atau pekerjaan terhenti), atau menyangkut uang dalam jumlah besar.",
]
TANYA_JENIS = (
    "Keluhan ini terutama tentang masalah apa? Pilih penyebab atau inti keluhannya. "
    "Jika penyebab tidak disebut dan layanan terganggu, pilih Gangguan Internet. "
    "Jika isinya hanya tentang penanganan laporan tanpa menyebut gangguan yang sedang terjadi, pilih Pelayanan dan Respons."
)
TANYA_SEVERITY = (
    "Seberapa parah dampak keluhan ini bagi pelanggan? "
    "Nilai dari isi yang diceritakan, bukan dari nada penulis (huruf kapital, tanda seru, atau kata kasar tidak menambah keparahan). "
    "Kata seperti 'parah' atau 'jelek' tanpa isi bukan bukti keparahan. "
    "Kata seperti 'sering' atau 'tiap minggu' menunjukkan seberapa sering, bukan seberapa lama. "
    "Jika lama gangguan tidak disebut dengan angka hari, jangan menilai di atas Sedang."
)

def bangun_permintaan(isi: str, balik: bool) -> dict:
    items = list(JENIS.items())
    if balik:
        items = items[::-1]
    return {
        "model": MODEL,
        "state": {"keluhan": isi},
        "questions": {
            "jenis": {"type": "choice", "instructions": TANYA_JENIS, "criteria": OrderedDict(items)},
            "severity": {"type": "score", "instructions": TANYA_SEVERITY, "criteria": PITA},
        },
    }

def baca_csv(path: Path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        baris = list(csv.DictReader(f))
    wajib = {"id", "isi_keluhan", "jenis_keluhan", "tingkat", "catatan"}
    if not baris:
        sys.exit("CSV kosong.")
    kurang = wajib - set(baris[0].keys())
    if kurang:
        sys.exit(f"Kolom tidak ditemukan di CSV: {sorted(kurang)}")
    return baris


def persen(a, b):
    return f"{100 * a / b:.0f}% ({a}/{b})" if b else "-"


def tabel_ambang(hasil, kunci_benar, kunci_conf):
    out = ["| Ambang confidence | Yang diproses otomatis | Akurasi di antaranya |", "|---|---|---|"]
    n = len(hasil)
    for t in (0.0, 0.5, 0.7, 0.8, 0.9):
        sub = [h for h in hasil if h[kunci_conf] is not None and h[kunci_conf] >= t]
        out.append(f"| ≥ {t:.1f} | {persen(len(sub), n)} | {persen(sum(h[kunci_benar] for h in sub), len(sub))} |")
    return out

def buat_ringkasan(hasil, total_biaya):
    normal = [h for h in hasil if h["urutan"] == "normal" and not h["error"]]
    balik = [h for h in hasil if h["urutan"] == "terbalik" and not h["error"]]
    L = ["# Ringkasan Uji Triase Jev pada Ulasan ICONNET", ""]
    L.append(f"Model: {MODEL}. Jumlah ulasan: {len(normal)}. Total biaya: ${total_biaya:.5f}.")
    L.append("Status: **uji awal (pilot)**. Kunci jawaban dibuat satu pelabel (AI) lalu diperbaiki satu orang, belum ditinjau orang kedua.")
    L.append("")
    if not normal:
        L.append("Tidak ada hasil yang berhasil. Periksa kolom `error` di CSV hasil.")
        return "\n".join(L)
    n = len(normal)

    jb = sum(h["jenis_benar"] for h in normal)
    tb = sum(h["tingkat_benar"] for h in normal)
    t1 = sum(h["selisih"] <= 1 for h in normal)
    jenis_gold = Counter(h["gold_jenis"] for h in normal)
    tingkat_gold = Counter(h["gold_tingkat"] for h in normal)
    base_j, nama_bj = jenis_gold.most_common(1)[0][1], jenis_gold.most_common(1)[0][0]
    base_t, nama_bt = tingkat_gold.most_common(1)[0][1], tingkat_gold.most_common(1)[0][0]

    L += ["## Akurasi dan perbandingan dengan tebakan paling mudah (baseline)", "",
          "| Ukuran | Jev | Tebakan mudah | Selisih |", "|---|---|---|---|"]
    L.append(f"| Jenis keluhan benar | {persen(jb, n)} | semua \"{nama_bj}\": {persen(base_j, n)} | {100 * (jb - base_j) / n:+.0f} poin |")
    L.append(f"| Tingkat keparahan tepat | {persen(tb, n)} | semua \"{nama_bt}\": {persen(base_t, n)} | {100 * (tb - base_t) / n:+.0f} poin |")
    L.append(f"| Tingkat meleset paling jauh 1 | {persen(t1, n)} | - | - |")
    L += ["", "Bila selisih dengan tebakan mudah kecil, angka akurasi tinggi hanya mencerminkan sebaran label yang timpang.", ""]

    L += ["## Ketepatan per tingkat keparahan", "", "| Kunci jawaban | Jumlah | Dikenali Jev | Catatan |", "|---|---|---|---|"]
    recall_t = []
    for k, nama in enumerate(TINGKAT):
        sub = [h for h in normal if h["gold_tingkat"] == nama]
        if sub:
            r = sum(h["tingkat_benar"] for h in sub)
            recall_t.append(r / len(sub))
        cat = "terlalu sedikit untuk disimpulkan" if len(sub) < 5 else ""
        L.append(f"| {nama} | {len(sub)} | {persen(sum(h['tingkat_benar'] for h in sub), len(sub))} | {cat} |")
    if recall_t:
        L += ["", f"Rata-rata ketepatan antar tingkat (balanced accuracy, hanya tingkat yang ada datanya): **{100 * sum(recall_t) / len(recall_t):.0f}%**", ""]

    L += ["### Matriks kebingungan (baris = kunci jawaban, kolom = Jev)", "",
          "| Kunci \\ Jev | " + " | ".join(TINGKAT) + " |", "|---|" + "---|" * 4]
    hitung = Counter((h["gold_tingkat"], h["pred_tingkat"]) for h in normal)
    for g in TINGKAT:
        L.append(f"| {g} | " + " | ".join(str(hitung.get((g, p), 0)) for p in TINGKAT) + " |")
    naik = sum(h["pred_idx"] > h["gold_idx"] for h in normal if not h["tingkat_benar"])
    turun = sum(h["pred_idx"] < h["gold_idx"] for h in normal if not h["tingkat_benar"])
    L += ["", f"Dari kesalahan tingkat: {naik} menilai lebih parah, {turun} menilai lebih ringan.", ""]

    L += ["## Ketepatan per jenis keluhan", "", "| Kunci jawaban | Jumlah | Dikenali Jev | Catatan |", "|---|---|---|---|"]
    for nama in JENIS:
        sub = [h for h in normal if h["gold_jenis"] == nama]
        cat = "terlalu sedikit untuk disimpulkan" if len(sub) < 5 else ""
        L.append(f"| {nama} | {len(sub)} | {persen(sum(h['jenis_benar'] for h in sub), len(sub))} | {cat} |")
    tukar = Counter((h["gold_jenis"], h["pred_jenis"]) for h in normal if not h["jenis_benar"])
    L.append("")
    if tukar:
        L += ["### Jenis yang tertukar", "", "| Kunci | Jev | Jumlah |", "|---|---|---|"]
        for (g, p), c in tukar.most_common():
            L.append(f"| {g} | {p} | {c} |")
        L.append("")

    if balik:
        peta = {h["id"]: h for h in normal}
        sama = sum(1 for h in balik if h["id"] in peta and peta[h["id"]]["pred_jenis"] == h["pred_jenis"])
        beda = sorted(h["id"] for h in balik if h["id"] in peta and peta[h["id"]]["pred_jenis"] != h["pred_jenis"])
        L += ["## Uji urutan opsi", "", "| Ukuran | Hasil |", "|---|---|",
              f"| Akurasi jenis, urutan dibalik | {persen(sum(h['jenis_benar'] for h in balik), len(balik))} |",
              f"| Jawaban jenis sama di kedua urutan | {persen(sama, len(balik))} |", ""]
        if beda:
            L += [f"id yang jawabannya berubah: {', '.join(map(str, beda))}", ""]

    ragu = [h for h in normal if h["ragu"]]
    yakin = [h for h in normal if not h["ragu"]]
    L += ["## Baris yang ditandai ragu vs yakin (urutan normal)", "", "| Kelompok | Jenis benar | Tingkat tepat |", "|---|---|---|"]
    for nama, sub in (("Yakin", yakin), ("Ragu", ragu)):
        L.append(f"| {nama} | {persen(sum(h['jenis_benar'] for h in sub), len(sub))} | {persen(sum(h['tingkat_benar'] for h in sub), len(sub))} |")
    L.append("")

    L += ["## Keyakinan (confidence) dan ambang \"lempar ke manusia\" (jenis)", ""]
    L += tabel_ambang(normal, "jenis_benar", "jenis_conf")
    L += ["", "## Keyakinan dan ambang (tingkat keparahan)", ""]
    L += tabel_ambang(normal, "tingkat_benar", "sev_conf")
    L.append("")

    salah = [h for h in normal if not h["jenis_benar"] or not h["tingkat_benar"]]
    L += ["## Baris yang salah (untuk dibaca satu per satu)", ""]
    if salah:
        L += ["| id | Kunci jenis / tingkat | Jev jenis / tingkat | Confidence jenis | Ragu | Teks |", "|---|---|---|---|---|---|"]
        for h in salah:
            teks = h["isi_keluhan"].replace("|", "/")
            teks = teks if len(teks) <= 80 else teks[:77] + "..."
            cj = f"{h['jenis_conf']:.2f}" if h["jenis_conf"] is not None else "-"
            L.append(f"| {h['id']} | {h['gold_jenis']} / {h['gold_tingkat']} | {h['pred_jenis']} / {h['pred_tingkat']} | {cj} | {'ya' if h['ragu'] else ''} | {teks} |")
    else:
        L.append("Tidak ada.")
    L += ["", "## Catatan", "",
          "- Setelah Jev dijalankan, label tidak boleh diubah berdasarkan jawaban Jev. Bila ada label yang terasa keliru, catat sebagai temuan.",
          "- Kunci jawaban belum ditinjau orang kedua, dan sampel diambil dari ulasan bintang 1-2, sehingga tingkat Ringan dan Kritis sangat sedikit.",
          "- Tingkat atau jenis dengan kurang dari 5 baris tidak boleh disimpulkan.",
          "- Endpoint Decisions API OpenRouter masih berlabel alpha dan bisa berubah."]
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser(description="Uji awal Jev pada ulasan ICONNET")
    ap.add_argument("csv", nargs="?", default="sampel_iconnet_untuk_pelabel_1.csv")
    ap.add_argument("--maks", type=int, default=0, help="batasi jumlah ulasan (0 = semua)")
    ap.add_argument("--tanpa-balik", action="store_true", help="lewati uji urutan opsi dibalik")
    ap.add_argument("--keluar", default="hasil_iconnet", help="awalan nama file keluaran")
    ap.add_argument("--jeda", type=float, default=0.3)
    ap.add_argument("--dry-run", action="store_true", help="tampilkan isi permintaan pertama lalu berhenti")
    args = ap.parse_args()

    baris = baca_csv(Path(args.csv))
    siap, lewati = [], []
    for b in baris:
        if b["jenis_keluhan"].strip() in JENIS and b["tingkat"].strip() in TINGKAT:
            siap.append(b)
        else:
            lewati.append(b["id"])
    if lewati:
        print(f"Dilewati karena label kosong atau tidak sah: id {', '.join(lewati)}")
    if args.maks:
        siap = siap[: args.maks]
    if not siap:
        sys.exit("Tidak ada baris yang bisa diuji.")

    if args.dry_run:
        print(json.dumps(bangun_permintaan(siap[0]["isi_keluhan"], False), ensure_ascii=False, indent=2))
        print("\n(dry-run: tidak ada panggilan ke API)")
        return

    kunci = os.getenv("OPENROUTER_API_KEY", "")
    if not kunci:
        sys.exit("OPENROUTER_API_KEY belum diisi (di environment atau file .env).")

    urutan = [("normal", False)] + ([] if args.tanpa_balik else [("terbalik", True)])
    sesi = requests.Session()
    hasil, total_biaya = [], 0.0
    for b in siap:
        gold_t = b["tingkat"].strip()
        for nama_urutan, balik in urutan:
            h = {
                "id": int(b["id"]), "urutan": nama_urutan, "isi_keluhan": b["isi_keluhan"],
                "gold_jenis": b["jenis_keluhan"].strip(), "gold_tingkat": gold_t, "gold_idx": TINGKAT.index(gold_t),
                "ragu": "ragu" in (b.get("catatan") or "").lower(),
                "pred_jenis": "", "jenis_conf": None, "jenis_benar": 0,
                "pred_tingkat": "", "pred_idx": None, "skor": None, "sev_conf": None,
                "tingkat_benar": 0, "selisih": None, "biaya": 0.0, "error": "",
            }
            try:
                data = panggil_jev(sesi, bangun_permintaan(b["isi_keluhan"], balik), kunci)
                j = baca_jawaban(data)
                idx = max(0, min(3, j["pred_pita"]))
                h.update(pred_jenis=j["pred_jenis"], jenis_conf=j["jenis_conf"], pred_idx=idx, pred_tingkat=TINGKAT[idx],
                         skor=j["skor_severity"], sev_conf=j["sev_conf"], biaya=j["biaya"])
                h["jenis_benar"] = int(h["pred_jenis"] == h["gold_jenis"])
                h["tingkat_benar"] = int(idx == h["gold_idx"])
                h["selisih"] = abs(idx - h["gold_idx"])
                total_biaya += j["biaya"]
                print(f"✅ id {b['id']} ({nama_urutan}): {j['pred_jenis']} / {TINGKAT[idx]}")
            except Exception as e:
                h["error"] = str(e)[:300]
                print(f"⚠️  id {b['id']} ({nama_urutan}) gagal: {h['error']}")
            hasil.append(h)
            time.sleep(args.jeda)

    kolom = ["id", "urutan", "isi_keluhan", "gold_jenis", "pred_jenis", "jenis_conf", "jenis_benar",
             "gold_tingkat", "pred_tingkat", "skor", "sev_conf", "tingkat_benar", "selisih", "ragu", "biaya", "error"]
    csv_keluar = Path(f"{args.keluar}.csv")
    with open(csv_keluar, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=kolom, extrasaction="ignore")
        w.writeheader()
        w.writerows(hasil)
    md_keluar = Path(f"{args.keluar}_ringkasan.md")
    md_keluar.write_text(buat_ringkasan(hasil, total_biaya), encoding="utf-8")
    print(f"\nSelesai. Total biaya ${total_biaya:.5f}")
    print(f"Rincian per baris : {csv_keluar}")
    print(f"Ringkasan         : {md_keluar}")


if __name__ == "__main__":
    main()