"""
Fiat Punto Evo 1.4 (2011, benzin + fabrika LPG) için bugüne kadar öğrenilenler: hatlar, beyinler, hata kodu
anlamları, OBD verileri. Kaynak: 21.10.2026 taramaları (raporlar/moduller_*.txt, kimlik_genis.log).
"""

# ---------------------------------------------------------------- hatlar
HATLAR = {
    "hizli": {"ad": "Hızlı CAN (C-CAN)", "pinler": "OBD 6 (H) / 14 (L)", "kbps": 500, "slcan": "S6"},
    "govde": {"ad": "Gövde CAN'i (B-CAN)", "pinler": "OBD 1 (H) / 9 (L)", "kbps": 50, "slcan": "S2"},
}

# Hattı tanımak için o hatta sürekli yayınlanan mesaj kimlikleri (dinleme kayıtlarından)
HAT_IMZASI = {
    "hizli": {0x0810A000, 0x0618A001, 0x0210A006, 0x0628A001, 0x0220A006, 0x0218A006, 0x0030A002,
              0x0A18A001, 0x0A1CA001, 0x0A28A000, 0x0A18A000, 0x0A18A002, 0x0A18A006, 0x0C1CA000,
              0x0C24A000, 0x0C20A000},
    "govde": {0x02214000, 0x04214001, 0x04214002, 0x04214006, 0x04294001, 0x04394000, 0x06214000,
              0x0621400A, 0x0621401A, 0x06254000, 0x06314000, 0x06314003, 0x06314005, 0x06314018,
              0x06354000, 0x063D4000, 0x0A114005, 0x0A194003, 0x0A194005, 0x0A314003, 0x0A394003,
              0x0C014003, 0x0C214003, 0x0C394003, 0x0C7D4018, 0x0E094000, 0x0E094003, 0x0E094005,
              0x0E09400A, 0x0E094018, 0x0E09401A},
}

# Yayın mesajlarının gönderen numarası (kimliğin son baytı). Gövde hattı için kaynak:
# medium.com/@fmntf (Fiat B-CAN: 0x4000 gövde beyni, 0x4005 radyo, 0x4003 gösterge?, 0x4018 park sensörü)
GONDEREN = {
    "hizli": {0x00: "motor beyni?", 0x01: "gövde beyni?", 0x02: "ABS?", 0x06: "direksiyon?"},
    "govde": {0x00: "gövde beyni", 0x01: "?", 0x02: "?", 0x03: "gösterge paneli (muhtemel)", 0x05: "radyo",
              0x06: "?", 0x0A: "?", 0x18: "park sensörü", 0x1A: "? (klima olabilir)"},
}

# ---------------------------------------------------------------- beyinler
# (hat, adres) -> bilgi.  "kesinlik": kesin / yuksek / muhtemel
MODULLER = {
    ("hizli", 0x10): {"ad": "Motor beyni", "detay": "Magneti Marelli IAW 5SF3.M2 (LPG'den habersiz: gaz beyni enjektör hattına araya girer)",
                      "kesinlik": "kesin", "obd": True},
    ("hizli", 0x28): {"ad": "ABS / ESP", "detay": "Fiat 717… parça serisi", "kesinlik": "kesin"},
    ("hizli", 0x30): {"ad": "Direksiyon kolonu", "detay": "elektrikli direksiyon / direksiyon açısı", "kesinlik": "kesin"},
    ("hizli", 0x40): {"ad": "Gövde beyni (Body Computer)", "detay": "iki hat arasında geçit, VIN burada",
                      "kesinlik": "kesin"},
    ("govde", 0x40): {"ad": "Gövde beyni (Body Computer)", "detay": "iki hat arasında geçit, VIN burada",
                      "kesinlik": "kesin"},
    ("govde", 0x60): {"ad": "Radyo", "detay": "hatta radyo mesajları var (gönderen 0x4005)", "kesinlik": "muhtemel"},
    ("govde", 0x98): {"ad": "Klima kontrol paneli", "detay": "parça 735501599 = Punto Evo dijital klima paneli",
                      "kesinlik": "kesin"},
    ("govde", 0xA0): {"ad": "Park sensörü beyni", "detay": "4 eş sensör kodu (C100B–C100E)", "kesinlik": "yuksek"},
    ("govde", 0xC0): {"ad": "Gösterge paneli", "detay": "Continental (A2C…) donanım", "kesinlik": "yuksek"},
}

