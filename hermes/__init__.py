"""Hermes — self-contained bug-analysis agent. Hook in via analyze() and record_feedback()."""
from hermes.agent import analyze
from hermes.episodes import record_feedback

__all__ = ["analyze", "record_feedback"]
