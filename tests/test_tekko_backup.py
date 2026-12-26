"""Exercise the backup's guards and commit protocol without accessing a disk."""

import os
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(os.uname().sysname != "Darwin", reason="requires macOS plutil")

SCRIPT = Path(__file__).resolve().parents[1] / "backup-tekko-card.sh"


@pytest.fixture
def mock_tools(tmp_path: Path) -> tuple[dict[str, str], Path]:
    tools = tmp_path / "bin"
    tools.mkdir()
    log = tmp_path / "calls"
    mocks = {
        "system_profiler": """#!/bin/bash
printf '{"SPCardReaderDataType":[{"_items":[{"bsd_name":"disk9","spcardreader_card_serialnumber":"%s"}]}]}' "${MOCK_SERIAL:-0xd32fb9ac}"
""",
        "diskutil": """#!/bin/bash
echo "diskutil $*" >> "$MOCK_LOG"
if [[ "$1" == info && "$2" == -plist ]]; then
    printf '{"WholeDisk":true,"RemovableMedia":true,"BusProtocol":"Secure Digital","MediaName":"Built In SDXC Reader","TotalSize":%s}' "${MOCK_SIZE:-63864569856}"
fi
""",
        "ssh": """#!/bin/bash
echo "ssh $*" >> "$MOCK_LOG"
case "$*" in
  *'df -Pk'*) echo "${MOCK_FREE_KB:-100000000}" ;;
  *'wc -c'*) echo "${MOCK_REMOTE_SIZE:-63864569856}" ;;
  *'sha256sum'*) printf '%064d  image\n' 1 ;;
  *'cat >'*) cat >/dev/null; exit "${MOCK_TRANSFER_EXIT:-0}" ;;
esac
""",
        "sudo": """#!/bin/bash
echo "sudo $*" >> "$MOCK_LOG"
case "$1" in
  dd) printf 'mock card bytes' ;;
  shasum) printf '%064d  card\n' "${MOCK_HASH:-1}" ;;
esac
""",
    }
    for name, script in mocks.items():
        path = tools / name
        path.write_text(script)
        path.chmod(0o755)
    env = dict(os.environ, PATH=f"{tools}:/usr/bin:/bin:/usr/sbin:/sbin", MOCK_LOG=str(log))
    return env, log


def run_backup(env: dict[str, str], answer: str = "0xd32fb9ac") -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(SCRIPT), "--working"], input=answer + "\n", env=env, text=True, capture_output=True, check=False
    )


def test_working_card(mock_tools: tuple[dict[str, str], Path]) -> None:
    env, log = mock_tools
    result = run_backup(env)
    assert result.returncode == 0, result.stderr
    calls = log.read_text()
    assert "sudo dd if=/dev/rdisk9" in calls
    assert "sudo shasum -a 256 /dev/rdisk9" in calls
    assert "tekko-one-working-" in calls
    assert "mv -n" in calls
    assert "Verified backup:" in result.stdout


@pytest.mark.parametrize("variable,value", [("MOCK_SERIAL", "0x12345678"), ("MOCK_SIZE", "52441382912")])
def test_wrong_card_refused(mock_tools: tuple[dict[str, str], Path], variable: str, value: str) -> None:
    env, log = mock_tools
    result = run_backup(dict(env, **{variable: value}))
    assert result.returncode != 0
    assert not log.exists() or "sudo dd" not in log.read_text()


def test_wrong_confirmation(mock_tools: tuple[dict[str, str], Path]) -> None:
    env, log = mock_tools
    assert run_backup(env, "disk9").returncode != 0
    assert "sudo dd" not in log.read_text()


@pytest.mark.parametrize("variable,value", [("MOCK_HASH", "2"), ("MOCK_REMOTE_SIZE", "123")])
def test_partial_not_promoted(mock_tools: tuple[dict[str, str], Path], variable: str, value: str) -> None:
    env, log = mock_tools
    result = run_backup(dict(env, **{variable: value}))
    assert result.returncode != 0
    assert "mv -n" not in log.read_text()
    assert "Verified backup:" not in result.stdout


def test_insufficient_space(mock_tools: tuple[dict[str, str], Path]) -> None:
    env, log = mock_tools
    result = run_backup(dict(env, MOCK_FREE_KB="1000"))
    assert result.returncode != 0
    assert "sudo dd" not in log.read_text()
    assert "Insufficient space" in result.stderr


def test_transfer_failure(mock_tools: tuple[dict[str, str], Path]) -> None:
    env, log = mock_tools
    result = run_backup(dict(env, MOCK_TRANSFER_EXIT="1"))
    assert result.returncode != 0
    assert "mv -n" not in log.read_text()
    assert "Verified backup:" not in result.stdout