BEKLENEN_ADRESLER = {"hizli": [0x10, 0x28, 0x30, 0x40], "govde": [0x40, 0x60, 0x98, 0xA0, 0xC0]}

BULUNAMAYANLAR = [
    {"ad": "LPG beyni",
     "not": "Gaz beyni OBD'de cevap veren bir beyin değil. Sıralı LPG beyinleri (Landi, Atiker vb.) "
            "araç ağında görünmez; verileri (gaz basıncı, sıcaklık) kendi teşhis soketinden ve kendi programıyla okunur."},
    {"ad": "Airbag beyni", "not": "Standart sorulara cevap vermedi (farklı soru biçimi ya da güvenlik nedeniyle)."},
]

# UDS kimlik alanları (22 F1xx)
KIMLIK_ALANLARI = [
    (0xF187, "Fiat parça no", "ascii"), (0xF18C, "Seri no", "ascii"), (0xF190, "VIN", "ascii"),
    (0xF192, "Donanım no (tedarikçi)", "ascii"), (0xF194, "Yazılım no (tedarikçi)", "ascii"),
    (0xF195, "Yazılım sürümü", "hex"),
]

# ---------------------------------------------------------------- hata kodları
# ISO 14229 / SAE J2012 arıza tipi baytı (FTB)
ARIZA_TIPI = {
    0x00: "-", 0x11: "şaseye kısa devre", 0x12: "artıya (akü) kısa devre", 0x13: "devre açık",
    0x14: "şaseye kısa ya da devre açık", 0x15: "artıya kısa ya da devre açık", 0x16: "voltaj alt sınırın altında",
    0x17: "voltaj üst sınırın üstünde", 0x1C: "voltaj aralık dışı", 0x1F: "devre aralıklı",
    0x29: "sinyal geçersiz", 0x2F: "sinyal düzensiz", 0x41: "genel sağlama toplamı hatası",
    0x42: "genel bellek hatası", 0x43: "özel bellek hatası", 0x44: "veri belleği hatası",
    0x45: "program belleği hatası", 0x46: "kalibrasyon belleği hatası", 0x47: "bekçi (watchdog) hatası",
    0x48: "denetim yazılımı hatası", 0x49: "iç elektronik arıza", 0x4A: "yanlış parça takılı",
    0x4B: "aşırı sıcaklık", 0x54: "kalibrasyon eksik", 0x62: "sinyal karşılaştırma hatası",
    0x77: "istenen konuma ulaşılamıyor", 0x81: "geçersiz seri veri alındı", 0x82: "sayaç hatası",
    0x86: "geçersiz sinyal", 0x87: "mesaj gelmiyor", 0x88: "hat kapandı (bus off)", 0x96: "parça iç arızası",
}

