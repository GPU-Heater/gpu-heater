from blueprints.database import get_chat_options, get_setting

MIN_CONTEXT_LENGTH = 512
_context_limits = {}


def normalize_context_length(value):
    try:
        length = int(str(value).strip())
    except (TypeError, ValueError):
        return 0
    return max(length, MIN_CONTEXT_LENGTH) if length > 0 else 0


def get_model_context_limit(model):
    if not model:
        return 0
    if model in _context_limits:
        return _context_limits[model]
    try:
        from blueprints.utils import get_ollama_client
        info = get_ollama_client().show(model).modelinfo or {}
        limit = info.get(f"{info.get('general.architecture')}.context_length")
        if not limit:
            limit = next((value for key, value in info.items() if key.endswith(".context_length")), 0)
        limit = int(limit or 0)
    except Exception as exc:
        print(f"Model context limit unavailable: {exc}")
        return 0
    if limit > 0:
        _context_limits[model] = limit
    return limit


def clear_context_limit(model):
    _context_limits.pop(model, None)


def resolve_num_ctx(num_ctx):
    requested = normalize_context_length(get_setting("context_length")) or num_ctx
    limit = get_model_context_limit(get_setting("default_model"))
    return min(requested, limit) if limit else requested


def resolve_ai_options(options=None):
    resolved = get_chat_options()
    if isinstance(options, dict):
        for key in resolved:
            if key in options:
                value = options[key]
                resolved[key] = value is True or str(value).lower() == "true"
    return resolved


def build_ai_context(prompt, options=None):
    if not prompt or not str(prompt).strip():
        return ""

    active_options = resolve_ai_options(options)
    sections = []

    if active_options.get("useContext"):
        personal_context = get_setting("personal_context")
        if personal_context and personal_context.strip():
            sections.append("[Known User Context]\n" + personal_context.strip())

    if active_options.get("webSearch"):
        try:
            from blueprints.utils import search_duckduckgo
            results = search_duckduckgo(prompt)
            if results:
                sections.append("[Web Search Results]\n" + results)
        except Exception as exc:
            print(f"Optional web context unavailable: {exc}")

    if active_options.get("archiveSearch"):
        try:
            from blueprints.archive_search import search_archive
            answer, language = search_archive(prompt)
            if answer:
                sections.append(f"[External Archive Results | language: {language}]\n{answer}")
        except Exception as exc:
            print(f"Optional archive context unavailable: {exc}")

    if active_options.get("useKnowledgeBase"):
        try:
            from blueprints.knowledge_base import search_knowledge_base
            documents = search_knowledge_base(prompt)
            if documents:
                sections.append("[Profile Knowledge Base Results]\n" + documents)
        except Exception as exc:
            print(f"Optional knowledge-base context unavailable: {exc}")

    if active_options.get("useNews"):
        try:
            from blueprints.knowledge_base import search_news_entries
            from blueprints.rss_service import build_news_context
            news = build_news_context(search_news_entries(prompt), web_search=active_options.get("webSearch"))
            if news:
                sections.append("[RSS News Results]\n" + news)
        except Exception as exc:
            print(f"Optional news context unavailable: {exc}")

    if not sections:
        return ""

    return (
        "\n\n[Additional Context From Enabled Options]\n"
        + "\n\n".join(sections)
        + "\n\nUse this material as supporting context when relevant. Prioritize the user's actual request and do not claim unsupported facts."
    )


def build_ollama_options(options=None, num_predict=1024, num_ctx=8192, **overrides):
    active_options = resolve_ai_options(options)
    predict_tokens = -1 if active_options.get("unlimitedToken") else num_predict
    result = {"num_predict": predict_tokens, "num_ctx": resolve_num_ctx(num_ctx)}
    result.update(overrides)
    return result
