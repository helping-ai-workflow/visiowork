"""Capture Visio's Dynamic connector master (+ its 'Connector' style sheet) from a Visio-saved .vsdx into
visiowork/vsdx/data/connector.xml, the generator's source for `connect` (the COM path draws with ConnectorToolDataObject, which the
template's document stencil does not hold). No Visio needed: reads any saved document that has a dynamic connector.

    python3 scripts/extract_connector.py tests/fixtures/vsdx_ref/block_small/ref.vsdx
"""
import pathlib
import sys
import zipfile
import xml.etree.ElementTree as ET

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from visiowork.vsdx.xml import PRNS, RID, V  # noqa: E402

OUT = pathlib.Path(__file__).resolve().parents[1] / "visiowork" / "vsdx" / "data" / "connector.xml"


def main(src: str) -> None:
    with zipfile.ZipFile(src) as z:
        mx = ET.fromstring(z.read("visio/masters/masters.xml"))
        rels = ET.fromstring(z.read("visio/masters/_rels/masters.xml.rels"))
        target = {r.get("Id"): r.get("Target") for r in rels.findall("{%s}Relationship" % PRNS)}
        m = next(x for x in mx.findall(V + "Master") if x.get("NameU") == "Dynamic connector")
        contents = ET.fromstring(z.read("visio/masters/" + target[m.find(V + "Rel").get(RID)]))
        doc = ET.fromstring(z.read("visio/document.xml"))
        top = contents.find(V + "Shapes").find(V + "Shape")
        style = next(s for s in doc.find(V + "StyleSheets") if s.get("ID") == top.get("LineStyle"))
    root = ET.Element(V + "ConnectorCapture")
    root.extend([m, contents, style])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_bytes(b"<?xml version='1.0' encoding='utf-8' ?>\n" + ET.tostring(root, encoding="utf-8"))
    print(f"wrote {OUT} (style {style.get('NameU')} id {style.get('ID')})")


if __name__ == "__main__":
    main(sys.argv[1])
