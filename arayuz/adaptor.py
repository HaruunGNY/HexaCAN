"""
STM32 + MCP2515 SLCAN adaptörü (1 ya da 2 kanal) ile konuşma katmanı.

- Okuyucu iş parçacığı seri akışı satırlara böler: çerçeveler kanalın izleyicisine ve bekleyen ISO-TP isteklerine,
  komut cevapları kanalın cevap kuyruğuna, koruma olayları (!K) olay günlüğüne gider.
- Kanal 2'nin bütün satırları '2' ile başlar (bkz. STM32 slcan_mcp.c).
- Komutlar adaptör kilidiyle sırayla gönderilir; her komutun cevabı kendi kanalının kuyruğundan alınır.
"""

import collections
import os
import queue
import threading
import time
from datetime import datetime

import bilgi

TESTER = 0xF1


class Izleyici:
    """Bir hattaki bütün mesaj kimliklerinin özeti (CAN izleyici)."""

    def __init__(self):
        self.kilit = threading.Lock()
        self.sifirla()

    def sifirla(self):
        with getattr(self, "kilit", threading.Lock()):
            self.kimlikler = {}
            self.toplam = 0
            self.zaman_pencere = collections.deque()

    def ekle(self, kimlik, ext, veri, t):
        with self.kilit:
            self.toplam += 1
            self.zaman_pencere.append(t)
            while self.zaman_pencere and t - self.zaman_pencere[0] > 2:
                self.zaman_pencere.popleft()
            k = self.kimlikler.get((kimlik, ext))
            if k is None:
                k = self.kimlikler[(kimlik, ext)] = {"adet": 0, "ilk": t, "veri": b"", "degisim": [0.0] * 8,
                                                      "zamanlar": collections.deque(maxlen=400)}
            if k["veri"]:
                for i in range(min(len(veri), len(k["veri"]))):
                    if veri[i] != k["veri"][i]:
                        k["degisim"][i] = t
            k["adet"] += 1
            k["veri"] = veri
            k["son"] = t
            k["zamanlar"].append(t)

    def hiz(self):
        with self.kilit:
            if len(self.zaman_pencere) < 2:
                return 0.0
            sure = max(self.zaman_pencere[-1] - self.zaman_pencere[0], 0.5)
            return len(self.zaman_pencere) / sure

    def tablo(self, simdi=None):
        simdi = simdi or time.time()
        with self.kilit:
            satirlar = []
            for (kimlik, ext), k in sorted(self.kimlikler.items()):
                # Frekans: en az 2 sn'lik pencereden (USB çerçeveleri toplu getirdiği için kısa pencere yanıltır)
                z = k["zamanlar"]
                periyot = (z[-1] - z[0]) / (len(z) - 1) if len(z) > 1 and z[-1] - z[0] >= 2 else None
                satirlar.append({
                    "kimlik": f"{kimlik:08X}" if ext else f"{kimlik:03X}", "ext": ext, "adet": k["adet"],
                    "hz": round(1 / periyot, 1) if periyot else None, "veri": k["veri"].hex(" ").upper(),
                    "yeni": [simdi - d < 1.0 for d in k["degisim"][:len(k["veri"])]],
                    "yas": round(simdi - k["son"], 1), "gonderen": kimlik & 0xFF if ext else None,
                })
            return satirlar

    def kimlik_kumesi(self):
        with self.kilit:
            return {(k, e): v["adet"] for (k, e), v in self.kimlikler.items()}


