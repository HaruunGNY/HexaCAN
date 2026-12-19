"""
LPG denemesi canlı kaydı (sadece okuma): motor beyninden OBD + seçili veri adresleri sürekli okunur (kanal 1, süzgeçli,
hızlı), gövde hattının bütün trafiği dinlenir (kanal 2, sadece dinleme). Her tur ekrana bir satır yazılır.

  python lpg_kayit.py            # durdurmak için Ctrl+C (en çok 15 dk)
  python lpg_kayit.py --hizli    # sadece devir / STFT / O2 / MAP: saniyede ~8 satır (geçiş anını yakalamak için)
Çıktılar: raporlar/lpg_kayit_<zaman>.csv (motor değerleri), raporlar/lpg_kayit_<zaman>_govde.csv (gövde hattı)
"""
import os
import sys
import time
from datetime import datetime

sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
BURASI = os.path.dirname(os.path.abspath(__file__))
KOK = os.path.dirname(BURASI)
sys.path.insert(0, os.path.join(KOK, "arayuz"))

import adaptor as adaptor_mod  # noqa: E402
import deney  # noqa: E402
from derin_tara import Uyg, port_bul  # noqa: E402

RAPOR = os.path.join(KOK, "raporlar")
MOTOR = 0x10
OBD = [("0C", "devir"), ("06", "stft"), ("07", "ltft"), ("14", "o2"), ("0B", "map"), ("05", "su"), ("0F", "emme_hava")]
# 22.10.2026'da benzin ↔ LPG denemesinde değişenler + bilinenler
DID = ["1002", "1004", "1009", "1811", "1812", "181F", "1865", "1898", "189A", "18A7", "192F", "1934", "1935",
       "1936", "194F", "196C", "196D"]
SURE_SN = 15 * 60


def obd_coz(pid, m):
    a = m[2:]
    if pid == "0C":
        return (a[0] << 8 | a[1]) / 4
    if pid in ("06", "07"):
        s = a[0] - 256 if a[0] >= 128 else a[0]       # Fiat: işaretli bayt ×100/128
        return round(s * 100 / 128, 1)
    if pid == "14":
        return round(a[0] * 0.005, 3)
    if pid in ("05", "0F"):
        return a[0] - 40
    return a[0]


def main():
    global OBD, DID
    if "--hizli" in sys.argv:
        OBD = [("0C", "devir"), ("06", "stft"), ("07", "ltft"), ("14", "o2"), ("0B", "map"), ("0D", "hiz")]
        DID = []
    uyg = Uyg()
    seri = __import__("serial").Serial(port_bul(None), 1000000, timeout=0.02)
    ad = adaptor_mod.Adaptor(seri, uyg.olay)
    uyg.adaptor = ad
    d = deney.Deney(uyg, RAPOR)
    zaman = datetime.now().strftime("%Y%m%d_%H%M%S")
    yol = os.path.join(RAPOR, f"lpg_kayit_{zaman}.csv")
    govde_yol = os.path.join(RAPOR, f"lpg_kayit_{zaman}_govde.csv")
    k1, k2 = ad.kanallar[1], ad.kanallar[2]
    govde = open(govde_yol, "w", encoding="utf-8")
    govde.write("zaman;saat;kimlik;veri\n")

    def yakala(no, hat, kimlik, veri, t):
        if no == 2:
            govde.write(f"{t:.3f};{datetime.fromtimestamp(t):%H:%M:%S.%f};{kimlik:08X};{bytes(veri).hex(' ').upper()}\n")

    try:
        if not ad.baslat() or k1.hat != "hizli":
            uyg.olay("Kanal 1 hızlı hatta değil", "hata")
            return
        k1.mod_degistir("teshis")
        k1.komut("M18DAF100")
        k1.komut("mFFFFFF00")
        if k2.hat:
            ad.yakala = yakala            # kanal 2 dinleme modunda kalır (hatta hiçbir şey gönderilmez)
        basliklar = ["zaman", "saat"] + [a for _, a in OBD] + [f"22_{x}" for x in DID]
        f = open(yol, "w", encoding="utf-8")
        f.write(";".join(basliklar) + "\n")
        uyg.olay(f"Kayıt: {yol}")
        print("saat      devir  stft%   o2V  map  su | 192F  1811 1812  196C  196D  1934 1936 | 1002")
        t0 = time.time()
        cevapsiz = 0
        while time.time() - t0 < SURE_SN:
            t = time.time()
            satir = {}
            for pid, ad_ in OBD:
                r = k1.istek(0x18DB33F1, None, "01" + pid, 0.15, tek_cevap=True, dolgu=True)
                m = (r.get(MOTOR) or [None])[0]
                satir[ad_] = obd_coz(pid, m) if m and m[0] == 0x41 and m[1] == int(pid, 16) else ""
            for did in DID:
                m = d._sor(k1, MOTOR, "22" + did, 0.15)
                if m and m[0] == 0x62:
                    v = m[3:]
                    sayi = int.from_bytes(v, "big")
                    if len(v) == 2 and did in ("196C", "196D", "1824") and sayi >= 0x8000:
                        sayi -= 0x10000
                    satir["22_" + did] = sayi
                else:
                    satir["22_" + did] = ""
            if satir.get("devir") == "":
                cevapsiz += 1
                if cevapsiz >= 3:
                    d._kanal_tazele(k1, MOTOR)
                    k1.komut("M18DAF100")
                    k1.komut("mFFFFFF00")
                    cevapsiz = 0
            else:
                cevapsiz = 0
            saat = datetime.fromtimestamp(t).strftime("%H:%M:%S.%f")[:-4]
            f.write(";".join([f"{t:.2f}", saat] + [str(satir.get(b, "")) for b in basliklar[2:]]) + "\n")
            f.flush()
            g = lambda x: satir.get(x, "")  # noqa: E731
            print(f"{saat[:8]} {g('devir'):>6} {g('stft'):>6} {g('o2'):>5} {g('map'):>4} {g('su'):>3} | "
                  f"{g('22_192F'):>5} {g('22_1811'):>4} {g('22_1812'):>4} {g('22_196C'):>5} {g('22_196D'):>5} "
                  f"{g('22_1934'):>5} {g('22_1936'):>4} | {g('22_1002')}")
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
