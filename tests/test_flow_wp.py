import sys, asyncio
import os as _os
_HIER = _os.path.dirname(_os.path.abspath(__file__))
exec(open(_os.path.join(_HIER, "test_flow.py")).read().split("async def main")[0])
async def main():
    hass = HomeAssistant()
    hass.states.set("sensor.pv_omvormer_total_pv_power", 0)
    entry = ce.ConfigEntry({"soc_entity": "sensor.soc"}, dict(__import__("batterij_planner.const", fromlist=["x"]).STANDAARD_INSTELLINGEN))
    o = cf.BatterijPlannerOptionsFlow(); o.hass = hass; o.config_entry = entry
    print("menu:", (await o.async_step_init())["menu"])
    r = await o.async_step_warmtepomp(); sch = r["schema"]
    standaard = sch({"apparaten": {}, "plannen": {}, "thermostaat": {}})
    print("defaults thermostaat:", standaard["thermostaat"])
    print("defaults plannen:", standaard["plannen"])
    assert standaard["plannen"]["wp_voorverwarm_k"] == 2.0 and standaard["plannen"]["wp_uitstel_k"] == 5.0
    assert standaard["plannen"]["wp_max_uitstel_min"] == 90.0 and standaard["plannen"]["wp_comfortband"] == 1.0
    standaard["apparaten"] = {"wp_setpoint_entity": "number.wp_50", "wp_bediening_entity": "switch.bediening",
                              "wp_thermostaat_entity": "climate.t6"}
    standaard["thermostaat"]["wp_t6_min_temp"] = 23
    fout = (await o.async_step_warmtepomp(standaard))["errors"]
    print("fout t6:", fout)
    assert fout == {"base": "t6_bereik"}
    standaard["thermostaat"]["wp_t6_min_temp"] = 17
    r = await o.async_step_warmtepomp(standaard)
    data = r["data"]
    print("opgeslagen:", {k: v for k, v in data.items() if k.startswith("wp_")})
    assert data["wp_bediening_entity"] == "switch.bediening" and data["wp_terugval_entity"] is None
    print("ALLES OK")
asyncio.run(main())
