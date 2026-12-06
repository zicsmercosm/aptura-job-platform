"""Versioned candidate-facing notices. Changing the text means a new version (acknowledgements name the version and
the text's hash). These are trial texts for synthetic data, not legal advice and not a certified GDPR position."""
import hashlib

PRIVACY_NOTICE = {
    "version": "2026-12-trial-3",
    "title": "Privacy notice",
    "text": (
        "What we collect: your account details, profile and CV, assessment and interview answers, weekly availability, "
        "project work records and, if you are onboarded, identity and payment details.\n\n"
        "Why: to assess your fit for expert work, contact you about opportunities, onboard and contract you, plan "
        "project staffing and pay you. Aptura operations staff can see this information; other experts cannot.\n\n"
        "How AI is used: an AI model drafts your profile from your CV and suggests scores for written answers. You check "
        "your profile before it is used, an AI model never makes a decision, and identity documents are never sent to an "
        "AI model. See \"How we use AI\" for details.\n\n"
        "Automatic results: some assessments with fixed answers (for example multiple choice) are marked against an "
        "answer key, without AI. Where Aptura has set such an assessment to decide automatically, your pass or fail is "
        "recorded without a person reviewing it, and if you use up your attempts the application can close "
        "automatically. You are notified of the result. All other decisions are made by a person.\n\n"
        "Your rights and getting help: once signed in, open Support and choose \"My data (copy, correction or deletion)\" to ask for a copy of "
        "your data, a correction or deletion, or to ask a question. A person handles each request.\n\n"
        "How long we keep it: Aptura has not yet approved retention periods for this service. They will be added to "
        "this notice before real candidates use it. Until then nothing is deleted automatically, and you can ask for "
        "deletion at any time through Support. This trial uses synthetic data only.\n\n"
        "Acknowledging this notice records that you were informed; it is not consent to processing."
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
