"""
Derin tarama ve LPG deneyleri (araca sadece okuma soruları gider, izin listesi teshis.IZINLI):

0) Derin tarama (her kanal için): bütün adresler, yayın soruları, farklı test cihazı adresleri, 11 bit kimlikler ve
   bulunan her beyinde veri kimlikleri (21 xx, 22 xxxx). Sonuçlar raporlar/derin_tarama.json'a yazılır, kaldığı yerden
   devam eder; yeni bulunan her şey "bulgular" listesine düşer.

1) İşaretli kayıt: iki hattın bütün mesajları kaydedilir. Kullanıcı arabada LPG düğmesine her bastığında arayüzde
   "bastım" işareti koyar. Bitince her (kaynak, kimlik, bayt) için değişimlerin işaretlerle ne kadar çakıştığı
   hesaplanır: LPG durumunu taşıyan bir CAN mesajı ya da motor beyni değeri varsa en üstte çıkar.
2) Motor beyni: önce hangi veri kimliklerinin (21 xx, 22 xxxx) cevap verdiği keşfedilir (motor_kesif.json'a yazılır,
   kaldığı yerden devam eder). Sonra "benzin" ve "LPG denemesi" anlık görüntüleri alınıp karşılaştırılır. İşaretli kayıt
   sırasında da keşfedilen kimlikler sürekli okunur ve analize katılır.
"""

import bisect
import collections
import json
import math
import os
import threading
import time
from datetime import datetime

import teshis
from adaptor import TESTER

PENCERE = (-5.0, 5.0)             # işaretten önce / sonra (sn): kullanıcı önce düğmeye basıp sonra arayüze tıklar
EN_COK_CERCEVE = 1_500_000        # bellekte tutulacak en fazla çerçeve (~25 dk iki hat)
SORU_ARASI = {"hizli": 0.010, "govde": 0.020}   # iki soru arası en az (sn)
ADRES_BEKLE = 0.1                 # cevap vermeyen adreste bekleme (sn); testler kısaltır
TESTER_BEKLE = 0.08
VERI_BEKLE = 0.06                 # veri taramasında cevap bekleme: desteklenmeyen adrese motor beyni hiç cevap vermiyor
GORUNTU_TEKRAR = 3                # anlık görüntüde her kimlik kaç kez okunur (kendi kendine değişen baytları ayırmak için)


def hizli_kesif_listesi():
    """Sık kullanılan aralıklar (~4600 istek): KWP yerel kimlikleri (21 xx) ve 22 xxxx'in olası bölgeleri."""
    istekler = [f"21{i:02X}" for i in range(256)]
    for bas, son in ((0x0000, 0x03FF), (0x1000, 0x13FF), (0x1800, 0x1BFF), (0x2000, 0x20FF), (0x3000, 0x30FF),
                     (0xD000, 0xD0FF), (0xE000, 0xE0FF), (0xF100, 0xF1FF), (0xF400, 0xF4FF)):
        istekler += [f"22{d:04X}" for d in range(bas, son + 1)]
    return istekler


def tam_kesif_listesi():
    return [f"22{d:04X}" for d in range(0x10000)]


# ---------------------------------------------------------------------------------------------- analiz (saf işlev)
def analiz(ornekler, isaretler, pencere=PENCERE):
    """ornekler: [(t, kaynak, kimlik, degerler_tuple)], isaretler: [t, ...]
    Dönüş: {"adaylar": [...], "yeni_kimlikler": [...], "isaret_sayisi": n}"""
    M = len(isaretler)
    if not ornekler or not M:
        return {"adaylar": [], "yeni_kimlikler": [], "isaret_sayisi": M}
    lo, hi = pencere
    bas_t, son_t = ornekler[0][0], ornekler[-1][0]
    sure = max(son_t - bas_t, 1.0)
    sinir = 6 * M + 2                                 # bundan sık değişen bayt işaretle ilgili olamaz
    son_deger, ilk_gorulme = {}, {}
    degisimler = collections.defaultdict(list)        # (kaynak, kimlik, bayt) -> [(t, eski, yeni)] (sınıra kadar)
    say = collections.Counter()
    seriler = collections.defaultdict(lambda: ([], []))   # (kaynak, kimlik) -> ([t...], [degerler...])
    for t, kaynak, kimlik, d in ornekler:
        a = (kaynak, kimlik)
        ilk_gorulme.setdefault(a, t)
        onceki = son_deger.get(a)
        if onceki != d:   # aynı değer tekrarı seriye eklenmez (bellek)
            ts, ds = seriler[a]
            ts.append(t)
            ds.append(d)
        if onceki is not None and onceki != d:
            for i in range(min(len(onceki), len(d))):
                if onceki[i] != d[i]:
                    b = (kaynak, kimlik, i)
                    say[b] += 1
                    if say[b] <= sinir:
                        degisimler[b].append((t, onceki[i], d[i]))
        son_deger[a] = d
    adet = collections.Counter((k, i) for _, k, i, _ in ornekler)

    def pencerede(t):
        return any(m + lo <= t <= m + hi for m in isaretler)

    def deger_an(seri, t):
        """t anındaki (t'den önceki son) değer"""
        ts, ds = seri
        j = bisect.bisect_right(ts, t) - 1
        return ds[j] if j >= 0 else None

    adaylar = []
    for (kaynak, kimlik, i), d in degisimler.items():
        n = say[(kaynak, kimlik, i)]
        if n > sinir:                     # sayaç, sağlama, sürekli değişen ölçüm: işaretle ilgisi olamaz
            continue
        isabet = sum(1 for m in isaretler if any(m + lo <= t <= m + hi for t, _, _ in d))
        icerde = sum(1 for t, _, _ in d if pencerede(t))
        if isabet < max(1, math.ceil(0.6 * M)):
            continue
        tesaduf = min(1.0, n / sure * (hi - lo))     # rastgele değişen bir baytın bir pencereye düşme olasılığı
        guven = (isabet / M) * (icerde / n) * (1 - tesaduf)
        seri = seriler[(kaynak, kimlik)]
        ornek = []
        for m in isaretler:
            once, sonra = deger_an(seri, m + lo), deger_an(seri, m + hi)
            ornek.append({"once": _bicim(once[i]) if once and i < len(once) else "–",
                          "sonra": _bicim(sonra[i]) if sonra and i < len(sonra) else "–",
                          "fark_bit": _bitler(once[i], sonra[i]) if once and sonra and i < min(len(once), len(sonra))
                          else ""})
        adaylar.append({"kaynak": kaynak, "kimlik": kimlik, "bayt": i, "degisim": n, "isabet": isabet,
                        "disarida": n - icerde, "guven": round(guven, 3), "ornek": ornek})
    adaylar.sort(key=lambda x: (-x["guven"], -x["isabet"], x["degisim"]))

    yeni = []
    for (kaynak, kimlik), t in ilk_gorulme.items():
        if t - bas_t > 2.0 and pencerede(t):
            yeni.append({"kaynak": kaynak, "kimlik": kimlik, "ilk": round(t - bas_t, 1),
                         "adet": adet[(kaynak, kimlik)]})
    return {"adaylar": adaylar[:60], "yeni_kimlikler": yeni, "isaret_sayisi": M}


