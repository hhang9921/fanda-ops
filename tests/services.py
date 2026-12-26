"""Only unprivileged disposable test processes, bound to loopback."""

import tempfile, subprocess as sp, os, socket, time, sys, contextlib, pathlib
from pathlib import Path


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextlib.contextmanager
def instance(args, port):
    p = sp.Popen(args, stdout=sp.DEVNULL)
    try:
        for _ in range(200):
            if p.poll() is not None:
                raise RuntimeError(args[0])
            try:
                with socket.create_connection(("127.0.0.1", port), 0.2):
                    break
            except OSError:
                time.sleep(0.1)
        else:
            raise TimeoutError()
        yield
    finally:
        p.terminate()
        try:
            p.wait(8)
        except sp.TimeoutExpired:
            p.kill()
            p.wait()


with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
    tmp = Path(tmp)
    pg = Path(os.getenv("JL_PGBIN", ".fixtures/postgres/bin")).resolve()
    m, p, r = port(), port(), port()
    if (pg / "initdb").exists() or os.getenv("JL_PGBIN"):
        sp.check_call(
            [
                pg / "initdb",
                "-D",
                tmp / "pg",
                "-A",
                "trust",
                "--locale=C",
                "-E",
                "UTF8",
            ],
            stdout=sp.DEVNULL,
        )
        stack.enter_context(
            instance(
                [
                    pg / "postgres",
                    "-D",
                    tmp / "pg",
                    "-k",
                    tmp,
                    "-h",
                    "127.0.0.1",
                    "-p",
                    str(p),
                ],
                p,
            )
        )
        os.environ["JL_PG"] = str(p)
    elif Path(".fixtures/lite/node_modules/@electric-sql/pglite-socket").exists():
        stack.enter_context(instance(["node", "tests/pg.mjs", str(p)], p))
        os.environ.update(JL_PG=str(p), JL_PGLITE="1")
    base = [
        "mysqld",
        "--no-defaults",
        "--datadir=" + str(tmp / "my"),
        "--socket=" + str(tmp / "m.sock"),
        "--mysqlx=OFF",
        "--bind-address=127.0.0.1",
        "--port=" + str(m),
        "--log-error=" + str(tmp / "my.log"),
    ]
    sp.check_call(base + ["--initialize-insecure"])
    stack.enter_context(instance(base, m))
    stack.enter_context(
        instance(
            [
                "redis-server",
                "--bind",
                "127.0.0.1",
                "--port",
                str(r),
                "--dir",
                tmp,
                "--save",
                "",
            ],
            r,
        )
    )
    os.environ.update(JL_MY=str(m), JL_RD=str(r))
    sys.exit(sp.call([sys.executable, "tests/clickhouse_service.py", *sys.argv[1:]]))
