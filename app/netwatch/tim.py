"""What to send TIM, in Italian: a message its reader can act on, written from the same
numbers as the charts. HTML, every value escaped; the page copies it as text."""
from datetime import datetime
from html import escape

GIORNI = ["lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"]
MESI = ["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto", "settembre", "ottobre", "novembre", "dicembre"]


def _n(v, dp=0):
    if v is None:
        return "–"
    # A dot for the thousands from 10.000 on, as the page writes them: 1000, 2869, 12.400.
    s = f"{v:,.{dp}f}" if dp else f"{round(v):,}" if v >= 9999.5 else str(round(v))
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def _ora(t, secondi=False):
    return datetime.fromtimestamp(t / 1000).strftime("%H:%M:%S" if secondi else "%H:%M")


def _giorno(t):
    d = datetime.fromtimestamp(t / 1000)
    return f"{GIORNI[d.weekday()]} {d.day} {MESI[d.month - 1]}"


def _durata(s):
    s = round(s or 0)
    m, r = divmod(s, 60)
    if not m:
        return f"{s} s"
    if m < 60:
        return f"{m} min" + (f" {r} s" if r else "")
    return f"{m // 60} h" + (f" {m % 60} min" if m % 60 else "")


def _misure(ore):
    """How long the measurements ran, as one would say it."""
    if ore is None:
        return "–"
    if ore >= 48:
        return f"{round(ore / 24)} giorni"
    return _durata(ore * 3600) if ore < 1 else "1 ora" if round(ore) == 1 else f"{round(ore)} ore"


def _fasce(hours):
    """The hours that hold most of it, in the clock's order, those that touch as one: "tra le 20:00 e le 22:00"."""
    spans = []
    for h in sorted(hours):
        if spans and spans[-1][1] == h:
            spans[-1][1] = h + 1
        else:
            spans.append([h, h + 1])
    return " e ".join(f"tra le {a:02d}:00 e le {b % 24:02d}:00" for a, b in spans)


def tim_summary(d) -> str:
    s, plan = d["summary"], d["plan"]
    e = lambda x: escape(str(x))  # noqa: E731
    line = [o for o in d["outages"] if o["kind"] == "line"]
    n = s["outages"]
    punti = []
    if n:
        quante = "Una disconnessione" if n == 1 else f"{_n(n)} disconnessioni"
        totale = "" if n == 1 else f", per un totale di {_durata((s['downMinutes'] or 0) * 60)} senza internet"
        lunga = f"È durata {_durata(s['longestSec'])}" if n == 1 else f"La più lunga è durata {_durata(s['longestSec'])}"
        quando = f"; si concentrano soprattutto {_fasce(s['worstHours'])}" if n > 1 and s["worstHours"] else ""
        punti.append(f"<strong>{e(quante)}</strong>{e(totale)}. {e(lunga)}{e(quando)}. "
                     "Nel frattempo il router di casa continuava a rispondere: il guasto non è nella rete di casa, è sulla linea.")
    else:
        punti.append("<strong>Nessuna disconnessione</strong> nel periodo misurato.")
    if s["downMedian"] is not None:
        punti.append(f"<strong>Velocità in download: {e(_n(s['downMedian']))} Mbit/s</strong> sui {e(_n(plan['downMbps']))} previsti dal contratto. "
                     f"In upload, {e(_n(s['upMedian']))} Mbit/s su {e(_n(plan['upMbps']))}. "
                     f"Sono valori mediani su {e(_n(s['speedTests']))} test, con quattro trasferimenti in contemporanea.")
    persi = f"<strong>Pacchetti persi: {e(_n(s['internetLoss'], 1))}%</strong> verso internet, {e(_n(s['routerLoss'], 1))}% verso il router di casa."
    if (s["internetLoss"] or 0) > (s["routerLoss"] or 0):
        persi += " Si perdono quindi dopo il router, sulla linea."
    punti.append(persi)
    sessioni = d.get("ipChanges") or []
    if sessioni:
        k = len(sessioni)
        quante = "una volta" if k == 1 else f"{_n(k)} volte"
        ultima = sessioni[-1]["ts"]
        punti.append(f"<strong>Sessione PPPoE riaperta {e(quante)}</strong>: a ogni riapertura la rete TIM mi ha assegnato un nuovo indirizzo IP pubblico"
                     f"{'' if k == 1 else ', l’ultima volta'} {e(_giorno(ultima))} alle {e(_ora(ultima))}. "
                     "Lo conferma un controllo dell’indirizzo ogni 30 secondi.")
    if s["tcpBadPct"]:
        punti.append(f"<strong>Connessioni lente o non riuscite: {e(_n(s['tcpBadPct'], 1))}%</strong>. "
                     "Sono quelle che non si aprono, o che impiegano più di un secondo.")
    if n and plan.get("router") and plan.get("bras"):
        # What the router's log says at each drop: known only to whoever read it (netwatch.config.json).
        punti.append(f"A ogni caduta il router ({e(plan['router'])}) registra «LCP TermReq due to Peer not responding»: "
                     f"è il vostro BRAS ({e(plan['bras'])}) che smette di rispondere.")
    if _giorno(d["from"]) == _giorno(d["to"]):
        periodo = f"{_giorno(d['from'])}, dalle {_ora(d['from'])} alle {_ora(d['to'])}"
    else:
        periodo = f"da {_giorno(d['from'])} alle {_ora(d['from'])} a {_giorno(d['to'])} alle {_ora(d['to'])}"
    problema = ("cade di continuo e va molto più lenta di quanto previsto dal contratto" if n > 1
                else "va molto più lenta di quanto previsto dal contratto")
    elenco = "".join(
        f"<li>{e(_giorno(o['start']))}, {e(_ora(o['start'], True))}: {e(_durata(o['seconds']))}{' (ancora in corso)' if o.get('ongoing') else ''}</li>"
        for o in reversed(line[-25:]))
    return f"""
<p>Buongiorno, la mia linea {e(plan['name'])} {problema}.</p>
<p>Un monitor in casa la controlla ogni secondo, giorno e notte. Questi sono i dati raccolti {e(periodo)} ({e(_misure(s['monitoredHours']))} di misure effettive):</p>
<ul>
{chr(10).join(f'<li>{p}</li>' for p in punti)}
</ul>
<p>Chiedo una verifica della linea e del BRAS, e il ripristino della velocità prevista dal contratto.</p>
{f'<p>{"Le ultime disconnessioni" if len(line) > 25 else "Le disconnessioni"}, con la durata:</p><ul class="elenco">{elenco}</ul>' if elenco else ''}"""
