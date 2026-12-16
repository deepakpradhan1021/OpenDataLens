"""
OpenDataLens — Off-Site Encrypted Backup Workflow Verification Tests
Validates YAML structure, GitHub Actions trigger/job gating expressions,
bash syntax, and live execution of workflow scripts via shimmed binaries.
"""

import os
import re
import shutil
import subprocess
from pathlib import Path
import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
WORKFLOW_PATH = REPO_ROOT / ".github" / "workflows" / "offsite-backup.yml"


def _to_bash_path(path: Path | str) -> str:
    s = Path(path).as_posix()
    if os.name == "nt":
        return re.sub(r"^([A-Za-z]):", lambda m: f"/{m.group(1).lower()}", s)
    return s


def _find_gnu_bash() -> str:
    if os.name == "nt":
        git_bash = r"C:\Program Files\Git\bin\bash.exe"
        if os.path.exists(git_bash):
            return git_bash
    bash_bin = shutil.which("bash")
    assert bash_bin, "GNU bash must be available to verify workflow shell scripts."
    return bash_bin


def _load_workflow() -> dict:
    raw = WORKFLOW_PATH.read_text(encoding="utf-8")
    data = yaml.safe_load(raw)
    assert isinstance(data, dict)
    return data


def _get_step(name_prefix: str) -> dict:
    wf = _load_workflow()
    steps = wf["jobs"]["offsite-backup"]["steps"]
    for step in steps:
        if step.get("name", "").startswith(name_prefix):
            return step
    raise AssertionError(f"Step starting with '{name_prefix}' not found.")


def _eval_job_if_expression(event_name: str, confirm_input: str, enable_var: str) -> bool:
    """
    Mirrors the exact GitHub Actions job `if:` expression in offsite-backup.yml:
    (github.event_name == 'workflow_dispatch' && inputs.confirm_offsite_backup == 'CONFIRM') ||
    (github.event_name == 'schedule' && vars.ENABLE_OFFSITE_BACKUP == 'true')
    """
    return (event_name == "workflow_dispatch" and confirm_input == "CONFIRM") or (
        event_name == "schedule" and enable_var == "true"
    )


def test_workflow_yaml_structure_and_security_invariants():
    raw_text = WORKFLOW_PATH.read_text(encoding="utf-8")
    wf = yaml.safe_load(raw_text)

    # PyYAML parses unquoted 'on:' key as True
    triggers = wf.get("on") or wf.get(True)
    assert isinstance(triggers, dict)
    assert "workflow_dispatch" in triggers
    assert "schedule" in triggers

    dispatch_inputs = triggers["workflow_dispatch"]["inputs"]
    assert "confirm_offsite_backup" in dispatch_inputs
    assert dispatch_inputs["confirm_offsite_backup"]["required"] is True

    assert wf["permissions"] == {"contents": "read"}
    job = wf["jobs"]["offsite-backup"]
    job_if = job["if"]

    # Must strictly separate manual confirmation from scheduled opt-in
    assert "github.event_name == 'workflow_dispatch'" in job_if
    assert "inputs.confirm_offsite_backup == 'CONFIRM'" in job_if
    assert "github.event_name == 'schedule'" in job_if
    assert "vars.ENABLE_OFFSITE_BACKUP == 'true'" in job_if

    # Verify balanced GitHub Actions expressions (${{ ... }})
    assert raw_text.count("${{") == raw_text.count("}}")

    # Never upload backup artifacts or releases to GitHub
    assert "actions/upload-artifact" not in raw_text
    assert "gh release" not in raw_text

    # Honest runner cleanup disclosure (best-effort, not guaranteed secure erasure)
    assert "best-effort" in raw_text.lower()
    assert "guaranteed" in raw_text.lower()

    # Every run step must pass bash -n syntax validation
    bash = _find_gnu_bash()
    for step in job["steps"]:
        script = step.get("run")
        if script:
            proc = subprocess.run(
                [bash, "-n", "-c", script],
                capture_output=True,
                text=True,
            )
            assert proc.returncode == 0, f"bash -n failed in step '{step.get('name')}': {proc.stderr}"


