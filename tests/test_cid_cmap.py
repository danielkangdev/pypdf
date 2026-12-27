"""Test the CMaps that map character codes to CIDs."""

from io import BytesIO

import pytest

from pypdf import PdfReader, PdfWriter
from pypdf._cid_cmap import get_cid_cmap, get_predefined_cid_cmap
from pypdf._cmap import _parse_embedded_cmap
from pypdf.errors import LimitReachedError
from pypdf.generic import (
    ArrayObject,
    DecodedStreamObject,
    DictionaryObject,
    IndirectObject,
    NameObject,
    NumberObject,
    PdfObject,
    StreamObject,
    TextStringObject,
)
from pypdf.generic._font import Font


def _get_cmap_stream(data: bytes) -> StreamObject:
    stream = DecodedStreamObject()
    stream.set_data(data)
    return stream


def _get_font_resource(
    encoding: PdfObject, widths: dict[int, int], to_unicode: bytes | None = None
) -> DictionaryObject:
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type0"),
        NameObject("/BaseFont"): NameObject("/Test"),
        NameObject("/Encoding"): encoding,
        NameObject("/DescendantFonts"): ArrayObject([DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/CIDFontType0"),
            NameObject("/BaseFont"): NameObject("/Test"),
            NameObject("/W"): ArrayObject([
                item
                for cid, width in widths.items()
                for item in (NumberObject(cid), ArrayObject([NumberObject(width)]))
            ]),
        })]),
    })
    if to_unicode is not None:
        font[NameObject("/ToUnicode")] = _get_cmap_stream(to_unicode)
    return font


@pytest.mark.parametrize(
    ("name", "codes"),
    [
        pytest.param("GBK2K-H", [b"8", b"\xd6\xd0", b"\x81\x39\xee\x39", b"8"], id="two-and-four-bytes"),
        pytest.param("UniJIS-UTF16-H", [b"\x00\x38", b"\xd8\x40\xdc\x0b", b"\x65\xe5"], id="surrogate-pair"),
        pytest.param("CNS-EUC-H", [b"8", b"\x8e\xa2\xa1\xa1", b"\xc4\xe3"], id="four-bytes-by-first-byte"),
        pytest.param("90ms-RKSJ-H", [b"\xb1", b"\x93\xfa", b"8"], id="half-width-katakana"),
        pytest.param("GBK2K-H", [b"\x81\x20", b"8"], id="invalid-second-byte"),
        pytest.param("H", [b"\x46\x7c", b"\x4b\x5c"], id="two-bytes"),
    ],
)
def test_cid_cmap_split(name: str, codes: list[bytes]) -> None:
    cmap = get_predefined_cid_cmap(name)

    assert cmap is not None
    assert cmap.split(b"".join(codes)) == codes
    assert len(cmap.decode(b"".join(codes))) == len(codes)


@pytest.mark.parametrize(
    ("name", "codes", "expected"),
    [
        pytest.param("H", b"\x46\x7c\x4b\x5c", "\u65e5\u672c", id="H"),
        pytest.param("V", b"\x46\x7c\x4b\x5c", "\u65e5\u672c", id="V"),
        pytest.param("CNS-EUC-H", b"\xc4\xe3\xc5\xc6 8", "\u4e2d\u6587 8", id="CNS-EUC-H"),
        pytest.param("CNS-EUC-V", b"\x8e\xa2\xa1\xa1 8", "\u4e42 8", id="CNS-EUC-V"),
        pytest.param("GBK2K-H", b"\x81\x39\xee\x39 8", "\u3400 8", id="GBK2K-H"),
        pytest.param("90pv-RKSJ-H", b"\x87\x40 8", "\u3230 8", id="not-in-the-python-codec"),
        pytest.param("UniJIS-UTF16-H", b"\xd8\x40\xdc\x0b", "\U0002000b", id="surrogate-pair"),
        pytest.param("GBK-EUC-H", b"8\xd6", "8\ufffd", id="incomplete-code"),
        pytest.param("CNS-EUC-H", b"\x8e\xa3\xfe\xfe8", "\ufffd8", id="code-without-cid"),
    ],
)
def test_predefined_cmap_text(name: str, codes: bytes, expected: str, caplog: pytest.LogCaptureFixture) -> None:
    """The CIDs give the text of the codes that no codec of Python can read."""
    font = Font.from_font_resource(_get_font_resource(NameObject(f"/{name}"), {1: 250}))

    assert "".join(font.get_unicode_characters(font.decode(codes))) == expected
    assert caplog.text == ""


