"""Install a downloaded APK through Android's PackageInstaller.

The session API streams the APK straight to the system installer, so no
FileProvider or storage permission is needed. Android reports the progress
back through a PendingIntent delivered to the activity as a new intent.
"""

from __future__ import annotations

import os
import secrets
from typing import Callable, Optional

from kivy.clock import Clock
from kivy.logger import Logger

INSTALL_ACTION = "org.c4pointer.bunkercalc.INSTALL_STATUS"
TOKEN_EXTRA = "org.c4pointer.bunkercalc.TOKEN"
CONFIRM_ACTION_PREFIX = "android.content.pm.action.CONFIRM_"
STATUS_PENDING_USER_ACTION = -1
STATUS_SUCCESS = 0

_listener: Optional[Callable[[str], None]] = None
_session_id: Optional[int] = None  # the only session whose callbacks are trusted
_token: Optional[str] = None  # random value only our PendingIntent carries
_confirmed = False  # the confirmation screen is opened once per session
_bound = False


def can_install() -> bool:
    """Whether the user allowed this app to install packages (Android 8+)."""
    from android import api_version, mActivity

    if api_version < 26:
        return True
    return bool(mActivity.getPackageManager().canRequestPackageInstalls())


def open_install_permission_settings() -> None:
    from android import mActivity
    from jnius import autoclass

    Intent = autoclass("android.content.Intent")
    Settings = autoclass("android.provider.Settings")
    Uri = autoclass("android.net.Uri")
    intent = Intent(
        Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
        Uri.parse("package:" + mActivity.getPackageName()),
    )
    mActivity.startActivity(intent)


def _is_system_installer(confirm) -> bool:
    """Whether the intent is an install confirmation handled by a system app."""
    from android import mActivity
    from jnius import autoclass

    ApplicationInfo = autoclass("android.content.pm.ApplicationInfo")
    if not str(confirm.getAction() or "").startswith(CONFIRM_ACTION_PREFIX):
        return False
    manager = mActivity.getPackageManager()
    component = confirm.resolveActivity(manager)
    if component is None:
        return False
    try:
        info = manager.getApplicationInfo(component.getPackageName(), 0)
    except Exception:
        return False
    return bool(info.flags & ApplicationInfo.FLAG_SYSTEM)


def _report(text: str) -> None:
    if _listener:
        Clock.schedule_once(lambda dt: _listener(text))


def _on_new_intent(intent) -> None:
    """Handle a PackageInstaller status callback.

    The activity is exported, so any app can send it an intent that imitates
    this callback. The embedded confirmation intent is therefore launched only
    when the callback carries the random token of the session this module
    created, only once, only when it is an install confirmation handled by a
    system app, and never with URI permission grants attached.
    """
    global _session_id, _token, _confirmed
    from android import mActivity
    from jnius import autoclass, cast

    if intent.getAction() != INSTALL_ACTION:
        return
    PackageInstaller = autoclass("android.content.pm.PackageInstaller")
    Intent = autoclass("android.content.Intent")
    session_id = intent.getIntExtra(PackageInstaller.EXTRA_SESSION_ID, -1)
    token = intent.getStringExtra(TOKEN_EXTRA) or ""
    if (
        _session_id is None
        or _token is None
        or session_id != _session_id
        or not secrets.compare_digest(token, _token)
    ):
        Logger.warning("updater: ignored an install status for an unknown session")
        return
    status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, -999)
    if status == STATUS_PENDING_USER_ACTION:
        extra = intent.getParcelableExtra(Intent.EXTRA_INTENT)
        confirm = cast("android.content.Intent", extra) if extra else None
        if _confirmed or confirm is None or not _is_system_installer(confirm):
            Logger.warning("updater: ignored an untrusted confirmation intent")
            _session_id = _token = None
            _report("Android did not offer its own installer")
            return
        _confirmed = True
        confirm.removeFlags(
            Intent.FLAG_GRANT_READ_URI_PERMISSION
            | Intent.FLAG_GRANT_WRITE_URI_PERMISSION
            | Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION
            | Intent.FLAG_GRANT_PREFIX_URI_PERMISSION
        )
        mActivity.startActivity(confirm)
        return
    _session_id = _token = None
    if status == STATUS_SUCCESS:
        return
    message = intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE) or ""
    Logger.warning(f"updater: install failed, status={status} {message}")
    _report(f"Install failed: {message or status}")


