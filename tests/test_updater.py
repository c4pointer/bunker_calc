import configparser
import urllib.error
from datetime import datetime
from email.message import Message
from pathlib import Path

import pytest

from bunkercalc import __version__
from bunkercalc.services import updater

ROOT = Path(__file__).resolve().parent.parent


def release(tag, prerelease=False, apk=True, draft=False):
    assets = [{"name": "notes.txt", "browser_download_url": "https://x/notes.txt"}]
    if apk:
        assets.append(
            {
                "name": f"bunkercalc-{tag}.apk",
                "browser_download_url": f"https://example.org/{tag}.apk",
                "size": 1234,
            }
        )
    return {
        "tag_name": tag,
        "prerelease": prerelease,
        "draft": draft,
        "body": "notes",
        "html_url": f"https://example.org/{tag}",
        "assets": assets,
    }


@pytest.mark.parametrize(
    "text, expected",
    [
        ("2.0.0", (2, 0, 0, 99)),
        ("v2.0.0", (2, 0, 0, 99)),
        ("v.1.1.3", (1, 1, 3, 99)),
        ("v2.0.0-beta.1", (2, 0, 0, 1)),
        ("v.1.1.1-beta.9", (1, 1, 1, 9)),
        ("2.1.0-rc.2", (2, 1, 0, 2)),
        ("nonsense", None),
        ("", None),
    ],
)
def test_parse_version(text, expected):
    assert updater.parse_version(text) == expected


def test_ordering():
    assert updater.is_newer("v2.0.0", "2.0.0-beta.3")
    assert updater.is_newer("v2.0.0-beta.2", "2.0.0-beta.1")
    assert updater.is_newer("v2.0.1-beta.1", "2.0.0")
    assert not updater.is_newer("v2.0.0", "2.0.0")
    assert not updater.is_newer("v.1.1.3", "2.0.0-beta.1")
    assert not updater.is_newer("garbage", "2.0.0")


def test_version_codes_grow_with_versions():
    order = ["1.1.3", "2.0.0-beta.1", "2.0.0-beta.2", "2.0.0", "2.0.1-beta.1",
             "2.0.1", "2.1.0", "3.0.0-beta.1"]
    codes = [updater.version_code(version) for version in order]
    assert codes == sorted(codes)
    assert len(set(codes)) == len(codes)
    assert updater.version_code("2.0.0-beta.1") == 2000001


def test_spec_version_code_matches_package_version():
    """Android refuses an update whose versionCode did not grow."""
    spec = configparser.ConfigParser(interpolation=None)
    spec.read(ROOT / "buildozer.spec")
    assert int(spec["app"]["android.numeric_version"]) == updater.version_code(
        __version__
    )


def test_pick_release_skips_prereleases_by_default():
    releases = [release("v2.1.0-beta.1", prerelease=True), release("v2.0.1"),
                release("v2.0.0")]
    assert updater.pick_release(releases, "2.0.0").tag == "v2.0.1"
    assert updater.pick_release(releases, "2.0.0", True).tag == "v2.1.0-beta.1"


def test_pick_release_none_when_up_to_date():
    releases = [release("v2.0.0"), release("v.1.1.3")]
    assert updater.pick_release(releases, "2.0.0") is None


def test_pick_release_needs_an_apk_and_ignores_drafts():
    releases = [release("v2.2.0", apk=False), release("v2.1.0", draft=True),
                release("v2.0.5"), "junk", {}]
    found = updater.pick_release(releases, "2.0.0")
    assert found.tag == "v2.0.5"
    assert found.apk_url == "https://example.org/v2.0.5.apk"
    assert found.apk_size == 1234


def test_download_requires_https(tmp_path):
    insecure = updater.Release("2.0.1", "v2.0.1", "", "", "http://example.org/a.apk",
                               10, False)
    with pytest.raises(updater.UpdateError):
        updater.download(insecure, str(tmp_path / "a.apk"))


def test_prerelease_install_is_offered_newer_prereleases():
    releases = [release("v2.0.0-beta.2", prerelease=True)]
    assert updater.pick_release(releases, "2.0.0-beta.1").tag == "v2.0.0-beta.2"
    assert updater.pick_release(releases, "1.1.3") is None


def refused(monkeypatch, code, headers):
    """Make GitHub answer with an error; returns what check() raises."""
    message = Message()
    for name, value in headers.items():
        message[name] = value

    def answer(url):
        raise urllib.error.HTTPError(url, code, "rate limit exceeded", message, None)

    monkeypatch.setattr(updater, "_open", answer)
    with pytest.raises(updater.UpdateError) as caught:
        updater.check("2.0.0")
    return caught.value


def test_spent_limit_says_when_to_try_again(monkeypatch):
    until = datetime(2026, 12, 26, 17, 29)
    spent = {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": str(int(until.timestamp()))}
    error = refused(monkeypatch, 403, spent)
    assert isinstance(error, updater.RateLimited) and error.until == until
    assert "after 17:29" in str(error) and "403" not in str(error)


@pytest.mark.parametrize("reset", [None, "soon", "9" * 30])
def test_spent_limit_without_a_usable_time(monkeypatch, reset):
    headers = {"X-RateLimit-Reset": reset} if reset else {}
    error = refused(monkeypatch, 429, headers)
    assert isinstance(error, updater.RateLimited) and "in an hour" in str(error)


def test_other_refusals_are_not_called_a_limit(monkeypatch):
    for code, headers in ((403, {"X-RateLimit-Remaining": "12"}), (403, {}), (500, {})):
        error = refused(monkeypatch, code, headers)
        assert not isinstance(error, updater.RateLimited) and str(code) in str(error)
