"""
Punto Evo CAN arayüzü - yerel web sunucusu.

  python sunucu.py                 # adaptörü (COM23 ya da ilk FTDI) bulup bağlanır, tarayıcıyı açar
  python sunucu.py --port COM23
  python sunucu.py --demo          # araç olmadan: 21.10.2026 kayıtlarıyla simülatör
  python sunucu.py --demo --tek    # simülatör, tek MCP2515 (sadece hızlı hat)

Tarayıcı: http://127.0.0.1:8765
"""

import argparse
import collections
import json
import os
import sys
import threading
import time
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
BURASI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BURASI)

import adaptor as adaptor_mod  # noqa: E402
import bilgi  # noqa: E402
import deney as deney_mod  # noqa: E402
import karisim as karisim_mod  # noqa: E402
import sahte  # noqa: E402
import teshis  # noqa: E402

WEB = os.path.join(BURASI, "web")
RAPOR = os.path.join(os.path.dirname(BURASI), "raporlar")
BEKCI_SN = 3             # USB koptuysa yeniden bağlanma denemesi aralığı


def portlari_listele():
    try:
        import serial.tools.list_ports
    except ImportError:
        return []
    sonuc = []
    for p in serial.tools.list_ports.comports():
        sonuc.append({"port": p.device, "aciklama": p.description, "ftdi": p.vid == 0x0403})
    return sonuc


