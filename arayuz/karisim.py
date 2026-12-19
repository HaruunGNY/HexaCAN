"""
Canlı karışım analizi: motor beyninin yakıt düzeltmesinden "zengin / normal / fakir" hükmü çıkarır.

Bölge mantığı yakıt düzeltmesi teşhisinin bilinen yöntemi: rölanti ile yüklü çalışma ayrı ayrı okunur, sapmanın nerede
olduğu sebebi gösterir. LPG ayarcıları bir de aynı bölgede benzinle LPG'yi karşılaştırır: bu yüzden örnekler yakıta göre
ayrı tutulur. Motor beyni LPG'de olduğunu bilmez, hangi yakıtta olunduğunu kullanıcı seçer.

Sadece kapalı döngüde, motor ısınmışken ve yakıt kesilmemişken alınan örnekler sayılır: açık döngüde düzeltme anlamsızdır.
Hüküm yalnızca kısa dönem düzeltmeden çıkar; uzun dönem değerin (PID 07) ölçeği bu beyinde bilinmiyor, ham gösterilir.
"""

import collections
import os
import threading
import time
from datetime import datetime

# (kod, ad, devir alt, devir üst, MAP alt, MAP üst). Sınırlar ~1000 m rakımdaki kayıtlara göre.
BOLGELER = (
    ("rolanti", "Rölanti", 600, 950, 20, 35),
    ("yuksuz", "2000–3200 devir, hafif gaz", 2000, 3200, 15, 34),
    ("hafif", "Hafif yük", 1300, 2300, 35, 49),
    ("orta", "Orta yük", 1300, 2800, 50, 80),
)
SINIR = 10           # ± bu yüzdeye kadar normal (tarama cihazı üreticilerinin kabul ettiği aralık)
COK_SINIR = 25       # bundan sonrası "çok"
MIN_ORNEK = 15       # bölge hükmü için en az örnek
PENCERE_SN = 15      # anlık hüküm penceresi
BOLGE_ORNEK = 3000   # bölge başına tutulan örnek (yaklaşık 15 dk): ayar değişince "sıfırla" ile temizlenir
BLOK = 20            # dalgalanma için kaç örnekte bir ortalama alınır
DALGALI_FARK = 15    # blok ortalamaları bu kadar açılıyorsa bölge sabit değil (kayıtlarda rölanti −27 … +7 arası geziyor)
ISINMIS_SU = 70      # °C
KAPALI_DONGU = 2     # OBD 03 yakıt sistemi durumu
YAKITLAR = {"lpg": "LPG", "benzin": "Benzin"}

# 29.10.2026 12:59 kaydının (yeni Atiker, OBD kapalı, ayar öncesi) bu modülle hesaplanmış sonucu: önce / sonra karşılaştırması
REFERANS_ETIKET = "29.10 ölçümü"
REFERANS = {"rolanti": -12.7, "yuksuz": 15.7, "hafif": 24.3, "orta": 40.2}


def bolge_bul(devir, map_):
    if devir is None or map_ is None:
        return None
    for kod, _, d1, d2, m1, m2 in BOLGELER:
        if d1 <= devir <= d2 and m1 <= map_ <= m2:
            return kod
    return None


def gecersiz_neden(devir, stft, o2, su, yakit_kod):
    """Örnek karışım hükmüne sayılmayacaksa sebebini, sayılacaksa None döndürür."""
    if devir is None or stft is None or o2 is None:
        return "Motor verisi eksik"
    if devir < 400:
        return "Motor çalışmıyor"
    if su is not None and su < ISINMIS_SU:
        return f"Motor ısınıyor (su {su} °C): {ISINMIS_SU} °C üstünde ölçülür"
    if yakit_kod is None:
        return "Yakıt sistemi durumu bekleniyor"
    if yakit_kod != KAPALI_DONGU:
        return "Açık döngü (ısınma, yakıt kesme ya da tam gaz): beyin düzeltme yapmıyor"
    return None


