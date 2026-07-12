import pytest
from beekeeper.validation import clean_inspection,clean_name


def valid(): return {"inspection_date":"2026-07-12","eggs_seen":True,"brood_seen":False,"queen_seen":False,"queen_cells":False,"swarmed":False,"queenless":False,"actions":["added_super"],"notes":"Calm"}


def test_validation_and_booleans():
    assert clean_name("  Orchard  ")=="Orchard"
    assert clean_inspection(valid())["eggs_seen"] is True
    with pytest.raises(ValueError): clean_inspection(valid()|{"inspection_date":"2026-02-31"})
    with pytest.raises(ValueError): clean_inspection(valid()|{"actions":["unknown"]})
    with pytest.raises(ValueError): clean_inspection(valid()|{"eggs_seen":"true"})

