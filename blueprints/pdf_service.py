import io
import os
import re
import html
from pathlib import Path

import markdown
from xhtml2pdf import pisa


_FONT_FAMILY = "InterPDF"
_FONT_BOLD_FAMILY = "InterPDF-Bold"
_REGISTERED = False


def _find_inter_font_dir():
    candidates = []

    env_dir = os.environ.get("PDF_INTER_FONT_DIR")
    if env_dir:
        candidates.append(Path(env_dir).expanduser())

    module_dir = Path(__file__).resolve().parent
    for parent in (module_dir, *module_dir.parents):
        candidates.append(parent / "static" / "inter-font")

    cwd = Path.cwd()
    for parent in (cwd, *cwd.parents):
        candidates.append(parent / "static" / "inter-font")

    seen = set()
    for candidate in candidates:
        try:
            resolved = candidate.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            if (resolved / "css2.css").is_file():
                return resolved
        except OSError:
            continue

    raise FileNotFoundError(
        "Inter fonts not found. Please ensure the Inter font files are present in the static/inter-font directory of the project. "
        "Expected location: heater/static/inter-font (css2.css)."
    )


def _register_inter_font():
    global _REGISTERED
    if _REGISTERED:
        return _FONT_FAMILY

    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    font_dir = _find_inter_font_dir()
    regular_path = font_dir / "inter-pdf-regular.ttf"
    bold_path = font_dir / "inter-pdf-bold.ttf"

    missing = [str(path) for path in (regular_path, bold_path) if not path.is_file()]
    if missing:
        raise FileNotFoundError(
            "PDF for Inter TTF fonts are missing. Please add the inter-pdf-regular.ttf and inter-pdf-bold.ttf files to the project's inter-font directory: "
            + ", ".join(missing)
        )

    registered = set(pdfmetrics.getRegisteredFontNames())
    if _FONT_FAMILY not in registered:
        pdfmetrics.registerFont(TTFont(_FONT_FAMILY, str(regular_path), validate=1))
    if _FONT_BOLD_FAMILY not in registered:
        pdfmetrics.registerFont(TTFont(_FONT_BOLD_FAMILY, str(bold_path), validate=1))

    pdfmetrics.registerFontFamily(
        _FONT_FAMILY,
        normal=_FONT_FAMILY,
        bold=_FONT_BOLD_FAMILY,
        italic=_FONT_FAMILY,
        boldItalic=_FONT_BOLD_FAMILY,
    )
    _REGISTERED = True
    return _FONT_FAMILY


def _build_pdf(html_content):
    font_name = _register_inter_font()
    styled_html = f"""<!DOCTYPE html>
    <html lang="und">
    <head>
      <meta charset="UTF-8">
      <meta http-equiv="Content-Type" content="text/html; charset=utf-8">
      <style>
        @page {{ size: A4; margin: 18mm; }}
        body {{
          font-family: '{font_name}';
          font-size: 10pt;
          line-height: 1.45;
          color: #333;
        }}
        h1 {{ color: #0f172a; }}
        h2 {{ color: #0f172a; margin-top: 16px; }}
        h3 {{ color: #334155; }}
        p, li, td, th, blockquote {{ word-wrap: break-word; }}
        pre {{
          background: #1e293b;
          color: #f8fafc;
          padding: 10px;
          white-space: pre-wrap;
          word-wrap: break-word;
          font-family: '{font_name}';
        }}
        code {{
          font-family: '{font_name}';
          background: #f1f5f9;
          color: #ef4444;
          padding: 2px 4px;
        }}
        pre code {{ background: transparent; color: inherit; }}
        table {{ width: 100%; border-collapse: collapse; }}
        th, td {{ border: 1px solid #cbd5e1; padding: 6px; }}
        th {{ background: #f1f5f9; }}
        strong, b {{ font-family: '{font_name}'; }}
      </style>
    </head>
    <body>{html_content}</body>
    </html>"""

    output = io.BytesIO()
    result = pisa.CreatePDF(
        io.BytesIO(styled_html.encode("utf-8")),
        dest=output,
        encoding="utf-8",
    )
    if result.err:
        raise RuntimeError(f"PDF could not be created ({result.err} error).")
    return output.getvalue()


def export_chat_pdf_buffer(chat_title, msgs):
    safe_title = html.escape(str(chat_title or "Chat"))
    html_content = (
        f"<h1 style='text-align:center; color:#0f172a;'>{safe_title}</h1><hr>"
    )

    for role, content in msgs:
        clean_content = re.sub(
            r"<think>.*?</think>", "", str(content or ""), flags=re.DOTALL
        )
        clean_content = re.sub(
            r"!\[.*?\]\(.*?\)",
            "<i>[System: Image Attachment]</i>",
            clean_content,
        )
        parsed_html = markdown.markdown(
            clean_content, extensions=["tables", "fenced_code"]
        )
        if role == "user":
            html_content += (
                "<div style='background-color:#e0f2fe; padding:12px; "
                "margin-bottom:12px; border-left:4px solid #38bdf8;'>"
                f"<b>User:</b><br>{parsed_html}</div>"
            )
        else:
            html_content += (
                "<div style='background-color:#f8fafc; padding:12px; "
                "margin-bottom:12px; border:1px solid #cbd5e1;'>"
                f"<b>Assistant:</b><br>{parsed_html}</div>"
            )

    return _build_pdf(html_content)


def create_document_pdf(markdown_content, output_filepath):
    html_body = markdown.markdown(
        str(markdown_content or ""), extensions=["tables", "fenced_code"]
    )
    pdf_bytes = _build_pdf(html_body)
    with open(output_filepath, "wb") as pdf_file:
        pdf_file.write(pdf_bytes)
