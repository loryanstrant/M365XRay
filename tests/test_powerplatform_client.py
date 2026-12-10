"""The Graph client asks for each Power Platform host's own token scope, and Graph's on Graph's."""
from __future__ import annotations

import httpx

from worker.graph import GraphClient


class RecordingAuth:
    def __init__(self) -> None:
        self.scopes: list[list[str] | None] = []

    async def token(self, scopes=None) -> str:
        self.scopes.append(scopes)
        return "t"


async def test_token_scope_follows_the_host():
    auth = RecordingAuth()
    client = GraphClient(auth, transport=httpx.MockTransport(lambda r: httpx.Response(200, json={})))
    for url in ("https://api.bap.microsoft.com/providers/x", "https://api.powerapps.com/providers/x",
                "https://api.flow.microsoft.com/providers/x", "https://api.powerplatform.com/x", "/organization"):
        await client.request(url)
    assert auth.scopes == [["https://service.powerapps.com/.default"], ["https://service.powerapps.com/.default"],
                           ["https://service.flow.microsoft.com/.default"],
                           ["https://api.powerplatform.com/.default"], None]
    await client.aclose()
