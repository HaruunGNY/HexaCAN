"""
Tam kayıt (sadece okuma): uzun sürüşte bütün motor verileri, benzin ↔ LPG geçişleri ve gövde hattı trafiği.

1. Kontak açık, motor kapalıyken: 5 sn iki hat dinlenir (başka bir cihaz motor beynine OBD'den soru soruyor mu?), sonra ön kontrol
   (hava basıncı ↔ MAP, su/emme sıcaklığı, arıza kodları).
2. Sonra sürekli kayıt: her tur devir, STFT, LTFT, ön O2, MAP, su, yük, hız; her 5 turda bir avans, emme havası,
   gaz kelebeği, arka O2, yakıt sistemi durumu. Gövde hattının (kanal 2) bütün trafiği ayrı dosyaya.

  python tam_kayit.py          # durdurmak için Ctrl+C (en çok 40 dk)
Çıktılar: raporlar/tam_kayit_<zaman>.csv, raporlar/tam_kayit_<zaman>_govde.csv
"""
import os
import sys
import time
from datetime import datetime

sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
BURASI = os.path.dirname(os.path.abspath(__file__))
KOK = os.path.dirname(BURASI)
sys.path.insert(0, os.path.join(KOK, "arayuz"))

import serial  # noqa: E402

import adaptor as adaptor_mod  # noqa: E402
import deney  # noqa: E402
from derin_tara import Uyg, port_bul  # noqa: E402

RAPOR = os.path.join(KOK, "raporlar")
MOTOR = 0x10
SURE_SN = 40 * 60
HER_TUR = [("0C", "devir"), ("06", "stft"), ("07", "ltft"), ("14", "o2"), ("0B", "map"), ("05", "su"), ("04", "yuk"),
           ("0D", "hiz")]
SEYREK = [("0E", "avans"), ("0F", "emme_hava"), ("11", "kelebek"), ("15", "o2_arka"), ("03", "yakit_durum")]
# Tester soruları: bunları biz göndermeden görürsek başka bir cihaz (Atiker beyni) soruyor demektir
SORU_KIMLIK = {0x7DF: "11 bit yayın", 0x7E0: "11 bit motor", 0x18DB33F1: "29 bit yayın", 0x18DA10F1: "29 bit motor"}


def coz(pid, m):
    a = m[2:]
    if pid == "0C":
        return (a[0] << 8 | a[1]) / 4
    if pid in ("06", "07"):
        s = a[0] - 256 if a[0] >= 128 else a[0]  # ham işaretli; Fiat STFT ters işaretli (analizde düzeltilir)
        return round(s * 100 / 128, 1)
    if pid in ("14", "15"):
        return round(a[0] * 0.005, 3)
    if pid in ("05", "0F"):
        return a[0] - 40
    if pid in ("04", "11"):
        return round(a[0] * 100 / 255, 1)
    if pid == "0E":
        return a[0] / 2 - 64
    return a[0]


def dtc(m):
    kod = []
    for i in range(2, len(m) - 1, 2):
        a, b = m[i], m[i + 1]
        if a or b:
            kod.append("PCBU"[a >> 6] + f"{(a >> 4) & 3}{a & 0xF:X}{b:02X}")
    return kod


def baglan(uyg):
    """Portu açıp adaptörü başlatır; iki kanalı döndürür (USB koparsa yeniden bağlanmak için de kullanılır)."""
    ad = adaptor_mod.Adaptor(serial.Serial(port_bul(None), 1000000, timeout=0.02), uyg.olay)
    uyg.adaptor = ad
    ad.baslat()
    return ad, ad.kanallar[1], ad.kanallar[2]


def teshise_al(k1):
    k1.mod_degistir("teshis")
    k1.komut("M18DAF100")
    k1.komut("mFFFFFF00")


