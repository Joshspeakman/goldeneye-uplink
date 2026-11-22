/* Input-sync netplay, port layer.
 *
 * The game already has an input record / replay path: its attract demos are
 * recorded controller samples played back through joySetPlaybackFunc(), with
 * a fixed per-frame time step and a random-seed check (src/game/ramromreplay.c).
 * Netplay is the same thing live: once a multiplayer match is running, every
 * frame is one "tick", the tick's four controller samples come from this file
 * instead of the pad poll, and the time step is always 1. The simulation then
 * depends only on the match's starting state and the per-tick inputs, so
 * several PCs can run the same match and exchange nothing but inputs.
 *
 * Roles (environment variables for now; a lobby comes later):
 *   GE_NETHOST=<port>[,<clients>]  host: owns player 1, waits for <clients>
 *                                  (default 1) to join, and is the sequencer:
 *                                  it gathers every player's input for a tick
 *                                  and sends the finished tick to everyone.
 *   GE_NETJOIN=<address>:<port>    client: sends its own input, runs a tick
 *                                  only when the host's copy of it arrives.
 *   GE_NETDELAY=<ticks>            host: ticks between pressing and acting
 *                                  (default 2). Hides the network round trip.
 *   GE_NETSEED=<n>                 host: fixed match seed (tests).
 *   GE_NETFUZZ=<seed>              test input: this PC's players are driven by
 *                                  a generator keyed on (seed, player, tick)
 *                                  instead of the pad. Alone it runs a whole
 *                                  match offline (the drift test).
 *
 * Every PC computes a state hash each tick; clients send theirs to the host
 * every 32 ticks and a mismatch is logged as a desync.
 *
 * What must match between PCs: the build, the ROM, the match settings, and the
 * picture shape and field of view (both feed aiming and projectiles; measured
 * 2026-11-22). Resolution, draw distance, fog and HUD scale are free.
 *
 * Outside a match (boot, menus, loading) the local pad snapshot is passed
 * straight through, so the front end behaves as before. Game sources are not
 * changed apart from one PORT-block line in frametiming.c that asks
 * netplayFixedStep(). All socket work happens on the game thread, inside the
 * playback hook. Inert unless one of the variables is set. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <SDL.h>
#include <ultra64.h>
#include <bondconstants.h>
#include <bondtypes.h>
#include "joy.h"
#include "player.h"
#include "system.h"
#include "netsock.h"
#include "netplay.h"

/* OSContPad has a field called errno; SDL.h pulls in the C library macro of
 * the same name. This file never uses the C one. */
#undef errno

extern u64 g_randomSeed;
extern s32 joyGetContDataIndex(void);   /* joy.c; not in joy.h */
extern s32 currentFrameCounter, previousFrameCounter, halfFrameCounter, isFrameCounterOdd;
extern void portContLatest(OSContPad *out);   /* libultra.c: the pad poll's latest snapshot */

#define NET_MAGIC   0x4E374547u   /* "GE7N" */
#define NET_PROTO   1
#define RING        256           /* ticks kept; must exceed delay + any lead */
#define MAXPEERS    3
#define WAIT_LOST_MS 20000

enum { MSG_HELLO = 1, MSG_WELCOME, MSG_INPUT, MSG_FRAME, MSG_CHECK };
static const int kMsgSize[] = { 0, 7, 12, 10, 21, 9 };   /* including the type byte */

enum { ROLE_OFFLINE = 0, ROLE_HOST, ROLE_CLIENT };

struct peer {
    netsock_t sock;
    int alive;
    int slot;                 /* player slot this peer owns (host side) */
    int helloOk;
    unsigned char rx[512];
    int rxLen;
};

static int s_mode;            /* 0 = unchecked, 1 = on, -1 = off */
static int s_role;
static int s_fuzz;
static u32 s_fuzzSeed;
static int s_installed;
static long s_tick = -1;      /* match tick; -1 = no match running */

