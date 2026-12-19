"""
Derin tarama (komut satırı): iki hatta (iki MCP2515) ya da tek hatta, sadece OKUMA sorularıyla her köşeyi arar.

Adımlar (her kanal için, iki kanal aynı anda):
  dinle   hattı 30 sn dinle: tanımadığımız gönderici / yeni kimlik (gaz beyni CAN'de yayın yapıyor olabilir)
  adres   bütün adresler 0x00-0xFF, dört farklı soruyla (3E00, 3E, 1081, 1A90, 22F190)
  yayin   yayın soruları (OBD 01/03/07/09 ve UDS), cevap veren herkes
  tester  cevap vermeyen adreslere farklı test cihazı adresleriyle (F0, F2... ) soru
  can11   11 bit kimlikler 0x000-0x7FF (hatta kullanılmayanlar), 3E00 ve 1081
  kodlar  bulunan her beynin tanıdığı bütün arıza kodları (19 0A) ve kayıtlı kodlar (19 02 FF)
  veri    bulunan her beyinde veri kimlikleri: 21 00-FF ve 22 xxxx'in ~4300'lük bölümü

Sonuçlar raporlar/derin_tarama.json'a yazılır; yarıda kesilirse (Ctrl+C) kaldığı yerden devam eder.
Silme / yazma / kodlama / kilit açma soruları kodda engelli (arayuz/teshis.py IZINLI).

  python derin_tara.py                       # COM23 (ya da ilk FTDI), bütün adımlar, bütün kanallar
  python derin_tara.py --adim adres,yayin    # sadece seçili adımlar
  python derin_tara.py --kanal 2             # sadece kanal 2
  python derin_tara.py --demo                # araç olmadan simülatörle
"""
import argparse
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
import sahte  # noqa: E402

RAPOR = os.path.join(KOK, "raporlar")


class Uyg:
    """deney.Deney'in beklediği küçük uygulama yüzü (arayüz olmadan)."""

    def __init__(self):
        self.adaptor = None
        self.isciler = {}
        self.kayit_yolu = None

    def olay(self, mesaj, seviye="bilgi"):
        isaret = {"hata": "!!", "uyari": "! "}.get(seviye, "  ")
        print(f"{datetime.now():%H:%M:%S} {isaret} {mesaj}")

    def kayit(self, ac):
        pass


def port_bul(istenen):
    if istenen:
        return istenen
    import serial.tools.list_ports
    portlar = list(serial.tools.list_ports.comports())
    ftdi = [p.device for p in portlar if p.vid == 0x0403]
    if not ftdi:
        print("FTDI bulunamadı. Takılı portlar: " + (", ".join(f"{p.device} ({p.description})" for p in portlar) or "yok"))
        sys.exit(1)
    return "COM23" if "COM23" in ftdi else ftdi[0]


