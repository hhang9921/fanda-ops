from remote import *


def test_metrics():
    x = "cpu 1 0 1 3 0 0 0 0@@@MemTotal: 100 kB\nMemAvailable: 60 kB@@@eth0: 0 0 0 0 0 0 0 0 0@@@7200@@@1 2 3"
    a, b = metrics(x, None, 1)
    assert b["CPU"] == None and b["内存"] == 40
    _, r = metrics(
        x.replace("1 0 1 3", "2 0 1 6").replace("eth0: 0", "eth0: 2048"), a, 3
    )
    assert r["CPU"] == 25 and "1.0 KiB/s" in r["net"]
    assert lib().byte_rate(8, 2, 1) == -1
