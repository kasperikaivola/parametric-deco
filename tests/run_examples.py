"""Exercise documented CLI workflows and the localhost preview HTTP boundary."""

from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import urllib.request


def build(name, *visuals, folder=None, projection=True):
    """Build one example, then its projection files."""
    folder = folder or name
    chain = [["build", f"examples/{name}.json", "--out", f"build/{folder}"]]
    return chain + ([["visuals", f"build/{folder}", "--out", f"build/{folder}-visuals", *visuals]]
                    if projection else [])


def replay(name, source, *visuals):
    """Rearrange the saved parts of an earlier build."""
    return [["reconfigure", f"examples/{name}.json", "--inventory", f"build/{source}/inventory.json",
             "--out", f"build/{name}"],
            ["visuals", f"build/{name}", "--out", f"build/{name}-visuals", *visuals]]


def chains():
    """Independent command chains, longest first; commands in a chain need the ones before."""
    seen = "--visible-only"
    return [
        build("creature-mask", seen) + replay("creature-mask-raised", "creature-mask", seen),
        build("radial-weave") + replay("radial-weave-reconfigured", "radial-weave"),
        build("creature-alien-six", seen),
        build("radial-weave-led", projection=False),
        build("layered-creature-led", projection=False),
        build("moth-led", projection=False),
        build("vortex-led", projection=False), build("moire-swirl", seen),
        build("strata-basin", seen), build("shards-burst", seen),
        build("creature-alien-two", seen),
        build("organism-large", projection=False),
        build("intertwined", projection=False) + replay("reconfigured", "intertwined"),
        [["styles"], ["init", "--out", "default.json"],
         ["build", "default.json", "--out", "build/default"],
         ["reconfigure", "default.json", "--inventory", "build/default/inventory.json",
          "--out", "build/default-replay"],
         ["visuals", "build/default", "--out", "build/default-visuals", seen]],
        [["validate", "examples/single-module.json"],
         *build("single-module", folder="single"),
         ["visuals", "build/single", "--out", "build/fronts", "--surfaces", "broad"],
         ["visuals", "build/single", "--out", "build/edges", "--surfaces", "exterior"],
         ["visuals", "build/single", "--out", "build/selected", "--surface", "m1-rib-0--front"]],
        build("laminar-led", projection=False), build("rib-study-led", projection=False),
        *(build("organism-" + n, projection=False) for n in ("medium", "high", "bilateral", "small")),
    ]


def run_chain(chain, root):
    lines = []
    for args in chain:
        started = time.monotonic()
        result = subprocess.run([sys.executable, "-m", "parametric_deco.cli", *args],
                                cwd=root, capture_output=True, text=True)
        lines.append(f"{'FAIL' if result.returncode else 'PASS'} {time.monotonic() - started:5.1f} s: "
                     "parametric-deco " + " ".join(args))
        if result.returncode:
            return "\n".join([*lines, result.stdout, result.stderr]), result.returncode
    return "\n".join(lines), 0


def main():
    repo = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix="deco-examples-") as directory:
        root = Path(directory)
        (root / "examples").symlink_to(repo / "examples", target_is_directory=True)
        with ThreadPoolExecutor(os.cpu_count() or 1) as pool:
            jobs = [pool.submit(run_chain, chain, root) for chain in chains()]
            for job in as_completed(jobs):
                log, code = job.result()
                print(log, flush=True)
                if code:
                    pool.shutdown(cancel_futures=True)
                    return code
        server = subprocess.Popen(
            [sys.executable, "-m", "parametric_deco.cli", "preview", "build/single", "--port", "0"],
            cwd=root,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        try:
            line = server.stdout.readline().strip()
            if not line.startswith("Preview: "):
                raise RuntimeError("preview did not start: " + line)
            url = line.removeprefix("Preview: ")
            with urllib.request.urlopen(url, timeout=10) as response:
                assert b"Assembly study" in response.read()
            with urllib.request.urlopen(url + "viewer.js", timeout=10) as response:
                assert b"scene.json" in response.read()
            with urllib.request.urlopen(url + "../scene.json", timeout=10) as response:
                assert json.load(response)["units"] == "mm"
            print("PASS: localhost preview HTTP, HTML, JS and millimetre scene", flush=True)
        finally:
            server.terminate()
            server.wait(timeout=10)
        subprocess.run(
            ["node", str(repo / "tests/test_preview.js"), str(root / "build/single/scene.json")],
            cwd=repo,
            check=True,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
