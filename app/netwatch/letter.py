"""The message to send the provider: something its reader can act on, written from the same
numbers as the charts, in Italian or in English (`isp.letterLanguage`), naming the provider of
the settings. HTML, every value escaped; the page copies it as text."""
from datetime import datetime
from html import escape as e


def _clock(t, seconds=False):
    return datetime.fromtimestamp(t / 1000).strftime("%H:%M:%S" if seconds else "%H:%M")


def _slow(s, plan):
    """Slower than the contract: the median download under 90% of what it promises."""
    return s["downMedian"] is not None and s["downMedian"] < 0.9 * plan["downMbps"]


class _It:
    DAYS = ["lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"]
    MONTHS = ["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto", "settembre", "ottobre", "novembre", "dicembre"]

    @staticmethod
    def n(v, dp=0):
        if v is None:
            return "–"
        # A dot for the thousands from 10.000 on, as the page writes them: 1000, 2869, 12.400.
        s = f"{v:,.{dp}f}" if dp else f"{round(v):,}" if v >= 9999.5 else str(round(v))
        return s.replace(",", "X").replace(".", ",").replace("X", ".")

    @classmethod
    def day(cls, t):
        d = datetime.fromtimestamp(t / 1000)
        return f"{cls.DAYS[d.weekday()]} {d.day} {cls.MONTHS[d.month - 1]}"

    @staticmethod
    def dur(s):
        s = round(s or 0)
        m, r = divmod(s, 60)
        if not m:
            return f"{s} s"
        if m < 60:
            return f"{m} min" + (f" {r} s" if r else "")
        return f"{m // 60} h" + (f" {m % 60} min" if m % 60 else "")

    @classmethod
    def measured(cls, hours):
        if hours is None:
            return "–"
        if hours >= 48:
            return f"{round(hours / 24)} giorni"
        return cls.dur(hours * 3600) if hours < 1 else "1 ora" if round(hours) == 1 else f"{round(hours)} ore"

    @staticmethod
    def spans(spans):
        return " e ".join(f"tra le {a:02d}:00 e le {b % 24:02d}:00" for a, b in spans)

    def write(self, d, isp, plan, s, line, spans, lan_down):
        n = s["outages"]
        p = []
        if n:
            how_many = "Una disconnessione" if n == 1 else f"{self.n(n)} disconnessioni"
            total = "" if n == 1 else f", per un totale di {self.dur((s['downMinutes'] or 0) * 60)} senza internet"
            longest = f"È durata {self.dur(s['longestSec'])}" if n == 1 else f"La più lunga è durata {self.dur(s['longestSec'])}"
            when = f"; si concentrano soprattutto {self.spans(spans)}" if n > 1 and spans else ""
            p.append(f"<strong>{e(how_many)}</strong>{e(total)}. {e(longest)}{e(when)}. "
                     "Nel frattempo il router di casa continuava a rispondere: il guasto non è nella rete di casa, è sulla linea.")
        else:
            p.append("<strong>Nessuna disconnessione</strong> nel periodo misurato.")
        if s["downMedian"] is not None:
            p.append(f"<strong>Velocità in download: {e(self.n(s['downMedian']))} Mbit/s</strong> sui {e(self.n(plan['downMbps']))} previsti dal contratto. "
                     f"In upload, {e(self.n(s['upMedian']))} Mbit/s su {e(self.n(plan['upMbps']))}. "
                     f"Sono valori mediani su {e(self.n(s['speedTests']))} test, con quattro trasferimenti in contemporanea.")
        lost = f"<strong>Pacchetti persi: {e(self.n(s['internetLoss'], 1))}%</strong> verso internet, {e(self.n(s['routerLoss'], 1))}% verso il router di casa."
        if (s["internetLoss"] or 0) > (s["routerLoss"] or 0):
            lost += " Si perdono quindi dopo il router, sulla linea."
        p.append(lost)
        ips = d.get("ipChanges") or []
        if ips:
            k, last = len(ips), ips[-1]["ts"]
            times = "una volta" if k == 1 else f"{self.n(k)} volte"
            again = "" if k == 1 else ", l’ultima volta"
            what = "Sessione PPPoE riaperta" if isp["connection"] == "pppoe" else "Linea ricollegata"
            p.append(f"<strong>{what} {e(times)}</strong>: a ogni ricollegamento la rete {e(isp['name'])} mi ha assegnato un nuovo indirizzo IP pubblico"
                     f"{again} {e(self.day(last))} alle {e(_clock(last))}. Lo conferma un controllo dell’indirizzo ogni 30 secondi.")
        if s["tcpBadPct"]:
            p.append(f"<strong>Connessioni lente o non riuscite: {e(self.n(s['tcpBadPct'], 1))}%</strong>. "
                     "Sono quelle che non si aprono, o che impiegano più di un secondo.")
        if n and lan_down:
            p.append(f"A ogni caduta il router ({e(lan_down[0])}) registra «LCP TermReq due to Peer not responding»: "
                     f"è il vostro BRAS ({e(lan_down[1])}) che smette di rispondere.")
        if self.day(d["from"]) == self.day(d["to"]):
            period = f"{self.day(d['from'])}, dalle {_clock(d['from'])} alle {_clock(d['to'])}"
        else:
            period = f"da {self.day(d['from'])} alle {_clock(d['from'])} a {self.day(d['to'])} alle {_clock(d['to'])}"
        trouble = {(True, True): "cade di continuo e va molto più lenta di quanto previsto dal contratto", (True, False): "cade di continuo",
                   (False, True): "va molto più lenta di quanto previsto dal contratto", (False, False): "non funziona come dovrebbe"}[(n > 1, _slow(s, plan))]
        drops = "".join(
            f"<li>{e(self.day(o['start']))}, {e(_clock(o['start'], True))}: {e(self.dur(o['seconds']))}{' (ancora in corso)' if o.get('ongoing') else ''}</li>"
            for o in reversed(line[-25:]))
        ask = "della linea e del BRAS" if lan_down else "della linea"
        listed = f'<p>{"Le ultime disconnessioni" if len(line) > 25 else "Le disconnessioni"}, con la durata:</p><ul class="elenco">{drops}</ul>' if drops else ""
        return f"""
<p>Buongiorno, la mia linea {e(isp['name'])} {e(plan['name'])} {trouble}.</p>
<p>Un monitor in casa la controlla ogni secondo, giorno e notte. Questi sono i dati raccolti {e(period)} ({e(self.measured(s['monitoredHours']))} di misure effettive):</p>
<ul>
{chr(10).join(f'<li>{x}</li>' for x in p)}
</ul>
<p>Chiedo una verifica {ask}, e il ripristino della velocità prevista dal contratto.</p>
{listed}"""