static int s_port;
static char s_joinHost[128];
static int s_wantClients = 1;
static netsock_t s_listen = NETSOCK_NONE;
static struct peer s_peers[MAXPEERS];   /* host: the clients; client: [0] is the host */
static int s_peerCount;
static int s_delay = 2;
static u64 s_seed;
static int s_haveSeedEnv;
static int s_mySlot;
static int s_players;
static int s_welcome;         /* client: WELCOME received */

static OSContPad s_in[RING][MAXCONTROLLERS];
static unsigned char s_have[RING][MAXCONTROLLERS];
static long s_inTick[RING];
static long s_frameTick[RING];          /* client: tick whose finished frame sits in s_in[] */
static u32 s_hash[RING];
static long s_hashTick[RING];
static u32 s_peerHash[RING];            /* host: a client's hash that arrived before ours existed */
static long s_peerHashTick[RING];
static int s_peerHashSlot[RING];
static long s_desyncs;
static long s_checks;

/* ---- setup ------------------------------------------------------------- */

static void modeInit(void)
{
    const char *f = getenv("GE_NETFUZZ");
    const char *h = getenv("GE_NETHOST");
    const char *j = getenv("GE_NETJOIN");
    const char *d = getenv("GE_NETDELAY");
    const char *sd = getenv("GE_NETSEED");

    s_mode = -1;
    if (f && f[0]) { s_fuzz = 1; s_fuzzSeed = (u32)strtol(f, NULL, 0); s_mode = 1; }
    if (d && d[0]) { s_delay = (int)strtol(d, NULL, 0); if (s_delay < 1) s_delay = 1; if (s_delay > 30) s_delay = 30; }
    if (sd && sd[0]) { s_seed = (u64)strtol(sd, NULL, 0); s_haveSeedEnv = 1; }
    if (h && h[0]) {
        const char *comma = strchr(h, ',');
        s_port = (int)strtol(h, NULL, 0);
        if (comma) s_wantClients = (int)strtol(comma + 1, NULL, 0);
        if (s_wantClients < 1) s_wantClients = 1;
        if (s_wantClients > MAXPEERS) s_wantClients = MAXPEERS;
        s_listen = netsockListen(s_port);
        if (s_listen == NETSOCK_NONE) {
            sysLogPrintf(LOG_ERROR, "netplay: cannot listen on port %d; netplay off", s_port);
        } else {
            s_role = ROLE_HOST;
            s_mode = 1;
            sysLogPrintf(LOG_INFO, "netplay: hosting on port %d, waiting for %d player(s) at match start", s_port, s_wantClients);
        }
    } else if (j && j[0]) {
        const char *colon = strrchr(j, ':');
        if (colon && (size_t)(colon - j) < sizeof s_joinHost) {
            memcpy(s_joinHost, j, (size_t)(colon - j));
            s_joinHost[colon - j] = 0;
            s_port = (int)strtol(colon + 1, NULL, 0);
            s_role = ROLE_CLIENT;
            s_mode = 1;
            sysLogPrintf(LOG_INFO, "netplay: will join %s port %d at match start", s_joinHost, s_port);
        } else {
            sysLogPrintf(LOG_ERROR, "netplay: GE_NETJOIN must be <address>:<port>; netplay off");
        }
    }
    if (s_mode == 1 && s_fuzz)
        sysLogPrintf(LOG_INFO, "netplay: this PC's players use generated test input, seed %u (GE_NETFUZZ)", (unsigned)s_fuzzSeed);
}

int netplayActive(void)
{
    if (s_mode == 0) modeInit();
    return s_mode == 1;
}

/* Own-screen view: this PC shows one player full screen instead of the split
 * screen. On for a hosted or joined match (the local player), or forced for
 * testing with GE_NETVIEW=<player 1-4>, which works without any network. */
static int s_viewEnv = -2;    /* -2 = unchecked, -1 = unset, else the slot */

static int viewSlot(void)
{
    if (s_viewEnv == -2) {
        const char *v = getenv("GE_NETVIEW");
        s_viewEnv = -1;
        if (v && v[0] >= '1' && v[0] <= '4') s_viewEnv = v[0] - '1';
    }
    if (s_viewEnv >= 0) return s_viewEnv;
    if (netplayActive() && s_role != ROLE_OFFLINE) return s_mySlot;
    return -1;
}

