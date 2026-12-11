import json
import hashlib

import pytest

from deploy.release import ReleaseError, resolve_update, validate_manifest


def manifest(version="1.2.0", minimum=1, maximum=1):
    return {
        "schema_version": 1,
        "gaze_version": version,
        "data_schema": {"min": minimum, "max": maximum},
        "images": {
            "api": "ghcr.io/shamukhametovrk/gaze-api@sha256:" + "a" * 64,
            "clickhouse": "clickhouse/clickhouse-server@sha256:" + "b" * 64,
        },
        "management_bundle": {"name": "gaze-management.tar.gz", "sha256": "c" * 64},
    }


def gh_release(tag, *, draft=False, prerelease=False, body=None):
    return {
        "tag_name": tag,
        "draft": draft,
        "prerelease": prerelease,
        "assets": [
            {"name": "gaze-release.json", "browser_download_url": f"https://github.com/shamukhametovrk/Gaze/releases/download/{tag}/gaze-release.json"},
            {"name": "gaze-management.tar.gz", "browser_download_url": f"https://github.com/shamukhametovrk/Gaze/releases/download/{tag}/gaze-management.tar.gz"},
        ],
    }


def test_selects_newest_stable_compatible_release_and_ignores_previews():
    releases = [
        gh_release("v1.4.0", prerelease=True),
        gh_release("v1.3.0", draft=True),
        gh_release("v1.2.1"),
        gh_release("v1.2.0"),
    ]
    payloads = {r["assets"][0]["browser_download_url"]: json.dumps(manifest("1.2.1")).encode() for r in releases if not r["draft"] and not r["prerelease"]}
    def get(url):
        return json.dumps(releases).encode() if "api.github.com" in url else payloads[url]

    found = resolve_update("1.2.0", 1, api_get=get)
    assert found.version == "1.2.1"
    assert found.images["api"].endswith("a" * 64)
    assert found.bundle_url.endswith("gaze-management.tar.gz")
    assert found.bundle_sha256 == "c" * 64


def test_no_compatible_newer_release_returns_none():
    releases = [gh_release("1.2.1")]
    payloads = {"https://github.com/shamukhametovrk/Gaze/releases/download/1.2.1/gaze-release.json": json.dumps(manifest("1.2.1", 2, 3)).encode()}
    def get(url):
        return json.dumps(releases).encode() if "api.github.com" in url else payloads[url]
    assert resolve_update("1.2.1", 1, api_get=get) is None


@pytest.mark.parametrize("mutation", [
    lambda m: m.update(schema_version=2),
    lambda m: m.update(gaze_version="9.9.9"),
    lambda m: m["images"].update(api="ghcr.io/example/gaze:latest"),
    lambda m: m["data_schema"].update(max=0),
])
def test_manifest_validation_fails_closed(mutation):
    value = manifest()
    mutation(value)
    with pytest.raises(ReleaseError):
        validate_manifest(value, "v1.2.0")


def test_missing_manifest_is_error():
    release = gh_release("1.2.1")
    release["assets"] = []
    def get(url):
        return json.dumps([release]).encode()
    assert resolve_update("1.2.0", 1, api_get=get) is None


def test_missing_management_bundle_skips_candidate():
    release = gh_release("1.2.1")
    release["assets"] = release["assets"][:1]
    payloads = {release["assets"][0]["browser_download_url"]: json.dumps(manifest("1.2.1")).encode()}
    def get(url):
        return json.dumps([release]).encode() if "api.github.com" in url else payloads[url]
    assert resolve_update("1.2.0", 1, api_get=get) is None


def test_bundle_download_digest_is_checked():
    from deploy.release import ReleaseSelection, download_management_bundle
    selection = ReleaseSelection("1.2.0", "v1.2.0", {}, {}, "", "https://github.com/x/a", hashlib.sha256(b"archive").hexdigest())
    assert download_management_bundle(selection, get=lambda _: b"archive") == b"archive"
    with pytest.raises(ReleaseError, match="SHA256"):
        download_management_bundle(selection, get=lambda _: b"tampered")
