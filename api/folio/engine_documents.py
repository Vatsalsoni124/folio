from __future__ import annotations

import html
import io
import os
import re
import shutil
import subprocess
import unicodedata
from pathlib import PurePath
from threading import Lock
from zipfile import BadZipFile, ZipFile


MAX_UPLOAD = 8 * 1024 * 1024
MAX_TEXT = 100_000
MAX_PAGES = 20
PDF_LOCK = Lock()

HEADINGS = {
    'summary': {'summary', 'profile', 'professional summary', 'career summary', 'objective', 'about me'},
    'experience': {'experience', 'work experience', 'professional experience', 'employment', 'work history', 'relevant experience'},
    'education': {'education', 'academic background', 'academic qualifications'},
    'skills': {'skills', 'technical skills', 'core competencies', 'competencies', 'tools and technologies', 'expertise'},
    'projects': {'projects', 'selected projects', 'personal projects', 'portfolio', 'research experience'},
    'certifications': {'certifications', 'certificates', 'licenses', 'licences', 'credentials', 'certifications and licenses'},
    'additional': {'additional information', 'languages', 'awards', 'publications', 'volunteering', 'interests', 'professional development'},
}
HEADING_LOOKUP = {term: key for key, terms in HEADINGS.items() for term in terms}


def section_heading(line: str) -> str | None:
    return HEADING_LOOKUP.get(line.strip().rstrip(':').casefold())


def parse_text(text: str) -> dict:
    text = unicodedata.normalize('NFC', text).replace('\r\n', '\n').replace('\r', '\n')
    text = ''.join(char for char in text if char in '\n\t\u200c\u200d' or unicodedata.category(char) not in {'Cc', 'Cf'})
    text = '\n'.join(line.rstrip() for line in text.split('\n')).strip()
    if not re.search(r'\w', text):
        raise ValueError('The resume contains no readable text.')
    if len(text) > MAX_TEXT:
        raise ValueError('Resume text exceeds the 100,000 character limit.')
    sections: list[dict] = [{'name': 'header', 'lines': []}]
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        heading = section_heading(line)
        if heading:
            sections.append({'name': heading, 'lines': []})
        else:
            sections[-1]['lines'].append(line)
    warnings = []
    if len(sections) == 1:
        warnings.append('No standard resume section headings were recognized.')
    if '\ufffd' in text or re.search(r'\(cid:\d+\)', text):
        warnings.append('Some characters did not survive text extraction. Review the ATS X-Ray.')
    return {'text': text, 'sections': [section for section in sections if section['lines']],
            'warnings': warnings, 'page_count': 1, 'source': 'text', 'ocr': False}


def _ocr(page) -> str:
    executable = shutil.which(os.environ.get('FOLIO_TESSERACT_CMD') or os.environ.get('TESSERACT_CMD') or 'tesseract')
    tessdata = os.environ.get('TESSDATA_PREFIX')
    if not executable and not tessdata:
        return ''
    scale = min(2.5, 2000 / max(page.rect.width, page.rect.height, 1))
    from pymupdf import Matrix, open as open_document

    pixmap = page.get_pixmap(matrix=Matrix(scale, scale), alpha=False)
    language = os.environ.get('FOLIO_OCR_LANG', 'eng')
    if executable:
        try:
            result = subprocess.run(
                [executable, 'stdin', 'stdout', '-l', language, '--psm', '3'],
                input=pixmap.tobytes('png'), capture_output=True, timeout=12, check=True,
            )
            if text := result.stdout.decode('utf-8', errors='replace').strip():
                return text
        except (OSError, subprocess.SubprocessError):
            pass
    if tessdata:
        try:
            data = pixmap.pdfocr_tobytes(language=language, tessdata=tessdata)
            with open_document(stream=data, filetype='pdf') as recognized:
                return recognized[0].get_text('text', sort=True).strip()
        except (OSError, RuntimeError, ValueError):
            pass
    return ''


