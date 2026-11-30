import json
import re
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

DATA_FILE = Path("psv-data.json")

POWERGAS_URL = "https://www.powergas.it/indici/psv/"
LUCEGAS_URL = "https://luce-gas.it/guida/mercato/andamento-prezzo/gas-metano"

TIM_LUCE_URL = "https://www.tim.it/luce-gas"
WATTENE_LUCE_URL = "https://wattene.it/offerta/luce/casa/fissa/monoraria/tim-energia-luce-special"

MONTH_MAP = {
    "gennaio": "01",
    "febbraio": "02",
    "marzo": "03",
    "aprile": "04",
    "maggio": "05",
    "giugno": "06",
    "luglio": "07",
    "agosto": "08",
    "settembre": "09",
    "ottobre": "10",
    "novembre": "11",
    "dicembre": "12",
}

MONTH_LABELS = {
    "01": "Gennaio",
    "02": "Febbraio",
    "03": "Marzo",
    "04": "Aprile",
    "05": "Maggio",
    "06": "Giugno",
    "07": "Luglio",
    "08": "Agosto",
    "09": "Settembre",
    "10": "Ottobre",
    "11": "Novembre",
    "12": "Dicembre",
}

MONTH_REGEX = (
    r"\b(gennaio|febbraio|marzo|aprile|maggio|giugno|luglio|agosto|"
    r"settembre|ottobre|novembre|dicembre)\s+(202[5-9])\b"
)


def fetch_html(url: str) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/128.0.0.0 Safari/537.36"
            ),
            "Accept-Language": "it-IT,it;q=0.9",
        },
    )
    with urllib.request.urlopen(req, timeout=25) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def strip_html(html: str) -> str:
    text = re.sub(r"<script.*?</script>", " ", html, flags=re.S | re.I)
    text = re.sub(r"<style.*?</style>", " ", text, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text)


# ==================== PARSER GAS (PSV) ====================

def parse_psv_entries(html: str) -> dict:
    found = {}

    # 1) Cerca nelle righe di tabella <tr>
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", html, flags=re.S | re.I):
        clean_row = strip_html(row)
        m_date = re.search(MONTH_REGEX, clean_row, flags=re.I)
        if not m_date:
            continue

        after_date = clean_row[m_date.end():]
        m_val = re.search(r"\b(\d[.,]\d{2,6})\b", after_date)
        if not m_val:
            continue

        try:
            value = round(float(m_val.group(1).replace(",", ".")), 6)
        except ValueError:
            continue

        if 0.10 <= value <= 3.00:
            key = f"{m_date.group(2)}-{MONTH_MAP[m_date.group(1).lower()]}"
            found.setdefault(key, value)

    if found:
        return found

    # 2) Fallback testo libero
    clean_text = strip_html(html)
    pattern = re.compile(
        MONTH_REGEX + r".{0,80}?(\d[.,]\d{2,6})\s*€\s*/?\s*smc",
        re.IGNORECASE,
    )
    for match in pattern.finditer(clean_text):
        try:
            value = round(float(match.group(3).replace(",", ".")), 6)
        except ValueError:
            continue

        if 0.10 <= value <= 3.00:
            key = f"{match.group(2)}-{MONTH_MAP[match.group(1).lower()]}"
            found.setdefault(key, value)

    return found


# ==================== PARSER LUCE (TIM ENERGIA FISSO) ====================

