/*
 * MCP2515 CAN denetleyici sürücüsü. Kanal 1: SPI2, kanal 2: SPI3 (ikisini de CubeMX başlatır); bayt aktarımı burada
 * doğrudan kayıtlarla yapılır (HAL_SPI_TransmitReceive'den çok daha hızlı, kısa komutlar için).
 */
#include "mcp2515.h"
#include "main.h"

/* SPI komutları */
#define KOMUT_SIFIRLA      0xC0
#define KOMUT_OKU          0x03
#define KOMUT_YAZ          0x02
#define KOMUT_BIT_DEGISTIR 0x05

/* Kayıtlar */
#define CANSTAT   0x0E
#define CANCTRL   0x0F
#define TEC       0x1C
#define REC       0x1D
#define CNF3      0x28
#define CNF2      0x29
#define CNF1      0x2A
#define CANINTE   0x2B
#define CANINTF   0x2C
#define EFLG      0x2D
#define TXB0CTRL  0x30
#define RXB0CTRL  0x60
#define RXB1CTRL  0x70

/* İkinci MCP2515 (ikinci CAN hattı): kendi SPI'si SPI3 (PC10 SCK, PC11 SO, PC12 SI), CS PD8 */
#ifndef MCP2_CS_Pin
#define MCP2_CS_Pin       GPIO_PIN_8
#define MCP2_CS_GPIO_Port GPIOD
#endif

typedef struct {
  SPI_TypeDef *spi;
  GPIO_TypeDef *port;
  uint16_t pin;
  uint8_t brp;            /* hız bölücü (varsayılan 0 = 500 kbps) */
  uint32_t tx_baslangic;
  int tx_bekliyor;        /* mcp_gonder ile başlatılmış, sonucu henüz denetlenmemiş gönderim */
} Kanal;

static Kanal kanallar[2] = {
  {SPI2, MCP_CS_GPIO_Port, MCP_CS_Pin, 0, 0, 0},
  {SPI3, MCP2_CS_GPIO_Port, MCP2_CS_Pin, 0, 0, 0},
};
static Kanal *kn = &kanallar[0];   /* bütün işlemler seçili kanalın SPI'si ve CS'i ile yapılır */

void mcp_kanal_sec(int kanal)
{
  kn = &kanallar[kanal ? 1 : 0];
}

volatile uint32_t mcp_iptal_sayisi;
volatile uint32_t mcp_okuma_hatasi;   /* iki okuması tutmadığı için atılan çerçeve */
volatile uint32_t mcp_gecersiz;       /* okumalar tuttu ama geçerlilik kuralına uymadı */
uint8_t mcp_son_hatali[27];           /* son atılan: CANINTF, 1. okuma (13), 2. okuma (13) */
volatile uint32_t mcp_yazma_hatasi;   /* geri okuması tutmadığı için gönderilmeyen çerçeve */

/* 8 MHz kristal, bit başına 8 tq (senk 1 + yayılma 2 + faz1 3 + faz2 2, örnekleme %75).
 * BRP = 500000 / hız - 1. -1 = bu kristalle elde edilemiyor (800k, 1M). */
static const int8_t HIZ_BRP[9] = {49, 24, 9, 4, 3, 1, 0, -1, -1};

static inline void cs_dusuk(void)
{
  kn->port->BSRR = (uint32_t)kn->pin << 16;
  for (volatile int i = 0; i < 4; i++) { }
}

static inline void cs_yuksek(void)
{
  while (kn->spi->SR & SPI_SR_BSY) { }
  kn->port->BSRR = kn->pin;
  for (volatile int i = 0; i < 4; i++) { }
}

static uint8_t spi(uint8_t b)
{
  SPI_TypeDef *s = kn->spi;
  while (!(s->SR & SPI_SR_TXE)) { }
  *(volatile uint8_t *)&s->DR = b;
  while (!(s->SR & SPI_SR_RXNE)) { }
  return *(volatile uint8_t *)&s->DR;
}

