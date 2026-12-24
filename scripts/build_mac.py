#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""The archive the public line on a Mac downloads (docs /system/install, M1 Macs).

    python3 scripts/build_mac.py --version V --root trusted-root.json \\
        --stage1 m1n1.bin --logo logo.icns --downloads DIR --out DIR

Every part from elsewhere is pinned by sha256 and refused when it is another.
The same inputs give the same bytes. It writes only new files and removes
nothing. It prints the two values scripts/install-mac.sh is published with.
"""
import argparse, gzip, hashlib, io, os, pathlib, re, subprocess, sys, tarfile, urllib.request, zipfile

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE / "src"))
from lisa_release import LINEAGE
from lisa_signed import NotSigned, trusted_root

PARTS = (
    ("python", "https://www.python.org/ftp/python/3.13.17/python-3.13.17-macos11.pkg",
     "3053592af66128269efab37fe7851a4894920b27c442aeec99ce4d34d17c07e3"),
    ("libffi", "https://ghcr.io/v2/homebrew/core/libffi/blobs/sha256:564ce412bbf20deb184e488fe9b1cbf94b5c770965e48567c829a5f580141a95",
     "564ce412bbf20deb184e488fe9b1cbf94b5c770965e48567c829a5f580141a95"),
    ("certifi", "https://files.pythonhosted.org/packages/6d/39/5eec3296860b94ac20bb8ed807725b88f6adfab3f343df592afd975f5f86/certifi-2026.11.20-py3-none-any.whl",
     "7422df25243767b9877031a2248cb14d09ddac9beee846f4cef3d5c9191d488f"),
    ("wheel", "https://files.pythonhosted.org/packages/e5/56/d194340cc4a57535e82e1bee9e89667ac4b7c13b5d3f59686deae3094dd5/cryptography-50.0.2-cp311-abi3-macosx_11_0_arm64.whl",
     "fa8f5efb344d6908a1ce62f4a24e2e5780f825d6f53f5f50ec5ffacac72936cb"),
    ("wheel", "https://files.pythonhosted.org/packages/49/d3/b8441a820a491ddfc024b0b0cf0393375b75ea13866d9c66727e54c2fc80/typing_extensions-4.16.0-py3-none-any.whl",
     "481caa481374e813c1b176ada14e97f1f67a4539ce9cfeb3f350d78d6370c2e8"),
    ("wheel", "https://files.pythonhosted.org/packages/4a/d2/a6c0296814556c68ee32009d9c2ad4f85f2707cdecfd7727951ec228005d/cffi-2.0.0-cp313-cp313-macosx_11_0_arm64.whl",
     "45d5e886156860dc35862657e1494b9bae8dfa63bf56796f2fb56e1679fc0bca"),
    ("wheel", "https://files.pythonhosted.org/packages/a0/e3/59cd50310fc9b59512193629e1984c1f95e5c8ae6e5d8c69532ccc65a7fe/pycparser-2.23-py3-none-any.whl",
     "e5c6e8d3fbad53479cab09ac03729e0a9faf2bee3db8208a550daf5af81a5934"),
)
FRAMEWORK = "Frameworks/Python.framework"
UNUSED = re.compile(r"Versions/3\.13/(include|share|lib/(tdb|tk|Tk|libtk|[^/]*tcl)[^/]*|"
                    r"lib/python3\.13/(test|idlelib|lib-dynload/(_test|_tkinter)[^/]*))(/|$)|(^|/)__pycache__(/|$)")
EPOCH = 1735689600


def name_of(kind, url):
    return "libffi-3.5.2-macos.tar.gz" if kind == "libffi" else url.rsplit("/", 1)[1]


def part(kind, url, sha256, folder):
    """The bytes of one part, downloaded once into `folder`."""
    path = folder / name_of(kind, url)
    if path.exists():
        raw = path.read_bytes()
    else:
        # GitHub's package host answers only with a token, which it gives anyone.
        request = urllib.request.Request(url, headers={"Authorization": "Bearer QQ=="} if kind == "libffi" else {})
        raw = urllib.request.urlopen(request, timeout=120).read()
    if hashlib.sha256(raw).hexdigest() != sha256:
        sys.exit(f"{path.name} is not the pinned file")
    if not path.exists():
        path.write_bytes(raw)
    return path, raw


def cpio(raw):
    """(name, mode, bytes) of an odc archive, as Apple's packages carry."""
    at = 0
    while raw[at:at + 6] == b"070707":
        field = lambda a, n: int(raw[at + a:at + a + n], 8)
        mode, names, size = field(18, 6), field(59, 6), field(65, 11)
        name = raw[at + 76:at + 76 + names - 1].decode()
        body = at + 76 + names
        if name == "TRAILER!!!":
            return
        yield name, mode, raw[body:body + size]
        at = body + size
    sys.exit("the Python package is not the archive it was")


