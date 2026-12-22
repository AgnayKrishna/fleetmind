"""Fuel card and mileage import: made-up Latvian, Russian and English files, real Excel files, hostile files, and the
summary per vehicle. Pure functions, no app and no database."""
import io
import json
import random
import time
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape

import pytest

from backend import fuel_import as fi

DATA = Path(__file__).parent / "data"
NOW = datetime(2026, 12, 20, 12, 0)
FLEET = [{"id": "AB-1234", "tank": 600, "unit": "L"}, {"id": "CD-5678", "tank": 80, "unit": "L"},
         {"id": "EV-0001", "tank": 75, "unit": "kWh"}, {"id": "T9", "plate": "GH 9999", "tank": 600, "unit": "L"}]
HEAD = "date;plate;litres;amount;currency;odometer;product;station;card;receipt\n"


def run(text, kind="fuel", name="f.csv", vehicles=FLEET, **kw):
    data = text if isinstance(text, bytes) else text.encode("utf-8")
    return fi.preview(kind, name, data, vehicles, NOW, **kw)


def fuel(*lines, **kw):
    return run(HEAD + "\n".join(lines), **kw)


def one_error(result, column, words):
    assert [e["column"] for e in result["errors"]] == [column], result["errors"]
    assert words in result["errors"][0]["message"], result["errors"]


NS = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'


def xlsx(rows=(), sheet=None, book='<workbookPr/>', extra=None, rel='Target="worksheets/sheet1.xml"'):
    """A small real .xlsx: numbers as numbers, ("f", formula, result) as a formula, other values as shared strings."""
    strings, lines = [], []
    for r, row in rows if rows and isinstance(rows[0], tuple) and isinstance(rows[0][0], int) else enumerate(rows, 1):
        cells = []
        for c, v in enumerate(row):
            ref = f"{chr(65 + c)}{r}"
            if isinstance(v, tuple):
                cells.append(f'<c r="{ref}"><f>{escape(v[1])}</f>' + (f"<v>{v[2]}</v>" if v[2] is not None else "") + "</c>")
            elif isinstance(v, (int, float)):
                cells.append(f'<c r="{ref}"><v>{v}</v></c>')
            elif v:
                strings.append(v)
                cells.append(f'<c r="{ref}" t="s"><v>{len(strings) - 1}</v></c>')
        lines.append(f'<row r="{r}">{"".join(cells)}</row>')
    parts = {
        "xl/workbook.xml": f'<workbook {NS} xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                           f'{book}<sheets><sheet name="Secret" sheetId="2" state="hidden" r:id="rId9"/>'
                           '<sheet name="Fuel" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                                      f'<Relationship Id="rId1" Type="worksheet" {rel}/></Relationships>',
        "xl/sharedStrings.xml": f"<sst {NS}>" + "".join(f"<si><t>{escape(s)}</t></si>" for s in strings) + "</sst>",
        "xl/worksheets/sheet1.xml": sheet or f'<worksheet {NS}><sheetData>{"".join(lines)}</sheetData></worksheet>',
    } | (extra or {})
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in parts.items():
            z.writestr(name, text)
    return buf.getvalue()


# ---------------- the sample files ----------------
@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "cp1257", "utf-16"])
def test_latvian_fuel_file(encoding):
    text = (DATA / "fuel_lv.csv").read_text(encoding="utf-8")
    r = run(text.encode(encoding))
    assert not r["errors"], r["errors"]
    assert [(x["quantity"], x["amount"], x["odometer_km"]) for x in r["rows"]] == [
        (412.5, 668.25, 184230), (1050.0, 1701.0, 187330), (-10.0, -16.2, None)]
    a = r["rows"][0]
    assert (a["vehicle_id"], a["date"], a["time"]) == ("AB-1234", "2026-12-01", "08:15:00")
    assert (a["currency"], a["vat"], a["station"], a["card_last4"]) == ("EUR", 115.98, "Rīga, Krasta iela", "1234")
    assert [x["category"] for x in r["other"]] == ["adblue", "wash"] and r["rows"][2]["refund"]
    messages = " ".join(w["message"] for w in r["warnings"])
    assert "more than the tank" in messages and "a refund" in messages and "a total line" in messages
    assert r["columns"]["odometer"] == "Odometra rādījums"
    assert r["summary"].startswith("3 fuel purchases ready, 2 other purchase(s), 0 already there, 0 error(s)")
    assert "7002 0000" not in json.dumps(r) and "700200" not in json.dumps(r)


