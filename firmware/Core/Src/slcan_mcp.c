/*
 * SLCAN (Lawicel) köprüsü: bilgisayar <-> USART2 <-> STM32F407 <-> SPI2 / SPI3 <-> 1 ya da 2 MCP2515 <-> araç CAN hatları
 *
 * Saat, pinler, SPI2, SPI3 ve USART2 obd2.ioc'de ayarlı (CubeMX üretir): 8 MHz kristal -> 168 MHz,
 * USART2 PA2 = TX (-> FTDI RX), PA3 = RX (<- FTDI TX), 1 000 000 baud 8N1 (42 MHz'den tam bölünüyor;
 * FTDI FT232R de 1 Mbaud'u tam üretiyor). Linux: slcand -s6 -S 1000000. MCP2515 bağlantısı: mcp2515.h
 * USART2 kesmesi bu dosyada (halka tamponlar); .ioc'de USART2 kesmesini AÇMA, yoksa işleyici iki kez tanımlanır.
 *
 * İKİ KANAL: Kanal 1 = birinci MCP2515 (CS PB12), kanal 2 = ikinci MCP2515 (CS PD8, takılıysa).
 *   Ön eksiz komutlar ve çerçeveler kanal 1'dir (standart SLCAN, slcand ile uyumlu).
 *   '2' ile başlayan komutlar kanal 2'ye gider (ör. "2S2", "2L", "2T18DA40F1..."); kanal 2'nin bütün
 *   cevapları ve aldığı çerçeveler de '2' ile başlar (ör. "2\r", "2\a", "2T0E094000...", "2!K0100").
 *   İkinci MCP2515 yoksa kanal 2 komutları "2\a" döner.
 *
 * SLCAN komutları (her iki kanal):
 *   S0..S6  hız (10k,20k,50k,100k,125k,250k,500k; 8 MHz kristalle 800k/1M yok)
 *   O  aç (normal, KORUMALI: ilk hata sayacı artışında dinlemeye döner ve !Krrtt yazar)
 *   L  aç, SADECE DİNLEME (hatta hiçbir bit göndermez, ACK bile)
 *   l  aç, İÇ DÖNGÜ (gönderilen çerçeve MCP2515'in içinde geri döner; hatta bir şey çıkmaz)
 *   C  kapat   tIIILDD.. / TIIIIIIIILDD.. gönder (O veya l ile açıkken)   r/R uzak çerçeve
 *   F  durum   D  teşhis: D + CANSTAT CANCTRL EFLG TEC REC iptal okuma_hatası yazma_hatası geçersiz (hex)
 *   v  sürüm ("vF407-MCP"; kanal 2'de "2vF407-MCP")
 * Sadece kanal 1 / genel:
 *   Z0/Z1 zaman damgası (iki kanal için)   V sürüm   N seri no
 *   K       SPI bağlantı testi (kapalıyken): 1000 tek bayt + 1000 x 12 bayt yaz/geri oku,
 *           cevap Kaaaabbbb (a = tek bayt hataları, b = 12 baytlık dizi hataları, hex)
 *   H0..H4  SPI hızı (iki kanal da kapalıyken): 5.3 / 2.6 (varsayılan) / 1.3 MHz / 656 / 328 kHz
 *   P0/P1   SPI pinleri push-pull (dirençsiz, varsayılan) / open-drain (5V'a dış pull-up varsa); kapalıyken
 *   A0/A1/A2 otomatik ISO-TP akış kontrolü (iki kanal): kapalı / FC DLC 3 / FC DLC 8
 *           (18DAF1xx ilk çerçevesine 18DAxxF1 30 00 00)
 *   J       açıkken SPI okuma testi   E  son atılan çerçevenin ham baytları   (K/J/E 2 önekiyle kanal 2'de de)
 * LED'ler (Discovery): yeşil PD12 alınan çerçeve, turuncu PD13 CAN açık (herhangi bir kanal), kırmızı PD14
 * birinci MCP2515 bulunamadı, mavi PD15 gönderilen çerçeve.
 */