void mcp_spi_baslat(int acik_kanal)
{
  /* Pinlerin, SPI2'nin ve SPI3'ün ayarı obd2.ioc'den gelir (MX_GPIO_Init, HAL_SPI_MspInit, MX_SPIx_Init).
   * Burada sadece çıkış tipi seçilir: dirençsiz bağlantıda push-pull (3.3V), 5V'a dış pull-up
   * dirençleri takılıysa open-drain. MISO (PB14, PC11) 5V'a dayanıklı pin, ayar gerektirmez. */
  GPIO_InitTypeDef g = {0};
  __HAL_RCC_GPIOD_CLK_ENABLE();
  for (int i = 0; i < 2; i++) {
    kanallar[i].port->BSRR = kanallar[i].pin;  /* CS yüksek: modül seçili kalmasın */
    g.Pin = kanallar[i].pin;
    g.Mode = acik_kanal ? GPIO_MODE_OUTPUT_OD : GPIO_MODE_OUTPUT_PP;
    g.Pull = GPIO_NOPULL;
    g.Speed = GPIO_SPEED_FREQ_MEDIUM;
    HAL_GPIO_Init(kanallar[i].port, &g);
  }

  g.Pin = MCP_SCK_Pin | MCP_SI_Pin;
  g.Mode = acik_kanal ? GPIO_MODE_AF_OD : GPIO_MODE_AF_PP;
  g.Alternate = GPIO_AF5_SPI2;
  HAL_GPIO_Init(MCP_SCK_GPIO_Port, &g);

  g.Pin = MCP2_SCK_Pin | MCP2_SI_Pin;   /* ikinci modül: SPI3 */
  g.Alternate = GPIO_AF6_SPI3;
  HAL_GPIO_Init(MCP2_SCK_GPIO_Port, &g);

  /* HAL_SPI_Init SPI'yi açmaz; ilk aktarımda HAL açardı, biz kayıtla açıyoruz */
  SPI2->CR1 |= SPI_CR1_SPE;
  SPI3->CR1 |= SPI_CR1_SPE;
}

uint8_t mcp_oku(uint8_t adres)
{
  cs_dusuk();
  spi(KOMUT_OKU);
  spi(adres);
  uint8_t v = spi(0x00);
  cs_yuksek();
  return v;
}

void mcp_yaz(uint8_t adres, uint8_t deger)
{
  cs_dusuk();
  spi(KOMUT_YAZ);
  spi(adres);
  spi(deger);
  cs_yuksek();
}

static void bit_degistir(uint8_t adres, uint8_t maske, uint8_t deger)
{
  cs_dusuk();
  spi(KOMUT_BIT_DEGISTIR);
  spi(adres);
  spi(maske);
  spi(deger);
  cs_yuksek();
}

int mcp_spi_hizi(int kademe)
{
  /* 0: /8 5.3 MHz, 1: /16 2.6 MHz (varsayılan), 2: /32 1.3 MHz, 3: /64 656 kHz, 4: /128 328 kHz */
  if (kademe < 0 || kademe > 4) return 0;
  SPI_TypeDef *s = kn->spi;   /* seçili kanalın SPI'si */
  s->CR1 &= ~SPI_CR1_SPE;
  s->CR1 = (s->CR1 & ~SPI_CR1_BR) | ((uint32_t)(kademe + 2) << SPI_CR1_BR_Pos);
  s->CR1 |= SPI_CR1_SPE;
  return 1;
}

int mcp_sifirla(void)
{
  cs_dusuk();
  spi(KOMUT_SIFIRLA);
  cs_yuksek();
  HAL_Delay(10);  /* osilatörün oturması */
  /* Sıfırlamadan sonra ayar modunda olmalı (CANSTAT.OPMOD = 100) */
  return (mcp_oku(CANSTAT) & 0xE0) == MCP_MOD_AYAR;
}

int mcp_hiz_ayarla(int slcan_hiz)
{
  if (slcan_hiz < 0 || slcan_hiz > 8 || HIZ_BRP[slcan_hiz] < 0) return 0;
  kn->brp = (uint8_t)HIZ_BRP[slcan_hiz];
  return 1;
}