@pytest.mark.parametrize("encoding", ["utf-8", "cp1251"])
def test_russian_fuel_file(encoding):
    r = run((DATA / "fuel_ru.csv").read_text(encoding="utf-8").encode(encoding))
    assert not r["errors"], r["errors"]
    a, ev = r["rows"]
    assert (a["vehicle_id"], a["quantity"], a["unit"], a["station"]) == ("AB-1234", 400.5, "L", "Даугавпилс, центр")
    assert (ev["vehicle_id"], ev["quantity"], ev["unit"], ev["odometer_km"]) == ("EV-0001", 60.25, "kWh", 52100)
    assert r["other"][0]["category"] == "wash" and r["other"][0]["amount"] == 15


def test_latvian_mileage_file():
    r = run((DATA / "mileage_lv.csv").read_bytes(), "mileage")
    assert not r["errors"] and [x["odometer_km"] for x in r["rows"]] == [184230, 187900, 91005]
    assert r["summary"].startswith("3 odometer readings ready, 0 already there")


def test_english_file_with_commas_and_points():
    r = run('Date,Registration,Volume (L),"Total, GBP",VAT %,Site\n2026-12-01T08:15:30,GH9999,"1,050.50","1,700.25",20,X\n')
    assert not r["errors"], r["errors"]
    x = r["rows"][0]
    assert (x["vehicle_id"], x["quantity"], x["amount"], x["currency"], x["vat_rate"]) == ("T9", 1050.5, 1700.25, "GBP", 20)


# ---------------- Excel ----------------
def test_excel_dates_numbers_formulas_and_row_numbers():
    rows = [(1, ["Date", "Time", "Plate", "Litres", "Amount", "Currency", "Odometer"]),
            (5, [46357, 0.34375, "AB-1234", 45.123, ("f", "D5*1.6", 72.2), "EUR", 184230]),
            (7, [46358.5, "", "AB-1234", ("f", "[1]Other!A1", None), 70, "EUR", ""])]
    r = run(xlsx(rows), name="f.xlsx")
    x = r["rows"][0]
    assert (x["date"], x["time"], x["quantity"], x["amount"], x["_row"]) == ("2026-12-01", "08:15:00", 45.123, 72.2, 5)
    one_error(r, "litres", "formula without a saved result")          # the link is never opened or calculated
    assert r["errors"][0]["row"] == 7
    r = run(xlsx([["Date", "Plate", "Odometer"], [46357 - 1462, "AB-1234", 5]], book='<workbookPr date1904="1"/>'),
            "mileage", "f.xlsx")
    assert r["rows"][0]["date"] == "2026-12-01"


def test_same_transaction_from_excel_and_csv_has_the_same_key():
    a = run(xlsx([["Date", "Plate", "Litres", "Amount", "Currency"], [46357.34375, "ab1234", 45.5, 72.8, "EUR"]]), name="f.xlsx")
    b = run("Datums;Valsts numurs;Litri;Summa;Valūta\n01.12.2026 8:15;AB-1234;45,50;72,80;EUR\n")
    assert a["rows"][0]["key"] == b["rows"][0]["key"]


# ---------------- dates and numbers ----------------
def test_ambiguous_dates_are_an_error_until_the_user_chooses():
    line = "03/04/2026;AB-1234;50;80;EUR"
    r = fuel(line)
    one_error(r, "date", "3.4. or 4.3.")
    assert r["needs"] == {"date_order": True, "decimal": False} and not r["rows"]
    assert fuel(line, date_order="dmy")["rows"][0]["date"] == "2026-04-03"
    assert fuel(line, date_order="mdy")["rows"][0]["date"] == "2026-03-04"
    r = fuel("25/04/2026;AB-1234;50;80;EUR", "04/26/2026;AB-1234;50;80;EUR", "05/05/2026;AB-1234;50;80;EUR")
    assert [x["date"] for x in r["rows"]] == ["2026-04-25", "2026-04-26", "2026-05-05"]     # only one way to read them
    one_error(fuel("25/04/2026;AB-1234;50;80;EUR", date_order="mdy"), "date", "isn't a date")


@pytest.mark.parametrize("text,expected", [
    ("03.04.2026", "2026-04-03T00:00:00"), ("3.4.2026. 7:05", "2026-04-03T07:05:00"),
    ("2026-04-03 07:05:09", "2026-04-03T07:05:09"), ("20260403", "2026-04-03T00:00:00"),
    ("2026-07-03T10:00:00Z", "2026-07-03T13:00:00"), ("25/12/2025 2:30 PM", "2025-12-25T14:30:00")])
def test_dates(text, expected):
    assert fi.when(text).isoformat() == expected