/* bondview2.c: 1 = lay every player's view out as the whole screen. */
int netplayOwnScreen(void)
{
    return viewSlot() >= 0;
}

/* lv.c: 1 = process this player's pass but do not show it. */
int netplayHidesPlayer(int playernum)
{
    int v = viewSlot();
    return v >= 0 && playernum != v;
}

/* frametiming.c: 1 = this frame advances the simulation by exactly one step. */
int netplayFixedStep(void)
{
    return netplayActive();
}

long netplayTick(void)
{
    return s_tick;
}

/* ---- input sources ------------------------------------------------------ */

static u32 mix(u32 x)
{
    x ^= x >> 16; x *= 0x7feb352dU;
    x ^= x >> 15; x *= 0x846ca68bU;
    x ^= x >> 16;
    return x;
}

/* A pad state that depends only on (seed, player, tick): look around, walk,
 * strafe, fire, aim and change weapon in three-quarter-second segments. Start
 * is never pressed (pausing gets its own test). */
static void fuzzPad(int player, long tick, OSContPad *pad)
{
    static const s8 turn[8] = { -70, -40, -15, 0, 0, 15, 40, 70 };
    static const s8 pitch[4] = { -30, 0, 0, 30 };
    long seg = tick / 45;
    u32 r = mix(s_fuzzSeed ^ mix((u32)player * 0x9e3779b9U + (u32)seg));
    u16 b = 0;

    pad->stick_x = turn[r & 7];
    pad->stick_y = pitch[(r >> 3) & 3];
    if (((r >> 5) & 7) < 5) b |= U_CBUTTONS;            /* walk forward most of the time */
    else if (((r >> 5) & 7) == 5) b |= D_CBUTTONS;
    if (((r >> 8) & 7) == 0) b |= L_CBUTTONS;
    if (((r >> 8) & 7) == 1) b |= R_CBUTTONS;
    if ((r >> 11) & 1) b |= Z_TRIG;                     /* fire half the time */
    if (((r >> 12) & 7) == 0) b |= R_TRIG;              /* aim */
    if (tick % 45 == 0) {                               /* one-tick presses at a segment start */
        if (((r >> 15) & 7) == 0) b |= A_BUTTON;        /* next weapon */
        if (((r >> 18) & 7) == 0) b |= B_BUTTON;        /* use / reload */
    }
    pad->button = b;
    pad->errno = 0;
}

/* This PC's input for one of the slots it owns. `own` is the slot the local
 * player sits in; any other slot the host fills is a seat nobody joined. */
static void localPad(int slot, int own, long tick, OSContPad *pad)
{
    memset(pad, 0, sizeof *pad);
    if (s_fuzz) {
        fuzzPad(slot, tick, pad);
    } else if (slot == own) {
        OSContPad now[MAXCONTROLLERS];
        portContLatest(now);
        pad->button = now[0].button;     /* the local player always uses this PC's first controller */
        pad->stick_x = now[0].stick_x;
        pad->stick_y = now[0].stick_y;
    }
}

/* ---- wire format --------------------------------------------------------- */

static void put32(unsigned char *p, u32 v) { p[0] = (unsigned char)v; p[1] = (unsigned char)(v >> 8); p[2] = (unsigned char)(v >> 16); p[3] = (unsigned char)(v >> 24); }
static u32 get32(const unsigned char *p) { return (u32)p[0] | ((u32)p[1] << 8) | ((u32)p[2] << 16) | ((u32)p[3] << 24); }
static void putPad(unsigned char *p, const OSContPad *pad) { p[0] = (unsigned char)pad->button; p[1] = (unsigned char)(pad->button >> 8); p[2] = (unsigned char)pad->stick_x; p[3] = (unsigned char)pad->stick_y; }
static void getPad(const unsigned char *p, OSContPad *pad) { pad->button = (u16)(p[0] | (p[1] << 8)); pad->stick_x = (s8)p[2]; pad->stick_y = (s8)p[3]; pad->errno = 0; }

