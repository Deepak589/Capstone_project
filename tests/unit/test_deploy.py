"""Guards on the deploy files: secrets stay out of images and git, and only the web app is
reachable from outside the cluster (the embedding service has no auth of its own)."""

import subprocess
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).parents[2]
BASE = ROOT / "deploy" / "k8s" / "base"


def _docs() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for f in BASE.glob("*.yaml"):
        if f.name != "kustomization.yaml":
            out += [d for d in yaml.safe_load_all(f.read_text()) if d]
    return out


def _kind(kind: str) -> list[dict[str, Any]]:
    return [d for d in _docs() if d["kind"] == kind]


def test_dockerignore_keeps_secrets_and_data_out_of_images() -> None:
    lines = (ROOT / ".dockerignore").read_text().splitlines()
    for entry in (".env", "deploy/k8s/base/secrets.env", "data/", "**/.env.local"):
        assert entry in lines
    assert ".env*" in (ROOT / "web" / ".dockerignore").read_text().splitlines()


def test_k8s_secrets_file_is_gitignored() -> None:
    r = subprocess.run(
        ["git", "check-ignore", "-q", "deploy/k8s/base/secrets.env"], cwd=ROOT, check=False
    )
    assert r.returncode == 0


def test_only_the_web_app_is_exposed() -> None:
    assert all(s["spec"].get("type", "ClusterIP") == "ClusterIP" for s in _kind("Service"))
    backends = {
        p["backend"]["service"]["name"]
        for ing in _kind("Ingress")
        for rule in ing["spec"]["rules"]
        for p in rule["http"]["paths"]
    }
    assert backends == {"web"}


def test_network_policy_lets_only_the_api_reach_embed_and_db() -> None:
    policies = {p["metadata"]["name"]: p["spec"] for p in _kind("NetworkPolicy")}
    assert policies["default-deny-ingress"]["podSelector"] == {}
    for target in ("embed", "db"):
        (spec,) = [
            s for s in policies.values() if s["podSelector"].get("matchLabels") == {"app": target}
        ]
        sources = [
            f["podSelector"]["matchLabels"] for rule in spec["ingress"] for f in rule["from"]
        ]
        assert sources == [{"app": "api"}]


def test_api_runs_one_replica_while_rate_limits_are_in_process() -> None:
    (api,) = [d for d in _kind("Deployment") if d["metadata"]["name"] == "api"]
    assert api["spec"]["replicas"] == 1
    (container,) = api["spec"]["template"]["spec"]["containers"]
    env = {e["name"]: e.get("value") for e in container["env"]}
    assert env["EMBED_URL"] == "http://embed:8001"