@pytest.mark.parametrize("text", ["03.04.26", "31.02.2026", "2026-13-01", "soon", "1.1.2026 25:00", "٠٣.٠٤.٢٠٢٦"])
def test_bad_dates(text):
    with pytest.raises(ValueError):
        fi.when(text)


@pytest.mark.parametrize("text,expected", [
    ("45,5", 45.5), ("45.50", 45.5), ("1 234,56", 1234.56), ("1\u00a0234,56", 1234.56), ("1.234,56", 1234.56),
    ("1,234.56", 1234.56), ("1'234.50", 1234.5), ("1.234.567", 1234567), ("0,500", 0.5), ("-12,50 EUR", -12.5),
    ("€ 12.50", 12.5), ("12,5-", -12.5), ("(12.50)", -12.5), ("45,5 L", 45.5), ("\u221212", -12)])
def test_numbers(text, expected):
    assert fi.number(text) == expected


@pytest.mark.parametrize("text", ["", "abc", "1,23,4", "12 34", "1e5", "nan", "inf", "=1+1", "1.2.3", "--5", "١٢"])
def test_bad_numbers(text):
    with pytest.raises(ValueError):
        fi.number(text)


def test_a_number_with_two_meanings():
    line = "01.12.2026;AB-1234;45,678;75;EUR;184.230"
    r = fuel(line)
    one_error(r, "litres", "45678 or as 45.678")
    assert r["needs"]["decimal"]
    assert fuel(line, decimal=",")["rows"][0]["quantity"] == 45.678
    r = fuel("01.12.2026;AB-1234;45,678;75,10;EUR;184.230")               # the amount proves the decimal comma
    assert r["rows"][0]["quantity"] == 45.678 and r["rows"][0]["odometer_km"] == 184230


# ---------------- vehicles ----------------
def test_plates_match_loosely_but_never_two_vehicles():
    for plate in ("ab1234", " AB 1234 ", "AB–1234", "АВ1234"):              # the last one is typed in Cyrillic
        assert fuel(f"01.12.2026;{plate};50;80;EUR")["rows"][0]["vehicle_id"] == "AB-1234"
    twins = [{"id": "AB-1234"}, {"id": "AB1-234"}]
    one_error(fuel("01.12.2026;AB1234;50;80;EUR", vehicles=twins), "plate", "more than one vehicle (AB-1234, AB1-234)")
    assert fuel("01.12.2026;AB1-234;50;80;EUR", vehicles=twins)["rows"][0]["vehicle_id"] == "AB1-234"
    one_error(fuel("01.12.2026;ZZ-1;50;80;EUR"), "plate", "unknown vehicle ZZ-1")
    one_error(fuel("01.12.2026;;50;80;EUR"), "plate", "number plate is empty")
    r = run("date;vehicle;plate;litres;amount;currency\n01.12.2026;T9;AB-1234;50;80;EUR\n"
            "01.12.2026;Volvo;AB-1234;50;80;EUR\n")
    one_error(r, "plate", "more than one vehicle")
    assert r["rows"][0]["vehicle_id"] == "AB-1234"
    assert fuel("01.12.2026;T9;50;80;EUR", vehicles={v["id"]: v for v in FLEET})["rows"]        # world.vehicles works


def test_a_plate_is_never_guessed():
    fleet = [{"id": "1234"}, {"id": "T9", "plate": "GH-9999"}]
    one_error(fuel("01.12.2026;Ж1234;50;80;EUR", vehicles=fleet), "plate", "unknown vehicle")       # a letter isn't dropped
    r = run("date;vehicle;plate;litres;amount;currency\n01.12.2026;T9;ZZ-1;50;80;EUR\n01.12.2026;T9;;50;80;EUR\n", vehicles=fleet)
    one_error(r, "plate", "unknown vehicle ZZ-1")
    assert [x["vehicle_id"] for x in r["rows"]] == ["T9"]


# ---------------- checks ----------------
@pytest.mark.parametrize("line,column,words", [
    ("21.12.2026;AB-1234;50;80;EUR", "date", "in the future"),
    ("20.12.2026 15:00;AB-1234;50;80;EUR", "date", "in the future"),
    ("01.12.1998;AB-1234;50;80;EUR", "date", "too long ago"),
    (";AB-1234;50;80;EUR", "date", "date is empty"),
    ("01.12.2026;AB-1234;-50;80;EUR", "litres", "both negative"),
    ("01.12.2026;AB-1234;50;-80;EUR", "amount", "both negative"),
    ("01.12.2026;AB-1234;0;80;EUR", "litres", "empty or 0"),
    ("01.12.2026;AB-1234;;80;EUR", "litres", "empty or 0"),
    ("01.12.2026;AB-1234;5000;8000;EUR", "litres", "can't be right"),
    ("01.12.2026;AB-1234;50;8000;EUR", "amount", "160.00 EUR per L"),
    ("01.12.2026;AB-1234;500;8;EUR", "amount", "0.02 EUR per L"),
    ("01.12.2026;AB-1234;50;;EUR", "amount", "amount is empty"),
    ("01.12.2026;AB-1234;fifty;80;EUR", "litres", "must be a number"),
    ("01.12.2026;AB-1234;50;80;XXX", "currency", "unknown currency"),
    ("01.12.2026;AB-1234;1;99999;EUR;;AdBlue", "amount", "for one purchase")])