static void peerLost(struct peer *pr, const char *why)
{
    if (!pr->alive) return;
    pr->alive = 0;
    netsockClose(pr->sock);
    pr->sock = NETSOCK_NONE;
    if (s_role == ROLE_HOST)
        sysLogPrintf(LOG_ERROR, "netplay: player %d disconnected (%s); their player now stands still", pr->slot + 1, why);
    else
        sysLogPrintf(LOG_ERROR, "netplay: lost the host (%s); the match continues on this PC only", why);
}

static void peerSend(struct peer *pr, const unsigned char *msg, int len)
{
    if (pr->alive && netsockSend(pr->sock, msg, len) != 0) peerLost(pr, "send failed");
}

static void setInput(long tick, int slot, const OSContPad *pad)
{
    int i = (int)(tick % RING);
    if (s_inTick[i] != tick) {
        s_inTick[i] = tick;
        memset(s_have[i], 0, sizeof s_have[i]);
        memset(s_in[i], 0, sizeof s_in[i]);
    }
    s_in[i][slot] = *pad;
    s_have[i][slot] = 1;
}

static void checkHash(long tick, u32 theirs, int slot)
{
    int i = (int)(tick % RING);
    if (s_hashTick[i] == tick) {
        s_checks++;
        if (s_hash[i] != theirs) {
            if (s_desyncs++ < 5)
                sysLogPrintf(LOG_ERROR, "netplay: DESYNC at tick %ld: host %08x, player %d %08x", tick, (unsigned)s_hash[i], slot + 1, (unsigned)theirs);
        }
    } else {              /* ours is not computed yet: keep theirs until it is */
        s_peerHash[i] = theirs;
        s_peerHashTick[i] = tick;
        s_peerHashSlot[i] = slot;
    }
}

static void handleMsg(struct peer *pr, const unsigned char *m)
{
    switch (m[0]) {
    case MSG_HELLO:
        if (get32(m + 1) == NET_MAGIC && (m[5] | (m[6] << 8)) == NET_PROTO) pr->helloOk = 1;
        else peerLost(pr, "not this game or a different netplay version");
        break;
    case MSG_WELCOME:
        if (s_role == ROLE_CLIENT) {
            s_mySlot = m[1];
            s_players = m[2];
            s_delay = m[3];
            s_seed = (u64)get32(m + 4) | ((u64)get32(m + 8) << 32);
            s_welcome = 1;
        }
        break;
    case MSG_INPUT:
        if (s_role == ROLE_HOST && m[5] == pr->slot) {
            OSContPad pad;
            getPad(m + 6, &pad);
            setInput((long)get32(m + 1), pr->slot, &pad);
        }
        break;
    case MSG_FRAME:
        if (s_role == ROLE_CLIENT) {
            long tick = (long)get32(m + 1);
            int i = (int)(tick % RING);
            for (int s = 0; s < MAXCONTROLLERS; s++) getPad(m + 5 + s * 4, &s_in[i][s]);
            s_frameTick[i] = tick;
        }
        break;
    case MSG_CHECK:
        if (s_role == ROLE_HOST) checkHash((long)get32(m + 1), get32(m + 5), pr->slot);
        break;
    default:
        break;
    }
}

static void pump(void)
{
    for (int p = 0; p < s_peerCount; p++) {
        struct peer *pr = &s_peers[p];
        if (!pr->alive) continue;
        for (;;) {
            int n = netsockRecv(pr->sock, pr->rx + pr->rxLen, (int)sizeof pr->rx - pr->rxLen);
            if (n < 0) { peerLost(pr, "connection closed"); break; }
            if (n == 0) break;
            pr->rxLen += n;
            int off = 0;
            while (pr->alive && off < pr->rxLen) {
                int type = pr->rx[off];
                if (type < MSG_HELLO || type > MSG_CHECK) { peerLost(pr, "bad data"); break; }
                if (pr->rxLen - off < kMsgSize[type]) break;
                handleMsg(pr, pr->rx + off);
                off += kMsgSize[type];
            }
            if (!pr->alive) break;
            memmove(pr->rx, pr->rx + off, (size_t)(pr->rxLen - off));
            pr->rxLen -= off;
        }
    }
}

