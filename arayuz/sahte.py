"""
Araç + STM32/MCP2515 adaptör simülatörü (seri port gibi davranır). Arayüzü araç olmadan denemek ve test etmek için.

- Hat trafiği: 21.10.2026 dinleme kayıtları (raporlar/can_kayit_*.csv, yoksa arayuz/ornek/'teki 30 sn'lik kesitleri)
  gerçek zamanlamayla tekrar yayınlanır; o da yoksa bilinen kimliklerden yapay trafik üretilir.
- Beyinler: bilgi.SON_TARAMA'daki gerçek kimlik ve hata kodlarıyla UDS cevabı verir.
- Motor beyni (0x10): fiziksel istekte DLC tam uzunluk olmalı, yayın OBD isteğinde 8 bayt dolgulu olmalı (araçtaki gibi).
- STM32 yazılımının iki kanallı SLCAN protokolü: '2' önekli komutlar / çerçeveler ikinci kanal.
- LPG deneyi için (SADECE SİMÜLATÖR, araçta böyle bir şey bulunmuş değil): lpg_dugmesi() çağrılınca gövde hattındaki bir
  mesajın son baytında bir bit ve motor beyninin uydurma 21 02 verisinde bir bit değişir; analiz bunları bulabilmeli.
"""

import math
import os
import re
import threading
import time

import bilgi

KLASOR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "raporlar")
# Karışım ekranını denemek için bölge başına gerçek yakıt düzeltmesi (%). "gercek": 26 ve 29.10.2026 kayıtlarındaki değerler.
SENARYOLAR = {
    "gercek": {"ad": "Gerçek kayıt (rölanti zengin, yük fakir)",
               "lpg": {"rolanti": -13, "yuksuz": 16, "hafif": 24, "orta": 40},
               "benzin": {"rolanti": -1, "yuksuz": 2, "hafif": 16, "orta": 27}},
    "normal": {"ad": "Ayarı düzgün",
               "lpg": {"rolanti": 2, "yuksuz": -1, "hafif": 3, "orta": 4},
               "benzin": {"rolanti": 1, "yuksuz": 0, "hafif": 2, "orta": 3}},
    "zengin": {"ad": "Her yerde zengin",
               "lpg": {"rolanti": -22, "yuksuz": -18, "hafif": -16, "orta": -15},
               "benzin": {"rolanti": 1, "yuksuz": 0, "hafif": 2, "orta": 3}},
    "fakir": {"ad": "Her yerde fakir",
              "lpg": {"rolanti": 18, "yuksuz": 22, "hafif": 26, "orta": 30},
              "benzin": {"rolanti": 1, "yuksuz": 0, "hafif": 2, "orta": 3}},
}
# Uzun dönem ham değerler (PID 07), yine kayıtlardan
LTFT_HAM = {"lpg": {"rolanti": -68.0, "yuksuz": -30.0, "hafif": -55.0, "orta": -62.0},
            "benzin": {"rolanti": -37.0, "yuksuz": 0.0, "hafif": 11.0, "orta": 6.0}}
# Sürüş döngüsü: (süre sn, devir, MAP, hız, yük %, bölge). None: bölge dışı geçiş, "kesme": gazdan ayak, yakıt kesik
SURUS = ((14, 700, 28, 0, 8, "rolanti"), (2, 1100, 40, 0, 12, None), (12, 2500, 30, 0, 12, "yuksuz"),
         (2, 1600, 17, 20, 0, "kesme"), (12, 1800, 42, 45, 25, "hafif"), (12, 2300, 62, 60, 45, "orta"),
         (6, 1200, 17, 30, 0, "kesme"))
KAYITLAR = {"hizli": "can_kayit_20261021_183757.csv", "govde": "can_kayit_20261021_191451.csv"}
MOTOR_CF_SINIRI = 15   # motor beyni uzun ISO-TP cevabında en çok bu kadar devam çerçevesi gönderiyor
HIZ_KODU = {"hizli": "S6", "govde": "S2"}


ORNEK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ornek")   # depodaki 30 sn'lik örnek kayıtlar