def hukum(ort):
    if ort is None:
        return "bekliyor"
    if ort <= -SINIR:
        return "zengin"
    if ort >= SINIR:
        return "fakir"
    return "normal"


class Karisim:
    def __init__(self, klasor=None):
        self.kilit = threading.Lock()
        self.klasor = klasor
        self.yakit = "lpg"
        self.dosya = None
        self.dosya_yolu = None
        self.sifirla()

    def sifirla(self):
        with self.kilit:
            self.son = None
            self.pencere = collections.deque(maxlen=400)     # (t, stft, o2, bölge) geçerli örnekler
            self.bolgeler = {(y, b[0]): collections.deque(maxlen=BOLGE_ORNEK) for y in YAKITLAR for b in BOLGELER}
            self.toplam = self.gecerli = 0

    def klasor_ayarla(self, klasor):
        with self.kilit:
            if klasor != self.klasor:
                self._dosya_kapat()
                self.klasor = klasor

    def yakit_sec(self, yakit):
        if yakit in YAKITLAR:
            with self.kilit:
                if yakit != self.yakit:
                    self.yakit = yakit
                    self.pencere.clear()        # anlık hüküm eski yakıttan gelmesin

    def _dosya_kapat(self):
        if self.dosya:
            self.dosya.close()
        self.dosya = self.dosya_yolu = None

    def kapat(self):
        with self.kilit:
            self._dosya_kapat()

    def _yaz(self, s, neden):
        if not self.klasor:
            return
        if not self.dosya:
            os.makedirs(self.klasor, exist_ok=True)
            self.dosya_yolu = os.path.join(self.klasor, f"karisim_{datetime.now():%Y%m%d_%H%M%S}.csv")
            self.dosya = open(self.dosya_yolu, "w", encoding="utf-8")
            self.dosya.write("zaman;saat;yakit;devir;stft;ltft_ham;o2;map;su;yuk;hiz;yakit_durum;bolge;gecerli\n")
        alanlar = (s["devir"], s["stft"], s["ltft"], s["o2"], s["map"], s["su"], s["yuk"], s["hiz"], s["yakit_kod"])
        self.dosya.write(f"{s['t']:.2f};{datetime.fromtimestamp(s['t']):%H:%M:%S};{self.yakit};"
                         + ";".join("" if v is None else str(v) for v in alanlar)
                         + f";{s['bolge'] or ''};{0 if neden else 1}\n")
        self.dosya.flush()

    def ekle(self, t, devir=None, stft=None, ltft=None, o2=None, map_=None, su=None, yuk=None, hiz=None, yakit_kod=None):
        neden = gecersiz_neden(devir, stft, o2, su, yakit_kod)
        bolge = bolge_bul(devir, map_)
        s = {"t": t, "devir": devir, "stft": stft, "ltft": ltft, "o2": o2, "map": map_, "su": su, "yuk": yuk, "hiz": hiz,
             "yakit_kod": yakit_kod, "bolge": bolge, "neden": neden}
        with self.kilit:
            self.son = s
            self.toplam += 1
            self._yaz(s, neden)
            if neden:
                return
            self.gecerli += 1
            self.pencere.append((t, stft, o2, bolge))
            if bolge:
                self.bolgeler[(self.yakit, bolge)].append((stft, o2))

    # ---------------------------------------------------------------- hesap
    def _bolge_ozet(self, yakit, kod):
        o = self.bolgeler[(yakit, kod)]
        n = len(o)
        if not n:
            return {"n": 0, "ort": None, "fakir": None, "hukum": "bekliyor", "aralik": None, "dalgali": False}
        ort = sum(x[0] for x in o) / n
        d = [x[0] for x in o]
        blok = [sum(d[i:i + BLOK]) / BLOK for i in range(0, n - BLOK + 1, BLOK)]
        aralik = [round(min(blok)), round(max(blok))] if len(blok) >= 2 else None
        return {"n": n, "ort": round(ort, 1), "fakir": round(100 * sum(x[1] < 0.2 for x in o) / n),
                "hukum": hukum(ort) if n >= MIN_ORNEK else "bekliyor", "aralik": aralik,
                "dalgali": bool(aralik and aralik[1] - aralik[0] >= DALGALI_FARK)}

    def _anlik_hukum(self, simdi):
        s = self.son
        if s is None:
            return {"durum": "bekliyor", "baslik": "Veri bekleniyor",
                    "aciklama": "Adaptör bağlanıp motor beyni okununca burası dolar."}
        yas = simdi - s["t"]
        if yas > 3:
            return {"durum": "eski", "baslik": "Veri gelmiyor", "aciklama": f"Son veri {yas:.0f} sn önce. Adaptörü ve kontağı kontrol et."}
        if s["neden"]:
            return {"durum": "bekliyor", "baslik": "Ölçüm bekliyor", "aciklama": s["neden"]}
        # Sadece şu anki bölgenin örnekleri: rölanti ile gaz vermeyi aynı ortalamaya katmak zengini + fakiri "normal" gösterir
        son = [x for x in self.pencere if simdi - x[0] <= PENCERE_SN and x[3] == s["bolge"]]
        if len(son) < 5:
            return {"durum": "bekliyor", "baslik": "Ölçülüyor…", "aciklama": "Devri sabit tut, birkaç saniye bekle."}
        ort = sum(x[1] for x in son) / len(son)
        d = hukum(ort)
        yer = f"{YAKITLAR[self.yakit]}, {next((b[1] for b in BOLGELER if b[0] == s['bolge']), 'bu devir ve yük').lower()}"
        if d == "normal":
            return {"durum": d, "ort": round(ort, 1), "baslik": "Karışım normal", "aciklama": f"{yer}: beyin yakıtı neredeyse hiç düzeltmiyor."}
        cok = "Çok " if abs(ort) >= COK_SINIR else ""
        if d == "zengin":
            return {"durum": d, "ort": round(ort, 1), "baslik": f"{cok}Zengin",
                    "aciklama": f"{yer}: fazla yakıt gidiyor, motor beyni {abs(ort):.0f}% kısıyor."}
        return {"durum": d, "ort": round(ort, 1), "baslik": f"{cok}Fakir",
                "aciklama": f"{yer}: yakıt az geliyor, motor beyni {abs(ort):.0f}% ekliyor."}

    def _o2_ozet(self, simdi):
        son = [x for x in self.pencere if simdi - x[0] <= PENCERE_SN]
        if len(son) < 5:
            return None
        o = [x[2] for x in son]
        gecis = sum((a < 0.45) != (b < 0.45) for a, b in zip(o, o[1:]))
        sure = max(son[-1][0] - son[0][0], 1)
        return {"gecis": round(gecis / sure, 1), "fakir": round(100 * sum(v < 0.2 for v in o) / len(o)),
                "en_dusuk": round(min(o), 2), "en_yuksek": round(max(o), 2)}

    def _yorumlar(self, bolgeler):
        """Bölge sonuçlarından ustaya söylenecek kısa cümleler. Kesin teşhis değil, nereye bakılacağını gösterir."""
        y = []
        b = {x["kod"]: x for x in bolgeler}
        hk = lambda yakit, kod: b[kod][yakit]["hukum"]  # noqa: E731
        yuk = ("hafif", "orta")
        lpg_r, lpg_yuk = hk("lpg", "rolanti"), [hk("lpg", k) for k in yuk]
        ben_r, ben_yuk = hk("benzin", "rolanti"), [hk("benzin", k) for k in yuk]
        if lpg_r == "zengin" and "fakir" in lpg_yuk:
            y.append("LPG: rölantide fazla, yükte az gaz gidiyor. LPG beyninin ayar tablosu düzeltilmeli: düşük enjeksiyon "
                     "sürelerinde çarpan azaltılmalı, yüksek sürelerde artırılmalı.")
        else:
            if lpg_r == "zengin":
                y.append("LPG: rölantide gaz fazla. Ayar tablosunda rölanti bölgesi kısılmalı. Düzelmezse kaçıran gaz enjektörü olabilir.")
            if lpg_r == "fakir":
                y.append("LPG: rölantide gaz az. Ayar tablosunda rölanti bölgesi artırılmalı, vakum hortumlarına da bakılmalı.")
            if "fakir" in lpg_yuk:
                y.append("LPG: yükte gaz az. Ayar tablosunda yüksek enjeksiyon süreleri artırılmalı. Düzelmezse regülatör basıncı, filtre ve multivalf.")
            if "zengin" in lpg_yuk:
                y.append("LPG: yükte gaz fazla. Ayar tablosunda yüksek enjeksiyon süreleri kısılmalı.")
        if ben_r == "zengin":
            y.append("Benzin: rölantide zengin. Benzin enjektörü kaçağı, yüksek benzin basıncı ya da kanister valfi olabilir.")
        if "fakir" in ben_yuk:
            y.append("Benzin: yükte fakir. Benzin basıncı (pompa, filtre) kontrol edilmeli.")
        for yakit, ad in YAKITLAR.items():
            r = b["rolanti"][yakit]
            if r["dalgali"]:
                y.append(f"{ad}: rölanti sabit değil, düzeltme {r['aralik'][0]:+d}% ile {r['aralik'][1]:+d}% arasında geziyor. "
                         "Ayara birkaç dakikalık izleme sonrası bakılmalı. Sebep kanister valfi ya da basınç oynaması olabilir.")
        for x in bolgeler:
            l, g = x["lpg"], x["benzin"]
            if l["hukum"] == "bekliyor" or g["hukum"] == "bekliyor":
                continue
            fark = l["ort"] - g["ort"]
            if abs(fark) >= SINIR:
                y.append(f"{x['ad']}: LPG benzinden {abs(fark):.0f} puan daha {'fakir' if fark > 0 else 'zengin'}. Bu fark gaz ayarından geliyor.")
            elif g["hukum"] != "normal" and l["hukum"] == g["hukum"]:
                y.append(f"{x['ad']}: benzinde de aynı sapma var. Sebep gaz ayarı değil, motor tarafı olabilir.")
        if not y and any(x[k]["hukum"] != "bekliyor" for x in bolgeler for k in YAKITLAR):
            y.append("Ölçülen bölgelerde karışım normal.")
        return y

    def anlik(self, simdi=None):
        simdi = simdi or time.time()
        with self.kilit:
            bolgeler = []
            for kod, ad, *_ in BOLGELER:
                x = {"kod": kod, "ad": ad, "referans": REFERANS.get(kod)}
                for y in YAKITLAR:
                    x[y] = self._bolge_ozet(y, kod)
                l, g = x["lpg"]["ort"], x["benzin"]["ort"]
                x["fark"] = round(l - g, 1) if l is not None and g is not None else None
                bolgeler.append(x)
            s = self.son
            return {"yakit": self.yakit, "yakit_ad": YAKITLAR[self.yakit], "hukum": self._anlik_hukum(simdi),
                    "son": s and {k: s[k] for k in ("devir", "stft", "ltft", "o2", "map", "su", "yuk", "hiz", "bolge")},
                    "yas": round(simdi - s["t"], 1) if s else None, "o2": self._o2_ozet(simdi), "bolgeler": bolgeler,
                    "yorumlar": self._yorumlar(bolgeler), "toplam": self.toplam, "gecerli": self.gecerli,
                    "dosya": self.dosya_yolu, "referans_etiket": REFERANS_ETIKET, "sinir": SINIR, "cok_sinir": COK_SINIR}