def test_job_gating_scheduled_inert_vs_manual_confirmed():
    # Scheduled runs stay strictly disabled unless ENABLE_OFFSITE_BACKUP == 'true'
    assert _eval_job_if_expression("schedule", "", "") is False
    assert _eval_job_if_expression("schedule", "", "false") is False
    assert _eval_job_if_expression("schedule", "CONFIRM", "false") is False
    assert _eval_job_if_expression("schedule", "", "true") is True

    # Manual runs require explicit CONFIRM and work even while ENABLE_OFFSITE_BACKUP is false
    assert _eval_job_if_expression("workflow_dispatch", "", "false") is False
    assert _eval_job_if_expression("workflow_dispatch", "yes", "false") is False
    assert _eval_job_if_expression("workflow_dispatch", "CONFIRM", "false") is True
    assert _eval_job_if_expression("workflow_dispatch", "CONFIRM", "") is True


def _run_config_step(env_overrides: dict) -> subprocess.CompletedProcess:
    step = _get_step("Verify required configuration")
    bash = _find_gnu_bash()
    base_env = {
        "PATH": os.environ.get("PATH", ""),
        "GITHUB_EVENT_NAME": "workflow_dispatch",
        "CONFIRM_OFFSITE_BACKUP": "CONFIRM",
        "ENABLE_OFFSITE_BACKUP": "false",
        "OFFSITE_S3_REGION": "auto",
        "BACKEND_BASE_URL": "https://opendatalens.onrender.com",
        "OPENDATALENS_ADMIN_KEY": "adm_test_key_placeholder",
        "BACKUP_AGE_PUBLIC_KEY": "age1ql3z7hjy54pw3hyww5ayyfg7zqgvc7w3j2elw8zmrj2kg5sfn9aqmcac8p",
        "OFFSITE_S3_BUCKET": "opendatalens-private-backups",
        "OFFSITE_S3_ENDPOINT": "https://acct123.r2.cloudflarestorage.com",
        "AWS_ACCESS_KEY_ID": "test_access_id",
        "AWS_SECRET_ACCESS_KEY": "test_secret_key",
    }
    base_env.update(env_overrides)
    return subprocess.run(
        [bash, "-c", step["run"]],
        env=base_env,
        capture_output=True,
        text=True,
    )


def test_config_validation_gates():
    # 1. Valid manual confirmed run succeeds while scheduled backups remain disabled
    ok = _run_config_step({"ENABLE_OFFSITE_BACKUP": "false", "CONFIRM_OFFSITE_BACKUP": "CONFIRM"})
    assert ok.returncode == 0, ok.stderr
    assert "scheduled backups remain disabled" in ok.stdout

    # 2. Scheduled run without ENABLE_OFFSITE_BACKUP=true fails closed
    sched_disabled = _run_config_step({"GITHUB_EVENT_NAME": "schedule", "ENABLE_OFFSITE_BACKUP": "false"})
    assert sched_disabled.returncode != 0

    # 3. Unconfirmed workflow_dispatch fails closed
    unconfirmed = _run_config_step({"GITHUB_EVENT_NAME": "workflow_dispatch", "CONFIRM_OFFSITE_BACKUP": "no"})
    assert unconfirmed.returncode != 0

    # 4. Missing OFFSITE_S3_REGION fails
    no_region = _run_config_step({"OFFSITE_S3_REGION": ""})
    assert no_region.returncode != 0
    assert "OFFSITE_S3_REGION" in no_region.stdout

    # 5. Missing AWS credentials fail
    no_creds = _run_config_step({"AWS_SECRET_ACCESS_KEY": ""})
    assert no_creds.returncode != 0
    assert "AWS_SECRET_ACCESS_KEY" in no_creds.stdout

    # 6. Non-https endpoint rejected
    bad_ep = _run_config_step({"OFFSITE_S3_ENDPOINT": "http://insecure.example.com"})
    assert bad_ep.returncode != 0


