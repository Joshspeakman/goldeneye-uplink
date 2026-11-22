#ifndef PORT_NETPLAY_H
#define PORT_NETPLAY_H

/* Input-sync netplay (port-only). See netplay.c. */
int netplayActive(void);      /* a netplay mode is switched on */
int netplayFixedStep(void);   /* frametiming.c: force a time step of exactly 1 */
void netplayGameTick(void);   /* game thread, once per frame */
long netplayTick(void);       /* current match tick, -1 outside a match */
void netplayShutdown(void);   /* exit: log a summary */

#endif
