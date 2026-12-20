"""
Arayüzün otomatik testleri (araç gerekmez, simülatörle):  python -m unittest test_arayuz -v
"""
import csv
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.request

BURASI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BURASI)

import adaptor  # noqa: E402
import bilgi  # noqa: E402
import karisim  # noqa: E402
import sahte  # noqa: E402
import teshis  # noqa: E402


def kur(**ayar):
    olaylar = []
    a = adaptor.Adaptor(sahte.SahteAdaptor(**ayar), lambda m, s: olaylar.append((s, m)))
    a.baslat()
    return a, olaylar


def bekle(kosul, sure=30):
    bitis = time.time() + sure
    while time.time() < bitis:
        if kosul():
            return True
        time.sleep(0.1)
    return False


class IkiKanal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a, cls.olaylar = kur(hat1="hizli", hat2="govde")
        cls.isci = {no: teshis.TeshisIsci(cls.a.kanallar[no], lambda m, s="bilgi": cls.olaylar.append((s, m)))
                    for no in (1, 2)}
        for no in (1, 2):
            cls.a.kanallar[no].mod_degistir("teshis")
            cls.isci[no].tara(False)
        bekle(lambda: all(w.tarama["durum"] == "bitti" for w in cls.isci.values()))
        bekle(lambda: {0x05, 0x0C, 0x42} <= set(cls.isci[1].obd), 15)     # 0x42 sırayla okunan verilerden

    @classmethod
    def tearDownClass(cls):
        for w in cls.isci.values():
            w.durdur()
        cls.a.kapat()

    def test_hatlar_tanindi(self):
        self.assertEqual(self.a.kanallar[1].hat, "hizli")
        self.assertEqual(self.a.kanallar[2].hat, "govde")
        self.assertTrue(self.a.kanallar[2].var)

    def test_izleyici_trafik(self):
        k1, k2 = self.a.kanallar[1].izleyici, self.a.kanallar[2].izleyici
        self.assertGreater(k1.hiz(), 300)
        self.assertGreater(k2.hiz(), 50)
        ids1 = {s["kimlik"] for s in k1.tablo()}
        self.assertTrue({f"{k:08X}" for k in bilgi.HAT_IMZASI["hizli"]} <= ids1)
        ids2 = {s["kimlik"] for s in k2.tablo()}
        self.assertTrue({f"{k:08X}" for k in bilgi.HAT_IMZASI["govde"]} <= ids2)

    def test_hizli_hat_beyinleri(self):
        w = self.isci[1]
        self.assertEqual(sorted(w.tarama["bulunan"]), [0x10, 0x28, 0x30, 0x40])
        self.assertEqual(w.moduller[0x10]["kimlik"]["F187"], "51847330")
        self.assertEqual(w.moduller[0x10]["kimlik"]["F190"], "")           # boş VIN gizlenir
        self.assertEqual(w.moduller[0x40]["kimlik"]["F190"], "ZFA19900000123456")
        self.assertIn(("U0001", 0x88, 0x08), w.moduller[0x28]["dtc"])
        self.assertEqual(len(w.moduller[0x40]["dtc"]), 4)

    def test_govde_hatti_beyinleri(self):
        w = self.isci[2]
        self.assertEqual(sorted(w.tarama["bulunan"]), [0x40, 0x60, 0x98, 0xA0, 0xC0])
        self.assertEqual(w.moduller[0x98]["kimlik"]["F187"], "735501599")
        self.assertIn(("B1909", 0x77, 0x4D), w.moduller[0x98]["dtc"])
        self.assertEqual(len(w.moduller[0xC0]["dtc"]), 15)

    def test_obd_canli(self):
        obd = self.isci[1].obd
        self.assertIn(0x0C, obd)
        self.assertTrue(600 < obd[0x0C]["deger"] < 800)
        self.assertEqual(obd[0x05]["deger"], 92)
        self.assertTrue(13 < obd[0x42]["deger"] < 14.5)
        self.assertEqual(self.isci[1].obd_yakit, "kapalı döngü")

    def test_motor_beyni_dolgu_kurali(self):
        k = self.a.kanallar[1]
        self.assertEqual(k.istek(0x18DA10F1, 0x18DAF110, "3E00", 0.3, dolgu=True), {})
        self.assertEqual(k.istek(0x18DA10F1, 0x18DAF110, "3E00", 0.3)[0x10], [bytes([0x7E, 0x00])])

    def test_cok_cerceveli_cevap(self):
        r = self.a.kanallar[2].istek(0x18DA40F1, 0x18DAF140, "22F190", 0.6)
        self.assertEqual(r[0x40][0][3:].decode(), "ZFA19900000123456")

    def test_koruma_yok(self):
        self.assertEqual(self.a.kanallar[1].koruma_sayisi, 0)
        self.assertFalse([m for s, m in self.olaylar if s == "hata"])