/* ---- match start ---------------------------------------------------------- */

static int matchLive(void)
{
    s32 n = getPlayerCount();
    return n >= 2 && n <= MAXCONTROLLERS && g_playerPointers[0] && g_playerPointers[0]->prop;
}

static void hostGather(void)
{
    Uint32 start = SDL_GetTicks(), lastLog = start;
    sysLogPrintf(LOG_INFO, "netplay: match loaded, waiting for %d player(s) to join", s_wantClients);
    for (;;) {
        netsock_t c;
        int ready = 0;
        while (s_peerCount < s_wantClients && (c = netsockAccept(s_listen)) != NETSOCK_NONE) {
            struct peer *pr = &s_peers[s_peerCount];
            memset(pr, 0, sizeof *pr);
            pr->sock = c;
            pr->alive = 1;
            pr->slot = s_peerCount + 1;
            s_peerCount++;
            sysLogPrintf(LOG_INFO, "netplay: a player connected, takes seat %d", pr->slot + 1);
        }
        pump();
        for (int p = 0; p < s_peerCount; p++) if (s_peers[p].alive && s_peers[p].helloOk) ready++;
        if (ready >= s_wantClients) break;
        if (SDL_GetTicks() - start > 180000) {
            sysLogPrintf(LOG_ERROR, "netplay: gave up waiting after 3 minutes; starting with %d of %d", ready, s_wantClients);
            break;
        }
        if (SDL_GetTicks() - lastLog > 10000) { lastLog = SDL_GetTicks(); sysLogPrintf(LOG_INFO, "netplay: still waiting for players (%d of %d)", ready, s_wantClients); }
        SDL_Delay(5);
    }
    if (!s_haveSeedEnv) s_seed = ((u64)SDL_GetPerformanceCounter() * 0x9E3779B97F4A7C15ULL) ^ (u64)SDL_GetTicks();
    for (int p = 0; p < s_peerCount; p++) {
        unsigned char m[12];
        m[0] = MSG_WELCOME;
        m[1] = (unsigned char)s_peers[p].slot;
        m[2] = (unsigned char)s_players;
        m[3] = (unsigned char)s_delay;
        put32(m + 4, (u32)s_seed);
        put32(m + 8, (u32)(s_seed >> 32));
        peerSend(&s_peers[p], m, sizeof m);
    }
    s_mySlot = 0;
}

static void clientJoin(void)
{
    Uint32 start = SDL_GetTicks();
    struct peer *pr = &s_peers[0];
    unsigned char m[7];

    memset(pr, 0, sizeof *pr);
    pr->sock = NETSOCK_NONE;
    sysLogPrintf(LOG_INFO, "netplay: match loaded, joining %s port %d", s_joinHost, s_port);
    while (pr->sock == NETSOCK_NONE) {
        pr->sock = netsockConnect(s_joinHost, s_port);
        if (pr->sock != NETSOCK_NONE) break;
        if (SDL_GetTicks() - start > 180000) {
            sysLogPrintf(LOG_ERROR, "netplay: could not reach the host in 3 minutes; playing on this PC only");
            s_role = ROLE_OFFLINE;
            return;
        }
        SDL_Delay(250);
    }
    pr->alive = 1;
    s_peerCount = 1;
    m[0] = MSG_HELLO;
    put32(m + 1, NET_MAGIC);
    m[5] = (unsigned char)NET_PROTO;
    m[6] = 0;
    peerSend(pr, m, sizeof m);
    while (pr->alive && !s_welcome) {
        pump();
        if (SDL_GetTicks() - start > 240000) { peerLost(pr, "no answer from the host"); break; }
        SDL_Delay(2);
    }
    if (!pr->alive) { s_role = ROLE_OFFLINE; return; }
    if (s_players != getPlayerCount())
        sysLogPrintf(LOG_ERROR, "netplay: the host's match has %d players, this one has %d; the PCs will not stay in step",
                     s_players, (int)getPlayerCount());
    sysLogPrintf(LOG_INFO, "netplay: joined as player %d of %d, input delay %d ticks", s_mySlot + 1, s_players, s_delay);
}

