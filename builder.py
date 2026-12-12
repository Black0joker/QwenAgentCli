"""QwenAgent Builder.

Installs the project libraries, then builds the executable with PyInstaller
using the correct .spec file for the current OS.

All console styling uses ANSI escape codes (no external dependencies) so the
builder works even before the project requirements are installed.
"""

import os
import sys
import platform
import shutil
import subprocess
import importlib.util
from pathlib import Path


# ---------------------------------------------------------------------------
# Styling helpers (ANSI escape codes)
# ---------------------------------------------------------------------------

class C:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    RED = "\033[91m"
    GREEN = "\033[92m"
    YELLOW = "\033[93m"
    BLUE = "\033[94m"
    MAGENTA = "\033[95m"
    CYAN = "\033[96m"


def setup_console():
    """Prepare the console for colored / unicode output."""
    if os.name == "nt":
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            kernel32.SetConsoleMode(kernel32.GetStdHandle(-11), 7)
        except Exception:
            os.system("")
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def banner():
    line = "=" * 50
    print(f"\n{C.CYAN}{C.BOLD}{line}{C.RESET}")
    print(f"{C.CYAN}{C.BOLD}   ⚡  QwenAgent Builder{C.RESET}")
    print(f"{C.CYAN}{C.BOLD}{line}{C.RESET}\n")


def step(num, total, msg):
    print(f"\n{C.MAGENTA}{C.BOLD}  [{num}/{total}]{C.RESET} {C.BOLD}{msg}{C.RESET}")
    print(f"  {C.DIM}{'-' * 44}{C.RESET}")


def info(msg):
    print(f"  {C.BLUE}ℹ{C.RESET} {msg}")


def success(msg):
    print(f"  {C.GREEN}✔{C.RESET} {C.GREEN}{msg}{C.RESET}")


def warn(msg):
    print(f"  {C.YELLOW}⚠{C.RESET} {C.YELLOW}{msg}{C.RESET}")


def error(msg):
    print(f"  {C.RED}✖{C.RESET} {C.RED}{msg}{C.RESET}")


def run_command(args):
    """Run a command, streaming its output, and return its exit code."""
    print(f"  {C.DIM}$ {' '.join(args)}{C.RESET}")
    return subprocess.run(args).returncode


# ---------------------------------------------------------------------------
# Build steps
# ---------------------------------------------------------------------------

def select_spec():
    """Return the correct .spec file for the current OS, or exit if unsupported."""
    system = platform.system()
    if system == "Windows":
        return "QwenAgent.spec"
    if system == "Linux":
        return "QwenAgent_linux.spec"

    error(f"Unsupported OS: {system}. Only Windows and Linux are supported.")
    sys.exit(1)


def install_requirements():
    """Install the project libraries listed in requirements.txt."""
    if not os.path.isfile("requirements.txt"):
        error("requirements.txt not found. Cannot install libraries.")
        sys.exit(1)

    rc = run_command([sys.executable, "-m", "pip", "install", "-r", "requirements.txt"])
    if rc != 0:
        error("Failed to install requirements.")
        sys.exit(rc)
    success("Libraries installed successfully.")


def ensure_pyinstaller():
    """Ensure PyInstaller is available, installing it if missing."""
    if importlib.util.find_spec("PyInstaller") is not None:
        success("PyInstaller is already installed.")
        return

    warn("PyInstaller not found. Installing...")
    rc = run_command([sys.executable, "-m", "pip", "install", "pyinstaller"])
    if rc != 0:
        error("Failed to install PyInstaller.")
        sys.exit(rc)
    success("PyInstaller installed.")


def get_exe_name(is_windows=None):
    """Return the executable file name for the current (or given) OS."""
    if is_windows is None:
        is_windows = platform.system() == "Windows"
    return "QwenAgent.exe" if is_windows else "QwenAgent"


def resolve_dist_output(exe_name=None):
    """Resolve the PyInstaller build output in dist/.

    Returns (src_dir, src_exe, is_onedir):
    - onedir: (Path("dist/QwenAgent"), Path("dist/QwenAgent/<exe>"), True)
    - legacy onefile: (None, Path("dist/<exe>"), False)

    When nothing exists, defaults to the onedir expectation so callers
    can report the expected path in error messages.
    """
    if exe_name is None:
        exe_name = get_exe_name()
    bundle_dir = Path("dist") / "QwenAgent"
    bundle_exe = bundle_dir / exe_name
    if bundle_exe.is_file():
        return (bundle_dir, bundle_exe, True)
    legacy_file = Path("dist") / exe_name
    if legacy_file.is_file():
        return (None, legacy_file, False)
    return (bundle_dir, bundle_exe, True)


def dist_has_build():
    """Return True if dist/ contains a usable build (onedir dir or onefile)."""
    exe_name = get_exe_name()
    _, src_exe, _ = resolve_dist_output(exe_name)
    return src_exe.is_file()


