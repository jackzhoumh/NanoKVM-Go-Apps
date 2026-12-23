//! Pair an explicitly selected phone and stream read-only system observations.
//! The parent owns credential storage. Private pairing material travels on pipes.
use base64::{Engine, engine::general_purpose::STANDARD};
use idevice::{
    RsdService,
    dvt::{
        device_info::DeviceInfoClient,
        remote_server::RemoteServerClient,
        sysmontap::{SysmontapClient, SysmontapConfig},
    },
    remote_pairing::{
        PAIRABLE_HOST_SERVICE_TYPE, PairableHost, PairableHostInfo, PeerDevice,
        RemotePairingClient, RpPairingFile, RpPairingSocket, connect_tls_psk_tunnel_native,
    },
    rsd::RsdHandshake,
    tcp::adapter::Adapter,
};
use mdns_sd::{ServiceDaemon, ServiceEvent, ServiceInfo};
use serde_json::{Value, json};
use std::{collections::HashMap, io, net::Ipv4Addr, time::Duration};
use tokio::{
    net::{TcpListener, TcpStream},
    time::timeout,
};

type Result<T> = std::result::Result<T, Box<dyn std::error::Error>>;

async fn pair(local: Ipv4Addr, phone: Ipv4Addr) -> Result<()> {
    let bind = TcpListener::bind((local, 0)).await?;
    let mut record = RpPairingFile::generate(&uuid::Uuid::new_v4().to_string());
    let info = PairableHostInfo::generate("Monitor", "Mac17,7");
    let txt: HashMap<String, String> = info
        .mdns_txt_records(record.identifier())
        .into_iter()
        .collect();
    let dns = ServiceDaemon::new()?;
    dns.set_service_name_len_max(52)?;
    let advert = ServiceInfo::new(
        PAIRABLE_HOST_SERVICE_TYPE,
        record.identifier(),
        "monitor.local.",
        local.to_string(),
        bind.local_addr()?.port(),
        txt,
    )?;
    let name = advert.get_fullname().to_owned();
    dns.register(advert)?;
    let socket = loop {
        let (client, address) = bind.accept().await?;
        if address.ip() == phone {
            break client;
        }
    };
    let _ = dns.unregister(&name);
    drop(bind);
    let host_key = STANDARD.encode(info.alt_irk);
    let mut host = PairableHost::new(RpPairingSocket::new_device(socket), info);
    let peer = host
        .accept(&mut record, |pin| async move {
            println!("{}", json!({"pin":pin}));
        })
        .await?;
    println!(
        "{}",
        json!({"pair":STANDARD.encode(record.to_bytes()),
        "hostKey": host_key,"model":peer.model,"name":peer.name})
    );
    Ok(())
}

async fn stream(cfg: Value, phone: Ipv4Addr) -> Result<()> {
    let mut record =
        RpPairingFile::from_bytes(&STANDARD.decode(cfg["pair"].as_str().ok_or("pair")?)?)?;
    let dns = ServiceDaemon::new()?;
    let receiver = dns.browse("_remotepairing._tcp.local.")?;
    let port = loop {
        if let ServiceEvent::ServiceResolved(s) = receiver.recv_async().await? {
            if s.get_addresses_v4().contains(&phone)
                && PeerDevice::validate_auth_tag(
                    record.alt_irk().ok_or("identity")?,
                    s.get_property_val_str("identifier").unwrap_or(""),
                    s.get_property_val_str("authTag").unwrap_or(""),
                )
            {
                break s.get_port();
            }
        }
    };
    dns.shutdown()?;
    let sock = TcpStream::connect((phone, port)).await?;
    let mut client = RemotePairingClient::new(RpPairingSocket::new(sock), "Monitor");
    client.attempt_pair_verify().await?;
    client.validate_pairing(&mut record).await?;
    let port = client.create_tcp_listener().await?;
    let stream = TcpStream::connect((phone, port)).await?;
    let tunnel = connect_tls_psk_tunnel_native(stream, client.encryption_key()).await?;
    let config = &tunnel.info;
    let bind = config.client_address.parse()?;
    let peer = config.server_address.parse()?;
    let rsd = config.server_rsd_port;
    let mtu = config.mtu as usize;
    let mut adapter = Adapter::new(Box::new(tunnel.into_inner()), bind, peer);
    adapter.set_mss(mtu.saturating_sub(60));
    let mut handle = adapter.to_async_handle();
    let mut handshake = RsdHandshake::new(handle.connect(rsd).await?).await?;
    let mut server = RemoteServerClient::connect_rsd(&mut handle, &mut handshake).await?;
    let mut device = DeviceInfoClient::new(&mut server).await?;
    let system = device.sysmon_system_attributes().await?;
    let mut fields = vec![];
    if cfg["processes"] == true {
        fields = device
            .sysmon_process_attributes()
            .await?
            .into_iter()
            .filter(|n| {
                matches!(
                    n.as_str(),
                    "name"
                        | "pid"
                        | "cpuUsage"
                        | "physFootprint"
                        | "startTimestamp"
                        | "diskBytesRead"
                        | "diskBytesWritten"
                        | "threadCount"
                        | "state"
                )
            })
            .collect();
    }
    drop(device);
    let mut monitor = SysmontapClient::new(&mut server).await?;
    let interval = cfg["interval"]
        .as_u64()
        .ok_or("interval")?
        .clamp(1000, 3600000) as u32;
    monitor
        .set_config(&SysmontapConfig {
            interval_ms: interval,
            process_attributes: fields.clone(),
            system_attributes: system.clone(),
        })
        .await?;
    monitor.start().await?;
    loop {
        let sample = monitor.next_sample().await?;
        let sys: HashMap<_, _> = system
            .iter()
            .zip(sample.system.unwrap_or_default())
            .collect();
        let mut rows = Vec::new();
        if !fields.is_empty()
            && let Some(ps) = sample.processes
        {
            for (pid, item) in ps.iter() {
                if let Some(values) = item.as_array() {
                    let vals: HashMap<_, _> = fields.iter().zip(values).collect();
                    rows.push(json!({"pid":pid,"values":vals}));
                }
            }
        }
        println!(
            "{}",
            json!({"system":sys,"cpu":sample.system_cpu_usage,"processes":rows})
        );
    }
}

#[tokio::main(flavor = "current_thread")]
async fn main() {
    if run().await.is_err() {
        std::process::exit(1);
    }
}

async fn run() -> Result<()> {
    let mut line = String::new();
    io::stdin().read_line(&mut line)?;
    let cfg: Value = serde_json::from_str(&line)?;
    let phone: Ipv4Addr = cfg["host"].as_str().ok_or("host")?.parse()?;
    if !phone.is_private() {
        return Err("local only".into());
    }
    if cfg["action"] == "pair" {
        let local: Ipv4Addr = cfg["local"].as_str().ok_or("local")?.parse()?;
        timeout(Duration::from_secs(120), pair(local, phone)).await?
    } else {
        stream(cfg, phone).await
    }
}
