#ifndef PORT_NETSOCK_H
#define PORT_NETSOCK_H

/* Netplay: minimal TCP sockets behind plain C types (see netsock.c). */
typedef long long netsock_t;
#define NETSOCK_NONE ((netsock_t)-1)

int netsockInit(void);
netsock_t netsockListen(int port);                      /* non-blocking listener, or NETSOCK_NONE */
netsock_t netsockAccept(netsock_t listener);            /* a waiting connection, or NETSOCK_NONE */
netsock_t netsockConnect(const char *host, int port);   /* connect, at most 3 s, or NETSOCK_NONE */
netsock_t netsockConnectBegin(const char *host, int port);   /* start a connect that never waits, or NETSOCK_NONE */
int netsockConnectCheck(netsock_t sock);                     /* 1 connected, 0 still going, -1 failed (closed) */
void netsockShutdownSend(netsock_t sock);                    /* no more sending: FIN after what was sent */
void netsockCloseGraceful(netsock_t sock, int ms);          /* shut down sending, drain until the other side closes, close */
int netsockSend(netsock_t sock, const void *buf, int len);   /* sends everything; 0 ok, -1 lost */
int netsockRecv(netsock_t sock, void *buf, int max);         /* bytes read, 0 = nothing yet, -1 = lost */
void netsockClose(netsock_t sock);

#endif