class Guvenlik(unittest.TestCase):
    def test_izin_listesi(self):
        for istek in ("3E00", "3E", "1001", "1081", "22F190", "1902FF", "1A91", "010C"):
            self.assertTrue(teshis.guvenli_mi(istek), istek)
        for istek in ("14FFFFFF", "2701", "2EF19000", "3101FF00", "1003", "1002", "1101", "2F010003", "34"):
            self.assertFalse(teshis.guvenli_mi(istek), istek)

    def test_isci_izinsiz_istek_gondermez(self):
        a, _ = kur(hat1="hizli", ikinci_mcp=False)
        try:
            a.kanallar[1].mod_degistir("teshis")
            w = teshis.TeshisIsci(a.kanallar[1], lambda *x: None)
            with self.assertRaises(AssertionError):
                w._istek(0x10, "14FFFFFF")
            w.durdur()
        finally:
            a.kapat()


class DtcSilme(unittest.TestCase):
    def test_motor_dururken_siler(self):
        a, _ = kur(hat1="hizli", ikinci_mcp=False, motor_calisiyor=False)
        try:
            a.kanallar[1].mod_degistir("teshis")
            w = teshis.TeshisIsci(a.kanallar[1], lambda *x: None)
            self.assertEqual(w.motor_devri(), 0)
            self.assertTrue(w._dtc_oku(0x28))
            s = w.dtc_sil(0x28)
            self.assertTrue(s["tamam"], s)
            self.assertEqual(s["sonra"], [])
            self.assertIn(bytes.fromhex("0414FFFFFF"), [v for _, k, v in a.s.gonderilen if k == 0x18DA28F1])
            w.durdur()
        finally:
            a.kapat()

    def test_motor_calisirken_sunucu_silmez(self):
        import sunucu
        uyg = sunucu.Uygulama()
        uyg.baglan(demo=True)
        try:
            bekle(lambda: uyg.baglanti["durum"] == "bagli", 20)
            bekle(lambda: all(w.tarama["durum"] == "bitti" for w in uyg.isciler.values()), 30)
            hata = uyg.dtc_sil("hizli", 0x28)
            self.assertIn("Motor çalışıyor", hata)
            self.assertFalse(any(v[:2] == bytes([0x04, 0x14]) for _, _, v in uyg.adaptor.s.gonderilen))
        finally:
            uyg.kes()


