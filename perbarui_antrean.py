import argparse
import csv
import random
import sys
from pathlib import Path

from laporan_triase import baca, potong, tandai, urutkan


def hitung_tahap(aktif, posisi_lama, ambang_jenis=0.8):
    urut = urutkan(aktif)
    baris = []
    for i, d in enumerate(urut, 1):
        lama = posisi_lama.get(d["id"])
        if not posisi_lama:
            ket = "awal"            
        elif lama is None:
            ket = "BARU"
        elif lama > i:
            ket = "naik %d" % (lama - i)
        elif lama < i:
            ket = "turun %d" % (i - lama)
        else:
            ket = "tetap"
        baris.append({"urut": i, "lama": lama, "ket": ket, "d": d,
                      "cek": "ya" if tandai(d, ambang_jenis) else "tidak"})
    return baris


def tulis_csv(path, baris, tahap):
    kolom = ["urutan_sekarang", "urutan_sebelumnya", "perubahan", "masuk_di_tahap", "id", "tingkat",
             "jenis", "skor", "perlu_dicek", "ringkas_keluhan"]
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(kolom)
        for b in baris:
            d = b["d"]
            w.writerow([b["urut"], "" if b["lama"] is None else b["lama"], b["ket"], d["tahap"],
                        d["id"], d["tingkat"], d["jenis"], "%.2f" % d["skor"], b["cek"], potong(d["teks"])])


def bagi_dari_satu_file(data, awal, tahap, seed):
    if not 0 < awal < len(data):
        sys.exit("--awal harus antara 1 dan %d." % (len(data) - 1))
    urutan = data[:]
    random.Random(seed).shuffle(urutan)         
    kelompok = [urutan[:awal]]
    sisa = urutan[awal:]
    langkah = tahap if tahap > 0 else len(sisa)
    for i in range(0, len(sisa), langkah):
        kelompok.append(sisa[i:i + langkah])
    return kelompok


def bagi_dari_dua_file(awal, tambahan, tahap):
    ids = {d["id"] for d in awal}
    dobel = sorted(ids & {d["id"] for d in tambahan})
    if dobel:
        sys.exit("id ini ada di kedua file: %s" % dobel[:10])
    langkah = tahap if tahap > 0 else len(tambahan)
    kelompok = [awal]
    for i in range(0, len(tambahan), langkah):
        kelompok.append(tambahan[i:i + langkah])
    return kelompok


def susun_semua(kelompok, awalan, ambang_jenis=0.8, tulis=True):
    hasil = []
    aktif, posisi_lama = [], {}
    for n, isi in enumerate(kelompok, 1):
        for d in isi:
            d["tahap"] = n
        aktif = aktif + isi
        baris = hitung_tahap(aktif, posisi_lama, ambang_jenis)
        if tulis:
            nama = "%s_tahap%d%s.csv" % (awalan, n, "_awal" if n == 1 else "")
            tulis_csv(nama, baris, n)
        posisi_lama = {b["d"]["id"]: b["urut"] for b in baris}
        hasil.append(baris)
    return hasil


def tabel_baris(baris, maks=10):
    L = ["| Urutan sekarang | Sebelumnya | Perubahan | Keluhan | Tingkat | Jenis |", "|---|---|---|---|---|---|"]
    for b in baris[:maks]:
        d = b["d"]
        L.append("| %d | %s | %s | #%d | %s | %s |" % (b["urut"], b["lama"] if b["lama"] is not None else "-",
                                                    b["ket"], d["id"], d["tingkat"], d["jenis"]))
    return L


def laporan(hasil, ada_acak, awalan):
    L = ["# Perubahan urutan antrean saat data keluhan bertambah", "",
         "Setiap tahap adalah satu CSV (%s_tahapN.csv). Tahap 1 adalah urutan **sebelum** ada data tambahan. "
         "Tahap berikutnya adalah urutan **sesudah** data tambahan masuk." % awalan, "",
         "Aturan urutan: tingkat menurut Jev (Kritis, Tinggi, Sedang, Ringan), lalu skor tertinggi, lalu id terkecil. "
         "Kelompok pelanggan belum dipakai karena data akun belum ada.%s" %
         (" Urutan kedatangan keluhan diacak dengan benih tetap (kedatangan bukan urutan waktu sebenarnya)." if ada_acak else ""), "",
         "## Ringkasan per tahap", "",
         "| Tahap | Masuk | Total di antrean | Keluhan lama bergeser ke belakang | Keluhan lama tetap | Baru masuk 10 teratas |", "|---|---|---|---|---|---|"]
    for n, baris in enumerate(hasil, 1):
        baru = [b for b in baris if b["d"]["tahap"] == n]
        turun = sum(b["ket"].startswith("turun") for b in baris)
        tetap = sum(b["ket"] == "tetap" for b in baris)
        top = sum(1 for b in baris[:10] if b["ket"] == "BARU")
        L.append("| %d%s | %d | %d | %s | %s | %s |" % (
            n, " (awal)" if n == 1 else "", len(baru), len(baris),
            "-" if n == 1 else turun, "-" if n == 1 else tetap, "-" if n == 1 else top))
    L += ["", "Catatan: \"turun\" berarti keluhan lama bergeser ke belakang karena keluhan baru yang lebih penting menyalip di depannya. "
          "Keluhan lama tidak pernah naik di sini karena belum ada keluhan yang keluar dari antrean (petugas mengambil keluhan belum disimulasikan).", ""]
    L += ["## Urutan 10 teratas sebelum data tambahan (tahap 1)", ""] + tabel_baris(hasil[0]) + [""]
    for n in range(1, len(hasil)):
        baris = hasil[n]
        L += ["## Urutan 10 teratas setelah tahap %d" % (n + 1), ""] + tabel_baris(baris) + [""]
        turun = sorted([b for b in baris if b["ket"].startswith("turun")], key=lambda b: -int(b["ket"].split()[1]))[:3]
        if turun:
            L.append("Keluhan lama yang paling jauh bergeser ke belakang: " + ", ".join(
                "#%d (%s, %s)" % (b["d"]["id"], b["d"]["tingkat"], b["ket"]) for b in turun) + ".")
            L.append("")
    return "\n".join(L)