class Uygulama:
    def __init__(self):
        self.adaptor = None
        self.isciler = {}
        self.olaylar = collections.deque(maxlen=300)
        self.baglanti = {"durum": "yok", "port": None, "demo": False, "surum": "", "mesaj": "Bağlı değil"}
        self.otomatik_teshis = True
        self.kilit = threading.Lock()
        self.kayit_yolu = None
        self.deney = deney_mod.Deney(self, RAPOR)
        self.silmeler = {}               # "hat:adres" -> {"durum", "mesaj", "zaman", ...}
        self.karisim = karisim_mod.Karisim()
        self.senaryo = "gercek"          # simülatör karışım senaryosu
        self.surus_hizi = 1.0            # simülatör sürüş döngüsü hızı (testler için)
        self.son_ayar = None             # (port, demo, tek): USB kopunca aynı ayarla yeniden bağlanmak için
        self.yeniden = False             # bir kez bağlandıysa kopunca yeniden dene; "Bağlantıyı kes" kapatır
        self.bekci = None

    # ---------------------------------------------------------------- olaylar
    def olay(self, mesaj, seviye="bilgi"):
        self.olaylar.append({"zaman": datetime.now().strftime("%H:%M:%S"), "seviye": seviye, "mesaj": mesaj})
        print(f"[{seviye}] {mesaj}")

    # ---------------------------------------------------------------- bağlantı
    def baglan(self, port=None, demo=False, tek=False):
        with self.kilit:
            if self.baglanti["durum"] == "baglaniyor":
                return
            self._kes()
            self.baglanti = {"durum": "baglaniyor", "port": port, "demo": demo, "surum": "", "mesaj": "Bağlanıyor…"}
            self.son_ayar = (port, demo, tek)
        threading.Thread(target=self._baglan, args=(port, demo, tek), daemon=True).start()

    def _baglan(self, port, demo, tek):
        try:
            if demo:
                seri = sahte.SahteAdaptor("hizli", "govde", ikinci_mcp=not tek)
                seri.senaryo, seri.surus_hizi = self.senaryo, self.surus_hizi
                seri.lpg = self.karisim.yakit == "lpg"
                port = "simülatör"
            else:
                import serial
                if not port:
                    adaylar = [p["port"] for p in portlari_listele() if p["ftdi"]]
                    port = "COM23" if "COM23" in adaylar or not adaylar else adaylar[0]
                seri = serial.Serial(port, 1000000, timeout=0.02)
            self.karisim.klasor_ayarla(os.path.join(RAPOR, "simulator") if demo else RAPOR)
            self.baglanti.update(port=port, mesaj=f"{port} açıldı, adaptör tanınıyor…")
            self.olay(f"Bağlanılıyor: {port}")
            a = adaptor_mod.Adaptor(seri, self.olay)
            if not a.baslat():
                a.kapat()
                if self.yeniden:
                    self.baglanti.update(durum="koptu", mesaj="USB bağlantısı yok, yeniden deneniyor…")
                    return
                self.baglanti.update(durum="hata", mesaj="Adaptör cevap vermedi. Discovery'nin USB'si takılı mı, "
                                                         "doğru yazılım yüklü mü?")
                return
            self.adaptor = a
            for no, k in a.kanallar.items():
                if k.var:
                    self.isciler[no] = teshis.TeshisIsci(k, self.olay, self.karisim)
            self.baglanti.update(durum="bagli", surum=a.surum, mesaj="Bağlı")
            self.yeniden = True
            self._bekci_baslat()
            if self.otomatik_teshis:
                for no, k in a.kanallar.items():
                    if k.hat and no in self.isciler:
                        if k.mod_degistir("teshis"):
                            self.isciler[no].tara(False)
        except Exception as e:
            if self.yeniden:     # kablo henüz takılmadı: her denemede olay yazma
                self.baglanti.update(durum="koptu", mesaj="USB bağlantısı yok, yeniden deneniyor… Kabloyu kontrol et.")
                return
            self.baglanti.update(durum="hata", mesaj=f"Bağlantı hatası: {e}")
            self.olay(f"Bağlantı hatası: {e}", "hata")

    def _bekci_baslat(self):
        if not (self.bekci and self.bekci.is_alive()):
            self.bekci = threading.Thread(target=self._bekci_dongu, daemon=True)
            self.bekci.start()

    def _bekci_dongu(self):
        """USB koparsa (iki kez yolda oldu) okuyucu durur: aynı ayarla yeniden bağlanır, karışım verileri korunur."""
        while self.yeniden:
            time.sleep(BEKCI_SN)
            a = self.adaptor
            if self.baglanti["durum"] == "bagli" and a and not a.calisiyor:
                self.olay("USB bağlantısı koptu, yeniden bağlanılıyor", "uyari")
                self.baglanti.update(durum="koptu", mesaj="USB bağlantısı koptu, yeniden bağlanılıyor…")
            if self.yeniden and self.baglanti["durum"] == "koptu":
                self.baglan(*self.son_ayar)

    def _kes(self):
        self.deney.tarama_durdur()
        self.deney.kayit_bitir()
        for w in self.isciler.values():
            w.durdur()
        self.isciler = {}
        if self.adaptor:
            self.adaptor.kapat()
            self.adaptor = None
        self.kayit_yolu = None

    def kes(self):
        self.yeniden = False
        with self.kilit:
            self._kes()
            self.karisim.kapat()
            self.baglanti = {"durum": "yok", "port": None, "demo": False, "surum": "", "mesaj": "Bağlantı kesildi"}
        self.olay("Bağlantı kesildi")

    def hat_yeniden_bul(self):
        a = self.adaptor
        if not a:
            return
        def is_():
            for no, k in a.kanallar.items():
                if k.var:
                    k.hat_bul()
                    if k.hat and self.otomatik_teshis and k.mod_degistir("teshis") and no in self.isciler:
                        self.isciler[no].tara(False)
        threading.Thread(target=is_, daemon=True).start()

    def mod(self, no, mod):
        k = self.adaptor and self.adaptor.kanallar.get(no)
        if k and k.var:
            threading.Thread(target=k.mod_degistir, args=(mod,), daemon=True).start()

    def tara(self, no, tam):
        w = self.isciler.get(no)
        if w:
            w.tara(tam)

    def dtc_sil(self, hat, adres):
        """Kullanıcı onayıyla tek bir beynin arıza hafızasını siler. Motor çalışıyorsa (ya da devir okunamıyorsa) silmez."""
        a = self.adaptor
        kanal = next((k for k in (a.kanallar.values() if a else []) if k.hat == hat), None)
        w = self.isciler.get(kanal.no) if kanal else None
        if not w:
            return "Bu hat bağlı değil"
        if kanal.mod != "teshis":
            return "Kanal teşhis modunda değil"
        hizli = next((k for k in a.kanallar.values() if k.hat == "hizli" and k.mod == "teshis"), None)
        if not hizli or hizli.no not in self.isciler:
            return "Motor durumu okunamıyor (hızlı hat teşhis modunda bağlı değil): güvenlik için silinmedi"
        devir = self.isciler[hizli.no].motor_devri()
        if devir is None:
            return "Motor devri okunamadı: güvenlik için silinmedi"
        if devir > 0:
            return f"Motor çalışıyor ({devir:.0f} d/dk). Motoru durdur, kontağı açık bırak, sonra sil."
        anahtar = f"{hat}:{adres:02X}"
        if self.silmeler.get(anahtar, {}).get("durum") == "siliniyor":
            return "Silme sürüyor"
        self.silmeler[anahtar] = {"durum": "siliniyor", "mesaj": "", "zaman": datetime.now().strftime("%H:%M:%S")}

        def is_():
            ad = bilgi.MODULLER.get((hat, adres), {}).get("ad", f"0x{adres:02X}")
            sonuc = w.dtc_sil(adres)
            bicim = lambda l: ", ".join(f"{k}-{f:02X}" for k, f, _ in l) if l else ("okunamadı" if l is None else "yok")  # noqa: E731
            self.silmeler[anahtar] = {"durum": "bitti", "tamam": sonuc["tamam"], "mesaj": sonuc["mesaj"],
                                      "zaman": datetime.now().strftime("%H:%M:%S")}
            self.olay(f"{ad} (0x{adres:02X}) arıza kodları silme: {sonuc['mesaj']}. Önce: {bicim(sonuc['once'])}. "
                      f"Sonra: {bicim(sonuc['sonra'])}", "bilgi" if sonuc["tamam"] else "uyari")
            os.makedirs(RAPOR, exist_ok=True)
            with open(os.path.join(RAPOR, "dtc_silme.log"), "a", encoding="utf-8") as f:
                f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}  {hat} 0x{adres:02X} {ad}: {sonuc['mesaj']} "
                        f"(cevap {sonuc['cevap']})  önce: {bicim(sonuc['once'])}  sonra: {bicim(sonuc['sonra'])}\n")

        threading.Thread(target=is_, daemon=True).start()
        return None

    def kayit(self, ac):
        if not self.adaptor:
            return
        if ac:
            self.kayit_yolu = self.adaptor.kayit_ac(RAPOR)
            self.olay(f"Kayıt başladı: {self.kayit_yolu}")
        else:
            self.adaptor.kayit_kapat()
            self.olay(f"Kayıt durdu: {self.kayit_yolu}")
            self.kayit_yolu = None

    def deney_islem(self, v):
        d = self.deney
        islem = v.get("islem")
        if islem == "tara":
            return d.tarama_baslat(int(v.get("kanal", 1)), v.get("adimlar") or [])
        if islem == "dur":
            return d.tarama_durdur(int(v["kanal"]) if v.get("kanal") else None)
        if islem == "sifirla":
            return d.sifirla()
        if islem == "goruntu":
            etiket = v.get("etiket") if v.get("etiket") in ("Benzin", "LPG denemesi", "Benzin 2") else "Benzin"
            return d.goruntu_al(etiket)
        if islem == "goruntu_sifirla":
            d.goruntuler = {}
            return None
        if islem == "kayit_baslat":
            return d.kayit_baslat()
        if islem == "kayit_bitir":
            return d.kayit_bitir()
        if islem == "isaret":
            etiket = v.get("etiket")
            if etiket not in ("LPG düğmesi", "Röle attı", "Ötme başladı", "Benzine döndü"):
                etiket = "LPG düğmesi"
            hata = d.isaret(etiket)
            # Simülatörde düğmeye basılmış gibi uydurma LPG durumu değişir (araçta böyle bir şey yok)
            sahte_mi = self.baglanti.get("demo") and self.adaptor and hasattr(self.adaptor.s, "lpg_dugmesi")
            if not hata and etiket == "LPG düğmesi" and sahte_mi:
                self.adaptor.s.lpg_dugmesi()
            return hata
        return "bilinmeyen işlem"

    def karisim_islem(self, v):
        islem = v.get("islem")
        seri = self.adaptor.s if self.adaptor and self.baglanti.get("demo") else None
        if islem == "yakit":
            self.karisim.yakit_sec(v.get("yakit"))
            if seri:
                seri.lpg = self.karisim.yakit == "lpg"
        elif islem == "sifirla":
            self.karisim.sifirla()
        elif islem == "senaryo":
            if v.get("ad") not in sahte.SENARYOLAR:
                return "bilinmeyen senaryo"
            self.senaryo = v["ad"]
            if seri:
                seri.senaryo = self.senaryo
            self.karisim.sifirla()
        else:
            return "bilinmeyen işlem"
        return None

    # ---------------------------------------------------------------- anlık durum
    def _modul_json(self, hat, adres, kaynak):
        bil = bilgi.MODULLER.get((hat, adres), {"ad": f"Bilinmeyen beyin 0x{adres:02X}", "detay": "", "kesinlik": "yeni"})
        dtc = []
        for kod, ftb, durum in kaynak["dtc"] or []:
            seviye, metin = bilgi.uds_durum(durum)
            a = bilgi.kod_aciklama(kod, ftb)
            dtc.append({"kod": f"{kod}-{ftb:02X}", "durum": f"{durum:02X}", "seviye": seviye, "metin": metin, **a})
        sira = {"aktif": 0, "bekleyen": 1, "kayitli": 2, "bilgi": 3}
        dtc.sort(key=lambda d: sira[d["seviye"]])
        alan_ad = {f"{d:04X}": ad for d, ad, _ in bilgi.KIMLIK_ALANLARI}
        return {
            "adres": f"0x{adres:02X}", "ad": bil["ad"], "detay": bil.get("detay", ""), "kesinlik": bil.get("kesinlik", ""),
            "kimlik": [{"alan": alan_ad.get(k, k), "deger": v} for k, v in kaynak["kimlik"].items() if v.strip()],
            "dtc": dtc, "dtc_okunamadi": kaynak["dtc"] is None,
            "ozet": {s: sum(1 for d in dtc if d["seviye"] == s) for s in sira},
            "silme": self.silmeler.get(f"{hat}:{adres:02X}"),
        }

    def anlik(self):
        a = self.adaptor
        kanallar, canli_hat = [], {}
        if a:
            for no, k in a.kanallar.items():
                w = self.isciler.get(no)
                if k.hat:
                    canli_hat[k.hat] = (no, k, w)
                kanallar.append({
                    "no": no, "var": bool(k.var), "hat": k.hat,
                    "hat_ad": bilgi.HATLAR.get(k.hat, {}).get("ad", "—"),
                    "pinler": bilgi.HATLAR.get(k.hat, {}).get("pinler", ""), "mod": k.mod,
                    "hiz": round(k.izleyici.hiz()), "kimlik_sayisi": len(k.izleyici.kimlikler),
                    "toplam": k.izleyici.toplam, "tec": k.durum.get("tec"), "rec": k.durum.get("rec"),
                    "koruma": k.koruma_sayisi, "tarama": w.tarama if w else None,
                })
        hatlar = {}
        for hat, hb in bilgi.HATLAR.items():
            canli = canli_hat.get(hat)
            moduller = []
            if canli and canli[2] and canli[2].moduller:
                for adres, m in sorted(canli[2].moduller.items()):
                    j = self._modul_json(hat, adres, m)
                    j["kaynak"] = "canli"
                    j["zaman"] = datetime.fromtimestamp(m["zaman"]).strftime("%H:%M:%S")
                    moduller.append(j)
            else:
                for adres, m in sorted(bilgi.SON_TARAMA[hat].items()):
                    j = self._modul_json(hat, adres, m)
                    j["kaynak"] = "son_tarama"
                    j["zaman"] = bilgi.SON_TARAMA_TARIHI
                    moduller.append(j)
            hatlar[hat] = {"ad": hb["ad"], "pinler": hb["pinler"], "kbps": hb["kbps"],
                           "canli": bool(canli), "kanal": canli[0] if canli else None,
                           "mod": canli[1].mod if canli else None, "moduller": moduller}
        obd = {"aktif": False, "veriler": [], "yakit": None}
        canli = canli_hat.get("hizli")
        if canli and canli[2]:
            w = canli[2]
            obd["aktif"] = w.obd_aktif
            obd["yakit"] = w.obd_yakit
            for pid in w.obd_destek:
                if pid not in bilgi.OBD_PIDLER:
                    continue
                ad, birim, _, grup, normal = bilgi.OBD_PIDLER[pid]
                v = w.obd.get(pid)
                deger = v["deger"] if v else None
                durum = "yok" if deger is None else ("normal" if not normal or normal[0] <= deger <= normal[1] else "dikkat")
                obd["veriler"].append({"pid": f"{pid:02X}", "ad": ad, "birim": birim, "grup": grup, "deger": deger,
                                       "normal": normal, "durum": durum,
                                       "yas": round(time.time() - v["zaman"], 1) if v else None})
        return {
            "zaman": datetime.now().strftime("%H:%M:%S"), "baglanti": self.baglanti, "kanallar": kanallar,
            "hatlar": hatlar, "bulunamayanlar": bilgi.BULUNAMAYANLAR, "obd": obd,
            "olaylar": list(self.olaylar)[-60:], "kayit": {"acik": bool(self.kayit_yolu), "yol": self.kayit_yolu},
            "son_tarama_tarihi": bilgi.SON_TARAMA_TARIHI,
            "karisim": {**self.karisim.anlik(), "senaryo": self.senaryo,
                        "senaryolar": {k: v["ad"] for k, v in sahte.SENARYOLAR.items()},
                        "yakit_durum": obd["yakit"]},
        }

    def izleyici(self, no):
        k = self.adaptor and self.adaptor.kanallar.get(no)
        if not k:
            return {"satirlar": [], "hat": None}
        satirlar = k.izleyici.tablo()
        gonderen = bilgi.GONDEREN.get(k.hat, {})
        for s in satirlar:
            if s["gonderen"] is not None:
                s["gonderen_ad"] = gonderen.get(s["gonderen"], "")
                s["gonderen"] = f"{s['gonderen']:02X}"
        return {"satirlar": satirlar, "hat": k.hat, "hat_ad": bilgi.HATLAR.get(k.hat, {}).get("ad", "—")}

    def gecmis(self, pid, sn):
        w = None
        for no, k in (self.adaptor.kanallar.items() if self.adaptor else []):
            if k.hat == "hizli":
                w = self.isciler.get(no)
        if not w:
            return []
        simdi = time.time()
        return [[round(t - simdi, 2), v] for t, v in list(w.gecmis.get(pid, [])) if simdi - t <= sn]


