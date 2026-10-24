"""C-owned real summary adapter; application registration remains explicit."""
from .service import GroundedSummaryService, SummaryFailure
from .provider import ChatCompletion, build_from_env

__all__ = ['GroundedSummaryService', 'SummaryFailure', 'ChatCompletion', 'build_from_env']