class AracDavranisi(unittest.TestCase):
    """19.12.2026'da araçta görülen iki durum."""

    def test_motor_beyni_uzun_kod_listesi(self):
        # Akü söküldükten sonra motor beyni ~100 "test tamamlanmadı" kaydı döndürüp 15. parçada kesiyor:
        # bütün liste okunamazsa sadece gerçek arızalar (19 02 0D) istenmeli
        motor = bilgi.SON_TARAMA["hizli"][0x10]
        eski = motor["dtc"]
        motor["dtc"] = [("U0001", 0x88, 0x08)] + [("P0201", 0x11, 0x40)] * 100
        a, olaylar = kur(hat1="hizli", ikinci_mcp=False, motor_calisiyor=False)
        try:
            a.kanallar[1].mod_degistir("teshis")
            w = teshis.TeshisIsci(a.kanallar[1], lambda m, s="bilgi": olaylar.append((s, m)))
            self.assertEqual(w._dtc_oku(0x10), [("U0001", 0x88, 0x08)])
            self.assertTrue(any("gerçek arızalar" in m for _, m in olaylar))
            gonderilen = [v for _, k, v in a.s.gonderilen if k == 0x18DA10F1]
            self.assertIn(bytes.fromhex("0319020D"), gonderilen)
            w.durdur()
        finally:
            motor["dtc"] = eski
            a.kapat()

    def test_kendiliginden_sifirlanan_kanal_yeniden_acilir(self):
        # MCP2515 kendiliğinden sıfırlanıp ayar moduna düşerse (hiç çerçeve gelmez) kanal önceki modunda açılmalı
        a, olaylar = kur(hat1="hizli", ikinci_mcp=False)
        try:
            k = a.kanallar[1]
            k.mod_degistir("teshis")
            w = teshis.TeshisIsci(k, lambda m, s="bilgi": olaylar.append((s, m)))
            a.s.kanallar[0].acik = 0          # simülatörde çip sıfırlandı (CANSTAT 0x80)
            self.assertTrue(bekle(lambda: any("sıfırlanmış" in m for _, m in olaylar), 15))
            self.assertTrue(bekle(lambda: k.mod == "teshis" and a.s.kanallar[0].acik == 1, 5))
            # Çok sık olursa güvenlik için dinlemede kalır
            w._yeniden_acilis = [time.time()] * 5
            a.s.kanallar[0].acik = 0
            self.assertTrue(bekle(lambda: k.mod == "dinleme" and a.s.kanallar[0].acik == 2, 15))
            w.durdur()
        finally:
            a.kapat()