def ozet_yaz(d, yol):
    satirlar = [f"Derin tarama özeti {datetime.now():%d.%m.%Y %H:%M}", ""]
    for hat, h in d.kesif["hatlar"].items():
        satirlar.append(f"=== {bilgi.HATLAR.get(hat, {}).get('ad', hat)}")
        satirlar.append("Cevap veren adresler:")
        for ad, v in sorted(h["adresler"].items()):
            bil = bilgi.MODULLER.get((hat, int(ad, 16)), {}).get("ad", "BİLİNMEYEN / YENİ")
            satirlar.append(f"  0x{ad}  {bil:30}  {v['soru']} -> {v['cevap']}")
        if h["tester"]:
            satirlar.append("Farklı test cihazı adresiyle cevap verenler:")
            for ad, v in sorted(h["tester"].items()):
                satirlar.append(f"  0x{ad}  tester 0x{v['tester']}  {v['cevap']}")
        if h["yayin"]:
            satirlar.append("Yayın sorularına cevaplar:")
            for x, v in sorted(h["yayin"].items()):
                satirlar.append(f"  {x:12} {v}")
        if h.get("dinle"):
            satirlar.append("Dinlemede görülen kimlikler (* = imzada yok, ! = tanımadığımız gönderici):")
            for x, v in sorted(h["dinle"].items()):
                satirlar.append(f"  {'!' if v['yeni_gonderen'] else ' '}{'*' if v['yeni_kimlik'] else ' '} {x} "
                                f"gönderen {v['gonderen']} {v['hz']} Hz  {' | '.join(v['veri'][:3])}")
        if h.get("kodlar"):
            satirlar.append("Arıza kodları (19 0A: tanıdığı bütün kodlar / 19 02: kayıtlı):")
            for ad, v in sorted(h["kodlar"].items()):
                d, kk = v.get("desteklenen"), v.get("kayitli")
                satirlar.append(f"  0x{ad} tanıdığı: {len(d) if isinstance(d, list) else d}  kayıtlı: "
                                f"{', '.join(kk) if isinstance(kk, list) else kk}")
                if isinstance(d, list):
                    for j in range(0, len(d), 8):
                        satirlar.append("      " + "  ".join(d[j:j + 8]))
        if h["can11"]:
            satirlar.append("11 bit cevaplar:")
            for x, v in sorted(h["can11"].items()):
                satirlar.append(f"  {x}  {v}")
        for ad, m in sorted(h["moduller"].items()):
            satirlar.append(f"Beyin 0x{ad}: {len(m['bulunan'])} veri kimliği, kilitli {len(m['kilitli'])}, "
                            f"koşul {len(m['kosul'])}  (taranan {m['konum']})")
            for istek, v in sorted(m["bulunan"].items()):
                satirlar.append(f"    {istek[:2]} {istek[2:]:6} -> {v}")
            if m["kilitli"]:
                satirlar.append("    kilitli (güvenlik erişimi ister): " + " ".join(m["kilitli"]))
            if m["kosul"]:
                satirlar.append("    koşul uygun değil: " + " ".join(m["kosul"]))
            if m.get("oturum"):
                satirlar.append("    bu oturumda kapalı servisler (genişletilmiş oturum ister): " + " ".join(m["oturum"]))
        satirlar.append("")
    with open(yol, "w", encoding="utf-8") as f:
        f.write("\n".join(satirlar))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port")
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--adim", default="dinle,adres,yayin,tester,can11,kodlar,veri")
    ap.add_argument("--kanal", default="1,2")
    a = ap.parse_args()

    uyg = Uyg()
    if a.demo:
        seri, port = sahte.SahteAdaptor("hizli", "govde"), "simülatör"
    else:
        import serial
        port = port_bul(a.port)
        seri = serial.Serial(port, 1000000, timeout=0.02)
    uyg.olay(f"Port: {port}")
    ad = adaptor_mod.Adaptor(seri, uyg.olay)
    uyg.adaptor = ad
    # Simülatör sonuçları gerçek araç sonuçlarına karışmasın (devam kaydı da ayrı)
    d = deney.Deney(uyg, os.path.join(RAPOR, "simulator") if a.demo else RAPOR)
    try:
        if not ad.baslat():
            uyg.olay("Adaptör cevap vermedi: Discovery USB'si ve FTDI takılı mı?", "hata")
            return
        kanallar = [int(x) for x in a.kanal.split(",")]
        calisan = []
        for no in kanallar:
            k = ad.kanallar[no]
            if not k.var or not k.hat:
                uyg.olay(f"Kanal {no}: {'yok' if not k.var else 'hat bulunamadı'}, atlanıyor", "uyari")
                continue
            if not k.mod_degistir("teshis"):
                continue
            hata = d.tarama_baslat(no, a.adim.split(","))
            if hata:
                uyg.olay(hata, "hata")
            else:
                calisan.append(no)
        if not calisan:
            return
        gosterilen, son_ilerleme = 0, 0
        while any(d.isler[n]["durum"] == "calisiyor" for n in calisan):
            time.sleep(0.5)
            bulgular = list(d.bulgular)
            for b in bulgular[gosterilen:]:
                print(f"{b['zaman']} {'★ ' if b['onemli'] else '  '}K{b['kanal']} {b['metin']}")
            gosterilen = len(bulgular)
            if time.time() - son_ilerleme > 15:
                son_ilerleme = time.time()
                for n in calisan:
                    i = d.isler[n]
                    kalan = f", ~{i['kalan_sn'] // 60} dk {i['kalan_sn'] % 60} sn kaldı" if i["kalan_sn"] else ""
                    k = ad.kanallar[n]
                    k.durum_oku()
                    print(f"    [K{n} {k.hat}] adım {i['adim']}: {i['ilerleme']}/{i['toplam']}{kalan} · "
                          f"REC {k.durum.get('rec')} TEC {k.durum.get('tec')}")
    except KeyboardInterrupt:
        uyg.olay("Durduruluyor (kaldığı yer kaydedilecek)…", "uyari")
        d.tarama_durdur()
        bitis = time.time() + 5
        while time.time() < bitis and any(i["durum"] == "calisiyor" for i in d.isler.values()):
            time.sleep(0.2)
    finally:
        yol = os.path.join(d.klasor, f"derin_tarama_ozet_{datetime.now():%Y%m%d_%H%M%S}.txt")
        if d.kesif["hatlar"]:
            ozet_yaz(d, yol)
            uyg.olay(f"Özet: {yol}")
        ad.kapat()


if __name__ == "__main__":
    main()
