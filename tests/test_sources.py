"""Tests des lecteurs SIRI Lite et GTFS sur des extraits au format réel."""
import io, json, sys, zipfile
from datetime import date
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import collect, build_schedule

SIRI = b"""<?xml version="1.0" encoding="UTF-8"?><Siri xmlns="http://www.siri.org.uk/siri" version="2.0"><ServiceDelivery>
<ResponseTimestamp>2026-11-27T09:51:13.652Z</ResponseTimestamp><EstimatedTimetableDelivery><EstimatedJourneyVersionFrame>
<EstimatedVehicleJourney><DestinationRef>87751008</DestinationRef><DestinationName>Marseille Saint-Charles</DestinationName>
<ProductCategoryRef>FR:TypeOfProductCategory::highSpeedRail::</ProductCategoryRef><TrainNumbers><TrainNumberRef>6107</TrainNumberRef></TrainNumbers>
<RecordedCalls><RecordedCall><StopPointRef>FR:ScheduledStopPoint::87686006</StopPointRef><AimedDepartureTime>2026-11-27T09:38:00+01:00</AimedDepartureTime><DeparturePlatformName>K</DeparturePlatformName></RecordedCall></RecordedCalls>
<EstimatedCalls><EstimatedCall><StopPointRef>FR:ScheduledStopPoint::87723197</StopPointRef><AimedArrivalTime>2026-11-27T11:30:00+01:00</AimedArrivalTime></EstimatedCall></EstimatedCalls>
</EstimatedVehicleJourney>
<EstimatedVehicleJourney><DestinationRef>87471003</DestinationRef><ProductCategoryRef>FR:TypeOfProductCategory::highSpeedRail::</ProductCategoryRef><TrainNumbers><TrainNumberRef>8085</TrainNumberRef></TrainNumbers>
<EstimatedCalls><EstimatedCall><StopPointRef>FR:ScheduledStopPoint::87391003</StopPointRef><AimedDepartureTime>2026-11-27T10:56:00+01:00</AimedDepartureTime></EstimatedCall></EstimatedCalls>
</EstimatedVehicleJourney>
<EstimatedVehicleJourney><DestinationRef>87686006</DestinationRef><TrainNumbers><TrainNumberRef>6108</TrainNumberRef></TrainNumbers>
<EstimatedCalls><EstimatedCall><StopPointRef>FR:ScheduledStopPoint::87686006</StopPointRef><AimedArrivalTime>2026-11-27T10:56:00+01:00</AimedArrivalTime><ArrivalPlatformName>M</ArrivalPlatformName></EstimatedCall></EstimatedCalls>
</EstimatedVehicleJourney>
</EstimatedJourneyVersionFrame></EstimatedTimetableDelivery></ServiceDelivery></Siri>"""

def test_siri():
    days, names = collect.from_siri(SIRI)
    now, ps = days["2026-11-27"]
    assert now == 10 * 3600 + 51 * 60 + 13, now
    assert ps == [{"s": "87686006", "n": "6107", "d": 34680, "de": "87751008", "pr": "highSpeedRail", "v": "K"},
                  {"s": "87391003", "n": "8085", "d": 39360, "de": "87471003", "pr": "highSpeedRail", "v": ""},
                  {"s": "87686006", "n": "6108", "a": 39360, "o": "", "pr": "", "v": "M"}], ps
    assert names["87751008"] == "Marseille Saint-Charles"
    # fusion avec Train Nomade sur la même clé
    store = {}
    collect.merge([{"s": "87686006", "n": "6107", "d": 34680, "de": "87751008", "pr": "highSpeedRail", "v": "Hall 1"}], 37000, store, "tn")
    collect.merge(ps, now, store, "siri")
    collect.merge([{"s": "87686006", "n": "6107", "d": 34680, "de": "87751008", "pr": "highSpeedRail", "v": "K"}], 39200, store, "tn")
    r = store["trains"]["87686006|6107|34680"]
    assert len(store["arrivees"]) == 1 and store["arrivees"]["87686006|6108|39360"]["v"] == "M"
    # un train de la veille vu après minuit : l'heure de relevé dépasse 24 h, pas un affichage précoce
    late = SIRI.replace(b"2026-11-27T09:51:13.652Z", b"2026-11-28T01:30:00Z")
    days2, _ = collect.from_siri(late)
    assert days2["2026-11-27"][0] == 24 * 3600 + 2 * 3600 + 30 * 60, days2["2026-11-27"][0]
    assert r["hall"] == "Hall 1" and r["v"] == "K" and r["vs"] == {"siri": "K", "tn": "K"} and len(r["hist"]) == 1 and r["src"] == ["tn", "siri"], r

def gtfs_zip():
    files = {
        "stops.txt": "stop_id,stop_name\nStopArea:OCE87686006,Paris Gare de Lyon\nStopPoint:OCETGV INOUI-87686006,Paris Gare de Lyon\nStopPoint:OCETGV INOUI-87751008,Marseille Saint-Charles\nStopPoint:OCETrain TER-87686006,Paris Gare de Lyon\nStopPoint:OCETrain TER-87684001,Montargis\n",
        "stop_times.txt": "trip_id,arrival_time,departure_time,stop_id,stop_sequence,stop_headsign,pickup_type,drop_off_type\n"
            "T1,09:38:00,09:38:00,StopPoint:OCETGV INOUI-87686006,0,,0,1\nT1,12:50:00,12:50:00,StopPoint:OCETGV INOUI-87751008,1,,1,0\n"
            "T2,06:00:00,06:00:00,StopPoint:OCETGV INOUI-87751008,0,,0,1\nT2,09:20:00,09:20:00,StopPoint:OCETGV INOUI-87686006,1,,1,0\n"
            "T3,24:10:00,24:10:00,StopPoint:OCETrain TER-87686006,0,,0,1\nT3,25:20:00,25:20:00,StopPoint:OCETrain TER-87684001,1,,1,0\n",
        "trips.txt": "route_id,service_id,trip_id,trip_headsign,direction_id\nR,S1,T1,6107,0\nR,S1,T2,6108,1\nR,S2,T3,860001,0\n",
        "calendar_dates.txt": "service_id,date,exception_type\nS1,20261127,1\nS1,20261128,1\nS1,20261201,2\nS2,20261127,1\nS1,20270301,1\n",
    }
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for k, v in files.items(): z.writestr(k, v)
    return zipfile.ZipFile(io.BytesIO(b.getvalue()))

def test_gtfs():
    m = build_schedule.build(gtfs_zip(), today=date(2026, 11, 27))
    j = m["jours"]
    assert set(j) == {"2026-11-27", "2026-11-28"}, j
    assert j["2026-11-27"]["87686006"] == [["6107", 34680, "87751008", "highSpeedRail"]], j
    assert j["2026-11-28"]["87686006"] == [["860001", 600, "87684001", "regionalRail"], ["6107", 34680, "87751008", "highSpeedRail"]], j
    assert m["noms"] == {"87751008": "Marseille Saint-Charles", "87684001": "Montargis"}, m["noms"]

test_siri(); test_gtfs(); print("OK")
