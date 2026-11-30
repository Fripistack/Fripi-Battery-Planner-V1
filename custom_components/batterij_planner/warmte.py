"""Zelflerend warmtepompmodel: verbruik en warmte per buitentemperatuur.

Losse module zonder Home Assistant en zonder entity-namen, zodat dezelfde code ook in
de Deye-integratie en bij andere warmtepompen werkt. De integratie geeft alleen
metingen (W, °C) en tijden door; de koppeling van rollen aan entities zit in de
integratie zelf.

Wat er geleerd wordt (per uur, uit gemeten waarden)
---------------------------------------------------
* Per buitentemperatuur-vak van 2 °C: het gemiddelde elektrische vermogen van de
  warmtepomp en (als er een warmtesensor is) de geleverde warmte. Daaruit volgen de
  COP per temperatuur en de warmtevraag van het huis per graad kouder.
* Een dagpatroon: per uur van de dag de verhouding werkelijk / verwacht. Zo leert het
  model bijvoorbeeld een nachtverlaging of een ochtendpiek.
* Een eenvoudig gemiddelde per uur van de dag, voor als er geen temperatuur bekend is.

Voorspellen
-----------
Met een buitentemperatuur (uit de weersvoorspelling) geeft ``voorspel_w`` het
verwachte elektrische vermogen. Binnen het geleerde temperatuurbereik wordt tussen de
vakken geïnterpoleerd, daarbuiten wordt een rechte lijn door de geleerde vakken
doorgetrokken (graaddagen-idee: kouder = lineair meer). Nooit negatief, en nooit meer
dan ``max_w``.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

VAK_BREEDTE = 2.0
VAK_MIN = -20.0  # ondergrens eerste vak
AANTAL_VAKKEN = 22  # -20 .. +24 °C
MIN_METINGEN_VAK = 3  # uren voordat een vak meetelt
ALPHA_VAK = 0.1
ALPHA_UUR = 0.05
ALPHA_GEMIDDELD = 0.1
MIN_DEKKING_S = 1800  # minimaal een half uur gemeten in een uur
PATROON_MIN, PATROON_MAX = 0.3, 3.0
MIN_VOOR_PATROON_W = 100.0  # pas patroon leren als er iets te verwachten valt


def vak_index(temp: float) -> int:
    i = int((temp - VAK_MIN) // VAK_BREEDTE)
    return min(AANTAL_VAKKEN - 1, max(0, i))


def vak_midden(i: int) -> float:
    return VAK_MIN + (i + 0.5) * VAK_BREEDTE


def lineaire_fit(punten: list[tuple[float, float, float]]) -> tuple[float, float] | None:
    """Gewogen kleinste kwadraten y = a + b·x. punten = (x, y, gewicht)."""
    sw = sum(g for _, _, g in punten)
    if sw <= 0 or len(punten) < 2:
        return None
    mx = sum(x * g for x, _, g in punten) / sw
    my = sum(y * g for _, y, g in punten) / sw
    sxx = sum(g * (x - mx) ** 2 for x, _, g in punten)
    if sxx < 1e-9:
        return None
    sxy = sum(g * (x - mx) * (y - my) for x, y, g in punten)
    b = sxy / sxx
    return my - b * mx, b


class Integrator:
    """Tijdgewogen gemiddelde van een meetwaarde binnen een periode."""

    def __init__(self) -> None:
        self.integraal = 0.0
        self.duur = 0.0
        self.waarde: float | None = None
        self._t: datetime | None = None

    def meting(self, waarde: float | None, t: datetime) -> None:
        if self.waarde is not None and self._t is not None:
            dt = (t - self._t).total_seconds()
            # waarden die lang gelijk blijven geven geen nieuwe events: tot iets meer
            # dan een uur gewoon meetellen (het uur wordt elk heel uur afgesloten)
            if 0 < dt <= 3900:
                self.integraal += self.waarde * dt
                self.duur += dt
        self.waarde = waarde
        self._t = t

    def gemiddelde(self, t: datetime, min_s: float) -> float | None:
        """Sluit de periode af en geeft het gemiddelde (None bij te weinig dekking)."""
        self.meting(self.waarde, t)
        gem = self.integraal / self.duur if self.duur >= min_s else None
        self.integraal = 0.0
        self.duur = 0.0
        return gem


class WarmteModel:
    """Leert en voorspelt het elektrische verbruik van een warmtepomp."""

    def __init__(self, max_w: float = 6000.0) -> None:
        self.max_w = max_w
        self.elek: list[float] = [0.0] * AANTAL_VAKKEN
        self.warmte: list[float] = [0.0] * AANTAL_VAKKEN
        self.n: list[int] = [0] * AANTAL_VAKKEN
        self.n_warmte: list[int] = [0] * AANTAL_VAKKEN
        self.patroon: list[float] = [1.0] * 24
        self.gemiddeld: list[float] = [0.0] * 24
        self.n_gemiddeld: list[int] = [0] * 24
        self.uren_geleerd = 0

    # ------------------------------------------------------------ opslag
    def naar_dict(self) -> dict[str, Any]:
        return {
            "elek": [round(v, 1) for v in self.elek],
            "warmte": [round(v, 1) for v in self.warmte],
            "n": self.n,
            "n_warmte": self.n_warmte,
            "patroon": [round(v, 3) for v in self.patroon],
            "gemiddeld": [round(v, 1) for v in self.gemiddeld],
            "n_gemiddeld": self.n_gemiddeld,
            "uren_geleerd": self.uren_geleerd,
        }

    def van_dict(self, data: dict[str, Any] | None) -> None:
        if not isinstance(data, dict):
            return
        for naam, lengte in (("elek", AANTAL_VAKKEN), ("warmte", AANTAL_VAKKEN), ("n", AANTAL_VAKKEN),
                             ("n_warmte", AANTAL_VAKKEN), ("patroon", 24), ("gemiddeld", 24), ("n_gemiddeld", 24)):
            waarde = data.get(naam)
            if isinstance(waarde, list) and len(waarde) == lengte:
                try:
                    setattr(self, naam, [type(getattr(self, naam)[0])(x) for x in waarde])
                except (TypeError, ValueError):
                    pass
        try:
            self.uren_geleerd = int(data.get("uren_geleerd") or 0)
        except (TypeError, ValueError):
            pass

    # ------------------------------------------------------------ leren
    def uur_meting(self, uur: int, elek_w: float | None, temp: float | None, warmte_w: float | None = None) -> bool:
        """Eén gemeten uur verwerken. Geeft True als het model is bijgewerkt."""
        if elek_w is None or not 0 <= uur < 24:
            return False
        elek_w = min(max(0.0, elek_w), self.max_w)
        # gemiddelde per uur van de dag (reserve zonder temperatuur)
        a = max(ALPHA_GEMIDDELD, 1.0 / (self.n_gemiddeld[uur] + 1))
        self.gemiddeld[uur] = self.gemiddeld[uur] * (1 - a) + elek_w * a
        self.n_gemiddeld[uur] = min(self.n_gemiddeld[uur] + 1, 1000)
        if temp is None:
            return True
        # dagpatroon: verhouding met wat het temperatuurmodel vóór deze meting verwachtte
        verwacht = self._temp_w(temp)
        if verwacht is not None and verwacht >= MIN_VOOR_PATROON_W:
            r = min(PATROON_MAX, max(PATROON_MIN, elek_w / verwacht))
            self.patroon[uur] = self.patroon[uur] * (1 - ALPHA_UUR) + r * ALPHA_UUR
        i = vak_index(temp)
        a = max(ALPHA_VAK, 1.0 / (self.n[i] + 1))
        self.elek[i] = self.elek[i] * (1 - a) + elek_w * a
        self.n[i] = min(self.n[i] + 1, 10000)
        if warmte_w is not None and warmte_w >= 0:
            a = max(ALPHA_VAK, 1.0 / (self.n_warmte[i] + 1))
            self.warmte[i] = self.warmte[i] * (1 - a) + warmte_w * a
            self.n_warmte[i] = min(self.n_warmte[i] + 1, 10000)
        self.uren_geleerd += 1
        return True

    # ------------------------------------------------------------ voorspellen
    def _geleerd(self, waarden: list[float], tellers: list[int]) -> list[tuple[float, float, float]]:
        return [
            (vak_midden(i), waarden[i], float(min(tellers[i], 50)))
            for i in range(AANTAL_VAKKEN)
            if tellers[i] >= MIN_METINGEN_VAK
        ]

    def _temp_w(self, temp: float, waarden: list[float] | None = None, tellers: list[int] | None = None) -> float | None:
        """Vermogen bij deze buitentemperatuur, zonder dagpatroon."""
        punten = self._geleerd(waarden or self.elek, tellers or self.n)
        if not punten:
            return None
        if len(punten) == 1:
            return punten[0][1]
        xs = [p[0] for p in punten]
        if xs[0] <= temp <= xs[-1]:
            for (x0, y0, _), (x1, y1, _) in zip(punten, punten[1:]):
                if x0 <= temp <= x1:
                    f = (temp - x0) / (x1 - x0)
                    return max(0.0, y0 + (y1 - y0) * f)
        fit = lineaire_fit(punten)
        if fit is None or fit[1] > 0:
            # geen bruikbare helling (warmer = méér verbruik klopt niet): dichtstbijzijnde vak
            dichtst = min(punten, key=lambda p: abs(p[0] - temp))
            return dichtst[1]
        a, b = fit
        # doortrekken vanaf het dichtstbijzijnde geleerde vak, met de helling van de fit
        rand = punten[0] if temp < xs[0] else punten[-1]
        return min(self.max_w, max(0.0, rand[1] + b * (temp - rand[0])))

    def voorspel_w(self, uur: int, temp: float | None) -> float | None:
        """Verwacht elektrisch vermogen (W) in dit uur van de dag bij deze temperatuur.

        Zonder temperatuur: het geleerde gemiddelde voor dit uur. None als er nog
        niets geleerd is (dan rekent de planner zonder apart warmtepompverbruik).
        """
        if temp is not None:
            w = self._temp_w(temp)
            if w is not None:
                return min(self.max_w, w * self.patroon[uur % 24])
        if self.n_gemiddeld[uur % 24] >= MIN_METINGEN_VAK:
            return self.gemiddeld[uur % 24]
        return None

    # ------------------------------------------------------------ inzicht
    def cop_per_temp(self) -> dict[str, float]:
        uit = {}
        for i in range(AANTAL_VAKKEN):
            if self.n[i] >= MIN_METINGEN_VAK and self.n_warmte[i] >= MIN_METINGEN_VAK and self.elek[i] > 50:
                uit[f"{vak_midden(i):g}"] = round(self.warmte[i] / self.elek[i], 2)
        return uit

    def verbruik_per_temp(self) -> dict[str, float]:
        return {f"{vak_midden(i):g}": round(self.elek[i]) for i in range(AANTAL_VAKKEN) if self.n[i] >= MIN_METINGEN_VAK}

    def helling_w_per_graad(self, warmte: bool = False) -> float | None:
        """Hoeveel W (elektrisch of warmte) er per graad kouder bij komt."""
        punten = self._geleerd(self.warmte, self.n_warmte) if warmte else self._geleerd(self.elek, self.n)
        fit = lineaire_fit(punten)
        return round(-fit[1], 1) if fit else None

    def status(self) -> dict[str, Any]:
        return {
            "uren_geleerd": self.uren_geleerd,
            "verbruik_w_per_temp": self.verbruik_per_temp(),
            "cop_per_temp": self.cop_per_temp(),
            "extra_verbruik_w_per_graad_kouder": self.helling_w_per_graad(),
            "warmtevraag_w_per_graad_kouder": self.helling_w_per_graad(warmte=True),
            "dagpatroon": [round(v, 2) for v in self.patroon],
        }


def temperaturen_uit_forecast(items: list[dict] | None, parse) -> dict[datetime, float]:
    """Uurtemperaturen uit een weather.get_forecasts-antwoord. parse: str -> aware datetime."""
    uit: dict[datetime, float] = {}
    for it in items or []:
        try:
            t = parse(it.get("datetime"))
            temp = float(it.get("temperature"))
        except (TypeError, ValueError, AttributeError):
            continue
        if t is not None:
            uit[t.replace(minute=0, second=0, microsecond=0)] = temp
    return uit


def temp_op(temps: dict[datetime, float], t: datetime) -> float | None:
    """Temperatuur in het uur van t; anders het dichtstbijzijnde uur binnen 3 uur."""
    uur = t.replace(minute=0, second=0, microsecond=0)
    if uur in temps:
        return temps[uur]
    beste, afstand = None, 3 * 3600 + 1
    for k, v in temps.items():
        d = abs((k - uur).total_seconds())
        if d < afstand:
            beste, afstand = v, d
    return beste
