"""Tests voor 5.5.0: zelflerend warmtepompverbruik per buitentemperatuur, weersvoorspelling
en reserve bij ontladen naar het net."""
import sys, asyncio, datetime
import os as _os
_HIER = _os.path.dirname(_os.path.abspath(__file__))
sys.path.insert(0, _os.path.join(_HIER, "stubs"))
sys.path.insert(0, _os.path.join(_HIER, "..", "custom_components"))
sys.path.insert(0, _HIER)
from helpers import price_day, TZ
from batterij_planner import optimizer, warmte
from homeassistant.core import HomeAssistant
from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

# ---------------------------------------------------------------- 1. model leren
m = warmte.WarmteModel()
assert m.voorspel_w(12, 0.0) is None, "zonder metingen geen voorspelling"
# huis: elek = 1000 W bij 0 °C, 100 W extra per graad kouder, nul boven 16 °C; COP 3
def echt(t):
    return max(0.0, 1000.0 - 100.0 * t) if t < 10 else max(0.0, 1000.0 - 100.0 * t)
for dag in range(10):
    for uur in range(24):
        t = -2.0 + (uur % 8)  # -2 .. 5 °C
        m.uur_meting(uur, echt(t), t, echt(t) * 3.0)
v0 = m.voorspel_w(12, 0.0)
assert abs(v0 - 1000) < 120, v0
v_koud = m.voorspel_w(12, -8.0)  # buiten het geleerde bereik: doortrekken
assert 1500 < v_koud < 2100, v_koud
v_warm = m.voorspel_w(12, 15.0)
assert v_warm < 300, v_warm
st = m.status()
assert 70 < st["extra_verbruik_w_per_graad_kouder"] < 130, st
assert all(2.8 < c < 3.2 for c in st["cop_per_temp"].values()), st["cop_per_temp"]
print("1) model: 0 °C", round(v0), "W | -8 °C", round(v_koud), "W | 15 °C", round(v_warm),
      "W | +", st["extra_verbruik_w_per_graad_kouder"], "W/graad | COP", st["cop_per_temp"])

# opslaan en terugladen
m2 = warmte.WarmteModel(); m2.van_dict(m.naar_dict())
assert abs(m2.voorspel_w(12, 0.0) - v0) < 1
# zonder temperatuur: gemiddelde per uur
assert m.voorspel_w(3, None) is not None
# meting zonder vermogen telt niet
assert not m.uur_meting(4, None, 0.0)
print("   opslag en terugval zonder temperatuur ok")

# ---------------------------------------------------------------- 2. reserve bij ontladen
def prijs(h):
    if 17 <= h < 19: return 0.38 / 1.21     # piek
    if 19 <= h < 24: return 0.37 / 1.21     # dure avond, net iets goedkoper dan de piek
    if 0 <= h < 6: return 0.15 / 1.21       # goedkope nacht
    return 0.25 / 1.21

def plan(reserve, wp_w):
    nu = datetime.datetime(2026, 11, 25, 16, 0, tzinfo=TZ)
    p = [price_day(nu.date(), prijs), price_day(nu.date() + datetime.timedelta(days=1), prijs)]
    inst = optimizer.Instellingen(capaciteit_kwh=16, verbruik_marge=1.4, reserve_bij_ontladen=reserve,
                                  arbitrage_marge=0.02, slijtage_eur_kwh=0.03)
    slots = optimizer.bouw_slots(p, nu, TZ)
    for s in slots:  # 'saldering' met gelijke prijs voor terugleveren
        s.afname = s.markt; s.terug = s.markt
    optimizer.zet_verbruik(slots, None, None, 300)
    optimizer.zet_wp_verbruik(slots, [wp_w] * len(slots))
    return optimizer.optimaliseer(slots, 100, inst)

zonder = plan(False, 700)
met = plan(True, 700)
def soc_om(res, uur, minuut=0):
    for s in res["slots"]:
        t = datetime.datetime.fromtimestamp(s[0] / 1000, TZ)
        if (t.hour, t.minute) == (uur, minuut):
            return s[2]