#include "slcan_mcp.h"
#include "mcp2515.h"
#include "main.h"

#define KANAL_SAYISI 2

static int acik[KANAL_SAYISI];     /* 0 kapalı, 1 normal, 2 sadece dinleme, 3 iç döngü */
static int mcp_var[KANAL_SAYISI];  /* açılışta MCP2515 cevap verdi mi */
static int zaman_damgasi;
static int oto_fc;                 /* 0 kapalı, 1 FC DLC 3 (tam uzunluk), 2 FC DLC 8 (dolgulu) */
static int hsi_kullaniliyor;
static int acik_kanal;             /* SPI pinleri open-drain mi */
static int kanal;                  /* şu an işlenen kanal: çıktılara '2' öneki eklenir */

/* Bilgisayara gönderim süzgeci (kanal başına). Hızlı hat (~850 çerçeve/sn) UART'ı doldurunca komut cevapları
 * ~190 ms gecikiyordu; teşhis taramasında sadece cevaplar (ör. 18DAF1xx) gönderilir. Maske 0: hepsi geçer.
 * Geçme koşulu: 29 bit çerçeve ve (id & maske) == (kod & maske); maske varken 11 bit çerçeveler geçmez. */
static uint32_t suz_kod[KANAL_SAYISI], suz_maske[KANAL_SAYISI];

/* Araç hattına konuşma (normal mod, 'O') KORUMA ile açılır: yanlış ayarlı bir adaptör hattı bozmasın diye
 * hata sayacı eşiğe ulaşınca yazılım hemen dinleme moduna döner. 0 yapılırsa normal mod tamamen kapanır.
 * TEC (gönderim hatası) adaptörün kendi hatasıdır: ilk artışta korunur. REC (alım hatası) hattaki herhangi bir
 * cihazın hatasıyla da artar ve her başarılı alımda azalır; hatta soru soran başka bir cihaz (ör. OBD'li LPG
 * beyni) varken tek bir hata çerçevesi korumayı tetikleyip teşhisi kesiyordu. Bu yüzden REC için eşik yüksek. */
#define NORMAL_MOD_IZINLI 1
#define KORUMA_TEC 1
#define KORUMA_REC 8

/* ---- UART halkaları ---- */
#define TXN 8192
static uint8_t txb[TXN];
static volatile uint16_t tx_bas, tx_son;

#define URXN 4096  /* bilgisayardan art arda gelen komutlar için (CAN hattı UART'tan yavaş) */
static uint8_t urx[URXN];
static volatile uint16_t urx_bas, urx_son;

#define KOMUTN 64
static char komut[KOMUTN];
static int komut_len;

static const char HX[] = "0123456789ABCDEF";

/* ------------------------------------------------------------------------- */
static void uart_ham(const char *s, int n)
{
  for (int i = 0; i < n; i++) {
    uint16_t sonraki = (tx_son + 1) % TXN;
    while (sonraki == tx_bas) {
      /* halka dolu: kesmenin boşaltmasını bekle */
    }
    txb[tx_son] = (uint8_t)s[i];
    tx_son = sonraki;
  }
  USART2->CR1 |= USART_CR1_TXEIE;
}

/* Kanal 2'nin her çıktısı '2' ile başlar */
static void uart_yaz(const char *s, int n)
{
  if (kanal) uart_ham("2", 1);
  uart_ham(s, n);
}

static void tamam(void) { uart_yaz("\r", 1); }
static void hata(void) { uart_yaz("\a", 1); }

static void hex_yaz(char *b, uint32_t v, int basamak)
{
  for (int k = basamak - 1; k >= 0; k--) *b++ = HX[(v >> (4 * k)) & 0xF];
}

static int hex_oku(const char *s, int n, uint32_t *deger)
{
  uint32_t v = 0;
  for (int i = 0; i < n; i++) {
    char c = s[i];
    v <<= 4;
    if (c >= '0' && c <= '9') v |= (uint32_t)(c - '0');
    else if (c >= 'A' && c <= 'F') v |= (uint32_t)(c - 'A' + 10);
    else if (c >= 'a' && c <= 'f') v |= (uint32_t)(c - 'a' + 10);
    else return 0;
  }
  *deger = v;
  return 1;
}

