---
name: dxf-mep-takeoff
description: Reads a mechanical (MEP) installation drawing (AutoCAD DWG/DXF), produces a quantity takeoff and prepares a price quote. Measures pipe length by system and diameter for domestic water, drainage, heating, underfloor heating, natural gas and fire lines, and counts radiators, sanitary fixtures and valves by block. Builds a quote spreadsheet with formulas from supplier prices and a profit margin. Use when the user sends a DWG/DXF plumbing or heating drawing, or asks for a takeoff, bill of quantities, material list or a quote from a drawing. Tuned for Turkish drawings (Turkish layer names, TRY, KDV).
---

# Quantity Takeoff and Quote from an MEP Drawing

Goal: read the installation drawing that a customer (contractor) sends, produce a takeoff, and prepare a quote.
This skill does not draw. It does not need AutoCAD.

Talk to the user in their own language.

Install: `pip install ezdxf matplotlib openpyxl` (add `--break-system-packages` if needed).
Scripts: `scripts/proje_oku.py` (inventory, image, takeoff), `scripts/teklif_tablosu.py` (Excel quote calculation).

Glossary of Turkish terms used in commands and JSON keys:
envanter = inventory, gorsel = image, metraj = takeoff, harita = map, katman = layer, blok = block,
kalem = line item, cap = diameter, bolge = zone, carpan = multiplier, haric = excluded, kutu = box,
cikti = output, vurgula = highlight, fiyat = price, kar = profit, fire = waste, ek parça = fittings.

## 0. Get the file

1. If the file is not attached, ask the user for it. If device tools are available, take it from the user's computer.
2. If it is DXF, continue.
3. If it is DWG, it cannot be read here. Ask the user to run `SAVEAS` > "AutoCAD 2018 DXF" in AutoCAD. For many files, suggest the free ODA File Converter.
4. If it is PDF, the takeoff is not reliable. Ask for DWG/DXF. If only PDF exists, say so clearly and do not estimate.

## 1. Make an inventory

```bash
python scripts/proje_oku.py envanter project.dxf --cikti env/
python scripts/proje_oku.py gorsel project.dxf --cikti overview.png
```

1. Read `env/envanter.json`: unit, extents, layers (length, number of diameter texts), blocks (count, attribute sample), diameter texts.
2. Look at `overview.png`. Find the floor plans, riser diagram, details, legend and title blocks.
3. To identify layers, make a highlighted image:
   `python scripts/proje_oku.py gorsel project.dxf --cikti v.png --vurgula "SOGUK*,SICAK*" --kutu x1,y1,x2,y2`
4. If the unit is "BELİRSİZ" (unknown), check it with a wall or door dimension.
5. If the drawing has a material list or quantity table, note its texts. Compare your results with it.

Hints for layer and block names: `references/map-guide.md`.

## 2. Write the map (harita.json)

The map says which layer is which system and which block is which line item.

```json
{
  "katmanlar": {"SOGUK SU*": "TS-SOGUK", "SICAK SU*": "TS-SICAK", "PIS SU*": "PS-ATIK", "KALORIFER*": "IS"},
  "bloklar": {"RAD*": {"kalem": "Panel radyatör", "ozellik_attr": "TIP"}, "LAVABO*": "Lavabo bağlantısı"},
  "haric_bloklar": ["ANTET*"],
  "cap_varsayilan": {"PS-ATIK": "Ø100"},
  "bolgeler": [{"ad": "Typical floor (x5)", "kutu": [0, 0, 30000, 20000], "carpan": 5}],
  "haric_kutular": [[50000, 0, 80000, 20000]]
}
```

