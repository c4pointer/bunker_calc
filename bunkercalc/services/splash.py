"""Keep the Android loading screen until the app has really been drawn.

Two things remove it too early and leave a black screen: a timer in
python-for-android's activity, five seconds after the start, and Kivy, before
its first frame is on the display. ``hold`` switches the timer off and
``release`` removes the loading screen at the right moment.
"""

from __future__ import annotations

from . import crashlog


def hold() -> None:
    """Switch off the removal timer. Call it as early as possible."""
    try:
        from jnius import autoclass

        activity = autoclass("org.kivy.android.PythonActivity").mActivity
        timer = activity.loadingScreenRemovalTimer
        if timer is not None:
            timer.cancel()
        else:
            # The activity starts its own timer only while the field is empty.
            activity.loadingScreenRemovalTimer = autoclass("java.util.Timer")(True)
    except Exception as exc:  # cosmetic, must never stop the app
        crashlog.note(f"loading screen timer is still active: {exc!r}")


def release() -> None:
    from android import remove_presplash

    remove_presplash()