def test_wrong_rows(line, column, words):
    r = fuel(line)
    one_error(r, column, words)
    assert r["errors"][0]["row"] == 2 and not r["rows"] and not r["other"]


def test_warnings_keep_the_row():
    r = fuel("01.12.2026;CD-5678;95;150;EUR", "02.12.2026;EV-0001;50;80;EUR", "03.12.2026;AB-1234;50;0;EUR",
             "04.12.2026;AB-1234;50;80;;0;;;7.00123E+17")
    assert len(r["rows"]) == 4 and not r["errors"]
    said = " | ".join(w["message"] for w in r["warnings"])
    for words in ("more than the tank of CD-5678 (80 L)", "EV-0001 doesn't use litres", "the amount is 0",
                  "no currency: EUR is used", "last 4 digits"):
        assert words in said, words
    assert r["rows"][3]["odometer_km"] is None and r["rows"][3]["card_last4"] is None      # 0 = nothing typed


@pytest.mark.parametrize("product,group", [
    ("Dīzeļdegviela", "fuel"), ("Diesel B7", "fuel"), ("ДТ", "fuel"), ("АИ-95", "fuel"), ("Benzīns 95", "fuel"),
    ("Diesel exhaust fluid", "adblue"), ("AD BLUE bulk", "adblue"), ("Мойка", "wash"), ("Truck wash", "wash"),
    ("Autoceļu nodeva", "toll"), ("Vinjete", "toll"), ("Parking", "other"), ("Kafija", None), ("Uzlāde DC", "fuel")])
def test_products(product, group):
    assert fi.product_group(product) == group


def test_unknown_products_and_refunds_are_kept_apart_and_told():
    r = fuel("01.12.2026;AB-1234;1;2,50;EUR;;Kafija", "02.12.2026;AB-1234;-50;-80;EUR;;Diesel")
    assert r["other"][0]["category"] == "other" and r["rows"][0]["refund"] and r["rows"][0]["amount"] == -80
    r = run("date;plate;litres;amount;currency;transaction type\n01.12.2026;AB-1234;50;80;EUR;Refund\n"
            "01.12.2026;AB-1234;50;80;EUR;Credit card sale\n")
    assert [(x["quantity"], x["amount"], x["refund"]) for x in r["rows"]] == [(-50, -80, True), (50, 80, False)]


def test_vat():
    head = "date;plate;litres;{};currency\n"
    r = run(head.format("summa bez pvn;pvn") + "01.12.2026;AB-1234;50;100;21,00;EUR\n")
    assert (r["rows"][0]["amount"], r["rows"][0]["vat"]) == (121, 21)
    r = run(head.format("net;vat %") + "01.12.2026;AB-1234;50;100;21%;EUR\n")
    assert r["rows"][0]["amount"] == 121 and r["rows"][0]["vat_rate"] == 21
    r = run(head.format("amount;vat") + "01.12.2026;AB-1234;50;90;21;EUR\n02.12.2026;AB-1234;50;80;21;EUR\n")
    assert [(x["vat"], x["vat_rate"]) for x in r["rows"]] == [(None, 21), (None, 21)]        # always 21: it is a rate
    r = run(head.format("amount;vat") + "01.12.2026;AB-1234;50;80;60;EUR\n")
    assert r["rows"][0]["vat"] is None and "VAT doesn't fit" in r["warnings"][0]["message"]
    r = run("date;plate;litres;net;currency\n01.12.2026;AB-1234;50;80;EUR\n")
    assert "without VAT" in r["warnings"][0]["message"]
    r = run(head.format("net;vat") + "01.12.2026;AB-1234;50;80;500;EUR\n02.12.2026;AB-1234;50;80;;EUR\n03.12.2026;AB-1234;-50;-100;21;EUR\n")
    assert [(x["amount"], x["vat"]) for x in r["rows"]] == [(80, None), (80, None), (-121, -21)]
    assert sum("is without VAT" in w["message"] for w in r["warnings"]) == 2