def _signers(info, api_version: int) -> set[str]:
    """Certificates an installed or downloaded package is signed with."""
    if api_version >= 28:
        signing = info.signingInfo
        found = signing.getApkContentsSigners() if signing is not None else None
    else:
        found = info.signatures
    return {str(item.toCharsString()) for item in found or []}


def check_package(path: str) -> None:
    """Refuse a package that is not a newer version of this very app.

    Android only compares the signature with an installed app of the same
    name, so it would happily offer to install a different app instead.
    """
    from android import api_version, mActivity

    manager = mActivity.getPackageManager()
    flags = 0x08000000 if api_version >= 28 else 0x40  # GET_SIGNING_CERTIFICATES
    new = manager.getPackageArchiveInfo(path, flags)
    own = manager.getPackageInfo(mActivity.getPackageName(), flags)
    if new is None:
        raise ValueError("the downloaded file is not a valid package")
    if new.packageName != own.packageName:
        raise ValueError("the package is a different app")
    certificates = _signers(own, api_version)
    if not certificates or _signers(new, api_version) != certificates:
        raise ValueError("the package is not signed by the maker of BunkerCalc")
    if new.versionCode <= own.versionCode:
        raise ValueError("the package is not newer than this version")


def install_apk(path: str, on_failure: Callable[[str], None]) -> None:
    """Hand the APK over to the system installer (shows the confirm dialog)."""
    global _listener, _bound, _session_id, _token, _confirmed
    from android import activity, api_version, mActivity
    from jnius import autoclass

    _listener = on_failure
    if not _bound:
        activity.bind(on_new_intent=_on_new_intent)
        _bound = True

    Intent = autoclass("android.content.Intent")
    PendingIntent = autoclass("android.app.PendingIntent")
    SessionParams = autoclass("android.content.pm.PackageInstaller$SessionParams")

    check_package(path)
    installer = mActivity.getPackageManager().getPackageInstaller()
    params = SessionParams(SessionParams.MODE_FULL_INSTALL)
    params.setAppPackageName(mActivity.getPackageName())
    session_id = installer.createSession(params)
    session = installer.openSession(session_id)
    try:
        size = os.path.getsize(path)
        stream = session.openWrite("bunkercalc.apk", 0, size)
        with open(path, "rb") as apk:
            while True:
                chunk = apk.read(512 * 1024)
                if not chunk:
                    break
                stream.write(chunk, 0, len(chunk))
        session.fsync(stream)
        stream.close()

        intent = Intent(mActivity, mActivity.getClass())
        intent.setAction(INSTALL_ACTION)
        intent.setPackage(mActivity.getPackageName())
        token = secrets.token_urlsafe(32)
        # Not intent.putExtra(): it has many overloads, and pyjnius picks one
        # that stores a Python string as an array, which reads back as null.
        extras = autoclass("android.os.Bundle")()
        extras.putString(TOKEN_EXTRA, token)
        intent.putExtras(extras)
        flags = PendingIntent.FLAG_UPDATE_CURRENT
        if api_version >= 31:
            flags |= PendingIntent.FLAG_MUTABLE
        pending = PendingIntent.getActivity(mActivity, session_id, intent, flags)
        _session_id, _token, _confirmed = session_id, token, False
        session.commit(pending.getIntentSender())
    except Exception:
        _session_id = _token = None
        session.abandon()
        raise
    finally:
        session.close()
