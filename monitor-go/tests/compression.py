"""In-memory compression comparison. Run on Linux, separately from capture."""

import ctypes as c

P, I, V, N, S, B, U, L = (
    c.c_void_p,
    c.c_int,
    None,
    c.c_size_t,
    c.c_ssize_t,
    c.c_char_p,
    c.c_uint,
    c.c_int64,
)
lib = c.CDLL("libarchive.so.13")


def af(name, ret, *args):
    f = getattr(lib, "archive_" + name)
    f.restype = ret
    f.argtypes = list(args)
    return f


wnew = af("write_new", P)
w7 = af("write_set_format_7zip", I, P)
wopt = af("write_set_options", I, P, B)
wblock = af("write_set_bytes_per_block", I, P, I)
wlast = af("write_set_bytes_in_last_block", I, P, I)
wopen = af("write_open_memory", I, P, P, N, c.POINTER(N))
wheader = af("write_header", I, P, P)
wdata = af("write_data", S, P, P, N)
wclose = af("write_close", I, P)
wfree = af("write_free", I, P)
enew = af("entry_new", P)
ename = af("entry_set_pathname", V, P, B)
esize = af("entry_set_size", V, P, L)
esizeget = af("entry_size", L, P)
emode = af("entry_set_mode", V, P, U)
efree = af("entry_free", V, P)
rnew = af("read_new", P)
r7 = af("read_support_format_7zip", I, P)
ropen = af("read_open_memory", I, P, P, N)
rnext = af("read_next_header", I, P, c.POINTER(P))
rdata = af("read_data", S, P, P, N)
rfree = af("read_free", I, P)
errmsg = af("error_string", B, P)


def must(a, val):
    if val != 0:
        raise ValueError((val, errmsg(a)))


def seven_pack(b, level):
    a = wnew()
    e = enew()
    try:
        written = N(0)
        limit = len(b) + len(b) // 8 + 4096
        out = c.create_string_buffer(limit)
        must(a, w7(a))
        must(
            a,
            wopt(
                a,
                (
                    f"7zip:compression=lzma2,7zip:compression-level={level}"
                ).encode(),
            ),
        )
        must(a, wblock(a, 0))
        must(a, wlast(a, 1))
        must(a, wopen(a, out, len(out), c.byref(written)))
        ename(e, b"data.jsonl")
        emode(e, 0o100600)
        esize(e, len(b))
        must(a, wheader(a, e))
        if wdata(a, b, len(b)) != len(b):
            raise ValueError(errmsg(a))
        must(a, wclose(a))
        return out[: written.value]
    finally:
        efree(e)
        wfree(a)


def seven_open(b):
    assert b.startswith(b"7z\xbc\xaf\x27\x1c")
    a = rnew()
    e = P()
    try:
        must(a, r7(a))
        must(a, ropen(a, b, len(b)))
        must(a, rnext(a, c.byref(e)))
        n = esizeget(e)
        out = c.create_string_buffer(n)
        assert rdata(a, out, n) == n, errmsg(a)
        assert rnext(a, c.byref(e)) == 1
        return out.raw
    finally:
        rfree(a)


import bz2
import gc
import gzip
import hashlib
import io
import json
import lzma
import os
import random
import resource
import statistics
import time
import zipfile

import lz4.frame as lz4
import zstandard as zs

brenc = c.CDLL("libbrotlienc.so.1")
brdec = c.CDLL("libbrotlidec.so.1")
brsize = brenc.BrotliEncoderMaxCompressedSize
brsize.restype = N
brsize.argtypes = [N]
brc = brenc.BrotliEncoderCompress
brc.restype = I
brc.argtypes = [I, I, I, N, P, c.POINTER(N), P]
brd = brdec.BrotliDecoderDecompress
brd.restype = I
brd.argtypes = [N, P, c.POINTER(N), P]


def brpack(raw, n):
    size = N(brsize(len(raw)))
    out = c.create_string_buffer(size.value)
    assert brc(n, 20, 0, len(raw), raw, c.byref(size), out)
    return out[: size.value]


def bropen(b, expected):
    size = N(expected)
    out = c.create_string_buffer(expected)
    assert brd(len(b), b, c.byref(size), out) == 1 and size.value == expected
    return out.raw


def zip_pack(b, n):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        info = zipfile.ZipInfo("data.jsonl")
        z.writestr(info, b, compress_type=zipfile.ZIP_DEFLATED, compresslevel=n)
    return out.getvalue()


def zip_open(b):
    with zipfile.ZipFile(io.BytesIO(b)) as f:
        return f.read("data.jsonl")


