import hashlib
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from desktop_assets import PLATFORMS, assemble, packages


class DesktopAssetsTest(unittest.TestCase):
    def test_assemble(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "dist"
            repo, version = "example/app", "1.0.0-beta51"
            base = f"https://github.com/{repo}/releases/download/v{version}/"
            for platform, system in PLATFORMS.items():
                build = root / f"desktop-{platform}"
                sums = {}
                for arch in ("amd64", "arm64"):
                    target = f"{system}-{arch}"
                    folder = build / target
                    folder.mkdir(parents=True)
                    for name in packages(system, arch, version):
                        (folder / name).write_bytes(name.encode())
                        sums[name] = hashlib.sha256(name.encode()).hexdigest()
                    archive = f"axonhub-desktop-{version}-{target}.tar.gz"
                    data = dict(version=version, url=base + archive, size=len(archive), signature="fixture")
                    if target == "windows-arm64":
                        delta = f"axonhub-desktop-1.0.0-to-{version}-{target}.delta"
                        (folder / delta).write_bytes(b"delta")
                        sums[delta] = hashlib.sha256(b"delta").hexdigest()
                        data["deltas"] = [{"from": "1.0.0", "url": base + delta, "size": 5, "signature": "fixture"}]
                    (folder / f"update-{target}.json").write_text(json.dumps(data))
                (build / "SHA256SUMS").write_text("".join(f"{h}  {n}\n" for n, h in sums.items()))

            def run():
                assemble(repo, "v" + version, root, out)

            linux = root / "desktop-Linux" / "linux-amd64"
            deb = linux / "axonhub-desktop_1.0.0~beta51_amd64.deb"
            deb.unlink()
            with self.assertRaisesRegex(ValueError, "Missing"):
                run()
            deb.write_bytes(b"tampered")
            with self.assertRaisesRegex(ValueError, "Checksum mismatch"):
                run()
            deb.write_bytes(deb.name.encode())
            update = linux / "update-linux-amd64.json"
            original = update.read_text()
            update.write_text(original.replace("beta51", "beta50"))
            with self.assertRaisesRegex(ValueError, "Wrong update version"):
                run()
            update.write_text(original)

            mac = root / "desktop-macOS"
            sums = (mac / "SHA256SUMS").read_text()
            for path in mac.glob("*/install.sh"):
                path.write_bytes(b"different")
            (mac / "SHA256SUMS").write_text(sums.replace(
                hashlib.sha256(b"install.sh").hexdigest(), hashlib.sha256(b"different").hexdigest()
            ))
            with self.assertRaisesRegex(ValueError, "Conflicting shared file"):
                run()
            self.assertFalse(out.exists())
            for path in mac.glob("*/install.sh"):
                path.write_bytes(b"install.sh")
            (mac / "SHA256SUMS").write_text(sums)
            run()

            files = out / "files"
            lines = (files / "SHA256SUMS").read_text().splitlines()
            self.assertEqual(len(lines), 17)  # 14 packages, two shared scripts, one delta.
            self.assertEqual(len(list((out / "updates").glob("update-*.json"))), 6)
            self.assertTrue((files / "axonhub-desktop_1.0.0.beta51_amd64.deb").exists())
            self.assertEqual(lines, [
                f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}"
                for p in sorted(files.iterdir(), key=lambda p: p.name) if p.name != "SHA256SUMS"
            ])


if __name__ == "__main__":
    unittest.main()
