"""workloads.py — Catálogo fijo de workloads, idiomas, ediciones y años de VS."""

from __future__ import annotations
from dataclasses import dataclass
from typing import List, Dict


@dataclass(frozen=True)
class Workload:
    id: str
    display_name: str
    estimated_gb: float


# Lista fija (los tamaños que mediste para VS Community 2026)
WORKLOADS: List[Workload] = [
    Workload("Microsoft.VisualStudio.Workload.CoreEditor",
             "Editor principal (CoreEditor)", 1.31),
    Workload("Microsoft.VisualStudio.Workload.ManagedDesktop",
             "Desarrollo de escritorio .NET", 5.21),
    Workload("Microsoft.VisualStudio.Workload.NativeDesktop",
             "Desarrollo de escritorio C++", 9.35),
    Workload("Microsoft.VisualStudio.Workload.ManagedGame",
             "Desarrollo de juegos con .NET", 3.61),
    Workload("Microsoft.VisualStudio.Workload.NativeGame",
             "Desarrollo de juegos con C++", 8.12),
    Workload("Microsoft.VisualStudio.Workload.NativeCrossPlat",
             "Desarrollo móvil C++", 2.50),
    Workload("Microsoft.VisualStudio.Workload.NativeMobile",
             "Desarrollo móvil C++ (legacy)", 4.61),
    Workload("Microsoft.VisualStudio.Workload.NetCrossPlat",
             "Desarrollo móvil .NET (MAUI)", 8.69),
    Workload("Microsoft.VisualStudio.Workload.NetWeb",
             "Desarrollo web ASP.NET", 7.58),
    Workload("Microsoft.VisualStudio.Workload.Node",
             "Desarrollo Node.js", 3.25),
    Workload("Microsoft.VisualStudio.Workload.Universal",
             "Desarrollo de la Plataforma universal de Windows", 12.0),
    Workload("Microsoft.VisualStudio.Workload.Python",
             "Desarrollo de Python", 2.5),
    Workload("Microsoft.VisualStudio.Workload.VisualStudioExtension",
             "Desarrollo de extensiones de Visual Studio", 4.0),
    Workload("Microsoft.VisualStudio.Workload.Office",
             "Desarrollo de Office/SharePoint", 5.0),
    Workload("Microsoft.VisualStudio.Workload.Azure",
             "Desarrollo de Azure", 6.0),
    Workload("Microsoft.VisualStudio.Workload.Data",
             "Almacenamiento y procesamiento de datos", 4.0),
    Workload("Microsoft.VisualStudio.Workload.DataScience",
             "Ciencia de datos y análisis", 5.0),
]

WORKLOAD_BY_ID: Dict[str, Workload] = {w.id: w for w in WORKLOADS}


# Idiomas oficiales de Visual Studio (lista fija)
LANGUAGES = [
    ("es-ES", "Español (España)"),
    ("en-US", "English (United States)"),
    ("fr-FR", "Français"),
    ("de-DE", "Deutsch"),
    ("it-IT", "Italiano"),
    ("pt-BR", "Português (Brasil)"),
    ("ja-JP", "日本語"),
    ("ko-KR", "한국어"),
    ("ru-RU", "Русский"),
    ("zh-CN", "中文 (简体)"),
    ("zh-TW", "中文 (繁體)"),
    ("pl-PL", "Polski"),
    ("tr-TR", "Türkçe"),
]


EDITIONS = [
    ("community", "Community"),
    ("professional", "Professional"),
    ("enterprise", "Enterprise"),
]


# Año → canal del bootstrapper (aka.ms/vs/{canal}/stable/vs_{edition}.exe)
YEARS = [
    (2019, "16"),
    (2022, "17"),
    (2026, "18"),
]


def bootstrapper_url(year: int, edition: str) -> str:
    """URL del bootstrapper para un año y edición dados."""
    channel = None
    for y, ch in YEARS:
        if y == year:
            channel = ch
            break
    if channel is None:
        raise ValueError(f"Año no soportado: {year}")
    edition = edition.lower()
    if edition not in ("community", "professional", "enterprise"):
        raise ValueError(f"Edición no soportada: {edition}")
    return f"https://aka.ms/vs/{channel}/stable/vs_{edition}.exe"