# Bilinen / çıkarılan kod anlamları. "kaynak": standart / cikarim / fiat (bilinmiyor)
KOD_ANLAMI = {
    "U0001": ("Hızlı CAN hattı haberleşmesi", "standart",
              "Geçmiş kayıt: hat bir an kesildiğinde (ör. kontak ya da akü bağlantısı sırasında) oluşur."),
    "U0405": ("Hız sabitleyiciden geçersiz veri", "standart", ""),
    "P0201": ("Enjektör 1 devresi", "standart", ""), "P0202": ("Enjektör 2 devresi", "standart", ""),
    "P0203": ("Enjektör 3 devresi", "standart", ""), "P0204": ("Enjektör 4 devresi", "standart", ""),
    "B1909": ("Klima: klape motoru konuma gidemiyor (büyük ihtimalle sıcak/soğuk karışım klapesi)", "cikarim",
              "Kalorifer sıcak üflemiyor, iki hortum sıcak şikâyetiyle uyumlu: klape motoru / dişlisi / soketi."),
    "C100B": ("Park sensörü (1)", "cikarim", ""), "C100C": ("Park sensörü (2)", "cikarim", ""),
    "C100D": ("Park sensörü (3)", "cikarim", ""), "C100E": ("Park sensörü (4)", "cikarim", ""),
    "C1002": ("Direksiyon kolonu: Fiat'a özel kod", "fiat", ""),
    "B1053": ("Gövde beyni: Fiat'a özel kod", "fiat", ""), "B10AA": ("Gövde beyni: Fiat'a özel kod", "fiat", ""),
    "B1005": ("Gövde beyni: arka sis lambası devresi", "cikarim",
              "Arıza tipi 13: devre açık (ampul, duy, fiş, kablo ya da şase). Anlamı Fiat forumundaki Multiecuscan okumasından."),
    "U1733": ("Gövde beyni: bir beyinden mesaj gelmiyor (Fiat'a özel)", "fiat", ""),
}


def dtc_kod(b1, b2):
    return f"{'PCBU'[b1 >> 6]}{(b1 >> 4) & 3}{b1 & 0xF:X}{b2 >> 4:X}{b2 & 0xF:X}"


def uds_durum(d):
    """UDS DTC durum baytı -> (seviye, metin). seviye: aktif / kayitli / bekleyen / bilgi"""
    if d & 0x01:
        seviye, metin = "aktif", "şu an hatalı"
    elif d & 0x08:
        seviye, metin = "kayitli", "geçmişte oldu (kayıtlı)"
    elif d & 0x04:
        seviye, metin = "bekleyen", "bekleyen"
    elif d & 0x02:
        seviye, metin = "bekleyen", "bu çalışmada hata verdi"
    else:
        return "bilgi", "test henüz tamamlanmadı (arıza değil)"
    ek = []
    if d & 0x04 and seviye != "bekleyen":
        ek.append("bekleyen")
    if d & 0x80:
        ek.append("uyarı lambası istiyor")
    return seviye, metin + (", " + ", ".join(ek) if ek else "")


def kod_aciklama(kod, ftb):
    ad, kaynak, not_ = KOD_ANLAMI.get(kod, ("", "", ""))
    return {"anlam": ad or "Bu kodun Fiat'a özel anlamı bilinmiyor", "kaynak": kaynak or "bilinmiyor",
            "tip": ARIZA_TIPI.get(ftb, f"tip {ftb:02X}"), "not": not_}


# ---------------------------------------------------------------- OBD (motor beyni, yayın 18DB33F1)
def _s8(x):
    return x - 256 if x > 127 else x