class Kanal:
    def __init__(self, adaptor, no):
        self.adaptor = adaptor
        self.no = no
        self.on_ek = "" if no == 1 else "2"
        self.var = None          # None: henüz bakılmadı, False: yok (ikinci MCP2515 takılı değil / eski yazılım)
        self.hat = None          # "hizli" / "govde" / None
        self.mod = "kapali"      # kapali / dinleme / teshis
        self.izleyici = Izleyici()
        self.cevaplar = queue.Queue()
        self.dinleyiciler = []   # [(süzgeç, kuyruk)]
        self.dinleyici_kilit = threading.Lock()
        self.istek_kilit = threading.Lock()   # aynı kanalda aynı anda tek ISO-TP isteği (cevaplar karışmasın)
        self.durum = {}          # D komutu: TEC, REC, EFLG...
        self.koruma_sayisi = 0
        self.son_hata = ""

    # ---------------------------------------------------------------- komutlar
    def komut(self, k, bekle=0.6):
        return self.adaptor.komut(self, k, bekle)

    def hat_bul(self, sure=1.2):
        """Önce 500k (hızlı hat), sonra 50k (gövde hattı) dinleme modunda dener; hatta sürekli yayınlanan
        kimliklerden hangisi olduğunu anlar. Dinleme modunda hatta hiçbir şey gönderilmez."""
        self.mod = "kapali"   # bu sırada teşhis işçisi istek göndermesin
        for hat in ("hizli", "govde"):
            self.komut("C")
            if self.komut(bilgi.HATLAR[hat]["slcan"]) != "":
                continue
            self.izleyici.sifirla()
            if self.komut("L") != "":
                self.son_hata = "dinleme modu açılamadı (MCP2515 bağlantısı?)"
                continue
            time.sleep(sure)
            kume = self.izleyici.kimlik_kumesi()
            imza = sum(1 for (k, e) in kume if e and k in bilgi.HAT_IMZASI[hat])
            tekrarli = sum(1 for n in kume.values() if n >= 3)
            if imza >= 3 or tekrarli >= 5:
                self.hat = hat
                self.mod = "dinleme"
                self.adaptor.olay(f"Kanal {self.no}: {bilgi.HATLAR[hat]['ad']} bulundu "
                                  f"({len(kume)} kimlik, imza eşleşmesi {imza})")
                return hat
        self.komut("C")
        self.hat = None
        self.mod = "kapali"
        self.adaptor.olay(f"Kanal {self.no}: hiçbir hatta trafik yok (kablo takılı değil ya da kontak kapalı)")
        return None

    def mod_degistir(self, mod):
        if self.hat is None:
            return False
        self.komut("C")
        self.komut(bilgi.HATLAR[self.hat]["slcan"])
        if mod == "teshis":
            self.komut("A1")   # akış kontrolünü adaptör göndersin
            if self.komut("O") != "":
                self.adaptor.olay(f"Kanal {self.no}: normal moda geçilemedi", "hata")
                self.komut("L")
                self.mod = "dinleme"
                return False
        else:
            self.komut("L")
        self.mod = mod
        self.adaptor.olay(f"Kanal {self.no}: {'teşhis (normal mod, korumalı)' if mod == 'teshis' else 'sadece dinleme'}")
        return True

    def durum_oku(self):
        d = self.komut("D", 0.4)
        if d and d.startswith("D") and len(d) >= 11:
            try:
                self.durum = {"canstat": d[1:3], "eflg": int(d[5:7], 16), "tec": int(d[7:9], 16),
                              "rec": int(d[9:11], 16)}
            except ValueError:
                pass
        return self.durum

    # ---------------------------------------------------------------- ISO-TP
    def gonder(self, kimlik, veri, ext=True):
        satir = (f"T{kimlik:08X}" if ext else f"t{kimlik:03X}") + f"{len(veri)}{bytes(veri).hex().upper()}"
        return self.komut(satir, 0.3) in ("Z", "z")

    def istek(self, tx, rx, istek, bekle=0.5, tek_cevap=True, dolgu=False):
        """Tek çerçevelik isteği gönderir; rx kimliğinden (rx=None: herhangi bir 18DAF1xx) gelen ISO-TP cevaplarını
        toplar. Dönüş: {kaynak_adres: [bytes, ...]}"""
        if self.mod != "teshis":
            return {}
        with self.istek_kilit:
            return self._istek(tx, rx, istek, bekle, tek_cevap, dolgu)

    def _istek(self, tx, rx, istek, bekle, tek_cevap, dolgu):
        b = bytes.fromhex(istek)
        veri = bytes([len(b)]) + b
        if dolgu:
            veri += bytes(8 - len(veri))
        kuyruk = queue.Queue()
        suzgec = (lambda k: k == rx) if rx is not None else (lambda k: (k & 0xFFFFFF00) == 0x18DAF100)
        with self.dinleyici_kilit:
            self.dinleyiciler.append((suzgec, kuyruk))
        sonuc, yarim = {}, {}
        try:
            if not self.gonder(tx, veri):
                return {}
            bitis = time.time() + bekle
            while time.time() < bitis:
                try:
                    kimlik, d = kuyruk.get(timeout=max(0.005, bitis - time.time()))
                except queue.Empty:
                    break
                if not d:
                    continue
                kaynak = kimlik & 0xFF
                tip = d[0] >> 4
                if tip == 0:
                    m = bytearray(d[1:1 + (d[0] & 0x0F)])
                elif tip == 1:
                    yarim[kaynak] = [((d[0] & 0x0F) << 8) | d[1], bytearray(d[2:])]
                    if not self.adaptor.oto_fc:
                        self.gonder(0x18DA0000 | kaynak << 8 | TESTER, bytes([0x30, 0, 0]))
                    bitis = max(bitis, time.time() + 1.0)
                    continue
                elif tip == 2 and kaynak in yarim:
                    uz, m = yarim[kaynak]
                    m.extend(d[1:])
                    if len(m) < uz:
                        continue
                    del m[uz:]
                    del yarim[kaynak]
                else:
                    continue
                if len(m) >= 3 and m[0] == 0x7F and m[2] == 0x78:   # cevap bekleniyor
                    bitis = max(bitis, time.time() + 2.0)
                    continue
                sonuc.setdefault(kaynak, []).append(bytes(m))
                if tek_cevap:
                    break
        finally:
            with self.dinleyici_kilit:
                self.dinleyiciler = [x for x in self.dinleyiciler if x[1] is not kuyruk]
        return sonuc

    def cerceve_geldi(self, kimlik, ext, veri, t):
        self.izleyici.ekle(kimlik, ext, veri, t)
        if ext:
            with self.dinleyici_kilit:
                for suzgec, kuyruk in self.dinleyiciler:
                    if suzgec(kimlik):
                        kuyruk.put((kimlik, veri))


