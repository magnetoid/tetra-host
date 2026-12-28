"""How tools say what they take."""

CONFIRM = {
    "confirm": {
        "type": "boolean",
        "description": "Must be true. Ask the human operator before setting it.",
    }
}


def schema(properties: dict[str, dict] | None = None, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": properties or {}, "required": required or []}


def project_arg(description: str) -> dict[str, dict]:
    return {"project": {"type": "string", "description": description}}
