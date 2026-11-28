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
 * Each PC has one player. Its controls for a tick are one record: the N64 pad
 * state plus what the port's own input layer asks of the simulation (direct
 * look, the aim crosshair, crouch, the control style; see input.c
 * inputNetTake). The PC sends its record to the match server, the server
 * joins everyone's records for a tick into a frame and sends the frame to
 * all, and each PC runs the tick when the frame arrives. The server is
 * tools_pc/netplay/ge7server.py: the host's launcher runs it on a LAN, or it
 * runs on the internet with room codes. It also holds the lobby; the game only
 * ever talks the match part.
 *
 * Settings (the launcher sets them):
 *   GE_NETJOIN=<address>:<port>   the match server
 *   GE_NETTOKEN=<16 characters>   this PC's seat ticket from the lobby
 *   GE_NETOPTS=<key=value,...>    the match options every PC was given:
 *                                 seat, seed, len, weap, aim, chars=a.b.c.d,
 *                                 hcap=a.b.c.d, aspect=16:9, fov=<percent>
 *   GE_NETSTATUS=<file>           rewritten with key=value lines for the launcher
 *   GE_STARTMP / GE_MPVIRT        the stage, scenario and player count (lv.c)
 * Tests:
 *   GE_NETFUZZ=<seed>             this PC's player is driven by a generator
 *                                 keyed on (seed, player, tick). Without
 *                                 GE_NETJOIN it runs a whole match offline.
 *   GE_NETDELAY, GE_NETSEED       offline: input delay and match seed
 *   GE_NETVIEW=<1-4>              force the own-screen view offline
 *
 * Every PC computes a state hash each tick and sends it every 32 ticks; the
 * server compares them and reports a mismatch as a desync.
 *
 * What must match between PCs: the build, the ROM, the match options, and the
 * picture shape and field of view (both feed aiming and projectiles; measured
 * 2026-11-22), which is why the match carries them and video.c obeys.
 * Resolution, draw distance, fog and HUD scale are free.
 *
 * Outside a match (boot, loading) the local pad snapshot is passed straight
 * through. All socket work happens on the game thread, inside the playback
 * hook. Inert unless one of the variables is set. */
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
#include "input.h"
#include "netsock.h"
#include "netplay.h"
#include "fr.h"
#include "textrelated.h"
#include "hudaspect.h"
void portLatencyActivity(int on);   /* mac_activity.c */

/* OSContPad has a field called errno; SDL.h pulls in the C library macro of
 * the same name. This file never uses the C one. */
#undef errno

extern u64 g_randomSeed;
extern s32 joyGetContDataIndex(void);   /* joy.c; not in joy.h */
extern s32 currentFrameCounter, previousFrameCounter, halfFrameCounter, isFrameCounterOdd;
extern void portContLatest(OSContPad *out);   /* libultra.c: the pad poll's latest snapshot */
extern void videoRequestQuit(const char *why);

#define NET_MAGIC   0x4E374547u   /* "GE7N" */
#define NET_PROTO   4             /* 4: WAIT, LOADING, RESUME (reconnect and resume during a match) */
#define RING        512           /* ticks kept; must exceed delay + any lead */
#define REC_BYTES   33            /* one player's record on the wire */
#define WAIT_LOST_MS 20000        /* no data at all from the server this long during a match: it is gone */
#define QUIET_MS     3000         /* no data this long (the server says every second whom it waits for): reconnect */
#define RETRY_MS     2000         /* between reconnect attempts */

enum { MSG_HELLO = 1, MSG_WELCOME, MSG_READY, MSG_GO, MSG_INPUT, MSG_FRAME, MSG_CHECK, MSG_DESYNC, MSG_DROP, MSG_REFUSE, MSG_PING, MSG_PONG,
       MSG_WAIT, MSG_LOADING, MSG_RESUME, MSG_BYE, MSG_LAST = MSG_BYE };
static const int kMsgSize[] = { 0, 23, 12, 1, 2, 5 + REC_BYTES, 5 + 4 * REC_BYTES, 9, 6, 2, 2, 5, 5, 6, 1, 5, 1 };   /* including the type byte */

enum { ROLE_OFFLINE = 0, ROLE_CLIENT };

struct rec {
    OSContPad pad;
    InputNetExtra x;
};

static int s_mode;            /* 0 = unchecked, 1 = on, -1 = off */
static int s_role;
static int s_fuzz;
static u32 s_fuzzSeed;
static int s_installed;
static long s_tick = -1;      /* match tick; -1 = no match running */
static int s_matchOver;       /* a network match has ended: nothing more to do */

/* Co-op campaign: one network session runs mission after mission. When a
 * mission ends the report goes up and the world stops (s_end.active); when
 * both players have pressed fire the next stage is loaded in place of the old
 * one (s_chain) and the ticks carry on from where they stopped. Everything
 * here is decided from the synced input records, so every machine decides
 * the same thing on the same tick. */
enum { END_COMPLETED, END_FAILED, END_KIA };
static struct {
    int active;                       /* the mission is over */
    int frozen;                       /* ... the world is stopped and the report is up */
    long ended;                       /* the tick the mission ended on */
    int outcome;
    int stage;                        /* the mission that ended */
    long since;                       /* the tick it ended on */
    int seconds;                      /* mission time */
    int ready[MAXCONTROLLERS];
    int leave[MAXCONTROLLERS];        /* this player pressed Start (report tick + 1): asked whether to leave */
    u16 prev[MAXCONTROLLERS];
    int nobj;
    int objStatus[10];
    char objText[10][56];
} s_end;
static int s_chain;                   /* the stage is being replaced; the session stays */
static int s_resume;                  /* frames went by without a stage: begin it again */
static int s_leaving;                 /* on the way back to the room */
static int s_stageLoads;              /* stages loaded in this session */
static int s_curStage = -1;
static long s_stageTick0;             /* the session tick the current stage began on */
static int s_statusStage = -1;        /* the mission to go on with, for the launcher's room */
static int s_gone[MAXCONTROLLERS];    /* players the server dropped */
static Uint32 s_graceUntil;           /* until then a silent network is a partner still loading */
static int s_optAuto;                 /* tests: the report continues by itself */
static int s_optFixSeed;              /* tests: every load of a stage gets the same seed */
#define END_HOLDOFF 90                /* ticks before the report takes a press (players are still firing) */
#define END_SETTLE_MAX 180            /* ticks the freeze waits at most for weapon switches to finish */
#define END_LEAVE_GAP 120             /* ticks between "Start" and the "Start again" that leaves (two seconds: not a mashed button) */
#define LOAD_GRACE_MS 60000
/* What reached this game from the server, for the "waiting" and "lost" lines: a
 * starved seat then shows whether its frames ever reached the socket. */
static long s_rxBytes;                /* bytes received from the server */
static long s_lastFrame = -1;         /* highest frame tick received */
static char s_lostWhy[96];            /* why the server was lost during a match ("" = it was not) */
static int s_gaveUp;                  /* serverLost ran: no more attempts */
/* Reconnect and resume (protocol 4): a connection that breaks or goes quiet
 * during a match is replaced; the server sends the frames after the last one
 * received, and this game sends its inputs again from there. */
static Uint32 s_lastRx;               /* when data last arrived */
static int s_waitMine;                /* the server says it waits for this game's own input */
static Uint32 s_waitMineSince;
static int s_reconnects;
static netsock_t s_staleSock = NETSOCK_NONE;   /* a broken connection, closed once its replacement is open */
static struct { long tick; unsigned char bytes[REC_BYTES]; } s_sent[RING];   /* inputs sent, by target tick */
struct rec;
static void reportTick(const struct rec *recs);
static void serverSend(const unsigned char *msg, int len);

static int s_port;
static char s_joinHost[128];
static char s_token[17];
static netsock_t s_sock = NETSOCK_NONE;
static int s_alive;
static int s_helloSent;
static unsigned char s_rx[4096];
static int s_rxLen;
static Uint32 s_connectStart;
static int s_delay = 2;
static u64 s_seed;
static int s_haveSeedEnv;
static int s_mySlot;
static int s_players;
static int s_welcome, s_go, s_refused;

static struct rec s_frame[RING][MAXCONTROLLERS];
static long s_frameTick[RING];          /* tick whose finished frame sits in s_frame[] */
static long s_desyncs;
static long s_drops;
static long s_lateTicks;      /* ticks that had to wait more than a few ms for their frame */
static Uint32 s_matchStartMs;
static char s_statusPath[512];

/* match options (GE_NETOPTS) */
static float s_aspect;        /* 0 = none */
static float s_fovScale;      /* 0 = none; 1.0 = 100 % */
static int s_optLen = -1, s_optWeap = -1, s_optAim = -1, s_optSeat = -1;
static int s_optCoop;         /* the match is a co-op mission (solo stage, started with -level_XX) */
static int s_optGod;          /* tests: players are topped up every tick, so generated input survives a mission */
static int s_optChars[4] = { -1, -1, -1, -1 };
static int s_optHcap[4] = { -1, -1, -1, -1 };

/* ---- status file --------------------------------------------------------- */