def _target_in_use(path):
    """True when an existing file is locked — i.e. the installed exe is running.

    A running executable (and the DLLs it has loaded) cannot be overwritten, so
    the deploy copy would fail with WinError 32. Opening the file for append is
    a cheap, side-effect-free liveness check.
    """
    if not path.exists():
        return False
    try:
        with open(path, "ab"):
            return False
    except OSError:
        return True


def confirm_rebuild():
    """Ask whether to rebuild over an existing build. Returns True for yes."""
    prompt = f"{C.YELLOW}{C.BOLD}there is an existing build in dist/ . do you want to build again ? {C.RESET}"
    answer = input(prompt).strip().lower()
    return answer in ("y", "yes")


def build(spec_file):
    """Run PyInstaller with the selected spec file."""
    if not os.path.isfile(spec_file):
        error(f"Spec file not found: {spec_file}")
        sys.exit(1)

    rc = run_command([sys.executable, "-m", "PyInstaller", spec_file, "--noconfirm", "--clean"])
    if rc != 0:
        error(f"Build failed (exit code {rc}).")
        sys.exit(rc)
    success("PyInstaller finished.")


def get_install_dir():
    """Return the ~/.qwenagent install directory for the current OS user."""
    return Path.home() / ".qwenagent"


def deploy():
    """Copy the onedir bundle (or legacy onefile), prompts, and config into ~/.qwenagent.

    Onedir layout installs to ~/.qwenagent/QwenAgent/ so the exe, its
    _internal/ directory, system prompts, and config/ all sit beside the
    executable (which is what sys.executable.parent resolves to at runtime).
    """
    target_dir = get_install_dir()
    is_windows = platform.system() == "Windows"
    exe_name = get_exe_name(is_windows)

    info(f"Home directory: {C.BOLD}{Path.home()}{C.RESET}")
    info(f"Install target: {C.BOLD}{target_dir}{C.RESET}")

    target_dir.mkdir(parents=True, exist_ok=True)

    src_dir, src_exe, is_onedir = resolve_dist_output(exe_name)
    if not src_exe.is_file():
        if is_onedir:
            error(f"No build output found at {src_exe} (expected onedir bundle).")
        else:
            error(f"No build output found at {src_exe}.")
        sys.exit(1)

    if is_onedir:
        # 1. Copy the whole onedir bundle directory from dist/
        app_dir = target_dir / "QwenAgent"
        target_exe = app_dir / exe_name
        # A previous install may still be running: its exe and loaded DLLs are
        # locked, so the copy below would fail mid-way (WinError 32). Detect the
        # lock up front and fail with a clear message instead of a traceback.
        if _target_in_use(target_exe):
            error(f"{target_exe} is in use - close the running QwenAgent and rebuild.")
            sys.exit(1)
        app_dir.mkdir(parents=True, exist_ok=True)
        info(f"Bundle source: {C.BOLD}{src_dir}{C.RESET}")
        info(f"Bundle target: {C.BOLD}{app_dir}{C.RESET}")
        # Clear the previous _internal/ tree so orphaned PyInstaller files
        # from older builds don't accumulate. User data (config/, *.md)
        # is merged, never wiped.
        internal_dir = app_dir / "_internal"
        if internal_dir.exists():
            shutil.rmtree(internal_dir, ignore_errors=True)
        try:
            shutil.copytree(src_dir, app_dir, dirs_exist_ok=True)
        except shutil.Error as e:
            error("Some files could not be replaced (locked by another process):")
            for _src, dst, why in (e.args[0] if e.args else [])[:6]:
                warn(f"{dst}: {why}")
            info("Close the running QwenAgent (and anything using ~/.qwenagent), then rebuild.")
            sys.exit(1)
        success(f"Bundle directory copied ({src_dir} -> {app_dir}).")

        # Remove the stale legacy single-file install if present so the
        # old binary can't be launched by mistake.
        for stale_name in ("QwenAgent.exe", "QwenAgent"):
            stale = target_dir / stale_name
            if stale.is_file():
                try:
                    stale.unlink()
                    info(f"Removed stale onefile install: {stale}")
                except OSError as e:
                    warn(f"Could not remove stale file {stale}: {e}")

        bin_dir = app_dir
    else:
        # 1. Legacy onefile fallback (e.g. Linux spec still builds onefile)
        warn("Onedir bundle not found; falling back to legacy onefile install.")
        target_exe = target_dir / exe_name
        shutil.copy2(src_exe, target_exe)
        success("Executable copied.")
        bin_dir = target_dir

    # On Linux, ensure the executable has execute permissions
    if not is_windows:
        os.chmod(target_exe, 0o755)
        success("Set executable permissions (chmod +x).")

    # 2. Copy system prompt files (must sit next to the executable)
    for prompt_file in ("system_software_engineer.md", "system_cyber_security.md"):
        src = Path(prompt_file)
        if src.is_file():
            shutil.copy2(src, bin_dir / prompt_file)
            success(f"Copied {prompt_file} beside the exe.")
        else:
            warn(f"System prompt not found: {prompt_file} (skipped).")

    # 3. Copy the config folder (beside the executable)
    config_src = Path("config")
    config_dst = bin_dir / "config"
    if config_src.is_dir():
        shutil.copytree(config_src, config_dst, dirs_exist_ok=True)
        success("Copied config/ folder.")
    else:
        config_dst.mkdir(parents=True, exist_ok=True)
        warn("No config/ folder found in project; created an empty config/ in target.")

    success(f"Installed to {bin_dir}")

    # 4. Make the executable accessible from any directory (PATH integration)
    add_to_path(bin_dir, exe_name, is_windows)


