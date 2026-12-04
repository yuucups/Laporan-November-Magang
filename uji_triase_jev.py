import argparse
import csv
import json
import os
import re
import sys
import time
from collections import Counter, OrderedDict
from pathlib import Path

import requests

try:  # .env opsional
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

URL = os.getenv("JEV_URL", "https://openrouter.ai/api/alpha/decisions")
MODEL = os.getenv("JEV_MODEL", "typesafe/jev-1.14")

JENIS = OrderedDict(
    [
        ("Mati Listrik", "Listrik padam atau putus total di rumah, usaha, atau fasilitas."),
        ("Kabel Bahaya", "Kabel putus, jatuh, terbuka, terkelupas, berasap, atau menyala sehingga membahayakan keselamatan."),
        ("Tagihan", "Keberatan atau pertanyaan tentang nominal tagihan atau biaya."),
        ("Meteran", "Masalah pada meteran atau token prabayar: error, bunyi terus, layar mati, gagal memasukkan token."),
        ("Tegangan Tidak Stabil", "Lampu berkedip atau redup, tegangan naik turun, peralatan terganggu karena tegangan."),
        ("Pasang Baru", "Permintaan atau proses pemasangan sambungan listrik baru."),
        ("Pelayanan", "Keluhan tentang sikap, kecepatan, atau tindak lanjut petugas dan layanan pelanggan."),
        ("Lainnya", "Bukan keluhan operasional: pertanyaan umum, ucapan terima kasih, atau hal di luar kategori lain."),
    ]
)

PITA = [
    "Ringan: dampak kecil dan tidak perlu tindakan cepat.",
    "Sedang: layanan terganggu dan perlu ditindaklanjuti.",
    "Tinggi: dampak besar atau ada risiko meningkat, perlu diprioritaskan.",
    "Darurat: bahaya keselamatan atau gangguan kritis, perlu respons segera.",
]
NAMA_PITA = ["Ringan", "Sedang", "Tinggi", "Darurat"]

TANYA_JENIS = (
    "Keluhan ini terutama tentang masalah apa? "
    "Jika ada beberapa masalah, pilih masalah yang paling berbahaya."
)
TANYA_SEVERITY = (
    "Seberapa parah dampak dan risiko dari keluhan ini? "
    "Nilai dari dampak nyata yang diceritakan, bukan dari nada penulis "
    "(huruf kapital atau tanda seru tidak menambah tingkat keparahan)."
)


def pita_dari_angka(sev: int) -> int:
    """Konversi golden_severity 1-10 ke pita 0-3 sesuai PEDOMAN_DATA_UJI.md."""
    if sev <= 3:
        return 0
    if sev <= 6:
        return 1
    if sev <= 8:
        return 2
    return 3


def bangun_permintaan(isi: str, lokasi: str, balik: bool) -> dict:
    state = {"keluhan": isi}
    if lokasi and lokasi.strip():
        state["lokasi"] = lokasi.strip()

    items = list(JENIS.items())
    if balik:
        items = items[::-1]

    return {
        "model": MODEL,
        "state": state,
        "questions": {
            "jenis": {
                "type": "choice",
                "instructions": TANYA_JENIS,
                "criteria": OrderedDict(items),
            },
            "severity": {
                "type": "score",
                "instructions": TANYA_SEVERITY,
                "criteria": PITA,
            },
        },
    }


def panggil_jev(sesi: requests.Session, body: dict, kunci: str) -> dict:
    headers = {"Authorization": f"Bearer {kunci}", "Content-Type": "application/json"}
    terakhir = ""
    for percobaan in range(4):
        try:
            r = sesi.post(URL, headers=headers, json=body, timeout=60)
        except requests.RequestException as e:
            terakhir = f"koneksi gagal: {type(e).__name__}"
            time.sleep(2**percobaan)
            continue
        if r.status_code == 200:
            return r.json()
        terakhir = f"HTTP {r.status_code}: {r.text[:300]}"
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(2**percobaan)
            continue
        break  # 400/401/404 dst: tidak ada gunanya diulang
    raise RuntimeError(terakhir)