def uji_sendiri():
    gagal = 0

    def cek(nama, ok):
        nonlocal gagal
        print(("LULUS  " if ok else "GAGAL  ") + nama)
        gagal += 0 if ok else 1

    def d(id_, tingkat, skor):
        return {"id": id_, "teks": "t%d" % id_, "jenis": "Gangguan Internet", "jenis_conf": 0.9,
                "tingkat": tingkat, "skor": skor, "tingkat_conf": 0.9}
    awal = [d(1, "Tinggi", 2.0), d(2, "Sedang", 1.0), d(3, "Ringan", 0.1)]
    tambah = [d(4, "Kritis", 2.8), d(5, "Ringan", 0.0)]
    h = susun_semua([awal, tambah], "tidak_dipakai", tulis=False)
    t1, t2 = h
    cek("tahap 1 urut Tinggi, Sedang, Ringan", [b["d"]["id"] for b in t1] == [1, 2, 3])
    cek("Kritis baru langsung urutan 1 dan berlabel BARU", t2[0]["d"]["id"] == 4 and t2[0]["ket"] == "BARU")
    cek("tiga keluhan lama masing-masing turun 1 karena disalip Kritis",
        [b["ket"] for b in t2 if b["d"]["id"] in (1, 2, 3)] == ["turun 1", "turun 1", "turun 1"])
    cek("Ringan baru dengan skor lebih rendah berada paling belakang", t2[-1]["d"]["id"] == 5 and t2[-1]["ket"] == "BARU")
    cek("urutan unik 1 sampai N", sorted(b["urut"] for b in t2) == list(range(1, len(t2) + 1)))
    cek("jumlah tahap 2 sama dengan semua keluhan", len(t2) == 5)
    # pembagian tetap untuk benih sama
    data = [d(i, "Sedang", float(i)) for i in range(1, 21)]
    k1 = [[x["id"] for x in g] for g in bagi_dari_satu_file([dict(x) for x in data], 8, 4, 1)]
    k2 = [[x["id"] for x in g] for g in bagi_dari_satu_file([dict(x) for x in data], 8, 4, 1)]
    cek("pembagian sama untuk benih sama", k1 == k2)
    cek("semua keluhan terbagi tepat satu kali", sorted(sum(k1, [])) == list(range(1, 21)))
    print("\nSemua uji lulus." if gagal == 0 else "\n%d uji GAGAL." % gagal)
    return gagal


def main():
    ap = argparse.ArgumentParser(description="Urutan antrean sebelum dan sesudah data tambahan")
    ap.add_argument("hasil", nargs="?", help="file hasil Jev (mis. hasil_uji_v1.csv)")
    ap.add_argument("--tambahan", help="file hasil Jev berisi data tambahan (mode dua file)")
    ap.add_argument("--awal", type=int, default=50, help="mode satu file: jumlah keluhan di antrean awal")
    ap.add_argument("--tahap", type=int, default=0, help="jumlah keluhan per tahap tambahan (0 = semua sekaligus)")
    ap.add_argument("--seed", type=int, default=20261118, help="benih acak untuk urutan kedatangan (mode satu file)")
    ap.add_argument("--keluar", default="antrean", help="awalan nama file keluaran")
    ap.add_argument("--ambang-jenis", type=float, default=0.8)
    ap.add_argument("--tes", action="store_true")
    args = ap.parse_args()
    if args.tes:
        sys.exit(1 if uji_sendiri() else 0)
    if not args.hasil:
        sys.exit("Sebutkan file hasil Jev, mis. python perbarui_antrean.py hasil_uji_v1.csv")

    data, dilewati, _ = baca(Path(args.hasil))
    if args.tambahan:
        tambahan, _, _ = baca(Path(args.tambahan))
        kelompok, ada_acak = bagi_dari_dua_file(data, tambahan, args.tahap), False
    else:
        kelompok, ada_acak = bagi_dari_satu_file(data, args.awal, args.tahap, args.seed), True
    hasil = susun_semua(kelompok, args.keluar, args.ambang_jenis)
    teks = laporan(hasil, ada_acak, args.keluar)
    Path(args.keluar + "_perubahan.md").write_text(teks, encoding="utf-8")
    print(teks)
    print("\nTersimpan: %d file CSV (%s_tahap1_awal.csv dst.) dan %s_perubahan.md" % (len(hasil), args.keluar, args.keluar))


if __name__ == "__main__":
    main()
