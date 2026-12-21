"""Builds a quote calculation spreadsheet (Excel, with formulas) from the takeoff result.
The spreadsheet itself is in Turkish (TRY, KDV = Turkish VAT).

    python teklif_tablosu.py --metraj met/metraj.json --cikti quote.xlsx \
        --musteri "Sample Construction" --proje "Sample Housing Project" \
        --kar 0.25 --fire 0.10 --kdv 0.20 [--fiyat prices.json] [--ek extras.json] [--ekparca 0.30] [--firma "..."]

Options: musteri = customer, proje = project, firma = your company, kar = profit margin,
fire = waste allowance, kdv = VAT, ekparca = fittings as a ratio of pipe cost.

Rules:
- Purchase price is the supplier price INCLUDING VAT. Profit is added on top of it.
- Waste is added to pipe quantities only, not to fixture counts.
- Yellow cells are inputs. All other cells are formulas.

fiyat.json (prices; key = "SYSTEM|DIAMETER" or "ITEM|PROPERTY"):
  {"TS-SOGUK|Ø20": {"kalem": "PPRC boru Ø20 PN20", "fiyat": 38.5},
   "Panel radyatör|PKKP 600/1000": {"kalem": "Panel radyatör PKKP 600x1000", "fiyat": 2450}}
ek_kalemler.json (extra items: fittings, valves, equipment, labor):
  [{"grup": "İşçilik", "kalem": "Daire başı tesisat işçiliği", "birim": "daire", "miktar": 12, "fiyat": 9000,
    "kar_uygula": false}]
"""
from __future__ import annotations

import argparse
import json

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

