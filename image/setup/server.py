"""Single-use station setup for a trusted local IPv4 network."""
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import IPv4Address, IPv4Network
import json
import os
from pathlib import Path
import re
import secrets
import sys
import tempfile
import threading
import time
from urllib.parse import parse_qsl
from zoneinfo import available_timezones

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE.parents[1] / "tools"))
from build import validate
from linux.feeders import GUIDES
from image.relay_identity import valid_username

STATE = Path("/var/lib/adsb-setup")
NETWORKS = tuple(map(IPv4Network, (
    "127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16"
)))
ZONES = {"UTC", "GMT"} | {
    name for name in available_timezones() if "/" in name and not name.startswith(("posix/", "right/"))
}
FIELDS = ("lat", "lon", "elev_ft", "agl_ft")
REQUIRED = {*FIELDS, "tz", "code", "csrf"}
OPTIONS = {*GUIDES, "share", "username"}
CODE = re.compile(r"[A-Za-z0-9_-]{12,128}")
HOST = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.local)?", re.I)
DECIMAL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)")


def station(values):
    numbers = {}
    for key in FIELDS:
        raw = values[key].strip()
        if len(raw) > 25 or not DECIMAL.fullmatch(raw):
            raise ValueError("Invalid decimal number")
        numbers[key] = float(raw)
    zone = values["tz"].strip()
    if zone not in ZONES:
        raise ValueError("Unknown time zone")
    site, _, _ = validate(dict(numbers, tz=zone))
    return site


def network_options(values):
    labels = []
    for number, key in enumerate(GUIDES, 1):
        name = GUIDES[key][0]
        checked = " checked" if values.get(key) == "yes" else ""
        labels.append(f'<label><input type="checkbox" name="{escape(key)}" value="yes"{checked}>'
                      f'{number}. {escape(name)}</label>')
    return "".join(labels)


def setup_guides(providers):
    links = []
    for key in providers:
        name, _, hint, url = GUIDES[key]
        links.append(f'<li><a href="{escape(url)}" target="_blank" rel="noopener noreferrer">'
                     f'{escape(name)}</a> {escape(hint)}</li>')
    return "".join(links)


