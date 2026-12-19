"""Workarounds for defects in the pinned third-party libraries."""

from __future__ import annotations

from kivy.graphics import Color, Ellipse, RoundedRectangle

GROUP = "m3_ripple_behavior"
PRESS_ALPHA = 0.16  # opacity of the highlight at its peak


def patch_kivymd_ripple() -> None:
    """Replace the shader ripple of KivyMD 2.0.0 with a plain highlight.

    ``M3CommonRipple`` renders every press through a framebuffer with its own
    fragment shader. That crashes inside the OpenGL driver of Qualcomm Adreno
    GPUs (null pointer in libGLESv2_adreno.so, seen on a Moto G84 with
    Android 15), so on those phones any tap closed the app. It also allocates
    the framebuffer while the widget is still 0 px high, which other drivers
    reject, and makes creating every card and button slow.

    The state machine of KivyMD is kept; only the drawing is replaced by a
    translucent shape that fades in and out.
    """
    from kivymd.uix.behaviors import ripple_behavior

    ripple = ripple_behavior.M3CommonRipple
    if getattr(ripple, "_bunkercalc_patched", False):
        return

    def init_fbos(self) -> None:
        self._phase = 0.0
        self.ripple_pos = (0, 0)
        self.fbo = None
        self._press_color = None
        self._press_shape = None

    def lay_canvas_instructions(self) -> None:
        if not self.ripple_effect:
            return
        with self.active_canvas:
            self._press_color = Color(*self.ripple_color[:3], 0, group=GROUP)
            if self._get_shape_kind() == 1.0:
                self._press_shape = Ellipse(pos=self.pos, size=self.size, group=GROUP)
            else:
                self._press_shape = RoundedRectangle(
                    pos=self.pos,
                    size=self.size,
                    radius=self._get_actual_radius() or [0],
                    group=GROUP,
                )

    def update(self) -> None:
        if self._press_color is None:
            return
        # KivyMD runs the progress 0 -> 0.5 on press and 0.5 -> 1 on release.
        strength = 1.0 - abs(2.0 * self._progress - 1.0)
        self._press_color.a = PRESS_ALPHA * max(0.0, min(1.0, strength))
        self._press_shape.pos = self.pos
        self._press_shape.size = self.size

    ripple.init_fbos = init_fbos
    ripple.lay_canvas_instructions = lay_canvas_instructions
    ripple._update_uniforms = update
    ripple._bunkercalc_patched = True