def _get_row_of_cells(cells: list[bytes], font: DictionaryObject) -> BytesIO:
    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=100)
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})
    })
    page[NameObject("/Contents")] = writer._add_object(_get_cmap_stream(b"".join(
        b"BT /F1 10 Tf %d 50 Td <%s> Tj ET\n" % (x, cell.hex().encode())
        for x, cell in zip([100, 136, 176], cells, strict=True)
    )))
    stream = BytesIO()
    writer.write(stream)
    return stream


@pytest.mark.parametrize(
    ("cmap_name", "codec"),
    [
        ("GB-EUC-H", "ascii"),
        ("GBpc-EUC-H", "ascii"),
        ("GBK-EUC-H", "ascii"),
        ("GBKp-EUC-H", "ascii"),
        ("GBK2K-H", "ascii"),
        ("UniGB-UCS2-H", "utf-16-be"),
        ("UniGB-UTF16-H", "utf-16-be"),
        ("B5pc-H", "ascii"),
        ("HKscs-B5-H", "ascii"),
        ("ETen-B5-H", "ascii"),
        ("ETenms-B5-H", "ascii"),
        ("CNS-EUC-H", "ascii"),
        ("UniCNS-UCS2-H", "utf-16-be"),
        ("UniCNS-UTF16-H", "utf-16-be"),
        ("83pv-RKSJ-H", "ascii"),
        ("90ms-RKSJ-H", "ascii"),
        ("90msp-RKSJ-H", "ascii"),
        ("90pv-RKSJ-H", "ascii"),
        ("Add-RKSJ-H", "ascii"),
        ("EUC-H", "ascii"),
        ("Ext-RKSJ-H", "ascii"),
        ("UniJIS-UCS2-H", "utf-16-be"),
        ("UniJIS-UCS2-HW-H", "utf-16-be"),
        ("UniJIS-UTF16-H", "utf-16-be"),
        ("UniJIS2004-UTF16-H", "utf-16-be"),
        ("KSC-EUC-H", "ascii"),
        ("KSCms-UHC-H", "ascii"),
        ("KSCms-UHC-HW-H", "ascii"),
        ("KSCpc-EUC-H", "ascii"),
        ("UniKS-UCS2-H", "utf-16-be"),
        ("UniKS-UTF16-H", "utf-16-be"),
    ],
)
def test_extract_text__cells_with_predefined_cmap(cmap_name: str, codec: str) -> None:
    """The widths in /W are found by CID, so that the cells of a table row are separated by a space (#4720)."""
    cmap = get_predefined_cid_cmap(cmap_name)
    assert cmap is not None
    widths = {cmap.cids[character.encode(codec)]: 250 if character in " ," else 500 for character in " ,0123456789"}
    font = _get_font_resource(NameObject(f"/{cmap_name}"), widths)
    stream = _get_row_of_cells([text.encode(codec) for text in ("8,800", "11,000", "1")], font)

    page = PdfReader(stream).pages[0]

    assert page.extract_text() == "8,800 11,000 1"
    assert page.extract_text(extraction_mode="layout").split() == ["8,800", "11,000", "1"]


