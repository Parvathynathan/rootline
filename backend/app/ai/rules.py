"""Built-in analyser. Scores known failure patterns against the evidence, with no model involved.

It proposes the candidate causes a language model is asked to weigh, and it writes the whole
report when no model is configured or the model fails.
"""
from __future__ import annotations

from .schema import Action, Cause, Claim, Findings

# feature -> (weight, why it matters). Features come from evidence.collect().
MOTOR = {"motor", "pump", "compressor", "fan"}
PATTERNS = [
    dict(id="cooling", title="Cooling problem", types=MOTOR, need={"temperature:up"},
         text="Heat built up faster than it was removed. A failed fan, blocked airflow or high ambient temperature would look like this.",
         supports={"temperature:up": (2, "Temperature climbed before the trigger."),
                   "event:thermal": (2, "The controller recorded a thermal alarm."),
                   "current:steady": (2, "Current stayed normal, so extra load does not explain the heat.")},
         against={"current:up": (1, "Current also rose, which points toward load rather than cooling.")},
         unknown="Cooling fan operation and ambient temperature are not monitored.",
         verify=[("Check the cooling fan, airflow path and ambient temperature.", "Confirms or rules out loss of cooling.")],
         fix=("Clear or repair the cooling path before restarting.", "Restarting without cooling is likely to repeat the trip.")),
    dict(id="load", title="Excessive mechanical load or friction", types=MOTOR, need={"current:up", "vibration:up"},
         text="The machine was working harder than usual, for example from a jam, misalignment or a failing bearing.",
         supports={"current:up": (2, "Current rose, so the motor was drawing more power."),
                   "vibration:up": (2, "Vibration rose, which indicates a mechanical change."),
                   "speed:down": (1, "Speed sagged under load."),
                   "temperature:up": (1, "Extra load also produces heat."),
                   "event:overcurrent": (2, "The controller recorded an overcurrent alarm.")},
         against={"current:steady": (2, "Current stayed normal, which argues against extra load."),
                  "vibration:steady": (1, "Vibration did not change.")},
         unknown="Bearing condition and shaft alignment have not been inspected.",
         verify=[("Turn the shaft by hand with power isolated and inspect bearings, coupling and driven load.",
                  "Finds a jam, misalignment or bearing wear.")],
         fix=("Correct the mechanical fault found on inspection, then restart under observation.",
              "Removes the source of the extra load.")),
    dict(id="sensor", title="Sensor or wiring fault", types=None, need={"temperature:jump", "pressure:jump", "vibration:jump", "event:sensor"},
         text="A reading moved in one step that real equipment would take longer to make.",
         supports={"temperature:jump": (2, "Most of the temperature change happened between two readings."),
                   "pressure:jump": (2, "Most of the pressure change happened between two readings."),
                   "vibration:jump": (1, "Most of the vibration change happened between two readings."),
                   "event:sensor": (3, "A sensor fault was logged.")},
         against={"vibration:up": (1, "An independent sensor changed too, so the condition was probably real."),
                  "current:up": (1, "Current changed too, so the condition was probably real.")},
         unknown="Sensor calibration has not been checked.",
         verify=[("Compare the sensor with a handheld instrument.", "Shows whether the reading can be trusted.")],
         fix=("Replace or recalibrate the sensor if it disagrees with the reference.", "Prevents false trips.")),
    dict(id="blockage", title="Blocked discharge or closed valve", types={"pump"}, need={"flow:down"},
         text="Flow dropped while pressure climbed, which happens when liquid has nowhere to go.",
         supports={"flow:down": (2, "Flow fell before the trigger."), "pressure:up": (3, "Discharge pressure rose at the same time."),
                   "event:blockage": (2, "A blockage alarm was logged.")},
         against={"pressure:down": (3, "Pressure fell with flow, which a downstream blockage does not cause.")},
         unknown="Valve positions are not monitored.",
         verify=[("Check discharge valve positions and the downstream line.", "Finds a closed valve or blocked line.")],
         fix=("Open the valve or clear the line, then confirm flow recovers.", "Restores the flow path.")),
    dict(id="suction", title="Loss of suction: blocked strainer, leak or cavitation", types={"pump"}, need={"flow:down"},
         text="Flow and pressure dropped together, which points upstream of the pump.",
         supports={"flow:down": (2, "Flow fell before the trigger."), "pressure:down": (3, "Discharge pressure fell with it."),
                   "vibration:up": (2, "Vibration rose, as it does when a pump cavitates."),
                   "event:strainer": (2, "A suction strainer warning was logged."),
                   "event:cavitation": (2, "A cavitation alarm was logged.")},
         against={"pressure:up": (3, "Pressure rose, which loss of suction does not cause.")},
         unknown="Suction pressure and tank level are not monitored.",
         verify=[("Inspect the suction strainer and check supply tank level.", "The two most common reasons for lost suction."),
                 ("Check the suction line for leaks.", "Air drawn in causes the same symptoms.")],
         fix=("Clean the strainer or restore supply, then prime and restart.", "Running dry damages the seal and impeller.")),
    dict(id="memory", title="Memory exhaustion in the application", types={"application", "host"}, need={"memory:up", "event:out of memory"},
         text="Memory use kept growing until the process could no longer serve requests. A leak or unbounded cache is the usual reason.",
         supports={"memory:up": (2, "Memory grew steadily before the failure."),
                   "event:out of memory": (3, "An out-of-memory error was logged."),
                   "event:gc": (1, "Garbage-collection pauses were logged."),
                   "latency:up": (1, "Latency rose as memory filled.")},
         against={"memory:steady": (3, "Memory did not grow.")},
         unknown="No heap profile is available, so the code responsible is not known.",
         verify=[("Capture a heap profile from a running instance.", "Shows what is holding memory."),
                 ("Compare memory growth with recent deployments.", "Links the growth to a change.")],
         fix=("Restart the service to recover, then fix or roll back the source of growth.", "A restart alone only resets the clock.")),
    dict(id="dependency", title="Slow or failing dependency", types={"application"}, need={"event:timeout", "event:refused"},
         text="Calls to another service failed or timed out, and the failures surfaced here.",
         supports={"event:timeout": (2, "Timeouts to another service were logged."),
                   "event:refused": (2, "Refused connections were logged."), "error_rate:up": (1, "The error rate rose.")},
         against={"memory:up": (1, "Memory growth inside this service is a competing explanation.")},
         unknown="The dependency itself is not monitored here.",
         verify=[("Check the health of the service named in the timeout messages.", "Shows whether the fault started there.")],
         fix=("Restore the dependency and confirm the error rate falls.", "Treats the source and not the symptom.")),
    dict(id="saturation", title="Resource saturation on the host", types={"host"}, need={"cpu:up", "disk:up", "load:up"},
         text="The host ran short of processor time or disk.",
         supports={"cpu:up": (2, "Processor use rose."), "load:up": (1, "System load rose."), "disk:up": (2, "Disk use rose.")},
         against={}, unknown="The process responsible has not been identified.",
         verify=[("List the processes using the most CPU and disk on the host.", "Identifies what is consuming the resource.")],
         fix=("Stop, move or limit the process responsible.", "Frees capacity.")),
    dict(id="network", title="Lost network path or gateway", types=None, need={"integration:down"},
         text="The shared connection failed, so this device may be healthy but unreachable.",
         supports={"connection:lost": (1, "Data stopped arriving."), "integration:down": (3, "The integration itself could not connect.")},
         against={"integration:up": (3, "The integration stayed connected.")},
         unknown="The condition of the equipment since contact was lost is unknown.",
         verify=[("Check the gateway or server and the network between it and the platform.", "Other devices on it will be affected too.")],
         fix=("Restore the connection.", "Data resumes on its own once it is back.")),
    dict(id="device_silent", title="Device powered off, disconnected or hung", types=None, need={"connection:lost"},
         text="This device went quiet while its integration stayed connected, so the fault is local to the device.",
         supports={"connection:lost": (2, "Data stopped arriving."), "integration:up": (2, "The integration stayed connected."),
                   "gap:telemetry": (1, "Reads from this device failed.")},
         against={"integration:down": (3, "The integration was down, which explains the silence without a device fault.")},
         unknown="Power and network status at the device are unknown.",
         verify=[("Check power, network link and controller status at the device.", "Separates a power loss from a communication fault.")],
         fix=("Restore power or communication, then confirm readings resume.", "The alert clears when data returns.")),
]


