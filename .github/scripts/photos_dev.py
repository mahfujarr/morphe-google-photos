"""Detect Photos releases, gate on issues and validate dev patch builds."""
import datetime
import json
import os
from pathlib import Path
import re
import subprocess
import sys

COMPAT = Path("patches/src/main/kotlin/app/morphe/patches/shared/compat/AppCompatibilities.kt")
PACKAGE = "com.google.android.apps.photos"
SOURCES = {
    "APKMirror": "https://www.apkmirror.com/apk/google-inc/photos/",
    "Uptodown": "https://google-photos.en.uptodown.com/android",
}
VERSION = r"\d+\.\d+\.\d+\.\d+"


def output(*cmd):
    return subprocess.check_output(cmd, text=True).strip()


def numbers(version):
    return tuple(map(int, version.split(".")))


def latest(versions):
    return max((v for v in versions if re.fullmatch(VERSION, v)), key=numbers)


def supported(source):
    return re.findall(r'"(' + VERSION + r')"', source)


def blocker(issues, version):
    family = ".".join(version.split(".")[:2])
    pattern = rf"(?<![\d.])(?:{re.escape(version)}|{re.escape(family)})(?!\d|\.\d)"
    for issue in issues:
        if "pull_request" in issue:
            continue
        if issue["state"] == "closed" and issue.get("state_reason") != "not_planned":
            continue
        if re.search(pattern, issue["title"] + "\n" + (issue["body"] or "")):
            return issue["html_url"]


def blocked(version):
    pages = json.loads(output("gh", "api", "--paginate", "--slurp",
                              "repos/{owner}/{repo}/issues?state=all&per_page=100"))
    link = blocker((issue for page in pages for issue in page), version)
    if link:
        print(f"Skipping {version} due to {link}")
    return link


def next_dev(stable, tags):
    major, minor, patch = numbers(stable)
    base = f"{major}.{minor}.{patch + 1}-dev."
    used = [int(tag.removeprefix("v" + base)) for tag in tags
            if re.fullmatch("v" + re.escape(base) + r"\d+", tag)]
    return base + str(max(used, default=0) + 1)


def fetch(name, url, download):
    from src.core.network import NetworkManager, NetworkError
    from src.scrapers.apkmirror import APKMirrorScraper
    from src.scrapers.base import ScraperError
    from src.scrapers.uptodown import UptodownScraper

    scraper_type = {"Uptodown": UptodownScraper, "APKMirror": APKMirrorScraper}[name]
    try:
        with NetworkManager(use_solver=False) as net:
            scraper = scraper_type(net)
            meta = scraper.cached_metadata(url)
            if meta.pkg_name != PACKAGE:
                raise ValueError("Unexpected Photos package")
            if not download:
                return latest(meta.versions)
            if download not in meta.versions:
                raise ValueError("Requested version unavailable")
            result = scraper.download(url, download, Path("stock.apk"), "arm64-v8a", "nodpi")
            if result.is_bundle or result.path != Path("stock.apk"):
                raise ValueError("A standalone arm64 APK is required")
            return download
    except (NetworkError, ScraperError) as exc:
        raise ValueError(type(exc).__name__) from exc


def source(download=None):
    versions = []
    for name, url in SOURCES.items():
        try:
            version = fetch(name, url, download)
        except ValueError as exc:
            print(f"::warning::{name}: {exc}")
            continue
        print(f"{name}: {version}")
        if download:
            return version
        versions.append(version)
    if not versions:
        raise RuntimeError("No usable Photos source")
    return latest(versions)


def detect():
    version = source()
    known = latest(supported(COMPAT.read_text()))
    print(f"Latest Photos {version}, highest target {known}")
    if numbers(version) <= numbers(known) or blocked(version):
        return
    stable = re.search(r"^version\s*=\s*(\d+\.\d+\.\d+)\s*$", Path("gradle.properties").read_text(), re.M)[1]
    dev = next_dev(stable, output("git", "tag").splitlines())
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        print(f"photos={version}\ndev={dev}", file=out)


def prepare(version):
    if not re.fullmatch(VERSION, version):
        raise ValueError(version)
    source_text = COMPAT.read_text()
    marker = "targets = listOf(\n"
    if source_text.count(marker) != 1 or version in supported(source_text):
        raise ValueError("Unexpected compatibility list")
    target = f'            AppTarget(\n                version = "{version}",\n                isExperimental = true,\n            ),\n'
    COMPAT.write_text(source_text.replace(marker, marker + target))


def verify(log, result, catalog, version, dev):
    if catalog["version"] != dev or not catalog["patches"]:
        raise ValueError("Incorrect patch catalog")
    if (not result["success"] or result["failedPatches"] or result["packageName"] != PACKAGE
            or result["packageVersion"] != version or
            {s["step"] for s in result["stepResults"] if s["success"]} !=
            {"PATCHING", "REBUILDING", "SIGNING"}):
        raise ValueError("Morphe did not successfully patch the expected Photos APK")
    applied = set(result["appliedPatches"])
    for hook in ("Patched OneGoogle ring model", "Bound BentoDecorationPatch",
                 "Bound GmsCoreSystemCompat", "Bound Toolkit symbols", "Bound StoryFontResolver"):
        if hook not in log:
            raise ValueError(f"Missing hook: {hook}")
    for patch in catalog["patches"]:
        if patch["name"] not in applied:
            raise ValueError(f"Missing patch: {patch['name']}")
        targets = [t for pkg in patch["compatiblePackages"] if pkg["packageName"] == PACKAGE
                   for t in pkg["targets"]]
        if not any(t["version"] == version and t["isExperimental"] for t in targets):
            raise ValueError(f"Missing experimental target for {patch['name']}")
    for line in log.splitlines():
        if re.search(r"(WARNING|WARN|SEVERE|ERROR):|not found|\b(failed|skipped|missing)\b", line, re.I):
            raise ValueError(line)


def bundle(version, dev):
    repo = os.environ["GITHUB_REPOSITORY"]
    data = dict(version=dev, signature_download_url="",
                created_at=datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
                description=f"Experimental Google Photos {version} support. Patching tested only.",
                download_url=f"https://github.com/{repo}/releases/download/v{dev}/patches-{dev}.mpp")
    Path("patches-bundle.json").write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    action = sys.argv[1]
    if action == "detect":
        detect()
    else:
        photos, dev = os.environ["PHOTOS"], os.environ["DEV"]
        if action == "download":
            source(photos)
        elif action == "prepare":
            prepare(photos)
        elif action == "verify":
            verify(Path("patch.log").read_text(), json.loads(Path("result.json").read_text()),
                   json.loads(Path("patches-list.json").read_text()), photos, dev)
            bundle(photos, dev)
        elif action == "guard":
            sys.exit(bool(blocked(photos)))
        else:
            raise ValueError(action)
