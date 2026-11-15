"""Compatibility import for the shared Chat Assistant engine."""
import sys
from app.services import assistant_service
sys.modules[__name__] = assistant_service
