"""Dori nomini solishtirish uchun kalit: turli dorixonalardagi bir xil dorini bir-biriga moslash."""
import re

from .safety import normalize

_UNIT_GLUE = re.compile(r"(\d)\s+(mg|ml|g|mkg|mcg|iu|%)")
_NOT_WORD = re.compile(r"[^\w\s%.]")


def drug_key(name):
    """'Paratsetamol 500 mg' == 'PARATSETAMOL  500mg.' — kichik harf, apostrof/belgilarsiz, bo'shliqlari birlashtirilgan."""
    t = normalize(name or "")
    t = _UNIT_GLUE.sub(r"\1\2", t)
    t = _NOT_WORD.sub(" ", t.replace("'", ""))
    return re.sub(r"\s+", " ", t).strip(" .")