UYG = Uygulama()


class Isleyici(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, veri, kod=200):
        b = json.dumps(veri, ensure_ascii=False).encode("utf-8")
        self.send_response(kod)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _dosya(self, yol):
        tip = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml"}
        uz = os.path.splitext(yol)[1]
        tam = os.path.normpath(os.path.join(WEB, yol))
        if not tam.startswith(WEB) or not os.path.isfile(tam):
            self.send_error(404)
            return
        with open(tam, "rb") as f:
            b = f.read()
        self.send_response(200)
        self.send_header("Content-Type", tip.get(uz, "application/octet-stream") + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path in ("/", "/index.html"):
            return self._dosya("index.html")
        if u.path.startswith("/web/"):
            return self._dosya(u.path[5:])
        if u.path == "/api/durum":
            return self._json(UYG.anlik())
        if u.path == "/api/izleyici":
            return self._json(UYG.izleyici(int(q.get("kanal", ["1"])[0])))
        if u.path == "/api/gecmis":
            return self._json(UYG.gecmis(int(q.get("pid", ["0C"])[0], 16), float(q.get("sn", ["120"])[0])))
        if u.path == "/api/portlar":
            return self._json(portlari_listele())
        if u.path == "/api/deney":
            return self._json(UYG.deney.anlik())
        if u.path == "/api/akis":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                while True:
                    self.wfile.write(b"data: " + json.dumps(UYG.anlik(), ensure_ascii=False).encode("utf-8") + b"\n\n")
                    self.wfile.flush()
                    time.sleep(0.5)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                return
        self.send_error(404)

    def do_POST(self):
        u = urlparse(self.path)
        n = int(self.headers.get("Content-Length") or 0)
        try:
            veri = json.loads(self.rfile.read(n) or b"{}")
        except json.JSONDecodeError:
            veri = {}
        if u.path == "/api/baglan":
            UYG.baglan(veri.get("port") or None, bool(veri.get("demo")), bool(veri.get("tek")))
        elif u.path == "/api/kes":
            UYG.kes()
        elif u.path == "/api/hat_bul":
            UYG.hat_yeniden_bul()
        elif u.path == "/api/mod":
            UYG.mod(int(veri.get("kanal", 1)), "teshis" if veri.get("mod") == "teshis" else "dinleme")
        elif u.path == "/api/tara":
            UYG.tara(int(veri.get("kanal", 1)), bool(veri.get("tam")))
        elif u.path == "/api/kayit":
            UYG.kayit(bool(veri.get("ac")))
        elif u.path == "/api/otomatik":
            UYG.otomatik_teshis = bool(veri.get("acik"))
        elif u.path == "/api/dtc_sil":
            try:
                hata = UYG.dtc_sil(veri.get("hat"), int(str(veri.get("adres")), 16))
            except ValueError:
                hata = "geçersiz adres"
            return self._json({"tamam": not hata, "hata": hata or ""})
        elif u.path == "/api/deney":
            hata = UYG.deney_islem(veri)
            return self._json({"tamam": not hata, "hata": hata or ""})
        elif u.path == "/api/karisim":
            hata = UYG.karisim_islem(veri)
            return self._json({"tamam": not hata, "hata": hata or ""})
        else:
            return self.send_error(404)
        self._json({"tamam": True})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port")
    ap.add_argument("--demo", action="store_true", help="araç olmadan simülatörle çalış")
    ap.add_argument("--tek", action="store_true", help="simülatörde tek MCP2515 (sadece hızlı hat)")
    ap.add_argument("--adres", type=int, default=8765, help="web sunucusu portu")
    ap.add_argument("--tarayici-acma", action="store_true")
    a = ap.parse_args()

    sunucu = ThreadingHTTPServer(("127.0.0.1", a.adres), Isleyici)
    sunucu.daemon_threads = True
    url = f"http://127.0.0.1:{a.adres}"
    print(f"Arayüz: {url}  (kapatmak için Ctrl+C)")
    UYG.baglan(a.port, a.demo, a.tek)
    if not a.tarayici_acma:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        sunucu.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        UYG.kes()


if __name__ == "__main__":
    main()