def score(evidence: dict, device_type: str) -> list[dict]:
    f = evidence["features"]
    out = []
    for p in PATTERNS:
        if p["types"] and device_type not in p["types"]:
            continue
        if not p["need"] & f.keys():
            continue
        sup = [(k, *p["supports"][k]) for k in p["supports"] if k in f]
        con = [(k, *p["against"][k]) for k in p["against"] if k in f]
        total = sum(w for _, w, _ in sup) - sum(w for _, w, _ in con)
        if sup and total > 0:
            out.append({"pattern": p, "score": total, "supporting": sup, "contradicting": con})
    return sorted(out, key=lambda x: -x["score"])


def _claims(rows, f) -> list[Claim]:
    return [Claim(statement=text, evidence=f[k][:3]) for k, _, text in rows]


def immediate(evidence: dict) -> Claim | None:
    """What directly preceded the stop or failure, stated only as a sequence."""
    f, items = evidence["features"], evidence["items"]
    trig = [i for i in items if i["kind"] == "event" and i["ts"] == evidence["anchor"]]
    if not trig:
        return None
    t = trig[0]
    stopped = f.get("state:stopped")
    if stopped:
        return Claim(statement=f"The recorded alarm “{t['title']}” is consistent with the stop that followed it.",
                     evidence=[t["key"], stopped[0]])
    return Claim(statement=f"The first event at the highest severity was “{t['title']}”.", evidence=[t["key"]])