def _pdf(data: bytes) -> tuple[str, int, list[str], bool]:
    import pymupdf

    warnings = []
    pages = []
    used_ocr = False
    scanned_count = 0
    with pymupdf.open(stream=data, filetype='pdf') as document:
        if not document.is_pdf or document.needs_pass:
            raise ValueError('Upload an unlocked PDF resume.')
        if not 1 <= document.page_count <= MAX_PAGES:
            raise ValueError(f'Upload a PDF with between 1 and {MAX_PAGES} pages.')
        for number, page in enumerate(document, 1):
            native = page.get_text('text')
            text = page.get_text('text', sort=True)
            blocks = [b for b in page.get_text('blocks') if b[6] == 0 and b[4].strip()][:80]
            if any(
                right[0] - left[2] > 18 and min(left[3], right[3]) - max(left[1], right[1]) > 14
                and min(left[2] - left[0], right[2] - right[0]) > 60
                for left in blocks for right in blocks
            ):
                warnings.append(f'Page {number} may have parallel columns. Check the extracted reading order.')
            elif ' '.join(native.split()) != ' '.join(text.split()):
                warnings.append(f'Page {number} required reading-order reconstruction. Review the ATS X-Ray.')
            if not re.search(r'\w', text) or (len(re.findall(r'\w', text)) < 30 and page.get_images()):
                scanned_count += 1
                recovered = _ocr(page) if scanned_count <= 4 else ''
                if len(re.findall(r'\w', recovered)) > len(re.findall(r'\w', text)):
                    text = recovered
                    used_ocr = True
                    warnings.append(f'Page {number} used optical character recognition. Verify spelling and layout.')
                elif not text.strip():
                    warnings.append(f'Page {number} has no readable text. OCR was unavailable or unsuccessful.')
            pages.append(text)
            if sum(map(len, pages)) > MAX_TEXT:
                raise ValueError('Resume text exceeds the 100,000 character limit.')
        if not any(re.search(r'\w', page) for page in pages):
            raise ValueError('No readable PDF text was found. Upload a text-based PDF or a DOCX, or enable Tesseract OCR.')
        return '\n\n'.join(pages), document.page_count, warnings, used_ocr


def _check_docx(data: bytes) -> None:
    with ZipFile(io.BytesIO(data)) as archive:
        members = archive.infolist()
        names = {item.filename for item in members}
        if len(members) > 256 or len(names) != len(members) or sum(item.file_size for item in members) > 32 * 1024 * 1024:
            raise ValueError('The DOCX archive exceeds the document expansion limits.')
        if not {'[Content_Types].xml', '_rels/.rels', 'word/document.xml'} <= names:
            raise ValueError('The uploaded archive is not a Word document.')
        if any(item.flag_bits & 1 or item.filename.lower().endswith('vbaproject.bin') for item in members):
            raise ValueError('Upload an unlocked Word document without macros.')
        if any(name.startswith(('word/embeddings/', 'word/activeX/')) for name in names):
            raise ValueError('Upload a Word document without embedded objects.')


def _docx(data: bytes) -> tuple[str, int, list[str], bool]:
    _check_docx(data)
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    document = Document(io.BytesIO(data))
    warnings = []
    parts: list[str] = []
    for item in document.iter_inner_content():
        if isinstance(item, Paragraph):
            paragraph_properties = item._p.pPr
            is_list = item.style.name.lower().startswith("list") or bool(paragraph_properties is not None and paragraph_properties.numPr is not None)
            parts.append(f"• {item.text}" if is_list and item.text.strip() else item.text)
        elif isinstance(item, Table):
            warnings.append('A Word table was flattened in row order. Verify cells appear in the expected sequence.')
            seen = set()
            for row in item.rows:
                for cell in row.cells:
                    if cell._tc not in seen:
                        parts.append(cell.text)
                        seen.add(cell._tc)
    if document.element.xpath('.//w:txbxContent'):
        warnings.append('Word text boxes may be missing from the extracted text.')
    if any(paragraph.text.strip() for section in document.sections for part in (section.header, section.footer)
           for paragraph in part.paragraphs):
        warnings.append('Header or footer text may not be read by an ATS. Place essential details in the document body.')
    if any(column.get('{http://schemas.openxmlformats.org/wordprocessingml/2006/main}num', '1') != '1'
           for column in document.element.xpath('.//w:cols')):
        warnings.append('The Word document declares multiple columns. Verify the extracted reading order.')
    return '\n'.join(parts), max(1, 1 + len(document.element.xpath('.//w:br[@w:type="page"]'))), warnings, False


