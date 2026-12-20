"""
Kanal başına teşhis işçisi: beyin tarama (kimlik + hata kodları) ve motor beyninden canlı OBD verileri.
Sadece okuma istekleri gönderilir (izin listesi IZINLI); silme / yazma / kilit açma yoktur.
"""

import collections
import queue
import threading
import time

import bilgi
from adaptor import TESTER

# Gönderilebilecek istekler: servis -> izinli ilk veri baytları (None = hepsi)
# 0x21: KWP2000 ReadDataByLocalIdentifier (sadece okuma, Fiat motor beyinlerinin canlı veri servisi)
# 0x03 / 0x07 / 0x09 / 0x0A: OBD kayıtlı / bekleyen / araç bilgisi / kalıcı kodlar (okuma). 0x04 (silme) YOK.
IZINLI = {0x01: None, 0x03: None, 0x07: None, 0x09: None, 0x0A: None, 0x3E: None, 0x10: {0x01, 0x81}, 0x1A: None, 0x21: None, 0x22: None, 0x19: {0x01, 0x02, 0x0A}}

YOKLAMALAR = ["3E00", "3E", "1081"]

# Arıza hafızası silme genel izin listesinde YOK. Sadece TeshisIsci.dtc_sil gönderir: kullanıcı arayüzde onay verince,
# motor dururken (devir kontrolü sunucu.Uygulama.dtc_sil'de), tek bir beyne. Önce UDS biçimi, beyin biçimi
# reddederse Fiat'ın eski KWP2000 biçimi.
SILME_ISTEKLERI = ("14FFFFFF", "14FF00")

# Karışım ekranı için her turda okunanlar. Diğer veriler turda ikişer ikişer sırayla okunur: bütün listeyi her turda okumak
# yakıt düzeltmesini saniyede bire düşürüyordu.
HIZLI_PIDLER = (0x0C, 0x06, 0x14, 0x0B, 0x03, 0x07)
TUR_BASI_DIGER = 2
OBD_DENEME_SN = 5        # motor beyni taramada cevap vermediyse (kontak kapalı) tekrar deneme aralığı


def guvenli_mi(istek):
    b = bytes.fromhex(istek)
    if not b or b[0] not in IZINLI:
        return False
    alt = IZINLI[b[0]]
    return alt is None or (len(b) > 1 and b[1] in alt)


def ascii_yaz(b):
    s = "".join(chr(x) if 32 <= x < 127 else "." for x in b)
    return s.strip(". ")


def okunabilir(b):
    """Boşluk dışındaki baytların en az %80'i yazdırılabilir ASCII ise metin, değilse ikili veri (hex gösterilir)."""
    dolu = [x for x in b if x not in (0x00, 0x20, 0xFF)]
    return bool(dolu) and sum(32 < x < 127 for x in dolu) >= 0.8 * len(dolu)


