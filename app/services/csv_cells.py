"""Cells of a CSV file that somebody opens in a spreadsheet."""


def plain_cell(text: str) -> str:
    """Spreadsheets run a cell that starts like a formula. An apostrophe in front makes it text."""
    return f"'{text}" if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text