def test_money_can_be_hidden():
    r = fuel("01.12.2026;AB-1234;50;81,37;EUR;1000", "02.12.2026;AB-1234;50;7777;EUR", "03.12.2026;AB-1234;50;83,19;EUR;1200")
    s = fi.summary(r["rows"], "2026-12-01", "2026-12-31")
    text = json.dumps([fi.hide_money(r), fi.hide_money(s)])
    for money in ("81.37", "83.19", "7777", "155.54", "164.56", "EUR", "cost"):
        assert money not in text.replace('"cost" ', ""), money
    assert fi.hide_money(r)["rows"][0]["quantity"] == 50 and fi.hide_money(s)[0]["l_per_100km"] == 25
    assert fi.hide_money(r)["errors"][0]["row"] == 3 and r["rows"][0]["amount"] == 81.37           # the original stays


def test_the_currency_in_a_russian_header():
    r = run("Дата;Госномер;Литры;Сумма, руб\n01.12.2026;AB-1234;50;4000\n")
    assert r["rows"][0]["currency"] == "RUB" and not r["warnings"]


# ---------------- odometer ----------------
def km(*lines, **kw):
    return run("date;vehicle;odometer\n" + "\n".join(lines), "mileage", **kw)


def test_odometer_against_saved_readings():
    saved = {"AB-1234": [("2026-12-10", 100_000), (date(2026, 12, 1), 95_000)]}
    r = km("11.12.2026;AB-1234;99000", "12.12.2026;AB-1234;100900", "13.12.2026;AB-1234;190000", "14.12.2026;AB-1234;101500",
           "05.12.2026;AB-1234;100500", "06.12.2026;AB-1234;97000", readings=saved)
    said = {e["row"]: e["message"] for e in r["errors"]}
    assert set(said) == {2, 4, 6}
    assert "goes backwards" in said[2] and "100000 km on 10.12.2026 (saved reading)" in said[2]
    assert "jumps too far" in said[4] and "(row 3)" in said[4]
    assert "higher than a later reading" in said[6]
    assert [x["_row"] for x in r["rows"]] == [3, 5, 7]
    assert km("11.12.2026;AB-1234;100", readings={"CD-5678": [("2026-12-10", 100_000)]})["rows"]      # another vehicle


def test_two_readings_on_one_day():
    assert not km("11.12.2026;AB-1234;1300", "11.12.2026;AB-1234;1000")["errors"]           # no time: order unknown
    r = km("11.12.2026 08:00;AB-1234;1300", "11.12.2026 18:00;AB-1234;1000")
    assert "goes backwards" in r["errors"][0]["message"] and r["errors"][0]["row"] == 3


@pytest.mark.parametrize("typed,words", [("500", "goes backwards"), ("-5", "between 0"), ("9000000", "between 0"),
                                         ("abc", "must be a number"), ("190000", "jumps too far")])
def test_a_purchase_with_a_wrong_odometer_is_kept_without_it(typed, words):
    r = fuel(f"11.12.2026;AB-1234;50;80;EUR;{typed}", readings={"AB-1234": [("2026-12-10T08:00", 100_000), ("2026-12-09", None)]})
    assert not r["errors"] and [(x["quantity"], x["odometer_km"]) for x in r["rows"]] == [(50, None)]
    w, = r["warnings"]
    assert w["column"] == "odometer" and words in w["message"] and "left empty" in w["message"]
    one_error(km(f"11.12.2026;AB-1234;{typed}", readings={"AB-1234": [("2026-12-10", 100_000)]}), "odometer", words)


def test_absurd_consumption_is_flagged():
    def said(*lines):
        r = fuel(*lines)
        assert len(r["rows"]) == len(lines) and not r["errors"]
        return [w for w in r["warnings"] if "per 100 km" in w["message"]]
    w, = said("01.12.2026;CD-5678;70;110;EUR;1000", "02.12.2026;CD-5678;70;110;EUR;1040", "03.12.2026;CD-5678;75;115;EUR;1080",
              "04.12.2026;CD-5678;75;115;EUR;1120")                                  # 220 L in 120 km
    assert w["row"] == 5 and "183.3 L per 100 km over 120 km" in w["message"]
    assert said("01.12.2026;CD-5678;70;110;EUR;1000", "05.12.2026;CD-5678;50;80;EUR;8000")       # 50 L in 7000 km
    assert not said("01.12.2026;CD-5678;10;16;EUR;1000", "02.12.2026;CD-5678;80;128;EUR;1100")   # a full tank after a small fill
    assert not said("01.12.2026;AB-1234;400;640;EUR;1000", "04.12.2026;AB-1234;500;800;EUR;2700")
    s, = fi.summary([buy("2026-12-01", 50, 80, 1000), buy("2026-12-02", 500, 800, 1200)], "2026-12-01", "2026-12-31")
    assert s["l_per_100km"] == 250 and "isn't plausible" in s["warning"]


