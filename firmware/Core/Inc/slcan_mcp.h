/*
 * SLCAN (Lawicel) köprüsü: bilgisayar <-> USART2 <-> STM32 <-> SPI2 <-> MCP2515 <-> araç CAN hattı
 */
#ifndef SLCAN_MCP_H
#define SLCAN_MCP_H

void slcan_baslat(void);   /* main.c: USER CODE 2 */
void slcan_dongu(void);    /* main.c: while (1) içinde, USER CODE 3 */

#endif
