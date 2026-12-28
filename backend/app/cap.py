"""OASIS Common Alerting Protocol 1.2 export, the format used by India's national alert gateway (NDMA Sachet) and most public-warning systems.
Status defaults to 'Test' because AQUAFORECAST is a decision-support prototype; a department sets AQUA_CAP_STATUS=Actual only after it adopts the alert rules."""
import os, datetime as dt
from xml.sax.saxutils import escape as X
SEV = {"CRITICAL": "Severe", "HIGH RISK": "Moderate", "WATCH": "Minor"}
def severity(status): return SEV.get(status)
def build(cid, city, st, now=None):
    now = (now or dt.datetime.now(dt.timezone.utc)).replace(microsecond=0)
    sev = severity(st["status"]); assert sev, "no active alert"
    stat = os.environ.get("AQUA_CAP_STATUS", "Test"); stat = stat if stat in ("Actual", "Exercise", "System", "Test", "Draft") else "Test"
    sender = X(os.environ.get("AQUA_CAP_SENDER", "aquaforecast-prototype"))
    head = f"Water supply {st['status'].title()} - {city['name']}"
    desc = (f"Modelled projection: reserve {st['reserve']}%, supply-demand failure in {st['day']} days, deficit {st['deficit']} ML/day"
            + (f" (level as of {st['asof']})" if st.get("asof") else "") + ". Decision-support estimate, not an official measurement.")
    inst = {"Severe": "Start emergency allocation; prioritise drinking water; follow instructions from the city water utility.",
            "Moderate": "Reduce non-essential use; the utility should prepare tanker and allocation plans.", "Minor": "Monitor the situation; avoid wastage."}[sev]
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<alert xmlns="urn:oasis:names:tc:emergency:cap:1.2">
  <identifier>AQUAFORECAST-{X(cid.upper())}-{now.strftime('%Y%m%d%H')}</identifier>
  <sender>{sender}</sender>
  <sent>{now.isoformat()}</sent>
  <status>{stat}</status>
  <msgType>Alert</msgType>
  <scope>Public</scope>
  <info>
    <language>en-IN</language>
    <category>Infra</category>
    <event>Water supply shortfall</event>
    <urgency>Future</urgency>
    <severity>{sev}</severity>
    <certainty>Possible</certainty>
    <headline>{X(head)}</headline>
    <description>{X(desc)}</description>
    <instruction>{X(inst)}</instruction>
    <area>
      <areaDesc>{X(city['name'])}, {X(city.get('state', ''))}</areaDesc>
      <circle>{city['lat']},{city['lon']} 15</circle>
    </area>
  </info>
</alert>
"""
