"""Contract tests for preset container Dockerfiles and `check-resources.sh`."""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path
from typing import Any, cast

import pytest

ROOT = Path(__file__).resolve().parents[2]
CONTAINERS_DIR = ROOT / "examples" / "containers"
CHECK_SCRIPT = CONTAINERS_DIR / "check-resources.sh"
WORKLOADS = ("blender", "comfyui", "ffmpeg")

#: Minimal POSIX utilities allowed on the isolated PATH so tests never leak
#: host `nvidia-smi` or `docker` binaries on GPU-equipped machines.
_SYSTEM_TOOLS = (
    "awk",
    "cat",
    "cut",
    "getconf",
    "head",
    "nproc",
    "printf",
    "sed",
    "sh",
    "sysctl",
    "timeout",
    "tr",
    "uname",
)

_EXPECTED_NV_CAPS = {
    "blender": "compute,utility,graphics",
    "comfyui": "compute,utility",
    "ffmpeg": "compute,utility,video",
}


def _find_sh() -> str | None:
    found = shutil.which("sh")
    if found:
        return found
    for candidate in (
        Path(r"C:\Program Files\Git\bin\sh.exe"),
        Path(r"C:\Program Files\Git\usr\bin\sh.exe"),
    ):
        if candidate.is_file():
            return str(candidate)
    return None


def _posix_path(path: Path, sh_bin: str) -> str:
    if os.name != "nt":
        return str(path)
    out = subprocess.run(
        [sh_bin, "-c", 'cygpath -u "$1"', "sh", str(path)],
        capture_output=True,
        text=True,
        check=True,
    )
    return out.stdout.strip()


