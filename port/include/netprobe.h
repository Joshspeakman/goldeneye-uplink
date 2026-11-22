#ifndef PORT_NETPROBE_H
#define PORT_NETPROBE_H

/* Netplay groundwork (port-only): GE_NETPROBE=<file> traces per-tick
 * simulation state for run-to-run comparison. See netprobe.c. */
void netProbeTick(void);    /* game thread, once per frame */
void netProbeClose(void);   /* flush and close at exit */

#endif
