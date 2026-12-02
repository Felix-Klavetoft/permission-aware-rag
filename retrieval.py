def visible_chunks(chunks, user_groups):
    groups = set(user_groups)
    result = []
    for chunk in chunks:
        if groups & set(chunk.allowed_groups):
            result.append(chunk)
    return result


def search_chunks(chunks, query):
    needle = query.casefold()
    result = []
    for chunk in chunks:
        if needle in chunk.text.casefold():
            result.append(chunk)
    return result


def search_for_user(chunks, user_groups, query):
    visible = visible_chunks(chunks, user_groups)
    return search_chunks(visible, query)
