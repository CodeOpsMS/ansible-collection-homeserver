"""Stage CI dependencies. Only exhausted transient Galaxy failures permit GitHub."""
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile

import yaml


ACTION = Path(__file__).resolve().parent
REQUIREMENTS = ACTION / "requirements.yml"
# SHA-256 of the official codeload tag archives. Review alongside each CI pin.
TAGS = {
    ("ansible.posix", "2.1.0"): "395c9ce60bcca70470307e696a8c6fd912e6a8f072a4cc61be14d7a997dfdcf4",
    ("community.general", "10.7.0"): "307ad37e0e2d79cd406dafdb7ac970f03cdbadf1753f24e7cf237c88bee364bc",
}


def build_tags(stage, pins):
    target = stage / "github"
    target.mkdir()
    for name, version in pins:
        url = f"https://codeload.github.com/ansible-collections/{name}/tar.gz/refs/tags/{version}"
        archive = stage / f"{name}.tgz"
        print(f"Fetching {url}", flush=True)
        result = subprocess.run([
            "curl", "--fail", "--silent", "--show-error", "--proto", "=https",
            "--connect-timeout", "10", "--max-time", "90", "--retry", "2",
            "--output", str(archive), "--write-out", "%{http_code}", url,
        ], stdout=subprocess.PIPE, text=True)
        if result.returncode:
            if result.returncode in (5, 6, 7, 18, 28, 52, 55, 56) or result.stdout in (
                "429", "500", "502", "503", "504"
            ):
                with open(os.environ["GITHUB_OUTPUT"], "a") as output:
                    print("outage=true", file=output)
            raise SystemExit(f"GitHub download failed for {name} (HTTP {result.stdout})")
        if hashlib.sha256(archive.read_bytes()).hexdigest() != TAGS[name, version]:
            raise SystemExit(f"Unexpected SHA-256 for {name} tag {version}")
        source = stage / name
        source.mkdir()
        subprocess.run(["tar", "-xzf", archive, "--strip-components=1", "-C", source], check=True)
        meta = yaml.safe_load((source / "galaxy.yml").read_text())
        if (f"{meta['namespace']}.{meta['name']}", meta["version"]) != (name, version):
            raise SystemExit(f"Unexpected collection metadata for {name} tag {version}")
        subprocess.run(["ansible-galaxy", "collection", "build", source, "--output-path", target],
                       check=True)
    return target


def main():
    pins = [(item["name"], item["version"]) for item in yaml.safe_load(REQUIREMENTS.read_text())["collections"]]
    if not pins or any(pin not in TAGS for pin in pins):
        raise SystemExit("Missing reviewed GitHub checksum for a CI dependency")
    root = Path(os.environ["RUNNER_TEMP"])
    with tempfile.TemporaryDirectory(dir=root) as temp:
        stage = Path(temp)
        status = stage / "status"
        status.touch()
        target = stage / "galaxy"
        result = subprocess.run([
            "bash", ACTION / "retry.sh", "download", "-r", REQUIREMENTS, "-p", target,
        ], env=dict(os.environ, GITHUB_OUTPUT=str(status)))
        if result.returncode:
            if status.read_text().strip() != "outage=true":
                raise SystemExit(result.returncode)
            print("::warning::Galaxy retries exhausted. Building verified GitHub tags.", flush=True)
            target = build_tags(stage, pins)

        # Never mix partial Galaxy downloads with the fallback or cache an incomplete set.
        expected = {f"{name.replace('.', '-')}-{version}.tar.gz" for name, version in pins}
        if {f.name for f in target.glob("*.tar.gz")} != expected:
            raise SystemExit("Unexpected collection archive set")
        target.rename(root / "galaxy")


if __name__ == "__main__":
    main()