s19_zonder, s19_met = soc_om(zonder, 20, 30), soc_om(met, 20, 30)
assert met["wp_verwacht_kwh"] > 15, met["wp_verwacht_kwh"]
# 20:30-24 u: 3,5 uur x 1 kW x marge 1,4 / 0,95 = 5,2 kWh -> 32 % + 10 % min-SOC
assert s19_met >= 40, s19_met
assert s19_met > s19_zonder + 5, (s19_zonder, s19_met)
print("2) SOC om 20:30 zonder reserve", s19_zonder, "% | met reserve", s19_met,
      "% | reserve om 16:00", met["ontlaad_reserve_kwh"], "kWh")

# goedkope avond: dan mag de accu wél leeg op de piek
def prijs2(h):
    if 17 <= h < 19: return 0.38 / 1.21
    if 19 <= h < 24: return 0.20 / 1.21
    return 0.25 / 1.21
prijs_bak = prijs
prijs = prijs2
goedkoop = plan(True, 700)
piek = [x for x in goedkoop["slots"] if 17 <= datetime.datetime.fromtimestamp(x[0] / 1000, TZ).hour < 19]
assert all(x[1] == "O" and x[7] == 100 for x in piek), piek
prijs = prijs_bak
print("   goedkope avond: SOC om 19:00", soc_om(goedkoop, 19), "% (op de piek vol ontladen, arbitrage blijft mogelijk)")

# ---------------------------------------------------------------- 3. coordinator
from batterij_planner.coordinator import BatterijPlannerCoordinator
from batterij_planner.const import STANDAARD_INSTELLINGEN, SUGGESTIES, CONF_WEER, CONF_WP_VERMOGEN, CONF_WP_WARMTE, CONF_WP_BUITEN

