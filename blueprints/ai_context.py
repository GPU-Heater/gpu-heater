from blueprints.database import get_chat_options, get_setting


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
            from blueprints.knowledge_base import search_knowledge_base_entries
            from blueprints.rss_service import expand_knowledge_entries
            documents = expand_knowledge_entries(search_knowledge_base_entries(prompt))
            if documents:
                sections.append("[Profile Knowledge Base Results]\n" + documents)
        except Exception as exc:
            print(f"Optional knowledge-base context unavailable: {exc}")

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
    result = {"num_predict": predict_tokens, "num_ctx": num_ctx}
    result.update(overrides)
    return result
