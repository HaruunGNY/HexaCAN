/*
 * MCP2515 CAN denetleyici sürücüsü (kanal 1 SPI2, kanal 2 SPI3; aktarım doğrudan kayıtlarla, ayarlar obd2.ioc'den)
 *
 * Bağlantı (STM32F4 Discovery -> MCP2515 modülü, dirençsiz doğrudan), pin adları main.h'de:
 *   PB13 MCP_SCK -> SCK      PB15 MCP_SI -> SI      PB14 MCP_SO <- SO
 *   PB12 MCP_CS  -> CS       PB11 MCP_INT <- INT (isteğe bağlı)     5V -> VCC, GND -> GND
 * İkinci MCP2515 (ikinci CAN hattı): VCC/GND/SCK/SI/SO birinciyle ortak, CS -> PD8 (MCP2_CS)
 * SPI2 / SPI3: ana mod, mod 0, 42 MHz / 16 = 2.6 MHz (obd2.ioc). Modülün kristali 8 MHz ("8.000").
 */
#ifndef MCP2515_H
#define MCP2515_H

#include <stdint.h>

/* MCP2515 çalışma modları (CANCTRL.REQOP) */
#define MCP_MOD_NORMAL     0x00
#define MCP_MOD_UYKU       0x20
#define MCP_MOD_DONGU      0x40  /* iç döngü: gönderilen çerçeve içeride geri döner, hatta bir şey çıkmaz */
#define MCP_MOD_DINLEME    0x60  /* sadece dinleme: hatta hiçbir bit (ACK bile) göndermez */
#define MCP_MOD_AYAR       0x80

typedef struct {
  uint32_t id;
  uint8_t ext, rtr, dlc;
  uint8_t veri[8];
} McpCerceve;

void mcp_kanal_sec(int kanal);               /* 0 = birinci MCP2515 (CS PB12), 1 = ikinci (CS PD8); sonraki çağrılar bu kanala */
void mcp_spi_baslat(int acik_kanal);        /* MX_SPI2_Init'ten sonra; acik_kanal=1: SCK/SI/CS open-drain (5V'a dış pull-up ile) */
int mcp_sifirla(void);                       /* 1 = MCP2515 cevap verdi ve ayar modunda */
int mcp_hiz_ayarla(int slcan_hiz);           /* S0..S8; 0 = bu kristalle desteklenmiyor */
int mcp_mod(uint8_t mod);                    /* 1 = istenen moda geçti */
int mcp_dinlemeye_gec(void);                 /* koruma: bekleyen gönderimleri iptal edip doğrudan sadece dinleme */
int mcp_al(McpCerceve *c);                   /* 1 = çerçeve alındı */
int mcp_gonder(const McpCerceve *c);         /* 1 = gönderim kuyruğa alındı */
void mcp_gonderim_denetle(void);             /* takılı kalan gönderimi zaman aşımında iptal eder */
uint8_t mcp_hata_bayraklari(void);           /* EFLG */
void mcp_tasma_temizle(void);
uint8_t mcp_oku(uint8_t adres);
void mcp_yaz(uint8_t adres, uint8_t deger);
int mcp_spi_testi(uint32_t tekrar, uint32_t *tekli_hata, uint32_t *dizi_hata);  /* sadece ayar modunda; 0 = yapılamadı */
uint32_t mcp_canli_okuma_testi(uint32_t tekrar);  /* CAN açıkken sabit kayıtları okur; dönüş = hatalı okuma */
int mcp_spi_hizi(int kademe);               /* 0..4: 5.3 / 2.6 / 1.3 MHz / 656 / 328 kHz */
extern volatile uint32_t mcp_iptal_sayisi, mcp_okuma_hatasi, mcp_yazma_hatasi, mcp_gecersiz;
extern uint8_t mcp_son_hatali[27];

#endif
