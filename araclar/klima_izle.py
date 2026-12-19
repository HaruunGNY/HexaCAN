"""
Klima beyninin (gövde hattı, adres 0x98) canlı verilerini izler. Sadece okuma.
Amaç: sıcaklık düğmesi en soğuktan en sıcağa çevrilirken hangi değerin değiştiğini görüp karışım klapesinin
gerçekten hareket edip etmediğini anlamak.

Başta bir kez arıza kodları (19 02 FF), sonra sürekli 22 0262, 22 0263 ve 22 0283 (0264–026D'nin toplu hali)
okunur. Her satır ekrana ve raporlar/klima_izle_<zaman>.csv'ye yazılır; bir önceki satırdan farklı olan değer * ile işaretlenir.

  python klima_izle.py          # Ctrl+C ile durdur (en çok 10 dk)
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
import bilgi  # noqa: E402
import deney  # noqa: E402
from derin_tara import Uyg, port_bul  # noqa: E402

RAPOR = os.path.join(KOK, "raporlar")
KLIMA = 0x98
SURE_SN = 10 * 60
ADLAR = ["0262", "0263", "0264", "0265", "0266", "0267", "0268", "0269", "026A", "026B", "026C", "026D"]


def main():
    uyg = Uyg()
    seri = __import__("serial").Serial(port_bul(None), 1000000, timeout=0.02)
    ad = adaptor_mod.Adaptor(seri, uyg.olay)
    uyg.adaptor = ad
    d = deney.Deney(uyg, RAPOR)
    yol = os.path.join(RAPOR, f"klima_izle_{datetime.now():%Y%m%d_%H%M%S}.csv")
    try:
        if not ad.baslat():
            return
        k = next((x for x in ad.kanallar.values() if x.hat == "govde"), None)
        if not k:
            uyg.olay("Gövde hattı bulunamadı (OBD 1/9)", "hata")
            return
        k.mod_degistir("teshis")
        k.komut("M18DAF100")
        k.komut("mFFFFFF00")
        m = d._sor(k, KLIMA, "1902FF", 1.5)
        if m and m[0] == 0x59:
            kodlar = [f"{bilgi.dtc_kod(m[j], m[j + 1])}-{m[j + 2]:02X}/{m[j + 3]:02X}" for j in range(3, len(m) - 3, 4)]
            print(f"KLİMA ARIZA KODLARI: {kodlar or 'yok'}")
        else:
            print(f"KLİMA ARIZA KODLARI: cevap {m.hex(' ').upper() if m else 'yok'}")
        f = open(yol, "w", encoding="utf-8")
        f.write("zaman;saat;" + ";".join(ADLAR) + "\n")
        print("HAZIR. saat     " + " ".join(f"{x:>6}" for x in ADLAR))
        onceki, t0, bos = {}, time.time(), 0
        while time.time() - t0 < SURE_SN:
            t = time.time()
            deger = {}
            for did in ("0262", "0263"):
                m = d._sor(k, KLIMA, "22" + did, 0.4)
                if m and m[0] == 0x62:
                    deger[did] = int.from_bytes(m[3:], "big")
            m = d._sor(k, KLIMA, "220283", 0.6)
            if m and m[0] == 0x62 and len(m) >= 23:
                for i, did in enumerate(ADLAR[2:]):
                    deger[did] = m[3 + 2 * i] << 8 | m[4 + 2 * i]
            if not deger:
                bos += 1
                if bos >= 3:
                    d._kanal_tazele(k, KLIMA)
                    k.komut("M18DAF100")
                    k.komut("mFFFFFF00")
                    bos = 0
                continue
            bos = 0
            saat = datetime.fromtimestamp(t).strftime("%H:%M:%S")
            f.write(f"{t:.2f};{saat};" + ";".join(str(deger.get(x, "")) for x in ADLAR) + "\n")
            f.flush()
            print(f"{saat} " + " ".join(
                f"{str(deger.get(x, '')) + ('*' if onceki.get(x) not in (None, deger.get(x)) else ' '):>6}" for x in ADLAR))
            onceki = deger
    except KeyboardInterrupt:
        pass
    finally:
        try:
            for k in ad.kanallar.values():
                k.komut("m00000000")
        except Exception:
            pass
        ad.kapat()
        uyg.olay(f"Kayıt bitti: {yol}")


if __name__ == "__main__":
    main()
