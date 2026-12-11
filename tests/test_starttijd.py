"""5.5.2: starttijd van een lopend TOU-slot niet elk kwartier opnieuw schrijven."""
import sys, asyncio, datetime
import os as _os

sys.path.insert(0, _os.path.join(_os.path.dirname(__file__), "stubs"))
sys.path.insert(0, _os.path.join(_os.path.dirname(__file__), "..", "custom_components"))
sys.path.insert(0, _os.path.dirname(__file__))
from helpers import TZ
from homeassistant.core import HomeAssistant
from homeassistant.config_entries import ConfigEntry
from homeassistant.util import dt as dt_util
from batterij_planner.coordinator import BatterijPlannerCoordinator
from batterij_planner.const import STANDAARD_INSTELLINGEN

LS, LE = "time.laad_start", "time.laad_eind"
OS, OE = "time.ontlaad_start", "time.ontlaad_eind"


def tijden(lijst):
    return {e: w for d, e, w in lijst if d == "time"}


async def main():
    hass = HomeAssistant()
    conf = {"soc_entity": "sensor.soc", "laad_start_entity": LS, "laad_eind_entity": LE,
            "ontlaad_start_entity": OS, "ontlaad_eind_entity": OE}
    c = BatterijPlannerCoordinator(hass, ConfigEntry(conf, dict(STANDAARD_INSTELLINGEN)))
    for e in (LS, LE, OS, OE):
        hass.states.set(e, "00:00:00")
    eind = datetime.datetime(2026, 12, 9, 6, 30, tzinfo=TZ)

    # blok begint om 01:15 -> starttijd = huidig kwartier
    dt_util.NOW[0] = datetime.datetime(2026, 12, 9, 1, 17, tzinfo=TZ)
    t = tijden(c._schrijflijst({"modus": "laden", "blok_einde": eind}))
    assert t[LS] == "01:15:00" and t[LE] == "06:30:00", t
    hass.states.set(LS, "01:15:00")
    hass.states.set(LE, "06:30:00")

    # een uur later, zelfde blok -> starttijd blijft 01:15
    dt_util.NOW[0] = datetime.datetime(2026, 12, 9, 2, 20, tzinfo=TZ)
    t = tijden(c._schrijflijst({"modus": "laden", "blok_einde": eind}))
    assert t[LS] == "01:15:00", t
    # hold gebruikt hetzelfde slot -> ook geen nieuwe starttijd
    t = tijden(c._schrijflijst({"modus": "vasthouden", "blok_einde": eind}))
    assert t[LS] == "01:15:00", t

    # na afloop van het slot -> nieuwe starttijd
    dt_util.NOW[0] = datetime.datetime(2026, 12, 9, 16, 50, tzinfo=TZ)
    t = tijden(c._schrijflijst({"modus": "laden", "blok_einde": None}))
    assert t[LS] == "16:45:00" and t[LE] == "23:59:00", t

    # ontladen: lopend slot blijft, slot van gisteravond (start later dan nu) niet
    hass.states.set(OS, "16:45:00")
    hass.states.set(OE, "21:15:00")
    dt_util.NOW[0] = datetime.datetime(2026, 12, 9, 18, 5, tzinfo=TZ)
    t = tijden(c._schrijflijst({"modus": "ontladen", "blok_einde": None}))
    assert t[OS] == "16:45:00", t
    dt_util.NOW[0] = datetime.datetime(2026, 12, 9, 8, 5, tzinfo=TZ)
    t = tijden(c._schrijflijst({"modus": "ontladen", "blok_einde": None}))
    assert t[OS] == "08:00:00", t

    # onbekende/ongeldige state -> gewoon huidig kwartier
    hass.states.set(OS, "unavailable")
    dt_util.NOW[0] = datetime.datetime(2026, 12, 9, 18, 5, tzinfo=TZ)
    t = tijden(c._schrijflijst({"modus": "ontladen", "blok_einde": None}))
    assert t[OS] == "18:00:00", t


asyncio.run(main())
print("ALLES OK")