Rules:
1. System codes: TS-SOGUK (cold water), TS-SICAK (hot water), TS-SIRK (recirculation), PS-ATIK (drainage), PS-HAVA (vent), YS (rainwater), IS-GIDIS (heating supply), IS-DONUS (heating return), IS (heating), YI (underfloor heating), DG (natural gas), YG (fire), HV (ventilation duct), KL-SOGUK (chilled water).
2. Do not map architectural layers (walls, grids, furniture).
3. If a typical floor plan is drawn once and repeats on N floors, use `bolgeler` with `carpan`. Take the floor count from the drawing title or from the user.
4. Exclude legend, detail, section and title block areas with `haric_kutular`.
5. Count risers (vertical pipes) from the riser diagram. Do not count riser circles on the plan. If the diagram shows one riser type, set the multiplier to the riser count.
6. Lines inside a block mapped as a fixture are not counted as pipe. Lines inside unmapped blocks (e.g. a bathroom piping block) are counted as pipe by their layer.
7. Use `cap_varsayilan` only if the user approves. Quantities found with a default diameter are reported separately.

## 3. Run the takeoff

```bash
python scripts/proje_oku.py metraj project.dxf --harita harita.json --cikti met/ --kontrol-png
```

The diameter is found in this order: (1) diameter in the layer name, (2) the nearest parallel diameter text (Ø20, %%c20, DN25, 3/4"), (3) propagation from a connected pipe, (4) default. If none is found, it is "ÇAP YOK" (no diameter).

Look at `met/kontrol.png`. Green = from text, blue = propagated, orange = default, red = no diameter.

Checklist:
1. If the no-diameter length is not 0, inspect the red areas with `gorsel --kutu`. Fix the map or ask the user.
2. If propagated length is a large part of the total, check a few places visually.
3. If there are many "unattached diameter texts", increase `cap_metin_mesafe`.
4. No installation layer may remain in "unmapped layers".
5. No fixture, radiator, valve or equipment may remain in "unmapped blocks".
6. Calculate the quantity per apartment (total / number of apartments). If the value is not reasonable, check the multipliers.
7. If the drawing has a material list, the difference must not exceed 10%. If it does, find the reason.

Show the user a takeoff summary. Give a table by system and diameter. List uncertain items separately. Get approval before pricing.

## 4. Price it

1. Read the supplier price list (Excel, PDF, e-mail). Match each takeoff line to a product in the list.
2. Write `fiyat.json`. Key = "SYSTEM|DIAMETER" (pipe) or "ITEM|PROPERTY" (fixture). Price = the supplier's unit price INCLUDING VAT. If the list excludes VAT, add VAT and note it.
3. Write items that are not in the drawing to `ek_kalemler.json`: fittings, valves, manifolds, boiler, water heater, booster pump, expansion tank, labor. Equipment can come from a different supplier.
4. If the user will build differently from the drawing (e.g. larger diameter, different pipe material), add this as an extra line and state it in the quote.

```bash
python scripts/teklif_tablosu.py --metraj met/metraj.json --fiyat fiyat.json --ek ek_kalemler.json \
  --musteri "..." --proje "..." --firma "..." --kar 0.25 --fire 0.10 --kdv 0.20 --ekparca 0.30 --cikti quote.xlsx
```

1. Profit is added on top of the VAT-inclusive purchase price.
2. Waste is added to pipe only. The quoted quantity is rounded up.
3. If `--ekparca` is given, fittings cost = pipe purchase cost x ratio. Do not use it if fittings are counted one by one.
4. Ask the user for the profit, waste and fittings ratios. Do not choose defaults yourself.
5. Recalculate the formulas (e.g. with LibreOffice). There must be 0 errors. If there is an "empty price" warning, list those items to the user.

## 5. Quote document

1. Small job (one apartment, boiler/heating): a one-page price quote.
2. Contract quote to a contractor: a multi-page project quote. Scope, takeoff summary, prices, terms.
3. Ask the user for the quoting company's name and branding.
4. Use only approved figures in the document. The total in the spreadsheet and in the document must be the same.

## Limits

- The takeoff is only as accurate as the drawing. Pipe that is not drawn is not counted.
- No hydraulic calculation. Diameters come from the drawing.
- Price and profit decisions belong to the user. Do not invent prices. Leave unknown prices empty.