# pid -> (ad, birim, çözücü, grup, (normal alt, normal üst) ya da None)
# Fiat/Marelli: kısa yakıt düzeltme işaretli bayt (x*100/128), avans ham*0,5, uzun düzeltme ve kelebek yorumlanamıyor
OBD_PIDLER = {
    0x04: ("Motor yükü", "%", lambda d: round(d[0] * 100 / 255, 1), "Motor", None),
    0x05: ("Motor suyu", "°C", lambda d: d[0] - 40, "Soğutma", (80, 105)),
    # Bu motor beyni 06'yı işaretli bayt olarak ve TERS verir: O2 fakirken ham değer düşüyor (7.900 örnek, 26 ve 29.10
    # kayıtları). Burada standart anlama çevrilir: + = fakir, beyin yakıt ekliyor; − = zengin, beyin yakıt kısıyor.
    0x06: ("Kısa yakıt düzeltme", "%", lambda d: round(-_s8(d[0]) * 100 / 128, 1), "Yakıt", (-10, 10)),
    # 07 de işaretli bayt, ama bölgeye göre −95'e kadar iniyor: gerçek yüzde olamaz, ölçeği bilinmiyor. Sadece ham izlenir.
    0x07: ("Uzun yakıt düzeltme (ham)", "", lambda d: round(_s8(d[0]) * 100 / 128, 1), "Yakıt", None),
    0x0B: ("Emme basıncı (MAP)", "kPa", lambda d: d[0], "Hava", None),
    0x0C: ("Devir", "dev/dk", lambda d: round((d[0] * 256 + d[1]) / 4), "Motor", (600, 6500)),
    0x0D: ("Hız", "km/s", lambda d: d[0], "Sürüş", None),
    0x0E: ("Ateşleme avansı", "°", lambda d: d[0] * 0.5, "Motor", None),
    0x0F: ("Emme havası", "°C", lambda d: d[0] - 40, "Hava", (-20, 70)),
    0x11: ("Gaz kelebeği (ham)", "%", lambda d: round(d[0] * 100 / 255), "Hava", None),
    0x14: ("Ön O2 sensörü", "V", lambda d: round(d[0] * 0.005, 3), "Emisyon", (0.05, 0.95)),
    0x15: ("Arka O2 sensörü", "V", lambda d: round(d[0] * 0.005, 3), "Emisyon", None),
    0x1F: ("Çalışma süresi", "sn", lambda d: d[0] * 256 + d[1], "Motor", None),
    0x21: ("Arıza lambasıyla gidilen yol", "km", lambda d: d[0] * 256 + d[1], "Motor", None),
    0x2F: ("Benzin seviyesi", "%", lambda d: round(d[0] * 100 / 255), "Yakıt", None),
    0x33: ("Hava basıncı", "kPa", lambda d: d[0], "Hava", None),
    0x42: ("Şarj voltajı", "V", lambda d: round((d[0] * 256 + d[1]) / 1000, 2), "Elektrik", (13.2, 14.8)),
    0x43: ("Mutlak yük", "%", lambda d: round((d[0] * 256 + d[1]) * 100 / 255, 1), "Motor", None),
    0x44: ("İstenen lambda", "", lambda d: round((d[0] * 256 + d[1]) / 32768, 3), "Yakıt", None),
    0x45: ("Bağıl kelebek", "%", lambda d: round(d[0] * 100 / 255), "Hava", None),
    0x46: ("Dış hava", "°C", lambda d: d[0] - 40, "Hava", None),
    0x49: ("Gaz pedalı D", "%", lambda d: round(d[0] * 100 / 255), "Sürüş", None),
    0x4A: ("Gaz pedalı E", "%", lambda d: round(d[0] * 100 / 255), "Sürüş", None),
}

YAKIT_SISTEMI = {0: "-", 1: "açık döngü (ısınma)", 2: "kapalı döngü", 4: "açık döngü (yük / yakıt kesme)",
                 8: "açık döngü (arıza)", 16: "kapalı döngü (O2 arızalı)"}

# ---------------------------------------------------------------- simülatör beyin verileri
# Fiat Punto Evo'da 21.10.2026'da okunan beyinler (seri ve şasi numaraları maskeli). Sadece simülatör (sahte.py)
# kullanır: otomatik testlerde beyinler bu kimlik ve hata kodlarıyla cevap verir. Arayüzde gösterilmez.
SON_TARAMA_TARIHI = "21.10.2026 19:04–19:16"


def _k(**alanlar):
    return {f"{k:04X}" if isinstance(k, int) else k: v for k, v in alanlar.items()}


