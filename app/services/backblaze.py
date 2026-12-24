"""Backblaze B2: what a key may do, and what the bucket does with files that were deleted.

Asked once when a storage is connected and once a day, so nothing is remembered here. The files
themselves go there through restic.
"""

from base64 import b64encode
from dataclasses import dataclass

import httpx

from app.services.http import ProviderAPIError, request_json

AUTHORIZE = "https://api.backblazeb2.com/b2api/v3/b2_authorize_account"
SERVICE = "Backblaze"
DAYS_KEPT = 30

_NEEDED = {"listFiles", "readFiles", "writeFiles"}
_TOO_MUCH = {
    "deleteFiles": "This key can delete old versions. Make one without the right to delete.",
    "writeBuckets": "This key can change the bucket's rule. Make one without the right to change buckets.",
    "deleteBuckets": "This key can delete buckets. Make one without that right.",
    "writeKeys": "This key can make other keys. Make one without that right.",
    "writeBucketRetentions": "This key can change how long files are locked. Make one without that right.",
}


@dataclass(frozen=True, slots=True)
class StorageFacts:
    endpoint: str
    capabilities: frozenset[str]
    only_bucket: str
    # How long a deleted or overwritten file is kept. None: for good.
    days_kept: int | None
    # Rules that delete files nobody deleted.
    removes_files: bool

    def why_unusable(self) -> str:
        if not _NEEDED <= self.capabilities:
            return "This key can't read and write files."
        if self.removes_files:
            return "The bucket hides files by itself after some days. Take that rule away."
        return ""

    def why_unprotected(self, bucket: str) -> str:
        """Everything that lets somebody with the server's key destroy the backups. Empty when
        nothing does."""
        reasons = [said for right, said in _TOO_MUCH.items() if right in self.capabilities]
        if self.only_bucket != bucket:
            reasons.append("This key isn't limited to this bucket.")
        if self.days_kept is not None and self.days_kept < DAYS_KEPT:
            reasons.append(f"The bucket doesn't keep prior versions for {DAYS_KEPT} days.")
        return " ".join(reasons)


class Backblaze:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self.client = client

    async def look(self, key_id: str, secret: str, bucket: str) -> StorageFacts:
        basic = b64encode(f"{key_id}:{secret}".encode()).decode()
        account = await request_json(
            self.client, service=SERVICE, method="GET", url=AUTHORIZE,
            headers={"Authorization": f"Basic {basic}"},
        )
        try:
            storage = account["apiInfo"]["storageApi"]
            found = await request_json(
                self.client, service=SERVICE, method="POST",
                url=f"{storage['apiUrl']}/b2api/v3/b2_list_buckets",
                headers={"Authorization": account["authorizationToken"]},
                json_body={"accountId": account["accountId"], "bucketName": bucket},
            )
            buckets = found["buckets"]
            rules = (buckets[0].get("lifecycleRules") or []) if buckets else []
            facts = StorageFacts(
                endpoint=str(storage["s3ApiUrl"]),
                capabilities=frozenset(storage["capabilities"]),
                only_bucket=str(storage.get("bucketName") or ""),
                days_kept=min(
                    (int(r["daysFromHidingToDeleting"]) for r in rules
                     if r.get("daysFromHidingToDeleting")), default=None,
                ),
                removes_files=any(r.get("daysFromUploadingToHiding") for r in rules),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ProviderAPIError(service=SERVICE, message="Backblaze's answer couldn't be read.") from exc
        if not buckets:
            raise ProviderAPIError(
                service=SERVICE, message="There is no bucket of that name that this key may see.",
                status_code=404,
            )
        return facts
