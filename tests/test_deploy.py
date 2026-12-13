"""The Pi install files: the app runs as its own limited user, fenced in by systemd."""

import shutil
import subprocess
from pathlib import Path

import pytest

PI = Path(__file__).parent.parent / "deploy" / "pi"


@pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")
@pytest.mark.parametrize("script", ["install.sh", "update.sh", "kiosk.sh"])
def test_scripts_are_valid_bash(script):
    subprocess.run(["bash", "-n", str(PI / script)], check=True)


def test_service_runs_as_the_apps_own_user_with_fences():
    unit = (PI / "family-calendar.service").read_text()
    assert "User=@USER@" in unit and "WorkingDirectory=@APP_DIR@" in unit
    for fence in ["NoNewPrivileges=true", "ProtectSystem=strict", "ProtectHome=true", "PrivateTmp=true",
                  "RestrictSUIDSGID=true", "UMask=0077"]:
        assert fence in unit
    # it can still write what updates and the app need: its folder and its own home (Python)
    assert "ReadWritePaths=@APP_DIR@ /var/lib/family-calendar" in unit
    assert "Restart=always" in unit  # an in-app update ends the app; systemd starts the new one


def test_installer_uses_a_limited_user_in_opt():
    script = (PI / "install.sh").read_text()
    assert "TARGET=/opt/family-calendar" in script and "APP_USER=familycal" in script
    assert "--shell /usr/sbin/nologin" in script and "--system" in script
    assert 's|@USER@|$APP_USER|g' in script  # the service never runs as the person installing
    assert 'sudo -u "$APP_USER" -H /usr/local/bin/uv sync' in script
    # an older install's data is renamed, never deleted
    assert 'mv "$SRC_DIR/$f" "$SRC_DIR/$f.moved-$STAMP"' in script and "rm -rf \"$SRC_DIR" not in script
    assert "sudo chmod 700 data" in script and "sudo chmod 600 .env" in script


def test_update_runs_git_as_the_folders_owner():
    script = (PI / "update.sh").read_text()
    assert 'AS_APP=(sudo -u "$OWNER" -H)' in script and '"${AS_APP[@]}" git pull --ff-only' in script