SON_TARAMA = {
    "hizli": {
        0x10: {"kimlik": {"F187": "51847330", "F18C": "0000000XX", "F190": "", "F194": "2103F55", "F195": "00 00"},
               "dtc": [("U0001", 0x88, 0x08)] + [(k, f, 0x40) for k in ("P0201", "P0202", "P0203", "P0204")
                                                 for f in (0x11, 0x12, 0x13)] + [("U0405", f, 0x40) for f in (0x82, 0x81, 0x62)]},
        0x28: {"kimlik": {"F187": "71753359", "F18C": "00 00 00 00", "F190": "", "F194": "BB 64733", "F195": "09 00"},
               "dtc": [("U0001", 0x88, 0x08)]},
        0x30: {"kimlik": {"F187": "51863959", "F18C": "01 09", "F190": "", "F194": "2611411415A", "F195": "0F 41"},
               "dtc": [("C1002", 0x17, 0x0E)]},
        0x40: {"kimlik": {"F187": "51869926", "F18C": "00000000", "F190": "ZFA19900000123456", "F194": "28223200",
                          "F195": "02 08"},
               "dtc": [("B1053", 0x86, 0x08), ("B10AA", 0x4A, 0x0F), ("U1733", 0x87, 0x0F), ("B1005", 0x13, 0x0F)]},
    },
    "govde": {
        0x40: {"kimlik": {"F187": "51869926", "F18C": "00000000", "F190": "ZFA19900000123456", "F194": "28223200",
                          "F195": "02 08"},
               "dtc": [("B1053", 0x86, 0x08), ("B10AA", 0x4A, 0x0F), ("U1733", 0x87, 0x0F), ("B1005", 0x13, 0x0F)]},
        0x60: {"kimlik": {"F187": "51852796", "F192": "50011270001", "F194": "04000016022", "F195": "01 22"},
               "dtc": []},
        0x98: {"kimlik": {"F187": "735501599", "F192": "MB237110290", "F194": "199FLP_07", "F195": "00 04"},
               "dtc": [("B1909", 0x77, 0x4D)]},
        0xA0: {"kimlik": {"F187": "51840315", "F192": "604.207", "F194": "676.419", "F195": "06 02"},
               "dtc": [(k, f, 0x40) for k in ("C100B", "C100E", "C100C", "C100D") for f in (0x12, 0x14, 0x29)]},
        0xC0: {"kimlik": {"F187": "51838580", "F192": "A2C53331816", "F194": "40331816184", "F195": "00 00"},
               "dtc": [(k, f, 0x40) for k, f in (("B0111", 0x96), ("B0111", 0x2F), ("B0111", 0x1C), ("B0112", 0x96),
                                               ("B0112", 0x2F), ("B0112", 0x1C), ("B0126", 0x54), ("U0001", 0x88),
                                               ("B0101", 0x16), ("B0101", 0x17), ("B0119", 0x43), ("B0121", 0x43),
                                               ("B0122", 0x43), ("B0120", 0x43), ("B0125", 0x43))]},
    },
}

# ---------------------------------------------------------------- derin taramada bulunan veri adreslerinin anlamı
# 22.10.2026 araç verileri ve doğrulamalarla çıkarıldı. kesinlik: kesin (doğrulandı) / muhtemel / tahmin.
# Anahtar: (beyin adresi "10" ya da "*" = hepsi, DID). çöz: veri baytları (başlık hariç) -> (değer metni)
def _u(b):
    return int.from_bytes(b, "big")


def _s(b):
    v = int.from_bytes(b, "big")
    return v - (1 << (8 * len(b))) if v >> (8 * len(b) - 1) else v


