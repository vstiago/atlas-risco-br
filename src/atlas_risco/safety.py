"""Mandatory life-safety guardrails and banner helpers."""

from __future__ import annotations

from pydantic import BaseModel, Field

from atlas_risco.constants import EMERGENCY_CONTACTS, SAFETY_DISCLAIMER_PT


class SafetyNotice(BaseModel):
    """Non-removable life-safety notice attached to every response."""

    disclaimer_pt: str = Field(default=SAFETY_DISCLAIMER_PT)
    emergency_contacts: dict[str, str] = Field(
        default_factory=lambda: dict(EMERGENCY_CONTACTS)
    )


def default_safety_notice() -> SafetyNotice:
    return SafetyNotice()


def format_cli_safety_banner() -> str:
    return (
        "[AVISO DE SEGURANÇA DE VIDA] Ferramenta informativa não-oficial; ausência de polígono "
        "NÃO garante ausência de risco.\n"
        "Emergência: Defesa Civil 199 | Bombeiros 193 | SAMU 192 | Defesa Civil Alerta (Cell Broadcast)"
    )
