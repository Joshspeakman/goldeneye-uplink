#ifndef GFX_OPENGL_H
#define GFX_OPENGL_H

#include "gfx_rendering_api.h"

extern struct GfxRenderingAPI gfx_opengl_api;

#ifdef __cplusplus
extern "C" {
#endif
/* D482: GL_RENDERER captured at init ("" if unknown). */
const char *gfx_opengl_renderer_string(void);

/* Frame capture (dev tool, env GE_PCDUMP=1) — see gfx_opengl.cpp. */
bool gfx_opengl_pcdump_enabled(void);
bool gfx_opengl_dump_bound_fbo(uint32_t width, uint32_t height, const char* path);

/* D578: frame-interpolation present queue. store copies the finished back
 * buffer (width x height) into image `slot`; show copies it back to the back
 * buffer just before a swap. Slots are resized on demand. */
void gfx_opengl_interp_store(int slot, uint32_t width, uint32_t height);
void gfx_opengl_interp_show(int slot);

/* Picture adjustment on the finished back buffer (brightness as a gamma, contrast and saturation as factors; 1.0 =
 * unchanged). Call just before the swap; the caller skips it when all three are 1. */
void gfx_opengl_color_adjust(uint32_t width, uint32_t height, float brightness, float contrast, float saturation);
#ifdef __cplusplus
}
#endif

#endif