static void status(const char *state, const char *message)
{
    FILE *f;
    if (!s_statusPath[0]) return;
    f = fopen(s_statusPath, "w");
    if (!f) return;
    fprintf(f, "state=%s\nseat=%d\nplayers=%d\ntick=%ld\ndelay=%d\nlate=%ld\ndesyncs=%ld\ndropped=%ld\nmessage=%s\nmission=%d\nmissions=%d\n",
            state, s_mySlot + 1, s_players, s_tick, s_delay, s_lateTicks, s_desyncs, s_drops, message ? message : "",
            s_statusStage >= 0 ? s_statusStage : s_curStage, s_stageLoads);
    fclose(f);
}

/* ---- setup ------------------------------------------------------------- */

static void parseList(const char *v, int *out)
{
    for (int i = 0; i < 4 && v && *v; i++) {
        out[i] = (int)strtol(v, NULL, 10);
        v = strchr(v, '.');
        if (v) v++;
    }
}

static void parseOpts(const char *o)
{
    char buf[256];
    char *tok, *save = NULL;

    if (!o || !o[0]) return;
    snprintf(buf, sizeof buf, "%s", o);
    for (tok = SDL_strtokr(buf, ",", &save); tok; tok = SDL_strtokr(NULL, ",", &save)) {
        char *eq = strchr(tok, '=');
        if (!eq) continue;
        *eq++ = 0;
        if (!strcmp(tok, "len")) s_optLen = (int)strtol(eq, NULL, 10);
        else if (!strcmp(tok, "weap")) s_optWeap = (int)strtol(eq, NULL, 10);
        else if (!strcmp(tok, "aim")) s_optAim = (int)strtol(eq, NULL, 10);
        else if (!strcmp(tok, "seed")) { s_seed = SDL_strtoull(eq, NULL, 10); s_haveSeedEnv = 1; }
        else if (!strcmp(tok, "seat")) s_optSeat = (int)strtol(eq, NULL, 10);
        else if (!strcmp(tok, "coop")) s_optCoop = (int)strtol(eq, NULL, 10) != 0;
        else if (!strcmp(tok, "god")) s_optGod = (int)strtol(eq, NULL, 10) != 0;
        else if (!strcmp(tok, "auto")) s_optAuto = (int)strtol(eq, NULL, 10) != 0;
        else if (!strcmp(tok, "fixseed")) s_optFixSeed = (int)strtol(eq, NULL, 10) != 0;
        else if (!strcmp(tok, "chars")) parseList(eq, s_optChars);
        else if (!strcmp(tok, "hcap")) parseList(eq, s_optHcap);
        else if (!strcmp(tok, "fov")) {
            int pct = (int)strtol(eq, NULL, 10);
            if (pct >= 50 && pct <= 150) s_fovScale = (float)pct / 100.0f;
        } else if (!strcmp(tok, "aspect")) {
            char *colon = strchr(eq, ':');
            int n = (int)strtol(eq, NULL, 10), d = colon ? (int)strtol(colon + 1, NULL, 10) : 0;
            if (n > 0 && d > 0 && n <= 64 && d <= 64) s_aspect = (float)n / (float)d;
        }
    }
}

static void modeInit(void)
{
    const char *f = getenv("GE_NETFUZZ");
    const char *j = getenv("GE_NETJOIN");
    const char *d = getenv("GE_NETDELAY");
    const char *sd = getenv("GE_NETSEED");
    const char *tk = getenv("GE_NETTOKEN");
    const char *st = getenv("GE_NETSTATUS");
    int mode = -1;

    if (st && st[0]) snprintf(s_statusPath, sizeof s_statusPath, "%s", st);
    if (f && f[0]) { s_fuzz = 1; s_fuzzSeed = (u32)strtol(f, NULL, 0); mode = 1; }
    if (d && d[0]) { s_delay = (int)strtol(d, NULL, 0); if (s_delay < 1) s_delay = 1; if (s_delay > 30) s_delay = 30; }
    if (sd && sd[0]) { s_seed = (u64)strtol(sd, NULL, 0); s_haveSeedEnv = 1; }
    parseOpts(getenv("GE_NETOPTS"));
    if (j && j[0]) {
        const char *colon = strrchr(j, ':');
        if (colon && (size_t)(colon - j) < sizeof s_joinHost && tk && strlen(tk) == 16) {
            memcpy(s_joinHost, j, (size_t)(colon - j));
            s_joinHost[colon - j] = 0;
            s_port = (int)strtol(colon + 1, NULL, 0);
            memcpy(s_token, tk, 16);
            s_role = ROLE_CLIENT;
            mode = 1;
            s_connectStart = SDL_GetTicks();
            sysLogPrintf(LOG_INFO, "netplay: match server %s port %d", s_joinHost, s_port);
            status("connecting", "");
        } else {
            sysLogPrintf(LOG_ERROR, "netplay: GE_NETJOIN must be <address>:<port> with a 16-character GE_NETTOKEN; netplay off");
            status("error", "bad settings from the launcher");
        }
    }
    if (mode == 1 && s_fuzz)
        sysLogPrintf(LOG_INFO, "netplay: this PC's player uses generated test input, seed %u (GE_NETFUZZ)", (unsigned)s_fuzzSeed);
    /* From boot on, this PC's devices write nothing into the simulation
     * themselves (input.c collects it for the tick record instead): a look
     * made while the stage loads would otherwise differ between PCs. */
    if (mode == 1) {
        if (s_role == ROLE_CLIENT && s_optSeat >= 0 && s_optSeat < MAXCONTROLLERS) s_mySlot = s_optSeat;
        inputNetSeat(s_mySlot);
    }
    s_mode = mode;
    if (s_aspect > 0.0f)
        sysLogPrintf(LOG_INFO, "netplay: match picture shape %.4f, field of view %d%%", (double)s_aspect, (int)(s_fovScale > 0.0f ? s_fovScale * 100.0f + 0.5f : 100));
}

int netplayActive(void)
{
    static SDL_SpinLock lock;
    if (s_mode == 0) {            /* first asked from more than one thread at boot */
        SDL_AtomicLock(&lock);
        if (s_mode == 0) modeInit();
        SDL_AtomicUnlock(&lock);
    }
    return s_mode == 1;
}

/* video.c: the match's picture shape (width / height), 0 = this PC's own. */
float netplayAspect(void)
{
    return netplayActive() ? s_aspect : 0.0f;
}

/* video.c: the match's field-of-view scale (1.0 = 100 %), 0 = this PC's own. */
float netplayFovScale(void)
{
    return (netplayActive() && s_aspect > 0.0f) ? (s_fovScale > 0.0f ? s_fovScale : 1.0f) : 0.0f;
}

/* lv.c, right after the GE_STARTMP block set up the menu's default options:
 * the match's own choices on top. */
void netplayMatchOptions(void)
{
    extern s32 game_length, aim_sight_adjustment;
    extern s32 player_char[], player_handicap[];
    extern void setMPWeaponSet(s32 set);

    if (!netplayActive()) return;
    if (s_optLen >= 0 && s_optLen <= 7) game_length = s_optLen;
    if (s_optWeap >= 0 && s_optWeap <= 13) setMPWeaponSet(s_optWeap);
    if (s_optAim >= 0 && s_optAim <= 3) aim_sight_adjustment = s_optAim;
    for (int i = 0; i < 4; i++) {
        if (s_optChars[i] >= 0) player_char[i] = s_optChars[i];
        if (s_optHcap[i] >= 0 && s_optHcap[i] <= 10) player_handicap[i] = s_optHcap[i];
    }
    sysLogPrintf(LOG_INFO, "netplay: match options len=%d weap=%d aim=%d chars=%d.%d.%d.%d hcap=%d.%d.%d.%d",
                 s_optLen, s_optWeap, s_optAim, s_optChars[0], s_optChars[1], s_optChars[2], s_optChars[3],
                 s_optHcap[0], s_optHcap[1], s_optHcap[2], s_optHcap[3]);
}

/* A co-op mission over the network (GE_NETOPTS coop=1). */
int netplayCoop(void)
{
    return netplayActive() && s_optCoop;
}

/* lv.c, after a co-op mission loaded the save file's options: every PC plays a
 * network mission with the same ones (the save file is each PC's own). Sight
 * and auto-aim on, ammo shown, look-ahead off, hold to aim, full screen. */
void netplayCoopOptions(void)
{
    extern void cur_player_set_autoaim(u32 v);
    extern void cur_player_set_lookahead(u32 v);
    extern void cur_player_set_aim_control(u32 v);
    extern void cur_player_set_sight_onscreen_control(u32 v);
    extern void cur_player_set_ammo_onscreen_setting(u32 v);
    extern void cur_player_set_screen_setting(u32 v);
    extern void set_cur_player_look_vertical_inverted(u32 v);
    extern void set_cur_player(s32 playernum);
    extern s32 get_cur_playernum(void);
    s32 saved;

    if (!netplayCoop()) return;
    saved = get_cur_playernum();
    for (s32 p = 0; p < getPlayerCount(); p++) {
        set_cur_player(p);
        cur_player_set_autoaim(1);
        cur_player_set_sight_onscreen_control(1);
        cur_player_set_ammo_onscreen_setting(1);
        cur_player_set_lookahead(0);
        cur_player_set_aim_control(0);
        cur_player_set_screen_setting(0);
        set_cur_player_look_vertical_inverted(0);
    }
    set_cur_player(saved);
    sysLogPrintf(LOG_INFO, "netplay: co-op mission, %d players, shared options set", (int)getPlayerCount());
}