def main():
    uyg = Uyg()
    ad, k1, k2 = baglan(uyg)
    d = deney.Deney(uyg, RAPOR)
    zaman = datetime.now().strftime("%Y%m%d_%H%M%S")
    yol = os.path.join(RAPOR, f"tam_kayit_{zaman}.csv")
    govde_yol = os.path.join(RAPOR, f"tam_kayit_{zaman}_govde.csv")
    govde = open(govde_yol, "w", encoding="utf-8")
    govde.write("zaman;saat;kimlik;veri\n")
    goruldu = {}

    def dinle(no, hat, kimlik, veri, t):
        if kimlik in SORU_KIMLIK:
            goruldu.setdefault((no, kimlik), [0, bytes(veri).hex(" ").upper()])[0] += 1

    def yakala(no, hat, kimlik, veri, t):
        if no == 2:
            govde.write(f"{t:.3f};{datetime.fromtimestamp(t):%H:%M:%S.%f};{kimlik:08X};{bytes(veri).hex(' ').upper()}\n")

    def sor(pid, bekle=0.15):
        r = k1.istek(0x18DB33F1, None, "01" + pid, bekle, tek_cevap=True, dolgu=True)
        m = (r.get(MOTOR) or [None])[0]
        return coz(pid, m) if m and m[0] == 0x41 and m[1] == int(pid, 16) else ""   # başka soran varsa cevabı karışmasın

    try:
        if k1.hat != "hizli":
            uyg.olay("Kanal 1 hızlı hatta değil (OBD 6/14)", "hata")
            return
        # 1) Dinleme: Atiker beyni soru soruyor mu?
        ad.yakala = dinle
        time.sleep(5)
        ad.yakala = None
        if goruldu:
            for (no, kimlik), (n, ornek) in goruldu.items():
                print(f"ATİKER? kanal {no}: {SORU_KIMLIK[kimlik]} ({kimlik:X}) {n} kez, ör. {ornek}")
        else:
            print("Dinleme: 5 sn içinde başka bir cihazın OBD sorusu görülmedi (motor çalışınca tekrar bakılacak).")

        # 2) Ön kontrol
        teshise_al(k1)
        baro, mp, su, emme = sor("33", 0.3), sor("0B", 0.3), sor("05", 0.3), sor("0F", 0.3)
        print(f"ÖN KONTROL  hava basıncı {baro} kPa | MAP {mp} kPa (motor kapalıyken ikisi ~aynı olmalı) | "
              f"su {su} °C | emme havası {emme} °C")
        for servis, ad_ in (("03", "kayıtlı"), ("07", "bekleyen")):
            r = k1.istek(0x18DB33F1, None, servis, 0.4, tek_cevap=True, dolgu=True)
            m = (r.get(MOTOR) or [None])[0]
            print(f"ÖN KONTROL  motor {ad_} arıza kodları: {dtc(m) if m else 'cevap yok'}")

        # 3) Sürekli kayıt
        if k2.hat:
            ad.yakala = yakala
        basliklar = ["zaman", "saat"] + [a for _, a in HER_TUR] + [a for _, a in SEYREK]
        f = open(yol, "w", encoding="utf-8")
        f.write(";".join(basliklar) + "\n")
        uyg.olay(f"Kayıt: {yol}")
        print("HAZIR: motoru çalıştırabilirsin.")
        print("saat      devir  stft  ltft   o2V  map  su  yük  hız")
        t0, tur, cevapsiz, son_yaz = time.time(), 0, 0, 0
        seyrek = {}
        while time.time() - t0 < SURE_SN:
            t = time.time()
            try:
                satir = {a: sor(p) for p, a in HER_TUR}
                if tur % 5 == 0:
                    seyrek = {a: sor(p) for p, a in SEYREK}
                satir.update(seyrek)
                tur += 1
                if satir["devir"] == "":
                    cevapsiz += 1
                    if cevapsiz >= 3:
                        d._kanal_tazele(k1, MOTOR)
                        teshise_al(k1)
                        cevapsiz = 0
                else:
                    cevapsiz = 0
            except serial.SerialException:
                # USB anlık koptu: eski bağlantıyı bırak, port geri gelene kadar yeniden dene, kayda aynı dosyadan devam et
                print(f"{datetime.now():%H:%M:%S} USB BAĞLANTISI KOPTU, yeniden bağlanılıyor...")
                ad.yakala = None
                try:
                    ad.kapat()
                except Exception:
                    pass
                while time.time() - t0 < SURE_SN:
                    time.sleep(2)
                    try:
                        ad, k1, k2 = baglan(uyg)
                        teshise_al(k1)
                        if k2.hat:
                            ad.yakala = yakala
                        print(f"{datetime.now():%H:%M:%S} yeniden bağlandı, kayıt devam ediyor")
                        break
                    except Exception:
                        continue
                continue
            saat = datetime.fromtimestamp(t).strftime("%H:%M:%S.%f")[:-4]
            f.write(";".join([f"{t:.2f}", saat] + [str(satir.get(b, "")) for b in basliklar[2:]]) + "\n")
            f.flush()
            if t - son_yaz >= 1:
                g = satir.get
                print(f"{saat[:8]} {g('devir'):>6} {g('stft'):>5} {g('ltft'):>5} {g('o2'):>5} {g('map'):>4} "
                      f"{g('su'):>3} {g('yuk'):>4} {g('hiz'):>4}")
                son_yaz = t
    except KeyboardInterrupt:
        pass
    finally:
        ad.yakala = None
        try:
            k1.komut("m00000000")
        except Exception:
            pass
        ad.kapat()
        govde.close()
        uyg.olay(f"Kayıt bitti: {yol} ve {govde_yol}")


if __name__ == "__main__":
    main()
