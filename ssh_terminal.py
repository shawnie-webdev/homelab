"""Local-only interactive SSH terminal for the Homelab Flask dashboard.

SSH is delegated to the system OpenSSH client. This module never stores passwords
or private-key contents and never disables host-key verification.
"""
import ipaddress
import json
import os
import pty
import re
import select
import shutil
import subprocess
import threading
from pathlib import Path

from flask import request
from flask_sock import Sock


_HOST_LABEL = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")
_USER = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]{0,63}$")


def _valid_host(value):
    if not isinstance(value, str) or not value or len(value) > 253:
        return False
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return bool(_HOST_LABEL.fullmatch(value)) and ".." not in value


def register_ssh_terminal(app):
    """Register the SSH WebSocket endpoint on the loopback-only dashboard."""
    sock = Sock(app)

    @sock.route("/local/ssh")
    def ssh_terminal(ws):
        # server.py binds to 127.0.0.1; also reject non-loopback requests here.
        if request.remote_addr not in ("127.0.0.1", "::1"):
            ws.close(reason="SSH dashboard is local-only")
            return

        raw = ws.receive()
        try:
            config = json.loads(raw or "")
        except (TypeError, ValueError):
            ws.send("Invalid SSH connection settings.\r\n")
            ws.close()
            return

        host = config.get("host")
        username = config.get("username")
        port = config.get("port", 22)
        key_path = config.get("keyPath", "")

        if not _valid_host(host) or not isinstance(username, str) or not _USER.fullmatch(username):
            ws.send("Invalid hostname or username.\r\n")
            ws.close()
            return
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            ws.send("Invalid SSH port.\r\n")
            ws.close()
            return
        if not isinstance(key_path, str) or len(key_path) > 1024:
            ws.send("Invalid private-key path.\r\n")
            ws.close()
            return

        ssh = shutil.which("ssh")
        if not ssh:
            ws.send("OpenSSH client ('ssh') was not found on this computer.\r\n")
            ws.close()
            return

        args = [
            ssh, "-tt", "-p", str(port),
            "-o", "BatchMode=yes",
            "-o", "ConnectTimeout=10",
            "-o", "ServerAliveInterval=30",
            "-o", "ServerAliveCountMax=3",
        ]
        if key_path.strip():
            expanded = Path(key_path).expanduser()
            if not expanded.is_absolute() or not expanded.is_file():
                ws.send("Private-key path must point to an existing local file.\r\n")
                ws.close()
                return
            args.extend(["-i", str(expanded), "-o", "IdentitiesOnly=yes"])
        args.extend(["-l", username, host])

        master_fd = slave_fd = None
        process = None
        stop_writer = threading.Event()

        try:
            master_fd, slave_fd = pty.openpty()
            process = subprocess.Popen(
                args,
                stdin=slave_fd,
                stdout=slave_fd,
                stderr=slave_fd,
                close_fds=True,
                start_new_session=True,
                env={**os.environ, "TERM": "xterm-256color"},
            )
            os.close(slave_fd)
            slave_fd = None

            def write_input():
                while not stop_writer.is_set():
                    try:
                        message = ws.receive()
                        if message is None:
                            break
                        if isinstance(message, str):
                            os.write(master_fd, message.encode("utf-8", errors="replace"))
                    except (OSError, RuntimeError):
                        break

            writer = threading.Thread(target=write_input, daemon=True)
            writer.start()

            while process.poll() is None and not stop_writer.is_set():
                readable, _, _ = select.select([master_fd], [], [], 0.2)
                if not readable:
                    continue
                try:
                    output = os.read(master_fd, 4096)
                except OSError:
                    break
                if not output:
                    break
                try:
                    ws.send(output.decode("utf-8", errors="replace"))
                except (OSError, RuntimeError):
                    break

        except (OSError, subprocess.SubprocessError) as error:
            try:
                ws.send(f"Could not start SSH: {error}\r\n")
            except Exception:
                pass
        finally:
            stop_writer.set()
            if process is not None and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            for fd in (master_fd, slave_fd):
                if fd is not None:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
            try:
                ws.close()
            except Exception:
                pass

    return sock