static void led(uint16_t pin, int yak)
{
  HAL_GPIO_WritePin(LED_RX_GPIO_Port, pin, yak ? GPIO_PIN_SET : GPIO_PIN_RESET);  /* LED'lerin hepsi GPIOD'de */
}

static void kanal_sec(int k)
{
  kanal = k;
  mcp_kanal_sec(k);
}

static void acik_led(void)
{
  int herhangi = 0;
  for (int i = 0; i < KANAL_SAYISI; i++) herhangi |= acik[i];
  led(LED_CAN_ACIK_Pin, herhangi);
}

/* ------------------------------------------------------------------------- */
static int can_ac(int mod)
{
  static const uint8_t MODLAR[4] = {0, MCP_MOD_NORMAL, MCP_MOD_DINLEME, MCP_MOD_DONGU};
  if (!mcp_sifirla()) {
    if (kanal == 0) led(LED_MCP_HATA_Pin, 1);
    return 0;
  }
  if (kanal == 0) led(LED_MCP_HATA_Pin, 0);
  if (!mcp_mod(MODLAR[mod])) return 0;
  acik[kanal] = mod;
  acik_led();
  return 1;
}

static void can_kapat(void)
{
  if (acik[kanal]) mcp_mod(MCP_MOD_AYAR);  /* ayar modunda hatta hiçbir şey gönderilmez */
  acik[kanal] = 0;
  acik_led();
}

static void cerceve_yaz(const McpCerceve *c, uint16_t ts)
{
  char b[40];
  int i = 0;
  if (c->ext) {
    b[i++] = c->rtr ? 'R' : 'T';
    hex_yaz(b + i, c->id, 8);
    i += 8;
  } else {
    b[i++] = c->rtr ? 'r' : 't';
    hex_yaz(b + i, c->id, 3);
    i += 3;
  }
  b[i++] = HX[c->dlc];
  if (!c->rtr) {
    for (int k = 0; k < c->dlc; k++) {
      b[i++] = HX[c->veri[k] >> 4];
      b[i++] = HX[c->veri[k] & 0xF];
    }
  }
  if (zaman_damgasi) {
    hex_yaz(b + i, ts, 4);
    i += 4;
  }
  b[i++] = '\r';
  uart_yaz(b, i);
}

static void can_gonder(const char *k, int n)
{
  McpCerceve c = {0};
  uint32_t id, dlc, bayt;
  c.ext = (k[0] == 'T' || k[0] == 'R');
  c.rtr = (k[0] == 'r' || k[0] == 'R');
  int il = c.ext ? 8 : 3;

  if (acik[kanal] != 1 && acik[kanal] != 3) { hata(); return; }  /* dinleme modunda gönderim yok */
  if (n < 2 + il || !hex_oku(k + 1, il, &id) || !hex_oku(k + 1 + il, 1, &dlc) || dlc > 8) { hata(); return; }
  if (!c.rtr) {
    if (n < 2 + il + 2 * (int)dlc) { hata(); return; }
    for (uint32_t j = 0; j < dlc; j++) {
      if (!hex_oku(k + 2 + il + 2 * j, 2, &bayt)) { hata(); return; }
      c.veri[j] = (uint8_t)bayt;
    }
  }
  if ((c.ext && id > 0x1FFFFFFF) || (!c.ext && id > 0x7FF)) { hata(); return; }
  c.id = id;
  c.dlc = (uint8_t)dlc;
  if (!mcp_gonder(&c)) { hata(); return; }
  HAL_GPIO_TogglePin(LED_TX_GPIO_Port, LED_TX_Pin);
  uart_yaz(c.ext ? "Z\r" : "z\r", 2);
}

static int hepsi_kapali(void)
{
  for (int i = 0; i < KANAL_SAYISI; i++) {
    if (acik[i]) return 0;
  }
  return 1;
}