def _kayit_yukle(hat, en_cok_sn=30.0):
    yol = os.path.join(KLASOR, KAYITLAR[hat])
    if not os.path.exists(yol):
        yol = os.path.join(ORNEK, KAYITLAR[hat])
    cerceveler = []
    if os.path.exists(yol):
        with open(yol, encoding="utf-8") as f:
            next(f)
            for satir in f:
                p = satir.rstrip("\n").split(";")
                if len(p) < 5 or p[2] == "ISARET":
                    continue
                t = float(p[0])
                if t > en_cok_sn:
                    break
                kimlik = int(p[2], 16)
                if kimlik not in bilgi.HAT_IMZASI[hat]:
                    continue   # kayıttaki bozuk okumalar
                cerceveler.append((t, kimlik, bytes.fromhex(p[4])))
    if not cerceveler:   # yapay trafik: her kimlik 10 Hz
        sure = 10.0
        for i, kimlik in enumerate(sorted(bilgi.HAT_IMZASI[hat])):
            t = i * 0.003
            while t < sure:
                cerceveler.append((t, kimlik, bytes([i, int(t * 10) & 0xFF, 0, 0, 0, 0, 0, 0])))
                t += 0.1
        cerceveler.sort()
    sure = cerceveler[-1][0] + 0.01
    return cerceveler, sure


def _dtc_bayt(kod):
    harf = "PCBU".index(kod[0])
    return bytes([(harf << 6) | (int(kod[1]) << 4) | int(kod[2], 16), int(kod[3:5], 16)])


class _Kanal:
    def __init__(self, hat):
        self.hat = hat           # fiziksel olarak takılı olduğu hat (None: hiçbir yere takılı değil)
        self.hiz = "S6"
        self.acik = 0            # 0 kapalı, 1 normal, 2 dinleme, 3 iç döngü
        self.acilis = 0.0
        self.trafik = None
        self.konum = 0
        self.tur_baslangic = 0.0
        self.bekleyen_cf = {}    # adres -> kalan veri (FC bekleniyor)
        self.koruma_verildi = False