def add_to_path(install_dir, exe_name, is_windows):
    """Make the QwenAgent executable available system-wide.

    install_dir is the directory containing the exe (the onedir bundle
    dir, or ~/.qwenagent for a legacy onefile install).
    """
    if is_windows:
        _add_to_windows_path(install_dir)
    else:
        _symlink_linux(install_dir, exe_name)


def _add_to_windows_path(install_dir):
    """Add the install directory to the user PATH on Windows via the registry."""
    try:
        import winreg
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Environment",
            0,
            winreg.KEY_READ | winreg.KEY_WRITE,
        )
        try:
            current_path, _ = winreg.QueryValueEx(key, "Path")
        except FileNotFoundError:
            current_path = ""

        install_str = str(install_dir)
        # Check if already present
        paths = [p.strip() for p in current_path.split(os.pathsep) if p.strip()]
        if install_str in paths:
            info("Install directory already in user PATH.")
            winreg.CloseKey(key)
            return

        new_path = current_path.rstrip(os.pathsep) + os.pathsep + install_str
        winreg.SetValueEx(key, "Path", 0, winreg.REG_EXPAND_SZ, new_path)
        winreg.CloseKey(key)

        # Broadcast WM_SETTINGCHANGE so new processes pick up the change
        try:
            import ctypes
            HWND_BROADCAST = 0xFFFF
            WM_SETTINGCHANGE = 0x001A
            ctypes.windll.user32.SendMessageW(HWND_BROADCAST, WM_SETTINGCHANGE, 0, "Environment")
        except Exception:
            pass

        success(f"Added {install_dir} to user PATH.")
        info("Open a new terminal for the PATH change to take effect.")
    except Exception as e:
        warn(f"Could not update Windows PATH automatically: {e}")
        info(f"Manually add {C.BOLD}{install_dir}{C.RESET} to your PATH environment variable.")


def _symlink_linux(install_dir, exe_name):
    """Create a symlink in ~/.local/bin so the binary is on PATH."""
    link_dir = Path.home() / ".local" / "bin"
    link_dir.mkdir(parents=True, exist_ok=True)

    link_path = link_dir / exe_name
    target_path = install_dir / exe_name

    # Remove existing symlink if present
    if link_path.is_symlink() or link_path.exists():
        link_path.unlink()

    os.symlink(target_path, link_path)
    success(f"Symlinked: {link_path} -> {target_path}")

    # Check if ~/.local/bin is in PATH
    path_dirs = os.environ.get("PATH", "").split(os.pathsep)
    if str(link_dir) not in path_dirs:
        warn(f"{link_dir} is not in your PATH.")
        shell_rc = "~/.bashrc"
        if "zsh" in os.environ.get("SHELL", ""):
            shell_rc = "~/.zshrc"
        info(f"Add this line to {shell_rc}:")
        info(f"  export PATH=\"$HOME/.local/bin:$PATH\"")
    else:
        info(f"{link_dir} is already in PATH.")


def main():
    setup_console()
    banner()

    step(1, 6, "Detecting operating system")
    spec_file = select_spec()
    info(f"OS: {C.BOLD}{platform.system()}{C.RESET}")
    info(f"Spec file: {C.BOLD}{spec_file}{C.RESET}")

    step(2, 6, "Installing project libraries")
    install_requirements()

    step(3, 6, "Checking PyInstaller")
    ensure_pyinstaller()

    step(4, 6, "Checking for an existing build")
    if dist_has_build():
        warn("An existing build was found in dist/.")
        if not confirm_rebuild():
            info("Build skipped. Goodbye!")
            sys.exit(0)
    else:
        info("No existing build found. Proceeding.")

    step(5, 6, f"Building with {spec_file}")
    build(spec_file)

    step(6, 6, "Installing to ~/.qwenagent")
    deploy()

    line = "=" * 50
    print(f"\n{C.GREEN}{C.BOLD}{line}{C.RESET}")
    print(f"{C.GREEN}{C.BOLD}   ✔  Build completed successfully!{C.RESET}")
    print(f"{C.GREEN}{C.BOLD}{line}{C.RESET}\n")


if __name__ == "__main__":
    main()
