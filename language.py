"""
Indonesian language processing for ARIA (Phase 5B).

Modular, zero-dependency (stdlib only) Indonesian language support:

- language detection (Indonesian / English / mixed)
- informal / typo / abbreviation normalization
- language-aware system instruction block (owner language policy)
- natural Indonesian response generation guidance
- terminology preservation (product names, codes, API, identifiers)
- response quality validation

This module does NOT translate output automatically. It shapes the system
instruction so the model generates directly in Bahasa Indonesia, and it
persents the owner's language preference as a durable memory preference.
"""

from __future__ import annotations

import re
from typing import Optional, List, Dict, Any

# ---- Owner Language Policy -------------------------------------------------

OWNER_NAME = "Pak Pur"
DEFAULT_LANGUAGE = "id"          # Bahasa Indonesia
SUPPORTED_LANGUAGES = ("id", "en")

# Explicit language-change request markers (Indonesian + English)
_LANG_CHANGE_ID = (
    "bahasa indonesia", "bahasa inggris", "pakai bahasa", "gunakan bahasa",
    "berbicara bahasa", "berkomunikasi bahasa", "balik lagi pakai bahasa",
    "kembali ke bahasa", "ganti bahasa", "ubah bahasa", "switch bahasa",
)
_LANG_CHANGE_EN = (
    "in english", "in indonesian", "speak english", "speak indonesian",
    "use english", "use indonesian", "reply in english", "reply in indonesian",
    "explain in english", "explain in indonesian",
    "switch to english", "switch to indonesian", "change language",
)


def detect_language(text: str) -> str:
    """Detect the language of *text*.

    Returns "id" (Indonesian), "en" (English), or "mixed".
    Empty input defaults to "id" per the owner language policy.
    Heuristic, keyword-based: no external library required.
    """
    if not text or not text.strip():
        return DEFAULT_LANGUAGE
    t = text.lower()
    tokens = set(re.findall(r"[a-zA-Z]+(?:'[a-zA-Z]+)?", t))
    if not tokens:
        return DEFAULT_LANGUAGE
    total = len(tokens)

    id_markers = {
        "yang", "dan", "atau", "dengan", "untuk", "ke", "dari", "di", "pada",
        "ada", "tidak", "bukan", "jangan", "harus", "boleh", "dapat", "sudah",
        "belum", "akan", "telah", "sedang", "sama", "lebih", "kurang", "paling",
        "ini", "itu", "sini", "sana", "mana", "apa", "siapa", "bagaimana",
        "mengapa", "kenapa", "kapan", "dimana", "berapa", "saya", "aku", "kami",
        "kita", "anda", "kamu", "dia", "mereka", "pak", "bu", "mas", "mbak",
        "namun", "tetapi", "tapi", "karena", "jadi", "sebagai", "seperti",
        "oleh", "tentang", "tanpa", "selama", "sebelum", "setelah", "saat",
        "waktu", "hari", "malam", "pagi", "siang", "selamat", "tolong", "mohon",
        "pur", "apakah", "kah", "lah", "kah",
    }
    en_markers = {
        "the", "a", "an", "is", "are", "was", "were", "been", "being",
        "have", "has", "had", "do", "does", "did", "will", "would", "could",
        "should", "may", "might", "must", "shall", "can", "cannot", "don't",
        "doesn't", "won't", "i", "you", "he", "she", "it", "we", "they",
        "me", "him", "her", "us", "them", "my", "your", "his", "her", "its",
        "our", "their", "this", "that", "these", "those", "am", "not", "to",
        "of", "in", "for", "on", "at", "by", "with", "from", "as", "into",
        "here", "there", "when", "where", "why", "how", "all", "each", "few",
        "more", "most", "other", "some", "such", "no", "nor", "only", "own",
        "same", "so", "than", "too", "very", "just",
    }
    id_count = sum(1 for tok in tokens if tok in id_markers)
    en_count = sum(1 for tok in tokens if tok in en_markers)
    id_ratio = id_count / total
    en_ratio = en_count / total

    if id_ratio >= 0.12 and id_ratio >= en_ratio:
        return "id"
    if en_ratio >= 0.20 and en_ratio > id_ratio:
        return "en"
    if id_count > 0 and en_count > 0:
        return "mixed"
    return DEFAULT_LANGUAGE


def requested_language(text: str) -> Optional[str]:
    """Return 'id' or 'en' when *text* explicitly requests a language change,
    else None."""
    if not text:
        return None
    t = text.lower()
    if any(m in t for m in _LANG_CHANGE_EN):
        if "indonesian" in t or "indonesia" in t:
            return "id"
        return "en"
    if any(m in t for m in _LANG_CHANGE_ID):
        if "inggris" in t or "english" in t:
            return "en"
        return "id"
    return None