# ---------------- importing twice ----------------
def test_the_same_or_an_overlapping_file_adds_nothing():
    a, b, c = ("01.12.2026 08:00;AB-1234;50;80;EUR;1000", "02.12.2026;AB-1234;60;96;EUR;1500", "03.12.2026;AB-1234;70;112;EUR;1900")
    first = fuel(a, b)
    keys = {x["key"] for x in first["rows"]}
    assert len(keys) == 2 and all(len(k) == 32 for k in keys)
    saved = {"AB-1234": [(f"{x['date']}T{x['time'] or '00:00'}", x["odometer_km"]) for x in first["rows"]]}
    again = fuel(b, a, existing_keys=keys, readings=saved)
    assert not again["rows"] and not again["errors"] and len(again["duplicates"]) == 2
    more = fuel(b, c, existing_keys=keys, readings=saved)
    assert [x["quantity"] for x in more["rows"]] == [70] and more["duplicates"][0]["row"] == 2
    m = km("01.12.2026;AB-1234;1000")
    assert not km("2026-12-01;ab1234;1 000", existing_keys=[m["rows"][0]["key"]])["rows"]


def test_the_same_line_twice_in_one_file():
    line = "01.12.2026;AB-1234;50;80;EUR;;;;;{}"
    r = fuel(line.format(""), line.format(""))
    assert len(r["rows"]) == 1 and "the same as row 2" in r["duplicates"][0]["message"]
    assert len(fuel(line.format("R1"), line.format("R2"))["rows"]) == 2


# ---------------- layout of the file ----------------
def test_columns_titles_and_repeated_headers():
    r = run("Report\n\nDate;Plate;Litres;Amount;Currency;Driver's mood\n01.12.2026;AB-1234;50;80;EUR;ok\n"
            "Date;Plate;Litres;Amount;Currency;Driver's mood\n02.12.2026;AB-1234;50;80;EUR;ok\n")
    assert [x["_row"] for x in r["rows"]] == [4, 6] and r["ignored"] == ["Driver's mood"] and not r["errors"]
    r = run("date;city\n01.12.2026;X\n")
    assert "missing columns: number plate or vehicle, litres or kWh or quantity, amount or amount without VAT" \
        in r["errors"][0]["message"]
    assert run("sep=,\ndate,plate,litres,amount,currency\n01.12.2026,AB-1234,\"50,5\",80,EUR\n")["rows"][0]["quantity"] == 50.5
    assert run("\n\n")["errors"][0]["message"] == "the file has no rows"
    assert run('date;plate;litres;amount;currency\n01.12.2026;="AB-1234";50;80;EUR\n')["rows"]


# ---------------- hostile files ----------------
@pytest.mark.parametrize("name,data,words", [
    ("f.csv", b"", "empty"), ("f.csv", b"a" * (fi.MAX_BYTES + 1), "too big"), ("f.xls", b"abc", "save the file as .xlsx"),
    ("f.csv", b"\xd0\xcf\x11\xe0abc", "save the file as .xlsx"), ("f.csv", b"\x89PNG\0\0", "doesn't look like a CSV"),
    ("f.xlsx", b"PK not a zip", "Excel .xlsx"), ("f.csv", b'date;plate\n"never closed;1\n2;3\n', "check the quotes"),
    ("f.csv", b"date;plate\n" + b"x" * 200_000, "can't be read after row 1")])
def test_unreadable_files(name, data, words):
    with pytest.raises(ValueError, match=words):
        run(data, name=name)


def test_zip_bombs_stop_early():
    bomb = f"<worksheet {NS}><sheetData>" + " " * 200_000_000 + "</sheetData></worksheet>"
    data = xlsx(sheet=bomb)
    del bomb
    assert len(data) < fi.MAX_BYTES
    began = time.perf_counter()
    with pytest.raises(ValueError, match="unpacks to far too much"):
        run(data, name="f.xlsx")
    assert time.perf_counter() - began < 5
    strings = f"<sst {NS}><si><t>" + "a" * 20_000_000 + "</t></si></sst>"
    with pytest.raises(ValueError, match="unpacks to far too much"):
        run(xlsx([["date"]], extra={"xl/sharedStrings.xml": strings}), name="f.xlsx")


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16"])
def test_xml_entities_are_refused(encoding):
    head = f'<?xml version="1.0" encoding="{encoding}"?>'
    for doctype in ('<!DOCTYPE x [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]>',
                    '<!DOCTYPE x [<!ENTITY b SYSTEM "file:///C:/Windows/win.ini">]>', '<!DOCTYPE x SYSTEM "http://127.0.0.1/x">'):
        sheet = f'{head}{doctype}<worksheet {NS}><sheetData><row r="1"><c t="str"><v>&b;</v></c></row></sheetData></worksheet>'
        with pytest.raises(ValueError, match="DOCTYPE"):
            run(xlsx(sheet=sheet.encode(encoding)), name="f.xlsx")


