"""The install and uninstall scripts (install.sh, uninstall.sh). Installing downloads Python, ffmpeg and the speech
model, so it is not run here: what is checked is that both scripts parse, that the installer runs nothing before it
has been read to its end, and that uninstalling removes reelcut and keeps the reels unless asked."""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(not shutil.which("sh"), reason="needs a POSIX shell")


@pytest.mark.parametrize("script", ["install.sh", "uninstall.sh"])
def test_the_scripts_parse(script):
    r = subprocess.run(["sh", "-n", str(ROOT / script)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


@pytest.mark.parametrize("script", ["install.sh", "uninstall.sh"])
def test_nothing_runs_before_the_script_is_read_to_its_end(script):
    """Piped from curl, a script runs as it arrives: a cut connection must not run half of it, and no command may read
    the rest of the script as its input. Everything is in main(), called on the last line, with nothing on stdin."""
    lines = [ln for ln in (ROOT / script).read_text().splitlines() if ln.strip() and not ln.startswith("#")]
    assert lines[-1] == 'main "$@" </dev/null'
    start = lines.index("main() {")
    assert all(ln.startswith(("set -eu", "REPO=", "PORT=")) for ln in lines[:start])


def test_the_installer_checks_what_it_downloads():
    text = (ROOT / "install.sh").read_text()
    assert text.count("fetch_checked ") >= 2 and ".sha256" in text   # uv and ffmpeg, each against its checksum
    assert "sudo" not in text                                        # nothing for the whole computer


def run_uninstall(home: Path, *args):
    env = {"HOME": str(home), "PATH": "/usr/bin:/bin", "REELCUT_APP": str(home / "app")}
    return subprocess.run(["sh", str(ROOT / "uninstall.sh"), *args], env=env, capture_output=True, text=True)


def installed(home: Path) -> None:
    for d in ("app/bin", "app/models", "Applications/reelcut.app/Contents", "Movies/reelcut/2026-12-09"):
        (home / d).mkdir(parents=True)
    (home / "app" / "claude-key").write_text("sk-ant-x\n")


def test_uninstall_removes_reelcut_and_keeps_the_reels(tmp_path):
    installed(tmp_path)
    r = run_uninstall(tmp_path)
    assert r.returncode == 0, r.stderr
    assert not (tmp_path / "app").exists() and not (tmp_path / "Applications" / "reelcut.app").exists()
    assert (tmp_path / "Movies" / "reelcut" / "2026-12-09").is_dir()
    assert "הרילים נשארו" in r.stdout


def test_uninstall_with_reels_removes_them_too(tmp_path):
    installed(tmp_path)
    r = run_uninstall(tmp_path, "--reels")
    assert r.returncode == 0, r.stderr
    assert not (tmp_path / "Movies" / "reelcut").exists()


def test_uninstall_on_a_computer_without_reelcut_is_fine(tmp_path):
    r = run_uninstall(tmp_path)
    assert r.returncode == 0, r.stderr