# Kaynak: github.com/ryancoxrbc/car-whisperer (aynı motor: Grande Punto 1.4 8V 350A1000, Marelli IAW 5SF9) +
# github.com/P1kachu/talking-with-cars (Fiat 500) + 22.10.2026 kendi ölçümlerimiz. "kesin" = kaynak ve bizim
# ölçüm birbirini tutuyor; "muhtemel" = kaynakta var, bizde çelişki yok; "tahmin" = sadece davranıştan.
DID_ANLAM = {
    ("*", "1004"): ("Besleme / akü voltajı", lambda b: f"{_u(b) / 1000:.2f} V" if _u(b) >= 1000 else f"{_u(b) / 10:.1f} V",
                    "kesin"),
    ("*", "2001"): ("Kilometre (son arıza kaydı anı)", lambda b: f"{_u(b) / 10:,.0f} km".replace(",", "."), "kesin"),
    ("*", "1008"): ("Çalışma süresi sayacı", lambda b: f"{_u(b):,} dk".replace(",", "."), "muhtemel"),
    ("*", "2008"): ("Son arıza kaydı anındaki çalışma süresi (1008'in kopyası)", lambda b: f"{_u(b):,} dk".replace(",", "."),
                    "muhtemel"),
    ("*", "200B"): ("Arıza kaydındaki zaman bilgisi", None, "tahmin"),
    ("*", "200A"): ("Kontak açma sayacı (?)", lambda b: f"{_u(b):,}".replace(",", "."), "tahmin"),
    ("98", "0271"): ("Besleme voltajı", lambda b: f"{_u(b) / 1000:.2f} V", "muhtemel"),
    # motor beyni (0x10)
    ("10", "1000"): ("Motor devri", lambda b: f"{_u(b) / 4:.0f} d/dk", "kesin"),
    ("10", "186B"): ("Rölanti devri hedefi (klimada yükselir)", lambda b: f"{_u(b) / 4:.0f} d/dk", "kesin"),
    ("10", "1003"): ("Motor suyu sıcaklığı", lambda b: f"{_u(b) - 40} °C", "muhtemel"),
    ("10", "1009"): ("Motor çalıştığından beri geçen süre (~15 sn'de +1)", lambda b: str(_u(b)), "muhtemel"),
    ("10", "1956"): ("Hava basıncı (rakım)", lambda b: f"{_u(b)} mbar", "kesin"),
    ("10", "181F"): ("Emme manifoldu basıncı", lambda b: f"{_u(b)} mbar", "muhtemel"),
    ("10", "197D"): ("Akü voltajı", lambda b: f"{_u(b) / 10:.1f} V", "kesin"),
    ("10", "197E"): ("Akü voltajı", lambda b: f"{_u(b) / 10:.1f} V", "kesin"),
    ("10", "1898"): ("Oksijen sensörü voltajı", lambda b: f"{_u(b)} mV", "muhtemel"),
    ("10", "189A"): ("Oksijen sensörü voltajı", lambda b: f"{_u(b)} mV", "muhtemel"),
    ("10", "1875"): ("Karışım durum bayrağı (02/08 arası değişir)", lambda b: b.hex().upper(), "muhtemel"),
    ("10", "1876"): ("Karışım durum bayrağı (02/08 arası değişir)", lambda b: b.hex().upper(), "muhtemel"),
    ("10", "1804"): ("Durum bayrakları (klima isteğiyle değişir)", lambda b: b.hex().upper(), "muhtemel"),
    ("10", "1805"): ("Durum bayrakları (klima isteğiyle değişir)", lambda b: b.hex().upper(), "muhtemel"),
    ("10", "1931"): ("Durum bayrakları (klima isteğiyle değişir)", lambda b: b.hex(" ").upper(), "muhtemel"),
    ("10", "1811"): ("Ateşleme avansı (?)", lambda b: str(_s(b)), "tahmin"),
    ("10", "1812"): ("Ateşleme avansı (?)", lambda b: str(_s(b)), "tahmin"),
    ("10", "1824"): ("Rölanti tork / hava düzeltmesi (işaretli)", lambda b: str(_s(b)), "tahmin"),
    ("10", "18BC"): ("Rölanti tork / hava düzeltmesi (işaretli)", lambda b: str(_s(b)), "tahmin"),
    ("10", "1802"): ("Yük / tork (?)", lambda b: str(_u(b)), "tahmin"),
    ("10", "1862"): ("Yük / tork (?)", lambda b: str(_u(b)), "tahmin"),
    ("10", "1863"): ("Yük / tork (?)", lambda b: str(_u(b)), "tahmin"),
    ("10", "1937"): ("Yükle artan değer", lambda b: str(_u(b)), "muhtemel"),
    ("10", "1938"): ("Yükle artan değer", lambda b: str(_u(b)), "muhtemel"),
    ("10", "1942"): ("Yükle ilgili, enjeksiyon süresi olabilir", lambda b: str(_u(b)), "tahmin"),
    ("10", "192F"): ("Yükle artan değer", lambda b: str(_u(b)), "muhtemel"),
    ("10", "1865"): ("Yük artınca düşen değer (rölanti devri DEĞİL)", lambda b: str(_u(b)), "muhtemel"),
    ("10", "1934"): ("Isındıkça düşen değer", lambda b: str(_u(b)), "muhtemel"),
    ("10", "1935"): ("Isınmayla değişen değer (su sıcaklığı DEĞİL, o 1003)", lambda b: str(_u(b)), "muhtemel"),
    ("10", "1936"): ("Isındıkça artan değer", lambda b: str(_u(b)), "muhtemel"),
    ("10", "194F"): ("Zamanla yavaşça artan değer", lambda b: str(_u(b)), "muhtemel"),
    ("10", "1966"): ("Sabit tablo noktası", lambda b: str(_u(b)), "muhtemel"),
    ("10", "18A0"): ("Silindir başına düzeltme (?) ~1000 civarı", lambda b: f"{_u(b) / 1000:.3f}", "tahmin"),
    ("10", "18A2"): ("Silindir başına düzeltme (?) ~1000 civarı", lambda b: f"{_u(b) / 1000:.3f}", "tahmin"),
    ("10", "18A3"): ("Silindir başına düzeltme (?) ~1000 civarı", lambda b: f"{_u(b) / 1000:.3f}", "tahmin"),
    ("10", "18A4"): ("Silindir başına düzeltme (?) ~1000 civarı", lambda b: f"{_u(b) / 1000:.3f}", "tahmin"),
    ("10", "1891"): ("Silindir başına dalgalanan değer (?)", lambda b: str(_u(b)), "tahmin"),
    ("10", "1892"): ("Silindir başına dalgalanan değer (?)", lambda b: str(_u(b)), "tahmin"),
    ("10", "1893"): ("Silindir başına dalgalanan değer (?)", lambda b: str(_u(b)), "tahmin"),
    ("10", "1894"): ("Silindir başına dalgalanan değer (?)", lambda b: str(_u(b)), "tahmin"),
    ("10", "1002"): ("Bilinmiyor (rölantide 0; LPG denemesinde de değişmedi)", lambda b: b.hex(" ").upper(), "muhtemel"),
    ("10", "F40C"): ("OBD yansıması — kullanılmıyor (hep 0)", lambda b: b.hex(" ").upper(), "kesin"),
    ("*", "F186"): ("Aktif teşhis oturumu", lambda b: {1: "normal (01)", 3: "genişletilmiş (03)"}.get(b[0], b.hex())
                    if b else "", "kesin"),
    ("*", "F196"): ("Beyin adı", None, "kesin"),
}
for _d in ("1967", "1968", "1969", "196A", "196B"):
    DID_ANLAM[("10", _d)] = DID_ANLAM[("10", "1966")]