def test_strange_excel_files():
    cell = '<c r="ZZZZZZZZZZ1"><v>1</v></c><c r="A1" t="s"><v>99999</v></c><c r="B1" t="s"><v>-1</v></c>'
    r = run(xlsx(sheet=f'<worksheet {NS}><sheetData><row r="1">{cell}</row></sheetData></worksheet>'), name="f.xlsx")
    assert r["errors"][0]["message"] == "the file has no rows"
    for rel in ('Target="http://127.0.0.1/evil.xml" TargetMode="External"', 'Target="../../../evil.xml"'):
        r = run(xlsx([["Date", "Vehicle", "Km"], [46357, "T9", 5]], rel=rel), "mileage", "f.xlsx")
        assert len(r["rows"]) == 1                                         # only the file's own first sheet is read
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_BZIP2) as z:
        z.writestr("xl/worksheets/sheet1.xml", "<a/>")
    with pytest.raises(ValueError, match="Excel .xlsx"):
        run(buf.getvalue(), name="f.xlsx")


def test_too_many_rows_and_many_errors():
    began = time.perf_counter()
    r = km(*["01.12.2026;NO;5"] * (fi.MAX_ROWS + 300))
    assert r["counts"]["errors"] == fi.MAX_ROWS + 1 and len(r["errors"]) == fi.MAX_MESSAGES
    r = km(*[f"01.12.2026;T9;{i}" for i in range(fi.MAX_ROWS + 1)])
    assert r["errors"][0]["message"] == f"at most {fi.MAX_ROWS} rows per file" and len(r["rows"]) <= fi.MAX_ROWS
    assert time.perf_counter() - began < 15


def test_text_is_harmless_when_exported_again():
    r = fuel('01.12.2026;AB-1234;50;80;EUR;;Diesel;"=HYPERLINK(""http://x"")";;@SUM(1)', "02.12.2026;AB-1234;50;80;EUR;;Diesel;+1;;-2",
             "=cmd|'/c calc'!A1;=1+1;=2;=3;=4;=5;=6;=7;=8;=9")
    x, y = r["rows"]
    assert x["station"] == "'=HYPERLINK(\"http://x\")" and x["receipt"] == "'@SUM(1)" and y["station"] == "'+1" and y["receipt"] == "'-2"
    for text in ("=1", "\t=1", "\r\n+1", "\u200b=1", "＝1", " @x"):
        assert fi.safe_text(text)[0] == "'"
    assert fi.safe_text("Circle K\x00 - Rīga") == "Circle K - Rīga"
    assert not any(m in e["message"] for e in r["errors"] for m in ('"=', " ="))


def test_card_numbers_never_leave_in_full():
    card = "7002 1111 2222 3456"
    r = fuel(f"01.12.2026;{card};{card};{card};{card};{card};{card};{card};{card};{card}",
             f"02.12.2026;AB-1234;50;80;EUR;;Diesel {card};Station {card.replace(' ', '')};{card};{card}")
    text = json.dumps(r)
    assert "1111" not in text and "2222" not in text and r["rows"][0]["card_last4"] == "3456"
    assert fi.card_last4("****1234") == "1234" and fi.card_last4("1234********") is None
    assert fi.card_last4(fi.Num("7002111122223456")) is None                      # Excel rounds after 15 digits


@pytest.mark.parametrize("card", ["7002\u00a01111\u00a02222\u00a03456", "7002.1111.2222.3456", "7002  1111  2222  3456",
                                  "7002\u20131111\u20132222\u20133456", "7002/1111/2222/3456", "7002\u200b1111\u200b2222\u200b3456"])
def test_card_numbers_with_other_separators_are_masked(card):
    assert fi.safe_text(f"Card {card} used") == "Card *3456 used"


def test_damaged_excel_files_give_a_clear_error():
    good, rnd = xlsx([["Date", "Vehicle", "Km"], [46357, "T9", 5]]), random.Random(1)
    for _ in range(1500):
        data = bytearray(good)
        for _ in range(rnd.randint(1, 6)):
            data[rnd.randrange(len(data))] = rnd.randrange(256)
        try:
            run(bytes(data[:rnd.randrange(4, len(data))] if rnd.random() < 0.2 else data), "mileage", "f.xlsx")
        except ValueError as e:                                       # never another exception
            assert "Excel" in str(e), e


