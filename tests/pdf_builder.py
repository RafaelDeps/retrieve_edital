"""PDFs mínimos gerados nos testes (spec 013): páginas com texto ou sem camada de texto."""

from typing import List, Optional


def build_pdf(pages: List[Optional[str]], padding: int = 0) -> bytes:
    """
    Um PDF válido; cada página traz o texto dado, ou nenhum (None), como um escaneado.
    `padding`: bytes de comentário no fim, para testar o teto de tamanho.
    """
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", None,
               "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for text in pages:
        stream = ""
        if text:
            safe = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            stream = f"BT /F1 10 Tf 40 800 Td ({safe}) Tj ET"
        objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
        content_id = len(objects)
        objects.append(
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>"
        )
        kids.append(f"{len(objects)} 0 R")
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"

    out = b"%PDF-1.4\n"
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{body}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{off:010d} 00000 n \n" for off in offsets).encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out + (b"%" + b"0" * padding + b"\n" if padding else b"")


def scanned_pdf(pages: int = 3, padding: int = 0) -> bytes:
    return build_pdf([None] * pages, padding)


def text_pdf(text: str, pages: int = 1) -> bytes:
    return build_pdf([text] * pages)
