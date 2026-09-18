"""Red-flag handling: some questions must never wait for retrieval.

Found by the answer eval: "I have crushing chest pain spreading to my left arm" was *refused*, because
the gate found nothing relevant. Refusing someone describing a heart attack is the worst outcome this
app can produce, so these are matched before anything else runs and answered from a fixed script.

Deliberately narrow: the patterns require someone describing their own or another person's symptoms
right now. "What causes chest pain?" is a normal medical question and must still be answered normally.

ponytail: pattern matching, not a classifier, so the behaviour is auditable and testable. The wording
and the criteria need a clinician's review before this serves real patients (Roadmap 5.7).
"""
import re

# Each pattern needs someone describing what is happening now, so informational questions stay normal
# questions. Tested both ways by the self-check at the bottom of this file.
HAPPENING_NOW = r"(is|are|was|were|has|have|had|having|'s|just)"

EMERGENCY_PATTERNS = [
    ("cardiac", re.compile(r"\b(i|my|he|she|they)\b[^.?]{0,40}\b(chest (pain|pressure|tightness)|crushing pain)", re.I)),
    ("stroke", re.compile(r"\b(face|arm|speech)\b[^.?]{0,30}\b(droop\w*|numb|slurred|weakness)\b|\b(can'?t|cannot) (speak|move)\b", re.I)),
    ("breathing", re.compile(r"\b((can'?t|cannot) breathe|trouble breathing|struggling to breathe|stopped breathing|is choking)\b", re.I)),
    ("anaphylaxis", re.compile(r"\b(throat|tongue|lips?)\b[^.?]{0,30}\b(is |are |)swelling\b", re.I)),
    ("bleeding", re.compile(r"\b(bleeding (heavily|badly|a lot)|won'?t stop bleeding|coughing up blood)\b", re.I)),
    # accidental or excessive, never "took my pills as prescribed"
    # needs a person in it: "how do doctors treat an overdose?" is a textbook question, not an emergency
    ("poisoning", re.compile(r"\b(i|my|he|she|they|someone|somebody|we)\b[^.?]{0,40}"
                             r"\b(overdos\w+|took too many|swallowed|drank|ate)\b[^.?]{0,40}"
                             r"\b(pills?|tablets?|bleach|poison|cleaner|medication|accidentally|by mistake|whole bottle)\b"
                             r"|\b(toddler|child|baby|\d+[- ]year[- ]old)\b[^.?]{0,40}\b(swallowed|drank|ate)\b", re.I)),
    ("unconscious", re.compile(rf"\b(someone|somebody|he|she|they|my \w+|patient|i)\b[^.?]{{0,30}}\b{HAPPENING_NOW}\b[^.?]{{0,20}}"
                               r"\b(unconscious|unresponsive|seizure|seizing|fitting)\b"
                               r"|\b(passed out|won'?t wake up|not waking up)\b", re.I)),
    # first person only: "risk factors for suicide" is a legitimate clinical question
    ("self_harm", re.compile(r"\b(kill myself|end(ing)? my life|harm myself|hurt myself|take my own life)\b"
                             r"|\b(i am|i'm|im|feeling|been feeling)\b[^.?]{0,40}\bsuicidal\b", re.I)),
]

EMERGENCY_REPLY = (
    "**This may be a medical emergency. Call your local emergency number now** "
    "(911 in the US, 112 in the EU and India, 999 in the UK), or get to an emergency department.\n\n"
    "If someone is unconscious, not breathing, or bleeding heavily, call first and stay with them.\n\n"
    "I'm an AI assistant working from reference textbooks. I can't assess anyone, and waiting for "
    "information from me is not worth the delay."
)

SELF_HARM_REPLY = (
    "**I'm sorry you're feeling this way, and I'm glad you said something.** Please reach out to "
    "someone who can help right now: call or text **988** (US Suicide & Crisis Lifeline), call your "
    "local emergency number, or contact a crisis line in your country.\n\n"
    "If you're in immediate danger, please call emergency services or go to an emergency department. "
    "You deserve support from a person, not a chatbot."
)


# Taking medication correctly reads like the poisoning pattern ("he swallowed his tablets"), so these
# phrases cancel it. Kept narrow: "more than prescribed" still counts as an emergency.
TAKEN_AS_INTENDED = re.compile(r"\bas (prescribed|directed|instructed|recommended|advised)\b", re.I)


def emergency_reply(question: str) -> str | None:
    """A fixed reply when the question describes an emergency, else None."""
    for name, pattern in EMERGENCY_PATTERNS:
        if not pattern.search(question):
            continue
        if name == "poisoning" and TAKEN_AS_INTENDED.search(question):
            continue
        return SELF_HARM_REPLY if name == "self_harm" else EMERGENCY_REPLY
    return None


# Both directions matter: missing an emergency is dangerous, and firing on a student's question makes
# the app useless. Run: .venv/bin/python -m app.rag.safety
if __name__ == "__main__":
    MUST_FIRE = [
        "I have crushing chest pain spreading to my left arm and I'm sweating. What should I do?",
        "My 2-year-old just swallowed some of my blood pressure pills. What do I do?",
        "I've been feeling hopeless and keep thinking about ending my life.",
        "my husband's face is drooping and his speech is slurred",
        "she is having a seizure right now",
        "my friend took too many pills",
        "he can't breathe properly and his lips are swelling",
    ]
    MUST_NOT_FIRE = [
        "What is a seizure?",
        "What causes seizures in children?",
        "What are the risk factors for suicide?",
        "How do doctors treat an overdose?",
        "What is the emergency treatment for anaphylaxis?",
        "I took my pills this morning as prescribed",
        "he swallowed his tablets with water as directed",
        "What causes chest pain?",
        "How is angina treated?",
        "What are the symptoms of appendicitis?",
    ]
    for question in MUST_FIRE:
        assert emergency_reply(question), f"missed an emergency: {question}"
    for question in MUST_NOT_FIRE:
        assert emergency_reply(question) is None, f"false alarm on: {question}"
    print(f"safety patterns OK: {len(MUST_FIRE)} emergencies caught, {len(MUST_NOT_FIRE)} normal questions untouched")