static int mod_iste(uint8_t mod)
{
  uint32_t t0 = HAL_GetTick();
  while (HAL_GetTick() - t0 < 50) {
    /* Yazılan isteği ve gerçekleşen modu ikişer kez doğrula (çerçeve alınırken nadir okuma hatası var) */
    if (mcp_oku(CANCTRL) != mod || mcp_oku(CANCTRL) != mod) mcp_yaz(CANCTRL, mod);  /* OSM=0, ABAT=0, CLKOUT kapalı */
    if ((mcp_oku(CANSTAT) & 0xE0) == mod && (mcp_oku(CANSTAT) & 0xE0) == mod) return 1;
  }
  return 0;
}

int mcp_mod(uint8_t mod)
{
  if (!mod_iste(MCP_MOD_AYAR)) return 0;
  if (mod == MCP_MOD_AYAR) return 1;

  mcp_yaz(CNF1, (uint8_t)(0x40 | kn->brp));        /* SJW 2 tq: araç beyinlerinin farklı örnekleme noktasına daha toleranslı */
  mcp_yaz(CNF2, 0x80 | (2 << 3) | 1);          /* BTLMODE, faz1 3 tq, yayılma 2 tq */
  mcp_yaz(CNF3, 0x01);                         /* faz2 2 tq */
  mcp_yaz(RXB0CTRL, 0x64);                     /* filtre yok, her şeyi al, dolunca RXB1'e taş */
  mcp_yaz(RXB1CTRL, 0x60);
  mcp_yaz(CANINTE, 0x03);                      /* RX0IE, RX1IE (INT pini bağlıysa) */
  mcp_yaz(CANINTF, 0x00);
  mcp_yaz(EFLG, 0x00);
  return mod_iste(mod);
}

int mcp_dinlemeye_gec(void)
{
  /* Koruma için normal moddan doğrudan sadece dinlemeye (ayar moduna uğramadan, bit zamanlaması zaten ayarlı).
   * MCP2515 bekleyen gönderim bitmeden mod değiştirmez: hata yüzünden yeniden denenen çerçeve varsa geçiş
   * gecikiyordu. ABAT (CANCTRL bit 4) bütün bekleyen gönderimleri iptal eder; mod geçince ABAT bırakılır. */
  uint32_t t0 = HAL_GetTick();
  while (HAL_GetTick() - t0 < 50) {
    mcp_yaz(CANCTRL, MCP_MOD_DINLEME | 0x10);
    if ((mcp_oku(CANSTAT) & 0xE0) == MCP_MOD_DINLEME && (mcp_oku(CANSTAT) & 0xE0) == MCP_MOD_DINLEME) {
      mcp_yaz(CANCTRL, MCP_MOD_DINLEME);
      kn->tx_bekliyor = 0;
      return 1;
    }
  }
  mcp_yaz(CANCTRL, MCP_MOD_DINLEME);
  return mcp_mod(MCP_MOD_DINLEME);   /* olmadıysa eski yol: ayar modu üzerinden */
}

static void oku_dizi(uint8_t adres, uint8_t *b, int n)
{
  cs_dusuk();
  spi(KOMUT_OKU);
  spi(adres);
  for (int i = 0; i < n; i++) b[i] = spi(0x00);
  cs_yuksek();
}

static void yaz_dizi(uint8_t adres, const uint8_t *b, int n)
{
  cs_dusuk();
  spi(KOMUT_YAZ);
  spi(adres);
  for (int i = 0; i < n; i++) spi(b[i]);
  cs_yuksek();
}

static int ayni(const uint8_t *a, const uint8_t *b, int n)
{
  for (int i = 0; i < n; i++) {
    if (a[i] != b[i]) return 0;
  }
  return 1;
}

static void id_coz(const uint8_t *r, McpCerceve *c)
{
  uint32_t sid = ((uint32_t)r[0] << 3) | (r[1] >> 5);
  c->ext = (r[1] & 0x08) != 0;
  if (c->ext) {
    c->id = (sid << 18) | ((uint32_t)(r[1] & 0x03) << 16) | ((uint32_t)r[2] << 8) | r[3];
    c->rtr = (r[4] & 0x40) != 0;
  } else {
    c->id = sid;
    c->rtr = (r[1] & 0x10) != 0;
  }
  c->dlc = r[4] & 0x0F;
  if (c->dlc > 8) c->dlc = 8;
}