def fetch_tim_luce_price() -> dict | None:
    # 1) Fonte primaria: pagina ufficiale TIM Energia
    try:
        html = fetch_html(TIM_LUCE_URL)
        text = strip_html(html)

        m_price = re.search(
            r"(?:Componente\s+Luce|TIM\s+Energia\s+Luce|Prezzo\s+Monorario).{0,240}?(\d[.,]\d{2,6})\s*€\s*/?\s*kWh",
            text,
            flags=re.IGNORECASE,
        )
        if m_price:
            val = round(float(m_price.group(1).replace(",", ".")), 6)
            if 0.08 <= val <= 0.60:
                valid_until = ""
                m_valid = re.search(
                    r"Condizioni\s+Economiche\s+Luce(?:\s+e\s+Gas)?\s+valide\s+fino(?:\s+al)?\s+(\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4})",
                    text,
                    flags=re.IGNORECASE,
                )
                if m_valid:
                    valid_until = m_valid.group(1)

                print(f"TIM Luce letto da tim.it: {val} €/kWh (valido fino al {valid_until or 'n/d'})")
                return {
                    "costoMateriaKwh": val,
                    "validUntil": valid_until,
                    "source": TIM_LUCE_URL,
                }
    except Exception as exc:
        print(f"TIM Luce non leggibile da tim.it: {exc}")

    # 2) Fallback: Wattene (dati ufficiali Portale Offerte ARERA)
    try:
        html = fetch_html(WATTENE_LUCE_URL)
        text = strip_html(html)

        m_price = re.search(
            r"(?:Energia\s+rinnovabile|Componente\s+energia).{0,90}?(\d[.,]\d{2,6})\s*€\s*/?\s*kWh",
            text,
            flags=re.IGNORECASE,
        )
        if m_price:
            val = round(float(m_price.group(1).replace(",", ".")), 6)
            if 0.08 <= val <= 0.60:
                valid_until = ""
                m_valid = re.search(
                    r"Attivabile\s+fino\s+al\s+(\d{1,2}\s+[a-zàèéìòù]+\s+202\d)",
                    text,
                    flags=re.IGNORECASE,
                )
                if m_valid:
                    valid_until = m_valid.group(1)

                print(f"TIM Luce letto da wattene.it: {val} €/kWh (valido fino al {valid_until or 'n/d'})")
                return {
                    "costoMateriaKwh": val,
                    "validUntil": valid_until,
                    "source": WATTENE_LUCE_URL,
                }
    except Exception as exc:
        print(f"TIM Luce non leggibile da wattene.it: {exc}")

    return None


def main():
    if DATA_FILE.exists():
        data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    else:
        data = {
            "updatedAt": "",
            "source": "Mercato PSV Italia",
            "unit": "EUR/Smc",
            "months": {},
            "luce": {
                "costoMateriaKwh": 0.199,
                "validUntil": "17/12/2026",
                "updatedAt": "",
                "source": TIM_LUCE_URL,
            },
        }

    months = data.get("months", {})
    today = datetime.now(timezone.utc)
    today_str = today.strftime("%Y-%m-%d")
    current_ym = today.strftime("%Y-%m")
    updated_any = False

    # --- A) AGGIORNAMENTO GAS PSV ---
    # 1. Powergas: mesi ufficiali chiusi (PCS 38,52 MJ/Smc, 6 decimali)
    try:
        pg_entries = parse_psv_entries(fetch_html(POWERGAS_URL))
        if pg_entries:
            for ym, val in pg_entries.items():
                if ym >= current_ym:
                    continue
                existing = months.get(ym)
                if existing and existing.get("status") == "definitivo":
                    continue
                year, m_num = ym.split("-")
                months[ym] = {
                    "label": f"{MONTH_LABELS[m_num]} {year}",
                    "psv": val,
                    "status": "definitivo",
                }
            updated_any = True
            print(f"Powergas: letti {len(pg_entries)} mesi storici.")
    except Exception as exc:
        print(f"Powergas non raggiungibile: {exc}")

    # 2. Luce-Gas.it: mese in corso (provvisorio) e nuovi mesi non ancora su Powergas
    try:
        lg_entries = parse_psv_entries(fetch_html(LUCEGAS_URL))
        if lg_entries:
            for ym, val in lg_entries.items():
                existing = months.get(ym)
                if existing and existing.get("status") == "definitivo":
                    continue
                year, m_num = ym.split("-")
                is_provvisorio = ym >= current_ym
                label = f"{MONTH_LABELS[m_num]} {year}"
                if is_provvisorio:
                    label += " (provvisorio)"
                months[ym] = {
                    "label": label,
                    "psv": val,
                    "status": "provvisorio",
                }
            updated_any = True
            print(f"Luce-Gas.it: letti {len(lg_entries)} mesi (incluso mese corrente).")
    except Exception as exc:
        print(f"Luce-Gas.it non raggiungibile: {exc}")

    data["months"] = dict(sorted(months.items()))

    # --- B) AGGIORNAMENTO PREZZO FISSO TIM LUCE ---
    luce_info = fetch_tim_luce_price()
    if luce_info:
        data["luce"] = {
            "costoMateriaKwh": luce_info["costoMateriaKwh"],
            "validUntil": luce_info["validUntil"],
            "updatedAt": today_str,
            "source": luce_info["source"],
        }
        updated_any = True

    if updated_any:
        data["updatedAt"] = today_str
        DATA_FILE.write_text(
            json.dumps(data, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        print("psv-data.json aggiornato correttamente (Gas + TIM Luce).")
    else:
        print("Nessun dato estratto: psv-data.json lasciato invariato.")


if __name__ == "__main__":
    main()
