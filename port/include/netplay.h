#ifndef PORT_NETPLAY_H
#define PORT_NETPLAY_H

/* Input-sync netplay (port-only). See netplay.c. */
int netplayActive(void);      /* a netplay mode is switched on */
int netplayFixedStep(void);   /* frametiming.c: force a time step of exactly 1 */
void netplayGameTick(void);   /* game thread, once per frame */
long netplayTick(void);       /* current match tick, -1 outside a match */
void netplayShutdown(void);   /* exit: log a summary, close the connection */
float netplayAspect(void);    /* video.c: the match's picture shape, 0 = this PC's own */
float netplayFovScale(void);  /* video.c: the match's field-of-view scale, 0 = this PC's own */
void netplayStageLoad(int stage);  /* lv.c: seed the stage load */
void netplayMatchOptions(void);   /* lv.c: apply the match's options at the title stage */
int netplayOwnScreen(void);   /* bondview2.c: lay each player's view out as the whole screen */
int netplayHidesPlayer(int playernum);   /* lv.c: run this player's pass without showing it */
int netplayCoop(void);          /* the match is a co-op mission */
int netplayCoopMissionEnd(void);        /* boss.c: 1 = the mission's end was taken over (report, then the next stage) */
int netplayCoopReportActive(void);      /* the mission report is up */
Gfx *netplayCoopReport(Gfx *gdl);       /* bondview2.c: the report, in a player's HUD pass */
void netplayCoopOptions(void);  /* lv.c: the same options on every PC */
u32 netplayWorldHash(int *guards);   /* guards and objectives, for the state check and the trace */
int netplayViewPlayer(void);  /* the player this PC shows and hears, -1 = split screen */
void netplayPassBegin(int playernum);   /* lv.c: this player's pass starts */
void netplayPassEnd(void);
void netplayPassWorld(int on);           /* lv.c: the world's update inside a pass */
void netplaySoundLog(int soundIndex, int volume);
s32 netplayRemoteSoundVolume(void);      /* snd.c: volume for a sound another player's pass started, -1 = leave */

#endif
