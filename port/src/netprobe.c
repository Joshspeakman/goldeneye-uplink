/* Netplay groundwork: per-tick simulation state trace.
 *
 * GE_NETPROBE=<file> writes one line per game-thread frame while a stage has
 * live players: the tick counters, the random seed, and for every player the
 * pad state the game read plus position, view angles and health. Floats are
 * written as raw bit patterns so two runs can be compared exactly. Two copies
 * of the game fed the same inputs must produce identical files for input-sync
 * netplay to be possible; the first differing field names what drifted.
 *
 * Port-only, inert when the variable is unset. Called on the game thread
 * (libultra.c, after a gfxFrameMsgQ receive), so it reads game state between
 * frames. The same line format is meant to become the desync check. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ultra64.h>
#include <bondconstants.h>
#include <bondtypes.h>
#include "player.h"
#include "system.h"
#include "netprobe.h"
#include "netplay.h"

extern s32 g_ClockTimer;
extern s32 g_GlobalTimer;
extern u64 g_randomSeed;
extern s8 joyGetStickX(s8 contpadnum);
extern s8 joyGetStickY(s8 contpadnum);
extern u16 joyGetButtons(s8 contpadnum, u16 mask);

static FILE *s_out;
static FILE *s_dump;     /* GE_NETDUMP=<first>-<last>: whole player/chr/prop structs as hex, <trace>.dump */
static int s_dumpFirst = -1, s_dumpLast = -1;
static int s_state;      /* 0 = unchecked, 1 = on, -1 = off */
static long s_line;

static u32 fbits(f32 v)
{
    u32 u;
    memcpy(&u, &v, sizeof u);
    return u;
}

void netProbeTick(void)
{
    if (s_state == 0) {
        const char *path = getenv("GE_NETPROBE");
        s_state = -1;
        if (path && path[0]) {
            s_out = fopen(path, "w");
            if (s_out) {
                s_state = 1;
                sysLogPrintf(LOG_INFO, "netprobe: tracing simulation state to %s", path);
                const char *range = getenv("GE_NETDUMP");
                if (range && sscanf(range, "%d-%d", &s_dumpFirst, &s_dumpLast) == 2) {
                    char dpath[1024];
                    snprintf(dpath, sizeof dpath, "%s.dump", path);
                    s_dump = fopen(dpath, "w");
                    sysLogPrintf(LOG_INFO, "netprobe: dumping player state for game ticks %d-%d to %s", s_dumpFirst, s_dumpLast, dpath);
                }
            } else {
                sysLogPrintf(LOG_WARNING, "netprobe: cannot write %s", path);
            }
        }
    }
    if (s_state != 1) return;

    s32 n = getPlayerCount();
    if (n < 1 || n > 4 || !g_playerPointers[0] || !g_playerPointers[0]->prop) return;

    fprintf(s_out, "%ld gt=%d nt=%ld ck=%d seed=%016llx", s_line++, (int)g_GlobalTimer, netplayTick(), (int)g_ClockTimer,
            (unsigned long long)g_randomSeed);
    for (s32 i = 0; i < n; i++) {
        struct player *p = g_playerPointers[i];
        if (!p || !p->prop) { fputs(" | -", s_out); continue; }
        fprintf(s_out, " | b=%04x s=%d,%d pos=%08x,%08x,%08x th=%08x va=%08x hp=%08x ar=%08x dead=%d cr=%d cx=%08x cy=%08x st=%d",
                (unsigned)joyGetButtons((s8)i, 0xFFFF), (int)joyGetStickX((s8)i), (int)joyGetStickY((s8)i),
                fbits(p->prop->pos.f[0]), fbits(p->prop->pos.f[1]), fbits(p->prop->pos.f[2]),
                fbits(p->vv_theta), fbits(p->vv_verta), fbits(p->bondhealth), fbits(p->bondarmour),
                (int)p->bonddead, (int)p->crouchpos, fbits(p->crosshair_x_pos), fbits(p->crosshair_y_pos),
                (int)p->cur_player_control_type_0);
    }
    {
        int guards = 0;
        u32 w = netplayWorldHash(&guards);
        fprintf(s_out, " | w=%08x g=%d", (unsigned)w, guards);
        {
            /* GE_NETGUARDS=1: every guard on the line too, to find which one drifted */
            static int perGuard = -1;
            extern ChrRecord *g_ChrSlots;
            extern s32 g_NumChrSlots;
            if (perGuard < 0) perGuard = getenv("GE_NETGUARDS") != NULL;
            for (s32 i = 0; perGuard && i < g_NumChrSlots; i++) {
                ChrRecord *c = &g_ChrSlots[i];
                u32 x, y, z, d;
                if (c->model == NULL || c->prop == NULL) continue;
                memcpy(&x, &c->prop->pos.f[0], 4); memcpy(&y, &c->prop->pos.f[1], 4);
                memcpy(&z, &c->prop->pos.f[2], 4); memcpy(&d, &c->damage, 4);
                fprintf(s_out, " | c%d=%08x,%08x,%08x,d%08x,a%d,s%d,f%08x,h%04x,al%d,ai%d,ls%d,lh%d,t%d",
                        (int)c->chrnum, (unsigned)x, (unsigned)y, (unsigned)z, (unsigned)d, (int)c->actiontype, (int)c->sleep,
                        (unsigned)c->chrflags, (unsigned)c->hidden, (int)c->alertness, (int)c->aioffset,
                        (int)c->lastseetarget60, (int)c->lastheartarget60, (int)c->timer60);
            }
        }
    }
    fputc('\n', s_out);
    if ((s_line & 63) == 0) fflush(s_out);

    /* Cross-machine desync hunting (FORK-N1): the whole structs, so a diff of two machines' dumps names
     * the first field that differs even when the trace line's fields still agree. */
    if (s_dump && g_GlobalTimer >= s_dumpFirst && g_GlobalTimer <= s_dumpLast) {
        for (s32 i = 0; i < n; i++) {
            struct player *p = g_playerPointers[i];
            if (!p) continue;
            const struct { const char *name; const void *at; size_t size; } parts[] = {
                {"player", p, sizeof *p},
                {"prop", p->prop, p->prop ? sizeof *p->prop : 0},
                {"chr", p->prop ? p->prop->chr : NULL, (p->prop && p->prop->chr) ? sizeof *p->prop->chr : 0},
            };
            for (size_t k = 0; k < sizeof parts / sizeof parts[0]; k++) {
                if (!parts[k].at) continue;
                fprintf(s_dump, "%ld gt=%d p%d %s ", s_line - 1, (int)g_GlobalTimer, (int)i + 1, parts[k].name);
                const unsigned char *b = parts[k].at;
                for (size_t j = 0; j < parts[k].size; j++) fprintf(s_dump, "%02x", b[j]);
                fputc('\n', s_dump);
            }
        }
        fflush(s_dump);
    }
}

void netProbeClose(void)
{
    if (s_out) { fclose(s_out); s_out = NULL; s_state = -1; }
    if (s_dump) { fclose(s_dump); s_dump = NULL; }
}
