"""What `/api/v1/infra` takes and answers."""

from pydantic import BaseModel


class InfraServerCreateRequest(BaseModel):
    name: str
    server_type: str = ""  # empty = platform default (role-aware)
    image: str = ""
    location: str = ""
    role: str = "docker"  # "docker" (bare Docker bootstrap) | "mail" (dedicated Mailcow host)
    mail_hostname: str = ""  # required when role == "mail" — the MX-target FQDN, e.g. mail.example.com


class InfraServerSummary(BaseModel):
    id: int
    name: str
    status: str = ""
    server_type: str = ""
    ipv4: str = ""
    location: str = ""
    created: str = ""


class InfraServerCreated(BaseModel):
    server: InfraServerSummary
    action_status: str = ""  # success | error | running (bootstrap continues via cloud-init)
    root_password: str = ""  # shown once when no SSH key is attached — never stored
