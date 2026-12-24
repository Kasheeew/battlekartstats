"""Snapshot der freien Plätze für heute und die nächsten Tage -> docs/daten.json
Aufruf: python snapshot.py [--tage 7] [--zeigen]
Ohne --tage: 30 Tage beim ersten Lauf, danach 7."""
import argparse, json
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
from playwright.sync_api import sync_playwright

URL = "https://www.battlekart.com/de/wien/booking"
DATEI = Path(__file__).parent / "docs" / "daten.json"
MAX_SPIELER = 12
NEU = "#games_list .game:not([data-alt])"
JS = """els => els.map(e => [e.querySelector('.game_time').textContent.trim(),
                           e.classList.contains('disabled')])"""


def klick_falls_da(page, text, timeout):
    try:
        page.get_by_text(text, exact=True).filter(visible=True).first.click(timeout=timeout)
    except Exception:
        pass


def waehle_datum(page, tag):
    """False, wenn der Tag nicht buchbar ist."""
    zelle = page.locator(
        f'.datepicker--cell-day[data-date="{tag.day}"][data-month="{tag.month - 1}"]'
        f'[data-year="{tag.year}"]:not(.-other-month-):visible')
    page.locator(".datepicker--cell-day:visible").first.wait_for()
    for _ in range(3):
        if zelle.count():
            break
        page.locator('.datepicker--nav-action[data-action="next"]:visible').click()
        page.wait_for_timeout(1000)
    klassen = zelle.get_attribute("class")
    if "-disabled-" in klassen:
        return False
    if "-selected-" not in klassen:  # erneuter Klick würde abwählen
        zelle.click()
        page.wait_for_timeout(2000)
    if page.locator("#calendar_submit").is_visible():
        try:
            page.locator("#calendar_submit").click(timeout=5000)
        except Exception:
            pass  # Seite hat selbst weitergeschaltet
    return True


def stufe(page, spieler, tag):
    """[(zeit, voll), ...] für diese Spielerzahl, None wenn Tag nicht buchbar."""
    if spieler == 1:
        page.goto(URL)
        for text in ("Alle ablehnen", "Ablehnen"):
            klick_falls_da(page, text, 1000)
        klick_falls_da(page, "Bestätige die Auswahl des Centers", 8000)
    else:
        page.evaluate("document.querySelectorAll('#games_list .game')"
                      ".forEach(e => e.dataset.alt = '1')")
        page.locator("#games_prev").click()
        page.locator("#amount_submit:visible, #calendar_prev:visible").first.wait_for()
        if not page.locator("#amount_submit").is_visible():
            page.locator("#calendar_prev").click()

    zeile = page.locator("tr:visible", has_text="Erwachsene")
    feld = zeile.locator("input")
    for _ in range(spieler):
        if int(feld.input_value() or 0) >= spieler:
            break
        zeile.locator("td.amount_plus").click()
        page.wait_for_timeout(80)
    if int(feld.input_value() or 0) < spieler:
        return []
    page.locator("#amount_submit").click()

    page.locator(f"#calendar_submit:visible, {NEU}:visible").first.wait_for()
    if page.locator("#calendar_submit").is_visible() and not waehle_datum(page, tag):
        return None
    page.locator(NEU).first.wait_for(state="attached")
    page.wait_for_timeout(1500)
    # Sicherheitscheck: steht wirklich das gewünschte Datum oben?
    page.get_by_text(f"{tag:%d.%m.%Y}").filter(visible=True).first.wait_for()
    return page.locator(NEU).evaluate_all(JS)


def scanne(browser, tag):
    context = browser.new_context(locale="de-AT", timezone_id="Europe/Vienna",
                                  viewport={"width": 1280, "height": 1000})
    page = context.new_page()
    page.set_default_timeout(20000)
    try:
        frei = {}
        for n in range(1, MAX_SPIELER + 1):
            roh = stufe(page, n, tag)
            if roh is None:
                return None
            if n == 1:
                frei = {zeit: 0 for zeit, _ in roh}
            buchbar = [zeit for zeit, voll in roh if not voll and zeit in frei]
            for zeit in buchbar:
                frei[zeit] = n
            if not buchbar:
                break
        return frei
    finally:
        context.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tage", type=int)
    ap.add_argument("--zeigen", action="store_true")
    args = ap.parse_args()
    daten = json.loads(DATEI.read_text(encoding="utf-8")) if DATEI.exists() else []
    tage = args.tage if args.tage is not None else (7 if daten else 30)
    jetzt = datetime.now(ZoneInfo("Europe/Vienna"))
    erfolge = 0
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not args.zeigen)
        for i in range(tage + 1):
            tag = jetzt.date() + timedelta(days=i)
            try:
                frei = scanne(browser, tag)
            except Exception as e:
                print(f"{tag}: Fehler: {str(e)[:300]}", flush=True)
                continue
            daten.append({
                "snapshot": datetime.now(ZoneInfo("Europe/Vienna")).isoformat(timespec="seconds"),
                "datum": tag.isoformat(),
                "geschlossen": frei is None,
                "slots": {z: {"frei": n} for z, n in (frei or {}).items()},
            })
            erfolge += 1
            DATEI.write_text(json.dumps(daten, separators=(",", ":")), encoding="utf-8")
            print(f"{tag}: " + ("nicht buchbar" if frei is None else f"{len(frei)} Slots"), flush=True)
    if not erfolge:
        raise SystemExit("Kein einziger Tag konnte gelesen werden.")


if __name__ == "__main__":
    main()
