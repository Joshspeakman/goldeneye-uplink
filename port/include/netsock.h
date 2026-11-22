#ifndef PORT_NETSOCK_H
#define PORT_NETSOCK_H

/* Netplay: minimal TCP sockets behind plain C types (see netsock.c). */
typedef long long netsock_t;
#define NETSOCK_NONE ((netsock_t)-1)

int netsockInit(void);
netsock_t netsockListen(int port);                      /* non-blocking listener, or NETSOCK_NONE */
netsock_t netsockAccept(netsock_t listener);            /* a waiting connection, or NETSOCK_NONE */
netsock_t netsockConnect(const char *host, int port);   /* blocking connect, or NETSOCK_NONE */
int netsockSend(netsock_t sock, const void *buf, int len);   /* sends everything; 0 ok, -1 lost */
int netsockRecv(netsock_t sock, void *buf, int max);         /* bytes read, 0 = nothing yet, -1 = lost */
void netsockClose(netsock_t sock);

#endif