for _did, _ad, _bicim in KIMLIK_ALANLARI:
    DID_ANLAM[("*", f"{_did:04X}")] = (_ad, None, "kesin")


def did_anlam(adres, did, veri_hex):
    """Derin tarama sonucu bir veri adresi için (anlam, çözülmüş değer, kesinlik). Bilinmiyorsa anlam boş."""
    try:
        b = bytes.fromhex(veri_hex)[3:]          # 62 xx xx / 61 xx başlığı
        if did.startswith("21"):
            b = bytes.fromhex(veri_hex)[2:]
    except ValueError:
        return "", "", ""
    kayit = DID_ANLAM.get((adres, did)) or DID_ANLAM.get(("*", did))
    if kayit:
        ad, coz, kesinlik = kayit
        if coz is None:
            yazi = "".join(chr(x) for x in b if 32 <= x < 127).strip()
            return ad, yazi if len(yazi) >= len(b) * 0.6 else b.hex(" ").upper(), kesinlik
        try:
            return ad, coz(b), kesinlik
        except Exception:
            return ad, b.hex(" ").upper(), kesinlik
    if did.startswith("F1"):
        return "Kimlik / yazılım bilgisi", "", "kesin"
    sayi = str(_u(b)) if 1 <= len(b) <= 2 else ""
    return "", sayi, ""