class KarisimBirim(unittest.TestCase):
    def doldur(self, k, adet, devir, map_, stft, o2=0.4, t0=1000.0, yakit_kod=2, su=90):
        for i in range(adet):
            k.ekle(t0 + i * 0.3, devir=devir, stft=stft, ltft=-68.0, o2=o2, map_=map_, su=su, yuk=10, hiz=0, yakit_kod=yakit_kod)
        return t0 + adet * 0.3

    def bolge(self, k, kod, yakit="lpg", simdi=None):
        return next(b for b in k.anlik(simdi)["bolgeler"] if b["kod"] == kod)[yakit]

    def test_stft_isareti(self):
        cevir = bilgi.OBD_PIDLER[0x06][2]
        self.assertEqual(cevir([0xE6]), 20.3)        # ham eksi: bu beyinde fakir, yakıt ekliyor
        self.assertEqual(cevir([0x1A]), -20.3)       # ham artı: zengin, yakıt kısıyor
        self.assertEqual(bilgi.OBD_PIDLER[0x07][2]([169]), -68.0)

    def test_bolge_sinirlari(self):
        self.assertEqual(karisim.bolge_bul(700, 28), "rolanti")
        self.assertEqual(karisim.bolge_bul(2500, 30), "yuksuz")
        self.assertEqual(karisim.bolge_bul(1800, 42), "hafif")
        self.assertEqual(karisim.bolge_bul(2300, 62), "orta")
        self.assertIsNone(karisim.bolge_bul(4500, 95))
        self.assertIsNone(karisim.bolge_bul(None, 30))

    def test_gecersiz_ornek(self):
        n = karisim.gecersiz_neden
        self.assertIsNone(n(700, -5, 0.4, 90, 2))
        self.assertIn("çalışmıyor", n(0, 0, 0.4, 90, 2))
        self.assertIn("ısınıyor", n(700, -5, 0.4, 50, 2))
        self.assertIn("Açık döngü", n(1800, 0, 0.0, 90, 4))
        self.assertIn("eksik", n(700, None, 0.4, 90, 2))
        self.assertIn("bekleniyor", n(700, -5, 0.4, 90, None))

    def test_hukum_sinirlari(self):
        self.assertEqual(karisim.hukum(-10), "zengin")
        self.assertEqual(karisim.hukum(-9.9), "normal")
        self.assertEqual(karisim.hukum(9.9), "normal")
        self.assertEqual(karisim.hukum(10), "fakir")
        self.assertEqual(karisim.hukum(None), "bekliyor")

    def test_zengin_ve_fakir_anlik(self):
        k = karisim.Karisim()
        t = self.doldur(k, 30, 700, 28, -22)
        h = k.anlik(t)["hukum"]
        self.assertEqual((h["durum"], h["ort"]), ("zengin", -22.0))
        self.assertIn("kısıyor", h["aciklama"])
        k = karisim.Karisim()
        t = self.doldur(k, 30, 2300, 62, 30)
        h = k.anlik(t)["hukum"]
        self.assertEqual(h["durum"], "fakir")
        self.assertIn("Çok Fakir", h["baslik"])
        self.assertIn("ekliyor", h["aciklama"])
        k = karisim.Karisim()
        t = self.doldur(k, 30, 700, 28, 3)
        self.assertEqual(k.anlik(t)["hukum"]["durum"], "normal")

    def test_anlik_hukum_bolgeleri_karistirmaz(self):
        # Rölantide −22, hemen ardından yükte +22: iki bölgeyi birlikte ortalamak "normal" gösterirdi
        k = karisim.Karisim()
        t = self.doldur(k, 12, 700, 28, -22)
        t = self.doldur(k, 3, 1800, 42, 22, t0=t)
        self.assertEqual(k.anlik(t)["hukum"]["baslik"], "Ölçülüyor…")
        t = self.doldur(k, 10, 1800, 42, 22, t0=t)
        h = k.anlik(t)["hukum"]
        self.assertEqual((h["durum"], h["ort"]), ("fakir", 22.0))
        self.assertIn("LPG, hafif yük", h["aciklama"])

    def test_acik_dongu_sayilmaz(self):
        k = karisim.Karisim()
        t = self.doldur(k, 30, 2300, 62, 80, yakit_kod=4)
        a = k.anlik(t)
        self.assertEqual(a["gecerli"], 0)
        self.assertEqual(a["toplam"], 30)
        self.assertEqual(self.bolge(k, "orta", simdi=t)["n"], 0)
        self.assertEqual(a["hukum"]["durum"], "bekliyor")

    def test_az_veride_hukum_yok(self):
        k = karisim.Karisim()
        t = self.doldur(k, 14, 700, 28, -30)
        self.assertEqual(self.bolge(k, "rolanti", simdi=t)["hukum"], "bekliyor")
        t = self.doldur(k, 1, 700, 28, -30, t0=t)
        self.assertEqual(self.bolge(k, "rolanti", simdi=t)["hukum"], "zengin")

    def test_veri_kesilince_eski(self):
        k = karisim.Karisim()
        t = self.doldur(k, 30, 700, 28, -22)
        self.assertEqual(k.anlik(t + 5)["hukum"]["durum"], "eski")

    def test_yakitlar_ayri_tutulur(self):
        k = karisim.Karisim()
        t = self.doldur(k, 20, 700, 28, -20)
        k.yakit_sec("benzin")
        self.assertEqual(k.anlik(t)["hukum"]["durum"], "bekliyor")   # anlık hüküm eski yakıttan gelmez
        t = self.doldur(k, 20, 700, 28, 1, t0=t)
        a = k.anlik(t)
        r = a["bolgeler"][0]
        self.assertEqual((r["lpg"]["ort"], r["benzin"]["ort"], r["fark"]), (-20.0, 1.0, -21.0))
        self.assertTrue(any("LPG benzinden 21 puan daha zengin" in y for y in a["yorumlar"]))

    def test_yorum_gercek_desen(self):
        k = karisim.Karisim()
        t = self.doldur(k, 20, 700, 28, -13)
        t = self.doldur(k, 20, 2300, 62, 40, t0=t)
        y = k.anlik(t)["yorumlar"]
        self.assertEqual(len(y), 1)
        self.assertIn("rölantide fazla, yükte az gaz", y[0])

    def test_yorum_benzinde_ayni_sapma(self):
        k = karisim.Karisim()
        t = self.doldur(k, 20, 2300, 62, 25)
        k.yakit_sec("benzin")
        t = self.doldur(k, 20, 2300, 62, 22, t0=t)
        self.assertTrue(any("motor tarafı" in y for y in k.anlik(t)["yorumlar"]))

    def test_dalgali_rolanti(self):
        k = karisim.Karisim()
        t = self.doldur(k, 40, 700, 28, -25)
        t = self.doldur(k, 40, 700, 28, 5, t0=t)
        a = k.anlik(t)
        r = a["bolgeler"][0]["lpg"]
        self.assertEqual((r["aralik"], r["dalgali"]), ([-25, 5], True))
        self.assertTrue(any("sabit değil" in y and "-25%" in y for y in a["yorumlar"]))
        k = karisim.Karisim()
        t = self.doldur(k, 80, 700, 28, -13)
        self.assertFalse(k.anlik(t)["bolgeler"][0]["lpg"]["dalgali"])

    def test_kayit_dosyasi(self):
        with tempfile.TemporaryDirectory() as d:
            k = karisim.Karisim(d)
            self.doldur(k, 3, 700, 28, -13)
            yol = k.dosya_yolu
            k.kapat()
            with open(yol, encoding="utf-8") as f:
                satirlar = list(csv.DictReader(f, delimiter=";"))
            self.assertEqual(len(satirlar), 3)
            self.assertEqual((satirlar[0]["yakit"], satirlar[0]["bolge"], satirlar[0]["gecerli"]), ("lpg", "rolanti", "1"))

    def test_gercek_kayit(self):
        # 29.10.2026 kaydı (araç, yeni Atiker): rölanti zengin, yük fakir çıkmalı; referans değerler bu sonuç
        yol = os.path.join(BURASI, "..", "raporlar", "tam_kayit_20261029_125915.csv")
        if not os.path.exists(yol):
            self.skipTest("kayıt yok")
        k = karisim.Karisim()
        bir = lambda v: float(v) if v else None  # noqa: E731
        with open(yol, encoding="utf-8") as f:
            for x in csv.DictReader(f, delimiter=";"):
                s, d = bir(x["stft"]), bir(x["yakit_durum"])
                t = float(x["zaman"])
                k.ekle(t, bir(x["devir"]), None if s is None else -s, bir(x["ltft"]), bir(x["o2"]), bir(x["map"]),
                       bir(x["su"]), bir(x["yuk"]), bir(x["hiz"]), None if d is None else int(d))
        for b in k.anlik(t)["bolgeler"]:
            self.assertEqual(b["lpg"]["hukum"], {"rolanti": "zengin"}.get(b["kod"], "fakir"), b)
            self.assertEqual(b["lpg"]["ort"], {"rolanti": -12.7, "yuksuz": 15.7, "hafif": 24.3, "orta": 40.2}[b["kod"]])
        self.assertTrue(k.anlik(t)["bolgeler"][0]["lpg"]["dalgali"])