class _En:
    @staticmethod
    def n(v, dp=0):
        if v is None:
            return "–"
        return f"{v:,.{dp}f}" if dp else f"{round(v):,}" if v >= 9999.5 else str(round(v))

    @staticmethod
    def day(t):
        d = datetime.fromtimestamp(t / 1000)
        return f"{d.strftime('%A')} {d.day} {d.strftime('%B')}"

    @staticmethod
    def dur(s):
        s = round(s or 0)
        m, r = divmod(s, 60)
        if not m:
            return f"{s} s"
        if m < 60:
            return f"{m} min" + (f" {r} s" if r else "")
        return f"{m // 60} h" + (f" {m % 60} min" if m % 60 else "")

    @classmethod
    def measured(cls, hours):
        if hours is None:
            return "–"
        if hours >= 48:
            return f"{round(hours / 24)} days"
        return cls.dur(hours * 3600) if hours < 1 else "1 hour" if round(hours) == 1 else f"{round(hours)} hours"

    @staticmethod
    def spans(spans):
        return " and ".join(f"between {a:02d}:00 and {b % 24:02d}:00" for a, b in spans)

    def write(self, d, isp, plan, s, line, spans, lan_down):
        n = s["outages"]
        p = []
        if n:
            how_many = "One drop" if n == 1 else f"{self.n(n)} drops"
            total = "" if n == 1 else f", {self.dur((s['downMinutes'] or 0) * 60)} without internet in all"
            longest = f"It lasted {self.dur(s['longestSec'])}" if n == 1 else f"The longest lasted {self.dur(s['longestSec'])}"
            when = f"; most of them fall {self.spans(spans)}" if n > 1 and spans else ""
            p.append(f"<strong>{e(how_many)}</strong>{e(total)}. {e(longest)}{e(when)}. "
                     "All the while the router at home kept answering: the fault is not in the home network, it is on the line.")
        else:
            p.append("<strong>No drops</strong> in the period measured.")
        if s["downMedian"] is not None:
            p.append(f"<strong>Download speed: {e(self.n(s['downMedian']))} Mbit/s</strong> of the {e(self.n(plan['downMbps']))} in the contract. "
                     f"Upload: {e(self.n(s['upMedian']))} Mbit/s of {e(self.n(plan['upMbps']))}. "
                     f"These are medians of {e(self.n(s['speedTests']))} tests, each with four transfers at once.")
        lost = f"<strong>Packets lost: {e(self.n(s['internetLoss'], 1))}%</strong> to the internet, {e(self.n(s['routerLoss'], 1))}% to the router at home."
        if (s["internetLoss"] or 0) > (s["routerLoss"] or 0):
            lost += " They are lost past the router, on the line."
        p.append(lost)
        ips = d.get("ipChanges") or []
        if ips:
            k, last = len(ips), ips[-1]["ts"]
            times = "once" if k == 1 else f"{self.n(k)} times"
            what = "PPPoE session started again" if isp["connection"] == "pppoe" else "Line connected again"
            p.append(f"<strong>{what} {e(times)}</strong>: each time the {e(isp['name'])} network gave the line a new public IP address"
                     f"{'' if k == 1 else ', the last time'} on {e(self.day(last))} at {e(_clock(last))}. The address is checked every 30 seconds.")
        if s["tcpBadPct"]:
            p.append(f"<strong>Slow or failed connections: {e(self.n(s['tcpBadPct'], 1))}%</strong>. "
                     "These are the ones that do not open, or take more than a second.")
        if n and lan_down:
            p.append(f"At each drop the router ({e(lan_down[0])}) logs “LCP TermReq due to Peer not responding”: "
                     f"it is your BRAS ({e(lan_down[1])}) that stops answering.")
        if self.day(d["from"]) == self.day(d["to"]):
            period = f"on {self.day(d['from'])}, from {_clock(d['from'])} to {_clock(d['to'])}"
        else:
            period = f"from {self.day(d['from'])} at {_clock(d['from'])} to {self.day(d['to'])} at {_clock(d['to'])}"
        trouble = {(True, True): "keeps dropping and is much slower than the contract promises", (True, False): "keeps dropping",
                   (False, True): "is much slower than the contract promises", (False, False): "does not work as it should"}[(n > 1, _slow(s, plan))]
        drops = "".join(
            f"<li>{e(self.day(o['start']))}, {e(_clock(o['start'], True))}: {e(self.dur(o['seconds']))}{' (still going on)' if o.get('ongoing') else ''}</li>"
            for o in reversed(line[-25:]))
        ask = "the line and the BRAS" if lan_down else "the line"
        listed = f'<p>{"The latest drops" if len(line) > 25 else "The drops"}, with how long each lasted:</p><ul class="elenco">{drops}</ul>' if drops else ""
        return f"""
<p>Hello, my {e(isp['name'])} {e(plan['name'])} line {trouble}.</p>
<p>A monitor at home checks it every second, day and night. This is what it recorded {e(period)} ({e(self.measured(s['monitoredHours']))} actually measured):</p>
<ul>
{chr(10).join(f'<li>{x}</li>' for x in p)}
</ul>
<p>Please check {ask}, and restore the speed the contract promises.</p>
{listed}"""


WRITERS = {"it": _It(), "en": _En()}


def _hours_together(hours):
    """The hours that hold most of it, in the clock's order, those that touch as one span."""
    spans = []
    for h in sorted(hours):
        if spans and spans[-1][1] == h:
            spans[-1][1] = h + 1
        else:
            spans.append([h, h + 1])
    return spans


def letter(d) -> str:
    """The message, in the language of the settings, from what the report counted."""
    isp = {"name": "TIM", "connection": "pppoe", "letterLanguage": "it", "bras": "", **(d.get("isp") or {})}
    s, plan = d["summary"], d["plan"]
    line = [o for o in d["outages"] if o["kind"] == "line"]
    model = (d.get("router") or {}).get("model", "")
    # The router's log names the provider's BRAS at each drop: said only where both are known.
    lan_down = (model, isp["bras"]) if isp["connection"] == "pppoe" and model and isp["bras"] else None
    writer = WRITERS.get(isp["letterLanguage"], WRITERS["it"])
    return writer.write(d, isp, plan, s, line, _hours_together(s["worstHours"] or []), lan_down)
