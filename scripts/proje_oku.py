"""Reads a mechanical (MEP) installation drawing (DXF) and produces a quantity takeoff. No AutoCAD needed.

Subcommands (names are Turkish: envanter = inventory, gorsel = image, metraj = takeoff):
  envanter  project.dxf --cikti folder/          Inventory of layers, blocks, texts, diameter labels (JSON + XLSX)
  gorsel    project.dxf --cikti x.png [--vurgula "LAYER1,LAYER2"] [--kutu x1,y1,x2,y2]
  metraj    project.dxf --harita map.json --cikti folder/ [--kontrol-png]

DWG is not supported. First save as DXF (2013 or 2018) in AutoCAD (SAVEAS).

map.json (harita.json) example:
{
  "birim": "mm",                               # unit, if $INSUNITS is missing or wrong
  "katmanlar": {"SOGUK SU*": "TS-SOGUK", "SICAK SU": "TS-SICAK", "PIS SU*": "PS-ATIK"},
  "bloklar": {"RADYATOR*": {"kalem": "Panel radyatör", "ozellik_attr": "TIP"},
              "LAVABO*": {"kalem": "Lavabo bağlantısı"}},
  "cap_varsayilan": {"PS-ATIK": "Ø100"},       # default diameter for unlabeled pipe (optional, flagged)
  "cap_metin_mesafe": 600,                     # max distance from diameter text to pipe (drawing units)
  "bolgeler": [{"ad": "Typical floor (x5)", "kutu": [0, 0, 30000, 20000], "carpan": 5}],
  "haric_kutular": [[40000, 0, 60000, 20000]], # excluded areas: details, legend, etc.
  "haric_bloklar": ["ANTET*", "KUZEY*"]         # blocks never counted, including their contents
  # Lines inside a block mapped as a fixture are not counted as pipe ("ic_boru": true counts them).
  # Lines inside an unmapped block (e.g. a bathroom piping block) are counted by their layer mapping.
}
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import math
import os
import re
import sys
from collections import Counter, defaultdict

import ezdxf
from ezdxf import recover

BIRIM_M = {1: 0.0254, 2: 0.3048, 4: 0.001, 5: 0.01, 6: 1.0}
BIRIM_AD = {"mm": 0.001, "cm": 0.01, "m": 1.0}
LINEER = {"LINE", "LWPOLYLINE", "POLYLINE", "ARC", "SPLINE"}

# Diameter text: Ø20, %%c20, ∅ 25, DN25, Ø1/2", 3/4", 1 1/4", 110 mm
_CAP_RE = re.compile(
    r"(?:Ø|ø|∅|Φ|φ|%%[cC])\s*(\d+\s\d/\d|\d+/\d+|\d+(?:[.,]\d+)?)\s*(\"|''|”|inç)?"
    r"|\bDN\s*(\d+)"
    r"|\b(\d\s\d/\d|\d/\d|\d)\s*(\"|''|”|inç)"
    r"|\b(\d{2,3})\s*mm\b",
    re.I)


def cap_coz(metin: str) -> str | None:
    """Returns a normalized diameter from text: 'Ø20', 'DN25', 'Ø3/4"'."""
    if not metin:
        return None
    m = _CAP_RE.search(metin.replace("\\P", " "))
    if not m:
        return None
    if m.group(1):
        deger = m.group(1).replace(",", ".")
        return f'Ø{deger}"' if (m.group(2) or "/" in deger) else f"Ø{deger}"
    if m.group(3):
        return f"DN{m.group(3)}"
    if m.group(4):
        return f'Ø{m.group(4)}"'
    if m.group(6):
        return f"Ø{m.group(6)}"
    return None


# --------------------------------------------------------------------------- reading
def dxf_ac(yol: str):
    if yol.lower().endswith(".dwg"):
        sys.exit("HATA: DWG okunamaz. AutoCAD'de SAVEAS > DXF yapın (veya ODA File Converter kullanın).")
    try:
        return ezdxf.readfile(yol)
    except ezdxf.DXFStructureError:
        doc, auditor = recover.readfile(yol)
        return doc


def blok_gercek_ad(doc, ad: str) -> str:
    """Finds the real name of dynamic blocks (*U12)."""
    if not ad.startswith("*U"):
        return ad
    try:
        br = doc.blocks.get(ad).block_record
        if br.has_xdata("AcDbBlockRepBTag"):
            for code, val in br.get_xdata("AcDbBlockRepBTag"):
                if code == 1005:
                    ana = doc.entitydb.get(val)
                    if ana is not None:
                        return ana.dxf.name
    except Exception:
        pass
    return ad


def _yazi_bilgi(e):
    t = e.dxftype()
    try:
        if t == "MTEXT":
            metin = e.plain_text()
            p = e.dxf.insert
            h = e.dxf.char_height
            rot = e.get_rotation() if hasattr(e, "get_rotation") else e.dxf.get("rotation", 0)
        else:  # TEXT, ATTRIB
            metin = e.dxf.text
            p = e.dxf.insert
            h = e.dxf.height
            rot = e.dxf.get("rotation", 0)
            # shift approximately to the center
            L = len(metin) * h * 0.55
            p = (p[0] + math.cos(math.radians(rot)) * L / 2 - math.sin(math.radians(rot)) * h / 2,
                 p[1] + math.sin(math.radians(rot)) * L / 2 + math.cos(math.radians(rot)) * h / 2)
        return metin, (float(p[0]), float(p[1])), float(h or 0), float(rot or 0)
    except Exception:
        return None


def _segmentler(e):
    """Splits a linear entity into straight segments: [(x1,y1,x2,y2), ...]"""
    t = e.dxftype()
    if t == "LINE":
        s, f = e.dxf.start, e.dxf.end
        return [(s[0], s[1], f[0], f[1])]
    try:
        from ezdxf import path
        p = path.make_path(e)
        pts = [(v.x, v.y) for v in p.flattening(distance=1.0, segments=8)]
    except Exception:
        return []
    return [(a[0], a[1], b[0], b[1]) for a, b in zip(pts, pts[1:]) if a != b]


def tara(doc, yazilari_al=True):
    """Explodes model space including blocks. Returns: segments, texts, block inserts."""
    msp = doc.modelspace()
    seg = []      # dict: layer, x1,y1,x2,y2, entity id, xdata diameter
    yazilar = []  # dict: text, x, y, height, rotation, layer
    bloklar = []  # dict: name, layer, x, y, attr{}, nesting depth
    eid_say = [0]

    def xdata_cap(e):
        try:
            if e.has_xdata("TESISAT"):
                for _c, v in e.get_xdata("TESISAT"):
                    if isinstance(v, str) and v.startswith("CAP="):
                        return v[4:]
        except Exception:
            pass
        return None

    def isle(ents, ust_katman=None, derinlik=0, zincir=()):
        for e in ents:
            t = e.dxftype()
            lay = e.dxf.get("layer", "0")
            if lay == "0" and ust_katman:
                lay = ust_katman
            if t == "INSERT":
                if derinlik > 8:
                    continue
                attr = {}
                try:
                    for a in e.attribs:
                        attr[a.dxf.tag] = a.dxf.text
                        if yazilari_al:
                            yb = _yazi_bilgi(a)
                            if yb:
                                yazilar.append({"metin": yb[0], "x": yb[1][0], "y": yb[1][1], "h": yb[2],
                                                "rot": yb[3], "katman": a.dxf.get("layer", lay)})
                except Exception:
                    pass
                ip = e.dxf.insert
                bad = blok_gercek_ad(doc, e.dxf.name)
                bloklar.append({"ad": bad, "katman": lay, "x": ip[0], "y": ip[1],
                                "attr": attr, "derinlik": derinlik, "zincir": zincir})
                try:
                    alt = list(e.virtual_entities())
                except Exception:
                    alt = []
                isle([a for a in alt if a.dxftype() != "ATTDEF"], lay, derinlik + 1, zincir + (bad,))
            elif t in LINEER:
                eid_say[0] += 1
                xc = xdata_cap(e)
                for s in _segmentler(e):
                    seg.append({"katman": lay, "s": s, "eid": eid_say[0], "xcap": xc, "zincir": zincir})
            elif yazilari_al and t in ("TEXT", "MTEXT"):
                yb = _yazi_bilgi(e)
                if yb and yb[0].strip():
                    yazilar.append({"metin": yb[0], "x": yb[1][0], "y": yb[1][1], "h": yb[2], "rot": yb[3],
                                    "katman": lay, "zincir": zincir})

    isle(msp)
    return seg, yazilar, bloklar


def birim_olcek(doc, harita_birim=None):
    if harita_birim:
        return BIRIM_AD[harita_birim], f"{harita_birim} (haritadan)"
    u = doc.header.get("$INSUNITS", 0)
    if u in BIRIM_M:
        return BIRIM_M[u], {1: "inch", 2: "feet", 4: "mm", 5: "cm", 6: "m"}[u]
    return 0.001, "BELİRSİZ ($INSUNITS=0) - mm kabul edildi, kontrol et"


def seg_boy(s):
    return math.hypot(s[2] - s[0], s[3] - s[1])


# --------------------------------------------------------------------------- inventory
def envanter(yol, cikti):
    doc = dxf_ac(yol)
    seg, yazilar, bloklar = tara(doc)
    olcek, birim = birim_olcek(doc)
    os.makedirs(cikti, exist_ok=True)

    kat = defaultdict(lambda: {"segment": 0, "uzunluk_m": 0.0, "yazi": 0, "blok": 0, "cap_yazisi": 0})
    for s in seg:
        kat[s["katman"]]["segment"] += 1
        kat[s["katman"]]["uzunluk_m"] += seg_boy(s["s"]) * olcek
    cap_say = Counter()
    for y in yazilar:
        kat[y["katman"]]["yazi"] += 1
        c = cap_coz(y["metin"])
        if c:
            kat[y["katman"]]["cap_yazisi"] += 1
            cap_say[c] += 1
    blk = defaultdict(lambda: {"adet": 0, "katmanlar": Counter(), "attr_ornek": Counter()})
    for b in bloklar:
        kat[b["katman"]]["blok"] += 1
        d = blk[b["ad"]]
        d["adet"] += 1
        d["katmanlar"][b["katman"]] += 1
        if b["attr"]:
            d["attr_ornek"][json.dumps(b["attr"], ensure_ascii=False)] += 1

    xs = [v for s in seg for v in (s["s"][0], s["s"][2])]
    ys = [v for s in seg for v in (s["s"][1], s["s"][3])]
    sonuc = {
        "dosya": yol, "birim": birim,
        "sinirlar": [min(xs, default=0), min(ys, default=0), max(xs, default=0), max(ys, default=0)],
        "katmanlar": sorted(([{"katman": k, **{kk: (round(vv, 2) if isinstance(vv, float) else vv)
                                                 for kk, vv in v.items()}} for k, v in kat.items()]),
                            key=lambda r: -r["uzunluk_m"]),
        "bloklar": sorted(([{"blok": k, "adet": v["adet"], "katmanlar": dict(v["katmanlar"]),
                             "attr_ornek": [json.loads(a) for a, _ in v["attr_ornek"].most_common(5)]}
                            for k, v in blk.items()]), key=lambda r: -r["adet"]),
        "cap_yazilari": dict(cap_say.most_common()),
        "yazi_ornekleri": Counter(y["metin"].strip()[:60] for y in yazilar).most_common(80),
    }
    with open(os.path.join(cikti, "envanter.json"), "w", encoding="utf-8") as f:
        json.dump(sonuc, f, ensure_ascii=False, indent=1)
    _xlsx(os.path.join(cikti, "envanter.xlsx"), {
        "Katmanlar": (["Katman", "Segment", "Uzunluk (m)", "Yazı", "Çap yazısı", "Blok"],
                      [[r["katman"], r["segment"], r["uzunluk_m"], r["yazi"], r["cap_yazisi"], r["blok"]]
                       for r in sonuc["katmanlar"]]),
        "Bloklar": (["Blok", "Adet", "Katmanlar", "Öznitelik örneği"],
                    [[r["blok"], r["adet"], ", ".join(r["katmanlar"]),
                      json.dumps(r["attr_ornek"][:2], ensure_ascii=False)] for r in sonuc["bloklar"]]),
        "Çap yazıları": (["Çap", "Adet"], [[k, v] for k, v in sonuc["cap_yazilari"].items()]),
    })
    print(json.dumps({"birim": birim, "sinirlar": sonuc["sinirlar"], "katman_sayisi": len(kat),
                      "blok_cesidi": len(blk), "cap_yazilari": sonuc["cap_yazilari"],
                      "en_uzun_katmanlar": sonuc["katmanlar"][:25],
                      "en_cok_bloklar": [{"blok": b["blok"], "adet": b["adet"]} for b in sonuc["bloklar"][:25]],
                      "cikti": cikti}, ensure_ascii=False, indent=1))


# --------------------------------------------------------------------------- takeoff
class Izgara:
    def __init__(self, boyut):
        self.b = boyut
        self.h = defaultdict(list)

    def ekle_seg(self, i, s):
        x1, y1, x2, y2 = s
        for gx in range(int(math.floor(min(x1, x2) / self.b)), int(math.floor(max(x1, x2) / self.b)) + 1):
            for gy in range(int(math.floor(min(y1, y2) / self.b)), int(math.floor(max(y1, y2) / self.b)) + 1):
                self.h[(gx, gy)].append(i)

    def yakin(self, x, y, r):
        sonuc = set()
        for gx in range(int(math.floor((x - r) / self.b)), int(math.floor((x + r) / self.b)) + 1):
            for gy in range(int(math.floor((y - r) / self.b)), int(math.floor((y + r) / self.b)) + 1):
                sonuc.update(self.h.get((gx, gy), ()))
        return sonuc


def nokta_seg_mesafe(px, py, s):
    x1, y1, x2, y2 = s
    dx, dy = x2 - x1, y2 - y1
    L2 = dx * dx + dy * dy
    t = 0 if L2 == 0 else max(0, min(1, ((px - x1) * dx + (py - y1) * dy) / L2))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def _kutuda(x, y, k):
    return k[0] <= x <= k[2] and k[1] <= y <= k[3]


def metraj(yol, harita_yol, cikti, kontrol_png=False):
    with open(harita_yol, encoding="utf-8") as f:
        H = json.load(f)
    doc = dxf_ac(yol)
    seg, yazilar, bloklar = tara(doc)
    olcek, birim = birim_olcek(doc, H.get("birim"))
    os.makedirs(cikti, exist_ok=True)
    kmap = H.get("katmanlar", {})
    haric = H.get("haric_kutular", [])
    bolgeler = H.get("bolgeler", [])

    def sistem_bul(katman):
        for desen, sis in kmap.items():
            if fnmatch.fnmatch(katman.upper(), desen.upper()):
                return sis
        return None

    bmap = H.get("bloklar", {})
    haric_blok = [d.upper() for d in H.get("haric_bloklar", [])]

    def blok_kurali(ad):
        for d, v in bmap.items():
            if fnmatch.fnmatch(ad.upper(), d.upper()):
                return {"kalem": v} if isinstance(v, str) else v
        return None

    def zincir_atla(zincir):
        """Lines inside blocks mapped as fixtures or excluded are not counted as pipe."""
        for ad in zincir:
            if any(fnmatch.fnmatch(ad.upper(), d) for d in haric_blok):
                return True
            k = blok_kurali(ad)
            if k is not None and not k.get("ic_boru", False):
                return True
        return False

    def bolge_bul(x, y):
        if any(_kutuda(x, y, k) for k in haric):
            return None
        for b in bolgeler:
            if _kutuda(x, y, b["kutu"]):
                return b
        return {"ad": "Genel", "carpan": 1}

    # 1) pipes
    borular = []
    eslenmeyen = defaultdict(float)
    for s in seg:
        if s["zincir"] and zincir_atla(s["zincir"]):
            continue
        x1, y1, x2, y2 = s["s"]
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        b = bolge_bul(mx, my)
        if b is None:
            continue
        sis = sistem_bul(s["katman"])
        if not sis:
            eslenmeyen[s["katman"]] += seg_boy(s["s"]) * olcek
            continue
        borular.append({**s, "sistem": sis, "bolge": b["ad"], "carpan": b.get("carpan", 1),
                        "cap": s["xcap"], "kaynak": "xdata" if s["xcap"] else None})
    # diameter in layer name
    for p in borular:
        if not p["cap"]:
            c = cap_coz(p["katman"].replace("_", " ").replace("-", " "))
            if c:
                p["cap"], p["kaynak"] = c, "katman"

    # 2) attach diameter texts to the nearest pipe
    ort_h = sorted(y["h"] for y in yazilar if y["h"] > 0)
    medyan_h = ort_h[len(ort_h) // 2] if ort_h else 100
    max_d = H.get("cap_metin_mesafe") or medyan_h * 4
    izg = Izgara(max(max_d, 1))
    for i, p in enumerate(borular):
        izg.ekle_seg(i, p["s"])
    # Candidate matches: a pipe parallel to the text is strongly preferred. Then assign best-first.
    adaylar = []
    cap_yazilari = []
    for ti, y in enumerate(yazilar):
        c = cap_coz(y["metin"])
        if not c:
            continue
        if any(_kutuda(y["x"], y["y"], k) for k in haric):
            continue
        if y.get("zincir") and any(any(fnmatch.fnmatch(a.upper(), d) for d in haric_blok) for a in y["zincir"]):
            continue
        cap_yazilari.append(ti)
        for i in izg.yakin(y["x"], y["y"], max_d):
            p = borular[i]
            if p["kaynak"] in ("xdata", "katman"):
                continue
            d = nokta_seg_mesafe(y["x"], y["y"], p["s"])
            if d > max_d:
                continue
            sg = p["s"]
            ang = math.degrees(math.atan2(sg[3] - sg[1], sg[2] - sg[0])) % 180
            fark = abs(((y["rot"] % 180) - ang + 90) % 180 - 90)
            d_eff = d * (1.0 if fark < 15 else 3.0)
            adaylar.append((d_eff, ti, i, c))
    adaylar.sort()
    atanan_yazi = set()
    for d_eff, ti, i, c in adaylar:
        if ti in atanan_yazi:
            continue
        p = borular[i]
        if p["kaynak"] == "yazi" and p["cap"] != c:
            continue  # a closer text already took this segment
        p["cap"], p["kaynak"] = c, "yazi"
        atanan_yazi.add(ti)
    kullanilan = len(atanan_yazi)
    sahipsiz = [{"metin": yazilar[ti]["metin"][:40], "x": round(yazilar[ti]["x"]), "y": round(yazilar[ti]["y"])}
                for ti in cap_yazilari if ti not in atanan_yazi]

    # 3) propagate through connections (labeled to unlabeled, within the same system)
    tol = H.get("baglanti_tolerans") or max(medyan_h * 0.2, 1e-6)
    komsu = defaultdict(set)
    for i, p in enumerate(borular):
        x1, y1, x2, y2 = p["s"]
        for (px, py) in ((x1, y1), (x2, y2)):
            for j in izg.yakin(px, py, tol):
                if j != i and borular[j]["sistem"] == p["sistem"] and nokta_seg_mesafe(px, py, borular[j]["s"]) <= tol:
                    komsu[i].add(j)
                    komsu[j].add(i)
    # segments of the same entity (polyline) are also neighbors
    by_eid = defaultdict(list)
    for i, p in enumerate(borular):
        by_eid[p["eid"]].append(i)
    for ids in by_eid.values():
        for a, b in zip(ids, ids[1:]):
            komsu[a].add(b)
            komsu[b].add(a)
    import heapq
    yigin = [(0.0, i) for i, p in enumerate(borular) if p["cap"]]
    heapq.heapify(yigin)
    mesafe = {i: 0.0 for _, i in yigin}
    while yigin:
        dist, i = heapq.heappop(yigin)
        if dist > mesafe.get(i, math.inf):
            continue
        for j in komsu[i]:
            nd = dist + seg_boy(borular[j]["s"])
            if borular[j]["kaynak"] in (None, "yayilim") and nd < mesafe.get(j, math.inf):
                mesafe[j] = nd
                borular[j]["cap"], borular[j]["kaynak"] = borular[i]["cap"], "yayilim"
                heapq.heappush(yigin, (nd, j))
    varsay = H.get("cap_varsayilan", {})
    for p in borular:
        if not p["cap"] and p["sistem"] in varsay:
            p["cap"], p["kaynak"] = varsay[p["sistem"]], "varsayilan"

    # 4) sum up
    top = defaultdict(lambda: defaultdict(float))
    for p in borular:
        anahtar = (p["sistem"], p["cap"] or "ÇAP YOK")
        m = seg_boy(p["s"]) * olcek * p["carpan"]
        top[anahtar][p["kaynak"] or "yok"] += m
        top[anahtar]["toplam"] += m
    boru_list = []
    for (sis, cap), v in sorted(top.items(), key=lambda kv: (kv[0][0], _cap_sira(kv[0][1]))):
        boru_list.append({"sistem": sis, "cap": cap, "toplam_m": round(v["toplam"], 2),
                          "yazidan_m": round(v.get("yazi", 0) + v.get("xdata", 0) + v.get("katman", 0), 2),
                          "yayilim_m": round(v.get("yayilim", 0), 2),
                          "varsayilan_m": round(v.get("varsayilan", 0), 2),
                          "capsiz_m": round(v.get("yok", 0), 2)})

    # 5) blocks
    arm = defaultdict(int)
    eslenmeyen_blok = Counter()
    for b in bloklar:
        bol = bolge_bul(b["x"], b["y"])
        if bol is None:
            continue
        if any(fnmatch.fnmatch(a.upper(), d) for a in b["zincir"] + (b["ad"],) for d in haric_blok):
            continue
        kural = blok_kurali(b["ad"])
        if kural is None:
            eslenmeyen_blok[b["ad"]] += 1
            continue
        oz = ""
        if kural.get("ozellik_attr"):
            oz = b["attr"].get(kural["ozellik_attr"], "")
        arm[(kural["kalem"], oz)] += bol.get("carpan", 1)
    arm_list = [{"kalem": k, "ozellik": o, "adet": n} for (k, o), n in sorted(arm.items())]

    capsiz = sum(r["capsiz_m"] for r in boru_list)
    toplam = sum(r["toplam_m"] for r in boru_list)
    sonuc = {
        "dosya": yol, "birim": birim, "cap_metin_mesafe": max_d,
        "boru": boru_list, "armatur": arm_list,
        "kontrol": {
            "toplam_boru_m": round(toplam, 2),
            "capsiz_m": round(capsiz, 2),
            "yayilim_m": round(sum(r["yayilim_m"] for r in boru_list), 2),
            "varsayilan_m": round(sum(r["varsayilan_m"] for r in boru_list), 2),
            "baglanan_cap_yazisi": kullanilan,
            "sahipsiz_cap_yazilari": sahipsiz[:50],
            "sahipsiz_cap_yazisi_sayisi": len(sahipsiz),
            "eslenmeyen_katmanlar_m": {k: round(v, 2) for k, v in sorted(eslenmeyen.items(), key=lambda kv: -kv[1])[:40]},
            "eslenmeyen_bloklar": dict(eslenmeyen_blok.most_common(40)),
        },
    }
    with open(os.path.join(cikti, "metraj.json"), "w", encoding="utf-8") as f:
        json.dump(sonuc, f, ensure_ascii=False, indent=1)
    _xlsx(os.path.join(cikti, "metraj.xlsx"), {
        "Boru": (["Sistem", "Çap", "Toplam (m)", "Yazıdan (m)", "Yayılımla (m)", "Varsayılan (m)", "Çapsız (m)"],
                 [[r["sistem"], r["cap"], r["toplam_m"], r["yazidan_m"], r["yayilim_m"], r["varsayilan_m"],
                   r["capsiz_m"]] for r in boru_list]),
        "Armatür": (["Kalem", "Özellik", "Adet"], [[r["kalem"], r["ozellik"], r["adet"]] for r in arm_list]),
        "Kontrol": (["Konu", "Değer"],
                    [["Birim", birim], ["Toplam boru (m)", sonuc["kontrol"]["toplam_boru_m"]],
                     ["Çapı bulunamayan (m)", sonuc["kontrol"]["capsiz_m"]],
                     ["Yayılımla çap verilen (m)", sonuc["kontrol"]["yayilim_m"]],
                     ["Varsayılan çap verilen (m)", sonuc["kontrol"]["varsayilan_m"]],
                     ["Bağlanamayan çap yazısı", len(sahipsiz)]]
                    + [[f"Eşlenmeyen katman: {k}", v] for k, v in sonuc["kontrol"]["eslenmeyen_katmanlar_m"].items()]
                    + [[f"Eşlenmeyen blok: {k}", v] for k, v in sonuc["kontrol"]["eslenmeyen_bloklar"].items()]),
    })
    if kontrol_png:
        _kontrol_ciz(seg, borular, yazilar, os.path.join(cikti, "kontrol.png"))
    print(json.dumps({"boru": boru_list, "armatur": arm_list, "kontrol": {
        k: v for k, v in sonuc["kontrol"].items() if k != "sahipsiz_cap_yazilari"}}, ensure_ascii=False, indent=1))


def _cap_sira(c):
    m = re.search(r"(\d+(?:\.\d+)?)(?:/(\d+))?", c or "")
    if not m:
        return 1e9
    v = float(m.group(1))
    return v / float(m.group(2)) if m.group(2) else v


# --------------------------------------------------------------------------- image
def _kontrol_ciz(seg, borular, yazilar, yol):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.collections import LineCollection
    renk = {"xdata": "#1a9850", "katman": "#1a9850", "yazi": "#1a9850", "yayilim": "#2b83ba",
            "varsayilan": "#fdae61", None: "#d7191c"}
    fig, ax = plt.subplots(figsize=(18, 12))
    ax.add_collection(LineCollection([((s["s"][0], s["s"][1]), (s["s"][2], s["s"][3])) for s in seg],
                                     colors="#dddddd", linewidths=0.3))
    for k, c in renk.items():
        ls = [((p["s"][0], p["s"][1]), (p["s"][2], p["s"][3])) for p in borular if p["kaynak"] == k]
        if ls:
            ax.add_collection(LineCollection(ls, colors=c, linewidths=1.2))
    for y in yazilar:
        if cap_coz(y["metin"]):
            ax.plot(y["x"], y["y"], "o", ms=2, color="black")
    ax.autoscale()
    ax.set_aspect("equal")
    ax.axis("off")
    from matplotlib.lines import Line2D
    ax.legend(handles=[Line2D([], [], color="#1a9850", label="Diameter from text/layer"),
                       Line2D([], [], color="#2b83ba", label="Diameter propagated"),
                       Line2D([], [], color="#fdae61", label="Default diameter"),
                       Line2D([], [], color="#d7191c", label="NO DIAMETER"),
                       Line2D([], [], marker="o", ls="", color="black", label="Diameter text")],
              loc="upper right", fontsize=9)
    fig.savefig(yol, dpi=130, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def gorsel(yol, cikti, vurgula=None, kutu=None):
    """Renders the drawing to PNG. With vurgula (highlight), those layers are colored, others gray."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    doc = dxf_ac(yol)
    if not vurgula:
        from ezdxf.addons.drawing import Frontend, RenderContext
        from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
        from ezdxf.addons.drawing.config import Configuration, BackgroundPolicy
        fig = plt.figure(figsize=(18, 12))
        ax = fig.add_axes([0, 0, 1, 1])
        Frontend(RenderContext(doc), MatplotlibBackend(ax),
                 config=Configuration(background_policy=BackgroundPolicy.WHITE)).draw_layout(doc.modelspace())
        if kutu:
            ax.set_xlim(kutu[0], kutu[2])
            ax.set_ylim(kutu[1], kutu[3])
        ax.set_aspect("equal")
        fig.savefig(cikti, dpi=130, facecolor="white")
        plt.close(fig)
        print(cikti)
        return
    from matplotlib.collections import LineCollection
    seg, yazilar, _ = tara(doc)
    desenler = [v.strip().upper() for v in vurgula.split(",")]
    renkler = ["#d7191c", "#2b83ba", "#1a9850", "#984ea3", "#ff7f00", "#a65628", "#e7298a", "#666600"]
    fig, ax = plt.subplots(figsize=(18, 12))
    ax.add_collection(LineCollection([((s["s"][0], s["s"][1]), (s["s"][2], s["s"][3])) for s in seg],
                                     colors="#cccccc", linewidths=0.3))
    from matplotlib.lines import Line2D
    el = []
    for i, d in enumerate(desenler):
        ls = [((s["s"][0], s["s"][1]), (s["s"][2], s["s"][3])) for s in seg
              if fnmatch.fnmatch(s["katman"].upper(), d)]
        c = renkler[i % len(renkler)]
        ax.add_collection(LineCollection(ls, colors=c, linewidths=1.2))
        el.append(Line2D([], [], color=c, label=f"{d} ({len(ls)})"))
    if kutu:
        for y in yazilar:
            if _kutuda(y["x"], y["y"], kutu):
                ax.text(y["x"], y["y"], y["metin"][:30], fontsize=6, rotation=y["rot"] % 360)
        ax.set_xlim(kutu[0], kutu[2])
        ax.set_ylim(kutu[1], kutu[3])
    else:
        ax.autoscale()
    ax.set_aspect("equal")
    ax.axis("off")
    ax.legend(handles=el, loc="upper right", fontsize=9)
    fig.savefig(cikti, dpi=130, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(cikti)


# --------------------------------------------------------------------------- helpers
def _xlsx(yol, sayfalar):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook()
    wb.remove(wb.active)
    for ad, (bas, satirlar) in sayfalar.items():
        ws = wb.create_sheet(ad[:31])
        ws.append(bas)
        for r in satirlar:
            ws.append(r)
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="14324F")
        for i, _ in enumerate(bas):
            ws.column_dimensions[chr(65 + i)].width = 34 if i == 0 else 16
        ws.freeze_panes = "A2"
    wb.save(yol)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    alt = ap.add_subparsers(dest="komut", required=True)
    a = alt.add_parser("envanter")
    a.add_argument("dxf")
    a.add_argument("--cikti", default="envanter")
    g = alt.add_parser("gorsel")
    g.add_argument("dxf")
    g.add_argument("--cikti", default="gorsel.png")
    g.add_argument("--vurgula")
    g.add_argument("--kutu", help="x1,y1,x2,y2")
    m = alt.add_parser("metraj")
    m.add_argument("dxf")
    m.add_argument("--harita", required=True)
    m.add_argument("--cikti", default="metraj")
    m.add_argument("--kontrol-png", action="store_true")
    a = ap.parse_args(argv)
    if a.komut == "envanter":
        envanter(a.dxf, a.cikti)
    elif a.komut == "gorsel":
        gorsel(a.dxf, a.cikti, a.vurgula, [float(v) for v in a.kutu.split(",")] if a.kutu else None)
    else:
        metraj(a.dxf, a.harita, a.cikti, a.kontrol_png)


if __name__ == "__main__":
    main()
