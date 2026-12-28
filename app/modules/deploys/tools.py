"""What deployments are done with."""

from app.config import get_settings
from app.services.builder import Builder
from app.services.docker_engine import DockerEngine
from app.services.health import HealthCheck
from app.services.registry import ImageRegistry


class Tools:
    def __init__(self) -> None:
        settings = get_settings()
        self.engine = DockerEngine(docker_bin=settings.docker_bin)
        self.builder = Builder(
            docker_bin=settings.docker_bin,
            nixpacks_bin=settings.nixpacks_bin,
            github_token=settings.github_token,
        )
        self.health = HealthCheck(self.engine)
        self.registry = ImageRegistry(url=settings.registry_url, docker_bin=settings.docker_bin)
        self.keep_images = settings.registry_keep_images
        self.base_domain = settings.apps_base_domain
        self.actions_enabled = settings.enable_provider_actions