class KarisimSimulator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import sunucu
        cls.uyg = sunucu.Uygulama()
        cls.uyg.surus_hizi = 6.0            # 60 sn'lik sürüş döngüsü 10 sn'ye iner
        cls.uyg.baglan(demo=True)
        bekle(lambda: cls.uyg.baglanti["durum"] == "bagli", 20)
        bekle(lambda: cls.uyg.karisim.toplam > 5, 30)

    @classmethod
    def tearDownClass(cls):
        yol = cls.uyg.karisim.dosya_yolu
        cls.uyg.kes()
        if yol and os.path.exists(yol):
            os.remove(yol)

    def senaryo(self, ad):
        self.assertIsNone(self.uyg.karisim_islem({"islem": "senaryo", "ad": ad}))

    def bolgeler_hazir(self):
        return all(b["lpg"]["n"] >= karisim.MIN_ORNEK for b in self.uyg.karisim.anlik()["bolgeler"])

    def sonuc(self):
        self.assertTrue(bekle(self.bolgeler_hazir, 40), self.uyg.karisim.anlik()["bolgeler"])
        return {b["kod"]: b["lpg"] for b in self.uyg.karisim.anlik()["bolgeler"]}

    def test_zengin(self):
        self.senaryo("zengin")
        s = self.sonuc()
        self.assertEqual({v["hukum"] for v in s.values()}, {"zengin"})
        self.assertAlmostEqual(s["rolanti"]["ort"], -22, delta=4)

    def test_fakir(self):
        self.senaryo("fakir")
        s = self.sonuc()
        self.assertEqual({v["hukum"] for v in s.values()}, {"fakir"})
        self.assertAlmostEqual(s["orta"]["ort"], 30, delta=4)

    def test_normal(self):
        self.senaryo("normal")
        self.assertEqual({v["hukum"] for v in self.sonuc().values()}, {"normal"})
        self.assertIn("normal", " ".join(self.uyg.karisim.anlik()["yorumlar"]))

    def test_gercek_ve_yakit_fark(self):
        self.senaryo("gercek")
        s = self.sonuc()
        self.assertEqual(s["rolanti"]["hukum"], "zengin")
        self.assertEqual(s["orta"]["hukum"], "fakir")
        self.assertIn("rölantide fazla, yükte az gaz", " ".join(self.uyg.karisim.anlik()["yorumlar"]))
        self.uyg.karisim_islem({"islem": "yakit", "yakit": "benzin"})
        try:
            self.assertFalse(self.uyg.adaptor.s.lpg)
            self.assertTrue(bekle(lambda: all(b["benzin"]["n"] >= karisim.MIN_ORNEK
                                              for b in self.uyg.karisim.anlik()["bolgeler"]), 40))
            b = {x["kod"]: x for x in self.uyg.karisim.anlik()["bolgeler"]}
            self.assertAlmostEqual(b["rolanti"]["benzin"]["ort"], -1, delta=4)
            self.assertLess(b["rolanti"]["fark"], -5)
        finally:
            self.uyg.karisim_islem({"islem": "yakit", "yakit": "lpg"})

    def test_yakit_kesme_sayilmaz(self):
        self.senaryo("gercek")
        self.assertTrue(bekle(self.bolgeler_hazir, 40))
        a = self.uyg.karisim.anlik()
        self.assertLess(a["gecerli"], a["toplam"])

    def test_sadece_okuma(self):
        izinli = {0x01, 0x03, 0x07, 0x09, 0x0A, 0x10, 0x19, 0x1A, 0x21, 0x22, 0x3E}
        for _, _, v in list(self.uyg.adaptor.s.gonderilen):
            if v[0] >> 4 == 0 and len(v) > 1:
                self.assertIn(v[1], izinli, v.hex())


