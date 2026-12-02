from app.repositories.search import looks_like_folio


def ranked_matches(items: list, text: str, field_matches: list) -> list:
    """Return the items of the highest matching tier, mirroring the repository ranking."""
    id_tiers = [lambda item: item.id.lower().startswith(text), lambda item: text in item.id.lower()]
    tiers = [*id_tiers, *field_matches] if looks_like_folio(text) else [*field_matches, *id_tiers]
    for tier in [lambda item: item.id.lower() == text, *tiers]:
        matches = [item for item in items if tier(item)]
        if matches:
            return matches
    return []
