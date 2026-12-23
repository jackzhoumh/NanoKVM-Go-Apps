"""Loopback OpenSSH authentication and read-only query test using a fake peer."""

import hmac
import os
import socket
import tempfile
import threading
import time
from pathlib import Path
from unittest import mock

import paramiko
from monitor import info, remote, store


class Fixture(paramiko.ServerInterface):
    def __init__(self, values):
        self.values = values
        self.command = threading.Event()

    def check_auth_password(self, username, password):
        if hmac.compare_digest(password, self.values.get("password", "")):
            return paramiko.AUTH_SUCCESSFUL
        return paramiko.AUTH_FAILED

    def check_auth_publickey(self, username, key):
        if key.get_base64() in self.values.get("public", ""):
            return paramiko.AUTH_SUCCESSFUL
        return paramiko.AUTH_FAILED

    def get_allowed_auths(self, username):
        return "publickey,password"

    def check_channel_request(self, kind, chanid):
        return (
            paramiko.OPEN_SUCCEEDED
            if kind == "session"
            else paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED
        )

    def check_channel_exec_request(self, channel, command):
        if command != b"sh -s":
            return False
        self.command.set()
        return True


def check(folder, values):
    key = paramiko.RSAKey.generate(2048)
    with socket.socket() as sock:
        sock.bind((info.LOOPBACK, 0))
        sock.listen()
        sock.settimeout(6)
        cfg = {
            "host": info.LOOPBACK,
            "port": sock.getsockname()[1],
            "hostKey": key.get_name() + " " + key.get_base64(),
            "platform": "linux",
        }
        cfg["user"] = os.urandom(6).hex()
        passed = []

        def serve():
            conn, _ = sock.accept()
            with paramiko.Transport(conn) as transport:
                transport.add_server_key(key)
                fixture = Fixture(values)
                transport.start_server(server=fixture)
                channel = transport.accept(6)
                if channel and fixture.command.wait(5):
                    channel.settimeout(4)
                    data = channel.makefile().read()
                    assert data.strip() == remote.LINUX.strip().encode()
                    channel.sendall(b"@disk\nvolume 34% /\n")
                    channel.send_exit_status(0)
                    channel.shutdown_write()
                    time.sleep(0.05)
                    passed.append(True)

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        client = remote.Desktop(cfg, values)
        try:
            assert client.get(0)["diskPct"] == 34
        finally:
            thread.join(8)
            client.close()
        assert passed and not any(folder.rglob("input"))


if __name__ == "__main__":
    with (
        tempfile.TemporaryDirectory() as tmp,
        mock.patch.object(remote, "RUNTIME", Path(tmp)),
    ):
        check(Path(tmp), {"password": os.urandom(24).hex()})
        check(Path(tmp), store.Board.identity())
        print("Both SSH methods passed on loopback")