/* Everything the simulation reads that the road to this frame could have left
 * different between PCs is set to a fixed value on the match's first tick. */
static void matchStart(void)
{
    static const OSContPad none;

    s_players = (int)getPlayerCount();
    s_desyncs = s_checks = 0;
    for (int i = 0; i < RING; i++) s_inTick[i] = s_frameTick[i] = s_hashTick[i] = s_peerHashTick[i] = -1;
    if (s_role == ROLE_HOST) hostGather();
    else if (s_role == ROLE_CLIENT) clientJoin();
    if (s_role == ROLE_OFFLINE) {
        if (!s_haveSeedEnv) s_seed = s_fuzzSeed;
        s_mySlot = 0;
    }
    /* Nobody has pressed anything for the first `delay` ticks. */
    if (s_role != ROLE_CLIENT)
        for (long t = 0; t < s_delay; t++)
            for (int s = 0; s < MAXCONTROLLERS; s++) setInput(t, s, &none);

    g_randomSeed = 0x00C0FFEE12345678ULL ^ s_seed;
    currentFrameCounter = 0;
    previousFrameCounter = -1;
    halfFrameCounter = 0;
    isFrameCounterOdd = 0;
    sysLogPrintf(LOG_INFO, "netplay: match started, %d players, this PC is player %d, tick 0", s_players, s_mySlot + 1);
}

/* ---- one tick ---------------------------------------------------------------- */

static u32 stateHash(void)
{
    u32 h = 0x811c9dc5U ^ (u32)g_randomSeed ^ (u32)(g_randomSeed >> 32);
    for (int i = 0; i < s_players; i++) {
        struct player *p = g_playerPointers[i];
        u32 v[7];
        if (!p || !p->prop) continue;
        memcpy(&v[0], &p->prop->pos.f[0], 4);
        memcpy(&v[1], &p->prop->pos.f[1], 4);
        memcpy(&v[2], &p->prop->pos.f[2], 4);
        memcpy(&v[3], &p->vv_theta, 4);
        memcpy(&v[4], &p->vv_verta, 4);
        memcpy(&v[5], &p->bondhealth, 4);
        memcpy(&v[6], &p->bondarmour, 4);
        for (int k = 0; k < 7; k++) h = mix(h ^ v[k]);
    }
    return h;
}

static int hostHasTick(long tick)
{
    int i = (int)(tick % RING);
    if (s_inTick[i] != tick) return 0;
    for (int p = 0; p < s_peerCount; p++)
        if (s_peers[p].alive && !s_have[i][s_peers[p].slot]) return 0;
    return 1;
}

/* Blocks the game thread until this tick's inputs are complete. */
static void waitForTick(long tick)
{
    Uint32 start = SDL_GetTicks();
    int warned = 0;
    for (;;) {
        pump();
        if (s_role == ROLE_HOST) {
            if (hostHasTick(tick)) return;
        } else {
            if (s_frameTick[tick % RING] == tick) return;
            if (!s_peers[0].alive) return;
        }
        if (!warned && SDL_GetTicks() - start > 3000) {
            warned = 1;
            sysLogPrintf(LOG_WARNING, "netplay: waiting on the network at tick %ld", tick);
        }
        if (SDL_GetTicks() - start > WAIT_LOST_MS) {
            for (int p = 0; p < s_peerCount; p++) {
                struct peer *pr = &s_peers[p];
                if (!pr->alive) continue;
                if (s_role == ROLE_CLIENT || !s_have[tick % RING][pr->slot]) peerLost(pr, "no data for 20 seconds");
            }
            if (s_role == ROLE_CLIENT) return;
        }
        SDL_Delay(1);
    }
}

