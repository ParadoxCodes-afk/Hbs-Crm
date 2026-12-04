"""One-time Windows per-user HKCU registration for the myrdp:// URL scheme."""

from pathlib import Path
import sys
import winreg


def register_myrdp_protocol() -> str:
	launcher = Path(__file__).resolve().with_name("rdp_launch.py")
	if not launcher.exists():
		raise FileNotFoundError(f"Launcher not found: {launcher}")

	exe = Path(sys.executable)
	pythonw = exe.with_name("pythonw.exe")
	runner = str(pythonw if pythonw.exists() else exe)
	command = f'"{runner}" "{launcher}" "%1"'

	base = r"Software\Classes\myrdp"
	with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base) as key:
		winreg.SetValueEx(key, "", 0, winreg.REG_SZ, "URL:HBS RDP Protocol")
		winreg.SetValueEx(key, "URL Protocol", 0, winreg.REG_SZ, "")

	with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base + r"\shell\open\command") as cmd_key:
		winreg.SetValueEx(cmd_key, "", 0, winreg.REG_SZ, command)

	return command


if __name__ == "__main__":
	cmd = register_myrdp_protocol()
	print(f"Registered myrdp:// -> {cmd}")
