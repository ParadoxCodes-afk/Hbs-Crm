# Windows `myrdp://` Launcher Setup

Allows clicking the desktop icon in **Cloud IP Sheet** (or **Connect (RDP)** on `Hbs Cloud IP`) to open Windows Remote Desktop Connection (`mstsc.exe /edit`) with `IP:PORT` pre-filled in the **Computer** field without auto-connecting.

## One-time setup per Windows PC (no admin rights needed)

1. Copy the `client/` folder (`rdp_launch.py` and `register_protocol.py`) to a permanent folder on the Windows PC (e.g. `C:\hbs-rdp\`).
2. Run once in PowerShell / Command Prompt:
   ```powershell
   python C:\hbs-rdp\register_protocol.py
   ```
3. In the browser, click the desktop icon beside any active IP in **Cloud IP Sheet**, and allow the browser to open `myrdp://` links.

## Fallback (zero PC setup)

Click the download icon beside the IP (or **Actions → Download .rdp file** on the form) to download `HOST-PORT.rdp` and open it with Remote Desktop Connection.

## Known limits

- IPv4 addresses and RFC-1123 hostnames are supported (IPv6 literals are not).
- Blank `port` values default to `3389`.
- Terminated rows are blocked from launching RDP.
- `myrdp://` direct launch works on Windows PCs; non-Windows clients can use `.rdp` download.
