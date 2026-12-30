"""
Version numbers for each model's rules (accuracy plan, section 5, layer 1).

Rules change only by making a new version. Every ledger row stores the
version of the rules that made it, so the scoreboard never mixes versions.

To change a model's rules: edit the model, then bump its version here
(for example 1.0.0 -> 1.1.0) in the SAME commit, and note why below.

CHECK ON THE PC: the model keys below are taken from the plan (Gann SQ9,
Elliott Wave, 3-agent vote, DQN). Match them to the model names that
prediction_ledger/daily_run.py actually writes before turning this on.
"""

from __future__ import annotations

from typing import Dict, Mapping

RULES_VERSIONS: Dict[str, str] = {
    "gann_sq9": "1.0.0",
    "elliott_wave": "1.0.0",
    "three_agent_vote": "1.0.0",
    "dqn": "1.0.0",
    "physics_features": "physics-1.0.0",   # logged only, not in the vote
}

CHANGELOG = {
    "1.0.0": "Rules frozen at the start of the forward record (Phase 1).",
}


def rules_version(model: str) -> str:
    try:
        return RULES_VERSIONS[model]
    except KeyError:
        raise KeyError(f"No rules version for model '{model}'. Add it to RULES_VERSIONS "
                       f"before writing ledger rows for it.") from None


def stamp(row: Mapping, model_key: str = "model") -> dict:
    """Return a copy of a ledger row with its rules_version added."""
    out = dict(row)
    out["rules_version"] = rules_version(out[model_key])
    return out
