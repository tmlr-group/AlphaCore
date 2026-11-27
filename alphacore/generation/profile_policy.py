"""Explicit caller-owned policy hooks around the shared generation transport.

Core never chooses tool allowlists or local experiment ceilings. A caller that
selects a profile must provide every admission hook; missing hooks fail before
client construction or provider requests. Transport/lifecycle behavior remains
owned by the backend.
"""

from collections.abc import Mapping, Sequence
from typing import Any, Protocol

from .base import GenerationRequest, GenerationResponse


class ProfilePolicy(Protocol):
    def validate_transport(self, profile: Mapping, options: Mapping) -> None: ...
    def stable_profile(self, profile: Mapping) -> dict: ...
    def local_identity(
        self, profile: Mapping, base_url: str, *, execution_control=None
    ) -> dict: ...
    def validate_batch(self, profile: Mapping, requests: Sequence[GenerationRequest]) -> None: ...
    def check_deadline(self, profile: Mapping) -> None: ...
    def validate_response(
        self, profile: Mapping, response: GenerationResponse, identity: Mapping | None
    ) -> GenerationResponse: ...
    def request_options(
        self, profile: Mapping, request: GenerationRequest
    ) -> Mapping[str, Any]: ...
