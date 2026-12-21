# Layer and block name hints

Common names in Turkish MEP drawings. These are guesses. Check every mapping with an image.

## Layer → system

| Layer name contains | System |
|---|---|
| SOGUK, SOĞUK, TEMIZ SU, T.SU, SS (cold water), CW | TS-SOGUK |
| SICAK, KULLANMA, KS (domestic hot water), HW | TS-SICAK |
| SIRK, SİRKÜLASYON, DONUS KULLANIM | TS-SIRK |
| PIS, PİS, ATIK, PS, AS, DRENAJ, GIDER | PS-ATIK |
| HAVALIK, HAVALANDIRMA BORUSU, VENT | PS-HAVA |
| YAGMUR, YAĞMUR, YS | YS |
| KALORIFER, ISITMA, KAL, RAD, GIDIS | IS-GIDIS, or IS if supply/return are not separate |
| DONUS, DÖNÜŞ | IS-DONUS |
| YERDEN, YER ISITMA, FLOOR | YI |
| DOGALGAZ, DOĞALGAZ, DG, GAZ | DG |
| YANGIN, SPRINK, HIDRANT, YG | YG |
| KANAL, HAVALANDIRMA, HVAC, MENFEZ | HV (duct, not pipe: evaluate separately in m²) |

Misleading cases:
- One layer such as "TESISAT" or "MEKANIK" can hold all systems. Then you must separate by color or line type. Tell the user. The script currently separates by layer only.
- Text layers (e.g. "YAZI", "TEXT", "ETIKET") are not mapped. Diameter texts are read on any layer.
- Riser diagram pipes can be on the same layers as plan pipes. Separate the diagram with a zone.

## Block → line item

| Block name contains | Item |
|---|---|
| RAD, PANEL, PKKP, PKP | Panel radiator (size usually in an attribute or nearby text) |
| HAVLUPAN | Towel radiator |
| LAVABO, LVB | Washbasin |
| KLOZET, WC, ALATURKA, HELA | Toilet |
| PISUAR | Urinal |
| EVYE, SINK | Kitchen sink |
| DUS, DUŞ, TEKNE, KÜVET | Shower / bathtub |
| CAMASIR, ÇM, BULASIK, BM | Washing machine / dishwasher connection |
| SUZGEC, SÜZGEÇ, YS (floor drain) | Floor drain |
| KOMBI, KAZAN | Combi boiler / boiler |
| KOLLEKTOR | Manifold (number of outlets can be in an attribute) |
| VANA, KV, SV | Valve (check the type) |
| SAYAC | Meter |

If the radiator size is not in an attribute: read the text next to the block (e.g. "PKKP 600/1200") with `gorsel --kutu` and show it to the user.
