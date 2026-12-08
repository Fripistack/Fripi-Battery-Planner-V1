"""Veilig schrijven naar de warmtepomp (sinds 5.6.0).

Geen Home Assistant: de coordinator geeft de acties als functies mee, zodat het
ritueel los te testen is en ook voor andere warmtepompen werkt.

Ritueel
-------
1. Controle: de huidige waarde moet leesbaar zijn en binnen [min, max] liggen.
2. Openen: *Bediening toestaan* aan (als die er is), korte wachttijd.
3. Schrijven: precies één schrijfactie.
4. Teruglezen: wachten tot de warmtepomp de nieuwe waarde meldt (ESPHome leest elke
   ~10 s). Klopt het niet, dan nog één poging.
5. Sluiten: *Bediening toestaan* altijd weer uit, ook bij een fout (``finally``).
"""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass


@dataclass
class SchrijfUitkomst:
    gelukt: bool
    melding: str
    teruggelezen: float | None = None
    pogingen: int = 0


class WpSchrijver:
    def __init__(
        self,
        schrijf: Callable[[float], Awaitable[None]],
        lees: Callable[[], float | None],
        slaap: Callable[[float], Awaitable[None]],
        zet_bediening: Callable[[bool], Awaitable[None]] | None = None,
        *,
        min_waarde: float = 15.0,
        max_waarde: float = 45.0,
        wacht_open_s: float = 2.0,
        teruglees_s: float = 24.0,
        stap_s: float = 2.0,
        tolerantie: float = 0.25,
    ) -> None:
        self._schrijf = schrijf
        self._lees = lees
        self._slaap = slaap
        self._bediening = zet_bediening
        self.min_waarde = min_waarde
        self.max_waarde = max_waarde
        self.wacht_open_s = wacht_open_s
        self.teruglees_s = teruglees_s
        self.stap_s = stap_s
        self.tolerantie = tolerantie

    def _binnen(self, w: float | None) -> bool:
        return w is not None and self.min_waarde <= w <= self.max_waarde

    async def _wacht_op(self, doel: float) -> float | None:
        verstreken = 0.0
        w = self._lees()
        while verstreken < self.teruglees_s:
            await self._slaap(self.stap_s)
            verstreken += self.stap_s
            w = self._lees()
            if w is not None and abs(w - doel) <= self.tolerantie:
                return w
        return w

    async def schrijf_veilig(self, doel: float) -> SchrijfUitkomst:
        huidig = self._lees()
        if not self._binnen(huidig):
            return SchrijfUitkomst(False, f"Current value {huidig} unreadable or out of range – not writing")
        if not self._binnen(doel):
            return SchrijfUitkomst(False, f"Target {doel} outside {self.min_waarde:g}–{self.max_waarde:g} – not writing")
        geopend = False
        w: float | None = huidig
        pogingen = 0
        try:
            if self._bediening is not None:
                await self._bediening(True)
                geopend = True
                await self._slaap(self.wacht_open_s)
            for pogingen in (1, 2):
                await self._schrijf(doel)
                w = await self._wacht_op(doel)
                if w is not None and abs(w - doel) <= self.tolerantie:
                    return SchrijfUitkomst(True, f"{huidig:g} → {doel:g} °C, read back {w:g}", w, pogingen)
            return SchrijfUitkomst(False, f"Wrote {doel:g} twice, read back {w} – giving up", w, pogingen)
        except Exception as err:  # noqa: BLE001 - alles melden, bediening gaat hoe dan ook dicht
            return SchrijfUitkomst(False, f"Write failed: {err}", w, pogingen)
        finally:
            if geopend:
                try:
                    await self._bediening(False)
                except Exception:  # noqa: BLE001 - ESP zet hem na 60 s zelf uit (v0.12)
                    pass