class Baglanti(unittest.TestCase):
    def test_usb_kopunca_yeniden_baglanir(self):
        import sunucu
        uyg = sunucu.Uygulama()
        uyg.baglan(demo=True)
        try:
            self.assertTrue(bekle(lambda: uyg.karisim.toplam > 5, 40))
            eski, once = uyg.adaptor, uyg.karisim.toplam
            eski.s.kopar()
            self.assertTrue(bekle(lambda: uyg.baglanti["durum"] == "koptu" or uyg.adaptor is not eski, 10))
            self.assertTrue(bekle(lambda: uyg.adaptor is not eski and uyg.baglanti["durum"] == "bagli", 30))
            self.assertTrue(bekle(lambda: uyg.karisim.toplam > once + 5, 30))    # veriler silinmedi, kayıt sürüyor
            self.assertTrue(any("USB bağlantısı koptu" in o["mesaj"] for o in uyg.olaylar))
        finally:
            yol = uyg.karisim.dosya_yolu
            uyg.kes()
            if yol and os.path.exists(yol):
                os.remove(yol)
        self.assertFalse(uyg.yeniden)
        self.assertEqual(uyg.baglanti["durum"], "yok")

    def test_kontak_sonradan_acilinca_veri_baslar(self):
        a, _ = kur(hat1="hizli", ikinci_mcp=False)
        try:
            a.s.kontak_kapali = True
            a.kanallar[1].mod_degistir("teshis")
            k = karisim.Karisim()
            w = teshis.TeshisIsci(a.kanallar[1], lambda *x: None, k)
            w.tara(False)
            self.assertTrue(bekle(lambda: w.tarama["durum"] == "bitti", 30))
            self.assertFalse(w.obd_aktif)
            a.s.kontak_kapali = False
            self.assertTrue(bekle(lambda: w.obd_aktif, 12))
            self.assertTrue(bekle(lambda: k.toplam > 3, 10))
            w.durdur()
        finally:
            a.kapat()

    def test_baska_cihazin_cevabi_karismaz(self):
        # Hatta Atiker de soruyorsa motorun ona verdiği cevap bize gelebilir: yanlış veriye yazılmamalı
        a, _ = kur(hat1="hizli", ikinci_mcp=False)
        try:
            a.kanallar[1].mod_degistir("teshis")
            w = teshis.TeshisIsci(a.kanallar[1], lambda *x: None)
            w.durdur()
            w.obd_destek = [0x05]
            w.obd_aktif = True
            w.isler = __import__("queue").Queue()
            w._obd = lambda istek: bytes([0x41, 0x0C, 0x20, 0x00])
            w._obd_tur()
            self.assertEqual(w.obd, {})
        finally:
            a.kapat()


