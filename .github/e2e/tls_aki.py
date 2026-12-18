"""A company TLS proxy whose CA has no Authority Key Identifier (the v1.22.0 "확인 불가" bug).

  python tls_aki.py gen DIR        CA + leaf for 127.0.0.1/localhost, neither with an AKI
  (the workflow then puts DIR/ca.pem in the OS trust store)
  python tls_aki.py run DIR OLD    serve HTTPS with the leaf and fetch the release JSON with
                                   OLD (v1.22.0's update.py) and with the current update.py

Python 3.13 turns on VERIFY_X509_STRICT, which rejects a chain without AKI; curl and the OS
verifiers accept it. v1.22.0 (no truststore in the env) failed with "Missing Authority Key
Identifier"; now truststore uses the OS verifier, and the fallback clears only that flag.
Each case runs in its own interpreter (tls() caches its context). Needs `cryptography` for gen.
"""

from __future__ import annotations

import datetime as dt
import http.server
import json
import os
import ssl
import subprocess
import sys
import threading
from pathlib import Path


def gen(d: Path) -> None:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    d.mkdir(parents=True, exist_ok=True)
    now = dt.datetime.now(dt.timezone.utc)
    ca_key, key = (rsa.generate_private_key(public_exponent=65537, key_size=2048) for _ in "ab")
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "LGS Test Forward Trust CA")])
    ca = (
        x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name)
        .public_key(ca_key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1)).not_valid_after(now + dt.timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
        .sign(ca_key, hashes.SHA256())
    )  # fmt: skip
    leaf = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")]))
        .issuer_name(ca_name).public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1)).not_valid_after(now + dt.timedelta(days=30))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost"), x509.IPAddress(__import__("ipaddress").ip_address("127.0.0.1"))]), critical=False)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(ca_key, hashes.SHA256())
    )  # fmt: skip
    for c in (ca, leaf):  # the point of the test
        assert not any(e.oid == x509.oid.ExtensionOID.AUTHORITY_KEY_IDENTIFIER for e in c.extensions)
    pem = serialization.Encoding.PEM
    (d / "ca.pem").write_bytes(ca.public_bytes(pem))
    (d / "leaf.pem").write_bytes(leaf.public_bytes(pem))
    (d / "leaf.key").write_bytes(key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    print("wrote", d / "ca.pem", "(no Authority Key Identifier)")


def serve(d: Path) -> str:
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps({"tag_name": "v9.9.9", "name": "v9.9.9", "body": "- x"}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    class S(http.server.ThreadingHTTPServer):
        def handle_error(self, *a):  # a client that rejected the certificate resets the socket
            pass

    srv = S(("127.0.0.1", 0), H)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(d / "leaf.pem", d / "leaf.key")
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"https://127.0.0.1:{srv.server_address[1]}/releases/latest"


CASE = r"""
import sys, importlib.util, json
path, url, hide = sys.argv[1], sys.argv[2], sys.argv[3] == "1"
if hide:
    sys.modules["truststore"] = None  # import truststore -> ImportError, like v1.22.0's tool env
spec = importlib.util.spec_from_file_location("upd", path)
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
import urllib.request
try:
    with urllib.request.urlopen(url, timeout=10, context=m.tls()) as r:
        print(json.dumps({"ok": True, "tag": json.load(r)["tag_name"], "ctx": type(m.tls()).__module__}))
except Exception as e:
    print(json.dumps({"ok": False, "error": f"{type(e).__name__}: {getattr(e, 'reason', e)}"}))
"""


def case(code: str, url: str, hide: bool, ca_file: Path | None) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE")}
    if ca_file:
        env["SSL_CERT_FILE"] = str(ca_file)
    p = subprocess.run([sys.executable, "-c", CASE, code, url, "1" if hide else "0"],
                       capture_output=True, text=True, env=env, timeout=60)  # fmt: skip
    out = p.stdout.strip().splitlines()
    return json.loads(out[-1]) if out else {"ok": False, "error": p.stderr[-400:]}


def run(d: Path, old: Path) -> int:
    new = Path(__file__).resolve().parents[2] / "src/langgraph_swagger/update.py"
    url = serve(d)
    strict = sys.version_info >= (3, 13)
    print(f"Python {sys.version.split()[0]} on {sys.platform}, {ssl.OPENSSL_VERSION}; {url}")
    ca = d / "ca.pem"
    # (name, update.py, hide truststore, SSL_CERT_FILE, expected: True pass / False fail / None either)
    cases = [
        ("v1.22.0, OS store (no truststore)", old, True, None, False if strict else None),
        ("v1.22.0, CA file (no truststore)", old, True, ca, False if strict else True),
        ("v1.22.1, truststore, OS store", new, False, None, True),
        ("v1.22.1, fallback, CA file", new, True, ca, True),
        ("v1.22.1, fallback, OS store", new, True, None, True if sys.platform != "linux" else None),
    ]
    bad, rows = 0, []
    for name, code, hide, f, want in cases:
        r = case(str(code), url, hide, f)
        good = want is None or r["ok"] is want
        if want is False and strict:  # it must fail for the AKI reason, not something else
            good = good and "Authority Key Identifier" in r.get("error", "")
        bad += not good
        rows.append({"case": name, "expected": want, **r, "as_expected": good})
        print(f"{'PASS' if good else 'FAIL'}  {name}: {'200 ' + r.get('tag', '') if r['ok'] else r['error']}")
    out = os.environ.get("TLS_AKI_OUT")
    if out:
        Path(out).write_text(json.dumps({"python": sys.version, "platform": sys.platform, "cases": rows}, indent=1))
    return 1 if bad else 0


if __name__ == "__main__":
    if sys.argv[1] == "gen":
        gen(Path(sys.argv[2]))
    else:
        sys.exit(run(Path(sys.argv[2]), Path(sys.argv[3])))
