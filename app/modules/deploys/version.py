"""An image of an app, and everything it is started with."""

from collections.abc import Sequence
from dataclasses import dataclass

import yaml

from app.services.app_volumes import Volume
from app.services.edge import apply_edge
from app.services.limits import apply_resource_limits
from app.services.tenant_network import apply_tenant_network


def compose_for_image(
    image: str, port: int, env: dict[str, str] | None = None, volumes: Sequence[Volume] = (),
    fresh: dict[str, str] | None = None,
) -> str:
    """Minimal one-service compose wrapping a built image; edge labels applied separately.

    PORT is injected so Nixpacks-built apps (which listen on $PORT) bind the routed port.
    ``env`` (already-decrypted tenant vars) is layered on top; a user-supplied PORT is
    ignored so it can't override the router-assigned port. ``fresh`` has volumes without a name,
    by folder.
    """
    environment = [f"PORT={port}"]
    for key, value in (env or {}).items():
        if key == "PORT":
            continue
        # Compose would read $NAME as one of its own variables.
        environment.append(f"{key}={value}".replace("$", "$$"))
    app: dict[str, object] = {
        "image": image,
        "restart": "unless-stopped",
        "environment": environment,
        "expose": [str(port)],
    }
    compose: dict[str, object] = {"services": {"app": app}}
    mounts = [(v.name, v.path, {}) for v in volumes if v.attached]
    mounts += [
        (f"unnamed_{n}", folder, {"external": True, "name": name})
        for n, (folder, name) in enumerate((fresh or {}).items())
    ]
    if mounts:
        # The panel puts the image's files into the app's own. Docker would also give the folder
        # back to root, each time a container is made. The others are Docker's to fill.
        app["volumes"] = [
            {"type": "volume", "source": key, "target": folder}
            | ({} if about else {"volume": {"nocopy": True}})
            for key, folder, about in mounts
        ]
        compose["volumes"] = {key: about for key, _, about in mounts}
    return yaml.safe_dump(compose, sort_keys=False)


@dataclass(frozen=True, slots=True)
class Version:
    """An image, and everything it is started with."""

    project: str
    image: str
    port: int
    env: dict[str, str]
    volumes: list[Volume]
    # Those of a preview start empty.
    preview: bool
    own_hosts: list[str]
    network: str
    cpu: int
    mem: int

    def compose(self, *, public: bool, fresh: dict[str, str] | None = None) -> str:
        text = compose_for_image(self.image, self.port, self.env, self.volumes, fresh)
        if public:
            text = apply_edge(text, project=self.project, port=str(self.port))
        text = apply_resource_limits(text, cpu_millicores=self.cpu, mem_mb=self.mem)
        return apply_tenant_network(text, self.network)