static void komut_isle(const char *k, int n)
{
  char b[24];
  /* Kanal öneki: "2..." -> kanal 2 */
  int kn = 0;
  if (n >= 1 && k[0] == '2') {
    kn = 1;
    k++;
    n--;
  }
  kanal_sec(kn);
  if (!mcp_var[kn] && kn == 1) { hata(); return; }  /* ikinci MCP2515 takılı değil */
  if (n == 0) { tamam(); return; }
  switch (k[0]) {
  case 'S':
    if (acik[kanal] || n != 2 || !mcp_hiz_ayarla(k[1] - '0')) { hata(); return; }
    tamam();
    break;
  case 'O':
#if !NORMAL_MOD_IZINLI
    hata();  /* normal mod kilitli (bkz. NORMAL_MOD_IZINLI) */
    return;
#endif
    /* fall through */
  case 'L':
  case 'l':
    if (acik[kanal]) { hata(); return; }
    if (can_ac(k[0] == 'O' ? 1 : k[0] == 'L' ? 2 : 3)) tamam(); else hata();
    break;
  case 'C':
    can_kapat();
    suz_kod[kanal] = suz_maske[kanal] = 0;  /* kapatınca süzgeç sıfırlanır: dinleme hiçbir zaman süzülmesin */
    tamam();
    break;
  case 'M':   /* M + 8 hex: süzgeç kodu */
  case 'm': { /* m + 8 hex: süzgeç maskesi (0 = süzgeç kapalı) */
    uint32_t v;
    if (n != 9 || !hex_oku(k + 1, 8, &v)) { hata(); return; }
    if (k[0] == 'M') suz_kod[kanal] = v; else suz_maske[kanal] = v;
    tamam();
    break;
  }
  case 't': case 'T': case 'r': case 'R':
    can_gonder(k, n);
    break;
  case 'Z':
    zaman_damgasi = (n >= 2 && k[1] == '1');
    tamam();
    break;
  case 'F': {
    uint8_t e = mcp_hata_bayraklari(), f = 0;
    if (e & 0xC0) f |= 0x08;  /* RX0OVR / RX1OVR: alım taşması */
    if (e & 0x01) f |= 0x04;  /* EWARN */
    if (e & 0x18) f |= 0x20;  /* TXEP / RXEP: hata pasif */
    if (e & 0x20) f |= 0x80;  /* TXBO: hattan düştü */
    mcp_tasma_temizle();
    b[0] = 'F';
    hex_yaz(b + 1, f, 2);
    b[3] = '\r';
    uart_yaz(b, 4);
    break;
  }
  case 'K': {
    uint32_t h1, h2;
    if (acik[kanal] || !mcp_spi_testi(1000, &h1, &h2)) { hata(); return; }
    b[0] = 'K';
    hex_yaz(b + 1, h1 > 0xFFFF ? 0xFFFF : h1, 4);
    hex_yaz(b + 5, h2 > 0xFFFF ? 0xFFFF : h2, 4);
    b[9] = '\r';
    uart_yaz(b, 10);
    break;
  }
  case 'J': {
    /* CAN açıkken SPI okuma testi (çerçeve alınırken); test süresince gelen çerçeveler kaçabilir */
    if (!acik[kanal]) { hata(); return; }
    uint32_t h = mcp_canli_okuma_testi(5000);
    b[0] = 'J';
    hex_yaz(b + 1, h > 0xFFFF ? 0xFFFF : h, 4);
    b[5] = '\r';
    uart_yaz(b, 6);
    break;
  }
  case 'H':
    if (!hepsi_kapali() || n != 2 || !mcp_spi_hizi(k[1] - '0')) { hata(); return; }
    tamam();
    break;
  case 'D': {
    static const uint8_t ADRES[5] = {0x0E, 0x0F, 0x2D, 0x1C, 0x1D};  /* CANSTAT CANCTRL EFLG TEC REC */
    b[0] = 'D';
    for (int i = 0; i < 5; i++) hex_yaz(b + 1 + 2 * i, mcp_oku(ADRES[i]), 2);
    hex_yaz(b + 11, mcp_iptal_sayisi & 0xFF, 2);
    hex_yaz(b + 13, mcp_okuma_hatasi & 0xFF, 2);
    hex_yaz(b + 15, mcp_yazma_hatasi & 0xFF, 2);
    hex_yaz(b + 17, mcp_gecersiz & 0xFF, 2);
    b[19] = '\r';
    uart_yaz(b, 20);
    break;
  }
  case 'E': {
    /* Son atılan çerçevenin ham baytları: E + CANINTF + 1. okuma + 2. okuma */
    char e[60];
    e[0] = 'E';
    for (int i = 0; i < 27; i++) hex_yaz(e + 1 + 2 * i, mcp_son_hatali[i], 2);
    e[55] = '\r';
    uart_yaz(e, 56);
    break;
  }
  case 'A':
    if (n != 2 || k[1] < '0' || k[1] > '2') { hata(); return; }
    oto_fc = k[1] - '0';
    tamam();
    break;
  case 'P':
    if (!hepsi_kapali() || n != 2 || (k[1] != '0' && k[1] != '1')) { hata(); return; }
    acik_kanal = k[1] - '0';
    mcp_spi_baslat(acik_kanal);
    tamam();
    break;
  case 'V':
    uart_yaz("V1013\r", 6);
    break;
  case 'v':
    if (hsi_kullaniliyor) uart_yaz("vF407-MCP-HSI\r", 14);
    else uart_yaz("vF407-MCP\r", 10);
    break;
  case 'N':
    uart_yaz("NMCP1\r", 6);
    break;
  case 'X': case 'W': case 'Q':
    tamam();  /* bazı programların gönderdiği, burada anlamı olmayan komutlar */
    break;
  default:
    hata();
  }
}