static void runTick(OSContPad *pads)
{
    long t = s_tick;
    int i = (int)(t % RING);
    u32 h = stateHash();

    s_hash[i] = h;
    s_hashTick[i] = t;

    if (s_role == ROLE_HOST) {
        OSContPad pad;
        unsigned char m[21];
        if (s_peerHashTick[i] == t) checkHash(t, s_peerHash[i], s_peerHashSlot[i]);
        for (int s = 0; s < s_players; s++) {            /* every seat no connected player owns */
            int owned = 0;
            for (int p = 0; p < s_peerCount; p++) if (s_peers[p].alive && s_peers[p].slot == s) owned = 1;
            if (owned) continue;
            localPad(s, 0, t, &pad);
            setInput(t + s_delay, s, &pad);
        }
        waitForTick(t);
        if (s_inTick[i] != t) { s_inTick[i] = t; memset(s_in[i], 0, sizeof s_in[i]); }
        m[0] = MSG_FRAME;
        put32(m + 1, (u32)t);
        for (int s = 0; s < MAXCONTROLLERS; s++) putPad(m + 5 + s * 4, &s_in[i][s]);
        for (int p = 0; p < s_peerCount; p++) peerSend(&s_peers[p], m, sizeof m);
        memcpy(pads, s_in[i], sizeof s_in[i]);
    } else if (s_role == ROLE_CLIENT) {
        OSContPad pad;
        unsigned char m[10];
        localPad(s_mySlot, s_mySlot, t, &pad);
        m[0] = MSG_INPUT;
        put32(m + 1, (u32)(t + s_delay));
        m[5] = (unsigned char)s_mySlot;
        putPad(m + 6, &pad);
        peerSend(&s_peers[0], m, sizeof m);
        if ((t & 31) == 0) {
            unsigned char c[9];
            c[0] = MSG_CHECK;
            put32(c + 1, (u32)t);
            put32(c + 5, h);
            peerSend(&s_peers[0], c, sizeof c);
        }
        waitForTick(t);
        if (s_frameTick[i] == t) memcpy(pads, s_in[i], sizeof s_in[i]);
        else memset(pads, 0, sizeof(OSContPad) * MAXCONTROLLERS);   /* host gone: everyone else stands still */
    } else {
        for (int s = 0; s < s_players; s++) localPad(s, 0, t, &pads[s]);
    }
}

/* The game's own playback hook (joy.c joyConsumeSamplesWrapper, game thread,
 * once per frame): write one sample after `last` and return its index. */
static s32 netPlayback(struct contsample *samples, s32 last)
{
    OSContPad pads[MAXCONTROLLERS];

    last = (last + 1) % CONTSAMPLE_LEN;
    memset(pads, 0, sizeof pads);
    if (!matchLive()) {
        if (s_tick >= 0) {
            sysLogPrintf(LOG_INFO, "netplay: match ended after %ld ticks; %ld state checks, %ld mismatches", s_tick, s_checks, s_desyncs);
            for (int p = 0; p < s_peerCount; p++) if (s_peers[p].alive) { netsockClose(s_peers[p].sock); s_peers[p].alive = 0; }
            s_peerCount = 0;
            s_welcome = 0;
        }
        s_tick = -1;
        portContLatest(pads);
    } else {
        if (s_tick < 0) { matchStart(); s_tick = 0; }
        runTick(pads);
        s_tick++;
    }
    memcpy(samples[last].pads, pads, sizeof pads);
    return last;
}

/* Game thread, once per frame (libultra.c). Keeps the playback hook in place:
 * the attract-demo code clears it when a demo starts or stops. */
void netplayGameTick(void)
{
    if (!netplayActive()) return;
    if (!s_installed || joyGetContDataIndex() != 1) {
        joySetPlaybackFunc(netPlayback, MAXCONTROLLERS);
        joySetContDataIndex(1);
        if (!s_installed) sysLogPrintf(LOG_INFO, "netplay: input playback hook installed");
        s_installed = 1;
    }
}

/* Exit path: a short summary for the log. */
void netplayShutdown(void)
{
    if (s_mode == 1 && s_tick >= 0)
        sysLogPrintf(LOG_INFO, "netplay: stopped at tick %ld; %ld state checks, %ld mismatches", s_tick, s_checks, s_desyncs);
}