def test_a_time_with_a_zone_as_now():
    now = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
    data = b"date;vehicle;km\n20.12.2026 13:30;T9;5\n"                       # 14:00 in Riga
    assert fi.preview("mileage", "f.csv", data, FLEET, now)["rows"]


def test_wrong_options():
    for kw in ({"date_order": "ymd"}, {"decimal": ";"}, {"currency": "???"}, {"kind": "orders"}):
        with pytest.raises(ValueError):
            run("a", **kw)


# ---------------- summary ----------------
def buy(day, litres, amount, km=None, **kw):
    return {"vehicle_id": "AB-1234", "date": day, "time": None, "category": "fuel", "quantity": litres, "unit": "L",
            "amount": amount, "currency": "EUR", "odometer_km": km} | kw


def test_summary_counts_fuel_between_the_first_and_last_reading():
    rows = [buy("2026-12-01", 500, 800, 100_000), buy("2026-12-05", 300, 480, 101_000), buy("2026-12-09", 340, 540, 102_000),
            buy("2026-12-09", 20, 18, category="adblue"), buy("2026-11-30", 999, 999, 99_000)]
    s, = fi.summary(rows, date(2026, 12, 1), "2026-12-31")
    assert (s["litres"], s["cost"], s["currency"], s["km"], s["fills"]) == (1140, 1820, "EUR", 2000, 3)
    assert (s["l_per_100km"], s["cost_per_km"]) == (32.0, 0.51)                # 640 L and 1020 EUR, not the first fill
    assert s["other_costs"] == {"EUR": 18} and set(s["reasons"]) == {"kwh", "kwh_per_100km"}
    same = {"AB-1234": [("2026-12-01", 100_000), ("2026-12-09T00:00:00", 102_000)]}
    assert fi.summary(rows, "2026-12-01", "2026-12-31", same) == [s]           # the same readings again change nothing


def test_summary_says_why_not():
    def s(rows, readings=None):
        return fi.summary(rows, "2026-12-01", "2026-12-31", readings, ["AB-1234"])[0]
    empty = s([])
    assert empty["litres"] is None and "no fuel bought" in empty["reasons"]["cost"] and "at least two" in empty["reasons"]["km"]
    x = s([buy("2026-12-01", 50, 80, 1000)])
    assert x["litres"] == 50 and x["km"] is None and x["l_per_100km"] is None and "at least two" in x["reasons"]["l_per_100km"]
    x = s([buy("2026-12-01", 50, 80, 1000), buy("2026-12-02", 50, 80, 1040)])
    assert x["km"] == 40 and "only 40 km" in x["reasons"]["cost_per_km"]
    x = s([buy("2026-12-01", 50, 80, 1000), buy("2026-12-02", 50, 80, 900)])
    assert x["km"] is None and "backwards" in x["reasons"]["km"]
    x = s([buy("2026-12-01", 50, 80, 1000), buy("2026-12-02", 50, 300, 1500, currency="PLN"), buy("2026-12-03", 50, 80, 1900)])
    assert x["cost"] is None and x["costs"] == {"EUR": 160, "PLN": 300} and x["cost_per_km"] is None and x["l_per_100km"] == 11.1
    x = s([], {"AB-1234": [("2026-12-01", 1000), ("2026-12-20", 3000)]})
    assert x["km"] == 2000 and "between the first and the last" in x["reasons"]["l_per_100km"]
    with pytest.raises(ValueError):
        fi.summary([], "2026-12-02", "2026-12-01")


def test_summary_of_an_electric_vehicle_and_a_refund():
    rows = [buy("2026-12-01", 60, 24, 1000, unit="kWh"), buy("2026-12-03", 60, 24, 1200, unit="kWh"),
            buy("2026-12-03", -10, -4, unit="kWh")]
    s, = fi.summary(rows, "2026-12-01", "2026-12-31")
    assert (s["kwh"], s["cost"], s["kwh_per_100km"], s["cost_per_km"], s["litres"]) == (110, 44, 25.0, 0.1, None)


def test_summary_of_an_imported_file():
    r = run((DATA / "fuel_lv.csv").read_bytes())
    s = fi.summary(r["rows"] + r["other"], "2026-12-01", "2026-12-31")
    assert [x["vehicle_id"] for x in s] == ["AB-1234", "CD-5678"] and s[0]["km"] == 3100 and s[0]["l_per_100km"] == 33.9
