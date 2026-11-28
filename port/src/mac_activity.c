/*
 * macOS: keep a network match's timing while the game is hidden or behind other windows.
 *
 * App Nap and timer coalescing can stretch a background process's timers and sleeps, so a copy that isn't in
 * front falls behind its partners and every player waits for it. While a match runs, the game holds a
 * "user initiated, latency critical" activity (NSProcessInfo beginActivityWithOptions:reason:), which tells
 * macOS not to nap or coalesce it; the activity ends with the match.
 *
 * The game is built with GCC, so this goes through the Objective-C runtime's C functions with its own
 * declarations (the SDK's Objective-C headers are clang's). Other systems: nothing to do.
 */
#include <stdint.h>
#include <stddef.h>

void portLatencyActivity(int on);

#if defined(__APPLE__)

typedef struct objc_object *ge_id;
typedef struct objc_selector *ge_SEL;
typedef struct objc_class *ge_Class;
extern ge_Class objc_getClass(const char *name);
extern ge_SEL sel_registerName(const char *name);
extern void objc_msgSend(void);
extern void *objc_autoreleasePoolPush(void);
extern void objc_autoreleasePoolPop(void *pool);

/* NSActivityUserInitiated | NSActivityLatencyCritical */
#define GE_ACTIVITY_OPTIONS (0x00FFFFFFULL | 0xFF00000000ULL)

static ge_id s_activity;
#define MSG(type) ((type)msg)   /* objc_msgSend, cast to each call's own type */

void portLatencyActivity(int on)
{
    ge_Class pic = objc_getClass("NSProcessInfo"), strc = objc_getClass("NSString");
    if (!pic || !strc) return;
    if (on == (s_activity != NULL)) return;
    void *msg = (void *)objc_msgSend;   /* (through a plain pointer: one cast per call, no type mismatch warning) */
    void *pool = objc_autoreleasePoolPush();
    ge_id info = MSG(ge_id (*)(ge_Class, ge_SEL))(pic, sel_registerName("processInfo"));
    if (info && on) {
        ge_id reason = MSG(ge_id (*)(ge_Class, ge_SEL, const char *))(strc, sel_registerName("stringWithUTF8String:"),
                                                                            "GoldenEye 007 network match");
        ge_id act = MSG(ge_id (*)(ge_id, ge_SEL, uint64_t, ge_id))(info, sel_registerName("beginActivityWithOptions:reason:"),
                                                                           GE_ACTIVITY_OPTIONS, reason);
        if (act) s_activity = MSG(ge_id (*)(ge_id, ge_SEL))(act, sel_registerName("retain"));   /* kept past the pool */
    } else if (info && !on) {
        MSG(void (*)(ge_id, ge_SEL, ge_id))(info, sel_registerName("endActivity:"), s_activity);
        MSG(void (*)(ge_id, ge_SEL))(s_activity, sel_registerName("release"));
        s_activity = NULL;
    }
    objc_autoreleasePoolPop(pool);
}

#else

void portLatencyActivity(int on) { (void)on; }

#endif
