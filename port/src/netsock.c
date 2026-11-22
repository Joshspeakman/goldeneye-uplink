/* Netplay: a minimal TCP socket layer.
 *
 * Kept in its own file with system headers only, so the socket headers never
 * meet the game's N64 type and libc stand-ins. netplay.c talks to it through
 * the plain C API in netsock.h. TCP with Nagle off: input-sync traffic is a
 * few bytes per tick and must arrive complete and in order. */
#include <stdio.h>
#include <string.h>

#ifdef _WIN32
#include <winsock2.h>
#include <ws2tcpip.h>
typedef SOCKET sock_t;
#define SOCK_BAD INVALID_SOCKET
#define sockClose closesocket
#else
#include <sys/types.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <netdb.h>
#include <fcntl.h>
#include <unistd.h>
#include <errno.h>
typedef int sock_t;
#define SOCK_BAD (-1)
#define sockClose close
#endif

#include "netsock.h"

static int s_ready;

static int wouldBlock(void)
{
#ifdef _WIN32
    return WSAGetLastError() == WSAEWOULDBLOCK;
#else
    return errno == EWOULDBLOCK || errno == EAGAIN || errno == EINTR;
#endif
}

static void setNonBlocking(sock_t s, int on)
{
#ifdef _WIN32
    u_long mode = on ? 1 : 0;
    ioctlsocket(s, FIONBIO, &mode);
#else
    int fl = fcntl(s, F_GETFL, 0);
    fcntl(s, F_SETFL, on ? (fl | O_NONBLOCK) : (fl & ~O_NONBLOCK));
#endif
}

static void setNoDelay(sock_t s)
{
    int one = 1;
    setsockopt(s, IPPROTO_TCP, TCP_NODELAY, (const char *)&one, sizeof one);
}

int netsockInit(void)
{
    if (s_ready) return 0;
#ifdef _WIN32
    WSADATA wsa;
    if (WSAStartup(MAKEWORD(2, 2), &wsa) != 0) return -1;
#endif
    s_ready = 1;
    return 0;
}

netsock_t netsockListen(int port)
{
    if (netsockInit() != 0) return NETSOCK_NONE;
    sock_t s = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (s == SOCK_BAD) return NETSOCK_NONE;
    int one = 1;
    setsockopt(s, SOL_SOCKET, SO_REUSEADDR, (const char *)&one, sizeof one);
    struct sockaddr_in a;
    memset(&a, 0, sizeof a);
    a.sin_family = AF_INET;
    a.sin_addr.s_addr = htonl(INADDR_ANY);
    a.sin_port = htons((unsigned short)port);
    if (bind(s, (struct sockaddr *)&a, sizeof a) != 0 || listen(s, 4) != 0) {
        sockClose(s);
        return NETSOCK_NONE;
    }
    setNonBlocking(s, 1);
    return (netsock_t)s;
}

netsock_t netsockAccept(netsock_t listener)
{
    sock_t c = accept((sock_t)listener, NULL, NULL);
    if (c == SOCK_BAD) return NETSOCK_NONE;
    setNoDelay(c);
    setNonBlocking(c, 1);
    return (netsock_t)c;
}

netsock_t netsockConnect(const char *host, int port)
{
    if (netsockInit() != 0) return NETSOCK_NONE;
    char portstr[16];
    struct addrinfo hints, *res = NULL;
    snprintf(portstr, sizeof portstr, "%d", port);
    memset(&hints, 0, sizeof hints);
    hints.ai_family = AF_INET;
    hints.ai_socktype = SOCK_STREAM;
    if (getaddrinfo(host, portstr, &hints, &res) != 0 || !res) return NETSOCK_NONE;
    sock_t s = socket(res->ai_family, res->ai_socktype, res->ai_protocol);
    if (s == SOCK_BAD) { freeaddrinfo(res); return NETSOCK_NONE; }
    if (connect(s, res->ai_addr, (int)res->ai_addrlen) != 0) {
        freeaddrinfo(res);
        sockClose(s);
        return NETSOCK_NONE;
    }
    freeaddrinfo(res);
    setNoDelay(s);
    setNonBlocking(s, 1);
    return (netsock_t)s;
}

int netsockSend(netsock_t sock, const void *buf, int len)
{
    const char *p = (const char *)buf;
    int spins = 0;
    while (len > 0) {
        int n = send((sock_t)sock, p, len, 0);
        if (n > 0) { p += n; len -= n; spins = 0; continue; }
        if (n < 0 && wouldBlock() && ++spins < 20000) continue;   /* tiny packets: the buffer frees at once */
        return -1;
    }
    return 0;
}

int netsockRecv(netsock_t sock, void *buf, int max)
{
    int n = recv((sock_t)sock, (char *)buf, max, 0);
    if (n > 0) return n;
    if (n == 0) return -1;            /* closed by the other side */
    return wouldBlock() ? 0 : -1;
}

void netsockClose(netsock_t sock)
{
    if (sock != NETSOCK_NONE) sockClose((sock_t)sock);
}