class Adaptor:
    def __init__(self, seri, olay_cb=None):
        self.s = seri
        self.olay_cb = olay_cb or (lambda m, s: None)
        self.kilit = threading.Lock()
        self.kanallar = {1: Kanal(self, 1), 2: Kanal(self, 2)}
        self.calisiyor = True
        self.surum = ""
        self.oto_fc = False
        self.kayit = None
        self.kayit_kilit = threading.Lock()
        self.yakala = None       # deney kaydı: her çerçeve için çağrılır (kanal_no, hat, kimlik, veri, t)
        self.son_veri = time.time()
        self.okuyucu = threading.Thread(target=self._oku, daemon=True)
        self.okuyucu.start()

    def olay(self, mesaj, seviye="bilgi"):
        self.olay_cb(mesaj, seviye)

    # ---------------------------------------------------------------- seri akış
    def _oku(self):
        tampon = ""
        while self.calisiyor:
            try:
                n = self.s.in_waiting
                gelen = self.s.read(n or 1)
            except Exception as e:  # kablo çekildi vb.
                self.olay(f"Seri bağlantı koptu: {e}", "hata")
                self.calisiyor = False
                break
            if not gelen:
                continue
            self.son_veri = time.time()
            for ch in gelen.decode("ascii", errors="replace"):
                if ch == "\a":
                    self._satir(tampon + "\a")
                    tampon = ""
                elif ch == "\r":
                    self._satir(tampon)
                    tampon = ""
                elif ch != "\n":
                    tampon += ch

    def _satir(self, x):
        kanal = self.kanallar[1]
        if x.startswith("2"):
            kanal = self.kanallar[2]
            x = x[1:]
        t = time.time()
        if x[:1] in ("t", "T", "r", "R"):
            ext = x[0] in "TR"
            il = 8 if ext else 3
            try:
                kimlik = int(x[1:1 + il], 16)
                dlc = int(x[1 + il], 16)
                veri = b"" if x[0] in "rR" else bytes.fromhex(x[2 + il:2 + il + 2 * dlc])
            except (ValueError, IndexError):
                return
            kanal.cerceve_geldi(kimlik, ext, veri, t)
            yakala = self.yakala
            if yakala:
                yakala(kanal.no, kanal.hat, kimlik, veri, t)
            if self.kayit:
                with self.kayit_kilit:
                    if self.kayit:
                        self.kayit.write(f"{t:.4f};{kanal.no};{kanal.hat or ''};"
                                         f"{kimlik:08X};{len(veri)};{veri.hex(' ').upper()}\n")
        elif x.startswith("!K"):
            kanal.koruma_sayisi += 1
            kanal.mod = "dinleme"
            self.olay(f"Kanal {kanal.no} ({bilgi.HATLAR.get(kanal.hat, {}).get('ad', '?')}): KORUMA devreye girdi "
                      f"(REC {x[2:4]}, TEC {x[4:6]}). Hatta hata görüldü, adaptör kendiliğinden dinlemeye döndü.", "hata")
        else:
            kanal.cevaplar.put(x)

    def komut(self, kanal, k, bekle=0.6):
        with self.kilit:
            while not kanal.cevaplar.empty():
                kanal.cevaplar.get_nowait()
            self.s.write((kanal.on_ek + k + "\r").encode("ascii"))
            try:
                return kanal.cevaplar.get(timeout=bekle)
            except queue.Empty:
                return None

    # ---------------------------------------------------------------- yüksek düzey
    def baslat(self):
        """Adaptörü tanır, kanalları bulur ve her kanalda hattı tespit eder."""
        k1 = self.kanallar[1]
        k1.komut("C")
        self.surum = k1.komut("v") or ""
        if "MCP" not in self.surum:
            self.olay(f"Adaptör cevap vermedi ya da tanınmadı ({self.surum!r})", "hata")
            k1.var = False
            return False
        k1.var = True
        k1.komut("Z0")
        self.oto_fc = k1.komut("A1") == ""
        k2 = self.kanallar[2]
        cevap = k2.komut("v", 0.4)
        k2.var = bool(cevap and "MCP" in cevap)
        self.olay(f"Adaptör: {self.surum}, ikinci kanal {'VAR' if k2.var else 'yok (tek MCP2515 ya da eski yazılım)'}")
        for k in (k1, k2):
            if k.var:
                k.hat_bul()
        # İki kanal aynı hatta takılıysa uyar
        if k1.hat and k1.hat == k2.hat:
            self.olay("İki kanal da aynı hatta takılı görünüyor: birini diğer pin çiftine al.", "uyari")
        return True

    def kayit_ac(self, klasor):
        os.makedirs(klasor, exist_ok=True)
        yol = os.path.join(klasor, f"arayuz_kayit_{datetime.now():%Y%m%d_%H%M%S}.csv")
        with self.kayit_kilit:
            self.kayit = open(yol, "w", encoding="utf-8")
            self.kayit.write("zaman;kanal;hat;kimlik;uzunluk;veri\n")
        return yol

    def isaret_yaz(self, t, etiket):
        """Kayıt dosyasına işaret satırı (ör. LPG düğmesine basıldı) yazar."""
        with self.kayit_kilit:
            if self.kayit:
                self.kayit.write(f"{t:.4f};0;;ISARET;0;{etiket}\n")

    def kayit_kapat(self):
        with self.kayit_kilit:
            if self.kayit:
                self.kayit.close()
                self.kayit = None

    def kapat(self):
        for k in self.kanallar.values():
            if k.var:
                try:
                    k.komut("C", 0.3)   # ayar modu: hatta hiçbir şey gönderilmez
                except Exception:
                    pass
        self.kayit_kapat()
        self.calisiyor = False
        try:
            self.s.close()
        except Exception:
            pass
