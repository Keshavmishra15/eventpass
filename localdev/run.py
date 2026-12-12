"""Start EventPass for laptop AND phone (same Wi-Fi / hotspot).

  http://localhost:8000          -> laptop
  http://<laptop-ip>:8000        -> phone (everything works except camera scan)
  https://<laptop-ip>:8443       -> phone, camera scanner works (self-signed cert:
                                    tap Advanced > Proceed once)
"""
import datetime
import ipaddress
import socket
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
CERT_DIR = ROOT / "data"


def lan_ips():
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            ips.add(ip)
    except OSError:
        pass
    return sorted(i for i in ips if not i.startswith("127."))


def make_cert(ips):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "EventPass local")])
    san = [x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
    san += [x509.IPAddress(ipaddress.ip_address(i)) for i in ips]
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=365))
            .add_extension(x509.SubjectAlternativeName(san), critical=False)
            .sign(key, hashes.SHA256()))
    CERT_DIR.mkdir(exist_ok=True)
    (CERT_DIR / "local_key.pem").write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()))
    (CERT_DIR / "local_cert.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return CERT_DIR / "local_cert.pem", CERT_DIR / "local_key.pem"


def main():
    import uvicorn
    from localdev.server import app
    ips = lan_ips()
    print("\n" + "=" * 64)
    print(" EventPass LOCAL is starting")
    print("   Laptop :  http://localhost:8000")
    for ip in ips:
        print(f"   Phone  :  http://{ip}:8000      (view only, no camera)")
        print(f"   Phone  :  https://{ip}:8443     (camera scan works; tap Advanced > Proceed)")
    if not ips:
        print("   (no network found - connect to Wi-Fi/hotspot to use the phone)")
    print("   Press Ctrl+C to stop")
    print("=" * 64 + "\n")
    servers = []
    try:
        cert, key = make_cert(ips)
        https = uvicorn.Server(uvicorn.Config(app, host="0.0.0.0", port=8443, ssl_certfile=str(cert),
                                              ssl_keyfile=str(key), log_level="warning"))
        threading.Thread(target=https.run, daemon=True).start()
        servers.append(https)
    except Exception as exc:  # HTTPS is optional
        print("HTTPS for phone camera disabled:", exc)
    http = uvicorn.Server(uvicorn.Config(app, host="0.0.0.0", port=8000, log_level="info"))
    try:
        http.run()
    finally:
        for s in servers:
            s.should_exit = True


if __name__ == "__main__":
    main()
