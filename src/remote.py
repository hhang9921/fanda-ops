import base64, hashlib, socket, socketserver, select, threading, time, os, sys, ctypes, posixpath
from pathlib import Path
from contextlib import contextmanager
from store import uid


class HostCheck(Exception):
    def __init__(self, addr, fp):
        self.addr = addr
        self.fp = fp
        super().__init__(addr + "\n" + fp)


def connect_ssh(p, secret, store):
    import paramiko

    addr = f"{p['host']}:{p['port']}"
    sock = socket.create_connection((p["host"], p["port"]), timeout=10)
    t = paramiko.Transport(sock)
    try:
        t.auth_timeout = 15
        t.start_client(timeout=12)
        key = t.get_remote_server_key()
        fp = (
            key.get_name()
            + " SHA256:"
            + base64.b64encode(hashlib.sha256(key.asbytes()).digest())
            .decode()
            .rstrip("=")
        )
        known = store.get("hosts", addr)
        if known is None:
            raise HostCheck(addr, fp)
        if known != fp:
            raise ValueError("主机指纹变化，已中断。请核实后在安全设置中移除旧记录。")
        auth = p.get("auth", "密码")
        if auth == "密码":
            if not secret:
                raise ValueError("请输入密码")
            t.auth_password(p["user"], secret, fallback=False)
        elif auth == "SSH 密钥":
            k = paramiko.PKey.from_path(
                Path(p["key"]).expanduser(),
                passphrase=secret.encode() if secret else None,
            )
            t.auth_publickey(p["user"], k)
        else:
            agent = paramiko.Agent()
            try:
                keys = agent.get_keys()
                if not keys:
                    raise ValueError("SSH Agent 无可用身份")
                t.auth_publickey(p["user"], keys[0])
            finally:
                agent.close()
        if not t.is_authenticated():
            raise ValueError("认证未完成")
        t.set_keepalive(25)
        return t
    except Exception:
        t.close()
        raise


class Tunnel:
    def __init__(self, t, profile):
        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                with t.open_channel(
                    "direct-tcpip",
                    (profile["host"], profile["port"]),
                    self.client_address,
                    timeout=10,
                ) as channel:
                    while True:
                        for s in select.select([channel, self.request], [], [], 5)[0]:
                            data = s.recv(65536)
                            if not data:
                                return
                            (self.request if s is channel else channel).sendall(data)
                        if channel.closed:
                            return

        self.s = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
        self.s.daemon_threads = True
        self.port = self.s.server_address[1]
        threading.Thread(target=self.s.serve_forever, args=(0.1,), daemon=True).start()

    def close(self):
        self.s.shutdown()
        self.s.server_close()


def lib():
    filename = {"darwin": "libjl.dylib", "win32": "jl.dll"}.get(
        sys.platform, "libjl.so"
    )
    c = ctypes.CDLL(str(Path(__file__).with_name(filename)))
    c.cpu_usage.restype = c.byte_rate.restype = ctypes.c_double
    c.byte_rate.argtypes = [ctypes.c_uint64, ctypes.c_uint64, ctypes.c_double]
    return c


def metrics(data, last, now):
    a = data.strip().split("@@@")
    cpu = tuple(map(int, a[0].split()[1:9]))
    mem = {x.split(":")[0]: int(x.split()[1]) for x in a[1].strip().splitlines()}
    net = [
        x.split(":")[1].split()
        for x in a[2].splitlines()
        if ":" in x and x.split(":")[0].strip() != "lo"
    ]
    rx, tx = [sum(int(row[i]) for row in net) for i in (0, 8)]
    c = lib()
    arr = ctypes.c_uint64 * 8

    def rate(old, v):
        n = c.byte_rate(old, v, now - last[0])
        return "—" if n < 0 else f"{n/1024:.1f} KiB/s"

    pc = c.cpu_usage(arr(*last[1]), arr(*cpu)) if last else -1
    result = {
        "CPU": None if pc < 0 else round(pc),
        "内存": round(100 * (1 - mem["MemAvailable"] / mem["MemTotal"])),
        "交换": (
            round(100 * (1 - mem["SwapFree"] / mem["SwapTotal"]))
            if mem.get("SwapTotal")
            else 0
        ),
        "net": (
            ("↑ " + rate(last[3], tx) + "  ↓ " + rate(last[2], rx))
            if last
            else "采样中"
        ),
        "uptime": str(int(float(a[3].strip().split()[0]) / 3600)) + " 小时",
        "load": "  ".join(a[4].split()[:3]),
    }
    return (now, cpu, rx, tx), result


def command(t, cmd):
    with t.open_session(timeout=6) as ch:
        ch.settimeout(8)
        ch.set_combine_stderr(True)
        ch.exec_command(cmd)
        return ch.makefile("rb").read(128 * 1024).decode(errors="replace")


def sample(t, prev):
    out = command(
        t,
        "head -1 /proc/stat; echo @@@; cat /proc/meminfo; echo @@@; cat /proc/net/dev; echo @@@; cat /proc/uptime; echo @@@; cat /proc/loadavg",
    )
    return metrics(out, prev, time.monotonic())


def readfile(s, path):
    with s.open(path, "rb") as f:
        data = f.read(4 * 1024 * 1024 + 1)
        if len(data) > 4 * 1024 * 1024 or b"\0" in data:
            raise ValueError("大文件或二进制内容，请下载后查看")
        return data.decode("utf-8"), hashlib.sha256(data).digest()


def savefile(s, path, text, version):
    tmp = path + ".jl-" + uid()
    try:
        if readfile(s, path)[1] != version:
            raise ValueError("远程版本已变更，请另存草稿后重新加载")
        mode = s.stat(path).st_mode & 0o777
        with s.open(tmp, "wx") as f:
            s.chmod(tmp, 0o600)
            f.write(text.encode())
        s.chmod(tmp, mode)
        if readfile(s, path)[1] != version:
            raise ValueError("保存冲突，远程文件已更改")
        s.posix_rename(tmp, path)
        return hashlib.sha256(text.encode()).digest()
    finally:
        try:
            s.remove(tmp)
        except OSError:
            pass