def test_font__widths_with_predefined_cmap() -> None:
    """Each code has the width of its CID, and the other codes have the default value of /DW."""
    # U+00E5 is CID 200, U+FF71 is CID 343 and U+4E2D is CID 2980 in UniJIS-UCS2-H.
    cmap = get_predefined_cid_cmap("UniJIS-UCS2-H")
    assert cmap is not None
    widths = {cmap.cids["\u00e5".encode("utf-16-be")]: 444, cmap.cids["\uff71".encode("utf-16-be")]: 500, 1: 250}

    font = Font.from_font_resource(_get_font_resource(NameObject("/UniJIS-UCS2-H"), widths))

    assert font.get_text_width(font.decode("\u00e5\uff71 ".encode("utf-16-be"))) == 444 + 500 + 250
    assert font.get_text_width(font.decode("\u4e2d".encode("utf-16-be"))) == 1000
    assert font.space_width == 250


def test_font__codes_with_the_same_text_have_their_own_widths() -> None:
    """The codes 81BE and 879C of 90ms-RKSJ both show U+222A, but not with the same CID."""
    cmap = get_predefined_cid_cmap("90ms-RKSJ-H")
    assert cmap is not None
    first, second = cmap.cids[b"\x81\xbe"], cmap.cids[b"\x87\x9c"]
    assert first != second

    font = Font.from_font_resource(_get_font_resource(NameObject("/90ms-RKSJ-H"), {first: 400, second: 700}))

    assert font.get_text_width(font.decode(b"\x81\xbe")) == 400
    assert font.get_text_width(font.decode(b"\x87\x9c")) == 700
    assert font.get_unicode_characters(font.decode(b"\x81\xbe\x87\x9c")) == ["\u222a", "\u222a"]


def test_font__to_unicode_is_looked_up_by_code() -> None:
    """The keys of /ToUnicode are the codes D6D0 and 9AD8, and not the text that they have in GBK."""
    to_unicode = b"2 beginbfchar\n<D6D0> <0041>\n<9AD8> <0042>\nendbfchar"
    font = Font.from_font_resource(_get_font_resource(NameObject("/GBK-EUC-H"), {1: 500}, to_unicode))

    # B8DF is U+9AD8 in GBK
    codes = font.decode(b"\xd6\xd0\xb8\xdf")

    assert font.get_unicode_characters(codes) == ["A", "\u9ad8"]


def test_font__spacing_with_predefined_cmap() -> None:
    """A code has the character spacing once, and only the single-byte code 32 has the word spacing."""
    single_byte = Font.from_font_resource(_get_font_resource(NameObject("/GBK-EUC-H"), {1: 500}))
    two_bytes = Font.from_font_resource(_get_font_resource(NameObject("/UniGB-UTF16-H"), {1: 500}))

    codes = single_byte.decode(b"\xd6\xd0 ")
    assert single_byte.get_spacing(codes, character_spacing=1, word_spacing=10) == 12
    codes = two_bytes.decode("\U00020000 ".encode("utf-16-be"))
    assert two_bytes.get_spacing(codes, character_spacing=1, word_spacing=10) == 2


EMBEDDED_CMAP = b"""
/CMapName /Test def
1 begincodespacerange
<00> <7F> <8000> <FFFF>
endcodespacerange
1 begincidrange
<20> <7E> 1
endcidrange
1 begincidchar % A comment
<8001> 300
endcidchar
"""


def test_font__embedded_cmap() -> None:
    """The codes of an embedded CMap have their own lengths, and its CIDs give the widths (#4379)."""
    to_unicode = b"1 beginbfchar\n<8001> <4E2D>\nendbfchar\n1 beginbfrange\n<20> <7E> <0020>\nendbfrange"
    font = Font.from_font_resource(
        _get_font_resource(_get_cmap_stream(EMBEDDED_CMAP), {1: 250, 34: 700, 300: 900}, to_unicode)
    )

    codes = font.decode(b"A\x80\x01 ")

    assert font.get_unicode_characters(codes) == ["A", "\u4e2d", " "]
    assert font.get_text_width(codes) == 700 + 900 + 250


