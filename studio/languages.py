"""Languages available for generated titles, descriptions and captions."""

LANGUAGE_CHOICES = [
    ("en", "English"),
    ("hi", "Hindi (हिन्दी)"),
    ("ta", "Tamil (தமிழ்)"),
    ("te", "Telugu (తెలుగు)"),
    ("kn", "Kannada (ಕನ್ನಡ)"),
    ("ml", "Malayalam (മലയാളം)"),
    ("mr", "Marathi (मराठी)"),
    ("bn", "Bengali (বাংলা)"),
    ("gu", "Gujarati (ગુજરાતી)"),
    ("pa", "Punjabi (ਪੰਜਾਬੀ)"),
    ("ur", "Urdu (اردو)"),
    ("es", "Spanish (Español)"),
    ("pt", "Portuguese (Português)"),
    ("fr", "French (Français)"),
    ("de", "German (Deutsch)"),
    ("it", "Italian (Italiano)"),
    ("nl", "Dutch (Nederlands)"),
    ("ru", "Russian (Русский)"),
    ("ar", "Arabic (العربية)"),
    ("tr", "Turkish (Türkçe)"),
    ("id", "Indonesian (Bahasa Indonesia)"),
    ("vi", "Vietnamese (Tiếng Việt)"),
    ("th", "Thai (ไทย)"),
    ("ja", "Japanese (日本語)"),
    ("ko", "Korean (한국어)"),
    ("zh", "Chinese, Simplified (简体中文)"),
]

LANGUAGE_NAMES = {code: label.split(" (")[0] for code, label in LANGUAGE_CHOICES}


def language_name(code: str) -> str:
    return LANGUAGE_NAMES.get(code, code)
