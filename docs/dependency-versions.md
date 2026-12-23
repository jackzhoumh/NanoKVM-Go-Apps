# 六款应用依赖升级明细

[升级与验收说明](dependency-upgrades.md)列出测试条件与限制。版本依据为本轮冻结的上游发行记录。
“升级前”取改动前的源码、锁文件及补装策略。ZIP 单独对照，系统实装版本待设备回读。

## 工程 42 项

| 应用 | 组件与来源 | 升级前 | 当前 | 上游 | 处理 |
| --- | --- | --- | --- | --- | --- |
| Monitor | [base64](https://index.crates.io/ba/se/base64) | 0.22.1 | 0.23.1 | 0.23.1 | 升级 |
| Monitor | [idevice](https://index.crates.io/id/ev/idevice) | 0.1.69 | 0.1.69 | 0.1.69 | 保持 |
| Monitor | [mdns-sd](https://index.crates.io/md/ns/mdns-sd) | 0.17.2 | 0.23.1 | 0.23.1 | 升级 |
| Monitor | [rsa](https://index.crates.io/3/r/rsa) | 0.10.0 | 0.10.0 | 0.10.0 | 保持 |
| Monitor | [serde_json](https://index.crates.io/se/rd/serde_json) | 1.0.157 | 1.0.157 | 1.0.157 | 保持 |
| Monitor | [tokio](https://index.crates.io/to/ki/tokio) | 1.54.2 | 1.55.1 | 1.55.1 | 升级 |
| Monitor | [uuid](https://index.crates.io/uu/id/uuid) | 1.29.3 | 1.30.0 | 1.30.0 | 升级 |
| AI Dashboard | [github.com/QuantumNous/new-api/relaykit](https://proxy.golang.org/github.com/!quantum!nous/new-api/relaykit/@latest) | v0.3.9 | v0.3.9 | v0.3.9 | 保持 |
| AI Dashboard | [github.com/pydantic/genai-prices/packages/go](https://proxy.golang.org/github.com/pydantic/genai-prices/packages/go/@latest) | v0.4.0 | v0.4.1 | v0.4.1 | 升级 |
| AI Dashboard | [github.com/MoeForge/moego](https://proxy.golang.org/github.com/!moe!forge/moego/@latest) | v0.1.0-alpha.5 | v0.1.0-alpha.6 | v0.1.0-alpha.6 | 升级预发布版 |
| AI Dashboard | [github.com/dlclark/regexp2](https://proxy.golang.org/github.com/dlclark/regexp2/@latest) | v1.11.5 | v1.12.0 | v1.12.0 | 升级 |
| AI Dashboard | [github.com/google/uuid](https://proxy.golang.org/github.com/google/uuid/@latest) | v1.6.0 | v1.6.0 | v1.6.0 | 保持 |
| AI Dashboard | [github.com/samber/lo](https://proxy.golang.org/github.com/samber/lo/@latest) | v1.53.0 | v1.53.0 | v1.53.0 | 保持 |
| AI Dashboard | [golang.org/x/text](https://proxy.golang.org/golang.org/x/text/@latest) | v0.35.0 | v0.45.0 | v0.45.0 | 升级 |
| Voice Record | [audioop-lts](https://pypi.org/project/audioop-lts/0.3.1/) | 0.2.1 | 0.3.1 | 0.3.1 | 升级候选 |
| Voice Record | [av](https://pypi.org/project/av/19.1.0/) | 18.1.1 | 19.1.0 | 19.1.0 | 升级候选 |
| Voice Record | [aiortc](https://pypi.org/project/aiortc/1.18.0/) | 1.18.0 | 1.18.0 | 1.18.0 | 保持候选 |
| Voice Record | [tornado](https://pypi.org/project/tornado/6.6.2/) | 6.6.2 | 6.6.2 | 6.6.2 | 保持候选 |
| Voice Record | [cryptography](https://pypi.org/project/cryptography/51.0.1/) | 51.0.1 | 51.0.1 | 51.0.1 | 保持候选 |
| Voice Record | [aioice](https://pypi.org/project/aioice/0.15.1/) | 0.15.1 | 0.15.1 | 0.15.1 | 保持候选 |
| Voice Record | [cffi](https://pypi.org/project/cffi/2.1.1/) | 2.1.1 | 2.1.1 | 2.1.1 | 保持候选 |
| Voice Record | [dnspython](https://pypi.org/project/dnspython/2.9.2/) | 2.9.2 | 2.9.2 | 2.9.2 | 保持候选 |
| Voice Record | [ifaddr](https://pypi.org/project/ifaddr/0.2.0/) | 0.2.0 | 0.2.0 | 0.2.0 | 保持候选 |
| Voice Record | [google-crc32c](https://pypi.org/project/google-crc32c/1.9.1/) | 1.9.1 | 1.9.1 | 1.9.1 | 保持候选 |
| Voice Record | [pycparser](https://pypi.org/project/pycparser/3.12/) | 3.12 | 3.12 | 3.12 | 保持候选 |
| Voice Record | [pyee](https://pypi.org/project/pyee/16.1.2/) | 13.0.1 | 16.1.2 | 16.1.2 | 升级候选 |
| Voice Record | [pylibsrtp](https://pypi.org/project/pylibsrtp/1.2.0/) | 1.2.0 | 1.2.0 | 1.2.0 | 保持候选 |
| Voice Record | [pyopenssl](https://pypi.org/project/pyopenssl/26.5.1/) | 26.5.1 | 26.5.1 | 26.5.1 | 保持候选 |
| Voice Record | [typing-extensions](https://pypi.org/project/typing-extensions/4.16.0/) | 4.16.0 | 4.16.0 | 4.16.0 | 保持候选 |
| Dice、Pet | [three](https://registry.npmjs.org/three/latest) | 0.184.0 | 0.188.0 | 0.188.0 | 升级 |
| Dice | [d3](https://registry.npmjs.org/d3/latest) | 7.9.0 | 7.9.2 | 7.9.2 | 升级 |
| Dice | [cannon-es](https://registry.npmjs.org/cannon-es/latest) | 0.20.0 | 0.20.0 | 0.20.0 | 保持 |
| Dice | [open-dice-dnd](https://registry.npmjs.org/open-dice-dnd/latest) | 2.0.0 | 2.0.0 | 2.0.0 | 保持 |
| Dice | [icepool](https://pypi.org/project/icepool/2.2.2/) | 2.2.2 | 2.2.2 | 2.2.2 | 保持 |
| AI Dashboard、Clash、Monitor | [uplot](https://registry.npmjs.org/uplot/latest) | 1.6.32 | 1.6.32 | 1.6.32 | 保持 |
| Clash | [sortablejs](https://registry.npmjs.org/sortablejs/latest) | 1.15.7 | 1.15.7 | 1.15.7 | 保持 |
| Clash | [diff](https://registry.npmjs.org/diff/latest) | 9.0.0 | 10.0.1 | 10.0.1 | 升级 |
| Clash | [@tanstack/table-core](https://registry.npmjs.org/@tanstack%2Ftable-core/latest) | 8.21.3 | 8.21.3 | 9.3.8 | 兼容保留 |
| Clash | [MetaCubeXD](https://github.com/MetaCubeX/metacubexd/releases/tag/v1.281.1) | 1.280.2 | 1.281.1 | 1.281.1 | 升级 |
| Pet | [epet_core](https://github.com/pliashkou/epet/tree/347ceafcb6cbefdf94e019f1d5ae98bea9247e27/components/epet_core) | 347ceafcb6 | 347ceafcb6 | 347ceafcb6 | 保持 |
| Clash | [Mihomo](https://github.com/MetaCubeX/mihomo/releases/tag/v1.19.36) | v1.19.35 | v1.19.36 | v1.19.36 | 升级 |
| 全部 | [SDK](https://github.com/sipeed/NanoKVM-Go-Apps/tree/base) | b47bee927b | b47bee927b | b47bee927b | 保持 |

Go 按模块路径比较。regexp2 维持 v1 路径，moego 仅有预发布标签。Mihomo 仅更新官方基线。
Table Core 9.x 需要新增 Store，本轮固定 8.21.3。原厂 SDK 和 epet_core 用提交前缀表示。
检测结果中的版本差异不等于漏洞。

## Monitor 的 Rust 依赖树

按包名合并展示同名多版。当前共 186 条外部锁记录，涉及 167 个包名。
两种 ARM 的普通和构建依赖并集共 147 条，含构建过程使用的宏及工具。
“限制”列每个落后版本的一条实际父依赖及要求，完整依赖边、校验值、许可和各架构归属见
[离线核验工具](../_tools/dependency_audit.py)的 `--json` 输出。

| 包 | 升级前 | 锁文件 | ARM 构建树 | 上游稳定版 | 限制 |
| --- | --- | --- | --- | --- | --- |
| [aead](https://crates.io/crates/aead) | 0.5.2 | 0.5.2 | 0.5.2 | 0.6.1 | 0.5.2 受 chacha20poly1305 0.10.1 ^0.5 限制 |
| [aes](https://crates.io/crates/aes) | 0.8.4 | 0.8.4 | 0.8.4 | 0.9.4 | 0.8.4 受 idevice 0.1.69 ^0.8 限制 |
| [async-stream](https://crates.io/crates/async-stream) | 0.3.6 | 0.3.6 | 0.3.6 | 0.3.6 | — |
| [async-stream-impl](https://crates.io/crates/async-stream-impl) | 0.3.6 | 0.3.6 | 0.3.6 | 0.3.6 | — |
| [autocfg](https://crates.io/crates/autocfg) | 1.5.2 | 1.5.2 | 1.5.2 | 1.5.2 | — |
| [base16ct](https://crates.io/crates/base16ct) | 1.0.0 | 1.0.0 | — | 1.0.0 | — |
| [base64](https://crates.io/crates/base64) | 0.21.7、0.22.1、0.23.1 | 0.21.7、0.22.1、0.23.1 | 0.21.7、0.22.1、0.23.1 | 0.23.1 | 0.21.7 受 idevice-srp 0.6.0 ^0.21.0 限制、0.22.1 受 idevice 0.1.69 ^0.22 限制 |
| [base64ct](https://crates.io/crates/base64ct) | 1.8.3 | 1.8.3 | 1.8.3 | 1.8.3 | — |
| [bitflags](https://crates.io/crates/bitflags) | 2.13.2 | 2.13.2 | — | 2.13.2 | — |
| [block-buffer](https://crates.io/crates/block-buffer) | 0.10.4、0.12.3 | 0.10.4、0.12.3 | 0.10.4、0.12.3 | 0.12.3 | 0.10.4 受 digest 0.10.7 ^0.10 限制 |
| [block-padding](https://crates.io/crates/block-padding) | 0.3.3 | 0.3.3 | 0.3.3 | 0.4.2 | 0.3.3 受 inout 0.1.4 ^0.3 限制 |
| [bumpalo](https://crates.io/crates/bumpalo) | 3.20.4 | 3.20.4 | — | 3.20.4 | — |
| [bytes](https://crates.io/crates/bytes) | 1.12.2 | 1.12.2 | 1.12.2 | 1.12.2 | — |
| [cbc](https://crates.io/crates/cbc) | 0.1.2 | 0.1.2 | 0.1.2 | 0.2.1 | 0.1.2 受 idevice 0.1.69 ^0.1 限制 |
| [cc](https://crates.io/crates/cc) | 1.15.0 | 1.16.0 | 1.16.0 | 1.16.0 | — |
| [cfg-if](https://crates.io/crates/cfg-if) | 1.0.5 | 1.0.5 | 1.0.5 | 1.0.5 | — |
| [chacha20](https://crates.io/crates/chacha20) | 0.10.2、0.9.1 | 0.10.2、0.9.1 | 0.10.2、0.9.1 | 0.10.2 | 0.9.1 受 chacha20poly1305 0.10.1 ^0.9 限制 |
| [chacha20poly1305](https://crates.io/crates/chacha20poly1305) | 0.10.1 | 0.10.1 | 0.10.1 | 0.11.0 | 0.10.1 受 idevice 0.1.69 ^0.10 限制 |
| [cipher](https://crates.io/crates/cipher) | 0.4.4 | 0.4.4 | 0.4.4 | 0.5.3 | 0.4.4 受 aes 0.8.4 ^0.4.2 限制 |
| [cmov](https://crates.io/crates/cmov) | 0.5.4 | 0.5.4 | 0.5.4 | 0.5.4 | — |
| [const-oid](https://crates.io/crates/const-oid) | 0.10.3、0.9.6 | 0.10.3、0.9.6 | 0.10.3、0.9.6 | 0.10.3 | 0.9.6 受 digest 0.10.7 ^0.9 限制 |
| [cpubits](https://crates.io/crates/cpubits) | 0.1.1 | 0.1.1 | 0.1.1 | 0.1.1 | — |
| [cpufeatures](https://crates.io/crates/cpufeatures) | 0.2.17、0.3.2 | 0.2.17、0.3.2 | 0.2.17、0.3.2 | 0.3.2 | 0.2.17 受 aes 0.8.4 ^0.2 限制 |
| [crypto-bigint](https://crates.io/crates/crypto-bigint) | 0.7.12 | 0.7.12 | 0.7.12 | 0.7.12 | — |
| [crypto-common](https://crates.io/crates/crypto-common) | 0.1.7、0.2.2 | 0.1.7、0.2.2 | 0.1.7、0.2.2 | 0.2.2 | 0.1.7 受 aead 0.5.2 ^0.1.4 限制 |
| [crypto-primes](https://crates.io/crates/crypto-primes) | 0.7.2 | 0.7.2 | 0.7.2 | 0.7.2 | — |
| [ctutils](https://crates.io/crates/ctutils) | 0.4.9 | 0.4.9 | 0.4.9 | 0.4.9 | — |
| [curve25519-dalek](https://crates.io/crates/curve25519-dalek) | 5.1.1 | 5.1.1 | 5.1.1 | 5.1.1 | — |
| [curve25519-dalek-derive](https://crates.io/crates/curve25519-dalek-derive) | 0.1.1 | 0.1.1 | — | 0.1.1 | — |
| [der](https://crates.io/crates/der) | 0.8.3 | 0.8.3 | 0.8.3 | 0.8.3 | — |
| [deranged](https://crates.io/crates/deranged) | 0.5.9 | 0.5.9 | 0.5.9 | 0.5.9 | — |
| [digest](https://crates.io/crates/digest) | 0.10.7、0.11.3 | 0.10.7、0.11.3 | 0.10.7、0.11.3 | 0.11.3 | 0.10.7 受 hmac 0.12.1 ^0.10.3 限制 |
| [ed25519](https://crates.io/crates/ed25519) | 3.0.0 | 3.0.0 | 3.0.0 | 3.0.0 | — |
| [ed25519-dalek](https://crates.io/crates/ed25519-dalek) | 3.0.0 | 3.0.0 | 3.0.0 | 3.0.0 | — |
| [equivalent](https://crates.io/crates/equivalent) | 1.0.3 | 1.0.3 | 1.0.3 | 1.0.3 | — |
| [fastrand](https://crates.io/crates/fastrand) | 2.5.0 | 2.5.0 | 2.5.0 | 2.5.0 | — |
| [fiat-crypto](https://crates.io/crates/fiat-crypto) | 0.3.0 | 0.3.0 | — | 0.3.0 | — |
| [find-msvc-tools](https://crates.io/crates/find-msvc-tools) | 0.1.18 | 0.1.18 | 0.1.18 | 0.1.18 | — |
| [flume](https://crates.io/crates/flume) | 0.11.1 | 0.12.0 | 0.12.0 | 0.12.0 | — |
| [futures](https://crates.io/crates/futures) | 0.3.34 | 0.3.34 | 0.3.34 | 0.3.34 | — |
| [futures-channel](https://crates.io/crates/futures-channel) | 0.3.34 | 0.3.34 | 0.3.34 | 0.3.34 | — |
| [futures-core](https://crates.io/crates/futures-core) | 0.3.34 | 0.3.34 | 0.3.34 | 0.3.34 | — |
| [futures-executor](https://crates.io/crates/futures-executor) | 0.3.34 | 0.3.34 | 0.3.34 | 0.3.34 | — |
| [futures-io](https://crates.io/crates/futures-io) | 0.3.34 | 0.3.34 | 0.3.34 | 0.3.34 | — |
| [futures-macro](https://crates.io/crates/futures-macro) | 0.3.34 | 0.3.34 | 0.3.34 | 0.3.34 | — |
| [futures-sink](https://crates.io/crates/futures-sink) | 0.3.34 | 0.3.34 | 0.3.34 | 0.3.34 | — |
| [futures-task](https://crates.io/crates/futures-task) | 0.3.34 | 0.3.34 | 0.3.34 | 0.3.34 | — |
| [futures-util](https://crates.io/crates/futures-util) | 0.3.34 | 0.3.34 | 0.3.34 | 0.3.34 | — |
| [generic-array](https://crates.io/crates/generic-array) | 0.14.7 | 0.14.7 | 0.14.7 | 1.4.5 | 0.14.7 受 crypto-common 0.1.7 =0.14.7 限制 |
| [getrandom](https://crates.io/crates/getrandom) | 0.2.17、0.3.4、0.4.4 | 0.2.17、0.3.4、0.4.4 | 0.2.17、0.3.4、0.4.4 | 0.4.4 | 0.2.17 受 rand_core 0.6.4 ^0.2 限制、0.3.4 受 jktcp 0.1.8 ^0.3 限制 |
| [hashbrown](https://crates.io/crates/hashbrown) | 0.17.2 | 0.17.2 | 0.17.2 | 0.17.2 | — |
| [hkdf](https://crates.io/crates/hkdf) | 0.12.4 | 0.12.4 | 0.12.4 | 0.13.0 | 0.12.4 受 idevice 0.1.69 ^0.12 限制 |
| [hmac](https://crates.io/crates/hmac) | 0.12.1、0.13.0 | 0.12.1、0.13.0 | 0.12.1、0.13.0 | 0.13.0 | 0.12.1 受 hkdf 0.12.4 ^0.12.1 限制 |
| [hybrid-array](https://crates.io/crates/hybrid-array) | 0.4.16 | 0.4.16 | 0.4.16 | 0.4.16 | — |
| [idevice](https://crates.io/crates/idevice) | 0.1.69 | 0.1.69 | 0.1.69 | 0.1.69 | — |
| [idevice-srp](https://crates.io/crates/idevice-srp) | 0.6.0 | 0.6.0 | 0.6.0 | 0.6.0 | — |
| [if-addrs](https://crates.io/crates/if-addrs) | 0.14.0 | 0.15.0 | 0.15.0 | 0.16.0 | 0.15.0 受 mdns-sd 0.23.1 ^0.15 限制 |
| [indexmap](https://crates.io/crates/indexmap) | 2.15.0 | 2.15.0 | 2.15.0 | 2.15.0 | — |
| [inout](https://crates.io/crates/inout) | 0.1.4 | 0.1.4 | 0.1.4 | 0.2.6 | 0.1.4 受 cipher 0.4.4 ^0.1 限制 |
| [itoa](https://crates.io/crates/itoa) | 1.0.19 | 1.0.19 | 1.0.19 | 1.0.19 | — |
| [jktcp](https://crates.io/crates/jktcp) | 0.1.8 | 0.1.8 | 0.1.8 | 0.1.8 | — |
| [js-sys](https://crates.io/crates/js-sys) | 0.3.107 | 0.3.108 | — | 0.3.108 | — |
| [lazy_static](https://crates.io/crates/lazy_static) | 1.5.1 | 1.5.1 | 1.5.1 | 1.5.1 | — |
| [libc](https://crates.io/crates/libc) | 0.2.191 | 0.2.192 | 0.2.192 | 0.2.192 | — |
| [lock_api](https://crates.io/crates/lock_api) | 0.4.14 | 0.4.14 | 0.4.14 | 0.5.0 | 0.4.14 受 parking_lot 0.12.5 ^0.4.14 限制 |
| [log](https://crates.io/crates/log) | 0.4.35 | 0.4.35 | 0.4.35 | 0.4.35 | — |
| [md-5](https://crates.io/crates/md-5) | 0.10.6 | 0.10.6 | 0.10.6 | 0.11.0 | 0.10.6 受 uuid 1.30.0 ^0.10 限制 |
| [mdns-sd](https://crates.io/crates/mdns-sd) | 0.17.2 | 0.23.1 | 0.23.1 | 0.23.1 | — |
| [memchr](https://crates.io/crates/memchr) | 2.8.4 | 2.8.4 | 2.8.4 | 2.8.4 | — |
| [mio](https://crates.io/crates/mio) | 1.2.6 | 1.2.6 | 1.2.6 | 1.2.6 | — |
| [ns-keyed-archive](https://crates.io/crates/ns-keyed-archive) | 0.1.5 | 0.1.5 | 0.1.5 | 0.1.5 | — |
| [nskeyedarchiver_converter](https://crates.io/crates/nskeyedarchiver_converter) | 0.1.3 | 0.1.3 | 0.1.3 | 0.1.3 | — |
| [num-bigint](https://crates.io/crates/num-bigint) | 0.4.8 | 0.4.8 | 0.4.8 | 0.5.1 | 0.4.8 受 idevice-srp 0.6.0 ^0.4 限制 |
| [num-conv](https://crates.io/crates/num-conv) | 0.2.2 | 0.2.2 | 0.2.2 | 0.2.2 | — |
| [num-integer](https://crates.io/crates/num-integer) | 0.1.47 | 0.1.47 | 0.1.47 | 0.1.47 | — |
| [num-traits](https://crates.io/crates/num-traits) | 0.2.19 | 0.2.19 | 0.2.19 | 0.2.19 | — |
| [once_cell](https://crates.io/crates/once_cell) | 1.21.4 | 1.21.4 | 1.21.4 | 1.21.4 | — |
| [opaque-debug](https://crates.io/crates/opaque-debug) | 0.3.1 | 0.3.1 | 0.3.1 | 0.4.0 | 0.3.1 受 poly1305 0.8.0 ^0.3 限制 |
| [parking_lot](https://crates.io/crates/parking_lot) | 0.12.5 | 0.12.5 | — | 0.13.0 | 0.12.5 受 wasmtimer 0.4.6 ^0.12 限制 |
| [parking_lot_core](https://crates.io/crates/parking_lot_core) | 0.9.12 | 0.9.12 | — | 0.10.0 | 0.9.12 受 parking_lot 0.12.5 ^0.9.12 限制 |
| [pem-rfc7468](https://crates.io/crates/pem-rfc7468) | 1.0.0 | 1.0.0 | 1.0.0 | 1.0.0 | — |
| [pin-project-lite](https://crates.io/crates/pin-project-lite) | 0.2.19 | 0.2.19 | 0.2.19 | 0.2.19 | — |
| [pkcs1](https://crates.io/crates/pkcs1) | 0.8.0 | 0.8.0 | 0.8.0 | 0.8.0 | — |
| [pkcs8](https://crates.io/crates/pkcs8) | 0.11.0 | 0.11.0 | 0.11.0 | 0.11.0 | — |
| [plist](https://crates.io/crates/plist) | 1.10.5 | 1.11.0 | 1.11.0 | 1.11.0 | — |
| [plist-macro](https://crates.io/crates/plist-macro) | 0.1.6 | 0.1.6 | 0.1.6 | 0.1.6 | — |
| [poly1305](https://crates.io/crates/poly1305) | 0.8.0 | 0.8.0 | 0.8.0 | 0.9.1 | 0.8.0 受 chacha20poly1305 0.10.1 ^0.8 限制 |
| [powerfmt](https://crates.io/crates/powerfmt) | 0.2.1 | 0.2.1 | 0.2.1 | 0.2.1 | — |
| [ppv-lite86](https://crates.io/crates/ppv-lite86) | 0.2.21 | 0.2.21 | 0.2.21 | 0.2.21 | — |
| [proc-macro2](https://crates.io/crates/proc-macro2) | 1.0.107 | 1.0.113 | 1.0.113 | 1.0.113 | — |
| [quick-xml](https://crates.io/crates/quick-xml) | 0.42.0 | 0.42.0 | 0.42.0 | 0.43.0 | 0.42.0 受 plist 1.11.0 ^0.42.0 限制 |
| [quote](https://crates.io/crates/quote) | 1.0.47 | 1.0.47 | 1.0.47 | 1.0.47 | — |
| [r-efi](https://crates.io/crates/r-efi) | 5.3.0、7.2.0 | 5.3.0、7.2.0 | — | 7.2.0 | 5.3.0 受 getrandom 0.3.4 ^5.1 限制 |
| [rand](https://crates.io/crates/rand) | 0.10.5、0.9.5 | 0.10.5、0.9.5 | 0.10.5、0.9.5 | 0.10.5 | 0.9.5 受 jktcp 0.1.8 ^0.9 限制 |
| [rand_chacha](https://crates.io/crates/rand_chacha) | 0.9.0 | 0.9.0 | 0.9.0 | 0.10.1 | 0.9.0 受 rand 0.9.5 ^0.9.0 限制 |
| [rand_core](https://crates.io/crates/rand_core) | 0.10.1、0.6.4、0.9.5 | 0.10.1、0.6.4、0.9.5 | 0.10.1、0.6.4、0.9.5 | 0.10.1 | 0.6.4 受 crypto-common 0.1.7 ^0.6 限制、0.9.5 受 rand 0.9.5 ^0.9.0 限制 |
| [redox_syscall](https://crates.io/crates/redox_syscall) | 0.5.18 | 0.5.18 | — | 0.10.0 | 0.5.18 受 parking_lot_core 0.9.12 ^0.5 限制 |
| [ring](https://crates.io/crates/ring) | 0.17.14 | 0.17.14 | 0.17.14 | 0.17.14 | — |
| [rsa](https://crates.io/crates/rsa) | 0.10.0 | 0.10.0 | 0.10.0 | 0.10.0 | — |
| [rustc_version](https://crates.io/crates/rustc_version) | 0.4.1 | 0.4.1 | 0.4.1 | 0.4.1 | — |
| [rustls](https://crates.io/crates/rustls) | 0.23.49 | 0.23.49 | 0.23.49 | 0.23.49 | — |
| [rustls-pki-types](https://crates.io/crates/rustls-pki-types) | 1.16.0 | 1.16.0 | 1.16.0 | 1.16.0 | — |
| [rustls-webpki](https://crates.io/crates/rustls-webpki) | 0.103.17 | 0.103.17 | 0.103.17 | 0.103.17 | — |
| [rustversion](https://crates.io/crates/rustversion) | 1.0.23 | 1.0.23 | — | 1.0.23 | — |
| [scopeguard](https://crates.io/crates/scopeguard) | 1.2.0 | 1.2.0 | 1.2.0 | 1.2.0 | — |
| [semver](https://crates.io/crates/semver) | 1.0.28 | 1.0.28 | 1.0.28 | 1.0.28 | — |
| [serde](https://crates.io/crates/serde) | 1.0.230 | 1.0.230 | 1.0.230 | 1.0.230 | — |
| [serde_core](https://crates.io/crates/serde_core) | 1.0.230 | 1.0.230 | 1.0.230 | 1.0.230 | — |
| [serde_derive](https://crates.io/crates/serde_derive) | 1.0.230 | 1.0.230 | 1.0.230 | 1.0.230 | — |
| [serde_json](https://crates.io/crates/serde_json) | 1.0.157 | 1.0.157 | 1.0.157 | 1.0.157 | — |
| [serdect](https://crates.io/crates/serdect) | 0.4.3 | 0.4.3 | — | 0.4.3 | — |
| [sha1](https://crates.io/crates/sha1) | 0.10.7 | 0.10.7 | 0.10.7 | 0.11.0 | 0.10.7 受 idevice 0.1.69 ^0.10 限制 |
| [sha2](https://crates.io/crates/sha2) | 0.10.9、0.11.3 | 0.10.9、0.11.3 | 0.10.9、0.11.3 | 0.11.3 | 0.10.9 受 idevice 0.1.69 ^0.10 限制 |
| [shlex](https://crates.io/crates/shlex) | 2.0.1 | 2.0.1 | 2.0.1 | 2.0.1 | — |
| [signature](https://crates.io/crates/signature) | 3.0.0 | 3.0.0 | 3.0.0 | 3.0.0 | — |
| [siphasher](https://crates.io/crates/siphasher) | 1.0.5 | 1.0.6 | 1.0.6 | 1.0.6 | — |
| [slab](https://crates.io/crates/slab) | 0.4.12 | 0.4.12 | 0.4.12 | 0.4.12 | — |
| [smallvec](https://crates.io/crates/smallvec) | 1.16.6 | 1.16.7 | — | 2.0.0 | 1.16.7 受 parking_lot_core 0.9.12 ^1.6.1 限制 |
| [socket-pktinfo](https://crates.io/crates/socket-pktinfo) | 0.3.2 | 0.4.3 | 0.4.3 | 0.4.3 | — |
| [socket2](https://crates.io/crates/socket2) | 0.6.7 | 0.6.7 | 0.6.7 | 0.6.7 | — |
| [spin](https://crates.io/crates/spin) | 0.9.9 | 0.9.9 | 0.9.9 | 0.12.3 | 0.9.9 受 flume 0.12.0 ^0.9.8 限制 |
| [spki](https://crates.io/crates/spki) | 0.8.1 | 0.8.1 | 0.8.1 | 0.8.1 | — |
| [subtle](https://crates.io/crates/subtle) | 2.6.1 | 2.6.1 | 2.6.1 | 2.6.1 | — |
| [syn](https://crates.io/crates/syn) | 2.0.119、3.0.10 | 2.0.119、3.0.12 | 2.0.119、3.0.12 | 3.0.12 | 2.0.119 受 async-stream-impl 0.3.6 ^2.0.2 限制 |
| [thiserror](https://crates.io/crates/thiserror) | 2.0.21 | 2.0.27 | 2.0.27 | 2.0.27 | — |
| [thiserror-impl](https://crates.io/crates/thiserror-impl) | 2.0.21 | 2.0.27 | 2.0.27 | 2.0.27 | — |
| [time](https://crates.io/crates/time) | 0.3.55 | 0.3.55 | 0.3.55 | 0.3.55 | — |
| [time-core](https://crates.io/crates/time-core) | 0.1.9 | 0.1.9 | 0.1.9 | 0.1.9 | — |
| [time-macros](https://crates.io/crates/time-macros) | 0.2.32 | 0.2.32 | — | 0.2.32 | — |
| [tokio](https://crates.io/crates/tokio) | 1.54.2 | 1.55.1 | 1.55.1 | 1.55.1 | — |
| [tokio-macros](https://crates.io/crates/tokio-macros) | 2.7.2 | 2.7.2 | 2.7.2 | 2.7.2 | — |
| [tokio-rustls](https://crates.io/crates/tokio-rustls) | 0.26.6 | 0.26.6 | 0.26.6 | 0.26.6 | — |
| [tracing](https://crates.io/crates/tracing) | 0.1.45 | 0.1.45 | 0.1.45 | 0.1.45 | — |
| [tracing-attributes](https://crates.io/crates/tracing-attributes) | 0.1.32 | 0.1.32 | 0.1.32 | 0.1.32 | — |
| [tracing-core](https://crates.io/crates/tracing-core) | 0.1.37 | 0.1.37 | 0.1.37 | 0.1.37 | — |
| [typenum](https://crates.io/crates/typenum) | 1.20.1 | 1.20.1 | 1.20.1 | 1.20.1 | — |
| [unicode-ident](https://crates.io/crates/unicode-ident) | 1.0.27 | 1.0.27 | 1.0.27 | 1.0.27 | — |
| [universal-hash](https://crates.io/crates/universal-hash) | 0.5.1 | 0.5.1 | 0.5.1 | 0.6.1 | 0.5.1 受 poly1305 0.8.0 ^0.5 限制 |
| [untrusted](https://crates.io/crates/untrusted) | 0.9.0 | 0.9.0 | 0.9.0 | 0.9.0 | — |
| [uuid](https://crates.io/crates/uuid) | 1.29.3 | 1.30.0 | 1.30.0 | 1.30.0 | — |
| [uuid-rng-internal](https://crates.io/crates/uuid-rng-internal) | — | 1.30.0 | — | 1.30.0 | 仅 WebAssembly |
| [version_check](https://crates.io/crates/version_check) | 0.9.5 | 0.9.5 | 0.9.5 | 0.9.5 | — |
| [wasi](https://crates.io/crates/wasi) | 0.11.1+wasi-snapshot-preview1 | 0.11.1+wasi-snapshot-preview1 | — | 0.14.7+wasi-0.2.4 | 0.11.1+wasi-snapshot-preview1 受 getrandom 0.2.17 ^0.11 限制 |
| [wasip2](https://crates.io/crates/wasip2) | 1.0.4+wasi-0.2.12 | 1.0.4+wasi-0.2.12 | — | 2.0.2+wasi-0.2.12 | 1.0.4+wasi-0.2.12 受 getrandom 0.3.4 ^1 限制 |
| [wasm-bindgen](https://crates.io/crates/wasm-bindgen) | 0.2.130 | 0.2.131 | — | 0.2.131 | — |
| [wasm-bindgen-futures](https://crates.io/crates/wasm-bindgen-futures) | 0.4.80 | 0.4.81 | — | 0.4.81 | — |
| [wasm-bindgen-macro](https://crates.io/crates/wasm-bindgen-macro) | 0.2.130 | 0.2.131 | — | 0.2.131 | — |
| [wasm-bindgen-macro-support](https://crates.io/crates/wasm-bindgen-macro-support) | 0.2.130 | 0.2.131 | — | 0.2.131 | — |
| [wasm-bindgen-shared](https://crates.io/crates/wasm-bindgen-shared) | 0.2.130 | 0.2.131 | — | 0.2.131 | — |
| [wasmtimer](https://crates.io/crates/wasmtimer) | 0.4.6 | 0.4.6 | — | 0.4.6 | — |
| [windows-link](https://crates.io/crates/windows-link) | 0.2.1 | 0.101.0、0.2.1 | — | 0.101.0 | 0.2.1 受 parking_lot_core 0.9.12 ^0.2.0 限制 |
| [windows-sys](https://crates.io/crates/windows-sys) | 0.52.0、0.59.0、0.60.2、0.61.2 | 0.52.0、0.61.2 | — | 0.101.0 | 0.52.0 受 ring 0.17.14 ^0.52 限制、0.61.2 受 if-addrs 0.15.0 ^0.61.2 限制 |
| [windows-targets](https://crates.io/crates/windows-targets) | 0.52.6、0.53.5 | 0.52.6 | — | 0.53.5 | 0.52.6 受 windows-sys 0.52.0 ^0.52.0 限制 |
| [windows_aarch64_gnullvm](https://crates.io/crates/windows_aarch64_gnullvm) | 0.52.6、0.53.1 | 0.52.6 | — | 0.53.1 | 0.52.6 受 windows-targets 0.52.6 ^0.52.6 限制 |
| [windows_aarch64_msvc](https://crates.io/crates/windows_aarch64_msvc) | 0.52.6、0.53.1 | 0.52.6 | — | 0.53.1 | 0.52.6 受 windows-targets 0.52.6 ^0.52.6 限制 |
| [windows_i686_gnu](https://crates.io/crates/windows_i686_gnu) | 0.52.6、0.53.1 | 0.52.6 | — | 0.53.1 | 0.52.6 受 windows-targets 0.52.6 ^0.52.6 限制 |
| [windows_i686_gnullvm](https://crates.io/crates/windows_i686_gnullvm) | 0.52.6、0.53.1 | 0.52.6 | — | 0.53.1 | 0.52.6 受 windows-targets 0.52.6 ^0.52.6 限制 |
| [windows_i686_msvc](https://crates.io/crates/windows_i686_msvc) | 0.52.6、0.53.1 | 0.52.6 | — | 0.53.1 | 0.52.6 受 windows-targets 0.52.6 ^0.52.6 限制 |
| [windows_x86_64_gnu](https://crates.io/crates/windows_x86_64_gnu) | 0.52.6、0.53.1 | 0.52.6 | — | 0.53.1 | 0.52.6 受 windows-targets 0.52.6 ^0.52.6 限制 |
| [windows_x86_64_gnullvm](https://crates.io/crates/windows_x86_64_gnullvm) | 0.52.6、0.53.1 | 0.52.6 | — | 0.53.1 | 0.52.6 受 windows-targets 0.52.6 ^0.52.6 限制 |
| [windows_x86_64_msvc](https://crates.io/crates/windows_x86_64_msvc) | 0.52.6、0.53.1 | 0.52.6 | — | 0.53.1 | 0.52.6 受 windows-targets 0.52.6 ^0.52.6 限制 |
| [wit-bindgen](https://crates.io/crates/wit-bindgen) | 0.57.1 | 0.57.1 | — | 0.64.1 | 0.57.1 受 wasip2 1.0.4+wasi-0.2.12 ^0.57.1 限制 |
| [x25519-dalek](https://crates.io/crates/x25519-dalek) | 3.0.0 | 3.0.0 | 3.0.0 | 3.0.0 | — |
| [zerocopy](https://crates.io/crates/zerocopy) | 0.8.66 | 0.8.66 | 0.8.66 | 0.8.66 | — |
| [zerocopy-derive](https://crates.io/crates/zerocopy-derive) | 0.8.66 | 0.8.66 | — | 0.8.66 | — |
| [zeroize](https://crates.io/crates/zeroize) | 1.9.2 | 1.9.2 | 1.9.2 | 1.9.2 | — |
| [zmij](https://crates.io/crates/zmij) | 1.0.23 | 1.0.23 | 1.0.23 | 1.0.23 | — |

## Voice Record 的 15 个补装候选

系统已装且兼容的库继续复用。下表按 CPython 3.13、glibc 2.41 和 PyPI 公布的 wheel 标签核对，
含通用 wheel 与 abi3。未见匹配文件时禁止现场编译。用户空间架构、依赖闭包、系统保护和实际加载需要分别复检。

| 分发包 | 原厂配方 | 旧 ZIP 候选 | 旧源码候选 | 新候选 | armhf | arm64 |
| --- | --- | --- | --- | --- | --- | --- |
| audioop-lts | 未列 | 0.2.1 | 0.2.1 | 0.3.1 | 未见 | 有 |
| av | 17.1.0 | 17.1.0 | 18.1.1 | 19.1.0 | 有 | 有 |
| aiortc | 1.15.0 | 1.15.0 | 1.18.0 | 1.18.0 | 有 | 有 |
| tornado | 未列 | 6.4.2 | 6.6.2 | 6.6.2 | 未见 | 有 |
| cryptography | 49.0.0 | 49.0.0 | 51.0.1 | 51.0.1 | 有 | 有 |
| aioice | 0.10.2 | 0.10.2 | 0.15.1 | 0.15.1 | 有 | 有 |
| cffi | 2.0.0 | 2.0.0 | 2.1.1 | 2.1.1 | 未见 | 有 |
| dnspython | 2.8.0 | 2.8.0 | 2.9.2 | 2.9.2 | 有 | 有 |
| ifaddr | 0.2.0 | 0.2.0 | 0.2.0 | 0.2.0 | 有 | 有 |
| google-crc32c | 1.8.0 | 1.8.0 | 1.9.1 | 1.9.1 | 未见 | 有 |
| pycparser | 2.23 | 2.23 | 3.12 | 3.12 | 有 | 有 |
| pyee | 13.0.1 | 13.0.1 | 13.0.1 | 16.1.2 | 有 | 有 |
| pylibsrtp | 1.0.0 | 1.0.0 | 1.2.0 | 1.2.0 | 未见 | 有 |
| pyopenssl | 26.3.0 | 26.3.0 | 26.5.1 | 26.5.1 | 有 | 有 |
| typing-extensions | 4.15.0 | 4.15.0 | 4.16.0 | 4.16.0 | 有 | 有 |

## 系统共享包

共 50 个工程声明包和 13 个关联包。以 Debian 13 Trixie 的 [main](https://deb.debian.org/debian/dists/trixie/main/)、
[updates](https://deb.debian.org/debian/dists/trixie-updates/main/) 和
[security](https://deb.debian.org/debian-security/dists/trixie-security/main/) 公开索引作参考。
两种架构的 6 个索引均比对 InRelease 标明的大小与摘要，按 Debian 版本顺序取三处最高版本。
未读取设备安装记录、固件私有源和优先级。ca-certificates 使用日期型版本，表中保留官方版本页链接。

| 系统包 | 适用范围 | armhf | arm64 |
| --- | --- | --- | --- |
| [adb](https://packages.debian.org/trixie/adb) | Monitor | 1:34.0.5-12 | 1:34.0.5-12 |
| [alsa-utils](https://packages.debian.org/trixie/alsa-utils) | Pet | 1.2.14-1 | 1.2.14-1 |
| [bash](https://packages.debian.org/trixie/bash) | 全部 | 5.2.37-2+b10 | 5.2.37-2+b10 |
| [ca-certificates](https://packages.debian.org/trixie/ca-certificates) | 全部 | 见版本页 | 见版本页 |
| [curl](https://packages.debian.org/trixie/curl) | Clash | 8.14.1-2+deb13u7 | 8.14.1-2+deb13u7 |
| [fastfetch](https://packages.debian.org/trixie/fastfetch) | Monitor | 2.40.4+dfsg-1 | 2.40.4+dfsg-1 |
| [iproute2](https://packages.debian.org/trixie/iproute2) | 全部 | 6.15.0-1 | 6.15.0-1 |
| [iptables](https://packages.debian.org/trixie/iptables) | Clash | 1.8.11-2 | 1.8.11-2 |
| [jq](https://packages.debian.org/trixie/jq) | Clash | 1.7.1-6+deb13u4 | 1.7.1-6+deb13u4 |
| [libasound2t64](https://packages.debian.org/trixie/libasound2t64) | Pet | 1.2.14-1+deb13u1 | 1.2.14-1+deb13u1 |
| [libavcodec61](https://packages.debian.org/trixie/libavcodec61) | Voice Record | 7:7.1.6-0+deb13u1 | 7:7.1.6-0+deb13u1 |
| [libavfilter10](https://packages.debian.org/trixie/libavfilter10) | Voice Record | 7:7.1.6-0+deb13u1 | 7:7.1.6-0+deb13u1 |
| [libavformat61](https://packages.debian.org/trixie/libavformat61) | Voice Record | 7:7.1.6-0+deb13u1 | 7:7.1.6-0+deb13u1 |
| [libavutil59](https://packages.debian.org/trixie/libavutil59) | Voice Record | 7:7.1.6-0+deb13u1 | 7:7.1.6-0+deb13u1 |
| [libcurl4t64](https://packages.debian.org/trixie/libcurl4t64) | Clash | 8.14.1-2+deb13u7 | 8.14.1-2+deb13u7 |
| [libffi8](https://packages.debian.org/trixie/libffi8) | Voice Record | 3.4.8-2 | 3.4.8-2 |
| [libfreetype6](https://packages.debian.org/trixie/libfreetype6) | Clash | 2.13.3+dfsg-1+deb13u2 | 2.13.3+dfsg-1+deb13u2 |
| [libsqlite3-0](https://packages.debian.org/trixie/libsqlite3-0) | 全部 | 3.46.1-7+deb13u2 | 3.46.1-7+deb13u2 |
| [libsrtp2-1](https://packages.debian.org/trixie/libsrtp2-1) | Voice Record | 2.7.0-3 | 2.7.0-3 |
| [libssl3t64](https://packages.debian.org/trixie/libssl3t64) | 全部 | 3.5.10-1~deb13u1 | 3.5.10-1~deb13u1 |
| [libswresample5](https://packages.debian.org/trixie/libswresample5) | Voice Record | 7:7.1.6-0+deb13u1 | 7:7.1.6-0+deb13u1 |
| [libzstd1](https://packages.debian.org/trixie/libzstd1) | Monitor | 1.5.7+dfsg-1+deb13u1 | 1.5.7+dfsg-1+deb13u1 |
| [openssh-client](https://packages.debian.org/trixie/openssh-client) | Monitor | 1:10.0p1-7+deb13u4 | 1:10.0p1-7+deb13u4 |
| [python3](https://packages.debian.org/trixie/python3) | 全部 | 3.13.5-1 | 3.13.5-1 |
| [python3-aioice](https://packages.debian.org/trixie/python3-aioice) | Voice Record | 0.10.1-1 | 0.10.1-1 |
| [python3-aiortc](https://packages.debian.org/trixie/python3-aiortc) | Voice Record | 1.11.0-1 | 1.11.0-1 |
| [python3-audioop-lts](https://packages.debian.org/trixie/python3-audioop-lts) | Voice Record | 0.2.1-3 | 0.2.1-3 |
| [python3-av](https://packages.debian.org/trixie/python3-av) | Voice Record | 14.2.0-1 | 14.2.0-1 |
| [python3-cffi](https://packages.debian.org/trixie/python3-cffi) | Voice Record | 1.17.1-3 | 1.17.1-3 |
| [python3-cryptography](https://packages.debian.org/trixie/python3-cryptography) | 全部 | 43.0.0-3+deb13u1 | 43.0.0-3+deb13u1 |
| [python3-dnspython](https://packages.debian.org/trixie/python3-dnspython) | Voice Record | 2.7.0-1+deb13u1 | 2.7.0-1+deb13u1 |
| [python3-freetype](https://packages.debian.org/trixie/python3-freetype) | Clash | 2.5.1-1 | 2.5.1-1 |
| [python3-google-crc32c](https://deb.debian.org/debian/dists/trixie/main/binary-armhf/) | Voice Record | — | — |
| [python3-ifaddr](https://packages.debian.org/trixie/python3-ifaddr) | Voice Record | 0.2.0-2 | 0.2.0-2 |
| [python3-ijson](https://packages.debian.org/trixie/python3-ijson) | Clash | 3.4.0-1 | 3.4.0-1 |
| [python3-openssl](https://packages.debian.org/trixie/python3-openssl) | Voice Record | 25.0.0-1+deb13u1 | 25.0.0-1+deb13u1 |
| [python3-orjson](https://packages.debian.org/trixie/python3-orjson) | Clash、Monitor | 3.10.7-2+b1 | 3.10.7-2+b1 |
| [python3-prometheus-client](https://packages.debian.org/trixie/python3-prometheus-client) | Monitor | 0.21.1+ds1-1 | 0.21.1+ds1-1 |
| [python3-psutil](https://packages.debian.org/trixie/python3-psutil) | Monitor | 7.0.0-2 | 7.0.0-2 |
| [python3-pycparser](https://packages.debian.org/trixie/python3-pycparser) | Voice Record | 2.22-2 | 2.22-2 |
| [python3-pycurl](https://packages.debian.org/trixie/python3-pycurl) | Clash | 7.45.6-1 | 7.45.6-1 |
| [python3-pyee](https://packages.debian.org/trixie/python3-pyee) | Voice Record | 13.0.0-1 | 13.0.0-1 |
| [python3-pylibsrtp](https://packages.debian.org/trixie/python3-pylibsrtp) | Voice Record | 0.12.0-1 | 0.12.0-1 |
| [python3-tornado](https://packages.debian.org/trixie/python3-tornado) | 全部 | 6.4.2-3+deb13u2 | 6.4.2-3+deb13u2 |
| [python3-typing-extensions](https://packages.debian.org/trixie/python3-typing-extensions) | Voice Record | 4.13.2-1 | 4.13.2-1 |
| [python3-uvloop](https://packages.debian.org/trixie/python3-uvloop) | Clash | 0.21.0+ds1-3 | 0.21.0+ds1-3 |
| [python3-yaml](https://packages.debian.org/trixie/python3-yaml) | Clash | 6.0.2-1+b2 | 6.0.2-1+b2 |
| [python3-zstandard](https://packages.debian.org/trixie/python3-zstandard) | Monitor | 0.23.0-4 | 0.23.0-4 |
| [systemd](https://packages.debian.org/trixie/systemd) | 全部 | 257.13-1~deb13u1 | 257.13-1~deb13u1 |
| [wpasupplicant](https://packages.debian.org/trixie/wpasupplicant) | Clash | 2:2.10-24+deb13u2 | 2:2.10-24+deb13u2 |
| [apt](https://packages.debian.org/trixie/apt) | 补充 · 补装 | 3.0.4 | 3.0.4 |
| [coreutils](https://packages.debian.org/trixie/coreutils) | 补充 · 脚本工具 | 9.7-3 | 9.7-3 |
| [dash](https://packages.debian.org/trixie/dash) | 补充 · 系统脚本 | 0.5.12-12 | 0.5.12-12 |
| [dpkg](https://packages.debian.org/trixie/dpkg) | 补充 · 包数据库 | 1.22.22 | 1.22.22 |
| [libc6](https://packages.debian.org/trixie/libc6) | 补充 · 基础 ABI | 2.41-12+deb13u6 | 2.41-12+deb13u6 |
| [libcurl3t64-gnutls](https://packages.debian.org/trixie/libcurl3t64-gnutls) | 补充 · PycURL 配套 | 8.14.1-2+deb13u7 | 8.14.1-2+deb13u7 |
| [libjq1](https://packages.debian.org/trixie/libjq1) | 补充 · Clash 的 jq | 1.7.1-6+deb13u4 | 1.7.1-6+deb13u4 |
| [python3-cffi-backend](https://packages.debian.org/trixie/python3-cffi-backend) | 补充 · CFFI 配套 | 1.17.1-3 | 1.17.1-3 |
| [python3-crc32c](https://packages.debian.org/trixie/python3-crc32c) | 补充 · Debian aiortc 配套 | 2.7.1-1 | 2.7.1-1 |
| [python3-jq](https://packages.debian.org/trixie/python3-jq) | 补充 · Clash 可复用绑定 | 1.8.0+dfsg-2 | 1.8.0+dfsg-2 |
| [python3-pip](https://packages.debian.org/trixie/python3-pip) | 补充 · Voice Record 可选补装 | 25.1.1+dfsg-1 | 25.1.1+dfsg-1 |
| [python3.13](https://packages.debian.org/trixie/python3.13) | 补充 · 解释器 | 3.13.5-2+deb13u5 | 3.13.5-2+deb13u5 |
| [util-linux](https://packages.debian.org/trixie/util-linux) | 补充 · 挂载检查 | 2.41.5-0+deb13u1 | 2.41.5-0+deb13u1 |

未在两种架构找到 python3-google-crc32c。[Debian 的 aiortc](https://packages.debian.org/trixie/python3-aiortc)
使用 python3-crc32c。不能按名称假定它提供 google_crc32c，须按安装来源验证导入和 RTC 行为。