def test_signing_check_fails_when_backend_unconfigured(tmp_path: Path):
    step = _get_step("Verify backup signing enabled on backend")
    bash = _find_gnu_bash()

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "curl").write_text('#!/bin/bash\necho \'{"signing_configured":false}\'\n', encoding="utf-8")
    os.chmod(bin_dir / "curl", 0o755)

    # Define bash function stubs for curl & jq so Windows Git Bash and Ubuntu CI behave identically
    py = shutil.which("python") or shutil.which("python3") or "python"
    py_posix = _to_bash_path(py)
    prelude = f'''
curl() {{
  echo '{{"signing_configured":false}}'
}}
jq() {{
  "{py_posix}" -c "import sys,json; print(json.load(sys.stdin).get('signing_configured', ''))"
}}
'''
    proc = subprocess.run(
        [bash, "-c", prelude + "\n" + step["run"]],
        env={
            "PATH": os.environ.get("PATH", ""),
            "BACKEND_BASE_URL": "https://mock-backend.invalid",
            "OPENDATALENS_ADMIN_KEY": "adm_test_key",
        },
        capture_output=True,
        text=True,
    )
    assert proc.returncode != 0
    assert "Refusing unconfigured backup" in proc.stdout or proc.stderr


def _run_upload_step_with_shims(tmp_path: Path, returned_filename: str, endpoint: str = "https://acct.r2.cloudflarestorage.com"):
    step = _get_step("Create, download, encrypt client-side, and upload private archive")
    bash = _find_gnu_bash()

    work_tmp = tmp_path / "tmp"
    work_tmp.mkdir(parents=True, exist_ok=True)
    log_file = tmp_path / "aws_calls.log"
    gh_env = tmp_path / "github_env.txt"

    py = shutil.which("python") or shutil.which("python3") or "python"
    py_posix = _to_bash_path(py)
    log_posix = _to_bash_path(log_file)
    tmp_posix = _to_bash_path(work_tmp)
    gh_env_posix = _to_bash_path(gh_env)

    prelude = f'''
jq() {{
  if [[ "$*" == *"@uri"* ]]; then
    "{py_posix}" -c "import urllib.parse, sys; print(urllib.parse.quote(sys.argv[1]))" "$3"
  else
    "{py_posix}" -c "import sys,json; d=json.load(sys.stdin); print(d.get('filename',''))"
  fi
}}
curl() {{
  local out=""
  local args=("$@")
  for ((i=0; i<${{#args[@]}}; i++)); do
    if [ "${{args[$i]}}" = "-o" ]; then
      out="${{args[$((i+1))]}}"
    fi
  done
  if [ -n "$out" ]; then
    printf 'PKZIPMOCKDATA' > "$out"
  else
    printf '{{"filename":"{returned_filename}"}}'
  fi
}}
age() {{
  local out=""
  local args=("$@")
  for ((i=0; i<${{#args[@]}}; i++)); do
    if [ "${{args[$i]}}" = "-o" ]; then
      out="${{args[$((i+1))]}}"
    fi
  done
  printf 'AGE_CIPHERTEXT_18B' > "$out"
}}
aws() {{
  echo "REGION=${{AWS_DEFAULT_REGION:-UNSET}} ARGS=$*" >> "{log_posix}"
  if [ "$1" = "s3" ] && [ "$2" = "cp" ]; then
    if [[ "$*" != *".odlbkp.zip.age"* ]]; then
      echo "ERROR: non-encrypted upload attempted" >&2
      return 99
    fi
  elif [ "$1" = "s3api" ] && [ "$2" = "head-object" ]; then
    echo "18"
  elif [ "$1" = "s3api" ] && [ "$2" = "list-objects-v2" ]; then
    echo "backups/opendatalens_backup_20250101_000000_00000001.odlbkp.zip.age"
  fi
}}
'''
    script_body = step["run"].replace("/tmp/odl-offsite-XXXXXX", f"{tmp_posix}/odl-offsite-XXXXXX")

    proc = subprocess.run(
        [bash, "-c", prelude + "\n" + script_body],
        env={
            "PATH": os.environ.get("PATH", ""),
            "TMPDIR": tmp_posix,
            "GITHUB_ENV": gh_env_posix,
            "BACKEND_BASE_URL": "https://mock-backend.invalid",
            "OPENDATALENS_ADMIN_KEY": "adm_test_key",
            "BACKUP_AGE_PUBLIC_KEY": "age1ql3z7hjy54pw3hyww5ayyfg7zqgvc7w3j2elw8zmrj2kg5sfn9aqmcac8p",
            "OFFSITE_S3_BUCKET": "opendatalens-private-backups",
            "OFFSITE_S3_ENDPOINT": endpoint,
            "AWS_DEFAULT_REGION": "auto" if endpoint else "us-east-1",
            "AWS_EC2_METADATA_DISABLED": "true",
            "AWS_ACCESS_KEY_ID": "test_id",
            "AWS_SECRET_ACCESS_KEY": "test_secret",
            "OFFSITE_RETENTION_COUNT": "14",
            "BACKUP_NOTE": "manual verify",
        },
        capture_output=True,
        text=True,
    )
    return proc, log_file, work_tmp


