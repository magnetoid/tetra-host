"""What `/api/v1/mail` takes and answers."""

from pydantic import BaseModel, Field

from app.api.answers import ProviderSummary


class MailDomainSummary(BaseModel):
    domain_name: str
    mailboxes: int
    aliases: int
    quota_bytes: int
    active: bool


class MailboxSummary(BaseModel):
    username: str
    name: str
    domain: str
    quota_bytes: int
    quota_used_bytes: int = 0
    percent_used: int = 0
    messages: int
    active: bool


class MailResponse(BaseModel):
    providers: list[ProviderSummary]
    domains: list[MailDomainSummary]
    mailboxes: list[MailboxSummary]


class MailDomainCreateRequest(BaseModel):
    """``project`` is the address of the project it belongs to, "" for the team's own."""

    domain: str
    description: str = ""
    quota_mb: int = Field(default=10240, ge=1, le=1048576)
    project: str = ""


class MailDnsRecordReport(BaseModel):
    name: str
    record_type: str
    status: str  # created | failed | skipped
    detail: str = ""


class MailDomainCreateResponse(BaseModel):
    domain: str
    dkim_name: str = ""
    dkim_txt: str = ""
    relay_assigned: bool = False
    dns_zone: str = ""
    dns_records: list[MailDnsRecordReport] = []


class MailboxCreateRequest(BaseModel):
    local_part: str
    domain: str
    name: str = ""
    # Empty: the panel makes one and shows it once, in the answer.
    password: str = ""
    # At least 1: on Mailcow a size of 0 means no limit at all.
    quota_mb: int = Field(default=3072, ge=1, le=1048576)


class MailboxEditRequest(BaseModel):
    """Partial mailbox update — only supplied fields change. `password` resets the
    mailbox password when present; omit it to leave the password untouched. An empty
    `password` has the panel make a new one, shown once in the answer."""

    quota_mb: int | None = Field(default=None, ge=1, le=1048576)
    name: str | None = None
    active: bool | None = None
    # A typed one is checked in the handler (SHORT_PASSWORD): a validator's refusal would
    # send the typed password back in the answer.
    password: str | None = None


class MailboxChanged(BaseModel):
    """`password` is set only when the panel made it: shown this once, never again.
    A password someone typed is never sent back."""

    message: str
    username: str
    password: str = ""


class MailAppPasswordSummary(BaseModel):
    id: int
    name: str
    active: bool = True


class MailAppPasswordCreateRequest(BaseModel):
    app_name: str = Field(default="Tetra app password", max_length=100)


class MailAppPasswordCreateResponse(BaseModel):
    """The generated secret is returned ONCE — mailcow stores it hashed and never
    echoes it again."""

    app_name: str
    password: str


class MailQuarantineItem(BaseModel):
    id: int
    subject: str = ""
    sender: str = ""
    rcpt: str = ""
    score: float = 0.0
    created: int = 0


class MailQuarantineActionRequest(BaseModel):
    ids: list[int] = Field(min_length=1)
    action: str = Field(default="release")  # release | learnham | learnspam


class MailQuarantineDeleteRequest(BaseModel):
    ids: list[int] = Field(min_length=1)


class MailAliasCreateRequest(BaseModel):
    address: str
    goto: str


class MailAliasSummary(BaseModel):
    id: int
    address: str
    goto: str
    domain: str
    active: bool


class MailDkimResponse(BaseModel):
    domain: str
    dkim_name: str = ""
    dkim_txt: str = ""


class MailRelayhostCreateRequest(BaseModel):
    hostname: str
    username: str
    password: str


class MailRelayhostCreateResponse(BaseModel):
    ok: bool = True
    relayhost_id: int = 0


class MailRelayhostSummary(BaseModel):
    id: int
    hostname: str
    username: str
    active: bool = True
    used_by_domains: str = ""
