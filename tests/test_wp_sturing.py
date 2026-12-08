"""Warmtepomp meeplannen in de coordinator (5.6.0): meekijken, veilig schrijven, grenzen."""
import sys, asyncio, datetime
import os as _os
_HIER = _os.path.dirname(_os.path.abspath(__file__))
sys.path.insert(0, _os.path.join(_HIER, "stubs"))
sys.path.insert(0, _os.path.join(_HIER, "..", "custom_components"))
sys.path.insert(0, _HIER)
from helpers import TZ
from homeassistant.core import HomeAssistant
from homeassistant.config_entries import ConfigEntry
from homeassistant.util import dt as dt_util
from batterij_planner.coordinator import BatterijPlannerCoordinator
from batterij_planner.const import STANDAARD_INSTELLINGEN
from batterij_planner.wp_plan import PlanResultaat, NORMAAL, VOORVERWARMEN, UITSTELLEN
from batterij_planner import wp_schrijver

SP = "number.technische_ruimte_warmtepomp_50_setpoint_heating"
BED = "switch.technische_ruimte_warmtepomp_bediening_toestaan"
TV = "number.technische_ruimte_warmtepomp_58_terugval_setpoint"
T6 = "climate.t6"
C = [None]


def res(stand):
    C[0].wp_plan = PlanResultaat([stand], [0.0])
    return {"slots": [[0, "Z", 50, 0.1, 0.1, 0, 0, 0]]}


async def klaar(c):
    for _ in range(200):
        if not c._wp_bezig:
            return
        await asyncio.sleep(0)
    raise AssertionError("schrijftaak loopt nog")


def setpoint_calls(calls):
    return [x for x in calls if x[2].get("entity_id") in (SP, BED)]