def _make_stub(directory: Path, name: str, body: str) -> Path:
    stub = directory / name
    stub.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8", newline="\n")
    stub.chmod(stub.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return stub


def _clean_bin(base: Path, extra_bin: Path | None = None) -> Path:
    """Builds an isolated bin directory containing only basic tools and test stubs."""
    clean = base / "_clean_bin"
    clean.mkdir(exist_ok=True)
    for tool in _SYSTEM_TOOLS:
        real = shutil.which(tool)
        if real:
            dst = clean / Path(real).name
            if not dst.exists() and not dst.is_symlink():
                try:
                    dst.symlink_to(real)
                except OSError:
                    shutil.copy2(real, dst)
    if extra_bin is not None:
        for item in extra_bin.iterdir():
            dst = clean / item.name
            if dst.exists() or dst.is_symlink():
                dst.unlink()
            shutil.copy2(item, dst)
            dst.chmod(item.stat().st_mode)
    return clean


def _run_check(
    args: list[str],
    *,
    extra_bin: Path | None = None,
    env_overrides: dict[str, str | None] | None = None,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    sh_bin = _find_sh()
    if sh_bin is None:
        pytest.skip("POSIX sh not available")
    env = dict(os.environ)
    env.pop("CUDA_VISIBLE_DEVICES", None)
    if env_overrides:
        for key, value in env_overrides.items():
            if value is None:
                env.pop(key, None)
            else:
                env[key] = value
    script_arg = (
        _posix_path(CHECK_SCRIPT, sh_bin) if os.name == "nt" else str(CHECK_SCRIPT)
    )
    if os.name == "nt":
        if extra_bin is not None:
            stub_dir = _posix_path(extra_bin, sh_bin)
            env["PATH"] = f"{stub_dir}:/usr/bin:/bin"
        else:
            env["PATH"] = "/usr/bin:/bin"
        return subprocess.run(
            [sh_bin, script_arg, *args],
            capture_output=True,
            text=True,
            env=env,
            cwd=cwd,
            check=False,
        )
    with tempfile.TemporaryDirectory(prefix="hmz-check-bin-") as tmp:
        env["PATH"] = str(_clean_bin(Path(tmp), extra_bin))
        return subprocess.run(
            [sh_bin, script_arg, *args],
            capture_output=True,
            text=True,
            env=env,
            cwd=cwd,
            check=False,
        )


@pytest.mark.parametrize("workload", WORKLOADS)
def test_dockerfile_meets_humanize_contract(workload: str) -> None:
    dockerfile = CONTAINERS_DIR / workload / "Dockerfile"
    assert dockerfile.is_file(), f"missing {dockerfile}"
    raw = dockerfile.read_bytes()
    assert b"\r\n" not in raw, f"{dockerfile} must use LF line endings"
    text = raw.decode("utf-8")

    # No blocking ENTRYPOINT so Humanize can idle the container cleanly.
    assert not re.search(r"^\s*ENTRYPOINT\b", text, re.MULTILINE)
    assert "HOME=/tmp" in text
    assert "sh sleep mktemp find" in text
    assert "CMD [" in text
    expected_caps = _EXPECTED_NV_CAPS[workload]
    assert f"NVIDIA_DRIVER_CAPABILITIES={expected_caps}" in text
    assert "NVIDIA_VISIBLE_DEVICES=all" not in text

    # No hardcoded local proxy ports or credentials.
    lower = text.lower()
    assert "host.docker.internal" not in lower
    assert "127.0.0.1:" not in lower
    assert "http_proxy=" not in lower
    assert "https_proxy=" not in lower


def test_check_resources_lf_executable_and_syntax() -> None:
    raw = CHECK_SCRIPT.read_bytes()
    assert b"\r\n" not in raw, "check-resources.sh must use LF line endings"
    if os.name != "nt":
        assert os.access(CHECK_SCRIPT, os.X_OK), (
            "check-resources.sh must be executable (+x)"
        )
    if (ROOT / ".git").exists() and shutil.which("git"):
        staged = subprocess.run(
            [
                "git",
                "-C",
                str(ROOT),
                "ls-files",
                "--stage",
                "--",
                "examples/containers/check-resources.sh",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if staged.returncode == 0 and staged.stdout.strip():
            assert staged.stdout.startswith("100755 "), (
                f"expected 100755 in git index, got: {staged.stdout.strip()}"
            )
    sh_bin = _find_sh()
    if sh_bin is None:
        pytest.skip("POSIX sh not available")
    script_arg = (
        _posix_path(CHECK_SCRIPT, sh_bin) if os.name == "nt" else str(CHECK_SCRIPT)
    )
    res = subprocess.run(
        [sh_bin, "-n", script_arg], capture_output=True, text=True, check=False
    )
    assert res.returncode == 0, res.stderr


def test_check_resources_help_and_usage_errors() -> None:
    help_res = _run_check(["--help"])
    assert help_res.returncode == 0
    assert "Usage: check-resources.sh" in help_res.stdout

    for bad_args in (
        ["--unknown-flag"],
        ["--min-cpus", "abc"],
        ["--min-cpus"],
        ["--min-memory-gib", "-1"],
        ["--min-gpus", "1.5"],
    ):
        res = _run_check(bad_args)
        assert res.returncode == 2, (
            f"expected exit 2 for {bad_args}, got {res.returncode}"
        )


def test_check_resources_absent_gpu_behavior() -> None:
    res = _run_check(["--json"])
    assert res.returncode == 0, res.stderr
    payload = cast("dict[str, Any]", json.loads(res.stdout))
    assert payload["ok"] is True
    assert payload["gpu"]["status"] == "absent"
    assert payload["gpu"]["count"] == 0
    assert payload["host"]["cpus"] >= 1
    assert payload["host"]["memory_total_bytes"] > 0

    req = _run_check(["--require-gpu", "--json"])
    assert req.returncode == 1
    req_payload = cast("dict[str, Any]", json.loads(req.stdout))
    assert req_payload["ok"] is False
    gpu_checks = [c for c in req_payload["checks"] if c["name"] == "gpu"]
    assert gpu_checks[0]["status"] == "fail"


def test_check_resources_cpu_and_memory_thresholds() -> None:
    high_cpu = _run_check(["--min-cpus", "999999", "--json"])
    assert high_cpu.returncode == 1
    assert json.loads(high_cpu.stdout)["ok"] is False

    high_mem = _run_check(["--min-memory-gib", "999999", "--json"])
    assert high_mem.returncode == 1
    assert json.loads(high_mem.stdout)["ok"] is False

    ok_res = _run_check(["--min-cpus", "1", "--min-memory-bytes", "1024", "--json"])
    assert ok_res.returncode == 0
    assert json.loads(ok_res.stdout)["ok"] is True


def test_check_resources_fake_gpus_and_cuda_masking(tmp_path: Path) -> None:
    stubs = tmp_path / "bin"
    stubs.mkdir()
    _make_stub(
        stubs,
        "nvidia-smi",
        "cat <<'CSV'\n"
        "0, NVIDIA GeForce RTX 3060, GPU-aaaa1111, 560.35.03, 12288, 11800\n"
        "1, NVIDIA GeForce RTX 4090, GPU-bbbb2222, 560.35.03, 24564, 24000\n"
        "CSV",
    )

    all_gpus = _run_check(
        ["--require-gpu", "--min-gpus", "2", "--min-gpu-memory-gib", "12", "--json"],
        extra_bin=stubs,
    )
    assert all_gpus.returncode == 0, all_gpus.stderr
    data = cast("dict[str, Any]", json.loads(all_gpus.stdout))
    assert data["gpu"]["status"] == "available"
    assert data["gpu"]["count"] == 2
    assert data["gpu"]["driver_version"] == "560.35.03"
    assert data["gpu"]["devices"][0]["memory_total_bytes"] == 12288 * 1048576

    vram_fail = _run_check(
        ["--require-gpu", "--min-gpus", "2", "--min-gpu-memory-gib", "16", "--json"],
        extra_bin=stubs,
    )
    assert vram_fail.returncode == 1

    idx_filter = _run_check(
        ["--require-gpu", "--json"],
        extra_bin=stubs,
        env_overrides={"CUDA_VISIBLE_DEVICES": "1"},
    )
    assert idx_filter.returncode == 0
    idx_data = cast("dict[str, Any]", json.loads(idx_filter.stdout))
    assert idx_data["gpu"]["count"] == 1
    assert idx_data["gpu"]["devices"][0]["uuid"] == "GPU-bbbb2222"

    uuid_filter = _run_check(
        ["--require-gpu", "--json"],
        extra_bin=stubs,
        env_overrides={"CUDA_VISIBLE_DEVICES": "GPU-aaaa"},
    )
    assert uuid_filter.returncode == 0
    uuid_data = cast("dict[str, Any]", json.loads(uuid_filter.stdout))
    assert uuid_data["gpu"]["count"] == 1
    assert uuid_data["gpu"]["devices"][0]["index"] == 0

    masked = _run_check(
        ["--require-gpu", "--json"],
        extra_bin=stubs,
        env_overrides={"CUDA_VISIBLE_DEVICES": ""},
    )
    assert masked.returncode == 1
    assert json.loads(masked.stdout)["gpu"]["status"] == "masked"


def test_check_resources_min_gpu_memory_implies_gpu_and_no_32bit_overflow(
    tmp_path: Path,
) -> None:
    stubs = tmp_path / "bin"
    stubs.mkdir()
    _make_stub(
        stubs,
        "nvidia-smi",
        "printf '0, NVIDIA GeForce RTX 3060, GPU-aaaa1111, 580.65.06, 12288, 11800\\r\\n'",
    )

    # Non-zero --min-gpu-memory-gib alone must imply --require-gpu and fail on 12 GiB.
    alone_fail = _run_check(["--min-gpu-memory-gib", "16", "--json"], extra_bin=stubs)
    assert alone_fail.returncode == 1
    assert json.loads(alone_fail.stdout)["ok"] is False

    # 12 GiB in bytes (> 2^31 - 1) must compare cleanly without 32-bit shell overflow.
    large_bytes_ok = _run_check(
        ["--min-gpu-memory-bytes", str(12 * 1024**3), "--json"], extra_bin=stubs
    )
    assert large_bytes_ok.returncode == 0, large_bytes_ok.stderr
    assert json.loads(large_bytes_ok.stdout)["ok"] is True

    # Absent GPU + non-zero --min-gpu-memory-gib must fail.
    absent_fail = _run_check(["--min-gpu-memory-gib", "8", "--json"])
    assert absent_fail.returncode == 1
    assert json.loads(absent_fail.stdout)["ok"] is False


def test_check_resources_disables_glob_expansion(tmp_path: Path) -> None:
    stubs = tmp_path / "bin"
    stubs.mkdir()
    decoy_dir = tmp_path / "cwd"
    decoy_dir.mkdir()
    (decoy_dir / "should_not_expand.txt").write_text("x", encoding="utf-8")
    _make_stub(
        stubs,
        "nvidia-smi",
        "printf '0, RTX 3060 *, GPU-aaaa1111, 580.65.06, 12288, 11800\\r\\n'",
    )
    res = _run_check(
        ["--require-gpu", "--json"],
        extra_bin=stubs,
        cwd=decoy_dir,
        env_overrides={"CUDA_VISIBLE_DEVICES": "0,*"},
    )
    assert res.returncode == 0, res.stderr
    data = cast("dict[str, Any]", json.loads(res.stdout))
    assert data["gpu"]["count"] == 1
    assert data["gpu"]["devices"][0]["name"] == "RTX 3060 *"


def test_check_resources_nvidia_smi_error_and_no_devices(tmp_path: Path) -> None:
    no_dev_bin = tmp_path / "nodev"
    no_dev_bin.mkdir()
    _make_stub(no_dev_bin, "nvidia-smi", "echo 'No devices were found' >&2; exit 6")
    no_dev = _run_check(["--require-gpu", "--json"], extra_bin=no_dev_bin)
    assert no_dev.returncode == 1
    assert json.loads(no_dev.stdout)["gpu"]["status"] == "absent"

    err_bin = tmp_path / "err"
    err_bin.mkdir()
    _make_stub(err_bin, "nvidia-smi", "echo 'NVML driver mismatch' >&2; exit 12")
    err = _run_check(["--require-gpu", "--json"], extra_bin=err_bin)
    assert err.returncode == 1
    err_data = cast("dict[str, Any]", json.loads(err.stdout))
    assert err_data["gpu"]["status"] == "error"
    assert any("NVML driver mismatch" in c["detail"] for c in err_data["checks"])


def test_check_resources_docker_cdi_and_unreachable(tmp_path: Path) -> None:
    cdi_bin = tmp_path / "cdi"
    cdi_bin.mkdir()
    _make_stub(
        cdi_bin,
        "docker",
        "printf '29.10.2|16|24817557504|Ubuntu 24.04|"
        "io.containerd.runc.v2,nvidia,runc,|cdi=nvidia.com/gpu=0,cdi=nvidia.com/gpu=all,\\r\\n'",
    )
    ok = _run_check(["--check-docker", "--json"], extra_bin=cdi_bin)
    assert ok.returncode == 0, ok.stderr
    payload = cast("dict[str, Any]", json.loads(ok.stdout))
    assert payload["gpu"]["status"] == "absent"
    d = payload["docker"]
    assert d["available"] is True
    assert d["version"] == "29.10.2"
    assert d["nvidia_runtime"] is True
    assert d["cdi_gpus"] == ["0"]

    down_bin = tmp_path / "down"
    down_bin.mkdir()
    _make_stub(
        down_bin, "docker", "echo 'Cannot connect to the Docker daemon' >&2; exit 1"
    )
    warn = _run_check(["--check-docker", "--json"], extra_bin=down_bin)
    assert warn.returncode == 0
    assert json.loads(warn.stdout)["docker"]["available"] is False

    fail = _run_check(["--require-docker", "--json"], extra_bin=down_bin)
    assert fail.returncode == 1
    assert json.loads(fail.stdout)["ok"] is False