def test_upload_step_rejects_invalid_and_traversal_filenames(tmp_path: Path):
    for bad_name in [
        "../escape.odlbkp.zip",
        "subdir/opendatalens_backup_20261216_010203_abcdef12.odlbkp.zip",
        "opendatalens_backup with spaces.odlbkp.zip",
        "arbitrary.zip",
        "",
    ]:
        proc, log_file, work_tmp = _run_upload_step_with_shims(tmp_path / f"case_{abs(hash(bad_name))}", bad_name)
        assert proc.returncode != 0
        assert not log_file.exists(), f"AWS CLI should never be called for invalid filename '{bad_name}'"


def test_upload_step_executes_safely_with_region_and_endpoint(tmp_path: Path):
    valid_name = "opendatalens_backup_20261216_120000_1a2b3c4d.odlbkp.zip"
    proc, log_file, work_tmp = _run_upload_step_with_shims(tmp_path, valid_name, endpoint="https://acct.r2.cloudflarestorage.com")
    assert proc.returncode == 0, f"stderr={proc.stderr}\nstdout={proc.stdout}"
    assert "Verified private encrypted off-site upload" in proc.stdout

    calls = log_file.read_text(encoding="utf-8").splitlines()
    assert len(calls) >= 3
    for line in calls:
        assert "REGION=auto " in line
    assert any("s3 cp --endpoint-url https://acct.r2.cloudflarestorage.com" in c and f"backups/{valid_name}.age" in c for c in calls)
    assert any("head-object --endpoint-url https://acct.r2.cloudflarestorage.com" in c for c in calls)
    assert any("s3 rm --endpoint-url https://acct.r2.cloudflarestorage.com" in c for c in calls)

    # Raw unencrypted zip must be cleaned up before step finishes
    leftover_raw = list(work_tmp.rglob("*.odlbkp.zip"))
    assert leftover_raw == []


def test_upload_step_works_without_custom_endpoint_for_aws_s3(tmp_path: Path):
    valid_name = "opendatalens_backup_20261216_120000_deadbeef.odlbkp.zip"
    proc, log_file, _ = _run_upload_step_with_shims(tmp_path, valid_name, endpoint="")
    assert proc.returncode == 0, f"stderr={proc.stderr}\nstdout={proc.stdout}"

    calls = log_file.read_text(encoding="utf-8").splitlines()
    for line in calls:
        assert "REGION=us-east-1 " in line
        assert "--endpoint-url" not in line