def baca_jawaban(data: dict) -> dict:
    jwb = data["answers"]
    j, s = jwb["jenis"], jwb["severity"]
    probs = s.get("probabilities") or {}
    if probs:
        pita = int(max(probs, key=lambda k: probs[k]))
    else:
        pita = int(round(s["score"]))
    pita = max(0, min(3, pita))
    return {
        "pred_jenis": j["choice"],
        "jenis_conf": j.get("confidence"),
        "pred_pita": pita,
        "skor_severity": s.get("score"),
        "sev_conf": s.get("confidence"),
        "biaya": (data.get("usage") or {}).get("cost") or 0.0,
        "model_dipakai": data.get("model", ""),
    }


def baca_csv(path: Path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        baris = list(csv.DictReader(f))
    wajib = {"id", "isi_keluhan", "lokasi_kejadian", "golden_severity", "golden_jenis_keluhan"}
    if not baris:
        sys.exit("CSV kosong.")
    kurang = wajib - set(baris[0].keys())
    if kurang:
        sys.exit(f"Kolom tidak ditemukan di CSV: {sorted(kurang)}")
    return baris


def baca_ragu(path: Path) -> set:
    """Ambil id yang ditandai 'Ya' di kolom Ragu pada tabel markdown alasan label."""
    ragu = set()
    for teks in path.read_text(encoding="utf-8").splitlines():
        if not teks.startswith("|"):
            continue
        sel = [c.strip() for c in teks.strip().strip("|").split("|")]
        if len(sel) >= 3 and re.fullmatch(r"\d+", sel[0]) and sel[-1].lower() == "ya":
            ragu.add(int(sel[0]))
    return ragu


def persen(a, b):
    return f"{100 * a / b:.0f}% ({a}/{b})" if b else "-"


def tabel_ambang(hasil, kunci_benar, kunci_conf):
    out = ["| Ambang confidence | Baris yang diproses otomatis | Akurasi di antaranya |", "|---|---|---|"]
    n = len(hasil)
    for t in (0.0, 0.5, 0.6, 0.7, 0.8, 0.9):
        sub = [h for h in hasil if h[kunci_conf] is not None and h[kunci_conf] >= t]
        benar = sum(1 for h in sub if h[kunci_benar])
        out.append(f"| ≥ {t:.1f} | {persen(len(sub), n)} | {persen(benar, len(sub))} |")
    return out


def buat_ringkasan(hasil, ragu_set, total_biaya, model_dipakai):
    normal = [h for h in hasil if h["urutan"] == "normal" and not h["error"]]
    balik = [h for h in hasil if h["urutan"] == "terbalik" and not h["error"]]
    L = ["# Ringkasan Uji Triase Jev", ""]
    L.append(f"Model: {model_dipakai or MODEL}. Jumlah keluhan: {len(normal)}. Total biaya: ${total_biaya:.5f}.")
    L.append("")
    if not normal:
        L.append("Tidak ada hasil yang berhasil. Periksa kolom `error` di CSV hasil.")
        return "\n".join(L)

    n = len(normal)
    jb = sum(h["jenis_benar"] for h in normal)
    pb = sum(h["pita_benar"] for h in normal)
    p1 = sum(h["pita_selisih"] <= 1 for h in normal)
    L += ["## Akurasi (urutan opsi normal)", "", "| Ukuran | Hasil |", "|---|---|"]
    L.append(f"| Jenis keluhan benar | {persen(jb, n)} |")
    L.append(f"| Severity: pita tepat | {persen(pb, n)} |")
    L.append(f"| Severity: meleset paling jauh 1 pita | {persen(p1, n)} |")
    L.append("")

    if balik:
        sama = 0
        beda_ids = []
        peta_normal = {h["id"]: h for h in normal}
        for h in balik:
            m = peta_normal.get(h["id"])
            if m is None:
                continue
            if m["pred_jenis"] == h["pred_jenis"]:
                sama += 1
            else:
                beda_ids.append(h["id"])
        jb2 = sum(h["jenis_benar"] for h in balik)
        L += ["## Uji bias urutan opsi", "", "| Ukuran | Hasil |", "|---|---|"]
        L.append(f"| Akurasi jenis, urutan dibalik | {persen(jb2, len(balik))} |")
        L.append(f"| Jawaban jenis sama di kedua urutan | {persen(sama, len(balik))} |")
        L.append("")
        if beda_ids:
            L.append(f"id yang jawabannya berubah saat urutan dibalik: {', '.join(map(str, sorted(beda_ids)))}")
            L.append("")

    if ragu_set:
        L += ["## Baris yang ditandai ragu vs yakin (urutan normal)", "", "| Kelompok | Jenis benar | Pita tepat |", "|---|---|---|"]
        for nama, cek in (("Yakin", lambda i: i not in ragu_set), ("Ragu", lambda i: i in ragu_set)):
            sub = [h for h in normal if cek(h["id"])]
            L.append(
                f"| {nama} | {persen(sum(h['jenis_benar'] for h in sub), len(sub))} | "
                f"{persen(sum(h['pita_benar'] for h in sub), len(sub))} |"
            )
        L.append("")

    L += ["## Confidence dan ambang \"lempar ke manusia\" (jenis keluhan)", ""]
    L += tabel_ambang(normal, "jenis_benar", "jenis_conf")
    L += ["", "## Confidence dan ambang (severity)", ""]
    L += tabel_ambang(normal, "pita_benar", "sev_conf")
    L.append("")

    L += ["## Matriks kebingungan severity (baris = golden, kolom = Jev)", ""]
    L.append("| Golden \\ Jev | " + " | ".join(NAMA_PITA) + " |")
    L.append("|---|" + "---|" * 4)
    hitung = Counter((h["gold_pita"], h["pred_pita"]) for h in normal)
    for g in range(4):
        L.append(f"| {NAMA_PITA[g]} | " + " | ".join(str(hitung.get((g, p), 0)) for p in range(4)) + " |")
    L.append("")

    L += ["## Jenis keluhan yang paling sering tertukar", ""]
    tukar = Counter((h["gold_jenis"], h["pred_jenis"]) for h in normal if not h["jenis_benar"])
    if tukar:
        L += ["| Golden | Jev | Jumlah |", "|---|---|---|"]
        for (g, p), c in tukar.most_common():
            L.append(f"| {g} | {p} | {c} |")
    else:
        L.append("Tidak ada kesalahan jenis.")
    L.append("")

    salah = [h for h in normal if not h["jenis_benar"] or h["pita_selisih"] >= 1]
    L += ["## Baris yang salah (untuk dibaca satu per satu)", ""]
    if salah:
        L += ["| id | Golden jenis / pita | Jev jenis / pita | Confidence jenis | Teks |", "|---|---|---|---|---|"]
        for h in salah:
            teks = h["isi_keluhan"].replace("|", "/")
            teks = teks if len(teks) <= 80 else teks[:77] + "..."
            cj = f"{h['jenis_conf']:.2f}" if h["jenis_conf"] is not None else "-"
            L.append(
                f"| {h['id']} | {h['gold_jenis']} / {NAMA_PITA[h['gold_pita']]} | "
                f"{h['pred_jenis']} / {NAMA_PITA[h['pred_pita']]} | {cj} | {teks} |"
            )
    else:
        L.append("Tidak ada.")
    L += [
        "",
        "## Catatan",
        "",
        "- Label golden dibuat bersama AI dan baru ditinjau satu orang; akurasi tinggi belum berarti Jev akurat pada keluhan sungguhan.",
        "- Bila Jev berbeda dari golden, periksa dulu apakah labelnya yang bisa dibantah (lihat kolom ragu).",
        "- Endpoint Decisions API OpenRouter masih berlabel alpha dan bisa berubah.",
    ]
    return "\n".join(L)

def main():
    ap = argparse.ArgumentParser(description="Uji triase keluhan dengan Jev")
    ap.add_argument("csv", nargs="?", default="data_keluhan.csv", help="CSV data uji (bawaan: data_keluhan.csv)")
    ap.add_argument("--maks", type=int, default=0, help="batasi jumlah keluhan (0 = semua)")
    ap.add_argument("--tanpa-balik", action="store_true", help="lewati uji urutan opsi dibalik")
    ap.add_argument("--alasan", default="", help="file batch2_alasan_label.md untuk memisahkan baris ragu")
    ap.add_argument("--keluar", default="hasil_triase", help="awalan nama file keluaran")
    ap.add_argument("--jeda", type=float, default=0.3, help="jeda antar panggilan (detik)")
    ap.add_argument("--dry-run", action="store_true", help="tampilkan isi permintaan pertama lalu berhenti")
    args = ap.parse_args()

    baris = baca_csv(Path(args.csv))
    ragu_set = baca_ragu(Path(args.alasan)) if args.alasan else set()

    siap, lewati = [], []
    for b in baris:
        try:
            sev = int(float(b["golden_severity"]))
            assert 1 <= sev <= 10
            assert b["golden_jenis_keluhan"].strip() in JENIS
            siap.append((b, sev))
        except (ValueError, AssertionError, KeyError):
            lewati.append(b["id"])
    if lewati:
        print(f"Dilewati karena kunci jawaban kosong atau tidak sah: id {', '.join(lewati)}")
    if args.maks:
        siap = siap[: args.maks]
    if not siap:
        sys.exit("Tidak ada baris yang bisa diuji.")

    if args.dry_run:
        b, _ = siap[0]
        body = bangun_permintaan(b["isi_keluhan"], b["lokasi_kejadian"], balik=False)
        print(json.dumps(body, ensure_ascii=False, indent=2))
        print("\n(dry-run: tidak ada panggilan ke API)")
        return

    kunci = os.getenv("OPENROUTER_API_KEY", "")
    if not kunci:
        sys.exit("OPENROUTER_API_KEY belum diisi (di environment atau file .env).")

    urutan = [("normal", False)] + ([] if args.tanpa_balik else [("terbalik", True)])
    sesi = requests.Session()
    hasil, total_biaya, model_dipakai = [], 0.0, ""

    for b, sev in siap:
        for nama_urutan, balik in urutan:
            baris_hasil = {
                "id": int(b["id"]),
                "urutan": nama_urutan,
                "isi_keluhan": b["isi_keluhan"],
                "gold_jenis": b["golden_jenis_keluhan"].strip(),
                "gold_severity": sev,
                "gold_pita": pita_dari_angka(sev),
                "ragu": int(b["id"]) in ragu_set,
                "pred_jenis": "", "jenis_conf": None, "jenis_benar": 0,
                "pred_pita": "", "skor_severity": None, "sev_conf": None,
                "pita_benar": 0, "pita_selisih": "", "biaya": 0.0, "error": "",
            }
            try:
                data = panggil_jev(sesi, bangun_permintaan(b["isi_keluhan"], b["lokasi_kejadian"], balik), kunci)
                j = baca_jawaban(data)
                baris_hasil.update(j)
                baris_hasil["jenis_benar"] = int(j["pred_jenis"] == baris_hasil["gold_jenis"])
                baris_hasil["pita_benar"] = int(j["pred_pita"] == baris_hasil["gold_pita"])
                baris_hasil["pita_selisih"] = abs(j["pred_pita"] - baris_hasil["gold_pita"])
                total_biaya += j["biaya"]
                model_dipakai = j["model_dipakai"] or model_dipakai
                print(f"✅ id {b['id']} ({nama_urutan}): {j['pred_jenis']} / {NAMA_PITA[j['pred_pita']]}")
            except Exception as e:  # satu baris gagal tidak menghentikan semuanya
                baris_hasil["error"] = str(e)[:300]
                print(f"⚠️  id {b['id']} ({nama_urutan}) gagal: {baris_hasil['error']}")
            hasil.append(baris_hasil)
            time.sleep(args.jeda)

    kolom = ["id", "urutan", "isi_keluhan", "gold_jenis", "pred_jenis", "jenis_conf", "jenis_benar",
             "gold_severity", "gold_pita", "pred_pita", "skor_severity", "sev_conf", "pita_benar",
             "pita_selisih", "ragu", "biaya", "error"]
    csv_keluar = Path(f"{args.keluar}.csv")
    with open(csv_keluar, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=kolom, extrasaction="ignore")
        w.writeheader()
        w.writerows(hasil)

    ringkasan = buat_ringkasan(hasil, ragu_set, total_biaya, model_dipakai)
    md_keluar = Path(f"{args.keluar}_ringkasan.md")
    md_keluar.write_text(ringkasan, encoding="utf-8")
    print(f"\nSelesai. Total biaya ${total_biaya:.5f}")
    print(f"Rincian per baris : {csv_keluar}")
    print(f"Ringkasan         : {md_keluar}")


if __name__ == "__main__":
    main()  