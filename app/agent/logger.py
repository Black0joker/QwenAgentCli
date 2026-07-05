import datetime
from pathlib import Path

class Logger:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    BLUE = "\033[94m"
    GREEN = "\033[92m"
    YELLOW = "\033[93m"
    RED = "\033[91m"

    LOG_FILE = Path(__file__).parent.parent.parent / "logs" / "agent.log"

    @staticmethod
    def _timestamp():
        return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    @staticmethod
    def _write(level: str, message: str):
        try:
            Logger.LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
            with Logger.LOG_FILE.open("a", encoding="utf-8") as f:
                f.write(f"[{Logger._timestamp()}] [{level}] {message}\n")
        except Exception as e:
            # Fallback to stderr if logging fails
            print(f"[LOG ERROR] Could not write to log file: {e}")

    @staticmethod
    def info(message):
        print(f"{Logger.BLUE}[*]{Logger.RESET} [{Logger._timestamp()}] {message}")
        Logger._write("INFO", message)

    @staticmethod
    def success(message):
        print(f"{Logger.GREEN}[+]{Logger.RESET} [{Logger._timestamp()}] {message}")
        Logger._write("SUCCESS", message)

    @staticmethod
    def warn(message):
        print(f"{Logger.YELLOW}[!]{Logger.RESET} [{Logger._timestamp()}] {message}")
        Logger._write("WARNING", message)

    @staticmethod
    def error(message):
        print(f"{Logger.RED}[x]{Logger.RESET} [{Logger._timestamp()}] {message}")
        Logger._write("ERROR", message)

    @staticmethod
    def tool(tool_name, args):
        display_names = {
            "read_file": "ReadFile",
            "list_directory": "ListDir",
            "edit_file": "EditFile",
            "write_file": "WriteFile",
            "run_command": "RunCommand",
            'current_path': "CurrentPath",
            'search_file': "SearchFile",
            'ask_user': "AskUser",
            'user_response': "UserResponse"
        }

        display = display_names.get(tool_name, tool_name)

        if tool_name == "run_command":
            msg = args["command"]
        elif tool_name in ["list_directory", "edit_file", "write_file", "read_file",'current_path']:
            msg = args["path"]
        else:
            msg = "Unknown Tool"

        check = f"{Logger.GREEN}✓{Logger.RESET}"
        print(f"{check} {Logger.BOLD}{display}{Logger.RESET} {msg} [{Logger._timestamp()}]")

        Logger._write("TOOL", f"{display}: {msg}")