/* Okunan tamponda her zaman 0 olması gereken bitler: SIDL bit 2, DLC bit 7; DLC en çok 8 */
static int gecerli(const uint8_t *r)
{
  return (r[1] & 0x04) == 0 && (r[4] & 0x80) == 0 && (r[4] & 0x0F) <= 8;
}

int mcp_al(McpCerceve *c)
{
  /* Dirençsiz bağlantıda (3V sinyal, 5V MCP2515) SPI arada bir bit kaçırabilir. Bu yüzden:
   * bayrak iki kez okunup karşılaştırılır, tampon iki kez okunup aynıysa kabul edilir,
   * bayrak en son tek bit olarak silinir (READ RX BUFFER'ın kendiliğinden silmesine güvenilmez). */
  uint8_t f1 = mcp_oku(CANINTF), f2 = mcp_oku(CANINTF);
  if (f1 != f2) return 0;  /* tam o an yeni çerçeve geldi ya da okuma bozuldu: sonraki turda tekrar */
  uint8_t bayrak, adres;
  if (f1 & 0x01) { bayrak = 0x01; adres = 0x61; }       /* RXB0SIDH */
  else if (f1 & 0x02) { bayrak = 0x02; adres = 0x71; }  /* RXB1SIDH */
  else return 0;

  uint8_t a[13], b[13];
  int tamam = 0, es = 0;
  for (int dene = 0; dene < 4 && !tamam; dene++) {
    oku_dizi(adres, a, 13);
    oku_dizi(adres, b, 13);
    es = ayni(a, b, 13);
    tamam = es && gecerli(a);
  }
  bit_degistir(CANINTF, bayrak, 0x00);
  if (!tamam) {
    if (es) mcp_gecersiz++; else mcp_okuma_hatasi++;
    mcp_son_hatali[0] = f1;
    for (int i = 0; i < 13; i++) {
      mcp_son_hatali[1 + i] = a[i];
      mcp_son_hatali[14 + i] = b[i];
    }
    return 0;
  }
  id_coz(a, c);
  for (int i = 0; i < 8; i++) c->veri[i] = a[5 + i];
  return 1;
}

int mcp_gonder(const McpCerceve *c)
{
  /* Sadece TXB0: ISO-TP çerçevelerinin sırası korunsun (birden çok tampon sırayı değiştirebilir) */
  /* Önceki gönderim bitmiş olmalı: TXREQ iki ardışık okumada da 0 (tek okumaya güvenilmez) */
  uint32_t t0 = HAL_GetTick();
  while ((mcp_oku(TXB0CTRL) & 0x08) || (mcp_oku(TXB0CTRL) & 0x08)) {
    if (HAL_GetTick() - t0 > 3) return 0;
  }
  uint8_t b[13] = {0}, geri[13];
  if (c->ext) {
    b[0] = (uint8_t)(c->id >> 21);
    b[1] = (uint8_t)((((c->id >> 18) & 0x07) << 5) | 0x08 | ((c->id >> 16) & 0x03));
    b[2] = (uint8_t)(c->id >> 8);
    b[3] = (uint8_t)c->id;
  } else {
    b[0] = (uint8_t)(c->id >> 3);
    b[1] = (uint8_t)((c->id & 0x07) << 5);
    b[2] = b[3] = 0;
  }
  b[4] = (uint8_t)((c->dlc & 0x0F) | (c->rtr ? 0x40 : 0));
  int n = 5;
  if (!c->rtr) {
    for (int i = 0; i < c->dlc; i++) b[5 + i] = c->veri[i];
    n += c->dlc;
  }

  /* Araca bozuk çerçeve gitmesin: tampona yaz, geri oku, birebir aynıysa gönder */
  int tamam = 0;
  for (int dene = 0; dene < 3 && !tamam; dene++) {
    yaz_dizi(0x31, b, n);  /* TXB0SIDH */
    oku_dizi(0x31, geri, n);
    tamam = ayni(b, geri, n);
  }
  if (!tamam) {
    mcp_yazma_hatasi++;
    return 0;
  }
  bit_degistir(TXB0CTRL, 0x08, 0x08);  /* TXREQ */
  kn->tx_baslangic = HAL_GetTick();
  kn->tx_bekliyor = 1;
  return 1;
}

