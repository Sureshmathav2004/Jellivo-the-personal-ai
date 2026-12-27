"""Writes a Word document from plain text with a few marks (Markdown), and puts it where you want it, under the name you want. Word shows it then."""

from __future__ import annotations

import asyncio
import re
import zipfile
from html import escape
from pathlib import Path

from .files import name_for, opens, to_bin

LINK = r"\[([^\]\n]+)\]\((https?://(?:[^\s()]|\([^\s()]*\))+)\)"  # an address can have brackets of its own, as many of Wikipedia's do
MARKS = re.compile(rf"\*\*(?P<bold>.+?)\*\*|(?<!\w)[*_](?=\S)(?P<slanted>[^*_\n]+?)(?<=\S)[*_](?!\w)|`(?P<code>[^`\n]+)`|{LINK}|(?P<plain>https?://(?:[^\s<>()\]]|\([^\s<>()]*\))*(?:[^\s<>()\].,;:!?]|\([^\s<>()]*\)))")
LINE = re.compile(r"(?P<head>#{1,4})\s+(?P<title>.+?)\s*#*$|(?P<deep>\s*)(?:(?P<dot>[-*•])|(?P<number>\d{1,3})[.)])\s+(?P<item>.+)$|>\s?(?P<quote>.*)$|(?P<rule>(?:-\s*){3,}|(?:\*\s*){3,}|_{3,})$|(?P<row>\|.+\|)\s*$")
W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE = "http://schemas.openxmlformats.org/package/2006"


def _style(name: str, title: str, size: int, before: int, after: int, look: str = "", more: str = "", level: int | None = None) -> str:
    outline = f'<w:outlineLvl w:val="{level}"/>' if level is not None else ""
    keep = "<w:keepNext/>" if level is not None or name == "Title" else ""
    return (f'<w:style w:type="paragraph" w:styleId="{name}"><w:name w:val="{title}"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/>'
            f'<w:pPr>{keep}<w:spacing w:before="{before}" w:after="{after}"/>{more}{outline}</w:pPr><w:rPr>{look}<w:sz w:val="{size}"/></w:rPr></w:style>')


STYLES = (f'{HEAD}<w:styles {W}><w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:eastAsia="Calibri" w:cs="Calibri"/><w:sz w:val="22"/><w:lang w:val="en-GB"/></w:rPr></w:rPrDefault>'
          '<w:pPrDefault><w:pPr><w:spacing w:after="140" w:line="276" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
          '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>'
          '<w:style w:type="character" w:styleId="Hyperlink"><w:name w:val="Hyperlink"/><w:rPr><w:color w:val="0563C1"/><w:u w:val="single"/></w:rPr></w:style>'
          '<w:style w:type="table" w:default="1" w:styleId="TableNormal"><w:name w:val="Normal Table"/><w:tblPr><w:tblCellMar><w:left w:w="108" w:type="dxa"/><w:right w:w="108" w:type="dxa"/></w:tblCellMar></w:tblPr></w:style>'
          + _style("Title", "Title", 48, 0, 200, "<w:b/>") + _style("Heading1", "heading 1", 32, 360, 100, '<w:b/><w:color w:val="1F3864"/>', level=0)
          + _style("Heading2", "heading 2", 26, 260, 80, '<w:b/><w:color w:val="2F5496"/>', level=1) + _style("Heading3", "heading 3", 23, 200, 60, '<w:b/>', level=2)
          + _style("ListParagraph", "List Paragraph", 22, 0, 60) + _style("Quote", "Quote", 22, 80, 160, '<w:i/><w:color w:val="404040"/>', '<w:ind w:left="567" w:right="567"/>') + "</w:styles>")


def _marked(text: str, links: list[str]) -> str:
    """The words of a line, with what is bold, slanted or a link."""
    def run(words: str, look: str = "") -> str:
        return f'<w:r>{f"<w:rPr>{look}</w:rPr>" if look else ""}<w:t xml:space="preserve">{escape(words, False)}</w:t></w:r>' if words else ""

    def link(words: str, address: str) -> str:
        links.append(address)
        return f'<w:hyperlink r:id="link{len(links)}">{run(words, "<w:rStyle w:val=" + chr(34) + "Hyperlink" + chr(34) + "/>")}</w:hyperlink>'
    out, at = "", 0
    for m in MARKS.finditer(text):
        out += run(text[at:m.start()])
        at = m.end()
        if m["bold"]:
            out += run(m["bold"], "<w:b/>")
        elif m["slanted"]:
            out += run(m["slanted"], "<w:i/>")
        elif m["code"]:
            out += run(m["code"], '<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas"/>')
        elif m["plain"]:
            out += link(m["plain"], m["plain"])
        else:
            out += link(m[4], m[5])
    return out + run(text[at:])


