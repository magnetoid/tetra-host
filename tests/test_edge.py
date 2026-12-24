import yaml

from app.config import get_settings
from app.services.edge import LOG_LABELS, apply_edge

WP_COMPOSE = """
services:
  wordpress:
    image: wordpress:latest
    environment:
      - SERVICE_FQDN_WORDPRESS
      - WORDPRESS_DB_HOST=mariadb
  mariadb:
    image: mariadb:11
"""


def test_apply_edge_is_noop_when_disabled():
    # Default config has edge_network="" -> edge disabled -> compose returned unchanged.
    assert apply_edge(WP_COMPOSE, project="blog", port="80") == WP_COMPOSE


def test_apply_edge_labels_only_the_public_service(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "edge_network", "tetra-edge")
    monkeypatch.setattr(settings, "apps_base_domain", "apps.example.com")

    doc = yaml.safe_load(apply_edge(WP_COMPOSE, project="blog", port="80"))

    wp = doc["services"]["wordpress"]
    assert wp["labels"]["tetra"] == "http://blog.apps.example.com"
    # By name, so the router needs no network that all apps share.
    assert wp["labels"]["tetra.reverse_proxy"] == "blog-wordpress-1:80"
    assert "tetra-edge" not in str(doc)
    # The router writes down what it serves there, for Analytics.
    assert wp["labels"].items() >= LOG_LABELS.items()

    # The DB service has no SERVICE_FQDN_ marker, so it must not be exposed.
    assert "labels" not in doc["services"]["mariadb"]


def test_the_router_reaches_the_app_on_the_apps_own_network(monkeypatch):
    monkeypatch.setattr(get_settings(), "edge_network", "tetra-edge")
    monkeypatch.setattr(get_settings(), "apps_base_domain", "apps.example.com")

    def service(extra: str) -> dict:
        text = f"services:\n  web:\n    image: x\n{extra}networks:\n  front: {{}}\n"
        return yaml.safe_load(apply_edge(text, project="wiki", port=""))["services"]["web"]

    assert service("    networks: [front]\n")["networks"] == ["front", "default"]
    assert service("    networks: {front: {}}\n")["networks"] == {"front": {}, "default": {}}
    # Without a list it is on that network already.
    assert "networks" not in service("")
    assert service("")["labels"]["tetra.reverse_proxy"] == "wiki-web-1:80"
    assert service("    container_name: my-wiki\n")["labels"]["tetra.reverse_proxy"] == "my-wiki:80"