class TekKanalVeHatalar(unittest.TestCase):
    def test_tek_mcp(self):
        a, olaylar = kur(hat1="hizli", ikinci_mcp=False)
        try:
            self.assertFalse(a.kanallar[2].var)
            self.assertEqual(a.kanallar[1].hat, "hizli")
        finally:
            a.kapat()

    def test_eski_yazilim(self):
        # Bugün karttaki tek kanallı yazılım: "2v" komutuna öneksiz \a döner
        a, olaylar = kur(hat1="govde", ikinci_mcp=False, eski_yazilim=True)
        try:
            self.assertFalse(a.kanallar[2].var)
            self.assertEqual(a.kanallar[1].hat, "govde")
            self.assertEqual(a.kanallar[1].komut("v"), "vF407-MCP")
        finally:
            a.kapat()

    def test_hat_takili_degil(self):
        a, olaylar = kur(hat1=None, hat2=None)
        try:
            self.assertIsNone(a.kanallar[1].hat)
            self.assertTrue(any("trafik yok" in m for s, m in olaylar))
        finally:
            a.kapat()

    def test_ayni_hatta_iki_kanal_uyarisi(self):
        a, olaylar = kur(hat1="hizli", hat2="hizli")
        try:
            self.assertTrue(any("aynı hatta" in m for s, m in olaylar))
        finally:
            a.kapat()

    def test_koruma_devreye_girer(self):
        olaylar = []
        a = adaptor.Adaptor(sahte.SahteAdaptor(hat1="hizli", ikinci_mcp=False, koruma_sn=0.5),
                            lambda m, s: olaylar.append((s, m)))
        try:
            a.baslat()
            k = a.kanallar[1]
            k.mod_degistir("teshis")
            self.assertTrue(bekle(lambda: k.koruma_sayisi == 1, 5))
            self.assertEqual(k.mod, "dinleme")
            self.assertTrue(any(s == "hata" and "KORUMA" in m for s, m in olaylar))
            self.assertEqual(k.istek(0x18DA10F1, 0x18DAF110, "3E00", 0.3), {})   # dinlemede istek gitmez
        finally:
            a.kapat()


