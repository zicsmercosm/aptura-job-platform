"""Versioned candidate-facing notices. Changing the text means a new version (acknowledgements name the version and
the text's hash). These are trial texts for synthetic data, not legal advice and not a certified GDPR position."""
import hashlib

PRIVACY_NOTICE = {
    "version": "2026-12-trial-1",
    "title": "Privacy notice",
    "text": (
        "Aptura uses the information you give us (your profile, CV, assessment answers, availability and work records) "
        "to assess your fit for expert work, contact you about opportunities, contract and pay you. Ops staff at Aptura "
        "can see this information. Identity documents are reviewed by a person and are never sent to an AI model. "
        "We keep application and assessment records for the retention periods described in docs/COMPLIANCE.md and you "
        "can ask us for a copy, a correction or deletion through Support. Acknowledging this notice records that you "
        "were informed; it is not consent to processing."
    ),
}

AI_PROCESSING_NOTICE = {
    "version": "2026-12-trial-1",
    "title": "How we use AI",
    "text": (
        "We use an AI model to (1) draft a structured profile from your CV, which you review and correct before it is "
        "used, (2) suggest scores for written assessment answers and written interview answers, which a person reviews "
        "before any decision, and (3) answer questions in the support assistant from your own records. AI never makes an "
        "acceptance, rejection or staffing decision on its own, and recorded interview audio is never analysed by AI. "
        "Uploaded work files, identity documents and banking details are not sent to AI models. During "
        "this trial the AI provider is OpenRouter, used only with synthetic data."
    ),
}

NOTICES = {"privacy_notice": PRIVACY_NOTICE, "ai_processing": AI_PROCESSING_NOTICE}


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def policy_text(policy: dict) -> str:
    parts = [f"Permitted tools: {policy['permitted_tools']}" if policy.get("permitted_tools") else "",
             f"Confidentiality and use of your work: {policy['confidentiality']}" if policy.get("confidentiality") else "",
             f"Adjustments and support: {policy['adjustments']}" if policy.get("adjustments") else ""]
    return "\n".join(p for p in parts if p)
