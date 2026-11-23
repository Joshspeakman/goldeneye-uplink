#ifndef _NETVIEW_H_
#define _NETVIEW_H_

/* Own-screen network view (port/src/netplay.c): in a network match every PC
 * shows one player across the whole screen, so the game lays every player's
 * view out as in solo play instead of as a half or a quarter of the screen.
 * Every PC makes the same choice, and only the layout depends on it.
 * Game-includable: no SDL, no fast3d headers.
 *
 *   MP_SPLIT_VIEW()       1 = the screen is shared (split screen, as on the N64)
 *   MP_QUARTER_VIEWS()    1 = each view is a quarter of the screen (3-4 players)
 *   MP_LOWER_HALF_VIEW()  1 = this view is the lower half of a two-player screen
 */
#ifdef PORT
extern int netplayOwnScreen(void);
#define MP_SPLIT_VIEW() (!netplayOwnScreen())
#else
#define MP_SPLIT_VIEW() 1
#endif
#define MP_QUARTER_VIEWS()   (getPlayerCount() >= 3 && MP_SPLIT_VIEW())
#define MP_LOWER_HALF_VIEW() (get_cur_playernum() == 1 && MP_SPLIT_VIEW())

#endif
