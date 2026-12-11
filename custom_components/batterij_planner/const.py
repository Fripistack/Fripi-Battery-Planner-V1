"""Constanten voor Batterij Planner."""
from __future__ import annotations

from homeassistant.const import Platform

DOMAIN = "batterij_planner"
PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.SWITCH, Platform.BUTTON, Platform.SELECT]

# ---- bronnen (stap 1)
CONF_SOC = "soc_entity"
CONF_VERBRUIK = "verbruik_entity"
CONF_PRIJS_VANDAAG = "prijs_vandaag_entity"
CONF_PRIJS_MORGEN = "prijs_morgen_entity"
CONF_PV_REST = "pv_rest_vandaag_entity"
CONF_PV_MORGEN = "pv_morgen_entity"
CONF_SOLCAST_VANDAAG = "solcast_vandaag_entity"
CONF_SOLCAST_MORGEN = "solcast_morgen_entity"

# ---- omvormer (stap 2)
CONF_LAAD_START = "laad_start_entity"
CONF_LAAD_EIND = "laad_eind_entity"
CONF_ONTLAAD_START = "ontlaad_start_entity"
CONF_ONTLAAD_EIND = "ontlaad_eind_entity"
CONF_LAAD_STROOM = "laad_stroom_entity"
CONF_ONTLAAD_STROOM = "ontlaad_stroom_entity"
CONF_WERKMODUS = "werkmodus_entity"

# ---- instellingen (options)
CONF_WERKMODUS_TOU = "werkmodus_tou"
CONF_VASTHOUDEN_STROOM = "vasthouden_stroom"
CONF_SPANNING = "accu_spanning"
CONF_NOTIFY = "notify_service"
# ---- warmtepomp (options)
CONF_WP_SETPOINT = "wp_setpoint_entity"
CONF_WP_BUFFER = "wp_buffer_temp_entity"
CONF_WP_BUITEN = "wp_buiten_temp_entity"
CONF_WP_THERMOSTAAT = "wp_thermostaat_entity"
CONF_WP_PV = "wp_pv_vermogen_entity"
CONF_WP_MIN_MINUTEN = "wp_min_minuten"  # minimale tijd tussen schrijfacties (T6)
# warmtepomp meeplannen (sinds 5.6.0)
CONF_WP_BEDIENING = "wp_bediening_entity"  # switch "Bediening toestaan"
CONF_WP_TERUGVAL = "wp_terugval_entity"  # number "58 Terugval setpoint" (ESPHome v0.12)
CONF_WP_MIN_TUSSEN = "wp_min_tussen_min"
CONF_WP_MAX_SCHRIJF = "wp_max_schrijf_per_dag"
# voorspelling warmtepompverbruik (sinds 5.5.0)
CONF_WEER = "weer_entity"
CONF_WP_VERMOGEN = "wp_vermogen_entity"
CONF_WP_WARMTE = "wp_warmte_entity"
WP_ENTITY_KEYS = [
    CONF_WEER, CONF_WP_VERMOGEN, CONF_WP_WARMTE,
    CONF_WP_SETPOINT, CONF_WP_BEDIENING, CONF_WP_TERUGVAL,
    CONF_WP_BUFFER, CONF_WP_BUITEN, CONF_WP_THERMOSTAAT, CONF_WP_PV,
]
# instellingen met prefix wp_ -> velden van wp_plan.PlanInstellingen
WP_PLAN_KEYS = [
    "wp_voorverwarm_k", "wp_uitstel_k", "wp_max_uitstel_min", "wp_voorverwarm_uren",
    "wp_vorstgrens", "wp_comfortband", "wp_min_voordeel", "wp_max_blokken_per_dag",
    "wp_pv_overschot_w", "wp_pv_min_soc",
]
WP_GRENZEN_KEYS = [CONF_WP_MIN_TUSSEN, CONF_WP_MAX_SCHRIJF]
WP_T6_KEYS = ["wp_t6_verhoging", "wp_t6_verlaging", "wp_t6_min_temp", "wp_t6_max_temp", CONF_WP_MIN_MINUTEN]

NIET_WIJZIGEN = "__niet_wijzigen__"
GEEN_MELDING = "__geen__"

BRON_KEYS = [
    CONF_SOC, CONF_VERBRUIK, CONF_PRIJS_VANDAAG, CONF_PRIJS_MORGEN,
    CONF_PV_REST, CONF_PV_MORGEN, CONF_SOLCAST_VANDAAG, CONF_SOLCAST_MORGEN,
]
OMVORMER_KEYS = [
    CONF_LAAD_START, CONF_LAAD_EIND, CONF_ONTLAAD_START, CONF_ONTLAAD_EIND,
    CONF_LAAD_STROOM, CONF_ONTLAAD_STROOM, CONF_WERKMODUS,
]

