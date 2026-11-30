import os
import re
from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel

app = FastAPI(title="HerFunds Voice Assistant")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

TEMPLATE_PATH = Path(__file__).resolve().parent / "templates" / "index.html"


class VoiceRequest(BaseModel):
    transcript: str
    confidence: float = 0.9
    noisy: bool = False


def extract_rupee_amount(text: str) -> int | None:
    cleaned = text.replace(",", "")
    match = re.search(r"(?:rs\.?|inr|₹|rupaye|rupee)?\s*(\d{3,7})", cleaned, re.IGNORECASE)
    if match:
        return int(match.group(1))
    if "10k" in text.lower() or "das hazar" in text.lower() or "ten thousand" in text.lower():
        return 10000
    return None


@app.get("/health")
def health():
    has_llm_key = bool(os.getenv("GEMINI_API_KEY") or os.getenv("OPENAI_API_KEY"))
    return {
        "status": "ok",
        "mode": "llm_optional_enabled" if has_llm_key else "offline_rule_engine_no_key_needed",
        "key_status": "API key set" if has_llm_key else "key not set (running safe offline rule engine)",
    }


@app.post("/api/analyze")
def analyze_voice(req: VoiceRequest):
    text = (req.transcript or "").strip()

    if req.noisy or len(text) < 4 or req.confidence < 0.55:
        prompt_msg = (
            "Too much background noise or speech was unclear. Please repeat in a quieter spot, "
            "edit the transcript, or tap a quick sample."
        )
        return {
            "intent": "clarification_needed",
            "risk_badge": "CLARIFY",
            "spoken_reply": (
                "Aawaz thodi unclear thi. Kripya dobara boliye ya neeche sample button dabaiye—main bina clear sune safe nahi kahunga."
            ),
            "display_message": prompt_msg,
            "red_flags": ["Low speech confidence or background noise", "Critical details not verified"],
            "otp_warning": "Never share your UPI PIN, ATM PIN, or OTP with anyone.",
            "next_steps": [
                "Speak clearly in a quieter place or tap a quick test scenario",
                "Check official apps directly instead of unknown SMS links",
            ],
            "budget_split": None,
        }

    lower = text.lower()
    scam_keywords = [
        "bijli", "electricity", "bill", "kat jayegi", "cut off", "disconnect",
        "link", "upi", "pin", "otp", "kyc", "lottery", "refund", "urgent", "aaj raat"
    ]
    scam_hits = [k for k in scam_keywords if k in lower]

    budget_keywords = ["bachaun", "budget", "save", "saving", "sip", "kharcha", "mahine", "salary", "income"]
    budget_hits = [k for k in budget_keywords if k in lower]

    if scam_hits:
        has_urgency = any(w in lower for w in ["aaj raat", "tonight", "urgent", "immediately", "turant", "kat jayegi"])
        has_link_or_pay = any(w in lower for w in ["link", "upi", "pay", "pin", "otp"])
        badge = "HIGH RISK" if (has_urgency and has_link_or_pay) or len(scam_hits) >= 2 else "CAUTION"

        red_flags = []
        if has_urgency:
            red_flags.append("Urgent disconnection or deadline pressure ('aaj raat' / immediate action)")
        if "link" in lower or "upi" in lower:
            red_flags.append("Request to pay via an SMS link or urgent UPI demand")
        if "pin" in lower or "otp" in lower:
            red_flags.append("Mention of PIN or OTP—legitimate utilities never ask for your PIN/OTP to receive or clear a bill")
        if not red_flags:
            red_flags.append("Matches common utility bill / payment alert scam patterns")

        spoken = (
            "Yeh message suspicious lag raha hai kyunki ismein turant nuksan ya payment ka dabav hai. "
            "Link mat kholiye aur apna UPI PIN ya OTP kisi ko mat batayiye. Apni official electricity ya utility app se bill check kijiye."
        )
        return {
            "intent": "scam_check",
            "risk_badge": badge,
            "spoken_reply": spoken,
            "display_message": spoken,
            "red_flags": red_flags[:3],
            "otp_warning": "Do Not Share OTP / UPI PIN — Official departments never ask for your PIN to stop disconnection.",
            "next_steps": [
                "Do not click links inside SMS/WhatsApp messages",
                "Open your official state electricity board app or website directly to verify your consumer number",
                "If unsure, verify with a trusted family member before paying",
            ],
            "budget_split": None,
        }

    if budget_hits or extract_rupee_amount(text) is not None:
        total = extract_rupee_amount(text) or 10000
        needs = round(total * 0.50)
        savings = round(total * 0.30)
        sip_learning = round(total * 0.20)
        spoken = (
            f"Agar aapka monthly budget {total} rupaye hai, toh simple plan yeh ho sakta hai: "
            f"{needs} rupaye zaroori kharchon ke liye, {savings} rupaye emergency savings ke liye, "
            f"aur {sip_learning} rupaye beginner SIP ya aage badhne ke learning buffer ke liye."
        )
        return {
            "intent": "budget_split",
            "risk_badge": "BUDGET PLAN",
            "spoken_reply": spoken,
            "display_message": spoken,
            "red_flags": ["Keep an emergency buffer before locking money away", "Avoid unverified 'double money' schemes"],
            "otp_warning": "Keep banking OTPs and PINs strictly private when setting up savings or SIPs.",
            "next_steps": [
                f"Set aside ₹{savings} in a safe savings/emergency buffer first",
                f"Start small with ₹{sip_learning} toward learning or a regulated beginner SIP after emergency basics",
                "Review expenses weekly so needs stay realistic",
            ],
            "budget_split": {
                "total": total,
                "needs_pct": 50,
                "needs_amt": needs,
                "savings_pct": 30,
                "savings_amt": savings,
                "sip_pct": 20,
                "sip_amt": sip_learning,
            },
        }

    spoken = (
        "Maine aapki baat suni. Aap bijli bill ya payment SMS check karwa sakte hain, "
        "ya pooch sakte hain ki monthly income mein se kitna bachana chahiye."
    )
    return {
        "intent": "general_guidance",
        "risk_badge": "CAUTION",
        "spoken_reply": spoken,
        "display_message": spoken,
        "red_flags": ["Could not confirm bill urgency or exact monthly amount"],
        "otp_warning": "Never share your OTP or UPI PIN.",
        "next_steps": [
            "Read the SMS text aloud or tap a sample scenario below",
            "Ask a follow-up like 'Is mahine 10,000 mein se kitna bachaun?'",
        ],
        "budget_split": None,
    }


@app.get("/", response_class=FileResponse)
def home():
    return FileResponse(TEMPLATE_PATH)