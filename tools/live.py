"""Local, single-player viewer for the planner's deterministic combat engine."""
import json
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def load(path):
    return json.loads(Path(path).read_bytes())


def scenario():
    data = load("examples/tutorial.json")
    combat = data["combat"]
    if Path("out/inspection.json").exists() and Path("out/combat-58.1.json").exists():
        report = load("out/inspection.json")
        if report["build"] == data["source"]["build"] and report["profile"]["id"] == "hard":
            models = load("out/combat-58.1.json")["bloons"]
            waves = report["waves"]
            pending = [g["kind"] for w in waves for g in w["groups"]]
            seen = set()
            while pending:
                kind = pending.pop()
                if kind in seen:
                    continue
                seen.add(kind)
                b = models[kind]
                pending.extend(b["children"])
                if target := (b.get("regrow") or {}).get("to"):
                    pending.append(target)
            combat.update(waves=waves, bloons={k: models[k] for k in sorted(seen)})
    data["plan"] = {}
    if Path("out/tutorial.json").exists():
        report = load("out/tutorial.json")
        if report.get("strategies") and report.get("scenario", {}).get("sites") == data["sites"]:
            build = {}
            for row in report["strategies"][0]["replay"]["ledger"]:
                for action in row["actions"]:
                    spec, _, site = action.partition("@")
                    if spec in combat["towers"] and site in data["sites"]:
                        build[site] = spec
                data["plan"][row["round"]] = build.copy()
    return data


class Handler(BaseHTTPRequestHandler):
    def reply(self, body, mime="application/json", status=200):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/":
            self.reply(Path("tools/live.html").read_bytes(), "text/html; charset=utf-8")
        elif self.path == "/scenario":
            self.reply(json.dumps(data).encode())
        else:
            self.send_error(404)

    def do_POST(self):
        if self.path != "/trace" or self.headers.get_content_type() != "application/json":
            return self.send_error(400)
        try:
            size = int(self.headers["Content-Length"])
            if not 0 < size < 8192:
                raise ValueError("Invalid request length")
            req = json.loads(self.rfile.read(size))
            towers = []
            for site, spec in sorted(req["build"].items()):
                position = data["sites"][site]
                if spec not in data["combat"]["towers"]:
                    raise ValueError("Unknown tower")
                towers.append(dict(label=site, spec=spec, x=position["x"], z=position["z"]))
            payload = dict(combat=data["combat"], wave=req["wave"], towers=towers)
            result = subprocess.run(["target/release/castle-planner", "trace"],
                                    input=json.dumps(payload).encode(), capture_output=True, timeout=30)
            self.reply(result.stderr if result.returncode else result.stdout,
                       status=422 if result.returncode else 200)
        except (KeyError, ValueError, TypeError, AttributeError, subprocess.TimeoutExpired) as err:
            self.reply(str(err).encode(), "text/plain", 400)


if __name__ == "__main__":
    data = scenario()
    server = ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1]) if len(sys.argv) > 1 else 8765), Handler)
    print(f"Dark Castle at http://127.0.0.1:{server.server_port}/", flush=True)
    server.serve_forever()