def parse_document(data: bytes, filename: str) -> dict:
    if not data or len(data) > MAX_UPLOAD:
        raise ValueError('Choose a non-empty resume of 8 MB or less.')
    suffix = PurePath(filename).suffix.lower()
    try:
        if suffix == '.pdf' and data.startswith(b'%PDF-'):
            with PDF_LOCK:
                text, count, warnings, ocr = _pdf(data)
        elif suffix == '.docx' and data.startswith(b'PK\x03\x04'):
            text, count, warnings, ocr = _docx(data)
        else:
            raise ValueError('The file signature does not match a PDF or DOCX resume.')
        parsed = parse_text(text)
    except ValueError:
        raise
    except (RuntimeError, OSError, KeyError, IndexError, BadZipFile, TypeError, SyntaxError) as exc:
        raise ValueError('The document could not be read. Export a fresh PDF or DOCX and try again.') from exc
    return {**parsed, 'page_count': count, 'page_count_is_estimate': suffix == '.docx', 'source': suffix[1:], 'ocr': ocr,
            'warnings': list(dict.fromkeys([*warnings, *parsed['warnings']]))}


def _export_pdf(text: str) -> bytes:
    import pymupdf

    elements = []
    for index, line in enumerate(text.splitlines()):
        tag = 'h1' if index == 0 and len(line) <= 95 else 'h2' if section_heading(line) else 'p'
        elements.append(f'<{tag}>{html.escape(line) if line else "&nbsp;"}</{tag}>')
    story = pymupdf.Story(
        html=''.join(elements),
        user_css='body{font-family:sans-serif;font-size:10.75pt;color:#202020;line-height:1.24;} '
                 'h1{font-size:19pt;margin:0 0 9pt;} h2{font-size:12pt;margin:8pt 0 3pt;} p{margin:0 0 3pt;}',
    )
    media = pymupdf.paper_rect('letter')
    content = pymupdf.Rect(52, 47, media.width - 52, media.height - 47)
    with io.BytesIO() as stream:
        writer = pymupdf.DocumentWriter(stream)
        more = True
        pages = 0
        while more and pages < MAX_PAGES:
            device = writer.begin_page(media)
            more, _ = story.place(content)
            story.draw(device)
            writer.end_page()
            pages += 1
        writer.close()
        if more:
            raise ValueError(f'The exported resume exceeds {MAX_PAGES} pages.')
        return stream.getvalue()


def _export_docx(text: str) -> bytes:
    from docx import Document
    from docx.shared import Inches, Pt, RGBColor

    document = Document()
    section = document.sections[0]
    section.left_margin = section.right_margin = Inches(0.75)
    section.top_margin = section.bottom_margin = Inches(0.65)
    normal = document.styles['Normal']
    normal.font.name = 'Calibri'
    normal.font.size = Pt(11)
    normal.paragraph_format.space_after = Pt(3)
    for style_name, size in [('Title', 19), ('Heading 1', 12)]:
        style = document.styles[style_name]
        style.font.name = 'Calibri'
        style.font.size = Pt(size)
        style.font.color.rgb = RGBColor(32, 32, 32)
    for index, line in enumerate(text.splitlines()):
        style = 'Title' if index == 0 and len(line) <= 95 else 'Heading 1' if section_heading(line) else 'Normal'
        document.add_paragraph(line.strip(), style=style)
    with io.BytesIO() as stream:
        document.save(stream)
        return stream.getvalue()


def export_resume(text: str, format: str) -> bytes:
    formatted = parse_text(text)['text']
    if format == 'pdf':
        # MuPDF calls must be serialized when the API serves concurrent exports in one process.
        with PDF_LOCK:
            return _export_pdf(formatted)
    if format == 'docx':
        return _export_docx(formatted)
    raise ValueError('Choose PDF or DOCX export.')
