"""Publish a verified Pepper beta repository from pinned public release assets."""

import argparse
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime, parsedate_to_datetime
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile


RELEASES = "https://github.com/friendlyventures/pepper-linux/releases/download"
KEY = "pepper-archive-keyring.gpg"
PIN = "b7446b2f7c22ab16d570794ac4c3622747702836706285707011328f034f33d6"
INDEX = "pepper-apt-indexes.tar.gz"
SUITE = "dists/beta"
ARCH = "main/binary-amd64"
POOL = "pool/main/p/pepper-messenger"
ROOT_FILES = [KEY, "SHA256SUMS", "SHA256SUMS.asc"]
LOCK = Path("release.json")


def check(ok, message):
    if not ok:
        raise SystemExit(message)


def digest(file):
    check(file.is_file() and not file.is_symlink(), f"Invalid file {file}")
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def version(value):
    check(re.fullmatch(r"1\.(?:[13579]|[1-9]\d*[13579])\.(?:0|[1-9]\d*)", value, re.ASCII), "Invalid beta")
    return tuple(map(int, value.split(".")))


def deb(v):
    return f"pepper_{v}_amd64.deb"


def image(v):
    return f"Pepper-{v}-amd64.AppImage"


def assets(v, previous):
    version(v)
    names = {file: v for file in [*ROOT_FILES, INDEX, deb(v), image(v)]}
    if previous:
        check(version(previous) < version(v), "Previous release must be older")
        names[deb(previous)] = previous
    return names


def signed(pages, v, files):
    key = pages / KEY
    check(digest(key) == PIN, "Unexpected archive key")
    with tempfile.TemporaryDirectory() as scratch:
        verify = ["gpgv", "--homedir", scratch, "--keyring", key.resolve()]
        sums = pages / "SHA256SUMS"
        subprocess.run([*verify, pages / "SHA256SUMS.asc", sums], check=True)
        expected = [f"{files[name]}  {name}" for name in (deb(v), image(v))]
        check(sums.read_text() == "\n".join(sorted(expected)) + "\n", "Installer digests differ")
        root = pages / SUITE
        release = root / "Release"
        subprocess.run([*verify, root / "Release.gpg", release], check=True)
        plain = subprocess.check_output([*verify, "--output", "-", root / "InRelease"])
        # Older gpgv includes the separator LF before the cleartext signature.
        expected_release = release.read_bytes()
        check(plain in (expected_release, expected_release + b"\n"), "InRelease mismatch")
        plain = expected_release
    issued = parsedate_to_datetime(re.search(rb"^Date: (.+)$", plain, re.M)[1].decode())
    now = datetime.now(timezone.utc)
    expires = issued + timedelta(days=90)
    check(issued <= now + timedelta(seconds=10) and now < expires, "Invalid APT index date")
    expected = [
        "Origin: Pepper", "Label: Pepper", "Suite: beta", "Codename: beta",
        "Date: " + format_datetime(issued, usegmt=True),
        "Valid-Until: " + format_datetime(expires, usegmt=True),
        "Architectures: amd64", "Components: main", "Acquire-By-Hash: yes", "SHA256:",
    ]
    indexes = [f"{SUITE}/{file}" for file in ("Release", "Release.gpg", "InRelease")]
    package = (root / ARCH / "Packages").read_bytes()
    check(gzip.decompress((root / ARCH / "Packages.gz").read_bytes()) == package, "Inconsistent Packages")
    check(package.endswith(b"\n\n") and b"\n\n" not in package[:-2], "Expected one package")
    for field, value in [("Package", "pepper-messenger"), ("Architecture", "amd64"), ("Version", v),
                         ("Filename", f"{POOL}/{deb(v)}"), ("SHA256", files[deb(v)]),
                         ("Size", str((pages / POOL / deb(v)).stat().st_size))]:
        found = re.findall(rf"^{field}:[ \t]*(.*)$", package.decode(), re.M | re.I)
        check(found == [value], f"Unexpected {field}")
    for name in ("Packages", "Packages.gz"):
        path = f"{ARCH}/{name}"
        file = root / path
        sha = digest(file)
        expected.append(f" {sha} {file.stat().st_size} {path}")
        by_hash = f"{ARCH}/by-hash/SHA256/{sha}"
        check(digest(root / by_hash) == sha, "Incorrect by-hash copy")
        indexes.extend([f"{SUITE}/{path}", f"{SUITE}/{by_hash}"])
    check(plain == ("\n".join(expected) + "\n").encode(), "Unexpected APT Release")
    return indexes


