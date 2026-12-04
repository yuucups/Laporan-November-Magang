import argparse
import csv
import sys
from datetime import datetime
from pathlib import Path

NAMA_TIER = {1: "Petinggi", 2: "Institusi Strategis", 3: "Rakyat biasa"}
TIER_AFILIASI = {
    "Kementerian atau lembaga": 1,  
    "BUMN atau BUMD": 2,
    "Kesehatan": 2,                
    "Pendidikan": 2,             
}
TIER_GOLONGAN = {
    "Layanan Publik": 2,            
    "Industri": 2,                 
}
TIER_BAWAAN = 3                    
NAMA_PITA = ["Ringan", "Sedang", "Tinggi", "Darurat"]


def tier_dari(golongan: str, afiliasi: str) -> int:
    return min(
        TIER_AFILIASI.get(afiliasi.strip(), TIER_BAWAAN),
        TIER_GOLONGAN.get(golongan.strip(), TIER_BAWAAN),
    )


def waktu(ts: str):
    for fmt in ("%m/%d/%Y %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(ts.strip(), fmt)
        except ValueError:
            pass
    return datetime.max 


def angka(teks, bawaan):
    try:
        return float(teks)
    except (TypeError, ValueError):
        return bawaan


def baca_csv(path: Path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def susun_item(hasil, akun, ambang):
    peta_akun = {int(a["id"]): a for a in akun}
    item, dilewati = [], []
    for h in hasil:
        if h.get("urutan") != "normal":
            continue
        i = int(h["id"])
        if h.get("error") or h.get("pred_pita", "") == "" or i not in peta_akun:
            dilewati.append(i)
            continue
        a = peta_akun[i]
        pred_pita = int(h["pred_pita"])
        gold_pita = int(h["gold_pita"])
        jc, sc = angka(h["jenis_conf"], None), angka(h["sev_conf"], None)
        item.append(
            {
                "id": i,
                "nama": a.get("nama", ""),
                "golongan": a.get("golongan", ""),
                "afiliasi": a.get("afiliasi", ""),
                "tier": tier_dari(a.get("golongan", ""), a.get("afiliasi", "")),
                "waktu": waktu(a.get("timestamp", "")),
                "isi": h["isi_keluhan"],
                "jev_jenis": h["pred_jenis"],
                "jev_pita": pred_pita,
                "jev_halus": angka(h["skor_severity"], float(pred_pita)),
                "gold_jenis": h["gold_jenis"],
                "gold_pita": gold_pita,
                "gold_halus": angka(h["gold_severity"], float(gold_pita)),
                "perlu_cek": (jc is None or jc < ambang or sc is None or sc < ambang),
            }
        )
    return item, dilewati


def kunci_urut(it, sumber, mode):
    pita, halus = it[f"{sumber}_pita"], it[f"{sumber}_halus"]
    dasar = (it["tier"], -pita, -halus, it["waktu"], it["id"])
    if mode == "darurat-dulu":
        return (0 if pita == 3 else 1,) + dasar
    return dasar


def antrean(item, sumber, mode):
    return sorted(item, key=lambda it: kunci_urut(it, sumber, mode))


def darurat_tertinggal(q, sumber):
    """Daftar (id, jumlah keluhan non-darurat yang dilayani lebih dulu) untuk tiap keluhan Darurat."""
    hasil, non_darurat = [], 0
    for it in q:
        if it[f"{sumber}_pita"] == 3:
            if non_darurat:
                hasil.append((it["id"], non_darurat))
        else:
            non_darurat += 1
    return hasil


def spearman(q1, q2):
    n = len(q1)
    if n < 2:
        return None
    pos2 = {it["id"]: k for k, it in enumerate(q2)}
    d2 = sum((k - pos2[it["id"]]) ** 2 for k, it in enumerate(q1))
    return 1 - 6 * d2 / (n * (n * n - 1))


def kelompok(it, sumber):
    return (it["tier"], it[f"{sumber}_pita"])


def tulis_antrean_csv(q, sumber, path):
    kolom = ["urutan", "id", "nama", "kelompok", "golongan", "afiliasi", "jenis", "tingkat", "perlu_cek_petugas", "keluhan"]
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(kolom)
        for k, it in enumerate(q, 1):
            w.writerow(
                [k, it["id"], it["nama"], NAMA_TIER[it["tier"]], it["golongan"], it["afiliasi"],
                 it[f"{sumber}_jenis"], NAMA_PITA[it[f"{sumber}_pita"]],
                 "ya" if (sumber == "jev" and it["perlu_cek"]) else "", it["isi"]]
            )


def pendek(teks, n=70):
    teks = teks.replace("|", "/")
    return teks if len(teks) <= n else teks[: n - 3] + "..."


def buat_ringkasan(item, mode, ambang, dilewati):
    qj, qg = antrean(item, "jev", mode), antrean(item, "gold", mode)
    n = len(item)
    L = ["# Ringkasan Antrean Triase", ""]
    L.append(f"Mode: **{mode}**. Jumlah keluhan: {n}. Ambang \"perlu cek petugas\": confidence < {ambang}.")
    L.append("")
    L += ["Aturan kelompok (tier akhir = yang paling istimewa dari golongan dan afiliasi):", "",
          "| Kelompok | Afiliasi | Golongan |", "|---|---|---|"]
    for t in sorted(NAMA_TIER):
        af = ", ".join(k for k, v in TIER_AFILIASI.items() if v == t) or "-"
        go = ", ".join(k for k, v in TIER_GOLONGAN.items() if v == t) or "-"
        if t == TIER_BAWAAN:
            af, go = "selain yang tercantum di atas", "selain yang tercantum di atas"
        L.append(f"| {t}. {NAMA_TIER[t]} | {af} | {go} |")
    if dilewati:
        L.append(f"\nDilewati (tanpa hasil Jev): id {', '.join(map(str, dilewati))}")
    L.append("")

    L += ["## Antrean menurut label Jev", "",
          "| No | id | Kelompok | Jenis (Jev) | Tingkat (Jev) | Cek petugas | Keluhan |", "|---|---|---|---|---|---|---|"]
    for k, it in enumerate(qj, 1):
        L.append(f"| {k} | {it['id']} | {NAMA_TIER[it['tier']]} | {it['jev_jenis']} | {NAMA_PITA[it['jev_pita']]} | "
                 f"{'ya' if it['perlu_cek'] else ''} | {pendek(it['isi'])} |")
    L.append("")

    # Kesesuaian dengan antrean dari label golden
    sama_kel = sum(kelompok(it, "jev") == kelompok(it, "gold") for it in item)
    rho = spearman(qj, qg)
    top = lambda q, k: {it["id"] for it in q[:k]}
    L += ["## Seberapa mirip dengan antrean dari label golden", "", "| Ukuran | Hasil |", "|---|---|"]
    L.append(f"| Keluhan yang masuk kelompok prioritas yang sama (golongan + tingkat) | {100 * sama_kel / n:.0f}% ({sama_kel}/{n}) |")
    L.append(f"| Korelasi urutan (Spearman, 1 = identik) | {rho:.2f} |" if rho is not None else "| Korelasi urutan | - |")
    for k in (5, 10):
        if n >= k:
            L.append(f"| Irisan {k} teratas | {len(top(qj, k) & top(qg, k))} dari {k} |")
    L.append("")
    L.append("Catatan: urutan di dalam kelompok yang sama ditentukan skor halus lalu waktu masuk, sehingga selisih kecil wajar.")
    L.append("")

    pos_g = {it["id"]: k for k, it in enumerate(qg, 1)}
    geser = sorted(((abs(k - pos_g[it["id"]]), it["id"], k, pos_g[it["id"]]) for k, it in enumerate(qj, 1)), reverse=True)[:5]
    L += ["## Lima keluhan yang posisinya paling berbeda", "", "| id | Posisi menurut Jev | Posisi menurut golden | Selisih |", "|---|---|---|---|"]
    for sel, i, pj, pg in geser:
        L.append(f"| {i} | {pj} | {pg} | {sel} |")
    L.append("")

    # Peringatan keselamatan: bandingkan kedua mode
    L += ["## Dampak urutan kelompok pada keluhan Darurat", "",
          "Berapa keluhan berpita Darurat yang harus menunggu di belakang keluhan non-darurat:", "",
          "| Mode | Berdasarkan label Jev | Berdasarkan label golden |", "|---|---|---|"]
    for m in ("ketat", "darurat-dulu"):
        a = darurat_tertinggal(antrean(item, "jev", m), "jev")
        b = darurat_tertinggal(antrean(item, "gold", m), "gold")
        total_j = sum(it["jev_pita"] == 3 for it in item)
        total_g = sum(it["gold_pita"] == 3 for it in item)
        L.append(f"| {m} | {len(a)} dari {total_j} | {len(b)} dari {total_g} |")
    L.append("")
    tertinggal = darurat_tertinggal(qj, "jev")
    if tertinggal:
        L += [f"Pada mode **{mode}** (label Jev), keluhan Darurat berikut menunggu di belakang keluhan non-darurat:", "",
              "| id | Kelompok | Jenis | Yang dilayani lebih dulu (non-darurat) |", "|---|---|---|---|"]
        peta = {it["id"]: it for it in item}
        for i, jumlah in tertinggal:
            L.append(f"| {i} | {NAMA_TIER[peta[i]['tier']]} | {peta[i]['jev_jenis']} | {jumlah} keluhan |")
        L.append("")
    L += ["## Catatan", "",
          "- Label golden dibuat bersama AI dan baru ditinjau satu orang; kesesuaian tinggi belum berarti antrean tepat untuk keluhan sungguhan.",
          "- Ambang confidence adalah dugaan awal, belum dikalibrasi dengan data yang cukup.",
          "- Pembagian kelompok dan apakah keselamatan boleh mendahului adalah keputusan kebijakan, bukan keputusan teknis."]
    return "\n".join(L), qj, qg


def main():
    ap = argparse.ArgumentParser(description="Susun antrean penanganan dari label Jev")
    ap.add_argument("hasil", help="hasil_triase.csv dari uji_triase_jev.py")
    ap.add_argument("data", help="CSV data keluhan (golongan, afiliasi, timestamp)")
    ap.add_argument("--mode", choices=["ketat", "darurat-dulu"], default="ketat")
    ap.add_argument("--ambang", type=float, default=0.8, help="di bawah ini ditandai 'perlu cek petugas' (bawaan 0.8)")
    ap.add_argument("--keluar", default="antrean", help="awalan nama file keluaran")
    args = ap.parse_args()

    hasil, akun = baca_csv(Path(args.hasil)), baca_csv(Path(args.data))
    for kolom in ("urutan", "pred_pita", "gold_pita", "skor_severity", "gold_severity", "jenis_conf", "sev_conf"):
        if hasil and kolom not in hasil[0]:
            sys.exit(f"Kolom '{kolom}' tidak ada di {args.hasil}. Pakai file hasil dari uji_triase_jev.py.")
    for kolom in ("id", "golongan", "afiliasi"):
        if akun and kolom not in akun[0]:
            sys.exit(f"Kolom '{kolom}' tidak ada di {args.data}.")

    item, dilewati = susun_item(hasil, akun, args.ambang)
    if not item:
        sys.exit("Tidak ada baris yang bisa diurutkan.")

    ringkasan, qj, qg = buat_ringkasan(item, args.mode, args.ambang, dilewati)
    tulis_antrean_csv(qj, "jev", f"{args.keluar}_jev.csv")
    tulis_antrean_csv(qg, "gold", f"{args.keluar}_golden.csv")
    Path(f"{args.keluar}_ringkasan.md").write_text(ringkasan, encoding="utf-8")

    print(f"Antrean {len(qj)} keluhan, mode {args.mode}.\n")
    print("10 teratas menurut Jev:")
    for k, it in enumerate(qj[:10], 1):
        cek = "  [cek petugas]" if it["perlu_cek"] else ""
        print(f"  {k:>2}. id {it['id']:<3} {NAMA_TIER[it['tier']]:<20} {it['jev_jenis']:<22} {NAMA_PITA[it['jev_pita']]}{cek}")
    print(f"\nFile: {args.keluar}_jev.csv, {args.keluar}_golden.csv, {args.keluar}_ringkasan.md")


if __name__ == "__main__":
    main()