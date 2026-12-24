"""Build native metrics, launch isolated test services, run tests, optionally bundle."""

from pathlib import Path
from datetime import datetime
import os, sys, subprocess, tempfile, platform, json, xml.etree.ElementTree as ET

root = Path(__file__).resolve().parents[1]
os.chdir(root)
logs = root / "开发日志"
logs.mkdir(exist_ok=True)
(logs / "运行截图").mkdir(exist_ok=True)
os.environ["PATH"] = str(root / ".fixtures/tools/bin") + os.pathsep + os.environ["PATH"]
os.environ.update(QT_QPA_PLATFORM="offscreen", JL_CAPTURE="1")
for x in ("JL_MY", "JL_PG", "JL_RD", "JL_PGLITE"):
    os.environ.pop(x, None)
py = sys.executable
record = {
    "started": datetime.now().astimezone().isoformat(),
    "platform": platform.system(),
    "machine": platform.machine(),
    "checks": [],
}


def run(*args):
    print(">", *map(str, args), flush=True)
    p = subprocess.run(args)
    record["checks"].append(
        {"step": " ".join(map(str, args[1:])), "returncode": p.returncode}
    )
    p.check_returncode()


try:
    run(py, "scripts/build.py", "--core")
    with tempfile.TemporaryDirectory() as temp:
        xml = Path(temp) / "report.xml"
        test = [
            "tests/services.py",
            py,
            "-m",
            "pytest",
            "-q",
            "--junitxml=" + str(xml),
            "-o",
            "faulthandler_timeout=30",
        ]
        try:
            run(py, *test)
        finally:
            if xml.exists():
                cases = ET.parse(xml).findall(".//testcase")
                record["tests"] = [
                    dict(
                        name=t.get("classname") + "." + t.get("name"),
                        result=next(
                            (
                                el.tag
                                for el in t
                                if el.tag in ("error", "failure", "skipped")
                            ),
                            "passed",
                        ),
                        seconds=t.get("time"),
                    )
                    for t in cases
                ]
                record["checks"][-1]["step"] = "isolated pytest"
        if not cases or any(t["result"] != "passed" for t in record["tests"]):
            raise RuntimeError("存在未通过或跳过的测试，停止打包")
        if "--package" in sys.argv:
            run(py, "scripts/build.py")
            app = "帆搭运维"
            exe = (
                root
                / "dist"
                / (root / "dist/build-path.txt").read_text().strip()
                / (
                    app + ".app/Contents/MacOS/" + app
                    if sys.platform == "darwin"
                    else app + "/" + app + ".exe"
                )
            )
            os.environ["JL_HOME"] = temp
            run(exe, "--smoke-test")
            run(py, "tests/services.py", exe, "--smoke-test", "--catalog-test")
            if not (Path(temp) / "catalog-ok.txt").is_file():
                raise RuntimeError("应用包内数据库对象浏览失败")
            (logs / "运行截图" / "应用包数据库浏览.png").write_bytes(
                (Path(temp) / "catalog.png").read_bytes()
            )
            if (
                not (Path(temp) / "drivers.txt").exists()
                or not (Path(temp) / "smoke.png").exists()
            ):
                raise RuntimeError("缺少应用自检结果")
            if sys.platform == "darwin":
                run("codesign", "--verify", "--deep", "--strict", exe.parents[2])
            if sys.platform == "darwin":
                latest = root / "dist" / "最新版本"
                temp_link = latest.with_name(".latest-" + exe.parents[3].name)
                temp_link.symlink_to(exe.parents[3].name, target_is_directory=True)
                temp_link.replace(latest)
    record["status"] = "passed"
finally:
    record.setdefault("status", "incomplete")
    record["finished"] = datetime.now().astimezone().isoformat()
    (logs / "自动验证.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=2)
    )
