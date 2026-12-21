# dxf-mep-takeoff

Quantity takeoff and quote preparation from mechanical (MEP) installation drawings in AutoCAD DXF format. No AutoCAD needed.

Tuned for Turkish drawings: Turkish layer and block names, TRY prices and KDV (VAT). Commands and JSON keys use Turkish terms; see the glossary in `SKILL.md`.

## What it does

- Measures domestic water, drainage, heating, underfloor heating, natural gas and fire pipes by system and diameter.
- Counts radiator, sanitary fixture and valve blocks.
- Finds the diameter from the layer name, a diameter text (Ø20, DN25, 3/4") or a connected pipe.
- Makes a check image that shows by color where each pipe's diameter came from.
- Builds an Excel quote sheet with formulas from supplier prices, profit, waste and VAT.

## Install

```bash
pip install -r requirements.txt
```

## Usage

```bash
# 1. Inventory: layers, blocks, diameter texts
python scripts/proje_oku.py envanter project.dxf --cikti env/
python scripts/proje_oku.py gorsel project.dxf --cikti overview.png

# 2. Write harita.json (example: examples/map_example.json)

# 3. Takeoff
python scripts/proje_oku.py metraj project.dxf --harita harita.json --cikti met/ --kontrol-png

# 4. Quote sheet
python scripts/teklif_tablosu.py --metraj met/metraj.json --fiyat prices.json --ek extras.json \
  --musteri "..." --proje "..." --firma "..." --kar 0.25 --fire 0.10 --kdv 0.20 --cikti quote.xlsx
```

Convert DWG files to DXF first: `SAVEAS` in AutoCAD, or the free ODA File Converter.

Layer and block name hints: `references/map-guide.md`.

## Use as a Claude skill

This folder is a Claude Agent Skill. `SKILL.md` describes the workflow step by step.

## Limits

- The takeoff is only as accurate as the drawing. Pipe that is not drawn is not counted.
- No hydraulic calculation.
- Price and profit decisions belong to the user.

## License

MIT. See `LICENSE` and `NOTICE.md`.