def test_extract_text__embedded_cmap_with_two_byte_codes() -> None:
    """There is no NUL before every character (#4379)."""
    cmap = b"""1 begincodespacerange <0000> <ffff> endcodespacerange
    2 begincidrange <0000> <0040> 0 <0042> <ffff> 66 endcidrange 1 begincidchar <0041> 0 endcidchar"""
    to_unicode = b"1 beginbfrange\n<0020> <007E> <0020>\nendbfrange"
    font = _get_font_resource(_get_cmap_stream(cmap), {0x20: 250, **dict.fromkeys(range(0x30, 0x3A), 500)}, to_unicode)
    stream = _get_row_of_cells([text.encode("utf-16-be") for text in ("8A", "11", "1")], font)

    assert PdfReader(stream).pages[0].extract_text() == "8A 11 1"


@pytest.mark.parametrize("as_operator", [False, True])
def test_get_cid_cmap__based_on_predefined_cmap(as_operator: bool) -> None:
    """An embedded CMap inherits the codes of a predefined CMap and overrides some of them."""
    data = b"1 begincidchar\n<41> 500\nendcidchar"
    stream = _get_cmap_stream(b"/GBK-EUC-H usecmap\n" + data if as_operator else data)
    if not as_operator:
        stream[NameObject("/UseCMap")] = NameObject("/GBK-EUC-H")

    cmap = get_cid_cmap(stream)

    assert cmap is not None
    assert cmap.cids[b"A"] == 500
    assert cmap.cids[b"\xd6\xd0"] == 4559
    assert cmap.get_text(cmap.decode(b"\xd6\xd0")) == "\u4e2d"


@pytest.mark.parametrize(
    ("name", "code", "expected"),
    [
        pytest.param("GBK-EUC-H", b"\xaa\xc1", "A", id="half-width-letter"),
        pytest.param("Ext-RKSJ-H", b"\x85\x60", "A", id="half-width-letter-in-japanese"),
        pytest.param("V", b"\x21\x22", "\u3001", id="vertical-comma"),
        pytest.param("CNS-EUC-V", b"\x8e\xa1\xa2\xc4", "\u223c", id="vertical-form-with-four-bytes"),
        pytest.param("EUC-H", b"\x8e\xa0", "\ufffd", id="no-private-use-character"),
    ],
)
def test_predefined_cmap__text_of_glyph_variants(name: str, code: bytes, expected: str) -> None:
    """Half-width and vertical glyphs are not in the Unicode CMaps, but have a text."""
    cmap = get_predefined_cid_cmap(name)

    assert cmap is not None
    assert cmap.get_text(cmap.decode(code)) == expected


def test_get_cid_cmap__text_of_changed_code() -> None:
    """The text of a code follows the CID that the embedded CMap gives it."""
    cmap = get_cid_cmap(_get_cmap_stream(b"/90ms-RKSJ-H usecmap\n1 begincidchar\n<41> 3284\nendcidchar"))

    assert cmap is not None
    # CID 3284 is U+65E5, "day".
    assert [cmap.get_text(character) for character in cmap.decode(b"AB")] == ["\u65e5", "B"]


@pytest.mark.parametrize(
    ("ordering", "expected"),
    [
        pytest.param(TextStringObject("Japan1"), "\u65e5A", id="known-collection"),
        pytest.param(TextStringObject("Identity"), "\x01A", id="unknown-collection"),
        pytest.param(NumberObject(1), "\x01A", id="wrong-type"),
    ],
)
def test_font__embedded_cmap_text_by_collection(ordering: PdfObject, expected: str) -> None:
    """Without /ToUnicode, the character collection tells the text (ISO 32000-2:2020, 9.10.2)."""
    cmap = b"1 begincodespacerange\n<00> <FF>\nendcodespacerange\n2 begincidchar\n<01> 3284\n<41> 264\nendcidchar"
    resource = _get_font_resource(_get_cmap_stream(cmap), {3284: 1000})
    resource["/DescendantFonts"][0][NameObject("/CIDSystemInfo")] = DictionaryObject({
        NameObject("/Registry"): TextStringObject("Adobe"),
        NameObject("/Ordering"): ordering,
    })
    font = Font.from_font_resource(resource)

    assert "".join(font.get_unicode_characters(font.decode(b"\x01A"))) == expected


