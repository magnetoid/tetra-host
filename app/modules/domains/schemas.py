"""What `/api/v1/domains` takes and answers."""

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from app.api.answers import ProviderSummary


class DomainRequest(BaseModel):
    project: str
    hostname: str


class DomainSummary(BaseModel):
    id: str
    project: str
    hostname: str
    status: str  # pending | verified
    txt_name: str = ""
    txt_value: str = ""
    cname_target: str = ""
    # ``status`` only says whether it was proven. This is whether it opens the app, and if not,
    # what is missing: app/modules/domains/state.py.
    state: str = ""  # waiting | connecting | live
    points_here: bool | None = None
    certificate: str = "unknown"  # active | waiting | none | unknown
    reason: str = ""


class RoutingStatus(BaseModel):
    """``works`` is null when nobody knows."""

    works: bool | None
    reason: str = ""


class ProjectAddresses(BaseModel):
    """The addresses of one app in a project, for the new console."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    app: str | None
    addresses: list[DomainSummary]
    # The one it got from the panel.
    automatic: str | None
    can_add: bool
    # Why a domain can't be added to this app.
    note: str = ""


class NewAddress(BaseModel):
    app: str
    hostname: str


class DomainServiceRef(BaseModel):
    name: str
    kind: str
    project_slug: str
    project_name: str
    environment_slug: str


class DomainHostnameSummary(BaseModel):
    id: str
    hostname: str
    status: str  # pending | verified
    stack: str
    service: DomainServiceRef | None = None


class DomainMailSummary(BaseModel):
    domain_name: str
    mailboxes: int
    aliases: int
    active: bool


class DomainZoneSummary(BaseModel):
    id: str
    status: str
    paused: bool


class DomainOverviewEntry(BaseModel):
    """One account-level domain (ADR 0019): its zone, mail and routed hostnames."""

    name: str
    zone: DomainZoneSummary | None = None
    mail: list[DomainMailSummary] = Field(default_factory=list)
    hostnames: list[DomainHostnameSummary] = Field(default_factory=list)


class DomainsOverviewResponse(BaseModel):
    providers: list[ProviderSummary]
    domains: list[DomainOverviewEntry]
