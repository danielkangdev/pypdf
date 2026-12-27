"""
Generate pypdf/_codecs/predefined_cmaps.zip, the predefined CMaps for CID-keyed fonts.

The CMaps are those of ISO 32000-2:2020, Table 116. They come from Adobe's cmap-resources
(https://github.com/adobe-type-tools/cmap-resources) by way of pdfminer.six, which ships them
as pickled dictionaries. Every CMap is written in the CMap syntax, so that pypdf reads it with
the same parser as a CMap that is embedded in a PDF.

Usage: pip install pdfminer.six && python make_predefined_cmaps.py
"""

import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from pdfminer.cmapdb import CMapDB

OUTPUT = Path(__file__).parent / "pypdf" / "_codecs" / "predefined_cmaps.zip"

UCS2 = "<0000> <D7FF> <E000> <FFFF>"
UTF16 = "<0000> <D7FF> <D800DC00> <DBFFDFFF> <E000> <FFFF>"
RKSJ = "<00> <80> <8140> <9FFC> <A0> <DF> <E040> <FCFC>"

# The code space ranges of the horizontal CMaps. The vertical ones share them.
CODE_SPACES = {
    "GB-EUC": "<00> <80> <A1A1> <FEFE>",
    "GBpc-EUC": "<00> <80> <A1A1> <FCFE> <FD> <FF>",
    "GBK-EUC": "<00> <80> <8140> <FEFE>",
    "GBKp-EUC": "<00> <80> <8140> <FEFE>",
    "GBK2K": "<00> <7F> <81308130> <FE39FE39> <8140> <FEFE>",
    "UniGB-UCS2": UCS2,
    "UniGB-UTF16": UTF16,
    "B5pc": "<00> <80> <A140> <FCFE> <FD> <FF>",
    "HKscs-B5": "<00> <80> <8740> <FEFE>",
    "ETen-B5": "<00> <80> <A140> <FEFE>",
    "ETenms-B5": "<00> <80> <A140> <FEFE>",
    "CNS-EUC": "<00> <80> <8EA1A1A1> <8EA1FEFE> <8EA2A1A1> <8EA2FEFE> <8EA3A1A1> <8EA3FEFE> <A1A1> <FEFE>",
    "UniCNS-UCS2": UCS2,
    "UniCNS-UTF16": UTF16,
    "83pv-RKSJ": RKSJ + " <FD> <FF>",
    "90ms-RKSJ": RKSJ,
    "90msp-RKSJ": RKSJ,
    "90pv-RKSJ": RKSJ + " <FD> <FF>",
    "Add-RKSJ": RKSJ,
    "EUC": "<00> <80> <8EA0> <8EDF> <A1A1> <FEFE>",
    "Ext-RKSJ": RKSJ,
    "": "<2121> <7E7E>",
    "UniJIS-UCS2": UCS2,
    "UniJIS-UCS2-HW": UCS2,
    "UniJIS-UTF16": UTF16,
    "UniJIS2004-UTF16": UTF16,
    "KSC-EUC": "<00> <80> <A1A1> <FEFE>",
    "KSCms-UHC": "<00> <80> <8141> <FEFE>",
    "KSCms-UHC-HW": "<00> <80> <8141> <FEFE>",
    "KSCpc-EUC": "<00> <84> <A141> <FDFE> <FE> <FF>",
    "UniKS-UCS2": UCS2,
    "UniKS-UTF16": UTF16,
}

# A vertical CMap is based on its horizontal one, except where noted here.
BASES = {
    "ETenms-B5-H": "ETen-B5-H",
    "UniJIS-UCS2-HW-H": "UniJIS-UCS2-H",
    "UniJIS-UCS2-HW-V": "UniJIS-UCS2-H",
}
# Adobe does not base these on each other. They only differ in few codes, so this saves space.
SIMILAR_CMAPS = {
    "GBKp-EUC-H": "GBK-EUC-H",
    "UniGB-UTF16-H": "UniGB-UCS2-H",
    "UniCNS-UTF16-H": "UniCNS-UCS2-H",
    "90msp-RKSJ-H": "90ms-RKSJ-H",
    "UniJIS2004-UTF16-H": "UniJIS-UTF16-H",
    "KSCms-UHC-HW-H": "KSCms-UHC-H",
    "UniKS-UTF16-H": "UniKS-UCS2-H",
}
WITHOUT_VERTICAL = {"83pv-RKSJ"}


def read_codes(node: dict[int, Any], prefix: bytes = b"") -> Iterator[tuple[bytes, int]]:
    """Read the codes and their CIDs from the nested dictionaries of pdfminer.six."""
    for byte, value in node.items():
        code = prefix + bytes([byte])
        if isinstance(value, dict):
            yield from read_codes(value, code)
        else:
            yield code, value


def get_ranges(cids: dict[bytes, int]) -> list[tuple[bytes, bytes, int]]:
    """Merge codes that only differ in their last byte and have consecutive CIDs."""
    ranges: list[tuple[bytes, bytes, int]] = []
    for code, cid in sorted(cids.items()):
        if ranges:
            first, last, first_cid = ranges[-1]
            if (
                last[:-1] == code[:-1]
                and last[-1] + 1 == code[-1]
                and first_cid + code[-1] - first[-1] == cid
            ):
                ranges[-1] = (first, code, first_cid)
                continue
        ranges.append((code, code, cid))
    return ranges


def main() -> None:
    """Write all CMaps to the archive."""
    names = {
        f"{family}-{mode}".lstrip("-"): code_space
        for mode in "HV"
        for family, code_space in CODE_SPACES.items()
        if mode == "H" or family not in WITHOUT_VERTICAL
    }
    cids: dict[str, dict[bytes, int]] = {}
    with zipfile.ZipFile(OUTPUT, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name, code_space in names.items():
            base = BASES.get(name) or SIMILAR_CMAPS.get(name) or (name[:-1] + "H" if name.endswith("V") else "")
            inherited = cids[base] if base else {}
            codes = dict(read_codes(CMapDB.get_cmap(name).code2cid))
            if name in SIMILAR_CMAPS and not inherited.keys() <= codes.keys():
                raise ValueError(f"{base} has codes that {name} does not have.")
            own = {code: cid for code, cid in codes.items() if inherited.get(code) != cid}
            cids[name] = {**inherited, **own}
            lines = [f"/{base} usecmap"] if base else []
            lines += ["begincodespacerange", code_space, "endcodespacerange", "begincidrange"]
            lines += [f"<{first.hex()}> <{last.hex()}> {cid}" for first, last, cid in get_ranges(own)]
            lines += ["endcidrange"]
            # A fixed date keeps the archive reproducible.
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, "\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