def pin(args):
    v = args.version
    names = assets(v, args.previous)
    pages, directory = args.pages, args.assets
    check({p.name for p in (pages / POOL).iterdir()} == {n for n in names if n.endswith(".deb")},
          "Wrong pool contents. Check --previous.")
    files = {name: digest(pages / name) for name in ROOT_FILES}
    for name in names:
        if name.endswith(".deb"):
            files[name] = digest(pages / POOL / name)
    files[image(v)] = digest(directory / image(v))
    check(digest(directory / deb(v)) == files[deb(v)], "Wrong installer")
    indexes = signed(pages, v, files)
    # Encode only the reviewed index files, with deterministic paths and metadata.
    data = io.BytesIO()
    with tarfile.open(mode="w", fileobj=data, format=tarfile.USTAR_FORMAT) as bundle:
        for path in sorted(indexes):
            item = tarfile.TarInfo(path)
            item.size = (pages / path).stat().st_size
            with (pages / path).open("rb") as src:
                bundle.addfile(item, src)
    for name in ROOT_FILES:
        shutil.copyfile(pages / name, directory / name)
    (directory / INDEX).write_bytes(gzip.compress(data.getvalue(), mtime=0))
    files[INDEX] = digest(directory / INDEX)
    lock = dict(version=v, previous=args.previous, sha256=files)
    LOCK.write_text(json.dumps(lock, indent=2, sort_keys=True) + "\n")


def assemble(args):
    lock = json.loads(LOCK.read_text())
    v, files = lock["version"], lock["sha256"]
    names = assets(v, lock["previous"])
    check(names.keys() == files.keys() and files[KEY] == PIN, "Unexpected release inventory")
    pages = Path("public")
    pages.mkdir()
    (pages / POOL).mkdir(parents=True)
    with tempfile.TemporaryDirectory() as temporary:
        directory = args.local or Path(temporary)
        for name, source in names.items():
            path = directory / name
            if not args.local:
                subprocess.run(["curl", "-q", "-fsSL", "--proto", "=https", "--max-time", "120",
                                "--retry", "3", "-o", path, f"{RELEASES}/v{source}/{name}"], check=True)
            check(digest(path) == files[name], f"Wrong digest for {name}")
            if name in ROOT_FILES:
                shutil.copyfile(path, pages / name)
            if name.endswith(".deb"):
                shutil.copyfile(path, pages / POOL / name)
        # Never extract archive paths or permissions. Materialize bounded, known data files only.
        seen = set()
        with tarfile.open(directory / INDEX, mode="r:gz") as bundle:
            for entry in bundle:
                pattern = rf"{SUITE}/(InRelease|Release(\.gpg)?|{ARCH}/(Packages(\.gz)?|by-hash/SHA256/[a-f0-9]{{64}}))"
                check(entry.isfile() and 0 < entry.size < 262144 and len(seen) < 7 and
                      re.fullmatch(pattern, entry.name) and entry.name not in seen, "Bad index entry")
                seen.add(entry.name)
                path = pages / entry.name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(bundle.extractfile(entry).read())
    check(set(signed(pages, v, files)) == seen, "Incomplete repository")
    print(f"Verified Pepper {v} for amd64")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True)
    prepare = commands.add_parser("pin")
    prepare.add_argument("version")
    prepare.add_argument("pages", type=Path)
    prepare.add_argument("assets", type=Path)
    prepare.add_argument("--previous")
    prepare.set_defaults(run=pin)
    publish = commands.add_parser("assemble")
    publish.add_argument("--local", type=Path)
    publish.set_defaults(run=assemble)
    args = parser.parse_args()
    args.run(args)