class Sunucu(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import sunucu
        from http.server import ThreadingHTTPServer
        cls.sunucu = sunucu
        cls.http = ThreadingHTTPServer(("127.0.0.1", 0), sunucu.Isleyici)
        cls.url = f"http://127.0.0.1:{cls.http.server_address[1]}"
        threading.Thread(target=cls.http.serve_forever, daemon=True).start()
        sunucu.UYG.baglan(demo=True)
        bekle(lambda: sunucu.UYG.baglanti["durum"] == "bagli", 20)
        bekle(lambda: all(w.tarama["durum"] == "bitti" for w in sunucu.UYG.isciler.values()), 30)

    @classmethod
    def tearDownClass(cls):
        cls.sunucu.UYG.kes()
        cls.http.shutdown()

    def al(self, yol):
        with urllib.request.urlopen(self.url + yol, timeout=5) as r:
            return r.read().decode("utf-8")

    def test_sayfa(self):
        self.assertIn("HexaCAN", self.al("/"))
        self.assertIn("akisBaslat", self.al("/web/app.js"))
        self.assertIn("karisimCiz", self.al("/web/app.js"))
        self.assertIn('id="k-hukum"', self.al("/"))
        self.assertIn("--ana", self.al("/web/stil.css"))

    def test_durum(self):
        d = json.loads(self.al("/api/durum"))
        self.assertEqual(d["baglanti"]["durum"], "bagli")
        self.assertTrue(d["hatlar"]["hizli"]["canli"] and d["hatlar"]["govde"]["canli"])
        adlar = [m["ad"] for m in d["hatlar"]["govde"]["moduller"]]
        self.assertIn("Klima kontrol paneli", adlar)
        klima = next(m for m in d["hatlar"]["govde"]["moduller"] if m["adres"] == "0x98")
        self.assertEqual(klima["dtc"][0]["kod"], "B1909-77")
        self.assertEqual(klima["dtc"][0]["seviye"], "aktif")
        self.assertTrue(d["bulunamayanlar"])

    def test_izleyici_ve_gecmis(self):
        v = json.loads(self.al("/api/izleyici?kanal=2"))
        self.assertEqual(v["hat"], "govde")
        self.assertTrue(any(s["kimlik"] == "0E094000" for s in v["satirlar"]))
        bekle(lambda: json.loads(self.al("/api/gecmis?pid=0C&sn=120")), 10)
        self.assertTrue(json.loads(self.al("/api/gecmis?pid=0C&sn=120")))

    def test_karisim_api(self):
        gonder = lambda v: json.loads(urllib.request.urlopen(urllib.request.Request(  # noqa: E731
            self.url + "/api/karisim", data=json.dumps(v).encode(), headers={"Content-Type": "application/json"},
            method="POST"), timeout=5).read())
        k = json.loads(self.al("/api/durum"))["karisim"]
        self.assertEqual(k["yakit"], "lpg")
        self.assertEqual([b["kod"] for b in k["bolgeler"]], ["rolanti", "yuksuz", "hafif", "orta"])
        self.assertTrue(gonder({"islem": "yakit", "yakit": "benzin"})["tamam"])
        self.assertEqual(json.loads(self.al("/api/durum"))["karisim"]["yakit"], "benzin")
        self.assertTrue(gonder({"islem": "yakit", "yakit": "lpg"})["tamam"])
        self.assertTrue(gonder({"islem": "sifirla"})["tamam"])
        self.assertFalse(gonder({"islem": "senaryo", "ad": "yok"})["tamam"])
        self.assertFalse(gonder({"islem": "bilinmeyen"})["tamam"])

    def test_mod_degistir(self):
        req = urllib.request.Request(self.url + "/api/mod", data=json.dumps({"kanal": 2, "mod": "dinleme"}).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        urllib.request.urlopen(req, timeout=5).read()
        self.assertTrue(bekle(lambda: self.sunucu.UYG.adaptor.kanallar[2].mod == "dinleme", 5))
        d = json.loads(self.al("/api/durum"))
        self.assertEqual(next(k for k in d["kanallar"] if k["no"] == 2)["mod"], "dinleme")

    def test_bagli_olmayan_hat_bos(self):
        # Bağlı olmayan hatta beyin gösterilmez (eskiden geliştiricinin aracının son taraması gösteriliyordu)
        uyg = self.sunucu.Uygulama()
        d = uyg.anlik()
        self.assertFalse(d["hatlar"]["govde"]["canli"])
        self.assertEqual(d["hatlar"]["govde"]["moduller"], [])
        self.assertEqual(d["hatlar"]["hizli"]["moduller"], [])
        self.assertNotIn("son_tarama_tarihi", d)


if __name__ == "__main__":
    unittest.main(verbosity=2)
