<p align="center">
  <img src="docs/img/logo.png" width="96" alt="HexaCAN">
</p>

<h1 align="center">HexaCAN</h1>

<p align="center">
  Açık kaynak araç teşhis sistemi: STM32 tabanlı çift hat CAN adaptörü ve onun için masaüstü web arayüzü.<br>
  <em>Open-source vehicle diagnostics system: a dual-bus CAN adapter on STM32 and a desktop web interface for it.</em>
</p>

<p align="center">
  <a href="#türkçe">Türkçe</a> &nbsp;·&nbsp; <a href="#english">English</a>
</p>

<p align="center">
  <img src="docs/img/arayuz_genel.png" width="860" alt="HexaCAN masaüstü arayüzü: iki CAN hattı, beyinler ve hata kodları">
</p>

---

## Türkçe

### Genel bakış

HexaCAN, aracın OBD-II soketindeki iki CAN hattını aynı anda okur: motor, ABS, direksiyon ve gövde beyninin
bulunduğu hızlı hat ile gösterge, klima, radyo ve park sensörünün bulunduğu gövde hattı.

| Parça | Klasör | Çalıştığı yer | Ne yapar |
|---|---|---|---|
| **Adaptör yazılımı** | [`firmware/`](firmware) | STM32F407 Discovery + 2 × MCP2515 | Kartı **aynı anda iki kanallı** bir USB CAN adaptörüne çevirir (500 kbit/s hızlı CAN, 50 kbit/s gövde CAN'i). Tek seri portta SLCAN konuşur. Sadece dinleme ve korumalı gönderme modu. |
| **Masaüstü web arayüzü** | [`arayuz/`](arayuz) | Windows / Linux'ta Python 3, herhangi bir tarayıcı | Adaptörle konuşur: iki hattın canlı trafiği, UDS ile beyin keşfi ve hata kodları, canlı motor verileri, yakıt karışımı analizi, CAN izleyici, işaretli kayıt. Simülatörü sayesinde donanımsız da çalışır. |
| **Komut satırı araçları** | [`araclar/`](araclar) | Python 3 | Derin beyin taraması, pasif hat kaydı, uzun sürüş kayıtları (CSV). |

```
 Tarayıcı ◄─HTTP─► arayuz/sunucu.py ◄─USB seri, SLCAN 1 Mbaud─► STM32F407         OBD-II soketi
                   (Python)                                    ├─SPI─► MCP2515 ─► hızlı CAN 500 kbit/s (pin 6/14)
                                                               └─SPI─► MCP2515 ─► gövde CAN  50 kbit/s (pin 1/9)
```

Masaüstü arayüzü ve araçlar HexaCAN adaptörüyle ya da donanımsız demo modunda çalışır.

### Hızlı başlangıç

**Donanımsız (demo)**

```bash
pip install -r requirements.txt
python arayuz/sunucu.py --demo
```

Tarayıcı http://127.0.0.1:8765 adresinde simülatörle açılır: iki hatta kayıtlı trafik oynatılır, beyinler teşhis
sorularına cevap verir.

**Adaptörle**

1. Adaptör yazılımını derleyip yükle (bağlantı şeması ve adımlar: [`firmware/README.md`](firmware/README.md)).
2. Adaptörü USB ile bilgisayara, OBD fişiyle araca bağla, kontağı aç.
3. `python arayuz/sunucu.py` çalıştır (Windows'ta `arayuz.bat`). Seri port otomatik bulunur (ilk FTDI cihazı) ya da
   `--port COM5` ile verilir.

Seçenekler: `--demo`, `--tek` (simülatörde tek kanal), `--adres 8765` (web portu), `--tarayici-acma` (tarayıcıyı
açma).

### Masaüstü arayüzü

| | |
|---|---|
| <img src="docs/img/arayuz_beyinler.png" alt="Beyinler ve hata kodları"> | <img src="docs/img/arayuz_karisim.png" alt="Karışım ekranı"> |
| **Beyinler:** iki hatta bulunan bütün beyinler; parça ve yazılım numaraları, UDS hata kodları, arıza tipi ve durumu. | **Karışım:** kısa yakıt düzeltmesi, O2 sensörü ve yük bölgelerine göre zengin / fakir hükmü; benzin ve LPG yan yana. LPG ayarı için. |
| <img src="docs/img/arayuz_canli.png" alt="Canlı motor verileri"> | <img src="docs/img/arayuz_izleyici.png" alt="CAN izleyici"> |
| **Canlı veri:** normal aralıklarıyla motor değerleri ve grafikler. | **CAN izleyici:** her hattaki bütün mesajlar, sıklık, değişen baytlar renkli, kimliğe göre süzme. |

Diğer sekmeler: **Genel** (adaptör, hat durumu, öne çıkan arızalar), **LPG / Keşif** (işaretli kayıt, önce / sonra
karşılaştırması, derin tarama sonuçları), **Olaylar** (olay günlüğü). Bir sekmeyi doğrudan açmak için
`?sekme=<ad>`, ör. http://127.0.0.1:8765/?sekme=karisim.

### Komut satırı araçları

Bütün araçlar `raporlar/` klasörüne CSV / JSON yazar (otomatik oluşur, git'e girmez) ve Ctrl+C ile durur.

| Komut | Ne yapar |
|---|---|
| `python araclar/derin_tara.py` | İki hatta derin tarama: bütün teşhis adresleri, yayın soruları, 11 bit kimlikler, her beynin hata kodları ve veri adresleri. Kaldığı yerden devam eder. `--demo`, `--kanal 2`, `--adim adres,kodlar` |
| `python araclar/pasif_dinle.py` | İki hattı sadece dinleyerek kaydeder (hatta hiçbir şey göndermez). Tanınmayan her kimliği bildirir; ör. motor beynine soru soran başka bir cihaz. |
| `python araclar/tam_kayit.py` | Uzun sürüş kaydı: hızlı hattan motor verileri, gövde hattının bütün trafiği ayrı dosyada. |
| `python araclar/lpg_kayit.py` | Benzin ↔ LPG geçiş denemeleri için hızlı kayıt. `--hizli` ile saniyede ~8 satır. |
| `python araclar/klima_izle.py` | Klima panelinin canlı değerleri ve hata kodları. |

### Araç desteği

**Fiat Punto Evo (199) 1.4 8V** üzerinde geliştirildi ve denendi. [`arayuz/bilgi.py`](arayuz/bilgi.py) içindeki
beyin listesi, veri adresleri ve arıza açıklamaları bu araca göre. Aynı dönemin Fiat grubu araçları (Grande Punto,
500, MiTo) aynı iki hatlı yapıyı ve adreslemeyi kullandığı için büyük kısmı onlarda da çalışmalı. Diğer markalarda
CAN izleyici ve genel UDS işlevleri çalışır, beyin adları bilinmez.

Fiat hat düzeni: hızlı CAN 500 kbit/s pin 6/14'te (motor, ABS, direksiyon, gövde beyni), hataya dayanıklı gövde
CAN'i 50 kbit/s pin 1/9'da (gövde beyni, gösterge, radyo, klima, park sensörü). Teşhis: 29 bit ISO-TP üzerinden UDS,
istek `18DA<adres>F1`, cevap `18DAF1<adres>`.

### Güvenlik

- Masaüstü araçları **sadece okuma** istekleri gönderir (izin listesi: [`arayuz/teshis.py`](arayuz/teshis.py)):
  yazma, kodlama, rutin ya da kilit açma yok.
- Hata kodu silme ayrı bir işlemdir; onay ister ve sadece motor dururken yapılır.
- Hat tespiti her zaman sadece dinleme modunda yapılır. Teşhis için kullanılan gönderme modu korumalıdır: ilk CAN
  hatasında yazılım dinleme moduna döner. Sadece dinlemede kalmak için "Bağlanınca otomatik teşhis" kutusunu kaldır.

### Yol haritası

- [ ] Adaptöre **Wi-Fi modülü** (ör. ESP32) eklenmesi: bilgisayara kablo gerekmeden bağlantı.
- [ ] Bu adaptörle Wi-Fi üzerinden çalışan **telefon uygulaması**: canlı veriler, iki hattaki beyinlerin hata
  kodları, karışım ekranı.

### Geliştirme

```bash
cd arayuz && python -m unittest test_arayuz     # masaüstü arayüzü + simülatör: 47 test
```

```
arayuz/      sunucu.py (HTTP sunucu), adaptor.py (SLCAN sürücüsü), teshis.py (UDS / OBD), karisim.py (karışım),
             deney.py (tarama, kayıt), sahte.py (simülatör), bilgi.py (araç bilgi tabanı), web/ (arayüz)
  ornek/     simülatörün kullandığı kayıtlı hat trafiği
araclar/     komut satırı araçları
firmware/    STM32CubeIDE projesi: Core/Src/slcan_mcp.c (SLCAN, iki kanal), Core/Src/mcp2515.c (sürücü), obd2.ioc
docs/img/    ekran görüntüleri
```

### Lisans ve uyarı

MIT, bkz. [LICENSE](LICENSE). Teşhis sonuçları yol gösterir, kesin karar için ölçüm gerekir. Araç hattına kendi
donanımını bağlamak diğer beyinleri etkileyebilir: önce sadece dinleme modunda başla; sorumluluk kullanıcıdadır.

---

## English

### Overview

HexaCAN reads both CAN buses on a car's OBD-II port at the same time: the fast bus with the engine, ABS, steering and
body computer, and the body bus with the instrument cluster, climate panel, radio and parking sensors.

| Part | Folder | Runs on | What it does |
|---|---|---|---|
| **Adapter firmware** | [`firmware/`](firmware) | STM32F407 Discovery + 2 × MCP2515 | Turns the board into a USB CAN adapter with **two channels at once** (500 kbit/s fast CAN and 50 kbit/s body CAN). Speaks SLCAN over one serial port. Listen-only and protected transmit modes. |
| **Desktop web interface** | [`arayuz/`](arayuz) | Python 3 on Windows / Linux, any browser | Talks to the adapter: live traffic on both buses, ECU discovery and trouble codes over UDS, live engine data, fuel-mixture analysis, CAN monitor, marked recordings. Built-in simulator, so it runs without hardware. |
| **Command-line tools** | [`araclar/`](araclar) | Python 3 | Deep ECU scan, passive bus logging and long drive recordings to CSV. |

```
 Browser ◄─HTTP─► arayuz/sunucu.py ◄─USB serial, SLCAN 1 Mbaud─► STM32F407         OBD-II port
                  (Python)                                    ├─SPI─► MCP2515 ─► fast CAN 500 kbit/s (pins 6/14)
                                                              └─SPI─► MCP2515 ─► body CAN  50 kbit/s (pins 1/9)
```

The desktop interface and tools run with the HexaCAN adapter, or without hardware in demo mode.

### Quick start

**Without hardware (demo)**

```bash
pip install -r requirements.txt
python arayuz/sunucu.py --demo
```

The browser opens at http://127.0.0.1:8765 with a simulated adapter: two buses replaying recorded traffic and ECUs
that answer diagnostic requests.

**With the adapter**

1. Build and flash the firmware ([`firmware/README.md`](firmware/README.md) has the wiring and steps).
2. Connect the adapter to the PC over USB and to the car's OBD port, ignition on.
3. Run `python arayuz/sunucu.py` (Windows: `arayuz.bat`). The serial port is found automatically
   (first FTDI device) or set with `--port COM5`.

Options: `--demo`, `--tek` (simulator with one channel only), `--adres 8765` (web port), `--tarayici-acma`
(don't open the browser).

### Desktop interface

| | |
|---|---|
| <img src="docs/img/arayuz_beyinler.png" alt="ECUs and trouble codes"> | <img src="docs/img/arayuz_karisim.png" alt="Fuel mixture screen"> |
| **ECUs (Beyinler):** every module found on both buses with part and software numbers, UDS trouble codes, fault type and status. | **Mixture (Karışım):** short-term fuel trim, O2 sensor and a rich / lean verdict per load region, with petrol and LPG side by side. Useful for tuning LPG systems. |
| <img src="docs/img/arayuz_canli.png" alt="Live engine data"> | <img src="docs/img/arayuz_izleyici.png" alt="CAN monitor"> |
| **Live data (Canlı veri):** engine values with normal ranges and charts. | **CAN monitor (CAN izleyici):** every frame on each bus, rate, changing bytes highlighted, filter by ID. |

Other tabs: **Genel** (adapter, bus status, highlighted faults), **LPG / Keşif** (marked recordings, before/after
snapshot comparison, deep-scan results), **Olaylar** (event log). Open a tab directly with `?sekme=<name>`, e.g.
http://127.0.0.1:8765/?sekme=karisim.

### Command-line tools

All tools write CSV / JSON into `raporlar/` (created automatically, ignored by git) and stop with Ctrl+C.

| Command | What it does |
|---|---|
| `python araclar/derin_tara.py` | Deep scan of both buses: all diagnostic addresses, broadcast requests, 11-bit IDs, trouble codes and data identifiers of every ECU. Resumes where it stopped. `--demo`, `--kanal 2`, `--adim adres,kodlar` |
| `python araclar/pasif_dinle.py` | Listen-only logging of both buses (nothing is transmitted). Reports every unknown ID, e.g. another device querying the engine ECU. |
| `python araclar/tam_kayit.py` | Long drive recording: engine data on fast CAN, full body CAN traffic in a separate file. |
| `python araclar/lpg_kayit.py` | Fast recording for petrol ↔ LPG switch-over tests. `--hizli` for ~8 rows per second. |
| `python araclar/klima_izle.py` | Live values and trouble codes of the climate control panel. |

### Vehicle support

Developed and tested on a **Fiat Punto Evo (199) 1.4 8V**. The ECU list, data identifiers and fault descriptions in
[`arayuz/bilgi.py`](arayuz/bilgi.py) are for this car. Other Fiat group cars of the same era (Grande Punto, 500,
MiTo) share the same two-bus architecture and addressing scheme, so most of it should carry over. On other brands the
bus monitor and generic UDS functions work, ECU names will be unknown.

Fiat bus layout: fast CAN 500 kbit/s on pins 6/14 (engine, ABS, steering, body computer), fault-tolerant body CAN
50 kbit/s on pins 1/9 (body computer, cluster, radio, climate, parking sensors). Diagnostics: UDS over 29-bit ISO-TP,
request `18DA<addr>F1`, response `18DAF1<addr>`.

### Safety

- The desktop tools send **read-only requests** (allowlist in [`arayuz/teshis.py`](arayuz/teshis.py)): no writing,
  coding, routines or security access.
- Clearing trouble codes is a separate action that needs confirmation and the engine off.
- Bus detection always runs in listen-only mode. The transmit mode used for diagnostics is protected: the firmware
  drops back to listen-only on the first CAN error. Untick "Bağlanınca otomatik teşhis" to stay listen-only.

### Roadmap

- [ ] A **Wi-Fi module** (e.g. ESP32) on the adapter, so it connects without a cable to the PC.
- [ ] A **phone app** that talks to this adapter over Wi-Fi: live data, trouble codes of the ECUs on both buses,
  mixture screen.

### Development

```bash
cd arayuz && python -m unittest test_arayuz     # desktop interface + simulator: 47 tests
```

The project structure is listed in the Turkish section above. Source code, comments and the user interface are in
Turkish.

### License and disclaimer

MIT, see [LICENSE](LICENSE). Diagnosis results are a guide, not a verdict; confirm with measurements. Connecting
your own hardware to a vehicle bus can disturb other ECUs: start in listen-only mode and use at your own risk.