def analyse(evidence: dict, device) -> Findings:
    f, items = evidence["features"], evidence["items"]
    def state(i) -> str:
        n = i["data"].get("count", 1) if i["kind"] == "event" else 1
        return i["title"].rstrip(".") + (f" (logged {n} times)." if n > 1 else ".")

    facts = [Claim(statement=state(i), evidence=[i["key"]]) for i in items
             if (i["kind"] == "telemetry" and i["data"]["direction"] in ("up", "down") or
                 i["kind"] == "event" and i["data"]["severity"] in ("warning", "error", "critical") or
                 i["kind"] in ("gap", "change") or
                 i["kind"] == "alert" and i["data"]["kind"] == "heartbeat")][:14]
    ranked = score(evidence, device.device_type)[:3]
    causes = []
    for i, r in enumerate(ranked):
        lead = r["score"] - (ranked[1]["score"] if i == 0 and len(ranked) > 1 else 0)
        level = "high" if i == 0 and not evidence["thin_baseline"] and r["score"] >= 5 and lead >= 2 and not r["contradicting"] else \
            "medium" if r["score"] >= 3 else "low"
        causes.append(Cause(title=r["pattern"]["title"], explanation=r["pattern"]["text"], confidence=level,
                            supporting=_claims(r["supporting"], f), contradicting=_claims(r["contradicting"], f)))
    confirmed = [i for i in items if i["kind"] == "history" and i["data"].get("confirmed_cause")]
    unknowns = [r["pattern"]["unknown"] for r in ranked] + evidence["unknowns"]
    actions = [Action(step=a, kind="verify", rationale=b) for r in ranked for a, b in r["pattern"]["verify"]]
    if ranked:
        a, b = ranked[0]["pattern"]["fix"]
        actions.append(Action(step=f"If confirmed: {a[0].lower()}{a[1:]}", kind="corrective", rationale=b))
    if confirmed:
        h = confirmed[0]
        facts.append(Claim(statement=f"A previous incident on this device had a confirmed cause: {h['data']['confirmed_cause']}",
                           evidence=[h["key"]]))
    if not causes:
        actions.append(Action(step="Review the device's own logs and controller history for this period.", kind="verify",
                              rationale="They may hold detail that this integration does not provide."))
        unknowns.insert(0, "No known failure pattern matches the evidence collected.")
        summary = f"The evidence collected for {device.external_id} is not enough to suggest a cause."
        conclusion = "insufficient_evidence"
    elif causes[0].confidence == "high":
        conclusion = "probable_cause"
        summary = f"The evidence best fits: {causes[0].title.lower()}. This has not been confirmed on site."
    else:
        conclusion = "candidate_causes"
        others = f", ahead of {causes[1].title.lower()}" if len(causes) > 1 else ""
        summary = f"{causes[0].title} fits the evidence best{others}. The evidence does not settle it."
    return Findings(conclusion=conclusion, summary=summary, immediate_explanation=immediate(evidence),
                    observed_facts=facts, causes=causes, unknowns=list(dict.fromkeys(unknowns)), actions=actions)