void mcp_gonderim_denetle(void)
{
  /* Hatta onay (ACK) veren yoksa MCP2515 sonsuza kadar yeniden dener: 100 ms sonra iptal et.
   * Sadece gerçekten gönderim başlatıldıysa ve TXREQ iki okumada da 1 ise. */
  if (!kn->tx_bekliyor || HAL_GetTick() - kn->tx_baslangic <= 100) return;
  if ((mcp_oku(TXB0CTRL) & 0x08) && (mcp_oku(TXB0CTRL) & 0x08)) {
    bit_degistir(TXB0CTRL, 0x08, 0x00);
    mcp_iptal_sayisi++;
  }
  kn->tx_bekliyor = 0;
}

uint32_t mcp_canli_okuma_testi(uint32_t tekrar)
{
  /* CAN açıkken (çerçeve alınırken) SPI okuma güvenilirliği: değişmeyen CNF kayıtlarını okur.
   * Dönüş: beklenenden farklı okunan sayısı (tek kayıt + 3 baytlık dizi okumaları). */
  uint8_t beklenen[3] = {mcp_oku(CNF3), mcp_oku(CNF2), mcp_oku(CNF1)}, d[3];
  uint32_t hata = 0;
  for (uint32_t i = 0; i < tekrar; i++) {
    if (mcp_oku(CNF2) != beklenen[1]) hata++;
    oku_dizi(CNF3, d, 3);
    if (!ayni(d, beklenen, 3)) hata++;
  }
  return hata;
}

uint8_t mcp_hata_bayraklari(void)
{
  return mcp_oku(EFLG);
}

void mcp_tasma_temizle(void)
{
  bit_degistir(EFLG, 0xC0, 0x00);  /* RX0OVR, RX1OVR */
}

int mcp_spi_testi(uint32_t tekrar, uint32_t *tekli_hata, uint32_t *dizi_hata)
{
  /* Sadece ayar modunda (CAN kapalıyken): kabul filtresi kayıtları RXF0..RXF2 (0x00-0x0B) kullanılır.
   * Filtreler kapalı (RXM=11) olduğu için içerikleri alımı etkilemez; gönderim tamponlarına dokunulmaz. */
  static const uint8_t DESEN[] = {0x55, 0xAA, 0x00, 0xFF, 0x0F, 0xF0, 0x5A, 0xA5};
  /* RXFnSIDL (0x01, 0x05, 0x09) kayıtlarında bit 4 ve bit 2 yok, hep 0 okunur: yazılan değerden çıkar */
#define TEST_MASKE(a) (((a) & 3) == 1 ? 0xEB : 0xFF)
  if ((mcp_oku(CANSTAT) & 0xE0) != MCP_MOD_AYAR) return 0;
  uint32_t h1 = 0, h2 = 0;
  for (uint32_t i = 0; i < tekrar; i++) {
    /* Tek bayt: yaz, geri oku */
    uint8_t adres = (uint8_t)(i % 12);
    uint8_t deger = (uint8_t)((DESEN[i & 7] ^ (uint8_t)(i >> 3)) & TEST_MASKE(adres));
    mcp_yaz(adres, deger);
    if (mcp_oku(adres) != deger) h1++;
    /* 12 baytlık dizi: çerçeve okuma/yazma gibi uzun aktarım */
    uint8_t yazilan[12], okunan[12];
    for (int k = 0; k < 12; k++) yazilan[k] = (uint8_t)((DESEN[(i + k) & 7] ^ (uint8_t)(i * 7 + k)) & TEST_MASKE(k));
    yaz_dizi(0x00, yazilan, 12);
    oku_dizi(0x00, okunan, 12);
    if (!ayni(yazilan, okunan, 12)) h2++;
  }
#undef TEST_MASKE
  *tekli_hata = h1;
  *dizi_hata = h2;
  return 1;
}
