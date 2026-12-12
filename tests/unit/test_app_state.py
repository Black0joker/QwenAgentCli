"""Unit tests for AppState and git branch detection."""

from __future__ import annotations

import subprocess
from pathlib import Path

from app.state import app_state


def test_detect_git_branch_rejects_missing_directory(tmp_path):
    assert app_state.detect_git_branch(str(tmp_path / "nope")) is None
    assert app_state.detect_git_branch("") is None


def test_detect_git_branch_uses_git_command(tmp_path, monkeypatch):
    calls = []

    def fake_run(args, cwd=None, capture_output=None, text=None, timeout=None):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, stdout="feature/x\n", stderr="")

    monkeypatch.setattr(app_state.subprocess, "run", fake_run)
    assert app_state.detect_git_branch(str(tmp_path)) == "feature/x"
    assert calls[0] == ["git", "rev-parse", "--abbrev-ref", "HEAD"]


def test_detect_git_branch_detached_uses_tag(tmp_path, monkeypatch):
    def fake_run(args, cwd=None, capture_output=None, text=None, timeout=None):
        if args[1] == "rev-parse" and "--abbrev-ref" in args:
            return subprocess.CompletedProcess(args, 0, stdout="HEAD\n", stderr="")
        if args[1] == "describe":
            return subprocess.CompletedProcess(args, 0, stdout="v1.2.3\n", stderr="")
        return subprocess.CompletedProcess(args, 0, stdout="abc1234\n", stderr="")

    monkeypatch.setattr(app_state.subprocess, "run", fake_run)
    assert app_state.detect_git_branch(str(tmp_path)) == "tag:v1.2.3"


def test_detect_git_branch_detached_falls_back_to_sha(tmp_path, monkeypatch):
    def fake_run(args, cwd=None, capture_output=None, text=None, timeout=None):
        if args[1] == "rev-parse" and "--abbrev-ref" in args:
            return subprocess.CompletedProcess(args, 0, stdout="HEAD\n", stderr="")
        if args[1] == "describe":
            return subprocess.CompletedProcess(args, 1, stdout="", stderr="no tag")
        return subprocess.CompletedProcess(args, 0, stdout="abc1234\n", stderr="")

    monkeypatch.setattr(app_state.subprocess, "run", fake_run)
    assert app_state.detect_git_branch(str(tmp_path)) == "detached:abc1234"


def test_detect_git_branch_falls_back_to_git_head(tmp_path, monkeypatch):
    def fake_run(*args, **kwargs):
        raise FileNotFoundError("git missing")

    monkeypatch.setattr(app_state.subprocess, "run", fake_run)
    git_dir = tmp_path / ".git"
    git_dir.mkdir()
    (git_dir / "HEAD").write_text("ref: refs/heads/fallback-branch\n", encoding="utf-8")
    assert app_state.detect_git_branch(str(tmp_path)) == "fallback-branch"


def test_detect_git_branch_walks_up_to_parent(tmp_path, monkeypatch):
    def fake_run(*args, **kwargs):
        raise OSError("git missing")

    monkeypatch.setattr(app_state.subprocess, "run", fake_run)
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").write_text("ref: refs/heads/parent\n", encoding="utf-8")
    nested = tmp_path / "a" / "b"
    nested.mkdir(parents=True)
    assert app_state.detect_git_branch(str(nested)) == "parent"


def test_detect_git_branch_returns_none_for_detached_head_file(tmp_path, monkeypatch):
    monkeypatch.setattr(
        app_state.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(OSError())
    )
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").write_text("0123456789abcdef\n", encoding="utf-8")
    assert app_state.detect_git_branch(str(tmp_path)) is None


def test_app_state_defaults_and_setters(monkeypatch):
    state = app_state.AppState()
    assert state.model == "qwen4-max"
    assert state.workspace == "."
    assert state.branch is None
    assert state.settings == {}

    state.set_model("qwen3.7-plus")
    assert state.model == "qwen3.7-plus"

    assert state.show_reasoning is True
    assert state.set_show_reasoning(False) is False
    assert state.show_reasoning is False
    state.set_show_reasoning(True)
    assert state.show_reasoning is True

    monkeypatch.setattr(app_state, "detect_git_branch", lambda path: "main")
    state.set_workspace("/tmp/ws")
    assert state.workspace == "/tmp/ws"
    assert state.branch == "main"

    state.set_branch("dev")
    assert state.branch == "dev"

    monkeypatch.setattr(app_state, "detect_git_branch", lambda path: None)
    state.refresh_branch()
    assert state.branch is None