/* Guards and objectives, for the state check and the trace: a mission can
 * drift in a guard long before a player differs. By field, not by struct:
 * the guard record is laid out differently on Windows and macOS. */
u32 netplayWorldHash(int *guards)
{
    extern ChrRecord *g_ChrSlots;
    extern s32 g_NumChrSlots;
    extern s32 objectiveGetCount(void);   /* get_status_of_objective comes with the game headers */
    u32 h = 0x9747b28cU;
    int n = 0;

    for (s32 i = 0; i < g_NumChrSlots; i++) {
        ChrRecord *c = &g_ChrSlots[i];
        u32 v[5];
        if (c->model == NULL || c->prop == NULL) continue;
        n++;
        memcpy(&v[0], &c->prop->pos.f[0], 4);
        memcpy(&v[1], &c->prop->pos.f[1], 4);
        memcpy(&v[2], &c->prop->pos.f[2], 4);
        memcpy(&v[3], &c->damage, 4);
        v[4] = ((u32)(u16)c->chrnum << 16) | ((u32)(u8)c->actiontype << 8) | (u8)c->sleep;
        for (int k = 0; k < 5; k++) h = h * 0x01000193U ^ v[k];
    }
    if (getPlayerCount() >= 1 && g_playerPointers[0] && g_playerPointers[0]->prop) {
        s32 count = objectiveGetCount();
        for (s32 i = 0; i < count && i < 16; i++) h = h * 0x01000193U ^ (u32)get_status_of_objective(i);
    }
    if (guards) *guards = n;
    return h;
}

/* random.c randomSetSeed (boot): 1 = a network match's seed was written. */
int netplayBootSeed(u64 *seed)
{
    if (!netplayActive() || (!s_haveSeedEnv && s_role != ROLE_OFFLINE)) return 0;
    if (!s_haveSeedEnv) s_seed = s_fuzzSeed;
    *seed = 0x2545F4914F6CDD1DULL ^ s_seed;
    return 1;
}

/* lv.c lvlStageLoad, before anything of the stage is set up: the stage load
 * itself draws random numbers (spawn points), so every PC starts it from the
 * match's seed. No frame runs between the load and the match's first tick. */
/* The seed of a stage load: the match's seed, and from the second load on the
 * stage and how many loads came before, so a mission tried again does not
 * play out the same way. */
static u64 stageSeed(int stage)
{
    u64 s = s_seed;
    if (s_stageLoads > 0 && !s_optFixSeed) {
        s ^= (u64)(u32)stage * 0x9E3779B97F4A7C15ULL;
        s ^= (u64)(u32)s_stageLoads * 0xC2B2AE3D27D4EB4FULL;
    }
    return s;
}

/* The generator's seed for one tick. The game has one random generator for
 * everything, the simulation and what a frame happens to draw alike. A Mac and
 * a PC parted in Frigate in a tick where one drew 269 numbers and the other
 * 268, the world identical before and after; from then on every guard rolled
 * different dice for the rest of the mission. Seeding each tick afresh from
 * the stage's seed and the tick number keeps such a slip inside its tick. */
static u64 tickSeed(long tick)
{
    u64 z = stageSeed(s_curStage) + 0x9E3779B97F4A7C15ULL * (u64)(tick + 1);
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
    z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
    return z ^ (z >> 31);
}

void netplayStageLoad(int stage)
{
    if (!netplayActive() || stage == LEVELID_TITLE) return;
    if (!s_haveSeedEnv && s_role == ROLE_OFFLINE) s_seed = s_fuzzSeed;
    g_randomSeed = 0x5DEECE66D1234567ULL ^ stageSeed(stage);
    s_curStage = stage;
    s_stageLoads++;
    if (s_stageLoads > 1 && getenv("GE_NETLOADDELAY")) {
        SDL_Delay((Uint32)atoi(getenv("GE_NETLOADDELAY")));      /* tests: this machine loads slowly */
    }
    if (s_optCoop && s_stageLoads > 1) {
        /* A later mission of the session: what the game's own menu does before
         * it starts a solo stage (front.c: the briefing for the stage; the
         * difficulty stays as it was set at boot). */
        extern void set_solo_and_ptr_briefing(LEVELID stage);
        set_solo_and_ptr_briefing((LEVELID)stage);
        /* The server lets a loading game be silent longer than a playing one. */
        {
            unsigned char m = MSG_LOADING;
            serverSend(&m, 1);
        }
    }
    if (s_optCoop) {
        /* A network mission uses no save file: -level_XX selects folder 1, which is
         * each PC's own (its options and chosen Bond would differ between PCs, and
         * the mission's end would write into it). With no folder the stage loads
         * with defaults, netplayCoopOptions sets the options, nothing is saved. */
        extern s32 selected_folder_num;
        selected_folder_num = -1;
    }
}

/* Own-screen view: this PC shows one player full screen instead of the split
 * screen. On for a network match (the local player), or forced for testing
 * with GE_NETVIEW=<player 1-4>, which works without any network. */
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

/* The player this PC shows and hears, -1 = split screen as usual. */
int netplayViewPlayer(void)
{
    return viewSlot();
}

/* lv.c: the game thread is inside this player's pass (-1 = between passes).
 * On the N64 four players share one television, so each player's own sounds
 * (their gun, their pickups, their grunts) play at full volume in their pass.
 * With one player per PC, a sound started in another player's pass is heard
 * from where that player stands instead. Sound only: nothing the simulation
 * reads depends on it. */
static int s_passPlayer = -1;
static SDL_threadID s_passThread;

void netplayPassBegin(int playernum)
{
    s_passThread = SDL_ThreadID();
    s_passPlayer = playernum;
}

void netplayPassEnd(void)
{
    extern void interpPortalCaptureViewPass(int view, int player);
    extern s32 get_player_position_in_shuffled(s32 playernum);
    if (s_passPlayer >= 0) {
        if (viewSlot() >= 0) {
            /* FORK-N8: the frame smoothing's camera and object snapshot comes from the shown player's pass */
            if (s_passPlayer == viewSlot()) interpPortalCaptureViewPass(0, s_passPlayer);
        } else if (getPlayerCount() > 1) {
            /* FORK-N11: split screen draws every pass, each its own view, in the shuffled order */
            interpPortalCaptureViewPass((int)get_player_position_in_shuffled(s_passPlayer), s_passPlayer);
        }
    }
    s_passPlayer = -1;
}

/* lv.c, around the world's update inside a pass (guards, doors, objects, the
 * alarm). In a mission that update runs once a frame, in whichever player's
 * pass comes first: a sound it starts belongs to the world, not to that
 * player, and is not faded by how far away they stand. */
static int s_passWorld;

void netplayPassWorld(int on)
{
    s_passWorld = on;
}

/* Tests (GE_NETSNDLOG=1): one log line per sound a pass started that the
 * own-screen view would fade, with where it came from. */
void netplaySoundLog(int soundIndex, int volume)
{
    static int on = -1, lines;
    if (on < 0) on = getenv("GE_NETSNDLOG") != NULL;
    if (!on || s_passPlayer < 0 || s_passPlayer == viewSlot() || lines >= 400) return;
    lines++;
    sysLogPrintf(LOG_INFO, "netsnd: sound %d in player %d's pass, %s, tick %ld, volume %d", soundIndex, s_passPlayer + 1,
                 s_passWorld ? "world update" : "player update", s_tick, volume);
}

/* snd.c sndPlaySfx: the volume for a sound another player's pass just started
 * (0..0x7fff by their distance from this PC's player), or -1 to leave it. A
 * positional sound sets its own volume right after and is not affected. */
