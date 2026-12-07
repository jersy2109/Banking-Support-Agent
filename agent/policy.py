"""Answering policy questions from the retrieved documents, and saying so when they don't cover it."""

from . import config, llm, prompts, replies
from .rag import retriever

NOT_IN_DOCS = "NOT_IN_DOCS"


def default_retrieve(query):
    return retriever.retrieve(
        query,
        role=config.ROLE,
        top_k=config.RAG_TOP_K,
        score_threshold=config.RAG_SCORE_THRESHOLD,
    )


def default_generate(question, results, history):
    messages = [
        {"role": "system", "content": prompts.POLICY_SYSTEM},
        {"role": "user", "content": prompts.policy_user(question, results, history)},
    ]
    return llm.chat(messages, max_tokens=160, label="llm: policy answer")


def build_query(message, history):
    """A very short follow-up ("and for premier?") is searched together with the customer's previous question."""
    if len(message.split()) < 6:
        previous = [
            m["content"]
            for m in (history or [])
            if m.get("role") == "user" and not str(m.get("content", "")).startswith("[redacted")
        ]
        if previous:
            return previous[-1] + " " + message
    return message


def _sources(results):
    seen, sources = set(), []
    for result in results:
        key = (result["doc_id"], result["section"])
        if key in seen:
            continue
        seen.add(key)
        sources.append(
            {
                "doc_id": result["doc_id"],
                "title": result["title"],
                "section": result["section"],
                "version": result["version"],
                "score": round(result["score"], 3),
                "label": f"{result['title']} - {result['section']} (v{result['version']})",
            }
        )
        if len(sources) == 3:
            break
    return sources


def answer(message, history, retrieve, generate):
    """Returns {"response", "sources", "trace"}. The sources line is added by code, not by the model."""
    results = retrieve(build_query(message, history))
    trace = [f"retrieve: {len(results)} chunk(s)" + (f", top score {results[0]['score']:.3f}" if results else "")]

    if not results:
        return {"response": replies.NOT_FOUND, "sources": [], "trace": trace + ["policy: nothing relevant found"]}

    text = generate(message, results, history)
    if not text or NOT_IN_DOCS in text:
        return {"response": replies.NOT_FOUND, "sources": [], "trace": trace + ["policy: model found no answer in the excerpts"]}

    sources = _sources(results)
    response = text + "\n\nSources: " + "; ".join(source["label"] for source in sources)
    return {"response": response, "sources": sources, "trace": trace + ["policy: answered from documents"]}