/* ------------------------------------------------------------------------- */
void slcan_baslat(void)
{
  /* Saat, LED pinleri ve USART2 CubeMX'te başlatıldı (SystemClock_Config, MX_GPIO_Init,
   * MX_USART2_UART_Init). HAL'ın UART kesme mekanizması yerine basit halka tamponlar kullanılıyor. */
  hsi_kullaniliyor = (RCC->PLLCFGR & RCC_PLLCFGR_PLLSRC) == RCC_PLLCFGR_PLLSRC_HSI;
  USART2->CR1 |= USART_CR1_RXNEIE;
  HAL_NVIC_SetPriority(USART2_IRQn, 2, 0);
  HAL_NVIC_EnableIRQ(USART2_IRQn);

  mcp_spi_baslat(0);
  for (int i = 0; i < KANAL_SAYISI; i++) {
    /* Takılı olmayan modülde SO (MISO) boşta kalır ve rastgele okunabilir: sıfırlama sonrası kayıt
     * değerini ve bir filtre kaydına yaz/oku testini de doğrula */
    mcp_kanal_sec(i);
    mcp_var[i] = mcp_sifirla() && mcp_oku(0x0F) == 0x87;
    if (mcp_var[i]) {
      mcp_yaz(0x00, 0x55);
      mcp_var[i] = mcp_oku(0x00) == 0x55;
      mcp_yaz(0x00, 0xAA);
      mcp_var[i] = mcp_var[i] && mcp_oku(0x00) == 0xAA;
      mcp_yaz(0x00, 0x00);
    }
  }
  mcp_kanal_sec(0);
  led(LED_MCP_HATA_Pin, !mcp_var[0]);  /* kırmızı: birinci MCP2515 cevap vermiyor (kablo / besleme) */
}

