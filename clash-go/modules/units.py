"""Fixed systemd definitions. No user-controlled unit or command fragments."""

from pathlib import Path

from shared import cleanup, home

LAYOUT = home.Layout("clash-go")
OPS = "/usr/local/libexec/clash-go/ops"
APP = "/kvmcomm/apps/clash-go"
MANAGER = "clash-go.service"
RECOVER = "clash-go-recover.service"
WATCH = "clash-go-watch.path"
SOCKET = "clash-go-ops.socket"


def definitions() -> dict[str, str]:
    """Returns all owned units, including a narrower port-only template."""
    units = {
        LAYOUT.unit: LAYOUT.definition(),
        "clash-go-boot.service": f"""[Unit]
Description=Check Clash startup and authorized management address
RequiresMountsFor=/kvmcomm/apps /home
After=local-fs.target network-online.target clash-go-check.service {RECOVER}
ConditionPathExists={APP}/main.py
ConditionPathExists={OPS}

[Service]
Type=oneshot
RuntimeDirectory=clash-go-boot
RuntimeDirectoryMode=0700
ExecStart={OPS} autostart
UMask=0077
LimitCORE=0
TimeoutStartSec=180
""",
        MANAGER: f"""[Unit]
Description=Clash management
Wants={WATCH}
Requires={SOCKET}
BindsTo={LAYOUT.unit}
After={SOCKET} {RECOVER} {WATCH} {LAYOUT.unit}

[Service]
Type=exec
EnvironmentFile=-/run/clash-go-boot/launch
DynamicUser=yes
User={MANAGER.removesuffix(".service")}
RuntimeDirectory=clash-go
RuntimeDirectoryMode=0700
StateDirectory=clash-go
StateDirectoryMode=0700
LoadCredential=device.key:{LAYOUT.admin}/device.key
LoadCredential=tls.key:{LAYOUT.admin}/tls.key
LoadCredential=tls.crt:{LAYOUT.admin}/tls.crt
LoadCredential=policy.json:{LAYOUT.admin}/policy.json
WorkingDirectory=-{APP}
ExecStartPre=/usr/bin/true
ExecStartPre=+{OPS} prepare
TimeoutStartSec=45
ExecStart=/usr/bin/python3 -B -s -m modules.server
ExecStopPost=+{OPS} finish-exit
TimeoutStopSec=60
Restart=no
PrivateDevices=yes
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
ProtectKernelTunables=yes
ProtectControlGroups=yes
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK
UMask=0077
LimitCORE=0
StandardOutput=null
StandardError=null
""",
        SOCKET: f"""[Unit]
Description=Clash local operations
PartOf={MANAGER}

[Socket]
ListenStream=/run/clash-go-ops/ops.sock
DirectoryMode=0711
SocketMode=0600
Accept=yes
MaxConnections=3
RemoveOnStop=yes
""",
        "clash-go-ops@.service": f"""[Unit]
Description=Clash single privileged request

[Service]
ExecStart={OPS} serve
StandardInput=socket
StandardOutput=socket
StandardError=null
RuntimeMaxSec=100
UMask=0077
LimitCORE=0
""",
        **cleanup.units(Path(APP), OPS),
        RECOVER: f"""[Unit]
Description=Recover unfinished Clash transactions
ConditionPathExists=|/var/lib/clash-go-deployment.json
RequiresMountsFor=/home
ConditionPathExists=|{LAYOUT.admin}/pending
ConditionPathExists=|{LAYOUT.admin}/rotation.json
Before={MANAGER}

[Service]
Type=oneshot
ExecStart={OPS} recover
TimeoutStartSec=90

[Install]
WantedBy=multi-user.target
""",
    }
    for mode, suffix in (("port", "@"), ("tun", "@tun")):
        rights = (
            "AmbientCapabilities=CAP_NET_ADMIN\n"
            "CapabilityBoundingSet=CAP_NET_ADMIN\n"
            "DevicePolicy=closed\nDeviceAllow=/dev/net/tun rw"
            if mode == "tun"
            else "PrivateDevices=yes\nCapabilityBoundingSet="
        )
        units[f"clash-go-core{suffix}.service"] = f"""[Unit]
Description=Clash forwarding engine
Conflicts=clash-go-core@{"port" if mode == "tun" else "tun"}.service

[Service]
Type=exec
EnvironmentFile=-/run/clash-go-boot/launch
DynamicUser=yes
User={MANAGER.removesuffix(".service")}-core
RuntimeDirectory=clash-go-core
RuntimeDirectoryMode=0700
WorkingDirectory=/run/clash-go-core
ExecStartPre=/usr/bin/true
ExecStartPre=+{OPS} core-prepare %i
TimeoutStartSec=45
ExecStart=/usr/bin/env -i {APP}/cores/active/mihomo -d /run/clash-go-core -f /run/clash-go-core/config.yaml
NoNewPrivileges=yes
ProtectHome=yes
ProtectSystem=strict
ProtectControlGroups=yes
{rights}
UMask=0077
LimitCORE=0
Restart=no
StandardOutput=null
StandardError=null
"""
    return units
