"""Entry point used by Buildozer and for running on the desktop."""

import os

from bunkercalc.services import crashlog, splash

if __name__ == "__main__":
    # Set by python-for-android; recording starts before Kivy is imported.
    private = os.environ.get("ANDROID_PRIVATE")
    if private:
        crashlog.install(os.path.join(private, "crash"))
        splash.hold()

    from bunkercalc.ui.app import run

    run()
