"""Hojas de Excel «planas» para los reportes consolidados (16-dic-2026): una fila por cosa, una columna por dato, sin tablas anidadas ni celdas combinadas.

Cada hoja lleva la fila de títulos fija (y la primera columna fija) para que al bajar o moverse a un lado siempre se vea qué es cada dato, filtros en los títulos y anchos ya
puestos. Solo arma el libro (openpyxl): quién puede pedirlo, qué filas van y la auditoría los decide el router. Todo texto pasa después por `xlsafe.safe_workbook`
(`heavy.workbook_response` lo hace) para que Excel nunca ejecute un texto como fórmula.

Una columna es `(título, ancho, tipo)`; tipos: text | long | int | money | pct | date | datetime | yesno."""
from datetime import date, datetime
from typing import Iterable, List, Optional, Sequence

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from app.timeutil import to_local

FONT = "Calibri"
HEAD_FILL = PatternFill("solid", fgColor="1F3864")
HEAD_FONT = Font(name=FONT, bold=True, color="FFFFFF", size=11)
BODY_FONT = Font(name=FONT, size=11)
TITLE_FONT = Font(name=FONT, bold=True, size=14, color="1F3864")
LABEL_FONT = Font(name=FONT, bold=True, size=11)
BAND_FILL = PatternFill("solid", fgColor="F2F5FA")
THIN = Side(style="thin", color="D0D7E5")
CELL_BORDER = Border(bottom=THIN)

MAX_CELL = 32000          # Excel no admite más de 32.767 caracteres por celda
MAX_ROWS = 100_000        # tope de filas por hoja (Excel admite 1.048.576; este tope cuida la memoria del servidor)

FORMATS = {"int": "#,##0", "money": "#,##0", "pct": '0"%"', "date": "dd/mm/yyyy", "datetime": "dd/mm/yyyy hh:mm"}
ALIGN_TOP = Alignment(vertical="top")
ALIGN_WRAP = Alignment(vertical="top", wrap_text=True)
ALIGN_HEAD = Alignment(vertical="center", horizontal="center", wrap_text=True)


def local_dt(value: Optional[datetime]) -> Optional[datetime]:
    """Una fecha y hora guardada en UTC, a la hora de Colombia y sin zona (Excel no admite zonas)."""
    if value is None:
        return None
    return to_local(value).replace(tzinfo=None)


def yes_no(value) -> str:
    return "Sí" if value else "No"


def clip(value):
    """Texto que cabe en una celda de Excel (los demás tipos pasan igual)."""
    if isinstance(value, str) and len(value) > MAX_CELL:
        return value[:MAX_CELL - 1] + "…"
    return value


def add_table(wb: Workbook, title: str, columns: Sequence[tuple], rows: Iterable[Sequence], *, freeze_cols: int = 1, first: bool = False) -> int:
    """Agrega la hoja `title` con sus títulos y filas. Devuelve cuántas filas de datos escribió (con tope `MAX_ROWS`)."""
    ws = wb.active if first else wb.create_sheet()
    ws.title = title[:31]
    ws.sheet_view.showGridLines = True
    ws.append([c[0] for c in columns])
    for idx, (head, width, _kind) in enumerate(columns, start=1):
        cell = ws.cell(row=1, column=idx)
        cell.fill, cell.font, cell.alignment = HEAD_FILL, HEAD_FONT, ALIGN_HEAD
        ws.column_dimensions[get_column_letter(idx)].width = width
    ws.row_dimensions[1].height = 34
    kinds = [c[2] for c in columns]
    n = 0
    for n, row in enumerate(rows, start=1):
        if n > MAX_ROWS:
            n = MAX_ROWS
            break
        values = [clip(v) for v in row]
        if len(values) < len(columns):
            values += [None] * (len(columns) - len(values))
        ws.append(values[:len(columns)])
        r = ws.max_row
        band = BAND_FILL if n % 2 == 0 else None
        for idx, kind in enumerate(kinds, start=1):
            cell = ws.cell(row=r, column=idx)
            cell.font, cell.border = BODY_FONT, CELL_BORDER
            cell.alignment = ALIGN_WRAP if kind == "long" else ALIGN_TOP
            if kind in FORMATS:
                cell.number_format = FORMATS[kind]
            if band is not None:
                cell.fill = band
    ws.freeze_panes = ws.cell(row=2, column=freeze_cols + 1)          # fila de títulos y primeras columnas siempre a la vista
    if columns:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(columns))}{max(ws.max_row, 2)}"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = "1:1"
    return n if n <= MAX_ROWS else MAX_ROWS


def add_summary(wb: Workbook, title: str, heading: str, facts: List[tuple], notes: Sequence[str] = ()) -> None:
    """Hoja «Resumen»: qué reporte es, quién lo bajó, con qué filtros y cuántas filas trae. `facts` = [(rótulo, valor)]."""
    ws = wb.create_sheet(title[:31])
    ws.column_dimensions["A"].width = 30
    ws.column_dimensions["B"].width = 80
    ws["A1"] = heading
    ws["A1"].font = TITLE_FONT
    r = 3
    for label, value in facts:
        ws.cell(row=r, column=1, value=label).font = LABEL_FONT
        cell = ws.cell(row=r, column=2, value=clip(value))
        cell.font, cell.alignment = BODY_FONT, ALIGN_WRAP
        if isinstance(value, (date, datetime)):
            cell.number_format = FORMATS["datetime" if isinstance(value, datetime) else "date"]
            cell.alignment = Alignment(horizontal="left", vertical="top")
        r += 1
    if notes:
        r += 1
        ws.cell(row=r, column=1, value="Cómo leerlo").font = LABEL_FONT
        for line in notes:
            r += 1
            c = ws.cell(row=r, column=2, value=line)
            c.font, c.alignment = BODY_FONT, ALIGN_WRAP          # sin celdas combinadas: la nota va en la columna ancha
