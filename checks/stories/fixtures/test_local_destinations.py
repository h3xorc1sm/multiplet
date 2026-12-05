"""Run with unshare -Urn after bringing up loopback in the fresh network namespace."""
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import ssl
import subprocess
import tempfile
import threading
import urllib.request

from local_destinations import observe


class Model(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert body["messages"][0]["content"] == "fixture"
        response = b'{"choices":[{"message":{"content":"fixture"}}]}'
        self.send_response(200)
        self.send_header("Content-Length", str(len(response)))
        self.end_headers()
        self.wfile.write(response)

    def log_message(self, *_):
        pass


def serve(stack, directory, encrypted):
    server = stack.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), Model))
    if encrypted:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(directory / "cert.pem", directory / "key.pem")
        server.socket = context.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    stack.callback(server.shutdown)
    return server.server_port


def post(scheme, port, context):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                         urllib.request.HTTPSHandler(context=context))
    data = json.dumps({"messages": [{"role": "user", "content": "fixture"}]}).encode()
    with opener.open(f"{scheme}://127.0.0.1:{port}/v1/chat/completions", data, timeout=3) as reply:
        assert json.load(reply)["choices"][0]["message"]["content"] == "fixture"


def main():
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
        directory = Path(tmp)
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                        "-subj", "/CN=localhost", "-addext", "subjectAltName=IP:127.0.0.1",
                        "-out", "cert.pem", "-keyout", "key.pem"], cwd=tmp, check=True, capture_output=True)
        model = serve(stack, directory, False)
        unexpected = serve(stack, directory, True)
        trust = ssl.create_default_context(cafile=str(directory / "cert.pem"))
        table = "mplocal_" + secrets.token_hex(8)
        endpoints = [f"tcp/127.0.0.1/{model}"]
        observe("start", table, endpoints)
        stack.callback(observe, "stop", table, [])
        post("http", model, trust)
        observe("check", table, endpoints)
        post("https", unexpected, trust)
        try:
            observe("check", table, endpoints)
        except ValueError as exc:
            assert "unexpected outbound packets" in str(exc) and "127.0.0.1" in str(exc), str(exc)
        else:
            raise AssertionError("the unexpected TLS destination passed")


if __name__ == "__main__":
    main()
