import base64

import yaml

from app.services.app_catalog import (
    load_catalog,
    normalize_compose_for_engine,
    normalize_template,
    render_service_vars,
)


def test_normalize_compose_declares_implicit_named_volumes():
    compose = """
services:
  wordpress:
    image: wordpress:latest
    volumes:
      - 'wordpress-files:/var/www/html'
      - '/host/path:/bind'
  mariadb:
    image: mariadb:11
    volumes:
      - 'mariadb-data:/var/lib/mysql'
"""
    doc = yaml.safe_load(normalize_compose_for_engine(compose))
    assert "wordpress-files" in doc["volumes"]
    assert "mariadb-data" in doc["volumes"]
    assert "/host/path" not in doc["volumes"]  # bind mounts are not declared


def test_normalize_and_decode_compose():
    raw = base64.b64encode(b"services:\n  web: {}\n").decode()
    template = normalize_template(
        {
            "slug": "wordpress-with-mysql",
            "compose": raw,
            "description": "The famous blogging platform.",
            "category": "cms",
            "tags": ["cms", "blog"],
            "logo": "wordpress.svg",
            "port": "80",
        },
    )
    assert template.name == "Wordpress With Mysql"
    assert template.category == "cms"
    assert template.tags == ["cms", "blog"]
    assert "services:" in template.decoded_compose()


def test_render_service_vars_generates_each_kind():
    compose = """
    environment:
      WORDPRESS_DB_PASSWORD: ${SERVICE_PASSWORD_MYSQL}
      WORDPRESS_DB_USER: ${SERVICE_USER_MYSQL}
      - SERVICE_FQDN_WORDPRESS
      APP_KEY: ${SERVICE_BASE64_APPKEY}
      SITE_URL: ${SERVICE_URL_WORDPRESS}
    """
    env = render_service_vars(compose, domain="wp.example.com")

    assert env["SERVICE_FQDN_WORDPRESS"] == "wp.example.com"
    assert env["SERVICE_URL_WORDPRESS"] == "https://wp.example.com"
    assert len(env["SERVICE_PASSWORD_MYSQL"]) == 24
    assert env["SERVICE_USER_MYSQL"].isalnum()
    assert env["SERVICE_BASE64_APPKEY"]


def test_render_service_vars_long_password_and_dedup():
    env = render_service_vars(
        "${SERVICE_PASSWORD_64_DB} ${SERVICE_PASSWORD_64_DB}", domain=""
    )
    assert len(env) == 1  # same token -> one value
    assert len(env["SERVICE_PASSWORD_64_DB"]) == 64  # _64_ variant is long


def test_shipped_catalog_loads_without_network():
    from app.services.app_catalog import CATALOG_PATH, load_catalog

    templates = load_catalog(CATALOG_PATH)
    assert len(templates) > 100
    slugs = {t.slug for t in templates}
    assert len(slugs) == len(templates)
    assert all(t.compose_b64 for t in templates)
    # Logos are plain file names the console serves itself, never remote URLs.
    assert all("/" not in t.logo for t in templates)


# ── Starting again after the server restarts ───────────────────────────────


def test_folders_beside_the_compose_file_become_volumes_of_the_app():
    # Compose would look for them in the panel's own folder, where its database is.
    doc = yaml.safe_load(
        normalize_compose_for_engine(
            """
services:
  app:
    image: x
    volumes:
      - ./data:/data
      - ./data/music:/music:ro
      - type: bind
        source: ./srv
        target: /srv
        is_directory: true
      - named:/n
  worker:
    image: x
    volumes: ["./data:/other"]
"""
        )
    )
    assert doc["services"]["app"]["volumes"] == [
        "files-data:/data", "files-data-music:/music:ro", "files-srv:/srv", "named:/n",
    ]
    assert doc["services"]["worker"]["volumes"] == ["files-data:/other"]
    assert doc["volumes"] == {"files-data": {}, "files-data-music": {}, "files-srv": {}, "named": {}}


def test_services_without_a_restart_rule_get_one():
    compose = """
services:
  web:
    image: nginx
  worker:
    image: worker
    restart: always
  migrate:
    image: worker
    restart: 'no'
"""
    services = yaml.safe_load(normalize_compose_for_engine(compose))["services"]
    assert {name: service["restart"] for name, service in services.items()} == {
        "web": "unless-stopped", "worker": "always", "migrate": "no",
    }


def test_a_service_others_wait_for_to_finish_runs_once():
    compose = """
services:
  app:
    image: app
    depends_on:
      setup:
        condition: service_completed_successfully
  setup:
    image: app
"""
    services = yaml.safe_load(normalize_compose_for_engine(compose))["services"]
    assert services["app"]["restart"] == "unless-stopped"
    assert "restart" not in services["setup"]


RUN_ONCE = {
    "affine/affine_migration", "buzz/minio-init", "elasticsearch-with-kibana/kibana-token-generator",
    "ente-photos-with-s3/minio-init", "forgejo-with-runner/runner-register",
    "forgejo-with-runner-with-mariadb/runner-register", "forgejo-with-runner-with-mysql/runner-register",
    "forgejo-with-runner-with-postgresql/runner-register", "formbricks/minio-init", "glitchtip/migrate",
    "hatchet/migration", "hatchet/setup-config", "hoppscotch/db-migration",
    "listmonk/listmonk-initial-database-setup", "penpot-with-s3/minio-init", "plane/migrator",
    "signoz/init-clickhouse", "signoz/telemetrystore-migrator", "supabase/minio-createbucket",
    "teable/teable-db-migrate", "vikunja/init",
}


def test_every_template_of_the_catalog_starts_again_after_a_restart():
    """Only helpers that do one thing and stop may stay stopped. A new one is named here."""
    once = set()
    for template in load_catalog():
        doc = yaml.safe_load(normalize_compose_for_engine(template.decoded_compose()))
        for name, service in doc["services"].items():
            if service.get("restart") not in ("always", "unless-stopped"):
                once.add(f"{template.slug}/{name}")
    assert once == RUN_ONCE
