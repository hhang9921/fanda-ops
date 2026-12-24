"""Launch a user-selected, local database utility without shell interpolation."""

from pathlib import Path
import os, subprocess, tempfile, uuid, shutil


def utility(pg, restore):
    return (
        ("pg_restore" if restore else "pg_dump")
        if pg
        else ("mysql" if restore else "mysqldump")
    )


def native_backup(d, filename, secret, restore, tick, program=None, database=None):
    if restore:
        d.writable()
    p = d.p
    db = database or p["db"]
    if not db or db.startswith("-") or any(x in db for x in ("=", "://")):
        raise ValueError("请先设置普通数据库名称")
    name = utility(d.pg, restore)
    tool = program or shutil.which(name)
    if not tool or not Path(tool).is_file():
        raise ValueError("未找到本机工具 " + name)
    file = Path(filename).absolute()
    if restore and not file.is_file():
        raise ValueError("备份文件不存在")
    tmp = file.with_name(".jl-" + uuid.uuid4().hex + ".part")
    env = os.environ.copy()
    for key in ("MYSQL_PWD", "PGPASSWORD", "PGSERVICE", "PGSERVICEFILE", "PGOPTIONS"):
        env.pop(key, None)
    host, port = ("127.0.0.1", d.tunnel.port) if d.tunnel else (p["host"], p["port"])
    if "\n" in secret or "\r" in secret:
        raise ValueError("本机备份工具暂不支持多行口令")
    args = [str(tool)]
    with tempfile.TemporaryDirectory() as root:
        code = Path(root) / "auth.cnf"
        code.touch(mode=0o600)
        if d.pg:
            quoted = secret.replace("\\", "\\\\").replace(":", "\\:")
            code.write_text("*:*:*:*:" + quoted + "\n")
            env.update(
                PGPASSFILE=str(code),
                PGSSLMODE="verify-full" if p.get("tls") else "disable",
                PGCONNECT_TIMEOUT="10",
            )
            if d.tunnel:
                env.update(PGHOSTADDR=host)
            if p.get("ca"):
                env["PGSSLROOTCERT"] = p["ca"]
            args += [
                "--no-password",
                "--host",
                p["host"],
                "--port",
                str(port),
                "--username",
                p["user"],
                "--dbname",
                db,
            ]
            if restore:
                args += [
                    "--exit-on-error",
                    "--no-owner",
                    "--single-transaction",
                    str(file),
                ]
            else:
                args += ["--format=custom"]
        else:
            quoted = secret.replace("\\", "\\\\").replace('"', '\\"')
            code.write_text('[client]\npassword="' + quoted + '"\n')
            args += [
                "--defaults-file=" + str(code),
                "--protocol=TCP",
                "--host=" + host,
                "--port=" + str(port),
                "--user=" + p["user"],
            ]
            if p.get("tls"):
                args += ["--ssl-mode=VERIFY_IDENTITY"]
                if p.get("ca"):
                    args += ["--ssl-ca=" + p["ca"]]
            if restore:
                args += ["--binary-mode", "--local-infile=0"]
            else:
                args += [
                    "--single-transaction",
                    "--quick",
                    "--no-tablespaces",
                    "--set-gtid-purged=OFF",
                ]
            args += [db]
        tick("启动 " + name)
        try:
            with open(file, "rb") if restore else open(tmp, "xb") as f:
                with subprocess.Popen(
                    args,
                    env=env,
                    stdin=f if restore and not d.pg else subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL if restore else f,
                    stderr=subprocess.DEVNULL,
                ) as proc:
                    try:
                        while proc.poll() is None:
                            try:
                                proc.wait(0.4)
                            except subprocess.TimeoutExpired:
                                tick("执行 " + name)
                    except BaseException:
                        proc.terminate()
                        try:
                            proc.wait(4)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                        raise
                    if proc.returncode:
                        raise ValueError(
                            f"{name} 退出码 {proc.returncode}，请核验工具版本、权限与目标状态"
                        )
            if not restore:
                os.replace(tmp, file)
        finally:
            tmp.unlink(missing_ok=True)
    return "恢复完成" if restore else "备份完成"
