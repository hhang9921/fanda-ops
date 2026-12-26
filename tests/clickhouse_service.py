"""Run a command against a disposable loopback-only ClickHouse server."""

import os
import ipaddress
from datetime import datetime, timedelta, timezone
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time


def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def certificate(root):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "localhost")])
    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(hours=1))
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
            ),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    (root / "cert.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (root / "key.pem").write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        certificate(root)
        http, https = port(), port()
        (root / "config.xml").write_text(f"""<clickhouse>
<logger><level>warning</level><log>{root}/server.log</log><console>false</console></logger>
<path>{root}/data/</path><tmp_path>{root}/tmp/</tmp_path>
<listen_host>127.0.0.1</listen_host><http_port>{http}</http_port>
<https_port>{https}</https_port>
<openSSL><server><certificateFile>cert.pem</certificateFile>
<privateKeyFile>key.pem</privateKeyFile><verificationMode>none</verificationMode></server></openSSL>
<tcp_port>{port()}</tcp_port>
<profiles><default><max_threads>2</max_threads></default><reader><readonly>1</readonly></reader></profiles>
<users><default><password></password><networks><ip>127.0.0.1</ip></networks>
<profile>default</profile><quota>default</quota></default><reader><password>demo</password><networks><ip>127.0.0.1</ip></networks><profile>reader</profile><quota>default</quota></reader></users>
<quotas><default/></quotas>
</clickhouse>""")
        server = subprocess.Popen(
            ["clickhouse", "server", "--config-file=config.xml"], cwd=root
        )
        try:
            for _ in range(200):
                if server.poll() is not None:
                    raise RuntimeError("ClickHouse startup failed")
                try:
                    with socket.create_connection(("127.0.0.1", http), 0.2):
                        break
                except OSError:
                    time.sleep(0.1)
            else:
                raise TimeoutError("ClickHouse")
            return subprocess.call(
                sys.argv[1:],
                env=dict(
                    os.environ,
                    JL_CH=str(http),
                    JL_CH_TLS=str(https),
                    JL_CH_CA=str(root / "cert.pem"),
                ),
            )
        finally:
            server.terminate()
            try:
                server.wait(15)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


if __name__ == "__main__":
    sys.exit(main())