def codecs(key):
    method, level = key.split(":")
    n = int(level)
    if method == "zst":
        enc = zs.ZstdCompressor(level=n, write_checksum=True)
        dec = zs.ZstdDecompressor()
        return enc.compress, lambda b, _: dec.decompress(b)
    if method == "lz4":
        return lambda b: lz4.compress(
            b, compression_level=n, content_checksum=True
        ), lambda b, _: lz4.decompress(b)
    if method == "gz":
        return lambda b: gzip.compress(
            b, compresslevel=n, mtime=0
        ), lambda b, _: gzip.decompress(b)
    if method == "zip":
        return lambda b: zip_pack(b, n), lambda b, _: zip_open(b)
    if method == "xz":
        return lambda b: lzma.compress(
            b, format=lzma.FORMAT_XZ, preset=n
        ), lambda b, _: lzma.decompress(b)
    if method == "7z":
        return lambda b: seven_pack(b, n), lambda b, _: seven_open(b)
    if method == "bz2":
        return lambda b: bz2.compress(
            b, compresslevel=n
        ), lambda b, _: bz2.decompress(b)
    if method == "br":
        return lambda b: brpack(b, n), bropen
    raise ValueError(key)


def data():
    rng = random.Random(24)
    for m in range(120):
        raw = []
        for t in range(5 * m, 5 * m + 5):
            for d in range(15):
                at = t * 1000 + min(d, 4) * 200
                device = max(0, d - 4)
                raw.append(
                    [
                        at,
                        device,
                        [rng.randint(0, 10000) for i in range(16)]
                        + [
                            rng.randrange(1 << 30) + (at << 10)
                            for i in range(8)
                        ]
                        + [rng.randrange(32, 75) for i in range(8)]
                        + [2000 + (i % 3) for i in range(8)]
                        + [None] * 8,
                    ]
                )
        yield b"".join(
            json.dumps(r, separators=(",", ":")).encode() + b"\n" for r in raw
        )


def mem():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss


def trial(key, parts, rounds):
    before = mem()
    pack, unpack = codecs(key)
    encs = []
    decs = []
    lengths = []
    check = 0
    timer = time.process_time_ns
    for idx in range(rounds):
        e = d = nb = 0
        for part in parts:
            t = timer()
            encoded = pack(part)
            end = timer()
            e += end - t
            nb += len(encoded)
            t = timer()
            recovered = unpack(encoded, len(part))
            d += timer() - t
            assert part == recovered, (idx, key)
            check += 1
            del encoded, recovered
        encs.append(e / 1e6)
        decs.append(d / 1e6)
        lengths.append(nb)
    peak = mem()
    assert min(lengths) == max(lengths)
    print(
        key,
        len(parts),
        lengths[0],
        round(100 * lengths[0] / sum(map(len, parts)), 2),
        round(statistics.median(encs), 3),
        round(statistics.median(decs), 3),
        round((peak - before) / 1024, 2),
        round(peak / 1024, 2),
        check,
        flush=True,
    )


def run(parts, methods, rounds):
    print(
        "Input",
        sum(map(len, parts)),
        len(parts),
        hashlib.sha256(b"".join(parts)).hexdigest(),
        "rounds",
        rounds,
        flush=True,
    )
    print(
        "method chunks bytes pct encodeCPUms decodeCPUms deltaPeakMiB peakMiB checked",
        flush=True,
    )
    for key in methods:
        gc.collect()
        pid = os.fork()
        if pid == 0:
            try:
                trial(key, parts, rounds)
            except BaseException as e:  # noqa: BLE001 - propagate worker failures via exit status
                print("Error", key, repr(e), flush=True)
                os._exit(1)
            os._exit(0)
        if os.waitpid(pid, 0)[1]:
            raise RuntimeError("failed: " + key)


methods = [
    "zst:1",
    "zst:3",
    "zst:6",
    "lz4:0",
    "lz4:3",
    "gz:1",
    "gz:6",
    "zip:1",
    "zip:6",
    "xz:0",
    "xz:1",
    "xz:6",
    "7z:1",
    "7z:6",
    "bz2:1",
    "br:1",
    "br:4",
]


def mixeddata():
    rng = random.Random(37)
    for n, block in enumerate(data()):
        if n % 6:
            yield block
            continue
        snapshots = []
        for d in range(11):
            snapshots.append(
                json.dumps(
                    [
                        n * 5000,
                        d,
                        "processes",
                        [
                            [
                                100 + i,
                                f"proc{i % 49:03d}",
                                i * 120,
                                rng.randrange(10001),
                                rng.randrange(2**24),
                                rng.randrange(1, 18),
                                (n + 2) * (i + 2) * 4096,
                                (n + 1) * (i + 2) * 8192,
                            ]
                            for i in range(150)
                        ],
                    ],
                    separators=(",", ":"),
                ).encode()
                + b"\n"
            )
        yield block + b"".join(snapshots)


if __name__ == "__main__":
    parts = list(data())
    assert sum(map(len, parts)) == 2500691
    methods.extend(["zst:9", "bz2:9"])
    run(parts, methods, 5)
    run([b"".join(parts)], methods, 5)
    run(list(mixeddata()), [m for m in methods if m != "lz4:3"], 5)
