"""Smoke tests for the top-level entry point."""

from __future__ import annotations


def test_main_module_exposes_main_app_without_running():
    import main

    from app.app import MainApp

    assert main.MainApp is MainApp