def test_get_cid_cmap__based_on_identity() -> None:
    stream = _get_cmap_stream(b"/Identity-H usecmap\n1 begincidchar\n<0041> 0\nendcidchar")

    cmap = get_cid_cmap(stream)

    assert cmap is not None
    assert (cmap.cids[b"\x00A"], cmap.cids[b"\x12\x34"]) == (0, 0x1234)


@pytest.mark.parametrize(
    "encoding",
    [
        pytest.param(NameObject("/Identity-H"), id="identity"),
        pytest.param(NameObject("/Unknown-H"), id="unknown-name"),
        pytest.param(_get_cmap_stream(b"/CMapName /Test def"), id="stream-without-codes"),
        pytest.param(NumberObject(1), id="wrong-type"),
    ],
)
def test_get_cid_cmap__not_usable(encoding: PdfObject) -> None:
    assert get_cid_cmap(encoding) is None


def test_parse_embedded_cmap__cids(caplog: pytest.LogCaptureFixture) -> None:
    """Broken ranges are skipped, and the length of a code is kept."""
    stream = _get_cmap_stream(
        b"4 begincidrange\n<01> <02> 7\n<0001> <02> 7\n<0005> <0004> 7\n<xy> <zz> 7\n<0010> <0011> -1\nendcidrange\n"
        b"1 begincidchar\n<0001> 65535\nendcidchar"
    )

    assert _parse_embedded_cmap(stream)["cids"] == {b"\x01": 7, b"\x02": 8, b"\x00\x01": 65535}
    assert caplog.text.count("Skipping broken CID range") == 4


def test_parse_embedded_cmap__ranges_with_the_same_lower_bound() -> None:
    stream = _get_cmap_stream(b"2 begincodespacerange\n<00> <FF>\n<00> <7F>\nendcodespacerange")

    assert _parse_embedded_cmap(stream)["codespacerange"] == {b"\x00": b"\xff"}


def test_parse_embedded_cmap__limits_the_number_of_cids() -> None:
    ranges = b"".join(b"<%02X0000> <%02XFFFF> 0\n" % (index, index) for index in range(2))

    with pytest.raises(LimitReachedError):
        _parse_embedded_cmap(_get_cmap_stream(b"2 begincidrange\n" + ranges + b"endcidrange"))


@pytest.mark.parametrize("separator", [b" ", b"\n"])
def test_parse_embedded_cmap__bfrange_list_beyond_the_last_code(separator: bytes) -> None:
    """The surplus entries of a list have no code. They are skipped."""
    stream = _get_cmap_stream(
        separator.join([b"1 beginbfrange\n<FFFF> <FFFF> [", b"<0041>", b"<0042>", b"]\nendbfrange"])
    )

    assert _parse_embedded_cmap(stream)["mappings"] == {b"\xff\xff": "A"}


@pytest.mark.parametrize("key", ["/ToUnicode", "/Encoding", "/CIDSystemInfo", "/Ordering", "/UseCMap"])
def test_font__reference_to_missing_object(key: str) -> None:
    """A reference to an object that does not exist is null (ISO 32000-2:2020, 7.3.10)."""
    reader = PdfReader(_get_row_of_cells([b"\x00A"] * 3, _get_font_resource(NameObject("/Identity-H"), {})))
    missing = IndirectObject(9999, 0, reader)
    cmap = _get_cmap_stream(EMBEDDED_CMAP)
    resource = _get_font_resource(NameObject("/Identity-H") if key == "/ToUnicode" else cmap, {34: 700})
    descendant_font = resource["/DescendantFonts"][0]
    if key == "/Ordering":
        descendant_font[NameObject("/CIDSystemInfo")] = DictionaryObject({NameObject(key): missing})
    else:
        parent = {"/CIDSystemInfo": descendant_font, "/UseCMap": cmap}.get(key, resource)
        parent[NameObject(key)] = missing

    font = Font.from_font_resource(resource)

    assert font.get_unicode_characters(font.decode(b"\x00A"))[-1] == "A"