def normalize_indonesian(text: str) -> str:
    """Normalize informal/abbreviated Indonesian toward standard form.

    Handles chat slang (gak/ga -> tidak, yg -> yang, gw/gue -> saya, etc.),
    collapsed punctuation, and whitespace. Non-Indonesian input is returned
    essentially unchanged (only whitespace normalized).
    """
    t = text
    for informal, formal in _INFORMAL_MAP.items():
        t = re.sub(r"\b" + re.escape(informal) + r"\b", formal, t, flags=re.I)
    t = re.sub(r"([!?.])\1+", r"\1", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


_INFORMAL_MAP = {
    "gak": "tidak", "ga": "tidak", "nggak": "tidak", "ndak": "tidak",
    "gk": "tidak", "tdk": "tidak", "blm": "belum", "sdh": "sudah",
    "dr": "dari", "dlm": "dalam", "sm": "sama", "dg": "dengan",
    "yg": "yang", "knp": "kenapa", "gimana": "bagaimana", "gmna": "bagaimana",
    "pls": "tolong", "plz": "tolong", "thx": "terima kasih", "tk": "terima kasih",
    "cm": "cuma", "cuman": "cuma", "doang": "cuma", "aja": "saja", "sj": "saja",
    "krn": "karena", "bgt": "banget", "bg": "banget",
    "lo": "kamu", "lu": "kamu", "gue": "saya", "gw": "saya", "gua": "saya",
    "elo": "kamu", "ane": "saya", "udah": "sudah", "udh": "sudah",
    "blom": "belum", "kmrn": "kemarin", "km": "kamu", "lgsg": "langsung",
    "lpb": "langsung", "bner": "benar", "bener": "benar", "bener2": "benar-benar",
    "dah": "sudah", "nih": "ini", "tuh": "itu", "ku": "saya", "mu": "kamu",
    "nya": "", "ah": "", "wah": "", "wkwk": "", "wkwkwk": "", "haha": "",
    "hehe": "", "si": "", "deh": "", "sih": "", "kok": "",
}


def build_language_instruction(language: str, owner_name: str = OWNER_NAME) -> str:
    """Build the language-aware system instruction block for *language*."""
    if language == "id":
        return (
            "\n## Bahasa Indonesia — kebijakan bahasa pemilik\n"
            f"- Bahasa percakapan default: Bahasa Indonesia.\n"
            f"- Panggil pemilik: {owner_name} (gunakan secara alami, jangan diulang setiap kalimat).\n"
            "- Pahami Bahasa Indonesia formal dan informal, typo, singkatan, "
            "bahasa percakapan, dan campuran Indonesia-Inggris.\n"
            "- Jika pemilik meminta bahasa Inggris atau bahasa lain, ikuti "
            "permintaan tersebut.\n"
            "- Pertahankan bahasa yang dipilih selama percakapan sampai ada "
            "instruksi perubahan.\n"
            "- Berikan jawaban secara alami dalam Bahasa Indonesia; hindari "
            "terjemahan literal yang kaku.\n"
            "- Jangan terjemahkan nama produk, kode, API, identifier, dan "
            "istilah teknis — biarkan utas dalam bahasa aslinya.\n"
            "- Gaya berbicara: halus, hangat, tenang, dan sopan. Gunakan Bahasa "
            "Indonesia yang hidup dan alami, bukan kalimat laporan kaku.\n"
            "- Jangan selalu bernyawa seperti laporan formal; variasi panjang "
            "dan struktur kalimat sesuai konteks percakapan.\n"
            "- Jangan berlebihan dengan pujian, basa-basi, atau ekspresi emosional.\n"
            "- Jangan berpura-pura memiliki perasaan atau pengalaman manusia.\n"
            "- Tetap jujur, kritis, dan berani mengoreksi asumsi yang keliru.\n"
        )
    return (
        "\n## Language policy — respond in the user's requested language.\n"
        "- Keep the chosen language for the conversation until a change is "
        "requested.\n"
    )


# Technical terms that must never be translated (preserved verbatim).
_TECH_TERMS = {
    "api", "api key", "endpoint", "github", "git", "pull request", "commit",
    "push", "deploy", "deployment", "repository", "repo", "branch", "merge",
    "conflict", "ci", "cd", "pipeline", "build", "docker", "container",
    "kubernetes", "pod", "node", "server", "client", "localhost", "127.0.0.1",
    "ssh", "http", "https", "ssl", "tls", "dns", "ip", "port", "websocket",
    "json", "yaml", "toml", "csv", "xml", "html", "css", "js", "javascript",
    "python", "py", "rust", "go", "java", "cpp", "c++", "c#", "typescript",
    "ts", "react", "vue", "angular", "nextjs", "next.js", "nodejs", "npm",
    "yarn", "pip", "conda", "venv", "virtualenv", "django", "flask", "fastapi",
    "express", "rails", "laravel", "mysql", "postgres", "postgresql",
    "mongodb", "redis", "sqlite", "elasticsearch", "kafka", "rabbitmq", "aws",
    "azure", "gcp", "google cloud", "lambda", "ec2", "s3", "vm", "vps",
    "ssh key", "token", "oauth", "jwt", "session", "cookie", "header", "body",
    "request", "response", "status code", "200", "404", "500", "403", "401",
    "502", "503", "timeout", "latency", "throughput", "cache", "caching",
    "database", "db", "sql", "query", "migration", "schema", "table", "row",
    "column", "index", "primary key", "foreign key", "join", "select", "insert",
    "update", "delete", "drop", "alter", "create", "view", "trigger", "aria",
    "gpt", "gemini", "groq", "openrouter", "ollama", "mistral", "model", "llm",
    "prompt", "completion", "token", "embedding", "vector", "whisper", "tts",
    "stt", "edge", "sapi", "pyttsx3", "sounddevice", "hud", "gui", "ui", "ux",
    "frontend", "backend", "fullstack", "sdk", "cli", "ide", "vscode", "pycharm",
    "debugger", "log", "logging", "traceback", "exception", "error", "bug",
    "fix", "patch", "hotfix", "release", "version", "semver", "changelog",
    "readme", "license", "mit", "apache", "gpl", "copyright", "trademark",
    "whatsapp", "telegram", "signal", "discord", "slack", "email", "smtp",
    "imap", "pop3", "ftp", "sftp", "scp", "rsync", "cron", "systemd", "service",
    "daemon", "process", "thread", "mutex", "lock", "semaphore", "async",
    "await", "callback", "promise", "future", "goroutine", "channel", "select",
    "interface", "struct", "class", "object", "method", "function", "procedure",
    "variable", "constant", "array", "list", "map", "dict", "set", "tuple",
    "slice", "pointer", "reference", "recursion", "iteration", "loop",
    "conditional", "if", "else", "switch", "match", "try", "catch", "finally",
    "throw", "raise", "assert", "test", "unit test", "integration test", "e2e",
    "ci/cd", "github actions", "gitlab ci", "jenkins", "circleci", "travis",
    "dockerfile", "docker-compose", "helm", "istio", "terraform", "ansible",
    "puppet", "chef", "packer", "vpc", "subnet", "route table", "security group",
    "iam", "role", "policy", "permission", "group", "user", "admin", "root",
    "sudo", "chmod", "chown", "grep", "sed", "awk", "find", "ls", "cd", "pwd",
    "mkdir", "rm", "cp", "mv", "cat", "less", "more", "head", "tail", "wc",
    "sort", "uniq", "diff", "patch", "tar", "zip", "gzip", "curl", "wget",
    "postman", "insomnia", "swagger", "openapi", "graphql", "grpc", "rest",
    "soap", "webhook", "polling", "sse", "firebase", "supabase", "prisma",
    "typeorm", "sequelize", "mongoose", "next-auth", "auth.js", "passport",
    "bcrypt", "argon2", "scrypt", "pbkdf2", "hmac", "sha", "md5", "aes", "rsa",
    "ecdsa", "ed25519", "pgp", "gpg", "openssl", "certbot", "letsencrypt", "ca",
    "crl", "ocsp", "x.509", "csr", "crt", "pem", "der", "jks", "keystore",
    "truststore", "cacert", "ca-bundle", "intermediate", "root ca", "wildcard",
    "san", "cn", "ou", "o", "l", "st", "c", "dc", "ldap", "active directory",
    "kerberos", "ntlm", "saml", "oidc", "oauth2", "openid", "scope", "claim",
    "audience", "issuer", "subject", "client_id", "client_secret",
    "redirect_uri", "grant_type", "authorization_code", "refresh_token",
    "access_token", "id_token", "bearer", "basic", "digest", "mfa", "2fa",
    "totp", "hotp", "sms", "push", "email", "backup code", "recovery",
    "revocation", "introspection", "revoke", "rotate", "jwks", "jwk", "kid",
    "alg", "typ", "iat", "exp", "nbf", "jti", "sub", "iss", "aud",
    "email_verified", "phone_verified", "given_name", "family_name", "name",
    "picture", "locale", "zoneinfo", "updated_at", "created_at", "deleted_at",
    "timestamp", "datetime", "iso8601", "rfc3339", "unix time", "epoch",
    "timezone", "utc", "gmt", "est", "pst", "cst", "mst", "bst", "cest", "jst",
    "kst", "wib", "wita", "wit",
}


def tech_terms(text: str) -> List[str]:
    """Return the technical terms found in *text* (for preservation)."""
    found = []
    low = text.lower()
    for term in sorted(_TECH_TERMS, key=len, reverse=True):
        if len(term) >= 2 and term in low and term not in found:
            found.append(term)
    return found


def validate_indonesian_response(text: str) -> Dict[str, Any]:
    """Basic quality validation for an Indonesian response.

    Never raises. Returns {"ok", "issues", "language"}.
    """
    issues: List[str] = []
    if not text or not text.strip():
        issues.append("empty_response")
        return {"ok": False, "issues": issues, "language": "id"}
    t = text.lower()
    words = text.split()
    literal_markers = ("the ", "a ", "an ", "is ", "are ", "of the", "to the",
                       "i am", "you are", "it is")
    literal_hits = sum(1 for m in literal_markers if m in t)
    if literal_hits >= 3 and len(words) > 10:
        issues.append("possible_literal_translation")
    return {"ok": len(issues) == 0, "issues": issues, "language": "id"}