s32 netplayRemoteSoundVolume(void)
{
    extern s32 sub_GAME_7F0537B8(f32 distance, f32 min, f32 max);   /* propobj.c: the game's distance-to-volume curve */
    extern float sqrtf(float);
    int v = viewSlot();
    int cur = s_passPlayer;
    struct player *a, *b;
    f32 dx, dy, dz;

    if (v < 0 || cur < 0 || cur == v || cur >= MAXCONTROLLERS || v >= MAXCONTROLLERS) return -1;
    if (SDL_ThreadID() != s_passThread) return -1;
    if (s_passWorld && s_optCoop) return -1;
    a = g_playerPointers[cur];
    b = g_playerPointers[v];
    if (!a || !b || !a->prop || !b->prop) return -1;
    dx = a->prop->pos.f[0] - b->prop->pos.f[0];
    dy = a->prop->pos.f[1] - b->prop->pos.f[1];
    dz = a->prop->pos.f[2] - b->prop->pos.f[2];
    return sub_GAME_7F0537B8(sqrtf(dx * dx + dy * dy + dz * dz), 2500.0f, 3500.0f);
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

/* A record that depends only on (seed, player, tick): look around, walk,
 * strafe, fire, aim, crouch and change weapon in three-quarter-second
 * segments, with the view turned both by the stick and by direct look. Start
 * is never pressed (pausing gets its own test). */
static void fuzzRec(int player, long tick, struct rec *r)
{
    static const s8 turn[8] = { -70, -40, -15, 0, 0, 15, 40, 70 };
    static const float look[4] = { -1.5f, 0.0f, 0.0f, 1.5f };
    long seg = tick / 45;
    u32 h = mix(s_fuzzSeed ^ mix((u32)player * 0x9e3779b9U + (u32)seg));
    u16 b = 0;

    memset(r, 0, sizeof *r);
    r->pad.stick_x = turn[h & 7];
    if (((h >> 5) & 7) < 5) b |= U_CBUTTONS;            /* walk forward most of the time */
    else if (((h >> 5) & 7) == 5) b |= D_CBUTTONS;
    if (((h >> 8) & 7) == 0) b |= L_CBUTTONS;
    if (((h >> 8) & 7) == 1) b |= R_CBUTTONS;
    if ((h >> 11) & 1) b |= Z_TRIG;                     /* fire half the time */
    if (((h >> 12) & 7) == 0) b |= R_TRIG;              /* aim */
    if (tick % 45 == 0) {                               /* one-tick presses at a segment start */
        if (((h >> 15) & 7) == 0) b |= A_BUTTON;        /* next weapon */
        if (((h >> 18) & 7) == 0) b |= B_BUTTON;        /* use / reload */
    }
    r->pad.button = b;
    r->x.flags = INPUT_NET_STYLE_SOLITARE;
    if (((h >> 21) & 7) == 0) r->x.flags |= INPUT_NET_CROUCH;
    if (((h >> 24) & 3) == 0) {                         /* a quarter of the segments: direct look */
        r->x.dTheta = look[(h >> 26) & 3];
        r->x.sway = r->x.dTheta;
        /* pitch drifts back towards level, so the players face each other */
        r->x.dVerta = (((h >> 28) & 3) == 0) ? 0.4f : (((h >> 28) & 3) == 1 ? -0.4f : 0.0f);
    }
}

/* This PC's record for its own seat. */
static void localRec(int slot, long tick, struct rec *r)
{
    memset(r, 0, sizeof *r);
    if (s_fuzz) {
        fuzzRec(slot, tick, r);
    } else {
        OSContPad now[MAXCONTROLLERS];
        portContLatest(now);
        r->pad.button = now[0].button;     /* the local player always uses this PC's first controller */
        r->pad.stick_x = now[0].stick_x;
        r->pad.stick_y = now[0].stick_y;
        inputNetTake(&r->x);
    }
}

/* ---- wire format --------------------------------------------------------- */

static void put32(unsigned char *p, u32 v) { p[0] = (unsigned char)v; p[1] = (unsigned char)(v >> 8); p[2] = (unsigned char)(v >> 16); p[3] = (unsigned char)(v >> 24); }
static u32 get32(const unsigned char *p) { return (u32)p[0] | ((u32)p[1] << 8) | ((u32)p[2] << 16) | ((u32)p[3] << 24); }
static void putF(unsigned char *p, float f) { u32 v; memcpy(&v, &f, 4); put32(p, v); }
static float getF(const unsigned char *p) { u32 v = get32(p); float f; memcpy(&f, &v, 4); return f; }

static void putRec(unsigned char *p, const struct rec *r)
{
    p[0] = (unsigned char)r->pad.button;
    p[1] = (unsigned char)(r->pad.button >> 8);
    p[2] = (unsigned char)r->pad.stick_x;
    p[3] = (unsigned char)r->pad.stick_y;
    p[4] = r->x.flags;
    putF(p + 5, r->x.dTheta);
    putF(p + 9, r->x.dVerta);
    putF(p + 13, r->x.sway);
    for (int i = 0; i < 4; i++) putF(p + 17 + i * 4, r->x.aim[i]);
}

static void getRec(const unsigned char *p, struct rec *r)
{
    memset(r, 0, sizeof *r);
    r->pad.button = (u16)(p[0] | (p[1] << 8));
    r->pad.stick_x = (s8)p[2];
    r->pad.stick_y = (s8)p[3];
    r->x.flags = p[4];
    r->x.dTheta = getF(p + 5);
    r->x.dVerta = getF(p + 9);
    r->x.sway = getF(p + 13);
    for (int i = 0; i < 4; i++) r->x.aim[i] = getF(p + 17 + i * 4);
}

/* Gives up on the server for good. During a match the match ends and the game
 * goes back to the launcher with the reason, instead of playing on with every
 * player standing still. */
static void serverLost(const char *why)
{
    if (s_gaveUp) return;
    if (!s_alive && s_tick < 0) return;      /* before a match: only a live connection can be lost */
    s_gaveUp = 1;
    if (s_alive) netsockClose(s_sock);
    if (s_staleSock != NETSOCK_NONE) { netsockClose(s_staleSock); s_staleSock = NETSOCK_NONE; }
    s_alive = 0;
    s_sock = NETSOCK_NONE;
    sysLogPrintf(LOG_ERROR, "netplay: lost the match server (%s) at tick %ld; last frame received %ld, %ld bytes received, %d unparsed, %d reconnects",
                 why, s_tick, s_lastFrame, s_rxBytes, s_rxLen, s_reconnects);
    status("error", why);
    if (s_tick >= 0) {
        snprintf(s_lostWhy, sizeof s_lostWhy, "lost the match server (%s)", why);
        s_matchOver = 1;
    }
}

/* The connection stopped working. Before a match that is the end of it; during
 * one, waitForTick opens a new connection and resumes. */
static void connectionBroke(const char *why)
{
    if (s_tick < 0 || s_gaveUp) { serverLost(why); return; }
    if (!s_alive) return;
    s_alive = 0;
    /* Not closed yet: closed once the replacement is open. A socket closed and
     * opened again at once can get the same handle on Windows, and then the
     * new connection was seen ending right after the resume (no close of ours). */
    if (s_staleSock != NETSOCK_NONE) netsockClose(s_staleSock);
    s_staleSock = s_sock;
    s_sock = NETSOCK_NONE;
    sysLogPrintf(LOG_WARNING, "netplay: the connection to the match server stopped working (%s) at tick %ld; last frame received %ld; reconnecting",
                 why, s_tick, s_lastFrame);
}

static void serverSend(const unsigned char *msg, int len)
{
    if (s_alive && netsockSend(s_sock, msg, len) != 0) connectionBroke("send failed");
}

/* Leaving on purpose: the server drops this seat at once instead of holding it
 * for a reconnect, so nobody waits for this game. */
static void sayBye(void)
{
    unsigned char m = MSG_BYE;
    if (!s_alive) return;
    netsockSend(s_sock, &m, 1);
    /* then netsockCloseGraceful: a plain close with frames still arriving resets the
     * connection on Windows, and the BYE could be lost (seen through Fly: the seat was
     * kept 13 s for a reconnect that never came) */
}

static void sendHello(void)
{
    unsigned char m[23];
    m[0] = MSG_HELLO;
    put32(m + 1, NET_MAGIC);
    m[5] = (unsigned char)NET_PROTO;
    m[6] = 0;
    memcpy(m + 7, s_token, 16);
    serverSend(m, sizeof m);
}

/* Protocol 4: a new connection for the same seat. The server replays the
 * frames after the last one received; the inputs it may have missed are sent
 * again (it keeps the first copy of each). */
static int reconnect(void)
{
    netsock_t s = netsockConnect(s_joinHost, s_port);
    unsigned char r[5];
    /* runTick sends the input for tick + delay before it waits for tick's frame,
     * so every input up to and including s_tick + s_delay may have been lost */
    long from = s_lastFrame + 1, to = s_tick + s_delay + 1, resent = 0;

    if (s == NETSOCK_NONE) return 0;
    s_sock = s;
    s_alive = 1;
    s_rxLen = 0;
    s_waitMine = 0;
    s_lastRx = SDL_GetTicks();
    sendHello();
    r[0] = MSG_RESUME;
    put32(r + 1, (u32)s_lastFrame);
    serverSend(r, sizeof r);
    if (s_staleSock != NETSOCK_NONE) { netsockClose(s_staleSock); s_staleSock = NETSOCK_NONE; }
    for (long t = from; t < to && s_alive; t++) {
        int i = (int)(t % RING);
        unsigned char m[5 + REC_BYTES];
        if (s_sent[i].tick != t) continue;
        m[0] = MSG_INPUT;
        put32(m + 1, (u32)t);
        memcpy(m + 5, s_sent[i].bytes, REC_BYTES);
        serverSend(m, sizeof m);
        resent++;
    }
    if (!s_alive) return 0;
    s_reconnects++;
    sysLogPrintf(LOG_INFO, "netplay: reconnected to the match server (%d so far), resuming after frame %ld, %ld inputs sent again",
                 s_reconnects, s_lastFrame, resent);
    return 1;
}

static void handleMsg(const unsigned char *m)
{
    switch (m[0]) {
    case MSG_WELCOME:
        if (s_tick >= 0) break;              /* the answer to a reconnect: the seat is the same */
        s_mySlot = m[1];
        s_players = m[2];
        s_delay = m[3];
        if (!s_haveSeedEnv) s_seed = (u64)get32(m + 4) | ((u64)get32(m + 8) << 32);
        s_welcome = 1;
        sysLogPrintf(LOG_INFO, "netplay: seated as player %d of %d", s_mySlot + 1, s_players);
        status("loading", "");
        break;
    case MSG_GO:
        /* The input delay comes with the start signal: the server measured
         * every game's round trip while they waited (MSG_PING below). */
        if (m[1] >= 1 && m[1] <= 30) s_delay = m[1];
        s_go = 1;
        break;
    case MSG_PING: {
        unsigned char pong[5];
        pong[0] = MSG_PONG;
        memcpy(pong + 1, m + 1, 4);
        serverSend(pong, sizeof pong);
        break;
    }
    case MSG_FRAME: {
        long tick = (long)get32(m + 1);
        int i = (int)(tick % RING);
        for (int s = 0; s < MAXCONTROLLERS; s++) getRec(m + 5 + s * REC_BYTES, &s_frame[i][s]);
        s_frameTick[i] = tick;
        if (tick > s_lastFrame) s_lastFrame = tick;
        s_waitMine = 0;
        break;
    }
    case MSG_WAIT: {
        /* The server holds a frame and says whose input it lacks. Whatever it
         * says, it is there. When it lacks this game's own, sent earlier, the way
         * up stopped working: waitForTick reconnects after a while. */
        int mine = (m[5] >> s_mySlot) & 1;
        if (mine && !s_waitMine) s_waitMineSince = SDL_GetTicks();
        s_waitMine = mine;
        break;
    }
    case MSG_DESYNC:
        if (s_desyncs++ < 5)
            sysLogPrintf(LOG_ERROR, "netplay: DESYNC at tick %ld: player %d's game differs from the others", (long)get32(m + 1), m[5] + 1);
        break;
    case MSG_DROP:
        s_drops++;
        if (m[1] < MAXCONTROLLERS) s_gone[m[1]] = 1;
        sysLogPrintf(LOG_WARNING, "netplay: player %d left the match; their player now stands still", m[1] + 1);
        break;
    case MSG_REFUSE:
        s_refused = 1;
        serverLost(m[1] == 1 ? "the server runs a different netplay version" : "the server does not know this seat ticket");
        break;
    default:
        break;
    }
}

static int netTraceOn(void)          /* GE_NETTRACE=1: every receive and connection step in the log (tests) */
{
    static int on = -1;
    if (on < 0) on = getenv("GE_NETTRACE") != NULL;
    return on;
}

static void pump(void)
{
    while (s_alive) {
        int n = netsockRecv(s_sock, s_rx + s_rxLen, (int)sizeof s_rx - s_rxLen);
        int off = 0;
        if (netTraceOn() && s_reconnects > 0 && n != 0)
            sysLogPrintf(LOG_INFO, "nettrace: recv %d (sock %lld, rxLen %d, tick %ld)", n, (long long)s_sock, s_rxLen, s_tick);
        if (n < 0) { connectionBroke("connection closed"); break; }
        if (n == 0) break;
        s_rxLen += n;
        s_rxBytes += n;
        s_lastRx = SDL_GetTicks();
        while (s_alive && off < s_rxLen) {
            int type = s_rx[off];
            if (type < MSG_HELLO || type > MSG_LAST) { serverLost("bad data"); break; }
            if (s_rxLen - off < kMsgSize[type]) break;
            handleMsg(s_rx + off);
            off += kMsgSize[type];
        }
        if (!s_alive) break;
        memmove(s_rx, s_rx + off, (size_t)(s_rxLen - off));
        s_rxLen -= off;
    }
}

/* Connects in the background of boot and loading without ever waiting: a
 * connect is started, then checked on every call; one that has not finished in
 * 3 s is abandoned, and a new attempt starts at most once a second. (A waiting
 * connect to an address that does not answer held the game thread 3 s a call.) */
#define CONNECT_GIVE_UP_MS 20000
static netsock_t s_pending = NETSOCK_NONE;
static Uint32 s_pendingSince, s_lastAttempt, s_firstAttempt;
static int s_attempts;

static void connectStep(void)
{
    Uint32 now = SDL_GetTicks();
    int r;

    if (s_role != ROLE_CLIENT || s_helloSent || s_refused) return;
    if (s_pending == NETSOCK_NONE) {
        if (s_attempts > 0 && (Sint32)(now - s_lastAttempt) < 1000) return;
        if (s_attempts == 0) s_firstAttempt = now;
        s_attempts++;
        s_lastAttempt = s_pendingSince = now;
        if (s_attempts % 5 == 0)
            sysLogPrintf(LOG_WARNING, "netplay: still trying to reach the match server %s:%d (%d attempts)", s_joinHost, s_port, s_attempts);
        s_pending = netsockConnectBegin(s_joinHost, s_port);
        if (s_pending == NETSOCK_NONE) return;
    }
    r = netsockConnectCheck(s_pending);
    if (r == 0) {
        if ((Sint32)(now - s_pendingSince) > 3000) { netsockClose(s_pending); s_pending = NETSOCK_NONE; }
        return;
    }
    if (r < 0) { s_pending = NETSOCK_NONE; return; }     /* refused or unreachable; closed by the check */
    s_sock = s_pending;
    s_pending = NETSOCK_NONE;
    s_alive = 1;
    s_helloSent = 1;
    sendHello();
    sysLogPrintf(LOG_INFO, "netplay: connected to the match server%s", s_attempts > 1 ? " (after retrying)" : "");
}

/* ---- match start ---------------------------------------------------------- */

static int matchLive(void)
{
    s32 n = getPlayerCount();
    return n >= 2 && n <= MAXCONTROLLERS && g_playerPointers[0] && g_playerPointers[0]->prop;
}

/* The stage is loaded: tell the server and wait until every PC is. */
static void clientReady(void)
{
    Uint32 start = SDL_GetTicks();
    unsigned char m = MSG_READY;
    int sent = 0;

    status("waiting", "waiting for the other players");
    for (;;) {
        if (!s_helloSent) connectStep();
        pump();
        if (s_helloSent && !s_alive) break;
        if (s_welcome && !sent) { serverSend(&m, 1); sent = 1; sysLogPrintf(LOG_INFO, "netplay: stage loaded, waiting for the other players"); }
        if (s_go) break;
        if (!s_helloSent && (Sint32)(SDL_GetTicks() - (s_attempts ? s_firstAttempt : start)) > CONNECT_GIVE_UP_MS) break;
        if ((Sint32)(SDL_GetTicks() - start) > 240000) { serverLost("no start signal from the match server in 4 minutes"); break; }
        SDL_Delay(2);
    }
    if (!s_helloSent) {
        char why[200];
        if (s_pending != NETSOCK_NONE) { netsockClose(s_pending); s_pending = NETSOCK_NONE; }
        snprintf(why, sizeof why, "could not reach the match server (%s:%d did not answer)", s_joinHost, s_port);
        sysLogPrintf(LOG_ERROR, "netplay: %s", why);
        status("error", why);
        videoRequestQuit("could not reach the match server");    /* back to the launcher, which shows why */
    }
    if (!s_go) { s_role = ROLE_OFFLINE; s_matchOver = 1; return; }
    if (s_players != getPlayerCount())
        sysLogPrintf(LOG_ERROR, "netplay: the match has %d players, this game loaded %d; the PCs will not stay in step",
                     s_players, (int)getPlayerCount());
}

/* Everything the simulation reads that the road to this frame could have left
 * different between PCs is set to a fixed value on the match's first tick. */
/* The first tick of a stage, the first of the session or a later mission:
 * the same starting point on every machine however long its load took. */
static void stageBegin(void)
{
    extern s32 g_ControlsLockedFlag;
    g_randomSeed = 0x00C0FFEE12345678ULL ^ stageSeed(s_curStage) ^ (s_stageLoads > 1 && !s_optFixSeed ? 0x1D872B41ULL * (u64)s_stageLoads : 0);
    currentFrameCounter = 0;
    previousFrameCounter = -1;
    halfFrameCounter = 0;
    isFrameCounterOdd = 0;
    inputNetSeat(s_mySlot);
    {
        InputNetExtra waste;      /* whatever the devices did while the stage loaded */
        inputNetTake(&waste);
    }
    if (s_chain || s_resume) g_ControlsLockedFlag = 0;
    memset(&s_end, 0, sizeof s_end);
    s_chain = s_resume = 0;
    s_stageTick0 = s_tick < 0 ? 0 : s_tick;
}

static void matchStart(void)
{
    s_players = (int)getPlayerCount();
    s_desyncs = s_drops = s_lateTicks = 0;
    for (int i = 0; i < RING; i++) { s_frameTick[i] = -1; s_sent[i].tick = -1; }
    s_lastRx = SDL_GetTicks();
    if (s_role == ROLE_CLIENT) clientReady();
    if (s_role == ROLE_OFFLINE) {
        if (!s_haveSeedEnv) s_seed = s_fuzzSeed;
        s_mySlot = 0;
        if (s_matchOver) return;
    }
    stageBegin();
    s_matchStartMs = SDL_GetTicks();
    sysLogPrintf(LOG_INFO, "netplay: match started, %d players, this PC is player %d, input delay %d ticks, tick 0", s_players, s_mySlot + 1, s_delay);
    if (s_role != ROLE_OFFLINE) portLatencyActivity(1);      /* macOS: no App Nap for a network match (mac_activity.c) */
    status("playing", "");
}

/* ---- one tick ---------------------------------------------------------------- */

static u32 stateHash(void)
{
    /* Not the random seed: it is set again every tick (tickSeed), and a draw
     * more or less on one machine that changed nothing else is not a
     * difference worth reporting. */
    u32 h = 0x811c9dc5U;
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
    return mix(h ^ netplayWorldHash(NULL));
}

/* How long ticks waited for their frame, for tuning the input delay: a match
 * whose ticks almost never wait could run with a shorter delay, one that
 * waits often needs a longer one. Logged with the match's last line. */
static const int kWaitEdges[] = { 2, 6, 17, 50, 200 };      /* ms: <2, 2-6, 6-17, 17-50, 50-200, >=200 */
#define WAIT_BUCKETS 6
static long s_waitHist[WAIT_BUCKETS];

static void waitHistLog(void)
{
    sysLogPrintf(LOG_INFO, "netplay: tick waits for the frame: <2 ms %ld, 2-6 ms %ld, 6-17 ms %ld, 17-50 ms %ld, 50-200 ms %ld, 200+ ms %ld (delay %d)",
                 s_waitHist[0], s_waitHist[1], s_waitHist[2], s_waitHist[3], s_waitHist[4], s_waitHist[5], s_delay);
}

/* Blocks the game thread until this tick's frame is here. A connection that
 * breaks or goes quiet is replaced (reconnect); the server is given up only
 * after WAIT_LOST_MS with no data at all, and not while a load's grace lasts. */
static void waitForTick(long tick)
{
    Uint32 start = SDL_GetTicks(), lastTry = 0;
    int warned = 0;
    for (;;) {
        Uint32 now;
        if (s_alive) pump();
        if (s_frameTick[tick % RING] == tick) {
            Uint32 waited = SDL_GetTicks() - start;
            int b = 0;
            while (b < WAIT_BUCKETS - 1 && waited >= (Uint32)kWaitEdges[b]) b++;
            s_waitHist[b]++;
            if (waited > 6) s_lateTicks++;
            return;
        }
        if (s_gaveUp) return;
        now = SDL_GetTicks();
        if (!warned && now - start > 3000) {
            warned = 1;
            sysLogPrintf(LOG_WARNING, "netplay: waiting on the network at tick %ld; last frame received %ld, %ld bytes received, %d unparsed%s",
                         tick, s_lastFrame, s_rxBytes, s_rxLen, s_waitMine ? "; the server is waiting for this game's input" : "");
            status("playing", "waiting on the network");
        }
        {
            static Uint32 lastTrace;
            if (netTraceOn() && s_reconnects > 0 && now - lastTrace >= 1000) {
                lastTrace = now;
                sysLogPrintf(LOG_INFO, "nettrace: waiting tick %ld: alive %d, sock %lld, %u ms since data, waitMine %d, last try %u ms ago",
                             tick, s_alive, (long long)s_sock, (unsigned)(now - s_lastRx), s_waitMine, (unsigned)(now - lastTry));
            }
        }
        /* Signed differences: reconnect() stamps s_lastRx after `now` was read, and an
         * unsigned now - s_lastRx then wrapped to a huge age: the game gave up on the
         * server the moment it reconnected (whenever the clock moved during the connect). */
        if ((Sint32)(now - lastTry) > RETRY_MS
            && (!s_alive || (Sint32)(now - s_lastRx) > QUIET_MS || (s_waitMine && (Sint32)(now - s_waitMineSince) > QUIET_MS))) {
            lastTry = now;
            if (s_alive) connectionBroke(s_waitMine ? "the server did not get this game's input" : "no data for 3 seconds");
            reconnect();
            now = SDL_GetTicks();
        }
        if ((Sint32)(now - s_lastRx) > WAIT_LOST_MS && (Sint32)(now - s_graceUntil) > 0) {
            serverLost("no data for 20 seconds");
            return;
        }
        SDL_Delay(1);
    }
}

static void runTick(struct rec *recs)
{
    long t = s_tick;
    int i = (int)(t % RING);

    if (s_role == ROLE_CLIENT) {
        struct rec mine;
        unsigned char m[5 + REC_BYTES];
        localRec(s_mySlot, t, &mine);
        m[0] = MSG_INPUT;
        put32(m + 1, (u32)(t + s_delay));
        putRec(m + 5, &mine);
        s_sent[(t + s_delay) % RING].tick = t + s_delay;          /* kept for a reconnect */
        memcpy(s_sent[(t + s_delay) % RING].bytes, m + 5, REC_BYTES);
        serverSend(m, sizeof m);
        if ((t & 31) == 0) {
            unsigned char c[9];
            c[0] = MSG_CHECK;
            put32(c + 1, (u32)t);
            put32(c + 5, stateHash());
            serverSend(c, sizeof c);
        }
        waitForTick(t);
        if (s_frameTick[i] == t) memcpy(recs, s_frame[i], sizeof s_frame[i]);
        else memset(recs, 0, sizeof(struct rec) * MAXCONTROLLERS);   /* server gone: everyone stands still */
        if ((t % 60) == 0) status("playing", s_alive ? "" : "connection lost");
    } else {
        /* offline test match: every player from the generator, delayed like a network one */
        memset(recs, 0, sizeof(struct rec) * MAXCONTROLLERS);
        if (t >= s_delay)
            for (int s = 0; s < s_players; s++) localRec(s, t - s_delay, &recs[s]);
    }
}

/* The game's own playback hook (joy.c joyConsumeSamplesWrapper, game thread,
 * once per frame): write one sample after `last` and return its index. */
static s32 netPlayback(struct contsample *samples, s32 last)
{
    OSContPad pads[MAXCONTROLLERS];

    last = (last + 1) % CONTSAMPLE_LEN;
    memset(pads, 0, sizeof pads);
    if (s_tick >= 0 && s_chain && !s_matchOver && !matchLive()) {
        /* between two missions: no stage, no tick; the session stays up */
        if (s_role == ROLE_CLIENT) pump();
        s_resume = 1;
        memcpy(samples[last].pads, pads, sizeof pads);
        return last;
    }
    if (!matchLive() || s_matchOver) {
        if (s_tick >= 0) {
            sysLogPrintf(LOG_INFO, "netplay: match ended after %ld ticks (%.1f per second); %ld mismatches reported, %ld ticks waited on the network",
                         s_tick, s_tick * 1000.0 / (double)(SDL_GetTicks() - s_matchStartMs + 1), s_desyncs, s_lateTicks);
            portLatencyActivity(0);
            waitHistLog();
            if (s_role == ROLE_CLIENT) {
                if (s_lostWhy[0]) status("error", s_lostWhy);       /* the launcher shows why the match stopped */
                else status("ended", "");
                if (s_alive) { sayBye(); netsockCloseGraceful(s_sock, 300); s_sock = NETSOCK_NONE; s_alive = 0; }
                if (s_staleSock != NETSOCK_NONE) { netsockClose(s_staleSock); s_staleSock = NETSOCK_NONE; }
                s_matchOver = 1;
                s_tick = -1;
                videoRequestQuit("network match over");   /* back to the launcher's lobby */
            }
        }
        s_tick = -1;
        if (s_role == ROLE_CLIENT) { if (!s_helloSent) connectStep(); pump(); }
        portContLatest(pads);
    } else {
        struct rec recs[MAXCONTROLLERS];
        if (s_tick < 0) { matchStart(); s_tick = 0; }
        else if (s_chain || s_resume) {
            stageBegin();
            s_graceUntil = SDL_GetTicks() + LOAD_GRACE_MS;      /* the partner may still be loading */
            sysLogPrintf(LOG_INFO, "netplay: mission %d started (stage load %d of this session) at tick %ld", s_curStage, s_stageLoads, s_tick);
            status("playing", "");
        }
        if (s_matchOver) {
            portContLatest(pads);
        } else {
            runTick(recs);
            g_randomSeed = tickSeed(s_tick - s_stageTick0);      /* by the stage's own tick: a mission tried again from the same seed replays */
            if (s_end.active) reportTick(recs);
            if (s_optGod) {
                for (int s = 0; s < s_players; s++) {
                    struct player *p = g_playerPointers[s];
                    if (p && !p->bonddead) { p->bondhealth = 1.0f; p->bondarmour = 1.0f; }
                }
            }
            for (int s = 0; s < MAXCONTROLLERS; s++) {
                pads[s] = recs[s].pad;
                if (s < s_players) inputNetApply(s, &recs[s].x);
            }
            s_tick++;
        }
    }
    memcpy(samples[last].pads, pads, sizeof pads);
    return last;
}

/* ---- co-op campaign: the end of a mission ---------------------------------------- */

static const struct { int stage; const char *name; } kMissions[] = {
    {33, "Dam"}, {34, "Facility"}, {35, "Runway"}, {36, "Surface"}, {9, "Bunker"}, {20, "Silo"}, {26, "Frigate"},
    {43, "Surface 2"}, {27, "Bunker 2"}, {22, "Statue"}, {24, "Archives"}, {29, "Streets"}, {30, "Depot"}, {25, "Train"},
    {37, "Jungle"}, {23, "Control"}, {39, "Caverns"}, {41, "Cradle"}, {28, "Aztec"}, {32, "Egyptian"},
};
#define N_MISSIONS ((int)(sizeof kMissions / sizeof kMissions[0]))

static int missionIndex(int stage)
{
    for (int i = 0; i < N_MISSIONS; i++) if (kMissions[i].stage == stage) return i;
    return -1;
}

/* boss.c, at the top of a stage load: the token string for a later mission of
 * the session (NULL = leave the tokens alone). The same string the boot path
 * builds for `-level_XX`: the level, the difficulty, and the level's own
 * memory row from the game's table. */
const char *netplayCoopStageTokens(s32 stage)
{
    struct memrow { s32 id; void *string; };                 /* boss.h struct memallocstring */
    extern struct memrow memallocstringtable[];
    extern DIFFICULTY lvlGetSelectedDifficulty(void);
    static char buf[160];

    if (!netplayCoop() || !s_chain || missionIndex(stage) < 0) return NULL;
    for (int k = 0; memallocstringtable[k].id != 0; k++) {
        if (memallocstringtable[k].id != stage) continue;
        snprintf(buf, sizeof buf, "-level_%02d -hard%d %s", (int)stage, (int)lvlGetSelectedDifficulty(),
                 (const char *)memallocstringtable[k].string);
        sysLogPrintf(LOG_INFO, "netplay: mission %d loads with its own memory row: %s", (int)stage, buf);
        return buf;
    }
    return NULL;
}

/* gunfire.c: a random number for something only drawn (whether a tracer shows).
 * In a network session it must not come from the game's generator: how often
 * it is asked for depends on what this machine rendered. */
u32 netplayCosmeticRandom(void)
{
    extern u32 randomGetNext(void);
    static u32 s = 0x2545F491U;
    if (!netplayActive()) return randomGetNext();
    s ^= s << 13; s ^= s >> 17; s ^= s << 5;
    return s;
}

/* random.c GE_RNGLOG: the tick being computed (the last one whose inputs went
 * out), or -1 outside a match. */
long netplayTickNow(void)
{
    return s_tick >= 0 ? s_tick - 1 : -1;
}

/* lv.c: the report is on screen (the world is stopped and not drawn). */
int netplayCoopReportUp(void)
{
    return s_end.active && s_end.frozen;
}

int netplayCoopReportActive(void)
{
    return s_end.active;
}

/* boss.c bossRunTitleStage: the game wants to leave the mission for its menus.
 * 1 = taken over here (the report goes up; the stage stays until the players
 * have answered it). 0 = let it go: not a network mission, the session is
 * leaving anyway, or a player ended it from the watch (abort), which goes
 * straight back to the room. Called every frame by some of its callers. */
int netplayCoopMissionEnd(void)
{
    extern s32 objectiveGetCount(void);
    extern s32 get_difficulty_for_objective(s32 objectiveIndex);
    extern u8 *get_text_for_objective(int objectiveIndex);
    extern DIFFICULTY lvlGetSelectedDifficulty(void);
    extern s32 getMissiontimer(void);
    extern s32 g_ControlsLockedFlag;
    int down = 0, complete = 1;

    if (!netplayCoop() || s_tick < 0 || s_matchOver || s_leaving) return 0;
    if (s_chain || s_end.active) return 1;
    if (missionIndex(s_curStage) < 0 || !matchLive()) return 0;
    for (int i = 0; i < s_players; i++) {
        struct player *p = g_playerPointers[i];
        if (p && p->watch_animation_state != 0) return 0;         /* abort from the watch */
        if (p && p->bonddead) down++;
    }
    memset(&s_end, 0, sizeof s_end);
    for (s32 i = 0; i < objectiveGetCount() && i < 10; i++) {
        u8 *text;
        size_t n;
        if (get_difficulty_for_objective(i) > (s32)lvlGetSelectedDifficulty()) continue;
        text = get_text_for_objective(i);
        if (!text) continue;
        s_end.objStatus[s_end.nobj] = (int)get_status_of_objective(i);
        if (s_end.objStatus[s_end.nobj] != OBJECTIVESTATUS_COMPLETE) complete = 0;
        snprintf(s_end.objText[s_end.nobj], sizeof s_end.objText[0], "%s", (const char *)text);
        n = strcspn(s_end.objText[s_end.nobj], "\r\n");
        s_end.objText[s_end.nobj][n] = 0;
        s_end.nobj++;
    }
    s_end.outcome = down >= s_players ? END_KIA : complete ? END_COMPLETED : END_FAILED;
    if (getenv("GE_COOP_WIN") && s_end.outcome == END_FAILED) s_end.outcome = END_COMPLETED;      /* tests */
    if (getenv("GE_NETAUTO")) s_optAuto = 1;                                                     /* tests, when the launcher writes GE_NETOPTS */
    s_end.stage = s_curStage;
    s_end.ended = s_tick;
    s_end.since = s_tick;
    s_end.seconds = (int)(getMissiontimer() / 60);
    for (int i = 0; i < MAXCONTROLLERS; i++) s_end.prev[i] = 0xFFFF;                             /* a held button is not a press */
    s_end.active = 1;
    sysLogPrintf(LOG_INFO, "netplay: mission %d ended at tick %ld: %s, %d:%02d", s_end.stage, s_tick,
                 s_end.outcome == END_COMPLETED ? "completed" : s_end.outcome == END_KIA ? "every player down" : "failed",
                 s_end.seconds / 60, s_end.seconds % 60);
    return 1;
}

/* The stage that follows the report: the next mission after a completed one,
 * the same one again otherwise; -1 after the last mission. */
static int reportNextStage(void)
{
    int i = missionIndex(s_end.stage);
    if (s_end.outcome != END_COMPLETED) return s_end.stage;
    return i >= 0 && i + 1 < N_MISSIONS ? kMissions[i + 1].stage : -1;
}

/* Once a tick while the report is up, from the synced records only. Fire (or
 * A) from every player still in the session goes on; Start, and Start again
 * to confirm, from one of them leaves for the room. */
static void reportTick(const struct rec *recs)
{
    extern s32 g_ControlsLockedFlag;
    extern void bossSetLoadedStage(LEVELID stage);
    long age;
    int ready = 0, leave = 0, next;

    if (!s_end.frozen) {
        /* The world is stopped the way the watch stops it (the clock stands
         * still), and like the watch only between weapon switches: a switch
         * loads the next gun's model into the hand's buffer over several
         * ticks, and a hand frozen halfway is drawn from a half-written model
         * (display-list errors all through the Jungle report on the Mac). So
         * the mission runs on for the few ticks a switch in flight needs. */
        int busy = 0;
        for (int s = 0; s < s_players; s++) {
            struct player *p = g_playerPointers[s];
            if (!p || p->bonddead) continue;
            for (int hand = 0; hand < 2; hand++) {
                s32 st = (s32)p->hands[hand].weapon_action_state;
                if (st == GUN_ANIM_STATE_SWITCH_LOWER || st == GUN_ANIM_STATE_SWITCH_SWAP
                    || st == GUN_ANIM_STATE_SWITCH_HOLD || st == GUN_ANIM_STATE_SWITCH_RAISE) busy = 1;
            }
        }
        for (int s = 0; s < s_players; s++) s_end.prev[s] = recs[s].pad.button;
        if (busy && s_tick - s_end.ended < END_SETTLE_MAX) return;
        s_end.frozen = 1;
        s_end.since = s_tick;
        for (int i = 0; i < MAXCONTROLLERS; i++) s_end.prev[i] = 0xFFFF;                         /* a held button is not a press */
    }
    age = s_tick - s_end.since;
    g_ControlsLockedFlag = 1;                 /* the world stays stopped whatever a closing watch does */
    for (int s = 0; s < s_players; s++) {
        u16 b = recs[s].pad.button;
        u16 pressed = (u16)(b & ~s_end.prev[s]);
        s_end.prev[s] = b;
        if (s_gone[s]) { ready++; continue; }
        if (age >= END_HOLDOFF) {
            /* Presses only: the port's input layer gives the game Start as a short
             * pulse and Use / Reload as single presses or its own calls, so nothing
             * here can ask for a held button. Start asks to leave, Start again
             * confirms, fire takes it back. */
            if (pressed & START_BUTTON) {
                /* The second Start only counts once the question has been on screen
                 * for a moment: a downed player has "PRESS START" in front of them
                 * and presses it more than once. */
                if (!s_end.leave[s]) s_end.leave[s] = (int)(s_tick - s_end.since) + 1;
                else if ((s_tick - s_end.since) + 1 - s_end.leave[s] >= END_LEAVE_GAP) leave = 1;
            } else if (pressed & (A_BUTTON | Z_TRIG)) {
                if (s_end.leave[s]) s_end.leave[s] = 0; else s_end.ready[s] = 1;
            }
        }
        if (s_optAuto) { leave = 0; if (age >= END_HOLDOFF + 60) s_end.ready[s] = 1; }
        ready += s_end.ready[s];
    }
    if (!leave && ready < s_players) return;
    next = reportNextStage();
    s_statusStage = next >= 0 ? next : s_end.stage;       /* where the room's Mission row should stand afterwards */
    if (leave) next = -1;
    s_end.active = 0;
    g_ControlsLockedFlag = 0;
    if (next < 0) {
        s_leaving = 1;
        sysLogPrintf(LOG_INFO, "netplay: %s at tick %ld", leave ? "back to the room" : "the last mission is done", s_tick);
        bossSetLoadedStage(LEVELID_TITLE);
        return;
    }
    s_chain = 1;
    s_graceUntil = SDL_GetTicks() + LOAD_GRACE_MS;
    sysLogPrintf(LOG_INFO, "netplay: loading mission %d at tick %ld", next, s_tick);
    bossSetLoadedStage((LEVELID)next);
}

#define REPORT_PITCH 14     /* one line of the report, in view units */
#define REPORT_GFX_NEED 3000   /* display-list slots the report must find free (it takes up to about 2,200); with less it is not drawn */
static Gfx *s_reportGfxStart;
static Gfx *reportLine(Gfx *gdl, s32 cx, s32 *y, const char *text, u32 colour, int centred, s32 leftX)
{
    s32 th = 0, tw = 0, x, ty = *y;
    textMeasure(&th, &tw, (char *)text, ptrFontZurichBoldChars, ptrFontZurichBold, 0);
    x = centred ? cx - tw / 2 : leftX;
    gdl = textRender(gdl, &x, &ty, (char *)text, ptrFontZurichBoldChars, ptrFontZurichBold, colour, viGetX(), viGetY(), 0, 0);
    *y += REPORT_PITCH;
    return gdl;
}

/* bondview2.c, in each player's HUD pass: the mission report. A re-creation in
 * the game's own font of what its report page says (status, objectives,
 * time); the game's page itself lives in the menus, which a network session
 * never enters. */
Gfx *netplayCoopReport(Gfx *gdl)
{
    extern s32 get_cur_playernum(void);
    static const char *kTitle[] = { "MISSION COMPLETE", "MISSION FAILED", "KILLED IN ACTION" };
    static const char *kStatus[] = { "Incomplete", "Completed", "Failed" };
    char line[96];
    s32 left, top, w, h, cx, y, lx, rx;
    int me, mi, next, ni, others = 0;

    if (!s_end.active || !s_end.frozen) return gdl;
    {
        /* The frame's display list is one buffer with no end check (dyn.c), sized
         * per level for what the level draws. The report's text is a few thousand
         * commands more; where the level has already used the buffer up, they
         * would run over what lies behind it. Measure, and leave the text out
         * rather than write past the end. */
        extern s32 dynGetFreeGfx(Gfx *gdl);
        static long loggedFor = -1;
        s32 room = dynGetFreeGfx(gdl);
        if (loggedFor != s_end.ended) {
            loggedFor = s_end.ended;
            sysLogPrintf(LOG_INFO, "netplay: report for mission %d: %d display-list slots free in this frame", s_end.stage, (int)room);
        }
        if (room < REPORT_GFX_NEED) return gdl;
        s_reportGfxStart = gdl;
    }
    me = (int)get_cur_playernum();
    left = viGetViewLeft(); top = viGetViewTop(); w = viGetViewWidth(); h = viGetViewHeight();
    cx = left + w / 2;
    lx = left + w / 9;
    rx = left + w - w / 9;
    y = top + h / 10;
    mi = missionIndex(s_end.stage);
    next = reportNextStage();
    ni = missionIndex(next);
    gdl = microcode_constructor(gdl);
    gdl = microcode_constructor_related_to_menus(gdl, left, top, left + w, top + h, 0x000000FF);       /* the level is not drawn under the report: black, edge to edge */
    PORT_HUD_ASPECT(gdl, GE_HUD_ASPECT_CENTER);        /* the text as a 4:3 panel in the middle of a wide picture */
    gdl = reportLine(gdl, cx, &y, mi >= 0 ? kMissions[mi].name : "", 0xFFFFFFFF, 1, 0);
    gdl = reportLine(gdl, cx, &y, kTitle[s_end.outcome],
                     s_end.outcome == END_COMPLETED ? 0x70E070FF : 0xF06050FF, 1, 0);
    y += REPORT_PITCH / 2;
    for (int i = 0; i < s_end.nobj; i++) {
        int st = s_end.objStatus[i];
        const char *word = kStatus[st >= 0 && st <= 2 ? st : 0];
        s32 th = 0, tw = 0, sy = y;
        textMeasure(&th, &tw, (char *)word, ptrFontZurichBoldChars, ptrFontZurichBold, 0);
        gdl = reportLine(gdl, cx, &sy, word, st == OBJECTIVESTATUS_COMPLETE ? 0x70E070FF : 0xF06050FF, 0, rx - tw);
        /* the objective's text, cut to what fits beside its status */
        for (int keep = (int)strlen(s_end.objText[i]); keep > 0; keep--) {
            s32 lh = 0, lw = 0;
            if (keep == (int)strlen(s_end.objText[i])) snprintf(line, sizeof line, "%c. %s", 'a' + i, s_end.objText[i]);
            else snprintf(line, sizeof line, "%c. %.*s...", 'a' + i, keep, s_end.objText[i]);
            textMeasure(&lh, &lw, line, ptrFontZurichBoldChars, ptrFontZurichBold, 0);
            if (lx + lw <= rx - tw - 6) break;
        }
        gdl = reportLine(gdl, cx, &y, line, 0xFFFFFFFF, 0, lx);
    }
    y += REPORT_PITCH / 2;
    snprintf(line, sizeof line, "Time  %d:%02d", s_end.seconds / 60, s_end.seconds % 60);
    gdl = reportLine(gdl, cx, &y, line, 0xFFFFFFFF, 0, lx);
    y = top + h - h / 16 - 3 * REPORT_PITCH;
    for (int s = 0; s < s_players; s++) if (s != me && !s_gone[s] && !s_end.ready[s]) others++;
    if (me >= 0 && me < MAXCONTROLLERS && s_end.leave[me]) {
        gdl = reportLine(gdl, cx, &y, "Start again: back to the room", 0xE8C060FF, 1, 0);
        gdl = reportLine(gdl, cx, &y, "Fire: stay", 0xB0B0B0FF, 1, 0);
        gdl = combiner_bayer_lod_perspective(gdl);
        PORT_HUD_ASPECT(gdl, GE_HUD_ASPECT_NONE);
        return gdl;
    }
    if (me >= 0 && me < MAXCONTROLLERS && s_end.ready[me]) {
        if (others > 1) snprintf(line, sizeof line, "Waiting for %d players", others);
        else snprintf(line, sizeof line, "%s", others ? "Waiting for your partner" : "Loading");
    } else if (next < 0) {
        snprintf(line, sizeof line, "Fire: back to the room (last mission)");
    } else if (s_end.outcome == END_COMPLETED) {
        snprintf(line, sizeof line, "Fire: next mission, %s", ni >= 0 ? kMissions[ni].name : "");
    } else {
        snprintf(line, sizeof line, "Fire: try again");
    }
    gdl = reportLine(gdl, cx, &y, line, 0xE8C060FF, 1, 0);
    gdl = reportLine(gdl, cx, &y, "Start: back to the room", 0xB0B0B0FF, 1, 0);
    gdl = combiner_bayer_lod_perspective(gdl);
    PORT_HUD_ASPECT(gdl, GE_HUD_ASPECT_NONE);
    {
        static long loggedFor = -1;
        if (loggedFor != s_end.ended) {
            loggedFor = s_end.ended;
            sysLogPrintf(LOG_INFO, "netplay: the report took %d display-list slots", (int)(gdl - s_reportGfxStart));
        }
    }
    return gdl;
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
    portLatencyActivity(0);
    if (s_mode != 1) return;
    if (s_tick >= 0) {
        sysLogPrintf(LOG_INFO, "netplay: stopped at tick %ld (%.1f per second); %ld mismatches reported, %ld ticks waited on the network",
                     s_tick, s_tick * 1000.0 / (double)(SDL_GetTicks() - s_matchStartMs + 1), s_desyncs, s_lateTicks);
        waitHistLog();
        status("ended", "the game was closed");
    }
    if (s_alive) { sayBye(); netsockCloseGraceful(s_sock, 300); s_sock = NETSOCK_NONE; s_alive = 0; }
    if (s_staleSock != NETSOCK_NONE) { netsockClose(s_staleSock); s_staleSock = NETSOCK_NONE; }
    if (s_pending != NETSOCK_NONE) { netsockClose(s_pending); s_pending = NETSOCK_NONE; }
}
