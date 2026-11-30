"""CI and the pre-push hook run one and the same check, so a push that is green here is green in CI."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_ci_runs_scripts_check_and_nothing_else_checks():
    ci = (ROOT / ".github/workflows/ci.yml").read_text()
    assert "run: scripts/check" in ci
    for step in ("run: uv run ruff", "run: uv run mypy", "run: uv run pytest"):
        assert step not in ci, f"CI runs '{step}' beside scripts/check; put it into scripts/check instead"
    assert 'TEST_CPU_LIMIT_S: "0.04"' in ci


def test_pre_push_hook_runs_scripts_check():
    hook = ROOT / ".githooks/pre-push"
    assert hook.stat().st_mode & 0o111
    assert 'scripts/check"' in hook.read_text()


def test_check_runs_every_step_with_a_tighter_local_limit():
    check = ROOT / "scripts/check"
    assert check.stat().st_mode & 0o111
    text = check.read_text()
    for step in ("ruff check", "ruff format --check", "mypy", "pytest"):
        assert f"uv run {step}" in text
    assert 'limit="${TEST_CPU_LIMIT_S:-0.009}"' in text
    assert "git config core.hooksPath .githooks" in text