class TeshisIsci:
    def __init__(self, kanal, olay, karisim=None):
        self.kanal = kanal
        self.olay = olay
        self.karisim = karisim           # karisim.Karisim: her OBD turunda örnek alır
        self.isler = queue.Queue()
        self.moduller = {}               # adres -> {"kimlik":{}, "dtc":[...], "zaman": t}
        self.tarama = {"durum": "bekliyor", "ilerleme": 0, "bulunan": []}
        self.obd_aktif = False
        self.obd_destek = []
        self.obd = {}                    # pid -> {"deger", "zaman"}
        self.gecmis = collections.defaultdict(lambda: collections.deque(maxlen=1200))  # pid -> (t, v)
        self.obd_yakit = None
        self.obd_yakit_kod = None
        self.obd_yakit_zaman = 0
        self.obd_sira = 0
        self.obd_deneme = 0
        self._ayar_sayac = 0             # kanalın ayar modunda görüldüğü ardışık durum okuması
        self._yeniden_acilis = []        # kendiliğinden sıfırlanan kanalın yeniden açılma zamanları
        self.calisiyor = True
        self.is_parcacigi = threading.Thread(target=self._dongu, daemon=True)
        self.is_parcacigi.start()

    # ---------------------------------------------------------------- dış istekler
    def tara(self, tam=False):
        self.isler.put(("tara", tam))

    def dtc_yenile(self):
        self.isler.put(("dtc", None))

    def dtc_sil(self, adres):
        """Bir beynin arıza hafızasını siler, öncesini ve sonrasını okur. Dönüş: {"tamam", "mesaj", "once", "sonra"}"""
        if self.kanal.mod != "teshis":
            return {"tamam": False, "mesaj": "kanal teşhis modunda değil"}
        once = self._dtc_oku(adres)
        cevap = None
        for istek in SILME_ISTEKLERI:
            r = self.kanal.istek(0x18DA0000 | adres << 8 | TESTER, 0x18DAF100 | adres, istek, 3.0)
            cevap = (r.get(adres) or [None])[0]
            if cevap and cevap[0] == 0x7F and len(cevap) >= 3 and cevap[2] in (0x12, 0x13, 0x31):
                continue                     # biçim tutmadı: diğer biçimi dene
            break
        time.sleep(0.5)
        sonra = self._dtc_oku(adres)
        if adres in self.moduller:
            self.moduller[adres]["dtc"] = sonra
            self.moduller[adres]["zaman"] = time.time()
        if cevap is None:
            mesaj, tamam = "beyin silme isteğine cevap vermedi", False
        elif cevap[0] == 0x54:
            kalan = len(sonra or [])
            mesaj = "silindi" + (f", {kalan} kod hemen geri geldi (arıza hâlâ sürüyor)" if kalan else ", hafıza boş")
            tamam = True
        elif cevap[0] == 0x7F and len(cevap) >= 3:
            neden = {0x22: "koşullar uygun değil (motor çalışıyor olabilir)", 0x33: "güvenlik erişimi istiyor",
                     0x11: "beyin bu servisi desteklemiyor", 0x72: "beyin hafızayı silemedi"}.get(cevap[2], "")
            mesaj, tamam = f"beyin reddetti (7F 14 {cevap[2]:02X}) {neden}".strip(), False
        else:
            mesaj, tamam = f"beklenmeyen cevap {cevap.hex(' ').upper()}", False
        return {"tamam": tamam, "mesaj": mesaj, "once": once, "sonra": sonra,
                "cevap": cevap.hex(" ").upper() if cevap else None}

    def motor_devri(self):
        """Motor beyninden OBD 01 0C (yayın, dolgulu). Okunamazsa None."""
        m = self._obd("010C")
        if not m or len(m) < 4 or m[1] != 0x0C:
            return None
        return (m[2] << 8 | m[3]) / 4

    def durdur(self):
        self.calisiyor = False
        self.isler.put(("dur", None))

    # ---------------------------------------------------------------- iş döngüsü
    def _dongu(self):
        son_durum = 0
        while self.calisiyor:
            try:
                if time.time() - son_durum > 2 and self.kanal.mod != "kapali":
                    self.kanal.durum_oku()
                    son_durum = time.time()
                    self._sessiz_kanal_denetle()
                try:
                    is_, arg = self.isler.get(timeout=0.05)
                except queue.Empty:
                    if self.kanal.mod == "teshis" and self.kanal.hat == "hizli":
                        if self.obd_aktif:
                            self._obd_tur()
                        elif self.tarama["durum"] == "bitti":
                            self._obd_baslat()
                    continue
                if is_ == "tara":
                    self._tara(arg)
                elif is_ == "dtc":
                    for adres in list(self.moduller):
                        self.moduller[adres]["dtc"] = self._dtc_oku(adres)
                        self.moduller[adres]["zaman"] = time.time()
            except Exception as e:  # bir hatadan sonra işçi ölmesin (USB kopması: sunucu yeniden bağlanır)
                if self.calisiyor and self.kanal.adaptor.calisiyor:
                    self.olay(f"Kanal {self.kanal.no}: teşhis hatası: {e}", "hata")
                time.sleep(0.2)

    def _sessiz_kanal_denetle(self):
        """Kanal açık sanılırken MCP2515 ayar moduna düşmüşse (CANSTAT 0x80) hiç çerçeve gelmez ve ekran donar.
        Araçta, motor çalışırken başka bir cihaz (OBD'li LPG beyni) da motor beynine soru sorarken görüldü.
        Kanal sadece dinleme modunda yeniden açılır; teşhis için kullanıcı tekrar Teşhis'e basar."""
        ayarda = self.kanal.mod in ("teshis", "dinleme") and self.kanal.durum.get("canstat", "")[:1] == "8"
        # Arka arkaya iki okumada (~4 sn) görülmeli: mod değiştirilirken kanal bir an ayar modundan geçer
        self._ayar_sayac = self._ayar_sayac + 1 if ayarda else 0
        if self._ayar_sayac >= 2:
            self._ayar_sayac = 0
            onceki = self.kanal.mod
            self.obd_aktif = False
            # Koruma olayı değil (o zaman mod "dinleme" olur ve !K gelir): MCP2515 kendiliğinden sıfırlanmış. Kablolar
            # arasında seviye dönüştürücü olmadığından SPI arada bir bit kaçırıyor; bozulan bir komut çipi
            # sıfırlayabiliyor (19.12.2026, motor çalışırken). Kanal önceki modunda açılır; çok sık olursa dinlemede kalır.
            simdi = time.time()
            self._yeniden_acilis = [t for t in self._yeniden_acilis if simdi - t < 300] + [simdi]
            mod = onceki if len(self._yeniden_acilis) <= 5 else "dinleme"
            self.olay(f"Kanal {self.kanal.no}: adaptördeki CAN çipi kendiliğinden sıfırlanmış, kanal "
                      f"{'teşhis' if mod == 'teshis' else 'sadece dinleme'} modunda yeniden açılıyor"
                      + (" (5 dakikada 5'ten fazla oldu, teşhis için Teşhis'e tekrar bas)" if mod != onceki else ""),
                      "uyari")
            self.kanal.mod_degistir(mod)
            self.kanal.durum = {}

    def _istek(self, adres, istek, bekle=0.5):
        assert guvenli_mi(istek), istek
        r = self.kanal.istek(0x18DA0000 | adres << 8 | TESTER, 0x18DAF100 | adres, istek, bekle)
        return r.get(adres, [])

    def _yokla(self, adres, bekle=0.12):
        for istek in YOKLAMALAR:
            if self._istek(adres, istek, bekle):
                return istek
        return None

    def _kimlik_oku(self, adres):
        kimlik = {}
        for did, _, bicim in bilgi.KIMLIK_ALANLARI:
            for m in self._istek(adres, f"22{did:04X}"):
                if len(m) > 3 and m[0] == 0x62 and (m[1] << 8 | m[2]) == did:
                    veri = m[3:]
                    if all(b in (0x00, 0x20, 0xFF) for b in veri):
                        kimlik[f"{did:04X}"] = ""          # alan boş (ör. VIN'i olmayan beyinler)
                    elif bicim == "ascii" and okunabilir(veri):
                        kimlik[f"{did:04X}"] = ascii_yaz(veri)
                    else:
                        kimlik[f"{did:04X}"] = veri.hex(" ").upper()
        return kimlik

    def _dtc_oku(self, adres):
        """Önce bütün kayıtlar (19 02 FF). Bazı beyinlerde liste çok uzun: motor beyni akü söküldükten sonra ~100
        "test tamamlanmadı" kaydıyla 400+ baytlık cevap başlatıp 15. parçada kesiyor, cevap tamamlanmıyor. O zaman
        sadece gerçek arızalar istenir (19 02 0D: şu an hatalı / bekleyen / kayıtlı), bu cevap kısadır."""
        for maske in ("FF", "0D"):
            sonuc = self._dtc_iste(adres, maske)
            if sonuc is not None:
                if maske != "FF":
                    self.olay(f"Kanal {self.kanal.no}: 0x{adres:02X} bütün kayıt listesini tamamlayamadı, "
                              f"sadece gerçek arızalar okundu")
                return sonuc
        return None

    def _dtc_iste(self, adres, maske):
        for m in self._istek(adres, "1902" + maske, 1.5):
            if len(m) >= 3 and m[0] == 0x59:
                return [(bilgi.dtc_kod(m[3 + 4 * i], m[4 + 4 * i]), m[5 + 4 * i], m[6 + 4 * i])
                        for i in range((len(m) - 3) // 4)]
            if len(m) >= 3 and m[0] == 0x7F:
                return None
        return None

    def _modul_oku(self, adres):
        self.moduller[adres] = {"kimlik": self._kimlik_oku(adres), "dtc": self._dtc_oku(adres), "zaman": time.time()}

    def _tara(self, tam):
        if self.kanal.mod != "teshis" or not self.kanal.hat:
            self.olay(f"Kanal {self.kanal.no}: tarama için teşhis modu gerekli", "uyari")
            return
        hat = self.kanal.hat
        adresler = list(bilgi.BEKLENEN_ADRESLER[hat])
        if tam:
            adresler += [a for a in range(256) if a not in adresler and a != TESTER]
        self.tarama = {"durum": "taranıyor", "ilerleme": 0, "bulunan": [], "tam": tam}
        self.olay(f"Kanal {self.kanal.no}: {'tam ' if tam else ''}beyin taraması başladı ({len(adresler)} adres)")
        for i, adres in enumerate(adresler):
            if not self.calisiyor or self.kanal.mod != "teshis":
                self.tarama["durum"] = "durduruldu"
                return
            if self._yokla(adres):
                self.tarama["bulunan"].append(adres)
                self._modul_oku(adres)
                if (hat, adres) not in bilgi.MODULLER:
                    self.olay(f"Kanal {self.kanal.no}: YENİ beyin bulundu: 0x{adres:02X}", "uyari")
            elif adres in self.moduller:
                self.moduller[adres]["yok"] = time.time()
            self.tarama["ilerleme"] = round(100 * (i + 1) / len(adresler))
        self.tarama["durum"] = "bitti"
        self.olay(f"Kanal {self.kanal.no}: tarama bitti, {len(self.tarama['bulunan'])} beyin: "
                  + ", ".join(f"0x{a:02X}" for a in self.tarama["bulunan"]))
        if hat == "hizli":
            self._obd_baslat()

    # ---------------------------------------------------------------- OBD
    def _obd_baslat(self):
        """Motor beyni cevap verirse canlı okumayı başlatır. Bağlanırken kontak kapalıysa tarama motoru bulamaz:
        kontak açılınca da başlasın diye iş döngüsünden birkaç saniyede bir yeniden denenir."""
        if time.time() - self.obd_deneme < OBD_DENEME_SN:
            return
        self.obd_deneme = time.time()
        self._obd_destek_bul()
        self.obd_aktif = bool(self.obd_destek)

    def _obd(self, istek):
        r = self.kanal.istek(0x18DB33F1, None, istek, 0.3, tek_cevap=True, dolgu=True)
        for v in r.values():
            for m in v:
                if len(m) >= 2 and m[0] == 0x41:
                    return m
        return None

    def _obd_destek_bul(self):
        destek = []
        for taban in (0x00, 0x20, 0x40):
            m = self._obd(f"01{taban:02X}")
            if not m or len(m) < 6:
                break
            bit = int.from_bytes(m[2:6], "big")
            destek += [taban + i + 1 for i in range(32) if bit >> (31 - i) & 1]
            if not bit & 1:
                break
        self.obd_destek = [p for p in destek if p in bilgi.OBD_PIDLER or p == 0x03]
        if self.obd_destek:
            self.olay(f"Motor beyni {len(destek)} OBD verisini destekliyor, {len(self.obd_destek)} tanesi okunacak")

    def _obd_tur_listesi(self):
        hizli = [p for p in HIZLI_PIDLER if p in self.obd_destek]
        diger = [p for p in self.obd_destek if p not in HIZLI_PIDLER]
        if not diger:
            return hizli
        secilen = [diger[(self.obd_sira + i) % len(diger)] for i in range(min(TUR_BASI_DIGER, len(diger)))]
        self.obd_sira = (self.obd_sira + TUR_BASI_DIGER) % len(diger)
        return hizli + secilen

    def _obd_deger(self, pid, en_eski):
        v = self.obd.get(pid)
        return v["deger"] if v and time.time() - v["zaman"] <= en_eski else None

    def _obd_tur(self):
        for pid in self._obd_tur_listesi():
            if not self.obd_aktif or not self.isler.empty() or self.kanal.mod != "teshis":
                return
            m = self._obd(f"01{pid:02X}")
            if not m or m[1] != pid:          # hatta başka bir cihaz (Atiker) de soruyorsa onun cevabı gelmiş olabilir
                continue
            t = time.time()
            if pid == 0x03:
                self.obd_yakit = bilgi.YAKIT_SISTEMI.get(m[2], hex(m[2]))
                self.obd_yakit_kod = m[2]
                self.obd_yakit_zaman = t
                continue
            try:
                deger = bilgi.OBD_PIDLER[pid][2](list(m[2:]))
            except (IndexError, ValueError):
                continue
            self.obd[pid] = {"deger": deger, "zaman": t}
            self.gecmis[pid].append((t, deger))
        if self.karisim:
            g = self._obd_deger
            yakit_kod = self.obd_yakit_kod if time.time() - self.obd_yakit_zaman <= 2 else None
            self.karisim.ekle(time.time(), devir=g(0x0C, 2), stft=g(0x06, 2), ltft=g(0x07, 2), o2=g(0x14, 2), map_=g(0x0B, 2),
                              su=g(0x05, 30), yuk=g(0x04, 10), hiz=g(0x0D, 10), yakit_kod=yakit_kod)
