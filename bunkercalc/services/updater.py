"""Check GitHub Releases for a newer APK and download it.

Only the standard library is used so the module also runs on Android without
extra recipes. Network calls block; run them from a worker thread.
"""

from __future__ import annotations

import json
import re
import ssl
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Optional

REPOSITORY = "c4pointer/bunker_calc"
API_URL = "https://api.github.com/repos/{repo}/releases?per_page=20"
RELEASES_URL = f"https://github.com/{REPOSITORY}/releases"
USER_AGENT = "BunkerCalc-updater"
TIMEOUT = 20
MAX_ANSWER = 5_000_000  # bytes
MAX_PACKAGE = 200_000_000
UPDATE_FILE = "update.apk"  # the downloaded package in the cache folder
FINAL = 99  # pre-release slot used for final releases, see version_code()

_VERSION = re.compile(
    r"v?\.?(\d+)\.(\d+)\.(\d+)(?:[-.]?(?:beta|rc|b|a|alpha)\.?(\d+))?", re.IGNORECASE
)


class UpdateError(Exception):
    """Raised when the update check or download fails."""


class RateLimited(UpdateError):
    """GitHub allows 60 checks an hour from one internet address.

    A whole ship often shares one address, so this is not the user's fault.
    """

    def __init__(self, until: Optional[datetime] = None):
        self.until = until  # local time
        when = f"after {until:%H:%M}" if until else "in an hour"
        super().__init__(
            "GitHub has had too many update checks from this network. "
            f"Try again {when}."
        )


def _rate_limited(error: urllib.error.HTTPError) -> Optional[RateLimited]:
    """The limit behind a refused request, or ``None`` for another reason."""
    headers = error.headers or {}
    spent = headers.get("X-RateLimit-Remaining") == "0"
    if error.code != 429 and not (error.code == 403 and spent):
        return None
    try:
        until = datetime.fromtimestamp(int(headers.get("X-RateLimit-Reset")))
    except (TypeError, ValueError, OverflowError, OSError):
        until = None
    return RateLimited(until)


@dataclass(frozen=True)
class Release:
    version: str
    tag: str
    notes: str
    page_url: str
    apk_url: str
    apk_size: int
    prerelease: bool


def parse_version(text: str) -> Optional[tuple[int, int, int, int]]:
    """ "v2.0.1-beta.3" -> (2, 0, 1, 3); a final release sorts above betas."""
    found = _VERSION.search(text or "")
    if not found:
        return None
    major, minor, patch, pre = found.groups()
    return int(major), int(minor), int(patch), int(pre) if pre else FINAL


def version_code(version: str) -> int:
    """Android versionCode for a version string (must grow with every release)."""
    parsed = parse_version(version)
    if parsed is None:
        raise ValueError(f"Not a version: {version!r}")
    major, minor, patch, pre = parsed
    if minor > 99 or patch > 99 or pre > FINAL:
        raise ValueError(f"Version part out of range: {version!r}")
    return major * 1_000_000 + minor * 10_000 + patch * 100 + pre


def is_newer(candidate: str, current: str) -> bool:
    new, old = parse_version(candidate), parse_version(current)
    return bool(new and old and new > old)


def _context() -> ssl.SSLContext:
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


class _HttpsOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.lower().startswith("https://"):
            raise UpdateError("The server redirected to an insecure address")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(url: str):
    if not url.lower().startswith("https://"):
        raise UpdateError("Only secure addresses are used")
    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"},
    )
    opener = urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=_context()), _HttpsOnly()
    )
    return opener.open(request, timeout=TIMEOUT)


def pick_release(
    releases: list, current: str, include_prereleases: bool = False
) -> Optional[Release]:
    """Newest release that is newer than ``current`` and ships an APK.

    Someone running a pre-release is always offered newer pre-releases.
    """
    parsed = parse_version(current)
    if parsed is not None and parsed[3] != FINAL:
        include_prereleases = True
    best: Optional[Release] = None
    for item in releases:
        if not isinstance(item, dict) or item.get("draft"):
            continue
        prerelease = bool(item.get("prerelease"))
        if prerelease and not include_prereleases:
            continue
        tag = str(item.get("tag_name") or "")
        if not is_newer(tag, current):
            continue
        apk = next(
            (
                asset
                for asset in item.get("assets") or []
                if str(asset.get("name", "")).lower().endswith(".apk")
            ),
            None,
        )
        if apk is None:
            continue
        release = Release(
            version=tag.lstrip("v."),
            tag=tag,
            notes=str(item.get("body") or "").strip(),
            page_url=str(item.get("html_url") or ""),
            apk_url=str(apk.get("browser_download_url") or ""),
            apk_size=int(apk.get("size") or 0),
            prerelease=prerelease,
        )
        if best is None or parse_version(release.tag) > parse_version(best.tag):
            best = release
    return best


def check(
    current: str, include_prereleases: bool = False, repository: str = REPOSITORY
) -> Optional[Release]:
    """Return a newer release or ``None`` when the app is up to date."""
    try:
        with _open(API_URL.format(repo=repository)) as response:
            releases = json.loads(response.read(MAX_ANSWER).decode("utf-8"))
    except Exception as exc:
        limited = _rate_limited(exc) if isinstance(exc, urllib.error.HTTPError) else None
        raise limited or UpdateError(f"Cannot reach GitHub: {exc}") from exc
    if not isinstance(releases, list):
        raise UpdateError("Unexpected answer from GitHub")
    return pick_release(releases, current, include_prereleases)


def download(
    release: Release,
    target: str,
    progress: Optional[Callable[[int, int], None]] = None,
) -> str:
    """Download the release APK into ``target``; returns the file path."""
    if not release.apk_url.startswith("https://"):
        raise UpdateError("Release has no secure download link")
    done = 0
    try:
        with _open(release.apk_url) as response, open(target, "wb") as out:
            total = int(response.headers.get("Content-Length") or release.apk_size)
            while True:
                chunk = response.read(256 * 1024)
                if not chunk:
                    break
                done += len(chunk)
                if done > MAX_PACKAGE:
                    raise UpdateError("The package is larger than expected")
                out.write(chunk)
                if progress:
                    progress(done, total)
    except Exception as exc:
        raise UpdateError(f"Download failed: {exc}") from exc
    if release.apk_size and done != release.apk_size:
        raise UpdateError("Download is incomplete, try again")
    return target
