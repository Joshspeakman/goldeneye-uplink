/* Netplay: a minimal TCP socket layer.
 *
 * Kept in its own file with system headers only, so the socket headers never
 * meet the game's N64 type and libc stand-ins. netplay.c talks to it through
 * the plain C API in netsock.h. TCP with Nagle off: input-sync traffic is a
 * few bytes per tick and must arrive complete and in order. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifdef _WIN32
#include <winsock2.h>
#include <ws2tcpip.h>
typedef SOCKET sock_t;
#define SOCK_BAD INVALID_SOCKET
#define sockClose closesocket
#else
#include <sys/types.h>
#include <sys/select.h>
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
#ifdef SO_NOSIGPIPE
    /* macOS: a send after the other side closed must fail with EPIPE, not raise
     * SIGPIPE, whose default action ends the game without a word. */
    setsockopt(s, SOL_SOCKET, SO_NOSIGPIPE, (const char *)&one, sizeof one);
#endif
}

/* Linux: the same per send (macOS has no MSG_NOSIGNAL in older SDKs; SO_NOSIGPIPE above). */
#ifdef MSG_NOSIGNAL
#define SEND_FLAGS MSG_NOSIGNAL
#else
#define SEND_FLAGS 0
#endif

/* How long a connect may take before this attempt counts as failed. The game
 * thread calls it during boot and loading; a blocking connect to an address
 * that never answers would hold the game for the system's timeout (21 s on
 * Windows, longer on macOS). */
#define CONNECT_TIMEOUT_MS 3000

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
    setNoDelay(s);
    setNonBlocking(s, 1);
    if (connect(s, res->ai_addr, (int)res->ai_addrlen) != 0) {
#ifdef _WIN32
        int pending = WSAGetLastError() == WSAEWOULDBLOCK;
#else
        int pending = errno == EINPROGRESS;
#endif
        int ok = 0;
        if (pending) {
            fd_set wr, ex;
            struct timeval tv;
            FD_ZERO(&wr);
            FD_ZERO(&ex);
            FD_SET(s, &wr);
            FD_SET(s, &ex);
            tv.tv_sec = CONNECT_TIMEOUT_MS / 1000;
            tv.tv_usec = (CONNECT_TIMEOUT_MS % 1000) * 1000;
            if (select((int)s + 1, NULL, &wr, &ex, &tv) > 0 && FD_ISSET(s, &wr) && !FD_ISSET(s, &ex)) {
                int err = 0;
                socklen_t len = sizeof err;
                ok = getsockopt(s, SOL_SOCKET, SO_ERROR, (char *)&err, &len) == 0 && err == 0;
            }
        }
        if (!ok) {
            freeaddrinfo(res);
            sockClose(s);
            return NETSOCK_NONE;
        }
    }
    freeaddrinfo(res);
    if (getenv("GE_NETTRACE")) fprintf(stderr, "netsock: connected %lld\n", (long long)s);
    return (netsock_t)s;
}

/* A connect that never waits: Begin starts it (NETSOCK_NONE if it failed at
 * once), Check says whether it has finished: 1 connected, 0 still going, -1
 * failed (the socket is then closed). For the game thread during boot and
 * loading, where a waiting connect would stall the frames. */
netsock_t netsockConnectBegin(const char *host, int port)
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
    setNoDelay(s);
    setNonBlocking(s, 1);
    if (connect(s, res->ai_addr, (int)res->ai_addrlen) != 0) {
#ifdef _WIN32
        int pending = WSAGetLastError() == WSAEWOULDBLOCK;
#else
        int pending = errno == EINPROGRESS;
#endif
        if (!pending) { freeaddrinfo(res); sockClose(s); return NETSOCK_NONE; }
    }
    freeaddrinfo(res);
    return (netsock_t)s;
}

int netsockConnectCheck(netsock_t sock)
{
    sock_t s = (sock_t)sock;
    fd_set wr, ex;
    struct timeval tv = { 0, 0 };
    FD_ZERO(&wr);
    FD_ZERO(&ex);
    FD_SET(s, &wr);
    FD_SET(s, &ex);
    int r = select((int)s + 1, NULL, &wr, &ex, &tv);
    if (r == 0) return 0;
    if (r > 0 && FD_ISSET(s, &wr) && !FD_ISSET(s, &ex)) {
        int err = 0;
        socklen_t len = sizeof err;
        if (getsockopt(s, SOL_SOCKET, SO_ERROR, (char *)&err, &len) == 0 && err == 0) {
            if (getenv("GE_NETTRACE")) fprintf(stderr, "netsock: connected %lld\n", (long long)s);
            return 1;
        }
    }
    sockClose(s);
    return -1;
}

/* After a last message: no more sending (FIN after it), so the other side reads
 * the message before it sees the connection end. */
void netsockShutdownSend(netsock_t sock)
{
#ifdef _WIN32
    if (sock != NETSOCK_NONE) shutdown((sock_t)sock, SD_SEND);
#else
    if (sock != NETSOCK_NONE) shutdown((sock_t)sock, SHUT_WR);
#endif
}

/* Closes after a last message without losing it: no more sending, then what
 * still arrives is read and dropped until the other side closes (or `ms` pass).
 * A plain close with unread data waiting is abortive on Windows: the connection
 * is reset and a message still in the send queue (the BYE) can be lost. */
void netsockCloseGraceful(netsock_t sock, int ms)
{
    char buf[4096];
    if (sock == NETSOCK_NONE) return;
    netsockShutdownSend(sock);
    for (int waited = 0; waited < ms; waited += 10) {
        fd_set rd;
        struct timeval tv = { 0, 10000 };
        FD_ZERO(&rd);
        FD_SET((sock_t)sock, &rd);
        if (select((int)sock + 1, &rd, NULL, NULL, &tv) > 0) {
            int n = recv((sock_t)sock, buf, sizeof buf, 0);
            if (n <= 0 && !(n < 0 && wouldBlock())) break;      /* the other side closed, or the connection is gone */
        }
    }
    netsockClose(sock);
}

int netsockSend(netsock_t sock, const void *buf, int len)
{
    const char *p = (const char *)buf;
    int spins = 0;
    while (len > 0) {
        int n = send((sock_t)sock, p, len, SEND_FLAGS);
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
    if (getenv("GE_NETTRACE")) fprintf(stderr, "netsock: close %lld\n", (long long)sock);
    if (sock != NETSOCK_NONE) sockClose((sock_t)sock);
}
