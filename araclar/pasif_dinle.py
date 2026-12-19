"""
Tamamen pasif dinleme: adaptör iki hatta da sadece DİNLEME modunda (MCP2515 listen-only), hatta hiçbir şey göndermez.
Amaç: başka bir cihazın (ör. OBD'li bir LPG beyni) motor beynine OBD sorusu sorup sormadığını, bizim sorularımız onu
susturmadan görmek. Motor çalıştırılmadan ÖNCE başlatılmalı ve bu kontak döngüsünde başka hiçbir program (bizim
kayıt programları, ELM327) çalıştırılmamalı.

Bilinen trafik (bilgi.HAT_IMZASI) dışındaki her kimlik ilk görüldüğü anla birlikte ekrana ve
raporlar/pasif_dinle_<zaman>.csv'ye yazılır. 30 sn'de bir özet ve hata sayaçları (REC/TEC) basılır.

  python pasif_dinle.py          # Ctrl+C ile durdur (en çok 20 dk)
"""
import os
import sys
import threading
import time
from datetime import datetime

sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
BURASI = os.path.dirname(os.path.abspath(__file__))
KOK = os.path.dirname(BURASI)
sys.path.insert(0, os.path.join(KOK, "arayuz"))

import serial  # noqa: E402

import adaptor as adaptor_mod  # noqa: E402
import bilgi  # noqa: E402
from derin_tara import Uyg, port_bul  # noqa: E402

RAPOR = os.path.join(KOK, "raporlar")
SURE_SN = 20 * 60


def teshis_mi(kimlik):
    return kimlik == 0x7DF or 0x7E0 <= kimlik <= 0x7EF or (kimlik >> 16) in (0x18DA, 0x18DB)


def main():
    uyg = Uyg()
    ad = adaptor_mod.Adaptor(serial.Serial(port_bul(None), 1000000, timeout=0.02), uyg.olay)
    uyg.adaptor = ad
    yol = os.path.join(RAPOR, f"pasif_dinle_{datetime.now():%Y%m%d_%H%M%S}.csv")
    f = open(yol, "w", encoding="utf-8")
    f.write("zaman;saat;kanal;kimlik;veri\n")
    kilit = threading.Lock()
    sayac = {1: 0, 2: 0}
    yeni = {}   # (kanal, kimlik) -> [adet, ilk saat, örnekler]
    imza = {}

    def yakala(no, hat, kimlik, veri, t):
        with kilit:
            sayac[no] += 1
            if kimlik in imza.get(no, set()) and not teshis_mi(kimlik):
                return
            o = bytes(veri).hex(" ").upper()
            g = yeni.get((no, kimlik))
            if g is None:
                g = yeni[(no, kimlik)] = [0, datetime.fromtimestamp(t).strftime("%H:%M:%S"), []]
                print(f"{g[1]} ★ YENİ KİMLİK kanal {no}: {kimlik:08X} {'(TEŞHİS)' if teshis_mi(kimlik) else ''}  {o}")
            g[0] += 1
            if len(g[2]) < 8 and o not in g[2]:
                g[2].append(o)
            f.write(f"{t:.3f};{datetime.fromtimestamp(t):%H:%M:%S.%f};{no};{kimlik:08X};{o}\n")

    try:
        if not ad.baslat():
            return
        for no, k in ad.kanallar.items():
            imza[no] = bilgi.HAT_IMZASI.get(k.hat, set())
        print(f"Dinleme başladı (hiçbir şey gönderilmiyor). Kayıt: {yol}")
        print("ŞİMDİ motoru çalıştırabilirsin.")
        ad.yakala = yakala
        t0 = son = time.time()
        while time.time() - t0 < SURE_SN:
            time.sleep(1)
            if time.time() - son >= 30:
                son = time.time()
                with kilit:
                    ozet = ", ".join(f"{k:08X}×{v[0]}" for (n, k), v in yeni.items()) or "yok"
                    s1, s2 = sayac[1], sayac[2]
                hata = []
                for n, k in ad.kanallar.items():
                    h = k.durum_oku() if k.var else None
                    if h:
                        hata.append(f"kanal {n} REC {h.get('rec')} TEC {h.get('tec')}")
                print(f"{datetime.now():%H:%M:%S}  çerçeve: hızlı {s1}, gövde {s2} | yeni kimlikler: {ozet} | "
                      f"hata sayaçları: {', '.join(hata)}")
    except KeyboardInterrupt:
        pass
    finally:
        ad.yakala = None
        ad.kapat()
        f.close()
        print("\n== SONUÇ ==")
        if not yeni:
            print("Bilinen trafik dışında hiçbir kimlik görülmedi: bu sürede kimse motor beynine OBD sorusu sormadı.")
        for (no, kimlik), (n, ilk, ornek) in sorted(yeni.items()):
            print(f"kanal {no} {kimlik:08X} {'TEŞHİS' if teshis_mi(kimlik) else ''} {n} kez, ilk {ilk}, ör. {' | '.join(ornek)}")


if __name__ == "__main__":
    main()