def save(path, site):
    """Publish only a complete private file, without replacing any existing entry."""
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".station-", delete=False) as temp:
        try:
            os.fchmod(temp.fileno(), 0o600)
            temp.write((json.dumps(site, allow_nan=False) + "\n").encode("ascii"))
            temp.flush()
            os.fsync(temp.fileno())
            os.link(temp.name, path)
        finally:
            os.unlink(temp.name)
    descriptor = os.open(path.parent, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


class SetupServer(ThreadingHTTPServer):
    def __init__(self, address, state=STATE):
        self.path = state / "station.json"
        self.code = (state / "code").read_text(encoding="ascii").strip()
        if not CODE.fullmatch(self.code):
            raise ValueError("Invalid local setup code format")
        self.csrf = secrets.token_urlsafe(32)
        self.lock = threading.Lock()
        self.failures = []
        self.page = (HERE / "index.html").read_text(encoding="utf-8").replace(
            "{{zones}}", "".join('<option value="' + escape(z) + '"></option>' for z in sorted(ZONES))
        )
        super().__init__(address, SetupHandler)

    def verify_request(self, request, client_address):
        request.settimeout(8)
        return any(IPv4Address(client_address[0]) in net for net in NETWORKS)

    def handle_error(self, request, client_address):
        # Never log addresses, setup details or request contents.
        print("Station setup request interrupted.", file=sys.stderr)


class SetupHandler(BaseHTTPRequestHandler):
    server_version = "Station"
    sys_version = ""

    def log_message(self, *args):
        pass

    def send_bytes(self, status, payload, content_type="text/plain", nonce=""):
        data = payload.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        policy = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        if nonce:
            policy += f"; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'"
        self.send_header("Content-Security-Policy", policy)
        self.end_headers()
        self.wfile.write(data)

    def page(self, status=200, message="", values=None, saved=False, sharing=None, providers=()):
        nonce = secrets.token_urlsafe(18)
        page = self.server.page.replace("{{nonce}}", nonce)
        page = page.replace("{{dashboard}}", f"http://{self.hostname}/dashboard/")
        page = page.replace("{{error}}", escape(message))
        page = page.replace("{{form_state}}", "hidden" if saved else "")
        page = page.replace("{{done_state}}", "" if saved else "hidden")
        page = page.replace("{{csrf}}", "" if saved else self.server.csrf)
        # Preselect sharing on a fresh form only. Never infer consent from a missing POST field.
        selected = status == 200 or (values or {}).get("share") == "yes"
        page = page.replace("{{yes}}", "checked" if selected else "")
        username = (values or {}).get("username")
        page = page.replace("{{username}}", username if selected and valid_username(username) else "")
        page = page.replace("{{networks}}", network_options(values or {}))
        page = page.replace("{{guides_state}}", "" if providers else "hidden")
        page = page.replace("{{guides}}", setup_guides(providers))
        result = {True: "Community Sharing is enabled.",
                  False: "Community Sharing is off."}.get(sharing, "")
        page = page.replace("{{result}}", result)
        for key in (*FIELDS, "tz"):
            value = (values or {}).get(key, "").strip()
            if (key == "tz" and value not in ZONES) or (key != "tz" and not DECIMAL.fullmatch(value)):
                value = ""
            page = page.replace("{{" + key + "}}", escape(value[:96]))
        self.send_bytes(status, page, "text/html", nonce)

    def allowed(self):
        if self.path != "/":
            self.send_bytes(404, "Use the station setup home page.")
            return False
        hosts = self.headers.get_all("Host", [])
        host, _, port = hosts[0].rpartition(":") if len(hosts) == 1 else ("", "", "")
        if port != str(self.server.server_port) or not (
                host == self.connection.getsockname()[0] or HOST.fullmatch(host)):
            self.send_bytes(400, "Open setup with the local IP address of the Pi.")
            return False
        self.hostname = host
        if self.server.path.exists():
            self.page(409, saved=True)
            return False
        return True

    def do_GET(self):
        if self.allowed():
            self.page()

    def do_POST(self):
        if not self.allowed():
            return
        if self.headers.get_all("Origin") != ["http://" + self.headers["Host"]]:
            return self.send_bytes(403, "Open the form directly on the Pi and try again.")
        if self.headers.get_content_type() != "application/x-www-form-urlencoded":
            return self.send_bytes(415, "Submit the station setup form.")
        sizes = self.headers.get_all("Content-Length", [])
        if ("Transfer-Encoding" in self.headers or len(sizes) != 1 or
                not re.fullmatch(r"[1-9][0-9]{0,3}", sizes[0]) or int(sizes[0]) > 2048):
            return self.send_bytes(400, "Invalid form length.")
        size = int(sizes[0])
        try:
            raw = self.rfile.read(size)
            pairs = parse_qsl(raw.decode("ascii"), keep_blank_values=True, strict_parsing=True,
                              max_num_fields=len(REQUIRED) + len(OPTIONS), errors="strict")
            fields = dict(pairs)
            if (len(raw) != size or len(fields) != len(pairs) or set(fields) - OPTIONS != REQUIRED or
                    fields.get("share", "no") not in ("yes", "no") or
                    any(key in fields and fields[key] != "yes" for key in GUIDES)):
                raise ValueError()
        except ValueError:
            return self.send_bytes(400, "Invalid form. Reload setup to try again.")
        if not secrets.compare_digest(fields["csrf"].encode(), self.server.csrf.encode()):
            return self.send_bytes(403, "Reload the setup form to start a new session.")
        code = fields.pop("code").strip()
        with self.server.lock:
            if self.server.path.exists():
                return self.page(409, saved=True)
            now = time.monotonic()
            self.server.failures = [t for t in self.server.failures if now - t < 60]
            if len(self.server.failures) >= 8:
                return self.page(429, "Too many attempts. Wait one minute, then try again.", fields)
            if not CODE.fullmatch(code) or not secrets.compare_digest(code, self.server.code):
                self.server.failures.append(now)
                return self.page(403, "Check the one-time code displayed on this Pi.", fields)
            if fields["tz"].strip() not in ZONES:
                return self.page(400, "Choose a listed time zone, then re-enter your code.", fields)
            try:
                site = station(fields)
            except ValueError:
                return self.page(400, "Check the four numbers and their limits, then re-enter your code.", fields)
            sharing = fields.get("share") == "yes"
            if sharing:
                if not valid_username(fields.get("username")):
                    return self.page(400, "Choose a Community Sharing username of 3–24 characters or clear option 7, then re-enter your code.", fields)
                site["share"] = True
                site["username"] = fields["username"]
            providers = [key for key in GUIDES if key in fields]
            if providers:
                site["providers"] = providers
            try:
                save(self.server.path, site)
            except FileExistsError:
                return self.page(409, saved=True)
            except OSError:
                return self.send_bytes(500, "Could not save. Check storage and setup service permissions.")
            self.server.code = ""
            self.page(201, saved=True, sharing=sharing, providers=providers)


if __name__ == "__main__":
    if not (STATE / "station.json").exists():
        with SetupServer(("0.0.0.0", 8080)) as server:
            server.serve_forever()
