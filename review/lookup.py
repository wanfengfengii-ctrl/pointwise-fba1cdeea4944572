from review.archive import encode_folio, get_sealed_folio


def read(db, round_id, folio_id):
    original = get_sealed_folio(db, round_id, folio_id)
    return encode_folio(original) if original is not None else None
