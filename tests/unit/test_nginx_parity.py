"""The docker-compose nginx config must route exactly like production.

docker/nginx.conf is a copy of deploy/school-safety-db.nginx.conf with only
host-specific lines changed. If the routing rules drift (try_files, the @spa
allowlist, the explicit `location = /`), the local stack stops reproducing
the production behavior it exists to demonstrate.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROD = ROOT / "deploy" / "school-safety-db.nginx.conf"
DOCKER = ROOT / "docker" / "nginx.conf"

# Directives allowed to differ, and only these.
HOST_SPECIFIC = re.compile(r"^\s*(listen|server_name|proxy_pass|root)\s")


def _directives(path: Path) -> list[str]:
    lines = []
    for raw in path.read_text().splitlines():
        line = raw.split("#", 1)[0].rstrip()
        if line.strip() and not HOST_SPECIFIC.match(line):
            lines.append(line.strip())
    return lines


def test_docker_nginx_matches_production_routing():
    assert _directives(DOCKER) == _directives(PROD)


def test_docker_nginx_points_at_compose_services():
    text = DOCKER.read_text()
    assert "proxy_pass         http://api:8001;" in text
    assert "root /usr/share/nginx/html;" in text