async def main():
    hass = HomeAssistant()
    calls = hass.services.calls
    nu = datetime.datetime(2026, 12, 9, 15, 0, tzinfo=TZ)
    dt_util.NOW[0] = nu
    hass.states.set("sensor.soc", 50)
    hass.states.set(SP, 25.0)
    hass.states.set(BED, "off")
    hass.states.set(TV, 0)
    hass.states.set(T6, "heat", {"temperature": 20.5, "current_temperature": 20.4, "hvac_action": "idle"})
    data = {"soc_entity": "sensor.soc"}
    opts = dict(STANDAARD_INSTELLINGEN, wp_setpoint_entity=SP, wp_bediening_entity=BED,
                wp_terugval_entity=TV, wp_thermostaat_entity=T6)
    c = BatterijPlannerCoordinator(hass, ConfigEntry(data, opts))
    C[0] = c

    async def geen_slaap(_s):
        await asyncio.sleep(0)
    c._slaap = geen_slaap

    # 1. meekijken: advies 27, niets naar de warmtepomp (wel terugval = basis)
    uit = await c._warmtepomp(nu, res(VOORVERWARMEN))
    assert uit["meekijken"] and uit["doel"] == 27.0 and uit["basis"] == 25.0, uit
    assert setpoint_calls(calls) == [], calls
    assert hass.states.get(TV).state == "25.0"
    print("meekijken ok")

    # 2. aan: bediening aan -> 27 -> teruglezen -> bediening uit
    c.wp_actief = True
    calls.clear()
    await c._warmtepomp(nu, res(VOORVERWARMEN))
    await klaar(c)
    sc = setpoint_calls(calls)
    assert sc[0] == ("switch", "turn_on", {"entity_id": BED}), sc
    assert sc[1] == ("number", "set_value", {"entity_id": SP, "value": 27.0}), sc
    assert sc[-1] == ("switch", "turn_off", {"entity_id": BED}), sc
    assert hass.states.get(BED).state == "off" and c.wp["geschreven"] == 27.0 and c.wp["basis"] == 25.0
    assert c.wp["teller"]["n"] == 1 and "read back 27" in c.wp["log"][-1], c.wp
    print("veilig schrijven ok:", c.wp["log"][-1])

    # 3. binnen 45 min geen nieuwe verschuiving
    calls.clear()
    uit = await c._warmtepomp(nu + datetime.timedelta(minutes=20), res(UITSTELLEN))
    assert "wacht_tot" in uit and setpoint_calls(calls) == [], uit
    print("minimale tijd ok")

    # 4. terug naar de basis mag altijd
    await c._warmtepomp(nu + datetime.timedelta(minutes=25), res(NORMAAL))
    await klaar(c)
    assert hass.states.get(SP).state == "25.0" and c.wp["geschreven"] is None
    print("terug naar basis ok")

    # 5. handmatig 26 -> nieuwe basis, planner wacht tot de stand wisselt
    hass.states.set(SP, 26.0)
    calls.clear()
    t = nu + datetime.timedelta(minutes=90)
    uit = await c._warmtepomp(t, res(NORMAAL))
    assert c.wp["basis"] == 26.0 and setpoint_calls(calls) == [], uit
    uit = await c._warmtepomp(t + datetime.timedelta(minutes=5), res(VOORVERWARMEN))
    await klaar(c)
    assert hass.states.get(SP).state == "28.0", hass.states.get(SP).state
    assert hass.states.get(TV).state == "26.0"
    print("handmatige wijziging ok")

    # 6. herstart: basis en geschreven komen terug uit de opslag
    c2 = BatterijPlannerCoordinator(hass, ConfigEntry(data, opts))
    await c2._wp_state_laden()
    assert c2.wp["basis"] == 26.0 and c2.wp["geschreven"] == 28.0, c2.wp
    print("herstart ok")

    # 7. comfort: kamer onder de band -> uitstellen afgebroken en geblokkeerd
    hass.states.set(T6, "heat", {"temperature": 20.5, "current_temperature": 19.4, "hvac_action": "heating"})
    t = t + datetime.timedelta(minutes=60)
    uit = await c._warmtepomp(t, res(UITSTELLEN))
    await klaar(c)
    assert uit["stand"] == NORMAAL and "comfort band" in uit["reden"] and c.wp.get("geblokkeerd_tot"), uit
    hass.states.set(T6, "heat", {"temperature": 20.5, "current_temperature": 20.4, "hvac_action": "idle"})
    uit = await c._warmtepomp(t + datetime.timedelta(minutes=5), res(VOORVERWARMEN))
    assert uit["stand"] == NORMAAL and "stopped early" in uit["reden"], uit
    print("comfort + blokkade ok")

    # 8. teruglezen mislukt -> 2 pogingen, bediening uit, meeplannen uit
    c.wp["geblokkeerd_tot"] = None
    hass.negeer_schrijven = {SP}
    calls.clear()
    t = t + datetime.timedelta(hours=3)
    await c._warmtepomp(t, res(VOORVERWARMEN))
    await klaar(c)
    sc = setpoint_calls(calls)
    assert sum(1 for x in sc if x[0] == "number") == 2, sc
    assert sc[-1] == ("switch", "turn_off", {"entity_id": BED}) and hass.states.get(BED).state == "off"
    assert c.wp_actief is False and c.wp["log"][-1].split(" ", 2)[2].startswith("FAILED"), c.wp["log"]
    hass.negeer_schrijven = set()
    print("mislukte terugcontrole ok:", c.wp["log"][-1])

    # 9. waakhond: na een herstart meteen uit, daarna na 2 minuten
    c3 = BatterijPlannerCoordinator(hass, ConfigEntry(data, opts))
    C[0] = c3
    hass.states.set(BED, "on")
    await c3._warmtepomp(t, res(NORMAAL))
    assert hass.states.get(BED).state == "off"
    hass.states.set(BED, "on")
    await c3._warmtepomp(t + datetime.timedelta(minutes=1), res(NORMAAL))
    assert hass.states.get(BED).state == "on"
    await c3._warmtepomp(t + datetime.timedelta(minutes=3), res(NORMAAL))
    assert hass.states.get(BED).state == "off"
    print("waakhond ok")

    # 10. daglimiet
    c3.wp_actief = True
    c3.wp["teller"] = {"datum": t.date().isoformat(), "n": 12}
    c3.wp["laatste_schrijf"] = None
    calls.clear()
    uit = await c3._warmtepomp(t + datetime.timedelta(minutes=10), res(VOORVERWARMEN))
    assert "limit" in uit.get("wacht", "") and setpoint_calls(calls) == [], uit
    print("daglimiet ok")

    # 11. waarde buiten bereik: niet schrijven
    hass.states.set(SP, 5.0)
    uit = await c3._warmtepomp(t + datetime.timedelta(minutes=10), res(VOORVERWARMEN))
    assert uit["doel"] is None and "fout" in uit
    print("bereikcontrole ok")

    # 12. schrijver: bediening gaat ook dicht als schrijven een fout geeft
    staat = []

    async def bediening(aan):
        staat.append(aan)

    async def kapot(_v):
        raise RuntimeError("modbus")

    s = wp_schrijver.WpSchrijver(kapot, lambda: 25.0, geen_slaap, bediening)
    u = await s.schrijf_veilig(27.0)
    assert not u.gelukt and staat == [True, False], (u, staat)
    print("finally ok")


asyncio.run(main())
print("ALLES OK")