def _bicim(v):
    return f"{v:02X}" if isinstance(v, int) else str(v)


def _bitler(a, b):
    if not (isinstance(a, int) and isinstance(b, int)) or a == b:
        return ""
    x = a ^ b
    return ", ".join(f"bit{j}" for j in range(8) if x >> j & 1)


def karsilastir(a, b):
    """İki anlık görüntü: {kimlik: [okuma1_hex, okuma2_hex, ...]}. Her bayt için A'daki ve B'deki değer kümeleri
    ayrıksa 'kararlı fark' (gürültü değil), kesişiyorsa 'oynak'."""
    sonuc = []
    for kimlik in sorted(set(a) & set(b)):
        ra = [bytes.fromhex(x) for x in a[kimlik] if x]
        rb = [bytes.fromhex(x) for x in b[kimlik] if x]
        if not ra or not rb:
            continue
        uz = min(min(len(x) for x in ra), min(len(x) for x in rb))
        baytlar = []
        for i in range(uz):
            ka, kb = {x[i] for x in ra}, {x[i] for x in rb}
            if ka == kb and len(ka) == 1:
                continue
            kararli = not (ka & kb) and len(ka) == 1 and len(kb) == 1
            baytlar.append({"bayt": i, "a": " / ".join(f"{v:02X}" for v in sorted(ka)),
                            "b": " / ".join(f"{v:02X}" for v in sorted(kb)),
                            "tur": "kararli" if kararli else ("ayrik" if not (ka & kb) else "oynak"),
                            "fark_bit": _bitler(next(iter(ka)), next(iter(kb))) if kararli else ""})
        if baytlar:
            sonuc.append({"kimlik": kimlik, "a": ra[-1].hex(" ").upper(), "b": rb[-1].hex(" ").upper(),
                          "baytlar": baytlar, "kararli": sum(x["tur"] == "kararli" for x in baytlar)})
    sonuc.sort(key=lambda x: (-x["kararli"], x["kimlik"]))
    return sonuc


def geri_donenler(a, b, c):
    """Benzin (a) -> LPG denemesi (b) -> Benzin 2 (c): LPG'de benzinden ayrılıp benzine dönünce ilk değerine yaklaşan
    baytlar (LPG ile ilgili olma ihtimali en yüksek). Sürekli aynı yöne kayanlar (ısınma, sayaç) elenir."""
    sonuc = []
    for kimlik in sorted(set(a) & set(b) & set(c)):
        ra, rb, rc = ([bytes.fromhex(x) for x in v[kimlik] if x] for v in (a, b, c))
        if not (ra and rb and rc):
            continue
        uz = min(len(x) for x in ra + rb + rc)
        for i in range(3, uz):     # ilk 3 bayt cevap başlığı (62 xx xx)
            ka, kb, kc = ({x[i] for x in r} for r in (ra, rb, rc))
            ort = lambda k: sum(k) / len(k)  # noqa: E731
            if not (ka & kb) and not (kb & kc) and abs(ort(kc) - ort(ka)) < abs(ort(kb) - ort(ka)) / 2:
                fmt = lambda k: " / ".join(f"{v:02X}" for v in sorted(k))  # noqa: E731
                sonuc.append({"kimlik": kimlik, "bayt": i, "a": fmt(ka), "b": fmt(kb), "c": fmt(kc),
                              "kararli": len(ka) == len(kb) == len(kc) == 1})
    sonuc.sort(key=lambda x: (not x["kararli"], x["kimlik"]))
    return sonuc


# ---------------------------------------------------------------------------------------------- deney yöneticisi
ADIMLAR = [
    ("dinle", "Hattı 30 sn dinle: tanımadığımız gönderici / yeni kimlik var mı (gaz beyni CAN'de yayın yapıyor olabilir)"),
    ("adres", "Bütün adresler (0x00–0xFF) dört farklı soruyla"),
    ("yayin", "Yayın soruları: OBD 01/09 ve UDS, cevap veren herkes"),
    ("tester", "Farklı test cihazı adresleriyle cevap vermeyen adresler"),
    ("can11", "11 bit kimlikler (0x000–0x7FF), hatta kullanılmayanlar"),
    ("kodlar", "Bulunan her beynin tanıdığı bütün arıza kodları (19 0A) ve kayıtlı kodlar (19 02 FF)"),
    ("veri", "Bulunan her beyinde veri kimlikleri (21 xx + 22 xxxx)"),
]
DINLE_SN = 30
YAYIN_SORULARI = ["0100", "0120", "0900", "0902", "0904", "090A", "03", "07", "3E00", "1A90", "22F190", "22F187",
                  "1081", "1001"]