class SahteAdaptor:
    def __init__(self, hat1="hizli", hat2="govde", ikinci_mcp=True, eski_yazilim=False, koruma_sn=None,
                 hiz_carpani=1.0, motor_calisiyor=True):
        self.kanallar = [_Kanal(hat1), _Kanal(hat2 if ikinci_mcp else None)]
        self.ikinci_mcp = ikinci_mcp
        self.eski_yazilim = eski_yazilim
        self.koruma_sn = koruma_sn
        self.hiz_carpani = hiz_carpani
        self.oto_fc = 0
        self.cikis = bytearray()
        self.kilit = threading.Lock()
        self.girdi = ""
        self.kapali = False
        self.t0 = time.time()
        self.gonderilen = []     # testler için: araca giden çerçeveler (kanal, kimlik, veri)
        self.lpg = False         # simülatördeki uydurma LPG durumu (bkz. lpg_dugmesi)
        self.motor_calisiyor = motor_calisiyor
        self.silinen = set()     # arıza hafızası silinmiş beyinler (id(modul))
        self.lpg_kimlik = None
        self.senaryo = None      # SENARYOLAR anahtarı: verilirse OBD verileri sürüş döngüsünden üretilir
        self.surus_hizi = 1.0
        self.kopuk = False       # testler: USB kablosu çekilmiş gibi davran
        self.kontak_kapali = False   # testler: hiçbir beyin cevap vermez

    def lpg_dugmesi(self):
        self.lpg = not self.lpg

    def kopar(self):
        self.kopuk = True

    def _kablo(self):
        if self.kopuk:
            raise OSError("cihaz bağlı değil")

    # ---------------------------------------------------------------- seri port arayüzü
    @property
    def in_waiting(self):
        self._kablo()
        self._uret()
        with self.kilit:
            return len(self.cikis)

    def read(self, n=1):
        self._kablo()
        self._uret()
        with self.kilit:
            if not self.cikis:
                veri = b""
            else:
                veri = bytes(self.cikis[:n])
                del self.cikis[:n]
        if not veri:
            time.sleep(0.005)
        return veri

    def write(self, b):
        self._kablo()
        self.girdi += b.decode("ascii", errors="replace")
        while "\r" in self.girdi:
            satir, self.girdi = self.girdi.split("\r", 1)
            self._komut(satir)
        return len(b)

    def reset_input_buffer(self):
        with self.kilit:
            self.cikis.clear()

    def close(self):
        self.kapali = True

    # ---------------------------------------------------------------- yardımcılar
    def _yaz(self, kn, metin):
        with self.kilit:
            self.cikis += (("2" if kn == 1 else "") + metin).encode("ascii")

    def _cerceve(self, kn, kimlik, veri):
        self._yaz(kn, f"T{kimlik:08X}{len(veri)}{veri.hex().upper()}\r")

    def _hat_uyumlu(self, k):
        return k.hat is not None and k.acik in (1, 2) and k.hiz == HIZ_KODU[k.hat]

    def _uret(self):
        simdi = time.time()
        for kn, k in enumerate(self.kanallar):
            if not self._hat_uyumlu(k):
                continue
            if k.trafik is None:
                k.trafik = _kayit_yukle(k.hat)
                k.konum, k.tur_baslangic = 0, simdi
            cerceveler, sure = k.trafik
            gecen = (simdi - k.tur_baslangic) * self.hiz_carpani
            uretilen = 0
            while uretilen < 2000:
                if k.konum >= len(cerceveler):
                    k.konum = 0
                    k.tur_baslangic += sure / self.hiz_carpani
                    gecen = (simdi - k.tur_baslangic) * self.hiz_carpani
                t, kimlik, veri = cerceveler[k.konum]
                if t > gecen:
                    break
                if k.hat == "govde":
                    if self.lpg_kimlik is None:
                        self.lpg_kimlik = min(x[1] for x in cerceveler if len(x[2]) >= 4)
                    if self.lpg and kimlik == self.lpg_kimlik:
                        veri = veri[:-1] + bytes([veri[-1] ^ 0x40])
                self._cerceve(kn, kimlik, veri)
                k.konum += 1
                uretilen += 1
            if (self.koruma_sn and k.acik == 1 and not k.koruma_verildi and simdi - k.acilis > self.koruma_sn):
                k.koruma_verildi = True
                k.acik = 2
                self._yaz(kn, "!K0100\r")

    # ---------------------------------------------------------------- SLCAN komutları
    def _komut(self, satir):
        kn = 0
        if satir.startswith("2"):
            kn, satir = 1, satir[1:]
            if not self.ikinci_mcp:
                with self.kilit:
                    self.cikis += b"\a" if self.eski_yazilim else b"2\a"
                return
        k = self.kanallar[kn]
        tamam = lambda: self._yaz(kn, "\r")
        hata = lambda: self._yaz(kn, "\a")
        if not satir:
            return tamam()
        c = satir[0]
        if c == "S":
            if k.acik or len(satir) != 2 or satir[1] not in "0123456":
                return hata()
            k.hiz = satir
            tamam()
        elif c in "OLl":
            if k.acik:
                return hata()
            k.acik = {"O": 1, "L": 2, "l": 3}[c]
            k.acilis = time.time()
            k.koruma_verildi = False
            k.trafik = None
            tamam()
        elif c == "C":
            k.acik = 0
            tamam()
        elif c == "v":
            self._yaz(kn, "vF407-MCP\r")
        elif c == "V":
            self._yaz(kn, "V1013\r")
        elif c == "Z":
            tamam()
        elif c == "A":
            self.oto_fc = int(satir[1]) if len(satir) == 2 and satir[1] in "012" else self.oto_fc
            tamam()
        elif c == "D":
            canstat = {0: "80", 1: "00", 2: "60", 3: "40"}[k.acik]
            self._yaz(kn, f"D{canstat}{canstat}000000000000000\r")
        elif c == "F":
            self._yaz(kn, "F00\r")
        elif c in "tT":
            if k.acik not in (1, 3):
                return hata()
            ext = c == "T"
            il = 8 if ext else 3
            kimlik = int(satir[1:1 + il], 16)
            dlc = int(satir[1 + il])
            veri = bytes.fromhex(satir[2 + il:2 + il + 2 * dlc])
            self._yaz(kn, "Z\r" if ext else "z\r")
            self.gonderilen.append((kn + 1, kimlik, veri))
            if k.acik == 3:
                self._yaz(kn, satir + "\r")
            elif self._hat_uyumlu(k):
                self._arac(kn, k, kimlik, veri, ext)
        else:
            hata()

    # ---------------------------------------------------------------- araçtaki beyinler
    def _iso_gonder(self, kn, k, adres, cevap):
        rx = 0x18DAF100 | adres
        if len(cevap) <= 7:
            self._cerceve(kn, rx, bytes([len(cevap)]) + cevap)
            return
        self._cerceve(kn, rx, bytes([0x10 | (len(cevap) >> 8), len(cevap) & 0xFF]) + cevap[:6])
        k.bekleyen_cf[adres] = cevap[6:]
        if self.oto_fc and not (self.oto_fc == 2 and k.hat == "hizli" and adres == 0x10):
            self._cf_gonder(kn, k, adres)   # adaptör akış kontrolünü kendisi gönderir (motor beyni 8 baytlık FC'yi yok sayar)

    def _cf_gonder(self, kn, k, adres):
        kalan = k.bekleyen_cf.pop(adres, b"")
        sira = 1
        # Araçtaki motor beyni uzun cevapta 15 devam çerçevesinden sonra duruyor (19.12.2026 ölçümü)
        sinir = MOTOR_CF_SINIRI if (k.hat == "hizli" and adres == 0x10) else None
        while kalan and (sinir is None or sira <= sinir):
            self._cerceve(kn, 0x18DAF100 | adres, bytes([0x20 | (sira & 0xF)]) + kalan[:7])
            kalan, sira = kalan[7:], sira + 1

    def _arac(self, kn, k, kimlik, veri, ext):
        if not ext or not veri or self.kontak_kapali:
            return
        if (kimlik & 0xFFFF00FF) == 0x18DA00F1 and veri[0] == 0x30:     # bilgisayardan akış kontrolü
            adres = (kimlik >> 8) & 0xFF
            if k.hat == "hizli" and adres == 0x10 and len(veri) != 3:
                return                                                 # motor beyni 8 baytlık FC'yi yok sayar
            self._cf_gonder(kn, k, adres)
            return
        pci = veri[0] & 0x0F
        if veri[0] >> 4 != 0:
            return
        istek = veri[1:1 + pci]
        if kimlik == 0x18DB33F1:                                        # yayın (OBD)
            if k.hat == "hizli" and len(veri) == 8 and istek and istek[0] == 0x01 and len(istek) >= 2:
                c = self._obd(istek[1])
                if c is not None:
                    self._iso_gonder(kn, k, 0x10, bytes([0x41, istek[1]]) + c)
            return
        if (kimlik & 0xFFFF00FF) != 0x18DA00F1:
            return
        adres = (kimlik >> 8) & 0xFF
        moduller = bilgi.SON_TARAMA.get(k.hat, {})
        if adres not in moduller:
            return
        if k.hat == "hizli" and adres == 0x10 and len(veri) != pci + 1:
            return                                                     # motor beyni dolgulu isteği yok sayar
        cevap = self._uds(moduller[adres], istek, adres == 0x10 and k.hat == "hizli")
        if cevap:
            self._iso_gonder(kn, k, adres, cevap)

    def _motor_veri(self, p):
        """Motor beyninin uydurma yerel / veri kimlikleri (keşif ve karşılaştırma testleri için)."""
        t = time.time() - self.t0
        devir = int(700 + 25 * math.sin(t * 0.7))
        tablo = {
            "221000": (devir * 4).to_bytes(2, "big"),
            "221002": bytes([0x00, 0x04 if self.lpg else 0x00]),   # uydurma: simülatörde LPG'de değişen şüpheli
            "2101": bytes([devir >> 8, devir & 0xFF, 0x5C, int(128 + 60 * math.sin(t * 2.1)) & 0xFF]),
            "2102": bytes([0x55, 0x10 | (0x04 if self.lpg else 0x00), 0x00, 0x83]),
            "2110": bytes([0x01, 0x02, 0x03]),
            "220100": bytes([0x20, 0x00]),
            "221001": bytes([92 + int(t / 60) % 2]),
        }
        v = tablo.get(bytes(p[:3] if p[0] == 0x22 else p[:2]).hex().upper())
        if v is None:
            return None
        return bytes([p[0] + 0x40]) + bytes(p[1:3] if p[0] == 0x22 else p[1:2]) + v

    def _uds(self, modul, p, motor):
        sid = p[0]
        if motor and sid in (0x21, 0x22) and len(p) >= 2:
            v = self._motor_veri(p)
            if v is not None:
                return v
            if sid == 0x21:
                return bytes([0x7F, 0x21, 0x31])
        if sid == 0x3E:
            return bytes([0x7F, 0x3E, 0x13]) if len(p) == 1 else bytes([0x7E, 0x00])
        if sid == 0x10:
            return bytes([0x50, 0x01, 0x00, 0x32, 0x01, 0xF4]) if len(p) > 1 and p[1] == 0x01 else bytes([0x7F, 0x10, 0x12])
        if sid == 0x22 and len(p) >= 3:
            did = f"{p[1]:02X}{p[2]:02X}"
            deger = modul["kimlik"].get(did)
            if deger is None:
                return bytes([0x7F, 0x22, 0x31])
            if re.fullmatch(r"([0-9A-F]{2} ?)+", deger.strip() + " ") and " " in deger:
                b = bytes.fromhex(deger)
            elif did == "F190":
                b = deger.encode().ljust(17, b" ")
            else:
                b = deger.encode().ljust(11, b" ")
            return bytes([0x62, p[1], p[2]]) + b
        if sid == 0x19 and len(p) >= 2 and p[1] == 0x0A:      # tanıdığı bütün kodlar (simülatörde: kayıtlılar)
            b = bytes([0x59, 0x0A, 0xFF])
            for kod, ftb, durum in modul["dtc"]:
                b += _dtc_bayt(kod) + bytes([ftb, 0x00])
            return b
        if sid == 0x14:
            if motor and self.motor_calisiyor:
                return bytes([0x7F, 0x14, 0x22])
            self.silinen.add(id(modul))
            return bytes([0x54])
        if sid == 0x19 and len(p) >= 2 and p[1] == 0x02:
            maske = p[2] if len(p) >= 3 else 0xFF
            b = bytes([0x59, 0x02, 0xFF])
            for kod, ftb, durum in ([] if id(modul) in self.silinen else modul["dtc"]):
                if durum & maske:
                    b += _dtc_bayt(kod) + bytes([ftb, durum])
            return b
        if sid == 0x01 and motor:
            return bytes([0x7F, 0x01, 0x11])
        return bytes([0x7F, sid, 0x11])

    def _surus(self):
        """Sürüş döngüsündeki an: (devir, MAP, hız, yük, kapalı döngü, gerçek yakıt düzeltmesi, uzun dönem ham, O2 V)"""
        t = (time.time() - self.t0) * self.surus_hizi
        kalan = t % sum(x[0] for x in SURUS)
        for sure, devir, map_, hiz, yuk, bolge in SURUS:
            if kalan < sure:
                break
            kalan -= sure
        if bolge == "kesme":
            return devir, map_, hiz, yuk, False, 0.0, 0.0, 0.0
        yakit = "lpg" if self.lpg else "benzin"
        hedef = SENARYOLAR[self.senaryo][yakit].get(bolge, 0)
        # Dar bant O2 zengin ↔ fakir gidip gelir, beynin düzeltmesi hedef çevresinde testere dişi yapar
        evre = (t * 0.9) % 1
        o2 = 0.72 if evre < 0.5 else 0.1
        duzeltme = hedef + 6 * (1 - 4 * abs(evre - 0.5))
        return devir + 8 * math.sin(t * 2.3), map_, hiz, yuk, True, duzeltme, LTFT_HAM[yakit].get(bolge, 0.0), o2

    def _surus_obd(self, pid):
        devir, map_, hiz, yuk, kapali, stft, ham, o2 = self._surus()
        s8 = lambda v: int(round(v * 128 / 100)) & 0xFF  # noqa: E731
        return {0x03: bytes([0x02 if kapali else 0x04, 0x00]), 0x04: bytes([int(yuk * 255 / 100)]),
                0x06: bytes([s8(-stft)]), 0x07: bytes([s8(ham)]),      # araçtaki gibi 06 ters işaretli
                0x0B: bytes([int(map_)]), 0x0C: int(devir * 4).to_bytes(2, "big"), 0x0D: bytes([int(hiz)]),
                0x14: bytes([int(o2 / 0.005), 0xFF])}.get(pid)

    def _obd(self, pid):
        if self.senaryo and self.motor_calisiyor:
            v = self._surus_obd(pid)
            if v is not None:
                return v
        t = time.time() - self.t0
        devir = 700 + 25 * math.sin(t * 0.7) if self.motor_calisiyor else 0
        stft = 8 * math.sin(t * 2.1)
        o2 = 0.45 + 0.35 * math.sin(t * 2.1 + 1)
        degerler = {
            0x00: bytes.fromhex("BE3EB811"), 0x20: bytes.fromhex("80022001"), 0x40: bytes.fromhex("C0C00000"),
            0x01: bytes([0x00, 0x07, 0xE5, 0x00]), 0x03: bytes([0x02, 0x00]), 0x04: bytes([64]),
            0x05: bytes([132]), 0x06: bytes([int(stft * 128 / 100) & 0xFF]), 0x07: bytes([180]),
            0x0B: bytes([26 + int(2 * math.sin(t))]), 0x0C: int(devir * 4).to_bytes(2, "big"), 0x0D: bytes([0]),
            0x0E: bytes([20]), 0x0F: bytes([83]), 0x11: bytes([220]), 0x13: bytes([0x03]),
            0x14: bytes([int(o2 / 0.005), 0xFF]), 0x15: bytes([129, 0xFF]), 0x1C: bytes([6]),
            0x1F: int(t).to_bytes(2, "big"), 0x21: bytes([0, 0]), 0x2F: bytes([110]), 0x33: bytes([100]),
            0x41: bytes([0, 0x07, 0xE5, 0x00]), 0x42: bytes.fromhex("3520"), 0x49: bytes([38]), 0x4A: bytes([19]),
        }
        return degerler.get(pid)
