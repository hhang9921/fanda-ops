import asyncssh, asyncio, threading, pytest
from store import Store
from remote import *


class Server(asyncssh.SSHServer):
    def begin_auth(self, username):
        return True

    def password_auth_supported(self):
        return True

    def validate_password(self, user, password):
        return user == "tester" and password == " space "

    def public_key_auth_supported(self):
        return True

    def validate_public_key(self, user, key):
        return key == self.testkey

    def connection_requested(self, dh, dp, oh, op):
        return dh == "127.0.0.1" and str(dp) in [
            os.getenv(k) for k in ("JL_MY", "JL_PG", "JL_RD")
        ]


async def echo(p):
    if p.command:
        from terminal import SHELL_PROBE, SHELL_START

        if p.command == SHELL_PROBE:
            p.stdout.write("JL_LINUX\n")
            p.exit(0)
            return
        assert p.command == SHELL_START
        p.stdout.write("\x1eJL:42\x1f")
    p.stdout.write("欢迎\n")
    while True:
        try:
            line = await p.stdin.readline()
            if line.strip().startswith("cd "):
                target = p.cwd_root / line.strip()[3:].lstrip("/")
                if target.is_dir():
                    link = p.cwd_root / "proc/42/cwd"
                    link.unlink()
                    link.symlink_to(target)
                p.stdout.write("ready\n")
                continue
            p.stdout.write(line)
            break
        except asyncssh.TerminalSizeChanged:
            continue
    p.exit(0)


@pytest.fixture
def localhost(tmp_path):
    loop = asyncio.new_event_loop()
    th = threading.Thread(target=loop.run_forever, daemon=True)
    th.start()
    key = asyncssh.generate_private_key("ssh-ed25519")
    key.write_private_key(tmp_path / "testkey")
    (tmp_path / "testkey").chmod(0o600)
    Server.testkey = key.convert_to_public()

    (tmp_path / "proc/42").mkdir(parents=True)
    (tmp_path / "proc/42/cwd").symlink_to(tmp_path)

    async def shell(p):
        p.cwd_root = tmp_path
        await echo(p)

    async def start():
        return await asyncssh.create_server(
            Server,
            "127.0.0.1",
            0,
            server_host_keys=[asyncssh.generate_private_key("ssh-ed25519")],
            process_factory=shell,
            sftp_factory=lambda chan: asyncssh.SFTPServer(chan, chroot=str(tmp_path)),
        )

    srv = asyncio.run_coroutine_threadsafe(start(), loop).result(8)
    p = dict(host="127.0.0.1", user="tester", port=srv.get_port())
    s = Store(tmp_path / "data")
    with pytest.raises(HostCheck) as exc:
        connect_ssh(p, " space ", s)
    s.put("hosts", exc.value.addr, exc.value.fp)
    try:
        yield p, s
    finally:

        async def cleanup():
            srv.close()
            await srv.wait_closed()
            await asyncio.sleep(0.05)
            tasks = [t for t in asyncio.all_tasks() if t != asyncio.current_task()]
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

        asyncio.run_coroutine_threadsafe(cleanup(), loop).result(6)
        loop.call_soon_threadsafe(loop.stop)
        th.join()
        loop.close()


def test_auth(localhost):
    import paramiko

    p, s = localhost
    with pytest.raises(paramiko.AuthenticationException):
        connect_ssh(p, "wrong", s)
    s.put("hosts", next(iter(s.all("hosts"))), "changed")
    with pytest.raises(ValueError):
        connect_ssh(p, " space ", s)


def test_ssh_files(localhost):
    p, s = localhost
    with connect_ssh(p, " space ", s) as t:
        ch = t.open_session(timeout=4)
        ch.settimeout(4)
        ch.get_pty()
        ch.invoke_shell()
        ch.sendall(b"ok\n")
        assert "欢迎" in ch.makefile("rb").read().decode()
        fs = t.open_sftp_client()
        with fs.open("x", "wb") as f:
            f.write(b"one")
        v = readfile(fs, "x")[1]
        savefile(fs, "x", "two", v)
        with pytest.raises(ValueError):
            savefile(fs, "x", "three", v)
        assert readfile(fs, "x")[0] == "two"
        fs.close()


def test_tunnel(localhost):
    if not os.getenv("JL_RD"):
        pytest.skip()
    from db import DB

    p, s = localhost
    d = DB(
        dict(
            host="127.0.0.1", port=int(os.environ["JL_RD"]), db=0, user="", kind="Redis"
        ),
        "",
        connect_ssh(p, " space ", s),
    )
    assert d.raw.ping()
    d.close()


def test_key(localhost, tmp_path):
    p, s = localhost
    with connect_ssh(
        dict(p, auth="SSH 密钥", key=str(tmp_path / "testkey")), "", s
    ) as t:
        assert t.is_authenticated()


def test_agent(localhost, tmp_path, monkeypatch):
    import subprocess, shutil

    if not shutil.which("ssh-agent"):
        pytest.skip()
    path = str(tmp_path / "a")
    proc = subprocess.Popen(["ssh-agent", "-D", "-a", path], stdout=subprocess.DEVNULL)
    try:
        for _ in range(60):
            if Path(path).exists():
                break
            time.sleep(0.05)
        monkeypatch.setenv("SSH_AUTH_SOCK", path)
        subprocess.run(["ssh-add", str(tmp_path / "testkey")], check=True)
        p, s = localhost
        with connect_ssh(dict(p, auth="SSH Agent"), "", s) as t:
            assert t.is_authenticated()
    finally:
        proc.terminate()
        proc.wait()


@pytest.mark.parametrize("engine,port", [("MySQL", "JL_MY"), ("PostgreSQL", "JL_PG")])
def test_sql_tunnel(engine, port, localhost):
    from db import DB
    import getpass

    if not os.getenv(port):
        pytest.skip()
    p, s = localhost
    pg = engine == "PostgreSQL"
    d = DB(
        dict(
            host="127.0.0.1",
            port=int(os.environ[port]),
            db="postgres" if pg else "",
            user=getpass.getuser() if pg else "root",
            kind=engine,
        ),
        "",
        connect_ssh(p, " space ", s),
    )
    try:
        assert d.run("SELECT 1")[1][0][0] == 1
    finally:
        d.close()