# Voorgestelde entiteiten (Frank Quarter Prices, Forecast.Solar, Solis Modbus met
# apparaatnaam "PV omvormer"). Worden alleen voorgesteld als ze bestaan.
SUGGESTIES = {
    CONF_SOC: "sensor.pv_omvormer_battery_soc",
    CONF_VERBRUIK: "sensor.pv_omvormer_household_load_power",
    CONF_PRIJS_VANDAAG: "sensor.frank_prices_today",
    CONF_PRIJS_MORGEN: "sensor.frank_prices_tomorrow",
    CONF_PV_REST: "sensor.energy_production_today_remaining",
    CONF_PV_MORGEN: "sensor.energy_production_tomorrow",
    CONF_LAAD_START: "time.pv_omvormer_time_charging_charge_start_slot_1",
    CONF_LAAD_EIND: "time.pv_omvormer_time_charging_charge_end_slot_1",
    CONF_ONTLAAD_START: "time.pv_omvormer_time_charging_discharge_start_slot_1",
    CONF_ONTLAAD_EIND: "time.pv_omvormer_time_charging_discharge_end_slot_1",
    CONF_LAAD_STROOM: "number.pv_omvormer_time_charging_charge_current",
    CONF_ONTLAAD_STROOM: "number.pv_omvormer_time_charging_discharge_current",
    CONF_WERKMODUS: "select.pv_omvormer_work_mode",
    CONF_WP_PV: "sensor.pv_omvormer_total_pv_power",
    # warmtepomp via ESPHome (wp-tuyapoort, ruimte "Technische ruimte"), CT-klem en Met.no
    CONF_WP_SETPOINT: "number.technische_ruimte_warmtepomp_50_setpoint_heating",
    CONF_WP_BEDIENING: "switch.technische_ruimte_warmtepomp_bediening_toestaan",
    CONF_WP_TERUGVAL: "number.technische_ruimte_warmtepomp_58_terugval_setpoint",
    CONF_WP_BUITEN: "sensor.technische_ruimte_warmtepomp_03_ambient_temperature",
    CONF_WEER: "weather.forecast_home",
    CONF_WP_VERMOGEN: "sensor.meterkast_kwh_meter_wp_vermogen",
    CONF_WP_WARMTE: "sensor.technische_ruimte_warmtepomp_43_heat_output",
    CONF_WP_THERMOSTAAT: "climate.thermostaat_t6_thermostat",
}

# Standaardwaarden voor de rekeninstellingen (namen = velden van optimizer.Instellingen)
STANDAARD_INSTELLINGEN: dict[str, float | str] = {
    "capaciteit_kwh": 16.0,
    "min_soc": 10.0,
    "max_soc": 100.0,
    "max_laad_w": 3000.0,
    "max_ontlaad_w": 3000.0,
    "rendement_laden": 95.0,
    "rendement_ontladen": 95.0,
    "slijtage_eur_kwh": 0.03,
    "pv_factor": 0.9,
    "saldering": "auto",
    "saldering_correctie": 0.0,
    "teruglever_opslag": 0.0182,
    "eindwaarde_factor": 1.0,
    "verbruik_fallback_w": 400.0,
    "reserve_bij_ontladen": True,
    "arbitrage_marge": 0.02,
    "vermogen_stappen": True,
    CONF_SPANNING: 51.2,
    CONF_VASTHOUDEN_STROOM: 0.0,
    CONF_WERKMODUS_TOU: NIET_WIJZIGEN,
    CONF_NOTIFY: GEEN_MELDING,
    # warmtepomp meeplannen (sinds 5.6.0)
    "wp_voorverwarm_k": 2.0,
    "wp_uitstel_k": 5.0,
    "wp_max_uitstel_min": 90.0,
    "wp_voorverwarm_uren": 3.0,
    "wp_vorstgrens": 2.0,
    "wp_comfortband": 1.0,
    "wp_min_voordeel": 0.02,
    "wp_max_blokken_per_dag": 2.0,
    "wp_pv_overschot_w": 1500.0,
    "wp_pv_min_soc": 90.0,
    CONF_WP_MIN_TUSSEN: 45.0,
    CONF_WP_MAX_SCHRIJF: 12.0,
    CONF_WP_MIN_MINUTEN: 30.0,
    "wp_t6_verhoging": 0.5,
    "wp_t6_verlaging": 0.5,
    "wp_t6_min_temp": 17.0,
    "wp_t6_max_temp": 22.0,
}
