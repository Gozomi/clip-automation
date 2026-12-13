"""Base classes for destination platform posters."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

from clip_automation.models import DestinationPlatform, PostResult, ProcessedClip


@dataclass
class PostConfig:
    """Configuration for a post."""
    title: str
    description: str
    hashtags: list[str]
    metadata: dict[str, Any] = None

    def __post_init__(self):
        if self.metadata is None:
            self.metadata = {}


class DestinationPoster(ABC):
    """Abstract base class for destination platform posters."""

    def __init__(self, config: dict[str, Any]):
        self.config = config

    @property
    @abstractmethod
    def platform(self) -> DestinationPlatform:
        """Platform identifier."""
        pass

    @abstractmethod
    async def post(self, clip: ProcessedClip, config: PostConfig) -> PostResult:
        """Post clip to platform. Returns result with success status and platform IDs."""
        pass

    @abstractmethod
    async def validate_credentials(self) -> bool:
        """Validate API credentials."""
        pass

    def build_post_config(self, clip: ProcessedClip, candidate_data: dict) -> PostConfig:
        """Build post configuration from clip and candidate data."""
        # Override in subclasses
        return PostConfig(
            title=candidate_data.get("title", ""),
            description=candidate_data.get("description", ""),
            hashtags=self.config.get("hashtags", []),
            metadata={
                "video_path": str(clip.file_path),
                "streamer": candidate_data.get("streamer", ""),
                "game": candidate_data.get("game", ""),
            },
        )
