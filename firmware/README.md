# HexaCAN adaptör yazılımı — çift hat SLCAN

STM32F407 Discovery + iki MCP2515 CAN denetleyicisi. Bilgisayara tek seri port olarak görünür ve ikinci kanal için
küçük bir eklentiyle **SLCAN (Lawicel)** konuşur.

*English below.*

## Donanım

| Parça | Not |
|---|---|
| STM32F407G-DISC1 (Discovery) | 8 MHz kristal → 168 MHz |
| 2 × MCP2515 modülü (TJA1050 transceiver, 8 MHz kristal) | kanal 1 = hızlı CAN, kanal 2 = gövde CAN'i. **Modüldeki 120 Ω sonlandırma takılı olmamalı** (araç hattı zaten sonlandırılmış) |
| FT232RL USB–UART | bilgisayar bağlantısı, 1 000 000 baud 8N1 |
| OBD-II erkek fiş | pin 6/14 (hızlı CAN 500 kbit/s), 1/9 (gövde CAN'i 50 kbit/s), 4/5 şase |

| STM32 pini | Sinyal | Bağlandığı yer |
|---|---|---|
| PA2 / PA3 | USART2 TX / RX | FT232 RX / TX |
| PB13 / PB14 / PB15 | SPI2 SCK / MISO / MOSI | MCP2515 #1 |
| PB12 / PB11 | CS / INT | MCP2515 #1 |
| PC10 / PC11 / PC12 | SPI3 SCK / MISO / MOSI | MCP2515 #2 |
| PD8 | CS | MCP2515 #2 |
| PD12 / PD13 / PD14 / PD15 | LED'ler | alınan çerçeve / CAN açık / MCP2515 #1 yok / gönderilen çerçeve |

## Seri protokol

Kanal 1'de standart SLCAN (`slcand -s6 -S 1000000` ile çalışır). **`2`** önekli komutlar ve çerçeveler kanal 2'ye
gider / kanal 2'den gelir (ör. `2S2`, `2L`, `2T18DA40F1...`; cevaplar `2\r`, `2T0E094000...`).

| Komut | Anlamı |
|---|---|
| `S0`…`S6` | hız 10k … 500k |
| `L` | **sadece dinleme** modunda aç (hatta hiçbir bit göndermez, ACK bile) |
| `O` | **korumalı** normal modda aç: gönderim hata sayacı ilk arttığında ya da alım hata sayacı 8'e ulaşınca dinleme moduna döner (bekleyen gönderimler iptal edilir) ve `!Krrtt` yazar |
| `l` | iç döngü (hatta hiçbir şey çıkmaz) |
| `C` | kapat |
| `tIIILDD…` / `TIIIIIIIILDD…` | 11 / 29 bit çerçeve gönder |
| `D` | teşhis: CANSTAT CANCTRL EFLG TEC REC + SPI hata sayaçları |
| `A0` / `A1` / `A2` | otomatik ISO-TP akış kontrolü kapalı / FC DLC 3 / FC DLC 8 |
| `Mxxxxxxxx` / `mxxxxxxxx` | kanal başına bilgisayar süzgeci (kod / maske); teşhis taramasında seri hattı boş tutar |
| `K`, `J`, `E` | SPI bağlantı testi, SPI okuma testi, son atılan çerçeve |
| `H0`…`H4`, `P0`/`P1` | SPI hızı, SPI pinleri push-pull / open-drain |
| `v`, `V`, `N`, `Z0`/`Z1`, `F` | sürüm (`vF407-MCP`), seri no, zaman damgası, durum |

Korumalı normal mod, yanlış ayarlı bir adaptörün (yanlış hız, bozuk transceiver, kablo hatası) araç hattını
bozmasını önler: hata sayacı arttığı anda kanal hattan çekilir.

## Derleme ve yükleme

1. STM32CubeIDE → *File → Import → Existing Projects into Workspace* → bu klasörü seç (proje adı `obd2`).
2. Derle (Debug). Çıktı: `Debug/obd2.elf`.
3. ST-LINK ile yükle: `yukle.bat` (STM32CubeProgrammer komut satırını kullanır) ya da IDE'den çalıştır.

Pinler, saatler ve çevre birimleri `obd2.ioc`'de tanımlı. Uygulama kodu `Core/Src/slcan_mcp.c` (SLCAN ayrıştırıcı,
iki kanal, süzgeçler, ISO-TP akış kontrolü) ve `Core/Src/mcp2515.c` (sürücü) içinde.
**CubeMX'te USART2 kesmesini açma:** kesme işleyicisi `slcan_mcp.c` içinde.

---

## English

STM32F407 Discovery + two MCP2515 CAN controllers, exposed to the PC as one serial port (1 Mbaud) speaking
**SLCAN (Lawicel)**. Commands and frames prefixed with **`2`** go to / come from channel 2. Channel 1 connects to
fast CAN (OBD pins 6/14, 500 kbit/s), channel 2 to body CAN (pins 1/9, 50 kbit/s); the wiring and command tables
above apply as they are.

- `L` opens listen-only (never drives the bus, not even ACK); `O` opens protected normal mode, which drops back to
  listen-only on the first transmit error or when the receive error counter reaches 8 (pending transmissions are aborted).
- `A0/A1/A2` automatic ISO-TP flow control, `M/m` per-channel filter for the PC link, `D` error counters.
- **Build:** STM32CubeIDE → *Import → Existing Projects into Workspace* → this folder, build, flash with `yukle.bat`.
  Pins and clocks are in `obd2.ioc`; application code in `Core/Src/slcan_mcp.c` and `Core/Src/mcp2515.c`.
  Do not enable the USART2 interrupt in CubeMX: its handler lives in `slcan_mcp.c`.