def _paragraph(inside: str, style: str = "", more: str = "") -> str:
    how = (f'<w:pStyle w:val="{style}"/>' if style else "") + more
    return f"<w:p>{f'<w:pPr>{how}</w:pPr>' if how else ''}{inside}</w:p>"


def _table(rows: list[str], links: list[str]) -> str:
    cells = [[c.strip() for c in row.strip().strip("|").split("|")] for row in rows]
    cells = [row for row in cells if not all(re.fullmatch(r":?-{2,}:?", c) for c in row)]
    wide = max(map(len, cells))
    edge = "".join(f'<w:{side} w:val="single" w:sz="4" w:color="BFBFBF"/>' for side in ("top", "left", "bottom", "right", "insideH", "insideV"))
    out = f'<w:tbl><w:tblPr><w:tblW w:w="5000" w:type="pct"/><w:tblBorders>{edge}</w:tblBorders></w:tblPr><w:tblGrid>{f"<w:gridCol w:w={chr(34)}{9000 // wide}{chr(34)}/>" * wide}</w:tblGrid>'
    for number, row in enumerate(cells):
        first = number == 0 and len(cells) > 1
        out += "<w:tr>" + "".join(
            f'<w:tc><w:tcPr><w:tcW w:w="{9000 // wide}" w:type="dxa"/>{"<w:shd w:val=" + chr(34) + "clear" + chr(34) + " w:fill=" + chr(34) + "E7ECF5" + chr(34) + "/>" if first else ""}</w:tcPr>'
            + _paragraph(_marked(f"**{c}**" if first and c and "**" not in c else c, links), more='<w:spacing w:before="40" w:after="40"/>') + "</w:tc>" for c in row + [""] * (wide - len(row))) + "</w:tr>"
    return out + "</w:tbl>" + _paragraph("")


