"""Holt die NFL-Ergebnisse, rechnet die Tabelle und schreibt site/data.json (verschlüsselt)."""
import json, os, base64, datetime, urllib.request
from zoneinfo import ZoneInfo

SAISON = 2026
URL = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard?dates={}&seasontype={}&week={}"
# ESPN-Kürzel -> Name wie in der Excel
T = dict(x.split(":") for x in ("ARI:Cardinals ATL:Falcons BAL:Ravens BUF:Bills CAR:Panthers CHI:Bears CIN:Bengals "
 "CLE:Browns DAL:Cowboys DEN:Broncos DET:Lions GB:Packers HOU:Texans IND:Colts JAX:Jaguars KC:Chiefs LV:Raiders "
 "LAC:Chargers LAR:Rams MIA:Dolphins MIN:Vikings NE:Patriots NO:Saints NYG:Giants NYJ:Jets PHI:Eagles PIT:Steelers "
 "SF:49ers SEA:Seahawks TB:Buccs TEN:Titans WSH:Commanders").split())

def hole():
    spiele = []
    for typ, wochen in ((2, range(1, 19)), (3, (1, 2, 3, 5))):   # 4 = Pro Bowl
        for w in wochen:
            with urllib.request.urlopen(URL.format(SAISON, typ, w), timeout=30) as r:
                events = json.load(r).get("events", [])
            for e in events:
                c = e["competitions"][0]
                teams = {x["homeAway"]: x for x in c["competitors"]}
                s = {"typ": typ, "woche": w, "status": c["status"]["type"]["state"], "zeit": e.get("date")}  # pre / in / post
                for k, seite in (("heim", "home"), ("gast", "away")):
                    x = teams[seite]
                    s[k] = T.get(x["team"]["abbreviation"])
                    s[k + "P"] = int(x.get("score") or 0)
                spiele.append(s)
    return spiele

def rechne(spiele, spieler):
    pkt = {t: [0.0] * 18 for t in T.values()}
    runden = {t: set() for t in T.values()}
    bonus = {t: 0 for t in T.values()}
    for s in spiele:
        paar = ((s["heim"], s["heimP"], s["gastP"]), (s["gast"], s["gastP"], s["heimP"]))
        for team, eigene, fremde in paar:
            if team not in pkt:      # Playoff-Gegner steht noch nicht fest
                continue
            if s["typ"] == 2:
                if s["status"] == "post":
                    pkt[team][s["woche"] - 1] += 1 if eigene > fremde else 0.5 if eigene == fremde else 0
            else:
                runden[team].add(s["woche"])
                if s["woche"] == 5 and s["status"] == "post" and eigene > fremde:
                    bonus[team] += 5
    for t, r in runden.items():
        if r:
            hoechste = max(r)        # Freilos-Teams bekommen alle früheren Runden mit
            bonus[t] += 2 + 3 * sum(hoechste >= x for x in (2, 3, 5))
    feld = {t: [""] * 18 for t in T.values()}   # "" offen, B Freilos, sonst 1 / 0.5 / 0
    for w in range(1, 19):
        woche = [s for s in spiele if s["typ"] == 2 and s["woche"] == w]
        dabei = {s[k] for s in woche for k in ("heim", "gast")}
        for t in feld:
            if woche and t not in dabei:
                feld[t][w - 1] = "B"
        for s in woche:
            for t in (s["heim"], s["gast"]):
                if t in feld and s["status"] == "post":
                    feld[t][w - 1] = pkt[t][w - 1]
                elif t in feld and s["status"] == "in":
                    feld[t][w - 1] = "live"
    tabelle = []
    for name, teams in spieler.items():
        liste = [{"team": t, "regular": sum(pkt[t]), "bonus": bonus[t], "feld": feld[t]} for t in teams]
        tabelle.append({"nr": list(spieler).index(name), "name": name, "teams": liste,
                        "wochen": [sum(pkt[t][i] for t in teams) for i in range(18)],
                        "punkte": sum(x["regular"] + x["bonus"] for x in liste)})
    tabelle.sort(key=lambda x: -x["punkte"])
    # Spieltag: die früheste Woche mit noch nicht beendeten Spielen, sonst die letzte
    offen = [(s["typ"], s["woche"]) for s in spiele if s["status"] != "post"]
    akt = min(offen) if offen else max(((s["typ"], s["woche"]) for s in spiele), default=None)
    wer = {t: name for name, teams in spieler.items() for t in teams}
    runde = {1: "Wild Card", 2: "Divisional Round", 3: "Conference-Finale", 5: "Super Bowl"}
    plan = None
    if akt:
        plan = {"titel": f"Woche {akt[1]}" if akt[0] == 2 else runde[akt[1]],
                "spiele": sorted(({**s, "heimWer": wer.get(s["heim"]), "gastWer": wer.get(s["gast"])}
                                  for s in spiele if (s["typ"], s["woche"]) == akt), key=lambda s: s.get("zeit") or "")}
    return {"plan": plan, "stand": datetime.datetime.now(ZoneInfo("Europe/Vienna")).strftime("%d.%m.%Y %H:%M"),
            "live": any(s["status"] == "in" for s in spiele), "tabelle": tabelle}

def trend(spiele, spieler):
    """Rangliste plus Punkte der aktuellen Woche und Platzänderung gegenüber der Vorwoche."""
    d = rechne(spiele, spieler)
    gestartet = [(s["typ"], s["woche"]) for s in spiele if s["status"] != "pre"]
    if not gestartet:
        return d
    typ, woche = max(gestartet)
    vorher = {x["name"]: x["punkte"] for x in rechne([s for s in spiele if (s["typ"], s["woche"]) < (typ, woche)], spieler)["tabelle"]}
    platz = lambda punkte, p: 1 + sum(q > p for q in punkte)
    jetzt = [x["punkte"] for x in d["tabelle"]]
    for x in d["tabelle"]:
        x["platz"] = platz(jetzt, x["punkte"])
        x["diff"] = platz(vorher.values(), vorher[x["name"]]) - x["platz"]   # + = nach oben
        x["neu"] = x["punkte"] - vorher[x["name"]]
    d["woche"] = f"Woche {woche}" if typ == 2 else "Playoffs"
    return d

def verschluessle(daten, passwort):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    from cryptography.hazmat.primitives import hashes
    salt, iv = os.urandom(16), os.urandom(12)
    key = PBKDF2HMAC(hashes.SHA256(), 32, salt, 600000).derive(passwort.encode())
    ct = AESGCM(key).encrypt(iv, json.dumps(daten).encode(), None)
    return {k: base64.b64encode(v).decode() for k, v in (("salt", salt), ("iv", iv), ("ct", ct))}

if __name__ == "__main__":
    daten = trend(hole(), json.loads(os.environ["SPIELER"]))
    daten["hall"] = json.loads(os.environ.get("HALL") or "null")
    os.makedirs("site", exist_ok=True)
    with open("site/data.json", "w") as f:
        json.dump(verschluessle(daten, os.environ["PASSWORT"]), f)
    with open("index.html", encoding="utf-8") as q, open("site/index.html", "w", encoding="utf-8") as z:
        z.write(q.read())
