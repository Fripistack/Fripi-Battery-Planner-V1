"""Coordinator: plan berekenen, verbruik leren en de omvormer aansturen."""
from __future__ import annotations

import asyncio
import logging
from dataclasses import fields
from datetime import date, datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import SUN_EVENT_SUNRISE, SUN_EVENT_SUNSET
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, State, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_change
from homeassistant.helpers.storage import Store
from homeassistant.helpers.sun import get_astral_event_date
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from . import optimizer, warmte, wp_plan, wp_schrijver
from .const import (
    CONF_WEER,
    CONF_WP_VERMOGEN,
    CONF_WP_WARMTE,
    CONF_WP_BEDIENING,
    CONF_WP_BUFFER,
    CONF_WP_BUITEN,
    CONF_WP_MAX_SCHRIJF,
    CONF_WP_MIN_TUSSEN,
    CONF_WP_TERUGVAL,
    CONF_WP_MIN_MINUTEN,
    CONF_WP_PV,
    CONF_WP_SETPOINT,
    CONF_WP_THERMOSTAAT,
    CONF_LAAD_EIND,
    CONF_LAAD_START,
    CONF_LAAD_STROOM,
    CONF_NOTIFY,
    CONF_ONTLAAD_EIND,
    CONF_ONTLAAD_START,
    CONF_ONTLAAD_STROOM,
    CONF_PRIJS_MORGEN,
    CONF_PRIJS_VANDAAG,
    CONF_PV_MORGEN,
    CONF_PV_REST,
    CONF_SOC,
    CONF_SOLCAST_MORGEN,
    CONF_SOLCAST_VANDAAG,
    CONF_SPANNING,
    CONF_VASTHOUDEN_STROOM,
    CONF_VERBRUIK,
    CONF_WERKMODUS,
    CONF_WERKMODUS_TOU,
    DOMAIN,
    GEEN_MELDING,
    NIET_WIJZIGEN,
    STANDAARD_INSTELLINGEN,
)
from .profiel import VerbruiksProfiel

_LOGGER = logging.getLogger(__name__)
ONGELDIG = ("unknown", "unavailable", "none", "")
FORECAST_GELDIG = timedelta(minutes=30)


class PlanFout(Exception):
    """Plan kan niet berekend worden (ontbrekende gegevens)."""


def _is_tijd(waarde: str) -> bool:
    """True voor een tijd als 'HH:MM:SS' (state van een time-entiteit)."""
    delen = waarde.split(":")
    return len(delen) == 3 and all(len(d) == 2 and d.isdigit() for d in delen)


def _float(state: State | None) -> float | None:
    if state is None or state.state in ONGELDIG:
        return None
    try:
        return float(state.state)
    except ValueError:
        return None


def _float_attr(state: State | None, naam: str) -> float | None:
    if state is None:
        return None
    try:
        return float(state.attributes.get(naam))
    except (TypeError, ValueError):
        return None


class BatterijPlannerCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Rekent elke 5 minuten (en bij nieuwe prijzen) het plan opnieuw uit."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=None)
        self.conf: dict[str, Any] = {**STANDAARD_INSTELLINGEN, **entry.data, **entry.options}
        self.actief = False
        self.wp_actief = False
        self.wp_laatste_actie: str | None = None
        # warmtepomp meeplannen (5.6.0): toestand wordt bewaard over herstarts
        self.wp: dict[str, Any] = {"basis": None, "geschreven": None, "handmatig": None, "stand": None,
                                   "stand_sinds": None, "laatste_schrijf": None, "teller": {"datum": None, "n": 0},
                                   "log": [], "vast": []}
        self.wp_plan: wp_plan.PlanResultaat | None = None
        self._wp_store: Store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.wp_sturing")
        self._wp_bezig = False
        self._bediening_aan_sinds: datetime | None = None
        self._wp_waakhond_gezien = False
        # kamerthermostaat: basis = setpoint van gebruiker/programma,
        # geschreven = wat de planner zelf heeft gezet (None = niet verschoven)
        self.t6_actief = False
        self.t6_basis: float | None = None
        self.t6_geschreven: float | None = None
        self._t6_laatste_schrijf: datetime | None = None
        self._t6_handmatig: str | None = None
        self.t6_laatste_actie: str | None = None
        self.profiel = VerbruiksProfiel(hass, entry.entry_id, float(self.conf["verbruik_fallback_w"]))
        # warmtepompverbruik: zelflerend model per buitentemperatuur (sinds 5.5.0)
        self.warmte = warmte.WarmteModel()
        self._warmte_store: Store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.warmte")
        self._wp_elek = warmte.Integrator()
        self._wp_warmte = warmte.Integrator()
        self._buiten = warmte.Integrator()
        self._profiel_gesplitst = False
        self._forecast: dict[datetime, float] = {}
        self._forecast_tijd: datetime | None = None
        self.wp_voorspelling: dict[str, Any] = {}
        self._modus_store: Store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.gebruiksmodus")
        self.gebruiksmodus: str = optimizer.GEBRUIKSMODI[0]
        self._lock = asyncio.Lock()
        self._unsubs: list = []
        self._melding_gepland = False
        self._laatste_melding: date | None = None
        self.laatste_schrijfacties: list[str] = []

    # ------------------------------------------------------------------ levensloop
    async def async_start(self) -> None:
        await self.profiel.async_load()
        data = await self._warmte_store.async_load() or {}
        self.warmte.van_dict(data.get("model"))
        self._profiel_gesplitst = bool(data.get("profiel_gesplitst"))
        if self.conf.get(CONF_WP_VERMOGEN) and not self._profiel_gesplitst:
            # het profiel leerde tot nu toe inclusief warmtepomp: snel opnieuw leren zonder
            self.profiel.herstart_leren()
            self._profiel_gesplitst = True
            await self._warmte_bewaar()
        await self._wp_state_laden()
        opgeslagen = await self._modus_store.async_load() or {}
        if opgeslagen.get("modus") in optimizer.GEBRUIKSMODI:
            self.gebruiksmodus = opgeslagen["modus"]
        verbruik = self.conf.get(CONF_VERBRUIK)
        nu = dt_util.now()
        self._wp_metingen(None, nu)
        self.profiel.meting(self._huis_w(), nu)
        self._unsubs.append(
            async_track_time_change(self.hass, self._tik_plan, minute=list(range(0, 60, 5)), second=20)
        )
        self._unsubs.append(
            async_track_time_change(self.hass, self._tik_kwartier, minute=[0, 15, 30, 45], second=0)
        )
        volg = [e for e in [verbruik] + [e for e, _ in self._wp_bronnen()] if e]
        if volg:
            self._unsubs.append(async_track_state_change_event(self.hass, volg, self._verbruik_event))
        if self.conf.get(CONF_PRIJS_MORGEN):
            self._unsubs.append(
                async_track_state_change_event(self.hass, [self.conf[CONF_PRIJS_MORGEN]], self._prijzen_event)
            )

    async def async_zet_gebruiksmodus(self, modus: str) -> None:
        """Gebruiksmodus wijzigen (select-entiteit); wordt bewaard over herstarts."""
        if modus not in optimizer.GEBRUIKSMODI:
            raise ValueError(modus)
        self.gebruiksmodus = modus
        await self._modus_store.async_save({"modus": modus})
        await self.async_request_refresh()

    async def async_stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        await self.profiel.async_save()
        await self._warmte_bewaar()
        e = self.conf.get(CONF_WP_BEDIENING)
        st = self.hass.states.get(e) if e else None
        if st is not None and st.state == "on":
            await self._bediening_uit(dt_util.now(), "integration stopped")

    async def _warmte_bewaar(self) -> None:
        await self._warmte_store.async_save(
            {"model": self.warmte.naar_dict(), "profiel_gesplitst": self._profiel_gesplitst}
        )

    # ------------------------------------------------------------------ warmtepomp-metingen
    def _wp_bronnen(self) -> list[tuple[str, warmte.Integrator]]:
        """(entity, integrator) voor vermogen, warmte en buitentemperatuur."""
        uit = []
        if self.conf.get(CONF_WP_VERMOGEN):
            uit.append((self.conf[CONF_WP_VERMOGEN], self._wp_elek))
            if self.conf.get(CONF_WP_WARMTE):
                uit.append((self.conf[CONF_WP_WARMTE], self._wp_warmte))
            for bron in (self.conf.get(CONF_WP_BUITEN), self.conf.get(CONF_WEER)):
                if bron:
                    uit.append((bron, self._buiten))
        return uit

    def _wp_metingen(self, entity_id: str | None, nu: datetime) -> None:
        """Integrators bijwerken (entity_id None = allemaal)."""
        waarde = {id(self._wp_elek): self._wp_w, id(self._wp_warmte): self._warmte_w, id(self._buiten): self._buiten_temp}
        gedaan = set()
        for bron, integ in self._wp_bronnen():
            if (entity_id is None or bron == entity_id) and id(integ) not in gedaan:
                integ.meting(waarde[id(integ)](), nu)
                gedaan.add(id(integ))

    def _buiten_temp(self) -> float | None:
        """Gemeten buitentemperatuur: sensor, anders de huidige waarde van de weer-entiteit."""
        t = _float(self.hass.states.get(self.conf.get(CONF_WP_BUITEN) or ""))
        if t is None:
            t = _float_attr(self.hass.states.get(self.conf.get(CONF_WEER) or ""), "temperature")
        return t

    def _wp_w(self) -> float | None:
        st = self.hass.states.get(self.conf.get(CONF_WP_VERMOGEN) or "")
        w = _float(st)
        if w is not None and (st.attributes.get("unit_of_measurement") or "W").lower() == "kw":
            w *= 1000.0
        return w

    def _warmte_w(self) -> float | None:
        st = self.hass.states.get(self.conf.get(CONF_WP_WARMTE) or "")
        w = _float(st)
        if w is not None and (st.attributes.get("unit_of_measurement") or "W").lower() == "kw":
            w *= 1000.0
        return w

    def _huis_w(self) -> float | None:
        """Huisverbruik voor het profiel: zonder warmtepomp als die apart gemeten wordt."""
        totaal = _float(self.hass.states.get(self.conf.get(CONF_VERBRUIK) or ""))
        if totaal is None or not self.conf.get(CONF_WP_VERMOGEN):
            return totaal
        wp = self._wp_w()
        if wp is None:
            # warmtepompmeting weg: dit stuk niet leren (anders vervuilt het profiel)
            return None
        return max(0.0, totaal - wp)

    def _wp_uur_afsluiten(self, now: datetime) -> None:
        elek = self._wp_elek.gemiddelde(now, warmte.MIN_DEKKING_S)
        warm = self._wp_warmte.gemiddelde(now, warmte.MIN_DEKKING_S)
        temp = self._buiten.gemiddelde(now, warmte.MIN_DEKKING_S)
        uur = (now - timedelta(minutes=1)).hour
        if self.warmte.uur_meting(uur, elek, temp, warm):
            self._warmte_store.async_delay_save(
                lambda: {"model": self.warmte.naar_dict(), "profiel_gesplitst": self._profiel_gesplitst}, 300
            )

    async def _haal_forecast(self, nu: datetime) -> None:
        """Uurvoorspelling van de buitentemperatuur ophalen (hooguit elk half uur)."""
        weer = self.conf.get(CONF_WEER)
        if not weer or (self._forecast_tijd and nu - self._forecast_tijd < FORECAST_GELDIG):
            return
        self._forecast_tijd = nu
        try:
            antwoord = await self.hass.services.async_call(
                "weather", "get_forecasts", {"entity_id": weer, "type": "hourly"},
                blocking=True, return_response=True,
            )
            items = ((antwoord or {}).get(weer) or {}).get("forecast") or []
        except Exception as err:  # noqa: BLE001 - zonder voorspelling rekent de planner gewoon door
            _LOGGER.debug("Batterij Planner: weersvoorspelling niet beschikbaar: %s", err)
            items = []
        temps = warmte.temperaturen_uit_forecast(items, lambda v: dt_util.parse_datetime(str(v)))
        if temps:
            self._forecast = {dt_util.as_local(k): v for k, v in temps.items()}
        elif self._forecast and max(self._forecast) < nu:
            self._forecast = {}

    def _wp_verwachting(self, momenten: list[datetime]) -> tuple[list[float | None], str]:
        """Verwacht warmtepompvermogen (W) per moment + de gebruikte bron."""
        if not self.conf.get(CONF_WP_VERMOGEN):
            return [None] * len(momenten), "geen"
        nu_temp = self._buiten_temp()
        uit: list[float | None] = []
        bronnen = set()
        for t in momenten:
            temp = warmte.temp_op(self._forecast, t) if self._forecast else None
            if temp is not None:
                bronnen.add("weersvoorspelling")
            elif nu_temp is not None:
                temp = nu_temp
                bronnen.add("huidige_temperatuur")
            w = self.warmte.voorspel_w(t.hour, temp)
            if w is not None and temp is None:
                bronnen.add("gemiddelde_per_uur")
            uit.append(w)
        if all(w is None for w in uit):
            return uit, "nog_niet_geleerd"
        volgorde = ("weersvoorspelling", "huidige_temperatuur", "gemiddelde_per_uur")
        return uit, "+".join(b for b in volgorde if b in bronnen)

    # ------------------------------------------------------------------ events
    async def _tik_plan(self, _now: datetime) -> None:
        await self.async_refresh()

    @callback
    def _tik_kwartier(self, now: datetime) -> None:
        self.profiel.afsluiten(now)
        if now.minute == 0 and self.conf.get(CONF_WP_VERMOGEN):
            self._wp_uur_afsluiten(now)

    @callback
    def _verbruik_event(self, event: Event[EventStateChangedData]) -> None:
        nu = dt_util.now()
        entity_id = event.data.get("entity_id") or getattr(event.data.get("new_state"), "entity_id", None)
        if entity_id:
            self._wp_metingen(entity_id, nu)
        self.profiel.meting(self._huis_w(), nu)

    @callback
    def _prijzen_event(self, event: Event[EventStateChangedData]) -> None:
        nieuw = event.data["new_state"]
        oud = event.data["old_state"]
        had = bool(oud and oud.attributes.get("prices"))
        heeft = bool(nieuw and nieuw.attributes.get("prices"))
        if heeft and not had:
            self._melding_gepland = True
            self.hass.async_create_task(self.async_request_refresh())

    # ------------------------------------------------------------------ update
    async def _async_update_data(self) -> dict[str, Any]:
        async with self._lock:
            nu = dt_util.now()
            try:
                resultaat = await self._bereken(nu)
            except PlanFout as err:
                resultaat = {"modus": "zelfverbruik", "fout": str(err)}
                _LOGGER.warning("Batterij Planner: %s -> zelfverbruik", err)
            except Exception:  # noqa: BLE001 - nooit de omvormer in een rare stand laten
                _LOGGER.exception("Batterij Planner: onverwachte fout bij berekenen")
                resultaat = {"modus": "zelfverbruik", "fout": "Unexpected error, see the Home Assistant log"}
            resultaat["bijgewerkt"] = nu
            resultaat["sturing_actief"] = self.actief
            if self.actief:
                await self._stuur(resultaat)
            try:
                resultaat["warmtepomp"] = await self._warmtepomp(nu, resultaat)
            except Exception:  # noqa: BLE001 - warmtepomp mag de accusturing nooit breken
                _LOGGER.exception("Batterij Planner: fout in warmtepompsturing")
                resultaat["warmtepomp"] = {"fout": "Unexpected error, see the Home Assistant log"}
            if self._melding_gepland and "fout" not in resultaat:
                self._melding_gepland = False
                await self._meld(resultaat)
            return resultaat

    def _instellingen(self) -> optimizer.Instellingen:
        namen = {f.name for f in fields(optimizer.Instellingen)}
        waarden = {}
        for k, v in self.conf.items():
            if k in namen and v is not None:
                if k == "saldering":
                    waarden[k] = v
                elif k in ("vermogen_stappen", "reserve_bij_ontladen"):
                    waarden[k] = bool(v)
                else:
                    waarden[k] = float(v)
        waarden["gebruiksmodus"] = self.gebruiksmodus
        waarden["verbruik_marge"] = self.profiel.verbruik_marge
        return optimizer.Instellingen(**waarden)

    def _kwh(self, entity_id: str | None) -> float:
        st = self.hass.states.get(entity_id) if entity_id else None
        waarde = _float(st)
        if waarde is None:
            return 0.0
        eenheid = (st.attributes.get("unit_of_measurement") or "kWh").lower()
        return waarde / 1000.0 if eenheid == "wh" else waarde

    def _attr_lijst(self, entity_id: str | None, naam: str) -> list:
        st = self.hass.states.get(entity_id) if entity_id else None
        waarde = st.attributes.get(naam) if st else None
        return list(waarde) if isinstance(waarde, (list, tuple)) else []

    async def _bereken(self, nu: datetime) -> dict[str, Any]:
        inst = self._instellingen()
        soc = _float(self.hass.states.get(self.conf.get(CONF_SOC) or ""))
        if soc is None:
            raise PlanFout("Battery SOC unavailable")
        tz = dt_util.get_default_time_zone()
        prijzen = [
            self._attr_lijst(self.conf.get(CONF_PRIJS_VANDAAG), "prices"),
            self._attr_lijst(self.conf.get(CONF_PRIJS_MORGEN), "prices"),
        ]
        slots = optimizer.bouw_slots(prijzen, nu, tz)
        if not slots:
            raise PlanFout("No prices available")

        optimizer.zet_terugleverprijs(slots, inst)
        per_dag = self.profiel.profiel_per_dag()
        optimizer.zet_verbruik(slots, self.profiel.werkdag, self.profiel.weekend, inst.verbruik_fallback_w, per_dag)
        await self._haal_forecast(nu)
        eind = slots[-1].eind
        na_horizon = [eind + timedelta(hours=h) for h in range(6)]
        wp_w, wp_bron = self._wp_verwachting([s.start for s in slots] + na_horizon)
        wp_slots, wp_na = wp_w[: len(slots)], wp_w[len(slots):]
        optimizer.zet_wp_verbruik(slots, wp_slots)
        self._wp_plan_bereken(slots, nu)
        # verwacht verbruik in de 6 uur na het eind van de horizon (wat de accu dan nog moet leveren)
        inst.reserve_na_horizon_kwh = sum(
            (per_dag[t.weekday()][t.hour] + (wp_na[h] or 0.0)) / 1000.0 for h, t in enumerate(na_horizon)
        )
        self.wp_voorspelling = self._wp_samenvatting(slots, wp_bron, nu)

        solcast = self._attr_lijst(self.conf.get(CONF_SOLCAST_VANDAAG), "detailedForecast") + self._attr_lijst(
            self.conf.get(CONF_SOLCAST_MORGEN), "detailedForecast"
        )
        if solcast and optimizer.zet_pv_solcast(slots, solcast, tz, inst.pv_factor):
            pv_bron = "solcast"
        else:
            pv_bron = "forecast_solar"
            vandaag = nu.date()
            totalen = {
                vandaag: self._kwh(self.conf.get(CONF_PV_REST)),
                vandaag + timedelta(days=1): self._kwh(self.conf.get(CONF_PV_MORGEN)),
            }
            zon: dict[date, tuple[datetime, datetime]] = {}
            for d in {s.start.date() for s in slots}:
                op = get_astral_event_date(self.hass, SUN_EVENT_SUNRISE, d)
                onder = get_astral_event_date(self.hass, SUN_EVENT_SUNSET, d)
                if op and onder:
                    zon[d] = (dt_util.as_local(op), dt_util.as_local(onder))
            optimizer.zet_pv_verdeeld(slots, totalen, zon, inst.pv_factor)

        resultaat = await self.hass.async_add_executor_job(optimizer.optimaliseer, slots, soc, inst)
        resultaat["pv_bron"] = pv_bron
        resultaat["leren"] = self.profiel.status()
        resultaat["wp_voorspelling"] = self.wp_voorspelling
        deel = (resultaat.get("vermogen_pct") or 100) / 100.0
        resultaat["laad_vermogen_w"] = round(inst.max_laad_w * deel)
        resultaat["ontlaad_vermogen_w"] = round(inst.max_ontlaad_w * deel)
        return resultaat

    def _wp_samenvatting(self, slots: list[optimizer.Slot], bron: str, nu: datetime) -> dict[str, Any]:
        """Verwacht warmtepompverbruik per dag + wat het model geleerd heeft."""
        per_dag: dict[str, float] = {}
        for s in slots:
            d = s.start.date().isoformat()
            per_dag[d] = per_dag.get(d, 0.0) + s.wp
        temps = {}
        for t, v in sorted(self._forecast.items()):
            if t >= nu - timedelta(hours=1) and len(temps) < 48:
                temps[t.strftime("%a %H:%M")] = v
        return {
            "bron": bron,
            "kwh_per_dag": {d: round(v, 1) for d, v in per_dag.items()},
            "kwh_horizon": round(sum(s.wp for s in slots), 1),
            "buiten_temp_nu": self._buiten_temp(),
            "voorspelling_temp": temps,
            **self.warmte.status(),
        }

    # ------------------------------------------------------------------ sturing
    async def async_naar_zelfverbruik(self) -> None:
        """Beide TOU-slots leegmaken (bij uitzetten van de sturing)."""
        async with self._lock:
            await self._stuur({"modus": "zelfverbruik"})

    def _schrijflijst(self, res: dict[str, Any]) -> list[tuple[str, str, Any]]:
        c = self.conf
        nu = dt_util.now()
        modus = res.get("modus", "zelfverbruik")
        if "fout" in res:
            modus = "zelfverbruik"
        start = f"{nu.hour:02d}:{(nu.minute // 15) * 15:02d}:00"
        einde = res.get("blok_einde")
        if isinstance(einde, datetime) and dt_util.as_local(einde).date() == nu.date():
            e = dt_util.as_local(einde)
            eind = f"{e.hour:02d}:{e.minute:02d}:00"
        else:
            eind = "23:59:00"
        spanning = float(c.get(CONF_SPANNING) or 51.2)
        laad_a = int(float(res.get("laad_vermogen_w", c["max_laad_w"])) / spanning)
        ontlaad_a = int(float(res.get("ontlaad_vermogen_w", c["max_ontlaad_w"])) / spanning)
        nul = "00:00:00"
        wis_laden = [("time", c.get(CONF_LAAD_START), nul), ("time", c.get(CONF_LAAD_EIND), nul)]
        wis_ontladen = [("time", c.get(CONF_ONTLAAD_START), nul), ("time", c.get(CONF_ONTLAAD_EIND), nul)]
        laad_start = self._lopende_start(c.get(CONF_LAAD_START), c.get(CONF_LAAD_EIND), start)
        ontlaad_start = self._lopende_start(c.get(CONF_ONTLAAD_START), c.get(CONF_ONTLAAD_EIND), start)
        if modus == "laden":
            lijst = wis_ontladen + [
                ("number", c.get(CONF_LAAD_STROOM), laad_a),
                ("time", c.get(CONF_LAAD_START), laad_start),
                ("time", c.get(CONF_LAAD_EIND), eind),
            ]
        elif modus == "vasthouden":
            lijst = wis_ontladen + [
                ("number", c.get(CONF_LAAD_STROOM), float(c.get(CONF_VASTHOUDEN_STROOM) or 0)),
                ("time", c.get(CONF_LAAD_START), laad_start),
                ("time", c.get(CONF_LAAD_EIND), eind),
            ]
        elif modus == "ontladen":
            lijst = wis_laden + [
                ("number", c.get(CONF_ONTLAAD_STROOM), ontlaad_a),
                ("time", c.get(CONF_ONTLAAD_START), ontlaad_start),
                ("time", c.get(CONF_ONTLAAD_EIND), eind),
            ]
        else:
            lijst = wis_laden + wis_ontladen
        werkmodus = c.get(CONF_WERKMODUS)
        tou = c.get(CONF_WERKMODUS_TOU)
        if modus != "zelfverbruik" and werkmodus and tou and tou != NIET_WIJZIGEN:
            lijst.insert(0, ("select", werkmodus, tou))
        return [item for item in lijst if item[1]]

    def _lopende_start(self, start_e: str | None, eind_e: str | None, nieuw: str) -> str:
        """Starttijd van een slot dat nu al loopt laten staan.

        Zonder dit zou de starttijd elk kwartier opnieuw naar het huidige kwartier
        geschreven worden zolang een blok duurt. De TOU-instellingen van Solis staan
        in niet-vluchtig geheugen, dus onnodige schrijfacties vermijden we. Een slot
        dat nu al loopt (start <= nu <= einde) werkt precies hetzelfde met de oude
        starttijd.
        """
        if not start_e or not eind_e:
            return nieuw
        st_start = self.hass.states.get(start_e)
        st_eind = self.hass.states.get(eind_e)
        if st_start is None or st_eind is None:
            return nieuw
        oud_start, oud_eind = st_start.state, st_eind.state
        if not (_is_tijd(oud_start) and _is_tijd(oud_eind)):
            return nieuw
        if oud_start < oud_eind and oud_start <= nieuw <= oud_eind:
            return oud_start
        return nieuw

    async def _stuur(self, res: dict[str, Any]) -> None:
        acties: list[str] = []
        for domein, entity_id, waarde in self._schrijflijst(res):
            st = self.hass.states.get(entity_id)
            if st is None or st.state == "unavailable":
                _LOGGER.warning("Batterij Planner: %s niet beschikbaar, overgeslagen", entity_id)
                continue
            try:
                if domein == "time":
                    if st.state == waarde:
                        continue
                    await self.hass.services.async_call(
                        "time", "set_value", {"entity_id": entity_id, "time": waarde}, blocking=True
                    )
                elif domein == "number":
                    huidig = _float(st)
                    if huidig is not None and abs(huidig - float(waarde)) < 0.5:
                        continue
                    await self.hass.services.async_call(
                        "number", "set_value", {"entity_id": entity_id, "value": waarde}, blocking=True
                    )
                else:
                    if st.state == waarde:
                        continue
                    await self.hass.services.async_call(
                        "select", "select_option", {"entity_id": entity_id, "option": waarde}, blocking=True
                    )
                acties.append(f"{entity_id} = {waarde}")
            except (HomeAssistantError, ValueError) as err:
                _LOGGER.error("Batterij Planner: schrijven naar %s mislukt: %s", entity_id, err)
        if acties:
            _LOGGER.info("Batterij Planner (%s): %s", res.get("modus"), ", ".join(acties))
            self.laatste_schrijfacties = acties

    # ------------------------------------------------------------------ melding
    async def _meld(self, res: dict[str, Any]) -> None:
        dienst = self.conf.get(CONF_NOTIFY)
        vandaag = dt_util.now().date()
        if not dienst or dienst == GEEN_MELDING or self._laatste_melding == vandaag:
            return
        morgen = vandaag + timedelta(days=1)
        regels = []
        for b in res.get("blokken", []):
            eind = dt_util.parse_datetime(b["eind"])
            if eind and dt_util.as_local(eind).date() >= morgen and b["modus"] != "zelfverbruik":
                start = dt_util.as_local(dt_util.parse_datetime(b["start"]))
                e = dt_util.as_local(eind)
                naam = {"vasthouden": "Hold", "laden": "Charge", "ontladen": "Discharge"}[b["modus"]]
                if 0 < b.get("vermogen_pct", 100) < 100:
                    naam += f" {b['vermogen_pct']}%"
                regels.append(
                    f"{start:%H:%M}–{e:%H:%M} {naam}: SOC {b['soc_start']:.0f}% → {b['soc_eind']:.0f}%, "
                    f"avg. price € {b['afname_gem']:.3f}/kWh"
                )
        domein, _, naam = dienst.partition(".")
        try:
            await self.hass.services.async_call(
                domein or "notify",
                naam,
                {
                    "title": f"🔋 Battery plan for tomorrow – expected € {res.get('besparing', 0):.2f} better than self-consumption only",
                    "message": "\n".join(regels) or "Tomorrow: self-consumption only, no charging or discharging planned.",
                },
                blocking=False,
            )
            self._laatste_melding = vandaag
        except HomeAssistantError as err:
            _LOGGER.error("Batterij Planner: melding versturen mislukt: %s", err)

    # ------------------------------------------------------------------ warmtepomp (5.6.0)
    def _wp_instellingen(self) -> wp_plan.PlanInstellingen:
        namen = {f.name for f in fields(wp_plan.PlanInstellingen)}
        waarden: dict[str, Any] = {}
        for k, v in self.conf.items():
            if k.startswith("wp_") and k[3:] in namen and v is not None:
                waarden[k[3:]] = int(float(v)) if k == "wp_max_blokken_per_dag" else float(v)
        return wp_plan.PlanInstellingen(**waarden)

    def _wp_huidig_setpoint(self, entity_id: str) -> float | None:
        st = self.hass.states.get(entity_id)
        if st is None:
            return None
        if entity_id.startswith(("climate.", "water_heater.")):
            try:
                return float(st.attributes.get("temperature"))
            except (TypeError, ValueError):
                return None
        return _float(st)

    async def _wp_schrijf(self, entity_id: str, temp: float) -> None:
        domein = entity_id.split(".", 1)[0]
        if domein in ("climate", "water_heater"):
            await self.hass.services.async_call(
                domein, "set_temperature", {"entity_id": entity_id, "temperature": temp}, blocking=True
            )
        else:
            await self.hass.services.async_call(
                "number", "set_value", {"entity_id": entity_id, "value": temp}, blocking=True
            )

    async def _wp_state_laden(self) -> None:
        d = await self._wp_store.async_load() or {}
        w = self.wp
        for k in ("basis", "geschreven", "handmatig", "stand", "laatste_schrijf", "stand_sinds", "geblokkeerd_tot"):
            if k in d:
                w[k] = d[k]
        w["teller"] = d.get("teller") or {"datum": None, "n": 0}
        w["log"] = list(d.get("log") or [])[-20:]
        w["vast"] = list(d.get("vast") or [])
        if self.t6_basis is None and d.get("t6_basis") is not None:
            self.t6_basis = d.get("t6_basis")
            self.t6_geschreven = d.get("t6_geschreven")

    def _wp_bewaar(self) -> None:
        data = {**self.wp, "t6_basis": self.t6_basis, "t6_geschreven": self.t6_geschreven}
        self._wp_store.async_delay_save(lambda: data, 5)

    @staticmethod
    def _tijd(waarde: Any) -> datetime | None:
        if not waarde:
            return None
        t = dt_util.parse_datetime(str(waarde))
        return dt_util.as_local(t) if t else None

    def _wp_vast(self) -> list[wp_plan.Blok]:
        uit = []
        for b in self.wp.get("vast") or []:
            try:
                uit.append(wp_plan.Blok(*(self._tijd(b[k]) for k in ("voor_start", "voor_eind", "uit_start", "uit_eind"))))
            except (KeyError, TypeError):
                continue
        return [b for b in uit if None not in (b.voor_start, b.voor_eind, b.uit_start, b.uit_eind)]

    def _wp_plan_bereken(self, slots: list[optimizer.Slot], nu: datetime) -> None:
        """Warmtepompplan over de prijshorizon; met meeplannen aan ook het verbruik verschuiven."""
        self.wp_plan = None
        if not self.conf.get(CONF_WP_SETPOINT) or not any(s.wp > 0 for s in slots):
            return
        inst = self._wp_instellingen()
        nu_temp = self._buiten_temp()
        kw = []
        for s in slots:
            t = warmte.temp_op(self._forecast, s.start) if self._forecast else None
            kw.append(wp_plan.Kwartier(s.start, s.afname, s.wp, nu_temp if t is None else t))
        vast = [b for b in self._wp_vast() if b.uit_eind > nu]
        self.wp_plan = wp_plan.plan(kw, inst, vast)
        if self.wp_actief:
            for s, nieuw in zip(slots, self.wp_plan.wp_kwh):
                s.verbruik += nieuw - s.wp
                s.wp = nieuw

    async def _warmtepomp(self, nu: datetime, res: dict[str, Any]) -> dict[str, Any] | None:
        setpoint_e = self.conf.get(CONF_WP_SETPOINT)
        t6_e = self.conf.get(CONF_WP_THERMOSTAAT)
        if not setpoint_e and not t6_e:
            return None
        inst = self._wp_instellingen()
        await self._wp_waakhond(nu)

        buiten = self._buiten_temp()
        pv = _float(self.hass.states.get(self.conf.get(CONF_WP_PV) or ""))
        verbruik = _float(self.hass.states.get(self.conf.get(CONF_VERBRUIK) or ""))
        overschot = (pv - verbruik) if pv is not None and verbruik is not None else None
        soc = _float(self.hass.states.get(self.conf.get(CONF_SOC) or ""))
        thermostaat = self.hass.states.get(t6_e or "")
        kamer = _float_attr(thermostaat, "current_temperature")
        kamer_doel = self.t6_basis if self.t6_basis is not None else _float_attr(thermostaat, "temperature")

        plan = self.wp_plan
        gepland = plan.standen[0] if plan and plan.standen else wp_plan.NORMAAL
        sinds = self._tijd(self.wp.get("stand_sinds"))
        uitstel_min = (nu - sinds).total_seconds() / 60 if self.wp.get("stand") == wp_plan.UITSTELLEN and sinds else 0.0
        stand, reden = wp_plan.live_stand(
            gepland, inst, kamer=kamer, kamer_doel=kamer_doel, buiten=buiten, uitstel_minuten=uitstel_min,
            pv_overschot_w=overschot, accu_soc=soc,
        )
        geblokkeerd = self._tijd(self.wp.get("geblokkeerd_tot"))
        if gepland == wp_plan.UITSTELLEN and stand == wp_plan.NORMAAL:
            # afgebroken (comfort, vorst of maximale duur): tot het eind van het blok niet opnieuw
            eind = max((self._tijd(v.get("uit_eind")) for v in self.wp["vast"]), default=None) or nu + timedelta(
                minutes=inst.max_uitstel_min
            )
            self.wp["vast"] = []
            self.wp["geblokkeerd_tot"] = eind.isoformat()
        elif geblokkeerd and nu < geblokkeerd and stand != wp_plan.NORMAAL and not self.wp["vast"]:
            stand, reden = wp_plan.NORMAAL, f"Previous block was stopped early – normal until {geblokkeerd:%H:%M}"
        # een blok dat begint met voorverwarmen vastleggen; afgebroken blokken loslaten
        if plan:
            for b in plan.blokken:
                if b.voor_start <= nu < b.uit_eind and stand != wp_plan.NORMAAL:
                    if all(v.get("uit_start") != b.uit_start.isoformat() for v in self.wp["vast"]):
                        self.wp["vast"].append(b.naar_dict())
        self.wp["vast"] = [v for v in self.wp["vast"] if (self._tijd(v.get("uit_eind")) or nu) > nu]
        if stand != self.wp.get("stand"):
            self.wp["stand"] = stand
            self.wp["stand_sinds"] = nu.isoformat()

        uit: dict[str, Any] = {
            "stand": stand,
            "gepland": gepland,
            "reden": reden,
            "buiten_temp": buiten,
            "kamer_temp": kamer,
            "kamer_doel": kamer_doel,
            "buffer_temp": _float(self.hass.states.get(self.conf.get(CONF_WP_BUFFER) or "")),
            "zon_overschot_w": None if overschot is None else round(overschot),
            "sturing_actief": self.wp_actief,
            "meekijken": not self.wp_actief,
            "laatste_actie": self.wp_laatste_actie,
            "schrijfacties_vandaag": self._wp_teller(nu),
            "blokken": [b.naar_dict() for b in plan.blokken] if plan else [],
            "voordeel_plan": round(plan.voordeel, 2) if plan else None,
            "plan": self._wp_plan_compact(res) if plan else [],
            "log": self.wp.get("log", [])[-10:],
        }
        if setpoint_e:
            await self._wp_setpoint(nu, setpoint_e, stand, inst, uit)
        if t6_e:
            try:
                uit["thermostaat"] = await self._thermostaat(nu, t6_e, thermostaat, inst, stand)
            except Exception:  # noqa: BLE001 - thermostaat mag de rest nooit breken
                _LOGGER.exception("Batterij Planner: fout in thermostaatsturing")
                uit["thermostaat"] = {"fout": "Unexpected error, see the Home Assistant log"}
        self._wp_bewaar()
        return uit

    def _wp_plan_compact(self, res: dict[str, Any]) -> list[list]:
        """Alleen de wisselingen: [[ms, stand], ...] voor het dashboard."""
        uit: list[list] = []
        slots = res.get("slots") or []
        vorige = None
        for rij, stand in zip(slots, self.wp_plan.standen if self.wp_plan else []):
            if stand != vorige:
                uit.append([rij[0], stand])
                vorige = stand
        return uit

    def _wp_teller(self, nu: datetime) -> int:
        t = self.wp.setdefault("teller", {"datum": None, "n": 0})
        if t.get("datum") != nu.date().isoformat():
            t["datum"], t["n"] = nu.date().isoformat(), 0
        return int(t.get("n") or 0)

    async def _wp_setpoint(
        self, nu: datetime, entity_id: str, stand: str, inst: wp_plan.PlanInstellingen, uit: dict
    ) -> None:
        """Setpoint 50 verschuiven t.o.v. de basis van de gebruiker (alleen met meeplannen aan)."""
        huidig = self._wp_huidig_setpoint(entity_id)
        uit["huidig_setpoint"] = huidig
        if huidig is None or not (15.0 <= huidig <= 45.0):
            uit["doel"] = None
            uit["fout"] = f"Heat pump setpoint unreadable or out of range ({huidig})"
            return
        w = self.wp
        if self._wp_bezig:
            uit["doel"] = w.get("geschreven") or w.get("basis")
            uit["basis"] = w.get("basis")
            uit["wacht"] = "Writing to the heat pump…"
            return
        # basis: het setpoint van de gebruiker. Wijkt de huidige waarde af van wat de
        # planner schreef (of van de basis als er niets geschreven is), dan is het
        # handmatig veranderd: dat wordt de nieuwe basis, tot de stand wisselt.
        geschreven = w.get("geschreven")
        if not self.wp_actief or w.get("basis") is None:
            w["basis"], w["geschreven"] = huidig, None
        elif geschreven is not None and abs(huidig - geschreven) >= 0.25:
            w["basis"], w["geschreven"], w["handmatig"] = huidig, None, stand
            self._wp_log(nu, f"Setpoint changed by hand to {huidig:g} °C – new base")
        elif geschreven is None and abs(huidig - w["basis"]) >= 0.25:
            w["basis"], w["handmatig"] = huidig, stand
            self._wp_log(nu, f"Setpoint changed by hand to {huidig:g} °C – new base")
        if w.get("handmatig") is not None and w["handmatig"] != stand:
            w["handmatig"] = None

        basis = float(w["basis"])
        doel = wp_plan.setpoint_doel(basis, stand, inst)
        uit["basis"] = basis
        uit["doel"] = doel
        await self._wp_terugval(basis)
        if not self.wp_actief:
            return
        if w.get("handmatig") is not None and w.get("geschreven") is None:
            uit["doel"] = huidig
            uit["wacht"] = "Setpoint changed by hand – waiting for the next change of plan"
            return
        if abs(huidig - doel) < 0.5:
            return
        terug_naar_basis = abs(doel - basis) < 0.25
        if not terug_naar_basis:
            laatste = self._tijd(w.get("laatste_schrijf"))
            min_tussen = timedelta(minutes=float(self.conf.get(CONF_WP_MIN_TUSSEN) or 0))
            if laatste and nu - laatste < min_tussen:
                uit["wacht_tot"] = (laatste + min_tussen).isoformat()
                return
            if self._wp_teller(nu) >= int(float(self.conf.get(CONF_WP_MAX_SCHRIJF) or 0)):
                uit["wacht"] = "Daily write limit reached – staying at the base setpoint"
                return
        self._wp_bezig = True
        self.hass.async_create_task(self._wp_schrijf_taak(entity_id, huidig, doel, basis, stand))

    async def _wp_schrijf_taak(self, entity_id: str, huidig: float, doel: float, basis: float, stand: str) -> None:
        """Het veilige schrijfritueel; loopt los van de plan-berekening (duurt tot ~50 s)."""
        bediening = self.conf.get(CONF_WP_BEDIENING)

        async def zet_bediening(aan: bool) -> None:
            await self.hass.services.async_call(
                "switch", "turn_on" if aan else "turn_off", {"entity_id": bediening}, blocking=True
            )

        schrijver = wp_schrijver.WpSchrijver(
            lambda v: self._wp_schrijf(entity_id, v),
            lambda: self._wp_huidig_setpoint(entity_id),
            self._slaap,
            zet_bediening if bediening else None,
            min_waarde=15.0,
            max_waarde=45.0,
        )
        nu = dt_util.now()
        try:
            uitkomst = await schrijver.schrijf_veilig(doel)
        finally:
            self._wp_bezig = False
        w = self.wp
        self._wp_teller(nu)
        w["teller"]["n"] = int(w["teller"].get("n") or 0) + 1
        w["laatste_schrijf"] = nu.isoformat()
        if uitkomst.gelukt:
            w["geschreven"] = None if abs(doel - basis) < 0.25 else doel
            self.wp_laatste_actie = f"{nu:%H:%M} {huidig:g} → {doel:g} °C ({stand})"
            self._wp_log(nu, f"{huidig:g} → {doel:g} °C ({stand}), read back {uitkomst.teruggelezen:g}")
            _LOGGER.info("Batterij Planner warmtepomp: %s", self.wp_laatste_actie)
        else:
            self._wp_log(nu, f"FAILED {huidig:g} → {doel:g} °C: {uitkomst.melding}")
            _LOGGER.error("Batterij Planner warmtepomp: %s – heat pump planning switched off", uitkomst.melding)
            self.wp_actief = False
            await self._meld_fout("Heat pump planning switched off", uitkomst.melding)
        self._wp_bewaar()
        self.async_update_listeners()

    async def _slaap(self, s: float) -> None:
        await asyncio.sleep(s)

    def _wp_log(self, nu: datetime, tekst: str) -> None:
        log = self.wp.setdefault("log", [])
        log.append(f"{nu:%d-%m %H:%M} {tekst}")
        del log[:-20]

    async def _wp_terugval(self, basis: float) -> None:
        """ESPHome-terugval (v0.12) gelijk houden aan de basis; dat getal zit alleen in de ESP."""
        e = self.conf.get(CONF_WP_TERUGVAL)
        if not e:
            return
        huidig = _float(self.hass.states.get(e))
        if huidig is None or abs(huidig - basis) < 0.25:
            return
        try:
            await self.hass.services.async_call("number", "set_value", {"entity_id": e, "value": basis}, blocking=True)
        except (HomeAssistantError, ValueError) as err:
            _LOGGER.warning("Batterij Planner: terugval-setpoint niet gezet: %s", err)

    async def _wp_waakhond(self, nu: datetime) -> None:
        """'Bediening toestaan' mag alleen aan staan terwijl de planner schrijft."""
        e = self.conf.get(CONF_WP_BEDIENING)
        if not e or self._wp_bezig:
            return
        st = self.hass.states.get(e)
        if st is None or st.state != "on":
            self._bediening_aan_sinds = None
            return
        if self._bediening_aan_sinds is None:
            self._bediening_aan_sinds = nu
        if nu - self._bediening_aan_sinds >= timedelta(minutes=2) or not self._wp_waakhond_gezien:
            await self._bediening_uit(nu, "watchdog")
        self._wp_waakhond_gezien = True

    async def _bediening_uit(self, nu: datetime, reden: str) -> None:
        e = self.conf.get(CONF_WP_BEDIENING)
        try:
            await self.hass.services.async_call("switch", "turn_off", {"entity_id": e}, blocking=True)
            self._wp_log(nu, f"'Allow control' switched off ({reden})")
            _LOGGER.warning("Batterij Planner: 'Bediening toestaan' uitgezet (%s)", reden)
        except (HomeAssistantError, ValueError) as err:
            _LOGGER.error("Batterij Planner: 'Bediening toestaan' uitzetten mislukt: %s", err)
        self._bediening_aan_sinds = None

    async def _meld_fout(self, titel: str, tekst: str) -> None:
        dienst = self.conf.get(CONF_NOTIFY)
        if not dienst or dienst == GEEN_MELDING:
            return
        domein, _, naam = dienst.partition(".")
        try:
            await self.hass.services.async_call(domein or "notify", naam, {"title": f"⚠️ {titel}", "message": tekst})
        except HomeAssistantError as err:
            _LOGGER.error("Batterij Planner: melding versturen mislukt: %s", err)

    async def _thermostaat(
        self,
        nu: datetime,
        entity_id: str,
        st: State | None,
        inst: wp_plan.PlanInstellingen,
        stand: str,
    ) -> dict[str, Any]:
        """Setpoint kamerthermostaat verschuiven (alleen met 'Control thermostat' aan)."""
        huidig = self._wp_huidig_setpoint(entity_id) if st is not None else None
        uit: dict[str, Any] = {
            "stand": stand,
            "huidig_setpoint": huidig,
            "kamer_temp": _float_attr(st, "current_temperature"),
            "sturing_actief": self.t6_actief,
            "laatste_actie": self.t6_laatste_actie,
        }
        if huidig is None:
            uit["fout"] = "Thermostat setpoint unavailable"
            return uit
        # wijkt het setpoint af van wat de planner schreef, dan heeft de gebruiker of
        # het thermostaatprogramma het veranderd: dat wordt de nieuwe basis, en de
        # planner laat het met rust tot de stand verandert
        if self.t6_geschreven is None or self.t6_basis is None:
            self.t6_basis = huidig
            self.t6_geschreven = None
        elif abs(huidig - self.t6_geschreven) >= 0.25:
            self.t6_basis = huidig
            self.t6_geschreven = None
            self._t6_handmatig = stand
        if self._t6_handmatig is not None and self._t6_handmatig != stand:
            self._t6_handmatig = None

        # de buffersturing is de hefboom; met meeplannen aan blijft de T6 op zijn basis
        t6_stand = wp_plan.NORMAAL if (self.wp_actief and self.conf.get(CONF_WP_SETPOINT)) else stand
        doel = wp_plan.thermostaat_doel(inst, self.t6_basis, t6_stand)
        uit["basis"] = self.t6_basis
        uit["doel"] = doel
        if t6_stand != stand:
            uit["wacht"] = "Heat pump planning is on – thermostat stays at its own setpoint"
        if self._t6_handmatig is not None and self.t6_geschreven is None:
            uit["doel"] = huidig
            uit["wacht"] = "Setpoint changed by user or schedule – waiting for the next change of plan"
            return uit
        if not self.t6_actief or abs(huidig - doel) < 0.25:
            return uit
        min_min = float(self.conf.get(CONF_WP_MIN_MINUTEN) or 0)
        if self._t6_laatste_schrijf and (nu - self._t6_laatste_schrijf) < timedelta(minutes=min_min):
            uit["wacht_tot"] = (self._t6_laatste_schrijf + timedelta(minutes=min_min)).isoformat()
            return uit
        try:
            await self.hass.services.async_call(
                "climate", "set_temperature", {"entity_id": entity_id, "temperature": doel}, blocking=True
            )
        except (HomeAssistantError, ValueError) as err:
            _LOGGER.error("Batterij Planner: thermostaat-setpoint schrijven mislukt: %s", err)
            return uit
        self._t6_laatste_schrijf = nu
        self.t6_geschreven = None if abs(doel - self.t6_basis) < 0.25 else doel
        self.t6_laatste_actie = f"{nu:%H:%M} {huidig:g} → {doel:g} °C ({t6_stand})"
        uit["laatste_actie"] = self.t6_laatste_actie
        _LOGGER.info("Batterij Planner thermostaat: %s", self.t6_laatste_actie)
        return uit

    async def async_t6_normaal(self) -> None:
        """Bij uitzetten van de thermostaatsturing: terug naar het setpoint van de gebruiker."""
        entity_id = self.conf.get(CONF_WP_THERMOSTAAT)
        basis, geschreven = self.t6_basis, self.t6_geschreven
        self.t6_geschreven = None
        self._t6_handmatig = None
        if not entity_id or basis is None or geschreven is None:
            return
        huidig = self._wp_huidig_setpoint(entity_id)
        # alleen terugzetten als het setpoint nog staat zoals de planner het zette
        if huidig is None or abs(huidig - geschreven) >= 0.25:
            return
        try:
            await self.hass.services.async_call(
                "climate", "set_temperature", {"entity_id": entity_id, "temperature": basis}, blocking=True
            )
            self._t6_laatste_schrijf = dt_util.now()
            self.t6_laatste_actie = f"{dt_util.now():%H:%M} {huidig:g} → {basis:g} °C (control switched off)"
        except (HomeAssistantError, ValueError) as err:
            _LOGGER.error("Batterij Planner: thermostaat-setpoint schrijven mislukt: %s", err)

    async def async_wp_normaal(self) -> None:
        """Bij uitzetten van meeplannen: terug naar de basis van de gebruiker (veilig ritueel)."""
        setpoint_e = self.conf.get(CONF_WP_SETPOINT)
        w = self.wp
        basis, geschreven = w.get("basis"), w.get("geschreven")
        w["vast"], w["handmatig"] = [], None
        if not setpoint_e or basis is None or geschreven is None:
            w["geschreven"] = None
            return
        huidig = self._wp_huidig_setpoint(setpoint_e)
        # alleen terugzetten als het setpoint nog staat zoals de planner het zette
        if huidig is None or abs(huidig - geschreven) >= 0.25 or self._wp_bezig:
            w["geschreven"] = None
            return
        self._wp_bezig = True
        await self._wp_schrijf_taak(setpoint_e, huidig, float(basis), float(basis), "switched off")
        w["geschreven"] = None
