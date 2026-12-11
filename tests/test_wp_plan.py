"""Warmtepomp meeplannen (5.6.0): plan, live-stand en setpoint."""
import sys, datetime
import os as _os
_HIER = _os.path.dirname(_os.path.abspath(__file__))
sys.path.insert(0, _os.path.join(_HIER, "stubs"))
sys.path.insert(0, _os.path.join(_HIER, "..", "custom_components"))
from zoneinfo import ZoneInfo
from batterij_planner.wp_plan import (
    Blok, Kwartier, PlanInstellingen, plan, live_stand, setpoint_doel,
    NORMAAL, VOORVERWARMEN, UITSTELLEN,
)

TZ = ZoneInfo("Europe/Amsterdam")
START = datetime.datetime(2026, 12, 9, 12, 0, tzinfo=TZ)
Q = datetime.timedelta(minutes=15)


def prijs(t):
    h = t.hour
    if 17 <= h < 20:
        return 0.38
    if 7 <= h < 9:
        return 0.33
    if 13 <= h < 16:
        return 0.20
    return 0.25


def dag(n=48, buiten=5.0, wp=0.15):
    return [Kwartier(START + i * Q, prijs(START + i * Q), wp, buiten) for i in range(n)]


I = PlanInstellingen()

# ---- basis: één uitstelblok in de avondpiek, voorverwarmen in de dip ervoor
kw = dag()
r = plan(kw, I)
assert len(r.blokken) == 1, r.blokken
b = r.blokken[0]
assert b.uit_start.hour == 17 and (b.uit_eind - b.uit_start) == datetime.timedelta(minutes=90), b
assert 14 <= b.voor_start.hour < 17 and b.voor_eind <= b.uit_start, b
assert r.standen.count(UITSTELLEN) == 6 and r.standen.count(VOORVERWARMEN) == 6
# energie: uitgesteld verbruik is 0, voorverwarmen draagt het + COP-verlies
assert all(r.wp_kwh[i] == 0 for i, s in enumerate(r.standen) if s == UITSTELLEN)
extra = sum(r.wp_kwh) - sum(k.wp_kwh for k in kw)
assert abs(extra - 6 * 0.15 * 0.05) < 1e-9, extra  # 2 K x 2,5 % = 5 %
assert r.voordeel > 0.9 * 0.15 * (0.38 - 0.20 * 1.05) * 6 * 0.9
print("plan avondpiek ok:", b.naar_dict())

# ---- vorst: geen uitstel
r = plan(dag(buiten=1.0), I)
assert r.blokken == [] and set(r.standen) == {NORMAAL}
print("vorst ok")

# ---- vlakke prijzen: geen voordeel -> niets
r = plan([Kwartier(START + i * Q, 0.25, 0.15, 5.0) for i in range(48)], I)
assert r.blokken == []
print("vlak ok")

# ---- max blokken per dag = 0 -> niets
I0 = PlanInstellingen(max_blokken_per_dag=0)
assert plan(dag(), I0).blokken == []

# ---- twee pieken over 24 uur: ochtend en avond, met minstens 4 uur ertussen
kw = [Kwartier(START + i * Q, prijs(START + i * Q), 0.15, 5.0) for i in range(96)]
r = plan(kw, I)
uren = sorted((b.uit_start.day, b.uit_start.hour) for b in r.blokken)
assert any(h == 17 for _, h in uren) and any(h in (7, 8) for _, h in uren), uren
for a in r.blokken:
    for c in r.blokken:
        if a is not c:
            assert abs(a.uit_start - c.uit_start) >= datetime.timedelta(hours=4)
print("twee pieken ok:", uren)

# ---- vastgelegd blok blijft staan, ook als het niet meer het beste is
vast = [Blok(START + 4 * Q, START + 6 * Q, START + 8 * Q, START + 10 * Q)]
r = plan(dag(), I, vast)
assert r.standen[4] == VOORVERWARMEN and r.standen[8] == UITSTELLEN and r.standen[10] != UITSTELLEN
print("vastgelegd ok")

# ---- live: comfort en vorst gaan voor
assert live_stand(UITSTELLEN, I, kamer=20.0, kamer_doel=20.5, buiten=5)[0] == UITSTELLEN
assert live_stand(UITSTELLEN, I, kamer=19.5, kamer_doel=20.5, buiten=5)[0] == NORMAAL  # onderkant band
assert live_stand(UITSTELLEN, I, kamer=20.0, kamer_doel=20.5, buiten=1)[0] == NORMAAL  # vorst
assert live_stand(UITSTELLEN, I, kamer=20.0, kamer_doel=20.5, buiten=5, uitstel_minuten=90)[0] == NORMAAL
assert live_stand(VOORVERWARMEN, I, kamer=21.5, kamer_doel=20.5)[0] == NORMAAL  # bovenkant band
assert live_stand(VOORVERWARMEN, I, kamer=20.6, kamer_doel=20.5)[0] == VOORVERWARMEN
assert live_stand(NORMAAL, I, pv_overschot_w=2500, accu_soc=95)[0] == VOORVERWARMEN
assert live_stand(NORMAAL, I, pv_overschot_w=2500, accu_soc=50)[0] == NORMAAL
assert live_stand(NORMAAL, I, pv_overschot_w=2500, accu_soc=95, kamer=21.6, kamer_doel=20.5)[0] == NORMAAL
print("live ok")

# ---- setpoint: basis ± K, binnen 20-45, op 0,5
assert setpoint_doel(25.0, NORMAAL, I) == 25.0
assert setpoint_doel(25.0, VOORVERWARMEN, I) == 27.0
assert setpoint_doel(25.0, UITSTELLEN, I) == 20.0
assert setpoint_doel(23.0, UITSTELLEN, I) == 20.0  # niet onder 20 (grens ESPHome)
assert setpoint_doel(44.0, VOORVERWARMEN, I) == 45.0
print("setpoint ok")
print("ALLES OK")
