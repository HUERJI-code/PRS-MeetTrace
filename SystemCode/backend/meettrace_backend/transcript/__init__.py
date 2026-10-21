"""B transcript merge: word-level speaker attribution into reviewable segments."""
from .merge import MergeConfig
from .service import TranscriptMergeService

__all__ = ['MergeConfig', 'TranscriptMergeService']