async def main():
    Store.saved.clear()
    hass = HomeAssistant()
    nu = datetime.datetime(2026, 11, 25, 15, 59, tzinfo=TZ)
    dt_util.NOW[0] = nu
    hass.states.set("sensor.frank_prices_today", 96, {"prices": price_day(nu.date(), prijs)})
    hass.states.set("sensor.frank_prices_tomorrow", 96, {"prices": price_day(nu.date() + datetime.timedelta(days=1), prijs)})
    hass.states.set("sensor.pv_omvormer_battery_soc", 90)
    hass.states.set("sensor.pv_omvormer_household_load_power", 1500)
    hass.states.set("sensor.wp_power_input", 1000, {"unit_of_measurement": "W"})
    hass.states.set("sensor.wp_heat_output", 3000, {"unit_of_measurement": "W"})
    hass.states.set("sensor.wp_ambient", 0.0)
    hass.states.set("weather.forecast_home", "cloudy", {"temperature": 1.0})
    opts = dict(STANDAARD_INSTELLINGEN)
    data = dict(SUGGESTIES)
    data.update({CONF_WEER: "weather.forecast_home", CONF_WP_VERMOGEN: "sensor.wp_power_input",
                 CONF_WP_WARMTE: "sensor.wp_heat_output", CONF_WP_BUITEN: "sensor.wp_ambient"})
    # vooraf geleerd model (zoals na een paar weken)
    Store.saved["batterij_planner.e1.warmte"] = {"model": m.naar_dict(), "profiel_gesplitst": True}
    entry = ConfigEntry(data, opts)
    c = BatterijPlannerCoordinator(hass, entry)
    await c.async_start()

    # a) zonder weersvoorspelling: huidige temperatuur
    await c.async_refresh()
    wp = c.data["wp_voorspelling"]
    assert "fout" not in c.data, c.data.get("fout")
    assert wp["bron"] == "huidige_temperatuur", wp["bron"]
    kwh_a = wp["kwh_horizon"]
    print("3a) zonder voorspelling:", wp["bron"], kwh_a, "kWh warmtepomp in de horizon")

    # b) met weersvoorspelling: -6 °C
    vooruit = [{"datetime": (nu + datetime.timedelta(hours=h)).astimezone(datetime.timezone.utc).replace(minute=0).isoformat(),
                "temperature": -6.0} for h in range(0, 48)]
    hass.antwoorden = {("weather", "get_forecasts"): {"weather.forecast_home": {"forecast": vooruit}}}
    c._forecast_tijd = None
    await c.async_refresh()
    wp = c.data["wp_voorspelling"]
    assert wp["bron"] == "weersvoorspelling", wp["bron"]
    assert wp["kwh_horizon"] > kwh_a * 1.3, (wp["kwh_horizon"], kwh_a)
    assert c.data["wp_verwacht_kwh"] == wp["kwh_horizon"]
    print("3b) met voorspelling -6 °C:", wp["kwh_horizon"], "kWh | per dag", wp["kwh_per_dag"])

    # c) huisprofiel leert zonder warmtepomp
    c._verbruik_event(type("E", (), {"data": {"new_state": hass.states.get("sensor.wp_power_input")}})())
    assert c._huis_w() == 500.0, c._huis_w()
    hass.states.set("sensor.wp_power_input", "unavailable")
    assert c._huis_w() is None, "zonder WP-meting niet leren"
    print("3c) huisprofiel zonder warmtepomp ok")

    # d) uur afsluiten leert het model
    hass.states.set("sensor.wp_power_input", 1200, {"unit_of_measurement": "W"})
    voor = c.warmte.uren_geleerd
    for minuut in range(0, 61, 5):
        t = datetime.datetime(2026, 11, 25, 16, 0, tzinfo=TZ) + datetime.timedelta(minutes=minuut)
        dt_util.NOW[0] = t
        c._verbruik_event(type("E", (), {"data": {"new_state": hass.states.get("sensor.wp_power_input")}})())
    c._tik_kwartier(datetime.datetime(2026, 11, 25, 17, 0, tzinfo=TZ))
    assert c.warmte.uren_geleerd == voor + 1, (voor, c.warmte.uren_geleerd)
    print("3d) uur geleerd ok")

    # e) weer-entiteit kapot en geen sensor: terugval op gemiddelde per uur, plan blijft werken
    hass.antwoorden = {}
    c._forecast_tijd = None
    c._forecast = {}
    hass.states.set("sensor.wp_ambient", "unavailable")
    hass.states.set("weather.forecast_home", "unavailable", {})
    await c.async_refresh()
    assert "fout" not in c.data, c.data.get("fout")
    print("3e) zonder temperatuur:", c.data["wp_voorspelling"]["bron"], c.data["wp_voorspelling"]["kwh_horizon"], "kWh")

    # g) 5.6.0: warmtepompplan over de horizon; met meeplannen aan verschuift het verbruik
    hass.states.set("sensor.wp_ambient", 4.0)
    hass.states.set(SUGGESTIES["wp_setpoint_entity"], 25.0)
    dt_util.NOW[0] = nu
    await c.async_refresh()
    wpd = c.data["warmtepomp"]
    assert c.wp_plan is not None and wpd["meekijken"] and wpd["basis"] == 25.0, wpd
    blokken = wpd["blokken"]
    assert blokken, "bij een avondpiek hoort een uitstelblok"
    kwh_uit = c.data["wp_verwacht_kwh"]
    c.wp_actief = True
    c._slaap = lambda s: __import__("asyncio").sleep(0)
    await c.async_refresh()
    for _ in range(100):
        if not c._wp_bezig:
            break
        await __import__("asyncio").sleep(0)
    assert c.data["wp_verwacht_kwh"] > kwh_uit, (c.data["wp_verwacht_kwh"], kwh_uit)  # COP-verlies erbij
    print("3g) warmtepompplan:", blokken[0], "| verwacht", kwh_uit, "->", c.data["wp_verwacht_kwh"], "kWh")
    c.wp_actief = False

    # f) eerste keer met WP-sensor: profiel opnieuw leren
    Store.saved.clear()
    c2 = BatterijPlannerCoordinator(hass, entry)
    c2.profiel.n_werkdag = [5] * 24
    await c2.async_start()
    assert c2.profiel.n_werkdag == [0] * 24 and c2._profiel_gesplitst
    print("3f) profiel herstart bij eerste splitsing ok")

asyncio.run(main())
print("ALLES OK")
