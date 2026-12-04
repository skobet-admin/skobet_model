"""NFL QB passing-props pipeline.

Two LLM stages (Passing Research, Arbiter) and one deterministic lines job.
Stages hand off JSON files only.
"""

__version__ = "1.0.0"
