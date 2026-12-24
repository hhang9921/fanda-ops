"""Measure macOS physical footprint without opening a user's workspace."""

import ctypes as c, subprocess, tempfile, os, time, sys, statistics
from pathlib import Path

exe = Path("dist/最新版本/帆搭运维.app/Contents/MacOS/帆搭运维").absolute()
lib = c.CDLL("/usr/lib/libproc.dylib")


def footprint(pid):
    b = (c.c_uint64 * 128)()
    if lib.proc_pid_rusage(pid, 2, c.byref(b)):
        raise RuntimeError("rusage")
    return round(b[9] / 1048576, 2)


values = []
for i in range(int(sys.argv[1])):
    with tempfile.TemporaryDirectory() as d:
        p = subprocess.Popen(
            [str(exe)], env={**os.environ, "JL_HOME": d, "QT_QPA_PLATFORM": "offscreen"}
        )
        try:
            time.sleep(float(sys.argv[2]))
            if p.poll() != None:
                raise RuntimeError(p.returncode)
            values.append(footprint(p.pid))
            print(i + 1, values[-1], flush=True)
        finally:
            p.terminate()
            p.wait()
print("median MiB", statistics.median(values))
