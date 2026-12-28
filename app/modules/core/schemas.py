"""What `/api/v1/status` answers."""

from pydantic import BaseModel


class StatusComponent(BaseModel):
    name: str
    status: str = "operational"  # operational | degraded | down
    detail: str = ""


class StatusResponse(BaseModel):
    overall: str = "operational"
    updated_at: str = ""
    components: list[StatusComponent] = []