SISTEM_AD = {
    "TS-SOGUK": "Temiz su (soğuk)", "TS-SICAK": "Temiz su (sıcak)", "TS-SIRK": "Sıcak su sirkülasyon",
    "PS-ATIK": "Pis su", "PS-HAVA": "Pis su havalık", "YS": "Yağmur suyu", "IS-GIDIS": "Isıtma gidiş",
    "IS-DONUS": "Isıtma dönüş", "IS": "Isıtma", "YI": "Yerden ısıtma", "DG": "Doğalgaz", "YG": "Yangın",
    "HV": "Havalandırma", "KL-SOGUK": "Klima / soğutma",
}
NAVY, TURUNCU, SARI, GRI = "14324F", "F2A33A", "FFF2CC", "F2F2F2"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--metraj", required=True)
    ap.add_argument("--cikti", default="teklif_hesap.xlsx")
    ap.add_argument("--musteri", default="")
    ap.add_argument("--proje", default="")
    ap.add_argument("--firma", default="", help="Name of the quoting company (optional)")
    ap.add_argument("--kar", type=float, default=0.25)
    ap.add_argument("--fire", type=float, default=0.10)
    ap.add_argument("--kdv", type=float, default=0.20)
    ap.add_argument("--ekparca", type=float, default=None, help="Fittings cost = pipe cost x ratio")
    ap.add_argument("--fiyat")
    ap.add_argument("--ek")
    a = ap.parse_args(argv)

    M = json.load(open(a.metraj, encoding="utf-8"))
    F = json.load(open(a.fiyat, encoding="utf-8")) if a.fiyat else {}
    E = json.load(open(a.ek, encoding="utf-8")) if a.ek else []

    wb = Workbook()
    ws = wb.active
    ws.title = "Teklif Hesabı"
    ince = Side(style="thin", color="BFBFBF")
    kenar = Border(left=ince, right=ince, top=ince, bottom=ince)
    b = Font(bold=True)

    ws["A1"] = (a.firma + " — " if a.firma else "") + "TEKLİF HESAP TABLOSU"
    ws["A1"].font = Font(bold=True, size=14, color=NAVY)
    bilgi = [("Müşteri", a.musteri), ("Proje", a.proje), ("Kâr oranı", a.kar), ("Boru fire oranı", a.fire),
             ("KDV oranı", a.kdv)]
    if a.ekparca is not None:
        bilgi.append(("Ek parça oranı (boru alışına)", a.ekparca))
    for i, (k, v) in enumerate(bilgi, start=2):
        ws.cell(row=i, column=1, value=k).font = b
        c = ws.cell(row=i, column=3, value=v)
        if isinstance(v, float):
            c.number_format = "0%"
            c.fill = PatternFill("solid", fgColor=SARI)
    KAR, FIRE, KDV = "$C$4", "$C$5", "$C$6"

    bas = ["No", "Grup", "Kalem", "Çap / Özellik", "Birim", "Proje miktarı", "Fire %", "Teklif miktarı",
           "Alış (KDV dahil)", "Kâr %", "Birim satış", "Tutar"]
    R0 = 8
    for j, h in enumerate(bas, start=1):
        c = ws.cell(row=R0, column=j, value=h)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor=NAVY)
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = kenar

    satirlar = []
    for r in M.get("boru", []):
        anahtar = f'{r["sistem"]}|{r["cap"]}'
        f = F.get(anahtar, {})
        satirlar.append({"grup": SISTEM_AD.get(r["sistem"], r["sistem"]), "kalem": f.get("kalem", "Boru"),
                         "oz": r["cap"], "birim": "m", "miktar": r["toplam_m"], "fire": True,
                         "fiyat": f.get("fiyat"), "boru": True, "kar_uygula": True,
                         "not": "ÇAP YOK — kontrol et" if r["cap"] == "ÇAP YOK" else ""})
    for r in M.get("armatur", []):
        anahtar = f'{r["kalem"]}|{r["ozellik"]}' if r["ozellik"] else r["kalem"]
        f = F.get(anahtar, F.get(r["kalem"], {}))
        satirlar.append({"grup": "Armatür / cihaz", "kalem": f.get("kalem", r["kalem"]), "oz": r["ozellik"],
                         "birim": "adet", "miktar": r["adet"], "fire": False, "fiyat": f.get("fiyat"),
                         "boru": False, "kar_uygula": True, "not": ""})
    for e in E:
        satirlar.append({"grup": e.get("grup", "Diğer"), "kalem": e["kalem"], "oz": e.get("ozellik", ""),
                         "birim": e.get("birim", "adet"), "miktar": e.get("miktar", 0), "fire": False,
                         "fiyat": e.get("fiyat"), "boru": False, "kar_uygula": e.get("kar_uygula", True),
                         "not": e.get("not", "")})

    r = R0 + 1
    boru_satir = []
    for n, s in enumerate(satirlar, start=1):
        ws.cell(row=r, column=1, value=n)
        ws.cell(row=r, column=2, value=s["grup"])
        ws.cell(row=r, column=3, value=s["kalem"])
        ws.cell(row=r, column=4, value=s["oz"])
        ws.cell(row=r, column=5, value=s["birim"])
        ws.cell(row=r, column=6, value=s["miktar"])
        ws.cell(row=r, column=7, value=f"={FIRE}" if s["fire"] else 0)
        ws.cell(row=r, column=8, value=f"=ROUNDUP(F{r}*(1+G{r}),0)" if s["fire"] else f"=F{r}")
        fc = ws.cell(row=r, column=9, value=s["fiyat"])
        fc.fill = PatternFill("solid", fgColor=SARI)
        ws.cell(row=r, column=10, value=f"={KAR}" if s["kar_uygula"] else 0)
        ws.cell(row=r, column=11, value=f"=I{r}*(1+J{r})")
        ws.cell(row=r, column=12, value=f"=H{r}*K{r}")
        if s["not"]:
            ws.cell(row=r, column=13, value=s["not"]).font = Font(color="C00000", bold=True)
        if s["boru"]:
            boru_satir.append(r)
        r += 1
    if a.ekparca is not None and boru_satir:
        ws.cell(row=r, column=1, value=len(satirlar) + 1)
        ws.cell(row=r, column=2, value="Ek parça")
        ws.cell(row=r, column=3, value="Fitting / ek parça (boru alış bedeli oranı)")
        ws.cell(row=r, column=5, value="götürü")
        ws.cell(row=r, column=6, value=1)
        ws.cell(row=r, column=7, value=0)
        ws.cell(row=r, column=8, value=f"=F{r}")
        ws.cell(row=r, column=9, value="=(" + "+".join(f"H{x}*I{x}" for x in boru_satir) + ")*$C$7")
        ws.cell(row=r, column=10, value=f"={KAR}")
        ws.cell(row=r, column=11, value=f"=I{r}*(1+J{r})")
        ws.cell(row=r, column=12, value=f"=H{r}*K{r}")
        r += 1
    son = r - 1
    for rr in range(R0 + 1, r):
        for j in range(1, 13):
            c = ws.cell(row=rr, column=j)
            c.border = kenar
            if j in (7, 10):
                c.number_format = "0%"
            elif j in (9, 11, 12):
                c.number_format = '#,##0.00 "₺"'
            elif j in (6, 8):
                c.number_format = "#,##0.##"
        if (rr - R0) % 2 == 0:
            for j in (1, 2, 3, 4, 5, 6, 7, 8, 10, 11, 12):
                ws.cell(row=rr, column=j).fill = PatternFill("solid", fgColor=GRI)

    r += 1
    toplamlar = [("Ara toplam (KDV hariç)", f"=SUM(L{R0 + 1}:L{son})"),
                 ("KDV", f"=L{r}*{KDV}"),
                 ("Genel toplam (KDV dahil)", f"=L{r}+L{r + 1}")]
    for i, (k, v) in enumerate(toplamlar):
        ws.cell(row=r + i, column=11, value=k).font = b
        c = ws.cell(row=r + i, column=12, value=v)
        c.font = Font(bold=True, color="FFFFFF" if i == 2 else NAVY)
        c.number_format = '#,##0.00 "₺"'
        if i == 2:
            c.fill = PatternFill("solid", fgColor=NAVY)
    ws.cell(row=r + 4, column=1, value="Not: Alış fiyatı tedarikçinin KDV dahil fiyatıdır. Kâr bu fiyat üzerinden "
            "hesaplanır. Sarı hücreler girilecek değerlerdir.").font = Font(italic=True, color="7F7F7F")
    eksik = sum(1 for s in satirlar if s["fiyat"] in (None, ""))
    if eksik:
        ws.cell(row=r + 5, column=1, value=f"DİKKAT: {eksik} kalemin alış fiyatı boş.").font = Font(bold=True,
                                                                                                   color="C00000")

    for col, w in zip("ABCDEFGHIJKLM", (5, 20, 34, 16, 8, 13, 8, 13, 15, 8, 15, 17, 24)):
        ws.column_dimensions[col].width = w
    ws.row_dimensions[R0].height = 32
    ws.freeze_panes = ws.cell(row=R0 + 1, column=1)
    wb.save(a.cikti)
    print(json.dumps({"cikti": a.cikti, "satir": len(satirlar), "fiyati_bos": eksik}, ensure_ascii=False))


if __name__ == "__main__":
    main()
