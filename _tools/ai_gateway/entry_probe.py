"""Launch the unchanged packaged service against isolated device interfaces."""

import http.client
import os
from pathlib import Path
import secrets
import ssl
import subprocess
import sys
import time

# Mounted directories, OEM helpers and local test binaries belong to the lab.
# Keep serve(), probe(), TLS, panel authentication and /ready unchanged.
FIXTURE = """
import os
from pathlib import Path
from shared import home,webport
from dashboard import components,info,network
root=Path(os.environ["CREDENTIALS_DIRECTORY"])
info.PANEL=str(root/"panel.sock")
def offline():
    raise OSError("isolated probe")
components.download=offline
def service_path(self):
    return root/("output-link" if self.output else "data-link")
home.Layout.service_path=service_path
network.addresses=lambda:[info.LOOPBACK]
real=info.dispatch
def helper(path,cmd,timeout=5):
    if path!=info.HELPER:
        return real(path,cmd,timeout)
    if cmd["op"]=="storage":
        return {"bytes":0}
    network.tls(root,[info.LOOPBACK])
    return dict(cert=(root/"web.pem").read_text().split("-----BEGIN PRIVATE")[0],port=443)
info.dispatch=helper
webport.call=lambda name,msg:dict(preferredPort=19373,reserved=[],revision=0)
if os.environ.get("DASHBOARD_NATIVE"):
    components.binaries=lambda:{"relay":Path(os.environ["DASHBOARD_NATIVE"])/"host"}
"""


def _panel_state(dispatch, sock: str, connected: bool) -> dict | None:
    """Keep polling a new socket between bind and the first listen."""
    try:
        return dispatch(sock, {"op": "state"})
    except ConnectionRefusedError:
        if connected:
            raise
        return None


def verify(root: Path, app: Path, full: bool = True) -> None:
    """Check the shipped module, boot wait, local management and clean exit."""
    from dashboard import info

    tmp = str(root)

    # Model the service aliases while keeping the real probe roots private.
    (root / "data-link").symlink_to("data", target_is_directory=True)
    (root / "output-link").symlink_to("history", target_is_directory=True)
    (root / "sitecustomize.py").write_text(FIXTURE)
    (root / "device.key").write_bytes(secrets.token_bytes(32))
    sock = str(root / "panel.sock")
    env = os.environ | dict(
        PYTHONPATH=os.pathsep.join(
            [
                tmp,
                str(app),
                *(
                    path
                    for path in sys.path
                    if path.endswith(("site-packages", "deps"))
                ),
            ]
        ),
        CREDENTIALS_DIRECTORY=tmp,
        NANOKVM_BOOT="1",
    )
    with subprocess.Popen(
        [sys.executable, "-B", "-s", "-m", "dashboard.server"],
        cwd=app,
        env=env,
        stderr=subprocess.PIPE,
    ) as proc:
        try:
            connected = False
            for _ in range(600):
                if proc.poll() is not None:
                    raise RuntimeError("service stopped before readiness")
                if Path(sock).is_socket():
                    state = _panel_state(info.dispatch, sock, connected)
                    if state is not None:
                        connected = True
                        if not state["waitingForFirstUse"]:
                            raise ValueError("missing boot wait")
                        if not full or state["urls"]:
                            break
                time.sleep(0.05)
            else:
                raise RuntimeError("service did not become ready")
            from shared import lifecycle

            with lifecycle.hold(sock, "panel"):
                if info.dispatch(sock, {"op": "state"})["waitingForFirstUse"]:
                    raise ValueError("service did not leave boot wait")
                if full:
                    port = state["webAccess"]["activePort"]
                    tls = ssl.create_default_context(
                        cafile=str(root / "data/web.pem")
                    )
                    conn = http.client.HTTPSConnection(
                        info.LOOPBACK, port, context=tls, timeout=3
                    )
                    try:
                        conn.request("GET", "/api/v1/state")
                        if conn.getresponse().status != 401:
                            raise RuntimeError("authentication failure")
                    finally:
                        conn.close()
                info.dispatch(
                    sock,
                    dict(
                        op="runtime",
                        confirmed=True,
                        revision=0,
                        backgroundEnabled=False,
                    ),
                )
            if proc.wait(timeout=10) != 0:
                raise RuntimeError("stop failed")
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=10)
