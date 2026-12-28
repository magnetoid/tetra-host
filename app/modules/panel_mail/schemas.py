from datetime import datetime

from pydantic import BaseModel


class PanelMailSetup(BaseModel):
    host: str
    port: int
    security: str
    username: str
    # A password is kept. It is never given back.
    has_password: bool
    # False after APP_SECRET changed: the kept password must be typed again.
    password_readable: bool
    from_address: str
    from_name: str
    reply_to: str
    enabled: bool
    # Where links in messages lead (CONSOLE_URL on the server). Empty: no message with a link is sent.
    console_url: str
    ready: bool


class MailSetupIn(BaseModel):
    host: str = ""
    port: int = 587
    security: str = "starttls"
    username: str = ""
    # Empty keeps the password that is kept.
    password: str = ""
    from_address: str = ""
    from_name: str = ""
    reply_to: str = ""
    enabled: bool = False


class TestResult(BaseModel):
    sent: bool
    # "Sent", or what the mail server said.
    answer: str


class MailMessage(BaseModel):
    id: str
    created_at: datetime
    to_address: str
    kind: str
    status: str
    tries: int
    last_error: str


class MailMessages(BaseModel):
    messages: list[MailMessage]