TESTER_ADAYLARI = [0xF0, 0xF2, 0xF3, 0xF4, 0xF5, 0xF8, 0xFA, 0xFE, 0xE0, 0xE1, 0xC0, 0x00]


class Deney:
    def __init__(self, uyg, klasor):
        self.uyg = uyg
        self.klasor = klasor
        self.kesif_yolu = os.path.join(klasor, "derin_tarama.json")
        self.kilit = threading.Lock()
        self.dosya_kilit = threading.Lock()
        self.kesif = self._kesif_yukle()
        self.isler = {}                  # kanal no -> {"durum", "adim", "ilerleme", "toplam", "mesaj", "kalan_sn"}
        self.dur = {}                    # kanal no -> threading.Event
        self.bulgular = collections.deque(maxlen=400)   # yeni bulunan her şey (arayüzde akar)
        self.goruntuler = self._goruntu_yukle()   # etiket -> {"zaman", "veri": {"hat:adres:istek": [hex, ...]}}
        self.goruntu_is = {"durum": "bekliyor", "etiket": None, "ilerleme": 0}
        self.kayit = {"durum": "bekliyor", "baslangic": None, "isaretler": [], "yol": None, "cerceve": 0,
                      "motor_okuma": 0, "uyari": ""}
        self.ornekler = []
        self.analiz_sonucu = None
        self.kayit_dur = threading.Event()
        self._son_soru = {}

    def _goruntu_yukle(self):
        """En son raporlar/goruntu_*.json (goruntu_al.py ya da arayüz yazar)."""
        try:
            dosyalar = sorted(f for f in os.listdir(self.klasor) if f.startswith("goruntu_") and f.endswith(".json"))
            if dosyalar:
                with open(os.path.join(self.klasor, dosyalar[-1]), encoding="utf-8") as f:
                    g = json.load(f)
                self.goruntu_dosyasi = dosyalar[-1]
                return g
        except (OSError, ValueError):
            pass
        return {}

    # ------------------------------------------------------------------ kalıcı sonuçlar
    @staticmethod
    def _bos():
        return {"tarih": None, "hatlar": {}}

    def _hat(self, hat):
        """{"adresler": {"10": {"soru": "3E00", "tester": "F1"}}, "moduller": {"10": {"bulunan": {}, "kilitli": [],
        "kosul": [], "konum": {}}}, "yayin": {...}, "can11": {...}}"""
        with self.kilit:
            h = self.kesif["hatlar"].setdefault(hat, {"adresler": {}, "moduller": {}, "yayin": {}, "can11": {},
                                                      "tester": {}})
            h.setdefault("dinle", {})
            h.setdefault("kodlar", {})
            return h

    def _kesif_yukle(self):
        try:
            with open(self.kesif_yolu, encoding="utf-8") as f:
                v = json.load(f)
                return v if "hatlar" in v else self._bos()
        except (OSError, ValueError):
            return self._bos()

    def _kesif_kaydet(self):
        os.makedirs(self.klasor, exist_ok=True)
        with self.kilit:
            self.kesif["tarih"] = datetime.now().strftime("%d.%m.%Y %H:%M")
            veri = json.dumps(self.kesif, ensure_ascii=False, indent=1)
        # İki kanalın taraması aynı dosyaya yazar: sırayla yaz; Windows dosyayı kısa süre tutarsa tekrar dene,
        # olmazsa taramayı durdurma (bir sonraki kayıtta yazılır)
        with self.dosya_kilit:
            for deneme in range(5):
                try:
                    with open(self.kesif_yolu + ".tmp", "w", encoding="utf-8") as f:
                        f.write(veri)
                    os.replace(self.kesif_yolu + ".tmp", self.kesif_yolu)
                    return
                except OSError:
                    time.sleep(0.1 * (deneme + 1))

    def sifirla(self):
        if any(i["durum"] == "calisiyor" for i in self.isler.values()):
            return "Önce taramayı durdur"
        with self.kilit:
            self.kesif = self._bos()
        self._kesif_kaydet()
        self.bulgular.clear()
        return None

    def _bulgu(self, kanal, metin, onemli=False):
        self.bulgular.append({"zaman": datetime.now().strftime("%H:%M:%S"), "kanal": kanal.no,
                              "hat": kanal.hat, "metin": metin, "onemli": onemli})
        if onemli:
            self.uyg.olay(f"Kanal {kanal.no}: {metin}", "uyari")

    # ------------------------------------------------------------------ istek yardımcıları
    def _sor(self, k, adres, istek, bekle=0.15, tester=TESTER):
        assert teshis.guvenli_mi(istek), istek
        # Hat yükü: iki soru arasında en az 10 ms (hızlı hat) / 20 ms (gövde hattı, 50 kbit/s)
        ara = SORU_ARASI.get(k.hat, 0.02) - (time.time() - self._son_soru.get(k.no, 0))
        if ara > 0:
            time.sleep(ara)
        self._son_soru[k.no] = time.time()
        r = k.istek(0x18DA0000 | adres << 8 | tester, 0x18DA0000 | tester << 8 | adres, istek, bekle)
        return (r.get(adres) or [None])[0]

    # ------------------------------------------------------------------ derin tarama
    def tarama_baslat(self, no, adimlar):
        a = self.uyg.adaptor
        k = a and a.kanallar.get(no)
        if not k or not k.hat:
            return f"Kanal {no}: hat yok"
        if k.mod != "teshis":
            return f"Kanal {no}: önce Teşhis moduna geç"
        if self.isler.get(no, {}).get("durum") == "calisiyor":
            return f"Kanal {no}: tarama zaten çalışıyor"
        adimlar = [x for x, _ in ADIMLAR if x in adimlar] or [x for x, _ in ADIMLAR]
        self.dur[no] = threading.Event()
        self.isler[no] = {"durum": "calisiyor", "adim": None, "ilerleme": 0, "toplam": 0, "mesaj": "", "kalan_sn": None,
                          "adimlar": adimlar}
        threading.Thread(target=self._tara, args=(no, k, adimlar), daemon=True).start()
        return None

    def tarama_durdur(self, no=None):
        for n, e in self.dur.items():
            if no is None or n == no:
                e.set()

    def _ilerle(self, no, i, toplam, t0, bas=0):
        j = self.isler[no]
        j["ilerleme"], j["toplam"] = i, toplam
        yapilan = i - bas
        j["kalan_sn"] = round((time.time() - t0) / yapilan * (toplam - i)) if yapilan > 15 else None

    def _devam_mi(self, no, k):
        if self.dur[no].is_set():
            self.isler[no]["mesaj"] = "durduruldu"
            return False
        if k.mod != "teshis":
            self.isler[no]["mesaj"] = "kanal teşhis modundan çıktı (koruma?), tarama durdu"
            self.uyg.olay(f"Kanal {no}: derin tarama durdu, kanal teşhis modunda değil", "uyari")
            return False
        return True

    def _tara(self, no, k, adimlar):
        w = self.uyg.isciler.get(no)
        obd_onceki = w.obd_aktif if w else False
        if w:
            w.obd_aktif = False          # tarama boyunca canlı OBD okuması bekler
        hat = k.hat
        self.uyg.olay(f"Kanal {no} ({hat}): derin tarama başladı: {', '.join(adimlar)} (sadece okuma)")
        try:
            for adim in adimlar:
                self.isler[no].update(adim=adim, ilerleme=0, toplam=0, kalan_sn=None)
                # Soru-cevap adımlarında STM32 bilgisayara sadece teşhis cevaplarını (18DAF1xx) göndersin:
                # hızlı hattın bütün trafiği seri hattı doldurup her cevabı ~190 ms geciktiriyordu.
                # Dinleme ve 11 bit adımları bütün trafiği görmeli. Eski yazılım M/m'yi yok sayar.
                suz = adim in ("adres", "tester", "kodlar", "veri")
                k.komut("M18DAF100" if suz else "M00000000")
                k.komut("mFFFFFF00" if suz else "m00000000")
                devam = getattr(self, "_adim_" + adim)(no, k, hat)
                self._kesif_kaydet()
                if not devam:
                    break
            else:
                self.isler[no]["mesaj"] = "bitti"
        except Exception as e:   # tarama çökse de arayüz ayakta kalsın
            self.isler[no]["mesaj"] = f"hata: {e}"
            self.uyg.olay(f"Kanal {no}: derin tarama hatası: {e}", "hata")
        finally:
            self._kesif_kaydet()
            try:
                k.komut("m00000000")   # süzgeci kapat: izleyici / kayıt yine bütün trafiği görsün
            except Exception:
                pass
            if w:
                w.obd_aktif = obd_onceki
            self.isler[no]["durum"] = "bitti" if self.isler[no]["mesaj"] == "bitti" else "durdu"
            self.isler[no]["kalan_sn"] = None
            h = self._hat(hat)
            veri = sum(len(m["bulunan"]) for m in h["moduller"].values())
            self.uyg.olay(f"Kanal {no}: derin tarama {self.isler[no]['mesaj']}: {len(h['adresler'])} beyin, "
                          f"{veri} veri kimliği, {len(h['yayin'])} yayın cevabı, {len(h['can11'])} 11 bit cevap")

    # 0) dinleme: hatta yayın yapan herkes
    def _adim_dinle(self, no, k, hat):
        import bilgi
        h = self._hat(hat)
        a = self.uyg.adaptor
        gorulen = {}

        def yakala(kanal_no, _hat, kimlik, veri, t, onceki=a.yakala):
            if onceki:
                onceki(kanal_no, _hat, kimlik, veri, t)
            if kanal_no == no:
                g = gorulen.setdefault(kimlik, {"adet": 0, "veri": set()})
                g["adet"] += 1
                if len(g["veri"]) < 20:
                    g["veri"].add(bytes(veri).hex(" ").upper())

        a.yakala = yakala
        t0 = time.time()
        try:
            while time.time() - t0 < DINLE_SN:
                if not self._devam_mi(no, k):
                    return False
                time.sleep(0.5)
                self._ilerle(no, round(time.time() - t0), DINLE_SN, t0)
        finally:
            a.yakala = yakala.__defaults__[0]
        bilinen_gonderen = bilgi.GONDEREN.get(hat, {})
        for kimlik, g in sorted(gorulen.items()):
            if (kimlik & 0xFFFF0000) in (0x18DA0000, 0x18DB0000):
                continue                                   # teşhis trafiği (bizim sorular / cevaplar)
            anahtar = f"{kimlik:08X}" if kimlik > 0x7FF else f"{kimlik:03X}"
            yeni_kimlik = kimlik not in bilgi.HAT_IMZASI.get(hat, set())
            gonderen = kimlik & 0xFF
            yeni_gonderen = kimlik > 0x7FF and gonderen not in bilinen_gonderen
            with self.kilit:
                eski = anahtar in h["dinle"]
                h["dinle"][anahtar] = {"adet": g["adet"], "hz": round(g["adet"] / DINLE_SN, 1),
                                       "veri": sorted(g["veri"])[:5], "gonderen": f"{gonderen:02X}",
                                       "yeni_kimlik": yeni_kimlik, "yeni_gonderen": yeni_gonderen}
            if (yeni_kimlik or yeni_gonderen) and not eski:
                self._bulgu(k, f"dinleme: {anahtar} (gönderen {gonderen:02X}"
                            f"{', TANIMADIĞIMIZ GÖNDERİCİ' if yeni_gonderen else ''}) {g['adet']} kez, "
                            f"ör. {sorted(g['veri'])[0]}", yeni_gonderen)
        self._bulgu(k, f"dinleme bitti: {len(gorulen)} kimlik")
        return True

    # 1) bütün adresler
    def _adim_adres(self, no, k, hat):
        h = self._hat(hat)
        sorular = ["3E00", "3E", "1081", "1A90", "22F190"]
        adresler = [a for a in range(256) if a != TESTER]
        t0 = time.time()
        for i, adres in enumerate(adresler):
            if not self._devam_mi(no, k):
                return False
            for soru in sorular:
                m = self._sor(k, adres, soru, ADRES_BEKLE)
                if m is not None:
                    yeni = f"{adres:02X}" not in h["adresler"]
                    with self.kilit:
                        h["adresler"].setdefault(f"{adres:02X}", {"soru": soru, "cevap": m.hex(" ").upper(),
                                                                   "tester": f"{TESTER:02X}"})
                    if yeni:
                        bilinen = (hat, adres) in bilgi_moduller()
                        self._bulgu(k, f"beyin 0x{adres:02X} cevap verdi ({soru} → {m.hex(' ').upper()})"
                                    + ("" if bilinen else "  ← YENİ"), not bilinen)
                    break
            self._ilerle(no, i + 1, len(adresler), t0)
        return True

    # 2) yayın soruları
    def _adim_yayin(self, no, k, hat):
        h = self._hat(hat)
        t0 = time.time()
        for i, soru in enumerate(YAYIN_SORULARI):
            if not self._devam_mi(no, k):
                return False
            for dolgu in (True, False):
                r = k.istek(0x18DB33F1, None, soru, 1.0, tek_cevap=False, dolgu=dolgu)
                for adres, cevaplar in r.items():
                    for m in cevaplar:
                        anahtar = f"{soru}:{adres:02X}"
                        if anahtar not in h["yayin"]:
                            with self.kilit:
                                h["yayin"][anahtar] = m.hex(" ").upper()
                            yeni = f"{adres:02X}" not in h["adresler"]
                            self._bulgu(k, f"yayın {soru}{' (dolgulu)' if dolgu else ''}: 0x{adres:02X} → "
                                        f"{m.hex(' ').upper()}" + ("  ← YENİ ADRES" if yeni else ""), yeni)
            self._ilerle(no, i + 1, len(YAYIN_SORULARI), t0)
        return True

    # 3) farklı test cihazı adresleri
    def _adim_tester(self, no, k, hat):
        h = self._hat(hat)
        adresler = [a for a in range(256) if f"{a:02X}" not in h["adresler"] and a not in TESTER_ADAYLARI
                    and a != TESTER]
        toplam = len(adresler) * len(TESTER_ADAYLARI)
        t0, i = time.time(), 0
        for tester in TESTER_ADAYLARI:
            for adres in adresler:
                if not self._devam_mi(no, k):
                    return False
                m = self._sor(k, adres, "3E00", TESTER_BEKLE, tester=tester)
                if m is not None:
                    with self.kilit:
                        h["tester"][f"{adres:02X}"] = {"tester": f"{tester:02X}", "cevap": m.hex(" ").upper()}
                    self._bulgu(k, f"0x{adres:02X} sadece test cihazı 0x{tester:02X} ile cevap verdi: "
                                f"{m.hex(' ').upper()}  ← YENİ", True)
                i += 1
                self._ilerle(no, i, toplam, t0)
        return True

    # 4) 11 bit kimlikler
    def _adim_can11(self, no, k, hat):
        h = self._hat(hat)
        a = self.uyg.adaptor
        hatta_olan = {kim for (kim, ext) in k.izleyici.kimlik_kumesi() if not ext}
        gelen = []

        def yakala(kanal_no, _hat, kimlik, veri, t, onceki=a.yakala):
            if onceki:
                onceki(kanal_no, _hat, kimlik, veri, t)
            if kanal_no == no and kimlik <= 0x7FF and kimlik not in hatta_olan:
                gelen.append((kimlik, veri))

        a.yakala = yakala
        kimlikler = [x for x in range(0x800) if x not in hatta_olan]
        t0 = time.time()
        try:
            for i, kimlik in enumerate(kimlikler):
                if not self._devam_mi(no, k):
                    return False
                for veri in (bytes.fromhex("023E00"), bytes.fromhex("021081")):
                    gelen.clear()
                    k.gonder(kimlik, veri, ext=False)
                    time.sleep(0.03)
                    for rk, rv in list(gelen):
                        anahtar = f"{kimlik:03X}>{rk:03X}"
                        if anahtar not in h["can11"]:
                            with self.kilit:
                                h["can11"][anahtar] = rv.hex(" ").upper()
                            self._bulgu(k, f"11 bit: {kimlik:03X}'e {veri.hex(' ').upper()} → {rk:03X} cevap "
                                        f"{rv.hex(' ').upper()}  ← YENİ", True)
                self._ilerle(no, i + 1, len(kimlikler), t0)
        finally:
            a.yakala = yakala.__defaults__[0]
        return True

    # 5a) beyinlerin tanıdığı bütün arıza kodları
    def _adim_kodlar(self, no, k, hat):
        import bilgi
        h = self._hat(hat)
        adresler = sorted(h["adresler"])
        t0 = time.time()
        for i, ad in enumerate(adresler):
            if not self._devam_mi(no, k):
                return False
            adres = int(ad, 16)
            sonuc = {}
            for istek, ad_ in (("190A", "desteklenen"), ("1902FF", "kayitli")):
                m = self._sor(k, adres, istek, 1.5)
                if m is None:
                    sonuc[ad_] = None
                elif m[0] == 0x59 and len(m) >= 3:
                    sonuc[ad_] = [f"{bilgi.dtc_kod(m[j], m[j + 1])}-{m[j + 2]:02X}/{m[j + 3]:02X}"
                                  for j in range(3, len(m) - 3, 4)]
                else:
                    sonuc[ad_] = m.hex(" ").upper()
            with self.kilit:
                h["kodlar"][ad] = sonuc
            d, kk = sonuc.get("desteklenen"), sonuc.get("kayitli")
            self._bulgu(k, f"0x{ad}: tanıdığı kodlar {len(d) if isinstance(d, list) else d}, "
                        f"kayıtlı {len(kk) if isinstance(kk, list) else kk}")
            self._ilerle(no, i + 1, len(adresler), t0)
        return True

    # 5) bulunan her beyinde veri kimlikleri
    def _adim_veri(self, no, k, hat):
        h = self._hat(hat)
        adresler = sorted(h["adresler"], key=lambda x: (x != "10", x))     # önce motor beyni
        liste = hizli_kesif_listesi()
        toplam = len(adresler) * len(liste)
        t0 = time.time()
        bas_toplam = None
        for ai, ad in enumerate(adresler):
            adres = int(ad, 16)
            with self.kilit:
                m_ = h["moduller"].setdefault(ad, {"bulunan": {}, "kilitli": [], "kosul": [], "konum": 0})
            bas = m_["konum"] if m_["konum"] < len(liste) else len(liste)
            if bas_toplam is None:
                bas_toplam = ai * len(liste) + bas
            servis_yok, sessiz, sessiz_bas, tazeleme = set(), 0, bas, 0
            oturum_ret = collections.Counter()    # servis -> "bu oturumda desteklenmiyor" (7F xx 7F) sayısı
            i = bas
            while i < len(liste):
                if not self._devam_mi(no, k):
                    return False
                istek = liste[i]
                if istek[:2] not in servis_yok:
                    m = self._sor(k, adres, istek, VERI_BEKLE)
                    if m is None:
                        if sessiz == 0:
                            sessiz_bas = i
                        sessiz += 1
                        if sessiz >= 20:
                            # 22.10.2026 araçta: taramanın ortasında kanalın gönderimi tıkandı, bütün beyinler
                            # "sustu"; kanal yeniden açılınca düzeldi. Önce kanalı tazele, beyin cevap veriyorsa
                            # sessiz geçen adresleri baştan sor.
                            if tazeleme < 3 and self._kanal_tazele(k, adres):
                                tazeleme += 1
                                self._bulgu(k, f"0x{ad}: 20 soru cevapsız kaldı, kanal tazelendi, "
                                            f"{liste[sessiz_bas]}'den yeniden soruluyor")
                                i, sessiz = sessiz_bas, 0
                                continue
                            self._bulgu(k, f"0x{ad}: kanal tazelendiği halde cevap yok, bu beyin atlandı "
                                        f"(kaldığı yer {liste[sessiz_bas]})")
                            m_["konum"] = sessiz_bas    # sonraki çalıştırmada buradan devam etsin
                            break
                    else:
                        sessiz = tazeleme = 0     # tazeleme sınırı sadece art arda başarısızları sayar
                        sid = int(istek[:2], 16)
                        if m[0] == sid + 0x40:
                            with self.kilit:
                                yeni = istek not in m_["bulunan"]
                                m_["bulunan"][istek] = m.hex(" ").upper()
                            if yeni and not istek.startswith("22F1"):
                                self._bulgu(k, f"0x{ad} {istek[:2]} {istek[2:]} → {m.hex(' ').upper()}")
                        elif m[0] == 0x7F and len(m) >= 3:
                            if m[2] == 0x11:
                                servis_yok.add(istek[:2])
                            elif m[2] in (0x7F, 0x7E):
                                # servis bu oturumda kapalı: ileride genişletilmiş oturumla denemek için not al
                                oturum_ret[istek[:2]] += 1
                                if oturum_ret[istek[:2]] >= 20:
                                    servis_yok.add(istek[:2])
                                    if istek[:2] not in m_.setdefault("oturum", []):
                                        m_["oturum"].append(istek[:2])
                                        self._bulgu(k, f"0x{ad}: {istek[:2]} servisi bu oturumda kapalı "
                                                    "(genişletilmiş oturum isteyebilir)", True)
                            elif m[2] in (0x33, 0x22):
                                hedef = m_["kilitli"] if m[2] == 0x33 else m_["kosul"]
                                if istek not in hedef:
                                    hedef.append(istek)
                m_["konum"] = i + 1
                self._ilerle(no, ai * len(liste) + i + 1, toplam, t0, bas_toplam)
                if i % 300 == 0:
                    self._kesif_kaydet()
                i += 1
        return True

    def _kanal_tazele(self, k, adres):
        """Kanalı kapatıp teşhis moduna yeniden açar (süzgeçle) ve beynin 3E00'a cevap verip vermediğine bakar."""
        if not k.mod_degistir("teshis"):
            return False
        k.komut("M18DAF100")
        k.komut("mFFFFFF00")
        time.sleep(0.2)
        for _ in range(3):
            if self._sor(k, adres, "3E00", 0.3) is not None:
                return True
        return False

    # ------------------------------------------------------------------ anlık görüntü ve karşılaştırma
    def _okunacaklar(self):
        """[(kanal, adres, istek)]: bütün hatlarda bulunan veri kimlikleri (kimlik alanları hariç)."""
        a = self.uyg.adaptor
        sonuc = []
        for no, k in (a.kanallar.items() if a else []):
            if not k.hat or k.mod != "teshis":
                continue
            h = self.kesif["hatlar"].get(k.hat, {})
            for ad, m in h.get("moduller", {}).items():
                for istek in sorted(m["bulunan"]):
                    if not istek.startswith("22F1"):
                        sonuc.append((k, int(ad, 16), istek))
        return sonuc

    def goruntu_al(self, etiket):
        if self.goruntu_is["durum"] == "calisiyor":
            return "Görüntü alınıyor, bekle"
        if any(i["durum"] == "calisiyor" for i in self.isler.values()):
            return "Derin tarama sürerken görüntü alınamaz"
        if not self._okunacaklar():
            return "Önce derin taramayı (veri kimlikleri adımı) yap; teşhis modunda kanal olmalı"
        threading.Thread(target=self._goruntu, args=(etiket,), daemon=True).start()
        return None

    def _goruntu(self, etiket):
        liste = self._okunacaklar()
        self.goruntu_is = {"durum": "calisiyor", "etiket": etiket, "ilerleme": 0}
        isciler = list(self.uyg.isciler.values())
        onceki = [w.obd_aktif for w in isciler]
        for w in isciler:
            w.obd_aktif = False
        veri = collections.defaultdict(list)
        cevapsiz = collections.Counter()      # kanal -> art arda cevapsız (gönderim tıkanması, bkz. _adim_veri)
        try:
            for tur in range(GORUNTU_TEKRAR):
                for j, (k, adres, istek) in enumerate(liste):
                    m = self._sor(k, adres, istek, 0.3) if k.mod == "teshis" else None
                    if m is None:
                        cevapsiz[k.no] += 1
                        if cevapsiz[k.no] >= 5 and self._kanal_tazele(k, adres):
                            m = self._sor(k, adres, istek, 0.3)
                            cevapsiz[k.no] = 0
                    else:
                        cevapsiz[k.no] = 0
                    veri[f"{k.hat}:{adres:02X}:{istek}"].append(m.hex() if m and m[0] != 0x7F else "")
                    self.goruntu_is["ilerleme"] = round(100 * (tur * len(liste) + j + 1) / (GORUNTU_TEKRAR * len(liste)))
            self.goruntuler[etiket] = {"zaman": datetime.now().strftime("%H:%M:%S"), "veri": dict(veri)}
            os.makedirs(self.klasor, exist_ok=True)
            self.goruntu_dosyasi = f"goruntu_{datetime.now():%Y%m%d}.json"
            with open(os.path.join(self.klasor, self.goruntu_dosyasi), "w", encoding="utf-8") as f:
                json.dump(self.goruntuler, f, ensure_ascii=False, indent=1)
            self.uyg.olay(f"Anlık görüntü alındı: {etiket} ({len(liste)} kimlik × {GORUNTU_TEKRAR})")
        finally:
            for w, o in zip(isciler, onceki):
                w.obd_aktif = o
            self.goruntu_is["durum"] = "bitti"

    # ------------------------------------------------------------------ işaretli kayıt
    def kayit_baslat(self):
        a = self.uyg.adaptor
        if not a:
            return "Adaptör bağlı değil"
        if self.kayit["durum"] == "kaydediliyor":
            return None
        if not any(k.hat for k in a.kanallar.values()):
            return "Hiçbir kanalda hat yok"
        self.ornekler = []
        self.analiz_sonucu = None
        self.kayit = {"durum": "kaydediliyor", "baslangic": time.time(), "isaretler": [], "yol": None, "cerceve": 0,
                      "motor_okuma": 0, "uyari": ""}
        self._csv_biz_actik = not self.uyg.kayit_yolu
        if self._csv_biz_actik:
            self.uyg.kayit(True)
        self.kayit["yol"] = self.uyg.kayit_yolu
        a.yakala = self._cerceve
        self.kayit_dur.clear()
        threading.Thread(target=self._veri_izle, daemon=True).start()
        self.uyg.olay("İşaretli kayıt başladı")
        return None

    def _cerceve(self, kanal, hat, kimlik, veri, t):
        if self.kayit["durum"] != "kaydediliyor":
            return
        if len(self.ornekler) >= EN_COK_CERCEVE:
            self.kayit["uyari"] = "bellek sınırı doldu, yeni çerçeveler analize katılmıyor (CSV'ye yazılmaya devam ediyor)"
            return
        self.ornekler.append((t, f"K{kanal} {hat or ''}".strip(), f"{kimlik:08X}", tuple(veri)))
        self.kayit["cerceve"] += 1

    def _veri_izle(self):
        """Kayıt boyunca derin taramada bulunan veri kimliklerini sırayla okur."""
        while not self.kayit_dur.is_set():
            liste = self._okunacaklar()
            if not liste:
                self.kayit_dur.wait(1.0)
                continue
            for k, adres, istek in liste:
                if self.kayit_dur.is_set():
                    break
                if k.mod != "teshis":
                    continue
                m = self._sor(k, adres, istek, 0.3)
                if m and m[0] != 0x7F:
                    self.ornekler.append((time.time(), f"Beyin 0x{adres:02X}", f"{istek[:2]} {istek[2:]}", tuple(m)))
                    self.kayit["motor_okuma"] += 1

    def isaret(self, etiket):
        if self.kayit["durum"] != "kaydediliyor":
            return "Önce kaydı başlat"
        t = time.time()
        self.kayit["isaretler"].append({"t": t, "etiket": etiket, "saat": datetime.now().strftime("%H:%M:%S")})
        a = self.uyg.adaptor
        if a:
            a.isaret_yaz(t, etiket)
        self.uyg.olay(f"İşaret: {etiket}")
        return None

    def kayit_bitir(self):
        if self.kayit["durum"] != "kaydediliyor":
            return None
        self.kayit_dur.set()
        a = self.uyg.adaptor
        if a and a.yakala == self._cerceve:
            a.yakala = None
        self.kayit["durum"] = "analiz"
        if getattr(self, "_csv_biz_actik", False) and self.uyg.kayit_yolu == self.kayit["yol"]:
            self.uyg.kayit(False)
        threading.Thread(target=self._analiz_et, daemon=True).start()
        return None

    def _analiz_et(self):
        ornekler = sorted(self.ornekler, key=lambda x: x[0])
        sonuc = {}
        for e in sorted({i["etiket"] for i in self.kayit["isaretler"]}):
            ts = [i["t"] for i in self.kayit["isaretler"] if i["etiket"] == e]
            sonuc[e] = analiz(ornekler, ts)
        self.analiz_sonucu = {"zaman": datetime.now().strftime("%H:%M:%S"), "etiketler": sonuc,
                              "sure": round(ornekler[-1][0] - ornekler[0][0]) if ornekler else 0,
                              "cerceve": len(ornekler)}
        os.makedirs(self.klasor, exist_ok=True)
        yol = os.path.join(self.klasor, f"isaretli_kayit_analiz_{datetime.now():%Y%m%d_%H%M%S}.json")
        with open(yol, "w", encoding="utf-8") as f:
            json.dump({"isaretler": self.kayit["isaretler"], "kayit": self.kayit["yol"], **self.analiz_sonucu},
                      f, ensure_ascii=False, indent=1)
        self.analiz_sonucu["dosya"] = yol
        self.kayit["durum"] = "bitti"
        self.uyg.olay("İşaretli kayıt analizi bitti: " + (", ".join(
            f"{e}: {len(s['adaylar'])} aday" for e, s in sonuc.items()) or "işaret yok"))

    # ------------------------------------------------------------------ arayüze durum
    def anlik(self):
        a = self.uyg.adaptor
        kanallar = []
        for no, k in (a.kanallar.items() if a else []):
            if k.var:
                kanallar.append({"no": no, "hat": k.hat, "mod": k.mod,
                                 "is": self.isler.get(no, {"durum": "bekliyor"})})
        hatlar = {}
        with self.kilit:
            for hat, h in self.kesif["hatlar"].items():
                bilinen = bilgi_moduller()
                hatlar[hat] = {
                    "adresler": [{"adres": ad, **v, "yeni": (hat, int(ad, 16)) not in bilinen}
                                 for ad, v in sorted(h["adresler"].items())],
                    "moduller": [{"adres": ad, "ad": bilinen.get((hat, int(ad, 16)), {}).get("ad", f"0x{ad}"),
                                  "sayi": len(m["bulunan"]), "kilitli": len(m["kilitli"]),
                                  "kosul": len(m["kosul"]), "konum": m["konum"], "oturum": m.get("oturum", []),
                                  "liste": [dict(zip(("anlam", "deger", "kesinlik"),
                                                     bilgi_mod().did_anlam(ad, x[2:], v)),
                                                 kimlik=f"{x[:2]} {x[2:]}", veri=v)
                                            for x, v in sorted(m["bulunan"].items())][:500]}
                                 for ad, m in sorted(h["moduller"].items())],
                    "dinle": [{"kimlik": x, **v} for x, v in sorted(h.get("dinle", {}).items())],
                    "kodlar": [{"adres": x, **v} for x, v in sorted(h.get("kodlar", {}).items())],
                    "yayin": [{"anahtar": x, "veri": v} for x, v in sorted(h["yayin"].items())],
                    "tester": [{"adres": x, **v} for x, v in sorted(h["tester"].items())],
                    "can11": [{"anahtar": x, "veri": v} for x, v in sorted(h["can11"].items())],
                }
        g = self.goruntuler
        karsi, donen = None, None
        if "Benzin" in g and "LPG denemesi" in g:
            karsi = karsilastir(g["Benzin"]["veri"], g["LPG denemesi"]["veri"])
            if "Benzin 2" in g:
                donen = geri_donenler(g["Benzin"]["veri"], g["LPG denemesi"]["veri"], g["Benzin 2"]["veri"])
        adlar = {f"{h_}:{a_:02X}": v["ad"] for (h_, a_), v in bilgi_moduller().items()}
        for liste in (karsi or [], donen or []):
            for x in liste:
                hat_, adr_, _ = x["kimlik"].split(":")
                x["beyin"] = adlar.get(f"{hat_}:{adr_}", f"0x{adr_}")
        kayit = dict(self.kayit)
        if kayit["baslangic"] and kayit["durum"] == "kaydediliyor":
            kayit["sure"] = round(time.time() - kayit["baslangic"])
        return {
            "adimlar": [{"ad": x, "aciklama": y} for x, y in ADIMLAR], "kanallar": kanallar, "hatlar": hatlar,
            "tarih": self.kesif["tarih"], "bulgular": list(self.bulgular)[::-1][:150],
            "liste_boyu": len(hizli_kesif_listesi()),
            "goruntu": {**self.goruntu_is, "alinan": {e: v["zaman"] for e, v in g.items()}},
            "karsilastirma": karsi, "geri_donen": donen, "kayit": kayit, "analiz": self.analiz_sonucu,
            "goruntu_dosyasi": getattr(self, "goruntu_dosyasi", None),
        }


def bilgi_mod():
    import bilgi
    return bilgi


def bilgi_moduller():
    return bilgi_mod().MODULLER