def docx(text: str, where: Path, title: str = "") -> None:
    """The whole file."""
    body, links, lists, rows, before = "", [], 0, [], ""
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", "", text)  # Word doesn't open a file with these
    for line in [*text.replace("\r", "").split("\n"), ""]:
        m = LINE.match(line)
        kind = m.lastgroup if m else ""
        if rows and kind != "row":
            body, rows = body + _table(rows, links), []
        if kind == "row":
            rows.append(line)
        elif m and m["head"]:
            deep = len(m["head"])
            body += _paragraph(_marked(m["title"], links), "Title" if deep == 1 and not body else f"Heading{max(1, deep - 1)}")
        elif m and m["item"]:
            deep, sort = min(2, len(m["deep"].expandtabs(4)) // 2), "dot" if m["dot"] else "number"
            if sort == "number" and before != "number" and not deep and (int(m["number"]) < 2 or not lists):  # "2." after a paragraph goes on with the same list
                lists += 1  # each numbered list begins with 1
            number = 1 if sort == "dot" else 1 + max(1, lists)
            body += _paragraph(_marked(m["item"], links), "ListParagraph", f'<w:numPr><w:ilvl w:val="{deep}"/><w:numId w:val="{number}"/></w:numPr>')
            before = before if deep and before else sort
            continue
        elif m and m["quote"] is not None:
            body += _paragraph(_marked(m["quote"], links), "Quote")
        elif line.strip() and not (m and m["rule"]):
            body += _paragraph(_marked(line.strip(), links))
        if line.strip():
            before = ""
    level = lambda n, look, sign: (f'<w:lvl w:ilvl="{n}"><w:start w:val="1"/><w:numFmt w:val="{look}"/><w:lvlText w:val="{sign}"/><w:lvlJc w:val="left"/><w:pPr><w:ind w:left="{567 * (n + 1)}" w:hanging="340"/></w:pPr></w:lvl>')
    numbering = (f'{HEAD}<w:numbering {W}><w:abstractNum w:abstractNumId="0"><w:multiLevelType w:val="hybridMultilevel"/>{"".join(level(n, "bullet", s) for n, s in enumerate("•–•"))}</w:abstractNum>'
                 f'<w:abstractNum w:abstractNumId="1"><w:multiLevelType w:val="hybridMultilevel"/>{"".join(level(n, f, f"%{n + 1}.") for n, f in enumerate(("decimal", "lowerLetter", "lowerRoman")))}</w:abstractNum>'
                 '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>' + "".join(
                     f'<w:num w:numId="{n}"><w:abstractNumId w:val="1"/><w:lvlOverride w:ilvl="0"><w:startOverride w:val="1"/></w:lvlOverride></w:num>' for n in range(2, 2 + max(1, lists))) + "</w:numbering>")
    relation = lambda name, kind, target, more="": f'<Relationship Id="{name}" Type="{kind}" Target="{escape(target)}"{more}/>'
    part = lambda name, kind: f'<Override PartName="{name}" ContentType="application/vnd.openxmlformats-{kind}+xml"/>'
    main = "officedocument.wordprocessingml"
    parts = {
        "[Content_Types].xml": f'{HEAD}<Types xmlns="{PACKAGE}/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
                               + part("/word/document.xml", f"{main}.document.main") + part("/word/styles.xml", f"{main}.styles") + part("/word/numbering.xml", f"{main}.numbering")
                               + part("/docProps/core.xml", "package.core-properties") + "</Types>",
        "_rels/.rels": f'{HEAD}<Relationships xmlns="{PACKAGE}/relationships">' + relation("r1", f"{OFFICE}/officeDocument", "word/document.xml")
                       + relation("r2", f"{PACKAGE}/relationships/metadata/core-properties", "docProps/core.xml") + "</Relationships>",
        "word/document.xml": f'{HEAD}<w:document {W}><w:body>{body or _paragraph("")}<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1304" w:right="1304" w:bottom="1304" w:left="1304" w:header="709" w:footer="709" w:gutter="0"/></w:sectPr></w:body></w:document>',
        "word/styles.xml": STYLES, "word/numbering.xml": numbering,
        "word/_rels/document.xml.rels": f'{HEAD}<Relationships xmlns="{PACKAGE}/relationships">' + relation("r1", f"{OFFICE}/styles", "styles.xml") + relation("r2", f"{OFFICE}/numbering", "numbering.xml")
                                        + "".join(relation(f"link{n}", f"{OFFICE}/hyperlink", address, ' TargetMode="External"') for n, address in enumerate(links, 1)) + "</Relationships>",
        "docProps/core.xml": f'{HEAD}<cp:coreProperties xmlns:cp="{PACKAGE}/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>{escape(title, False)}</dc:title></cp:coreProperties>'}
    with zipfile.ZipFile(where, "x", zipfile.ZIP_DEFLATED) as file:
        for name, inside in parts.items():
            file.writestr(name, inside.encode())


def free(where: Path) -> Path:
    """Nothing is overwritten: "Report", "Report (2)"."""
    return next(p for n in range(1, 1000) if not (p := where.with_stem(f"{where.stem} ({n})") if n > 1 else where).exists())


class Writing:
    """The part of the tools that writes documents."""

    async def do_write_document(self, name: str, text: str, folder: str = "", instead: bool = False, show: bool = True) -> dict:
        clean = name_for(re.sub(r"\.(?:docx?|odt|rtf|pdf|txt|md)$", "", name.strip(), flags=re.I))
        if len(text.split()) < 3:
            raise ValueError("there is no text in it. Give the whole text of the document")
        to = await self._into(folder or "documents")

        def write() -> Path:
            if instead and (earlier := self.written.get(clean.lower())) and earlier.exists():
                to_bin([earlier])  # says so if it is still open in Word
            where = free(to / f"{clean}.docx")
            docx(text, where, clean)
            return where
        where = await asyncio.to_thread(write)
        self.written[clean.lower()] = where
        other = f". There was a {clean}.docx already, so this one has a number: tell them" if where.stem != clean else ""
        words = f"written: {where}, with {len(text.split())} words{other}"
        self.did(f"wrote {where.name}", self._simply(f"{where.name} is in the Recycle Bin", to_bin, [where]))
        if not opens(where.suffix):
            return {"result": f"{words}. No app on this laptop opens Word files, so it isn't on the screen. Tell them where it is, and that Word on the web (office.com) and Google Docs open it for free"}
        if not show or self._out_of_the_way():
            return {"result": f"{words}. It isn't open, because they are working in another window now, and it would come up in front of that. Tell them where it is, and that you open it when they want"}
        try:
            seen = await self.do_open_file(str(where))
        except Exception as error:  # it is there, whatever became of the window
            print("document:", type(error).__name__, error)
            return {"result": f"{words}. It couldn't be opened, so tell them where it is"}
        return {**seen, "result": f"{words}, and opened. It is saved"}
