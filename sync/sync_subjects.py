"""Interactively rsync subject folders from a Samba share to an SSH server (macOS and Windows).

Usage: python sync_subjects.py     (settings: config.txt next to this file)
"""

import configparser
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote

WINDOWS = os.name == "nt"
CONFIG = Path(__file__).with_name("config.txt")


def load_config() -> tuple[str, str, str, str]:
    if not CONFIG.is_file():
        sys.exit(f"Missing {CONFIG}: copy config.template to config.txt and fill it in.")
    parser = configparser.ConfigParser(interpolation=None)
    parser.read_string("[sync]\n" + CONFIG.read_text(encoding="utf-8-sig"))
    cfg = parser["sync"]
    smb = re.fullmatch(r"(?:smb:)?//([^/]+)/([^/]+(?:/[^/]+)*)/?", cfg.get("SMB_ADDRESS", "").replace("\\", "/"))
    if not smb:
        sys.exit("config.txt: SMB_ADDRESS must look like //server/share or //server/share/folder")
    ssh, ssh_dir = cfg.get("SSH_ADDRESS", ""), cfg.get("SSH_DIR", "").rstrip("/")
    if not re.fullmatch(r"[A-Za-z0-9_][\w.@-]*", ssh):
        sys.exit("config.txt: SSH_ADDRESS must look like user@host")
    # goes through the remote shell, so no spaces or shell characters
    if not re.fullmatch(r"/[A-Za-z0-9_./-]+", ssh_dir):
        sys.exit("config.txt: SSH_DIR must be an absolute path without spaces or special characters")
    return smb[1], smb[2], ssh, ssh_dir


def connect(server: str, share: str, user: str) -> Path:
    """Connect to the share; the OS tool prompts for the password, so it never shows up in `ps`."""
    if WINDOWS:
        # log in to the share itself; folders below it are plain paths
        unc = rf"\\{server}\{share.split('/')[0]}"
        subprocess.run(["net", "use", unc, "*", f"/user:{user}", "/persistent:no"], check=True)
        return Path(f"//{server}/{share}")
    mount = tempfile.mkdtemp(prefix="smb_sync_")
    login = quote(user.replace("\\", ";"), safe=";")  # DOMAIN\user -> DOMAIN;user
    try:
        # -s: new session, so this works while the share is also mounted in Finder
        subprocess.run(
            ["mount_smbfs", "-s", "-o", "ro,nobrowse", f"//{login}@{server}/{quote(share)}", mount], check=True
        )
    except BaseException:
        os.rmdir(mount)
        raise
    return Path(mount)


def disconnect(root: Path) -> None:
    if WINDOWS:
        subprocess.run(["net", "use", root.drive, "/delete", "/y"])
    elif subprocess.run(["umount", str(root)]).returncode == 0:
        os.rmdir(root)
    else:
        print(f"Could not unmount {root}; run: diskutil unmount force {root}")


def select(names: list[str], choice: str) -> list[str] | None:
    """Integer-named subjects matching 'all' or 'LOW-HIGH' (inclusive); None if choice is invalid."""
    subjects = sorted((n for n in names if re.fullmatch(r"[0-9]+", n)), key=int)
    if choice.strip().lower() == "all":
        return subjects
    m = re.fullmatch(r"\s*([0-9]+)\s*-\s*([0-9]+)\s*", choice)
    if not m or int(m[1]) > int(m[2]):
        return None
    return [n for n in subjects if int(m[1]) <= int(n) <= int(m[2])]


def find_subjects(source: Path) -> list[str]:
    try:
        subjects = select([p.name for p in source.iterdir() if p.is_dir()], "all")
    except OSError as e:
        sys.exit(f"Cannot open SMB_ADDRESS: {e.strerror}")
    if not subjects:
        sys.exit("No folders with integer names in SMB_ADDRESS; point it at the folder that holds the subjects.")
    print(f"Found {len(subjects)} subjects ({subjects[0]} to {subjects[-1]}).")
    return subjects


def ask_collection(source_name: str) -> str:
    default = re.sub(r"[^A-Za-z0-9_.-]", "_", source_name).lstrip(".-")  # e.g. spaces are not allowed below
    while True:
        name = input(f"Collection name (leave blank to use {default}): ").strip() or default
        if re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", name):
            return name
        print("Use only letters, digits, '_', '-' and '.'")


def ask_subjects(subjects: list[str]) -> list[str]:
    while True:
        chosen = select(subjects, input("Subjects to copy (e.g. 1001-1050, or all): "))
        if chosen:
            return chosen
        print("Enter LOW-HIGH or all." if chosen is None else "No subjects in that range.")


def copy(source: Path, subjects: list[str], ssh: str, dest: str) -> int:
    # One rsync call = one SSH login. --rsync-path creates the nested directory, as --mkpath needs rsync >= 3.2.3.
    cmd = ["rsync", "-rtvz", "--progress", f"--rsync-path=mkdir -p {dest} && rsync"]
    if WINDOWS:
        # MSYS2/Cygwin rsync hangs with Windows' own ssh.exe; use the one installed beside it
        ssh_exe = Path(shutil.which("rsync")).with_name("ssh.exe")
        if not ssh_exe.is_file():
            sys.exit(f"No ssh.exe next to rsync in {ssh_exe.parent}; install openssh there (see README).")
        cmd += ["-e", f'"{ssh_exe.as_posix()}"']
    # relative names via cwd keep the command line under Windows' 32k limit
    return subprocess.run([*cmd, *subjects, f"{ssh}:{dest}/"], cwd=source).returncode


def main() -> None:
    server, share, ssh, ssh_dir = load_config()
    if not shutil.which("rsync"):
        sys.exit("rsync not found on PATH (see README).")
    user = input(f"Username for //{server}/{share}: ").strip()
    if not user:
        sys.exit("A username is required.")
    try:
        root = connect(server, share, user)
    except subprocess.CalledProcessError:
        sys.exit("Could not connect to the Samba share.")
    try:
        subjects = find_subjects(root)
        dest = f"{ssh_dir}/{ask_collection(share.split('/')[-1])}"
        subjects = ask_subjects(subjects)
        print(f"Copying {len(subjects)} subjects to {ssh}:{dest}/")
        code = copy(root, subjects, ssh, dest)
    finally:
        disconnect(root)
    if code:
        sys.exit(f"rsync failed (exit code {code}). Run again to continue; finished files are skipped.")
    print("Done.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\nCancelled.")
