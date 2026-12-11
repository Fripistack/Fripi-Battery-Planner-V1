<img src="custom_components/batterij_planner/brand/icon.png" alt="" width="96" align="right">

# Batterij Planner voor Home Assistant

**Versie: 5.6.0** · [Versiegeschiedenis](#versiegeschiedenis) · [Releases](https://github.com/Fripistack/Fripi-Battery-Planner-V1/releases)

[![Openen in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Fripistack&repository=Fripi-Battery-Planner-V1&category=integration)
[![Integratie toevoegen](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=batterij_planner)

Batterij Planner is een custom integration die je thuisbatterij stuurt op de dynamische kwartierprijzen van Frank Energie. Je stelt alles in via het scherm, zonder YAML.

Bij elke berekening worden **alle bekende kwartieren tegelijk** doorgerekend: vandaag en morgen, tot ongeveer 35 uur vooruit. Per kwartier kiest de planner wat het meest oplevert:

| modus | wat de omvormer doet |
|---|---|
| zelfverbruik | normaal: PV-overschot naar de accu, tekort uit de accu |
| vasthouden | accu staat stil, het huis draait op net en PV (accu sparen voor een duurder moment) |
| laden | accu laden op max vermogen, uit PV en/of net |
| ontladen | accu ontladen op max vermogen, naar huis en net |

Daardoor benut de planner een dure **ochtendpiek** net zo goed als de avondpiek.

Bij elke beslissing telt mee:

- afname- en terugleverprijs per kwartier, met saldering t/m 2026 en daarna marktprijs + opslag;
- de PV-verwachting;
- een zelf geleerd verbruiksprofiel per uur, apart voor werkdag en weekend;
- laad- en ontlaadverlies;
- slijtage;
- min/max SOC en max vermogen;
- de waarde van de lading die aan het einde van de planning nog in de accu zit.

Elke 5 minuten wordt opnieuw gerekend met de actuele SOC, en direct zodra de prijzen van morgen binnen zijn.

Gemaakt voor en getest met: Solis RHI-3.6K-48ES-5G (Solis Modbus), Dyness 16 kWh, Frank Quarter Prices en Forecast.Solar. Solcast werkt ook.

---

## Installatie

### 1. Oude sturing opruimen

Heb je eerder de YAML-versie (v5 package) of v4.x gebruikt?

- Haal `packages/batterij_planner.yaml` of je oude batterijpackage weg.
- Haal `python_scripts/batterij_planner.py` weg.
- De regel `python_script:` in `configuration.yaml` mag blijven staan als je andere scripts hebt. Anders mag die ook weg.
- Zet in de Frank-app **Slim Terugleveren** en **Slim Handelen** uit.

### 2. Integratie neerzetten

Kies een van de twee manieren.

**Handmatig (Samba, File editor of Studio Code Server):**

1. Maak in je configmap, waar `configuration.yaml` staat, een map `custom_components` als die er nog niet is.
2. Kopieer de map `batterij_planner` daarin, zodat je dit krijgt:

```
config/
├── configuration.yaml
└── custom_components/
    └── batterij_planner/
        ├── __init__.py
        ├── manifest.json
        ├── optimizer.py
        └── ... (overige bestanden + map translations)
```

**Via HACS (aanbevolen, dan krijg je updates in Home Assistant):**
1. Klik op deze knop. Home Assistant opent HACS met deze repository al ingevuld:

   [![Openen in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Fripistack&repository=Fripi-Battery-Planner-V1&category=integration)

   Werkt de knop niet? HACS → ⋮ rechtsboven → **Aangepaste repositories**, URL `https://github.com/Fripistack/Fripi-Battery-Planner-V1`, type **Integratie** → Toevoegen.
2. Zoek **Batterij Planner** → **Downloaden**.

Nieuwe versies verschijnen daarna onder **Instellingen → Updates**. Klik op Installeren en herstart Home Assistant.

### 3. Herstarten

Instellingen → ⋮ rechtsboven → **Home Assistant herstarten** → *Herstarten*.

### 4. Integratie toevoegen

Instellingen → **Apparaten & diensten** → **+ Integratie toevoegen** → zoek **Batterij Planner**.

De schermen van de integratie zijn in het Engels, met de namen uit Solis Modbus. Elk veld heeft een uitleg onder het invoerveld.

**Scherm 1: Battery Planner – data sources.** Bestaande standaardnamen zijn al ingevuld; controleer ze.

| veld | jouw entiteit (waarschijnlijk) |
|---|---|
| Battery SOC | `sensor.pv_omvormer_battery_soc` |
| Household load power | `sensor.pv_omvormer_household_load_power` |
| Frank prices – today / tomorrow | `sensor.frank_prices_today` / `sensor.frank_prices_tomorrow` |
| Solar forecast – remaining today / tomorrow | `sensor.energy_production_today_remaining` / `sensor.energy_production_tomorrow` |
| Solcast forecast (optional) | leeg laten, tenzij je Solcast gebruikt |

**Scherm 2: Battery Planner – inverter (Solis Time-Charging).**

| veld | Solis Modbus-entiteit |
|---|---|
| Time-Charging Charge Start / End (Slot 1) | `time.pv_omvormer_time_charging_charge_start_slot_1` / `..._charge_end_slot_1` |
| Time-Charging Discharge Start / End (Slot 1) | `time.pv_omvormer_time_charging_discharge_start_slot_1` / `..._discharge_end_slot_1` |
| Time-Charging Charge / Discharge Current | `number.pv_omvormer_time_charging_charge_current` / `..._discharge_current` |
| Storage Mode (optional) | `select.pv_omvormer_work_mode` |

### 5. Instellingen controleren

Bij de integratie: **Configureren → Settings**. De instellingen staan in vijf groepen; alles heeft een verstandige standaardwaarde.

| groep | wat je instelt |
|---|---|
| **Battery** | capaciteit, min/max SOC, max laad-/ontlaadvermogen, vermogensstappen 33/66 %, rendement, slijtagekosten per ontladen kWh |
| **Prices and feed-in** | saldering (automatisch t/m 2026), terugleveropslag na saldering, waarde van de restlading aan het einde van de planning |
| **Forecasts** | correctiefactor zonverwachting, verbruik zolang het profiel nog niet geleerd is |
| **Inverter control** | accuspanning (W → A), laadstroom bij *Hold* (0 A), Storage Mode tijdens laden/ontladen |
| **Notifications** | telefoon voor het dagelijkse plan van morgen |

Controleer vooral:
- **Storage Mode to use while charging/discharging.** Kies **Self-Use + TOU** als de planner de Storage Mode zelf mag zetten. Staat je omvormer al vast in een TOU-modus, laat dan *Don't change* staan. Laden uit het net werkt alleen met **Allow Grid to Charge the Battery** aan.
- **Send tomorrow's plan to.** Kies je telefoon (`notify.mobile_app_...`).

Wijzigingen gelden direct; de integratie herlaadt zichzelf.

### 6. Een dag meekijken, daarna aanzetten

Het apparaat **Batterij Planner** heeft een schakelaar **Control inverter**, die standaard uit staat. Zolang die uit staat, rekent de planner wel, maar raakt hij de omvormer niet aan.

1. Kijk een dag mee met de sensor **Mode**. Het attribuut `blokken` toont het hele plan; de dashboardkaart hieronder maakt het overzichtelijk.
2. Klopt het, zet dan **Control inverter** aan.
3. Kijk bij de eerstvolgende wissel in de Solis-entiteiten of de tijden veranderen. Het attribuut `laatste_schrijfacties` van de Mode-sensor laat zien wat er is geschreven.

Zet je de schakelaar uit, dan worden beide Time-Charging-slots leeggemaakt en draait de omvormer gewoon op zelfverbruik.

---

## Gebruiksmodus: goedkoop inkopen voor eigen verbruik (sinds 5.4.0)

Met de keuzelijst **Use mode** kies je hoe de accu gebruikt wordt:

| keuze | wat het doet |
|---|---|
| *Lowest cost (incl. discharging to grid)* | standaard, het gedrag van vóór 5.4.0: ook ontladen naar het net als dat loont |
| *Buy cheap, keep for self-use* | in de goedkoopste kwartieren uit het net laden, **tot de hoeveelheid die het huis nodig heeft**, en die energie daarna vasthouden voor eigen verbruik. De accu ontlaadt nooit naar het net |

In de tweede modus kiest de planner nog steeds per kwartier tussen laden, vasthouden en zelfverbruik, maar:

- **nooit ontladen naar het net**; zonne-overschot mag wel worden teruggeleverd;
- **niet meer inkopen dan nodig**: laden uit het net stopt bij de *benodigde energie* (sensor *Energy needed from battery*). Dat is het verwachte verbruik tot het eind van de bekende prijzen plus de 6 uur daarna, min 80 % van de verwachte zonne-energie, met verliezen meegerekend. Zonne-overschot mag de accu altijd verder vullen;
- **vasthouden voor de dure uren**: zijn de nachtprijzen gewoon en de ochtendpiek duur, dan wordt de accu 's nachts niet leeggetrokken.

De keuze blijft bewaard na een herstart.

### Zelflerend

Er staat nergens een vaste accugrootte of een vast verbruik in; alles volgt uit de instellingen en wat de planner meet. Daardoor werkt het ook in een ander huis met een andere accu.

| wat | hoe het geleerd wordt |
|---|---|
| verbruik per uur | per weekdag (ma t/m zo) en per werkdag/weekend, als voortschrijdend gemiddelde. Het weekdagprofiel telt mee zodra een uur 3 metingen heeft. Het schuift vanzelf mee met de seizoenen |
| verbruiksmarge | elke dag: werkelijk verbruik ÷ voorspeld verbruik. De marge is het 80e percentiel van de laatste 21 dagen (1,0 – 1,5). Op ongeveer 4 van de 5 dagen is de geschatte hoeveelheid dan genoeg. De eerste 3 dagen: 1,1 |

De geleerde marge staat als attribuut bij *Energy needed from battery*.

---

## Entiteiten

Sinds 5.1.0 hebben de entiteiten Engelse namen. Entity-ID's van een bestaande installatie veranderen niet. Een nieuwe installatie krijgt Engelse ID's (tweede kolom).

| naam | entity-ID (bestaand / nieuw) | betekenis |
|---|---|---|
| Mode | `sensor.batterij_planner_modus` / `sensor.batterij_planner_mode` | huidige modus (Self-consumption, Hold, Charge, Discharge); attributen: volledig plan (`blokken`, `slots`), kosten, PV-bron, fout |
| Expected saving | `..._verwachte_besparing` / `..._expected_saving` | € beter dan alleen zelfverbruik, over de hele bekende horizon |
| Next action | `..._volgende_actie` / `..._next_action` | bijv. `Discharge Tue 06:45–09:00` |
| Target SOC end of block | `..._doel_soc_einde_blok` / `..._target_soc_end_of_block` | verwachte SOC aan het eind van het huidige blok |
| Learned consumption last quarter | `..._geleerd_verbruik_laatste_kwartier` / `..._learned_consumption_last_quarter` | geleerd verbruik; attributen: profiel per uur en per weekdag |
| Energy needed from battery | `sensor.batterij_planner_energy_needed_from_battery` | kWh die het huis tot het eind van de horizon uit de accu nodig heeft (zelflerend); attributen: SOC daarvoor, gepland netladen, geleerde marge |
| Use mode | `select.batterij_planner_use_mode` | *Lowest cost* of *Buy cheap, keep for self-use* |
| Control inverter | `switch.batterij_planner_sturing_actief` / `switch.batterij_planner_control_inverter` | omvormer wel/niet aansturen |
| Heat pump setpoint (planner) | `sensor.batterij_planner_heat_pump_target_temperature` | gewenst setpoint 50 + stand, reden, geplande blokken en schrijflog (entity-id blijft gelijk) |
| Plan heat pump | `switch.batterij_planner_control_heat_pump` | uit = meekijken, aan = warmtepomp meeplannen (entity-id blijft gelijk) |
| Thermostat target temperature | `sensor.batterij_planner_thermostat_target_temperature` | gewenst setpoint kamerthermostaat; attributen: jouw setpoint (`basis`), stand, kamertemperatuur |
| Control thermostat | `switch.batterij_planner_control_thermostat` | kamerthermostaat wel/niet verschuiven |
| Recalculate plan | `button.batterij_planner_plan_herberekenen` / `button.batterij_planner_recalculate_plan` | direct opnieuw rekenen |

De ruwe status van Mode blijft `zelfverbruik` / `vasthouden` / `laden` / `ontladen`, zodat bestaande automations en dashboards blijven werken. Home Assistant toont die als Self-consumption / Hold / Charge / Discharge.

## Hoe de omvormer wordt aangestuurd

De planner gebruikt alleen TOU-slot 1 en schrijft alleen als een waarde echt verandert:

| modus | laadslot 1 | ontlaadslot 1 |
|---|---|---|
| zelfverbruik | 00:00–00:00 (uit) | 00:00–00:00 (uit) |
| laden | nu → einde blok, stroom volgens stap | uit |
| vasthouden | nu → einde blok, 0 A | uit |
| ontladen | uit | nu → einde blok, stroom volgens stap |

Stroom = vermogen ÷ accuspanning (3000 W ÷ 51,2 V = 58 A).

**Vermogensstappen (sinds 5.3.0).** Met *Power steps 33 % / 66 %* aan (standaard) mag het plan ook laden of ontladen op 33 % of 66 % van het maximale vermogen: bij 3000 W is dat 990 W (19 A) of 1980 W (38 A). Het plan kiest per kwartier wat het goedkoopst uitkomt; in de praktijk vooral om een laad- of ontlaadblok precies af te maken in plaats van een kwartier vol vermogen. De stap staat in de blokken (`vermogen_pct`), in *Next action* (bijv. `Charge 66% Tue 02:00–02:30`) en in de melding. Zet je de optie uit, dan is het altijd vol vermogen zoals voorheen. Een blok dat over middernacht loopt, wordt tot 23:59 gezet en na middernacht opnieuw. Ontbreken gegevens (SOC onbekend, geen prijzen), dan valt de planner terug op zelfverbruik.

Twee dingen moet je één keer zelf testen:

- **Vasthouden:** controleer op een zonnig uur dat de accu met een laadslot op 0 A echt stilstaat.
- **Laden uit het net:** dat werkt alleen als *Allow grid charging* aan staat op de omvormer.

## Warmtepomp meeplannen (sinds 5.6.0)

Optioneel plant de integratie de warmtepomp samen met de accu. De planner verschuift daarvoor alleen het **setpoint van de warmtepomp** (ESPHome *50 Setpoint heating*, de basis van de stooklijn), steeds ten opzichte van de waarde die jij zelf hebt ingesteld. +1 K op het setpoint betekent ongeveer 1 K warmer water, bij elke buitentemperatuur. De warmtepomp blijft zelf zijn stooklijn rekenen; de planner rekent geen eigen stooklijn meer.

| stand | wanneer | setpoint (standaard) |
|---|---|---|
| normaal | anders | jouw basis, bijv. **25 °C** |
| voorverwarmen | goedkoopste kwartieren binnen 3 uur vóór een uitstelblok, of zonne-overschot ≥ 1500 W met thuisaccu ≥ 90 % | basis + 2 K → **27 °C** |
| uitstellen | duurste blok van hooguit 90 minuten, alleen als het na COP-verlies ≥ € 0,02 per kWh oplevert | basis − 5 K → **20 °C** (de warmtepomp start dan niet) |

**Comfort en veiligheid gaan altijd voor het plan:**

- de kamertemperatuur (van de T6) blijft binnen ±1 °C van het T6-setpoint: voorverwarmen stopt bij +1, uitstellen stopt bij −1;
- nooit uitstellen onder 2 °C buiten, nooit langer dan 90 minuten, hooguit 2 blokken per dag met minstens 4 uur ertussen;
- een afgebroken blok komt niet terug tot het geplande eind;
- minstens 45 minuten tussen twee verschuivingen en hooguit 12 schrijfacties per dag. Terug naar de basis mag altijd.

**Samen met de accu.** Met meeplannen aan krijgt de accuplanner het verschoven warmtepompverbruik (0 tijdens uitstellen, meer tijdens voorverwarmen, inclusief 2,5 % COP-verlies per K) en plant hij laden en ontladen daaromheen.

**Handmatig.** Zet je setpoint 50 zelf anders (op het display of in HA), dan wordt dat de nieuwe basis en wacht de planner tot de stand wisselt. Zet je **Plan heat pump** uit, dan schrijft de planner eerst je basis terug.

### Veilig schrijven

De ESPHome-schakelaar *Bediening toestaan* blijft normaal uit. Bij elke verschuiving:

1. **Controle:** het huidige setpoint moet leesbaar zijn en tussen 15 en 45 °C liggen, het doel ook.
2. **Openen:** *Bediening toestaan* aan, 2 seconden wachten.
3. **Schrijven:** precies één `number.set_value` op setpoint 50.
4. **Teruglezen:** de planner wacht tot ESPHome de nieuwe waarde van de warmtepomp terugleest (tot 24 s). Klopt het niet, dan nog één poging. Mislukt dat ook, dan zet hij **Plan heat pump** uit en stuurt een melding (als *Notification* is ingesteld).
5. **Sluiten:** *Bediening toestaan* altijd weer uit, ook bij een fout (`finally`).
6. **Waakhond:** staat *Bediening toestaan* langer dan 2 minuten aan zonder dat de planner schrijft, of staat hij aan na een herstart, dan zet de planner hem uit.

Basis, geschreven waarde, stand, blokken en schrijfteller worden bewaard, zodat een herstart van Home Assistant tijdens een verschuiving de verschoven waarde niet tot nieuwe basis maakt.

**ESPHome v0.12** (`wp-tuyapoort.yaml`) voegt twee vangnetten op het apparaat zelf toe: *Bediening toestaan* gaat na 60 s vanzelf uit, en als Home Assistant 10 minuten weg is zet de ESP setpoint 50 terug naar *58 Terugval setpoint*. De planner houdt dat getal gelijk aan je basis.

### Instellen

1. Flash ESPHome v0.12 (aanbevolen) en controleer dat *Bediening toestaan* uit staat.
2. Configureren → **Heat pump** → *Devices*:

| veld | entity bij Frits |
|---|---|
| Heat pump setpoint | `number.technische_ruimte_warmtepomp_50_setpoint_heating` |
| Allow control switch | `switch.technische_ruimte_warmtepomp_bediening_toestaan` |
| Fallback setpoint | `number.technische_ruimte_warmtepomp_58_terugval_setpoint` |
| Room thermostat | `climate.thermostaat_t6_thermostat` |
| Outdoor temperature | `sensor.technische_ruimte_warmtepomp_03_ambient_temperature` |
| Heat pump power input | `sensor.meterkast_kwh_meter_wp_vermogen` |

3. Laat **Plan heat pump** 2 tot 3 dagen uit (meekijken). De sensor **Heat pump setpoint (planner)** toont wat de planner zou doen: `stand`, `reden`, `basis`, `blokken` (gepland voorverwarmen en uitstellen), `plan` (wisselmomenten), `voordeel_plan`, `log`.
4. Ziet het er goed uit, zet dan **Plan heat pump** aan. Wil je eerst alleen voorverwarmen, zet dan *Maximum postponed blocks per day* op 0 (alleen voorverwarmen bij zonne-overschot).

> Na de update naar 5.6.0 staat **Plan heat pump** altijd eerst uit, ook als de oude *Control heat pump* aan stond. De oude buffersturing (eigen basis 25 °C, eigen stooklijn, grenzen 25–35 °C) is verwijderd: die rekende de stooklijn dubbel.

### Kamerthermostaat (sinds 5.3.0, optioneel)

De planner kan in plaats daarvan ook het setpoint van de kamerthermostaat (Resideo T6) een klein beetje verschuiven, met dezelfde standen:

| stand | setpoint (standaard) |
|---|---|
| voorverwarmen | jouw setpoint + 0,5 K, nooit boven 22 °C |
| uitstellen | jouw setpoint − 0,5 K, nooit onder 17 °C |
| normaal | jouw setpoint |

- Staat **Plan heat pump** aan, dan blijft de T6 op zijn eigen setpoint: één hefboom tegelijk.
- De verschuiving is altijd ten opzichte van het setpoint dat jij of het thermostaatprogramma heeft ingesteld. Zet jij het zelf anders, dan wordt dat de nieuwe basis.
- Een setpoint boven het maximum of onder het minimum (bijv. nachtverlaging naar 15 °C) laat de planner staan.
- Hooguit één wijziging per 30 minuten. Zet je **Control thermostat** uit, dan zet de planner jouw setpoint terug.

## Warmtepompverbruik voorspellen (sinds 5.5.0)

Bij kou is de warmtepomp de grootste verbruiker (bij 0 °C ongeveer 24 kWh per dag). Een gemiddeld verbruiksprofiel ziet dat niet aankomen. Daardoor kon de accu op de piek naar het net worden leeggeleverd, waarna 's avonds en 's ochtends op dure uren werd ingekocht. Sinds 5.5.0 voorspelt de planner het warmtepompverbruik apart, op basis van de weersvoorspelling.

**Hoe het werkt**

1. Het huisverbruik wordt gesplitst: het lerende uurprofiel leert het huis **zonder** warmtepomp, de warmtepomp krijgt een eigen model.
2. Elk uur leert de planner het gemiddelde vermogen van de warmtepomp bij de gemeten buitentemperatuur (vakken van 2 °C), plus een dagpatroon (bijv. nachtverlaging). Met een warmtesensor leert hij ook de COP en de warmtevraag per graad kouder.
3. Met de uurtemperatuur uit de weersvoorspelling (`weather.get_forecasts`) berekent hij per kwartier het verwachte warmtepompverbruik. Kouder dan ooit gemeten? Dan trekt hij de geleerde lijn door (graaddagen-idee: per graad kouder lineair meer).
4. **Reserve bij ontladen naar het net** (Configureren → Settings → Prices): de accu ontlaadt alleen naar het net zolang er genoeg overblijft voor het eigen verbruik (× de geleerde marge, inclusief warmtepomp) tot het eerste kwartier waarin inkopen minstens € 0,02 goedkoper is dan wat terugleveren nu oplevert. Is de avond duidelijk goedkoper dan de piek, dan mag de accu op de piek gewoon leeg.

**Wat als een bron wegvalt**

| situatie | wat de planner doet |
|---|---|
| geen weersvoorspelling | rekent met de huidige buitentemperatuur |
| ook geen buitentemperatuur | rekent met het geleerde gemiddelde warmtepompverbruik per uur van de dag |
| warmtepomp-vermogen onbekend (ESPHome offline) | die tijd wordt niet geleerd, zodat het profiel niet vervuilt; de voorspelling gaat gewoon door |
| nog niets geleerd (eerste uren) | plant zoals vóór 5.5.0 |

Waarden uit de Tuya-integratie worden niet gebruikt.

**Instellen:** Configureren → **Heat pump** → *Devices*:

| veld | voorbeeld (ESPHome *wp-tuyapoort*, apparaat *Warmtepomp*) |
|---|---|
| Weather forecast | `weather.forecast_home` (Met.no) of Buienradar |
| Heat pump power input | `sensor.meterkast_kwh_meter_wp_vermogen` (CT-klem) of `sensor.technische_ruimte_warmtepomp_44_power_input` (W) |
| Heat pump heat output | `sensor.technische_ruimte_warmtepomp_43_heat_output` (kW, optioneel, voor COP en warmtevraag) |
| Outdoor temperature | `sensor.technische_ruimte_warmtepomp_03_ambient_temperature` (leeg = temperatuur van de weer-entiteit) |

Zodra je de vermogenssensor voor het eerst instelt, begint het huisprofiel opnieuw met leren (de eerste metingen tellen zwaar, dus binnen een dag is het weer bruikbaar). Het warmtepompmodel heeft ongeveer 3 uur per temperatuurvak nodig; na een paar dagen met wisselend weer is het bruikbaar.

**Nieuwe sensor *Heat pump expected energy*:** verwacht warmtepompverbruik (kWh) tot het eind van de bekende prijzen. Attributen: per dag, de gebruikte bron, de voorspelde temperaturen, het geleerde verbruik per temperatuur, de COP per temperatuur, de extra kWh per graad kouder en de huidige ontlaadreserve.

> **Tip rendement:** 95 % laden × 95 % ontladen = 90 % rondrit. Voor Solis met Dyness is 92 % × 92 % (ongeveer 85 %) realistischer. Aanpassen via Configureren → Settings → Battery.

## Saldering

- **Automatisch** (standaard): t/m 31-12-2026 is terugleveren evenveel waard als de afnameprijs van dat kwartier, vanaf 1-1-2027 marktprijs + opslag (€ 0,0182). Dit wordt per kwartier bepaald, dus ook de jaarwissel gaat goed.
- Saldering geldt alleen tot je jaarafname. Lever je over het jaar netto méér terug dan je afneemt, kies dan *Geen saldering*.

## Dashboard

In [`dashboard/battery_planner_dashboard.yaml`](dashboard/battery_planner_dashboard.yaml) staat een kant-en-klaar dashboard met drie tabbladen:

| tabblad | inhoud |
|---|---|
| **Overview** | huidige modus, volgende actie, SOC en doel-SOC, verwachte besparing, schakelaar *Control inverter* en knop *Recalculate plan*; vermogens nu (zon, huis, accu, net) en de actuele afname- en terugleverprijs; grafiek over 48 uur met *nu* in het midden: links de gemeten prijzen en de werkelijke SOC, rechts de prijzen per kwartier gekleurd per geplande actie (laden, ontladen, vasthouden) plus de geplande SOC; tabel met de geplande blokken; plandetails (kosten met en zonder plan, verwachte zon en verbruik, laatste opdrachten naar de omvormer) |
| **Frank prices** | actuele prijzen; *optimal cheap* en *optimal expensive period* (aan/uit, sinds wanneer en het tijdvak); goedkoopste en duurste kwartier van vandaag en morgen; gemiddelde prijs; staafgrafiek van vandaag en morgen |
| **Inverter** | informatielijsten (geen grafieken): status, omvormertemperatuur, Storage Mode, netladen, netspanning en -frequentie, alarmcode; accu: SOC, SOH, temperatuur (BMS), spanning, stroom, vermogen, BMS-laad-/ontlaadlimieten, overdischarge- en force-charge-SOC; PV-strings; de Time-Charging-instellingen die de planner schrijft; energie vandaag |

**Installeren**

1. Installeer via HACS → Frontend de kaart **apexcharts-card** (als je die nog niet hebt).
2. Ga naar Instellingen → Dashboards → **+ Dashboard toevoegen** → *Nieuw dashboard vanaf nul*. Noem het *Battery Planner* en open het.
3. Klik op ✏️ (bewerken) → ⋮ → **Ruwe configuratie-editor**, vervang alles door de inhoud van het bestand en klik op **Opslaan**.

De entity-ID's gaan uit van een installatie vanaf 5.0.x, Solis Modbus met apparaatnaam *PV omvormer* en Frank Quarter Prices. Toont een kaart een gele waarschuwing, dan heet die entiteit bij jou anders. Zoek de juiste naam op in Ontwikkelaarshulpmiddelen → Statussen en pas hem aan in de ruwe configuratie-editor. De Frank *optimal cheap/expensive period*-sensoren heten `binary_sensor.frank_optimal_cheap_period` en `binary_sensor.frank_optimal_expensive_period`.

Elk item in het attribuut `slots` van de Mode-sensor is `[tijd_ms, modus (Z/V/L/O), soc%, afnameprijs, terugleverprijs, pv_kW, verbruik_kW]`. Gebruik dat als je zelf grafieken wilt maken.

## Problemen oplossen

| symptoom | oplossing |
|---|---|
| *Batterij Planner* niet te vinden bij Integratie toevoegen | map staat niet in `config/custom_components/batterij_planner`, of je hebt niet herstart; browsercache legen |
| "Deze sensor heeft geen 'prices'-attribuut" | kies de Frank Quarter Prices-sensor `..._prices_today`, niet de huidige prijs |
| Modus-sensor heeft attribuut `fout` | daarin staat wat ontbreekt (SOC onbekend / geen prijzen) |
| Omvormer reageert niet | Configureren → Omvormer: entiteiten controleren; logboek bekijken |

Extra logging aanzetten:

```yaml
logger:
  logs:
    custom_components.batterij_planner: debug
```

## Versiegeschiedenis

### 5.6.0
- Nieuw: de warmtepomp wordt meegepland via setpoint 50: voorverwarmen in goedkope uren vóór een duur blok (+2 K), uitstellen in het duurste blok (−5 K, max 90 min), binnen een comfortband van ±1 °C rond het T6-setpoint, nooit onder 2 °C buiten. De accuplanner rekent met het verschoven warmtepompverbruik. Schakelaar heet nu **Plan heat pump**, sensor **Heat pump setpoint (planner)**.
- Veilig schrijven: *Bediening toestaan* alleen aan tijdens het schrijven, teruglezen met één herhaling, altijd weer uit (`finally`), waakhond van 2 minuten, hooguit 12 schrijfacties per dag en minstens 45 minuten ertussen. Na een mislukte terugcontrole gaat meeplannen uit met een melding.
- Handmatige wijzigingen van setpoint 50 worden herkend en worden de nieuwe basis. Basis, stand en schrijfteller (en de T6-basis) worden bewaard over herstarts.
- Verwijderd: de oude buffersturing (`warmtepomp.py`) met eigen basis, stooklijn en grenzen; die rekende de stooklijn dubbel. Na de update staat meeplannen eerst uit (meekijken).
- Nieuwe velden onder Configureren → Heat pump: *Allow control switch*, *Fallback setpoint* (ESPHome v0.12) en de groep *Planning*. Voorgestelde entiteiten gebruiken nu de ESPHome-namen `technische_ruimte_warmtepomp_*` en de CT-klem.
- Rekenlogica in `wp_plan.py` en `wp_schrijver.py`, zonder Home Assistant en entity-namen, zodat ze ook in de Deye-planner passen.

### 5.5.2
- Minder schrijfacties naar de omvormer: de starttijd van een TOU-slot dat al loopt blijft staan, in plaats van elk kwartier opnieuw naar het huidige kwartier te worden gezet. Dat scheelt ongeveer 80% van de schrijfacties. De TOU-instellingen van Solis staan in niet-vluchtig geheugen, dus zo slijt dat minder. Het gedrag van de accu verandert niet.

### 5.5.1
- Dashboard: de plangrafiek en de prijsgrafiek tonen nu 48 uur met *nu* in het midden: de afgelopen 24 uur (gemeten prijs en werkelijke SOC uit de geschiedenis) en de komende 24 uur (plan). Nieuwe lijn *Actual SOC* naast *Planned SOC*.

### 5.5.0
- Nieuw: warmtepompverbruik voorspellen op basis van de weersvoorspelling. Het verbruik wordt gesplitst in huis (lerend uurprofiel) en warmtepomp (zelflerend model per buitentemperatuur, met dagpatroon, COP en warmtevraag per graad). Nieuwe velden onder Configureren → Heat pump: *Weather forecast*, *Heat pump power input*, *Heat pump heat output*. Werkt met de ESPHome-warmtepomp; geen Tuya-waarden.
- Nieuw: *Keep a reserve when discharging to the grid* (standaard aan) en *Minimum price advantage for discharging to the grid* (€ 0,02). Voorkomt een lege accu na de piek gevolgd door inkopen op dure avond- en ochtenduren.
- Nieuwe sensor *Heat pump expected energy*. In het plan: `wp_verwacht_kwh` en `ontlaad_reserve_kwh`.
- Terugval als een bron wegvalt: huidige temperatuur, daarna het geleerde gemiddelde per uur.
- Ontwerp voor 5.6.0 vastgelegd: de warmtepomp meeplannen, met *Bediening toestaan* alleen aan op het moment van schakelen.

### 5.4.1
- Eigen icoon en logo (map `brand/`), die Home Assistant (recente versies) toont bij Apparaten & diensten. Het icoon staat ook bovenaan deze README.
- README: knoppen **Openen in HACS** en **Integratie toevoegen** (my.home-assistant.io).

### 5.4.0
- Nieuwe gebruiksmodus *Buy cheap, keep for self-use* (keuzelijst **Use mode**): goedkoop inkopen tot de benodigde hoeveelheid, vasthouden voor eigen verbruik, nooit ontladen naar het net.
- Zelflerende benodigde energie: verbruiksprofiel nu ook per weekdag en een geleerde verbruiksmarge. Nieuwe sensor *Energy needed from battery*.

### 5.3.0
- Nieuw: vermogensstappen. Laden en ontladen kan nu ook op 33 % of 66 % van het maximale vermogen (in plaats van alleen vol vermogen). Aan/uit via *Settings → Battery → Power steps 33 % / 66 %* (standaard aan). De stap staat in de blokken (`vermogen_pct`), *Next action* en de melding; de laad-/ontlaadstroom volgt de stap.
- Nieuw: sturing van de kamerthermostaat (Resideo T6), optioneel met eigen schakelaar *Control thermostat* en sensor *Thermostat target temperature*. Voorverwarmen (+0,5 K) in goedkope of zonnige kwartieren, −0,5 K in dure kwartieren, altijd ten opzichte van jouw eigen setpoint; uitzetten zet jouw setpoint terug. Werkt ook als de warmtepomp op weersafhankelijke regeling staat.
- Warmtepomp: de buffervat-entiteit is nu optioneel, zodat je alleen de thermostaat kunt laten sturen. Uitleg over weersafhankelijke regeling toegevoegd.
- Entiteiten uit het package `warmtepomp.yaml` en de T6 worden voorgesteld bij het instellen.
- Dashboard: thermostaatkaart in de sectie Heat pump.
- Tests (`tests/`) staan nu in de repository.

### 5.2.2
- Warmtepomp: minimum streeftemperatuur standaard 25 °C (was 20 °C), maximum 35 °C. Met normaal 25 °C wordt er in dure uren dus niet verlaagd, alleen in goedkope of zonnige uren verhoogd naar 28 °C.

### 5.2.1
- Warmtepomp: standaardwaarden afgestemd op lagetemperatuurverwarming: normaal 25 °C, +3 K / −3 K, grenzen 20–35 °C (was 45 °C, ±5 K, 35–55 °C). Een al opgeslagen instelling blijft staan.
- Uitleg wat K (kelvin) betekent bij verhogen en verlagen.

### 5.2.0
- Nieuw: warmtepompsturing (eerste versie). Verschuift de streeftemperatuur van het buffervat naar goedkope en zonnige uren en verlaagt hem in dure uren; respecteert de warmtevraag van de thermostaat, min/max-temperatuur en een minimale tijd tussen wijzigingen. Eigen schakelaar *Control heat pump* en sensor *Heat pump target temperature*.
- Dashboard: sectie Heat pump op het tabblad Overview.

### 5.1.1
- Kant-en-klaar dashboard (`dashboard/battery_planner_dashboard.yaml`) met de tabbladen Overview, Frank prices (met optimal cheap/expensive periods) en Inverter (temperaturen, accu-, net- en PV-gegevens als informatielijst).

### 5.1.0
- Alle schermen in het Engels, met de namen uit Solis Modbus (Battery SOC, Household load power, Time-Charging Charge Start (Slot 1), Storage Mode, …).
- Elk veld heeft een uitgebreide uitleg: wat het doet, welke entiteit je kiest en wat een hogere of lagere waarde betekent.
- Instellingen zijn opgedeeld in vijf groepen: Battery, Prices and feed-in, Forecasts, Inverter control, Notifications.
- Entiteiten hebben Engelse namen (Mode, Expected saving, Next action, Control inverter, …). Bestaande entity-ID's blijven gelijk.
- Melding met het plan van morgen en foutmeldingen in het Engels, beter leesbaar (tijden, SOC en gemiddelde prijs per blok).

### 5.0.2
- Instellingenscherm opent nu echt. Velden zonder eenheid (zoals de PV-correctiefactor) gaven een lege eenheid mee, die Home Assistant weigert. Daardoor kwam er nog steeds een lege foutmelding.

### 5.0.1
- Instellingenscherm (Configureren → Instellingen) opent weer. Twee velden hadden een stapgrootte die Home Assistant weigert, waardoor je een lege foutmelding kreeg.
- Links naar deze repository in het manifest.
- Releases worden automatisch aangemaakt, zodat HACS versienummers toont in plaats van commitcodes.

### 5.0.0
- Eerste versie als integratie, in te stellen via het scherm. Volgt de YAML-/python_script-versie op.