static void kanal_servis(int k)
{
  static uint32_t sayac;
  kanal_sec(k);

  /* KORUMA: normal modda gönderim hata sayacı ilk kez artınca (ya da alım hata sayacı KORUMA_REC'e ulaşınca)
   * hemen dinleme moduna dön. Böylece adaptör araç hattını en çok birkaç çerçeve boyunca etkileyebilir.
   * Tek bir hatalı SPI okuması tetiklemesin diye iki kez okunur. Geçiş ayar moduna uğramadan yapılır: bekleyen
   * gönderim varken ayar moduna geçiş gecikip kanal ayar modunda kalabiliyordu (hiç çerçeve alınmıyordu). */
  if (acik[k] == 1) {
    uint8_t rec = mcp_oku(0x1D), tec = mcp_oku(0x1C);
    if ((rec >= KORUMA_REC || tec >= KORUMA_TEC) && mcp_oku(0x1D) == rec && mcp_oku(0x1C) == tec) {
      mcp_dinlemeye_gec();
      acik[k] = 2;
      char b[8] = {'!', 'K', HX[rec >> 4], HX[rec & 0xF], HX[tec >> 4], HX[tec & 0xF], '\r'};
      uart_yaz(b, 7);  /* !K + REC + TEC: koruma devreye girdi, artık sadece dinleniyor */
    }
  }

  McpCerceve c;
  for (int i = 0; i < 4 && mcp_al(&c); i++) {
    /* Otomatik akış kontrolü: teşhis cevabının ilk çerçevesi (18DAF1xx, PCI 1x) gelince FC'yi hemen buradan
     * gönder. Bilgisayardan gönderilince USB gecikmesi yüzünden motor ve ABS beyni beklemeden vazgeçiyordu. */
    if (oto_fc && acik[k] == 1 && c.ext && (c.id & 0xFFFFFF00) == 0x18DAF100 && c.dlc >= 2 && (c.veri[0] >> 4) == 1) {
      McpCerceve fc = {0};
      fc.ext = 1;
      fc.id = 0x18DA00F1 | (c.id & 0xFF) << 8;
      fc.dlc = (oto_fc == 2) ? 8 : 3;  /* 30 00 00: hepsini gönder, bekleme yok */
      fc.veri[0] = 0x30;
      mcp_gonder(&fc);
    }
    if (suz_maske[k] == 0 || (c.ext && ((c.id ^ suz_kod[k]) & suz_maske[k]) == 0))
      cerceve_yaz(&c, (uint16_t)(HAL_GetTick() % 60000));
    if ((++sayac & 15) == 0) HAL_GPIO_TogglePin(LED_RX_GPIO_Port, LED_RX_Pin);
  }
  mcp_gonderim_denetle();
}

void slcan_dongu(void)
{
  /* Her turda en çok BİR komut işlenir, ardından MCP2515'lerin alım tamponlarına bakılır: bilgisayar
   * art arda çok çerçeve gönderse bile MCP2515'in 2 çerçevelik alım tamponu taşmaz. */
  while (urx_bas != urx_son) {
    char ch = (char)urx[urx_bas];
    urx_bas = (urx_bas + 1) % URXN;
    if (ch == '\r') {
      komut[komut_len] = 0;
      komut_isle(komut, komut_len);
      komut_len = 0;
      break;
    } else if (ch != '\n' && komut_len < KOMUTN - 1) {
      komut[komut_len++] = ch;
    }
  }
  for (int k = 0; k < KANAL_SAYISI; k++) {
    if (acik[k]) kanal_servis(k);
  }
  kanal_sec(0);
}

/* ---------------------------- Kesme işleyicisi ---------------------------- */
void USART2_IRQHandler(void)
{
  uint32_t sr = USART2->SR;
  if (sr & (USART_SR_RXNE | USART_SR_ORE)) {
    uint8_t ch = (uint8_t)USART2->DR;  /* SR ardından DR okumak RXNE/ORE'yi temizler */
    uint16_t sonraki = (urx_son + 1) % URXN;
    if (sonraki != urx_bas) {
      urx[urx_son] = ch;
      urx_son = sonraki;
    }
  }
  if ((USART2->CR1 & USART_CR1_TXEIE) && (sr & USART_SR_TXE)) {
    if (tx_bas != tx_son) {
      USART2->DR = txb[tx_bas];
      tx_bas = (tx_bas + 1) % TXN;
    } else {
      USART2->CR1 &= ~USART_CR1_TXEIE;
    }
  }
}
