"""Warmtepomp meeplannen: voorverwarmen in goedkope uren, uitstellen in dure uren.

Geen Home Assistant en geen entity-namen, zodat deze module ook in de Deye-planner
en bij andere warmtepompen te gebruiken is (sinds 5.6.0, vervangt warmtepomp.py).

Principe
--------
De planner verschuift alleen het setpoint (basis van de stooklijn) ten opzichte van
de waarde die de gebruiker heeft ingesteld:

* ``voorverwarmen``: basis + ``voorverwarm_k`` in de goedkoopste kwartieren vlak vóór
  een duur blok (of bij zonne-overschot met een volle thuisaccu);
* ``uitstellen``: basis − ``uitstel_k`` (de warmtepomp start dan niet) in het duurste
  blok van hooguit ``max_uitstel_min`` minuten;
* ``normaal``: de basis.

Een uitstelblok wordt alleen gepland als er vooraf voorverwarmd kan worden en het na
COP-verlies (hogere watertemperatuur) minstens ``min_voordeel`` €/kWh oplevert.
Tijdens het uitvoeren gaan comfort (kamertemperatuur binnen de band) en vorst altijd
vóór het plan (``live_stand``).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

NORMAAL = "normaal"
VOORVERWARMEN = "voorverwarmen"
UITSTELLEN = "uitstellen"
STANDEN = (NORMAAL, VOORVERWARMEN, UITSTELLEN)
KWARTIER = timedelta(minutes=15)


@dataclass
class PlanInstellingen:
    voorverwarm_k: float = 2.0  # K hoger setpoint bij voorverwarmen
    uitstel_k: float = 5.0  # K lager setpoint bij uitstellen (warmtepomp start dan niet)
    max_uitstel_min: float = 90.0  # langste uitstelblok
    voorverwarm_uren: float = 3.0  # venster vóór een uitstelblok waarin voorverwarmd wordt
    vorstgrens: float = 2.0  # °C buiten: daaronder nooit uitstellen
    comfortband: float = 1.0  # K rond het kamersetpoint
    cop_verlies_per_k: float = 0.025  # extra verbruik per K hogere watertemperatuur
    min_voordeel: float = 0.02  # €/kWh verschoven verbruik
    max_blokken_per_dag: int = 2
    min_tussen_blokken_uur: float = 4.0
    min_kwh: float = 0.1  # kleinere blokken zijn de schrijfacties niet waard
    pv_overschot_w: float = 1500.0  # voorverwarmen bij minstens zoveel zonne-overschot ...
    pv_min_soc: float = 90.0  # ... en een (bijna) volle thuisaccu
    # kamerthermostaat (optioneel, sinds 5.3.0)
    t6_verhoging: float = 0.5
    t6_verlaging: float = 0.5
    t6_min_temp: float = 17.0
    t6_max_temp: float = 22.0


@dataclass
class Kwartier:
    start: datetime
    prijs: float  # €/kWh afname
    wp_kwh: float  # verwacht warmtepompverbruik in dit kwartier
    buiten: float | None = None  # verwachte buitentemperatuur


@dataclass
class Blok:
    voor_start: datetime
    voor_eind: datetime
    uit_start: datetime
    uit_eind: datetime
    kwh: float = 0.0
    voordeel: float = 0.0

    def naar_dict(self) -> dict:
        return {
            "voor_start": self.voor_start.isoformat(),
            "voor_eind": self.voor_eind.isoformat(),
            "uit_start": self.uit_start.isoformat(),
            "uit_eind": self.uit_eind.isoformat(),
            "kwh": round(self.kwh, 2),
            "voordeel": round(self.voordeel, 3),
        }


@dataclass
class PlanResultaat:
    standen: list[str]
    wp_kwh: list[float]  # verschoven verbruiksprofiel (voor de accuplanner)
    blokken: list[Blok] = field(default_factory=list)

    @property
    def voordeel(self) -> float:
        return sum(b.voordeel for b in self.blokken)


def _gem(waarden: list[float], gewichten: list[float]) -> float:
    g = sum(gewichten)
    if g <= 1e-9:
        return sum(waarden) / max(1, len(waarden))
    return sum(w * x for w, x in zip(gewichten, waarden)) / g


def _goedkoopste_run(prijzen: list[float], van: int, tot: int, lengte: int) -> tuple[int, float] | None:
    """Goedkoopste aaneengesloten reeks van ``lengte`` kwartieren in [van, tot), bij gelijke prijs de laatste."""
    beste = None
    for i in range(van, tot - lengte + 1):
        gem = sum(prijzen[i : i + lengte]) / lengte
        if beste is None or gem <= beste[1] + 1e-9:  # gelijk: later = dichter bij het blok
            beste = (i, gem)
    return beste


def plan(kw: list[Kwartier], inst: PlanInstellingen, vast: list[Blok] | None = None) -> PlanResultaat:
    """Stand per kwartier + verschoven WP-verbruik.

    ``vast``: blokken die al begonnen zijn (voorverwarmen loopt); die blijven staan.
    """
    n = len(kw)
    standen = [NORMAAL] * n
    wp = [k.wp_kwh for k in kw]
    if n == 0:
        return PlanResultaat(standen, wp)
    prijzen = [k.prijs for k in kw]
    lengte = max(1, int(inst.max_uitstel_min // 15))
    venster = max(1, int(round(inst.voorverwarm_uren * 4)))
    bezet = [False] * n
    gekozen: list[Blok] = []
    idx = {k.start: i for i, k in enumerate(kw)}

    def index(t: datetime, standaard: int) -> int:
        if t in idx:
            return idx[t]
        if t <= kw[0].start:
            return 0
        return standaard

    verlies = 1.0 + inst.cop_verlies_per_k * inst.voorverwarm_k

    def zet(b: Blok, v0: int, v1: int, u0: int, u1: int) -> None:
        e = sum(wp[u0:u1])
        if v1 > v0:
            for i in range(v0, v1):
                standen[i] = VOORVERWARMEN
                wp[i] += e * verlies / (v1 - v0)
        for i in range(u0, u1):
            standen[i] = UITSTELLEN
            wp[i] = 0.0
        for i in range(v0, u1):
            bezet[i] = True
        b.kwh = e
        gekozen.append(b)

    # 1. vastgelegde blokken (al begonnen) laten staan
    for b in vast or []:
        if b.uit_eind <= kw[0].start:
            continue
        v0, v1 = index(b.voor_start, 0), index(b.voor_eind, 0)
        u0, u1 = index(b.uit_start, n), index(b.uit_eind, n)
        if u0 >= n:
            continue
        e = sum(wp[u0:u1])
        p_uit = _gem(prijzen[u0:u1], wp[u0:u1])
        p_voor = sum(prijzen[v0:v1]) / (v1 - v0) if v1 > v0 else 0.0
        b2 = Blok(b.voor_start, b.voor_eind, b.uit_start, b.uit_eind)
        b2.voordeel = e * p_uit - e * verlies * p_voor if v1 > v0 else e * p_uit
        zet(b2, v0, v1, u0, u1)

    # 2. kandidaten: elk venster van ``lengte`` kwartieren zonder vorst, met de
    #    goedkoopste aaneengesloten voorverwarmrun in de uren ervoor
    kandidaten: list[tuple[float, int, int, int]] = []
    for u0 in range(1, n - lengte + 1):
        u1 = u0 + lengte
        if any(k.buiten is not None and k.buiten < inst.vorstgrens for k in kw[u0:u1]):
            continue
        e = sum(wp[u0:u1])
        if e < inst.min_kwh:
            continue
        p_uit = _gem(prijzen[u0:u1], wp[u0:u1])
        run = _goedkoopste_run(prijzen, max(0, u0 - venster), u0, min(lengte, u0))
        if run is None:
            continue
        v0, p_voor = run
        voordeel = e * p_uit - e * verlies * p_voor
        if voordeel / e < inst.min_voordeel:
            continue
        kandidaten.append((voordeel, v0, v0 + min(lengte, u0), u0))

    # 3. gretig de beste kiezen: niet overlappend, max per dag, afstand tussen blokken
    kandidaten.sort(key=lambda x: -x[0])
    tussen = timedelta(hours=inst.min_tussen_blokken_uur)
    for voordeel, v0, v1, u0 in kandidaten:
        u1 = u0 + lengte
        if any(bezet[v0:u1]):
            continue
        dag = kw[u0].start.date()
        if sum(1 for b in gekozen if b.uit_start.date() == dag) >= inst.max_blokken_per_dag:
            continue
        if any(abs(kw[u0].start - b.uit_start) < tussen for b in gekozen):
            continue
        b = Blok(kw[v0].start, kw[v1 - 1].start + KWARTIER, kw[u0].start, kw[u1 - 1].start + KWARTIER,
                 voordeel=voordeel)
        zet(b, v0, v1, u0, u1)

    gekozen.sort(key=lambda b: b.uit_start)
    return PlanResultaat(standen, wp, gekozen)


def live_stand(
    gepland: str,
    inst: PlanInstellingen,
    *,
    kamer: float | None = None,
    kamer_doel: float | None = None,
    buiten: float | None = None,
    uitstel_minuten: float = 0.0,
    pv_overschot_w: float | None = None,
    accu_soc: float | None = None,
) -> tuple[str, str]:
    """Stand voor dit moment: het plan, maar comfort en vorst gaan altijd voor."""
    zon = (
        pv_overschot_w is not None
        and pv_overschot_w >= inst.pv_overschot_w
        and (accu_soc is None or accu_soc >= inst.pv_min_soc)
    )
    if gepland == UITSTELLEN:
        if buiten is not None and buiten < inst.vorstgrens:
            return NORMAAL, f"Outdoor {buiten:.1f} °C is below the frost limit – not postponing"
        if kamer is not None and kamer_doel is not None and kamer <= kamer_doel - inst.comfortband:
            return NORMAAL, f"Room {kamer:.1f} °C is at the bottom of the comfort band – heating again"
        if uitstel_minuten >= inst.max_uitstel_min:
            return NORMAAL, f"Postponed for {uitstel_minuten:.0f} min (maximum) – heating again"
        return UITSTELLEN, "Expensive block: heat pump postponed (pre-heated beforehand)"
    if gepland == VOORVERWARMEN or zon:
        if kamer is not None and kamer_doel is not None and kamer >= kamer_doel + inst.comfortband:
            return NORMAAL, f"Room {kamer:.1f} °C is at the top of the comfort band – not pre-heating"
        if gepland == VOORVERWARMEN:
            return VOORVERWARMEN, "Cheap hours before an expensive block: pre-heating"
        return VOORVERWARMEN, f"Solar surplus {pv_overschot_w:.0f} W and home battery full: pre-heating"
    return NORMAAL, "Normal setpoint"


def setpoint_doel(basis: float, stand: str, inst: PlanInstellingen, laag: float = 20.0, hoog: float = 45.0) -> float:
    """Gewenst setpoint voor een stand, afgerond op 0,5 en binnen [laag, hoog]."""
    doel = basis
    if stand == VOORVERWARMEN:
        doel = basis + inst.voorverwarm_k
    elif stand == UITSTELLEN:
        doel = basis - inst.uitstel_k
    doel = min(max(doel, laag), hoog)
    return round(doel * 2) / 2


def thermostaat_doel(inst: PlanInstellingen, basis: float, stand: str) -> float:
    """Setpoint kamerthermostaat: basis (van gebruiker/programma) ± verschuiving.

    Alleen de verschuiving wordt begrensd: een basis buiten min/max blijft staan.
    Een verschoven setpoint wordt afgerond op 0,5 °C (stapgrootte van de T6).
    """
    if stand == VOORVERWARMEN:
        doel = min(basis + inst.t6_verhoging, max(inst.t6_max_temp, basis))
    elif stand == UITSTELLEN:
        doel = max(basis - inst.t6_verlaging, min(inst.t6_min_temp, basis))
    else:
        return basis
    return round(doel * 2) / 2
