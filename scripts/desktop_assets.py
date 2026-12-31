"""Assemble mygo's per-platform artifacts for a single draft release upload."""

import hashlib
import json
import re
import sys
from pathlib import Path

PLATFORMS = {"Linux": "linux", "Windows": "windows", "macOS": "darwin"}
RPM_ARCH = {"amd64": "x86_64", "arm64": "aarch64"}


def packages(system, arch, version):
    yield f"axonhub-desktop-{version}-{system}-{arch}.tar.gz"
    if system == "windows":
        yield f"axonhub-desktop-setup-{version}-{arch}.exe"
        yield "install.ps1"
    else:
        yield "install.sh"
        if system == "darwin":
            yield f"axonhub-desktop-{version}-{arch}.dmg"
        else:
            base, _, pre = version.partition("-")
            rpm = f"{base}~{pre}" if pre else base
            deb = rpm.replace("-", ".")
            yield f"axonhub-desktop_{deb}_{arch}.deb"
            yield f"axonhub-desktop-{rpm.replace('-', '_')}-1.{RPM_ARCH[arch]}.rpm"


def update_files(folder, repo, version, target):
    manifest = folder / f"update-{target}.json"
    data = json.loads(manifest.read_bytes())
    if data.get("version") != version:
        raise ValueError(f"Wrong update version: {manifest}")

    def verify(item, name):
        url = f"https://github.com/{repo}/releases/download/v{version}/{name}"
        if (item.get("url") != url or not item.get("signature")
                or item.get("size") != (folder / name).stat().st_size):
            raise ValueError(f"Wrong or unsigned update: {name}")

    verify(data, f"axonhub-desktop-{version}-{target}.tar.gz")
    deltas = []
    for delta in data.get("deltas", []):
        if not re.fullmatch(r"[0-9A-Za-z.+-]+", delta["from"]):
            raise ValueError("Invalid delta version")
        name = f"axonhub-desktop-{delta['from']}-to-{version}-{target}.delta"
        verify(delta, name)
        deltas.append(name)
    return manifest, deltas


def assemble(repo: str, tag: str, root: Path, out: Path):
    if not re.fullmatch(r"v\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?", tag):
        raise ValueError("Invalid desktop tag")
    version = tag[1:]
    files = {}
    updates = []
    for platform, system in PLATFORMS.items():
        build = root / f"desktop-{platform}"
        sums = {}
        for line in (build / "SHA256SUMS").read_text().splitlines():
            digest, name = line.split("  ", 1)
            if name in sums:
                raise ValueError(f"Duplicate checksum: {name}")
            sums[name] = digest

        expected = set()
        for arch in RPM_ARCH:
            target = f"{system}-{arch}"
            folder = build / target
            manifest, deltas = update_files(folder, repo, version, target)
            updates.append(manifest)
            for name in [*packages(system, arch, version), *deltas]:
                expected.add(name)
                path = folder / name
                if path.is_symlink() or not path.is_file() or not path.stat().st_size:
                    raise ValueError(f"Missing or invalid package: {path}")
                with path.open("rb") as stream:
                    digest = hashlib.file_digest(stream, "sha256").hexdigest()
                if sums.get(name) != digest:
                    raise ValueError(f"Checksum mismatch: {path}")
                # GitHub normalizes '~' to '.' in prerelease deb/rpm filenames.
                asset = name.replace("~", ".")
                if asset in files and files[asset][0] != digest:
                    raise ValueError(f"Conflicting shared file: {asset}")
                files[asset] = digest, path

        if expected != sums.keys():
            raise ValueError(f"Unexpected checksum entries: {platform}")

    # Do not stage anything until all platforms and duplicate scripts agree.
    dest = out / "files"
    dest.mkdir(parents=True)
    (out / "updates").mkdir()
    with (dest / "SHA256SUMS").open("x", encoding="ascii", newline="\n") as sums:
        for name, (digest, path) in sorted(files.items()):
            path.rename(dest / name)
            sums.write(f"{digest}  {name}\n")
    for manifest in updates:
        manifest.rename(out / "updates" / manifest.name)


if __name__ == "__main__":
    assemble(sys.argv[1], sys.argv[2], Path(sys.argv[3]), Path(sys.argv[4]))
