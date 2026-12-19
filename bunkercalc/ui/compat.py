"""Workarounds for defects in the pinned third-party libraries."""

from __future__ import annotations

from kivy.graphics import ClearBuffers, ClearColor, Color, Fbo, Rectangle


def patch_kivymd_ripple() -> None:
    """Make KivyMD 2.0.0 ripple widgets safe to create with a zero size.

    ``M3CommonRipple.init_fbos`` allocates a framebuffer of the widget's size
    while the widget is being constructed. Cards, snackbars and dialogs whose
    height follows their content are 0 px high at that moment, and a 0 px
    framebuffer is rejected by several GPU drivers ("FBO Initialization
    failed: Incomplete attachment"), which crashes the app. KivyMD already
    clamps the size everywhere else, only the initial allocation was missed.
    """
    from kivymd.uix.behaviors import ripple_behavior

    ripple = getattr(ripple_behavior, "M3CommonRipple", None)
    if ripple is None or getattr(ripple, "_bunkercalc_patched", False):
        return

    def init_fbos(self) -> None:
        self._phase = 0.0
        self.ripple_pos = (0, 0)
        size = self._clamp_size(*self.size)
        self.fbo = Fbo(size=size, group="m3_ripple_behavior")
        self.set_shader(self.fbo)
        with self.fbo:
            ClearColor(0, 0, 0, 0)
            ClearBuffers()
            Color(1, 1, 1, 1)
            self.rect = Rectangle(pos=(0, 0), size=size)

    ripple.init_fbos = init_fbos
    ripple._bunkercalc_patched = True