def framework(path):
    payload = subprocess.run(["7z", "x", "-so", str(path), "Python_Framework.pkg/Payload"], check=True, stdout=subprocess.PIPE).stdout
    for name, mode, body in cpio(gzip.decompress(payload)):
        name = os.path.normpath(name)
        if name.rsplit("/", 1)[-1].startswith("._"):
            continue   # attributes macOS kept beside a file; venv read one as a script and told the person
        if name != "." and not UNUSED.search(name):
            yield f"{FRAMEWORK}/{name}", mode, body


def contents(args):
    """Every file of the archive: {name: (mode, bytes, link)}."""
    files = {}

    def add(name, mode, body, link=False):
        if name.startswith("/") or ".." in name.split("/") or name in files:
            sys.exit(f"{name} may not be in the archive")
        files[name] = (mode & 0o755, body, link)

    for path in sorted([*(HERE / "src").glob("*"), *(HERE / "src/step2").rglob("*"), *(HERE / "asahi_firmware").rglob("*")]):
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc":
            base = HERE if "asahi_firmware" in path.relative_to(HERE).parts else HERE / "src"
            add(str(path.relative_to(base)), path.stat().st_mode | 0o644, path.read_bytes())
    root = args.root.read_bytes()
    try:
        trusted_root(root, LINEAGE)
    except NotSigned as error:
        sys.exit(f"{args.root}: {error.detail}")
    add("trusted-root.json", 0o644, root)
    add("LICENSE", 0o644, (HERE / "LICENSE").read_bytes())
    add("boot/m1n1.bin", 0o644, args.stage1.read_bytes())
    add("logo.icns", 0o644, args.logo.read_bytes())
    add("version.tag", 0o644, (args.version + "\n").encode())
    versions = f"{FRAMEWORK}/Versions/3.13"
    for kind, url, sha256 in PARTS:
        path, raw = part(kind, url, sha256, args.downloads)
        if kind == "python":
            for name, mode, body in framework(path):
                if mode & 0o170000 == 0o120000:
                    add(name, 0o755, body, link=True)
                elif mode & 0o170000 == 0o100000 and name != f"{versions}/etc/openssl/cert.pem":
                    add(name, mode, body)
        elif kind == "libffi":
            with tarfile.open(fileobj=io.BytesIO(raw)) as t:
                for m in t:
                    if re.search(r"/lib/libffi[^/]*\.dylib$", m.name):
                        body = m.linkname.encode() if m.issym() else t.extractfile(m).read()
                        add(f"{versions}/lib/{m.name.rsplit('/', 1)[1]}", 0o755, body, link=m.issym())
        elif kind == "certifi":
            add(f"{versions}/etc/openssl/cert.pem", 0o644, zipfile.ZipFile(io.BytesIO(raw)).read("certifi/cacert.pem"))
        else:
            add(path.name, 0o644, raw)
    return files


def archive(files):
    out = io.BytesIO()
    with gzip.GzipFile(fileobj=out, mode="wb", filename="", mtime=EPOCH) as z, tarfile.open(fileobj=z, mode="w", format=tarfile.PAX_FORMAT) as t:
        for name, (mode, body, link) in sorted(files.items()):
            row = tarfile.TarInfo(name)
            row.mode, row.mtime = mode, EPOCH
            if link:
                row.type, row.linkname = tarfile.SYMTYPE, body.decode()
                t.addfile(row)
            else:
                row.size = len(body)
                t.addfile(row, io.BytesIO(body))
    return out.getvalue()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--version", required=True)
    for name in ("root", "stage1", "logo", "downloads", "out"):
        p.add_argument("--" + name, required=True, type=pathlib.Path)
    args = p.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*", args.version):
        sys.exit("a version is letters, digits, dots and dashes")
    raw = archive(contents(args))
    name = f"installer-{args.version}.tar.gz"
    with open(args.out / name, "xb") as f:
        f.write(raw)
    print(f"INSTALLER={name}\nSHA256={hashlib.sha256(raw).hexdigest()}\nLENGTH={len(raw)}")


if __name__ == "__main__":
    main()
