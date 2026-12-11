"""Technology names that the name model reads as people ("Compare CSV and JSON", "Docker Compose").

Only PERSON guesses are affected, and only when the WHOLE guessed span is made of these terms (plus words such as
"Compare"): "Julia Hartmann" or "Python Priya" keep their warning. Every other category is untouched. The list is part of
the code on purpose, so a request or a setting cannot widen it."""
import re

# Names that are not realistically a person's name.
_TERMS = {
    # languages
    "python", "java", "javascript", "typescript", "kotlin", "golang", "rust", "scala", "php", "perl", "haskell", "erlang",
    "elixir", "clojure", "fortran", "cobol", "matlab", "bash", "powershell", "sql", "html", "css", "solidity", "objective-c",
    # frameworks, libraries, runtimes, tools
    "react", "angular", "vue", "svelte", "next.js", "nuxt", "node", "node.js", "deno", "django", "flask", "fastapi",
    "spring boot", "ruby on rails", "laravel", "express.js", "react native", "flutter", "pandas", "numpy", "pytorch",
    "tensorflow", "keras", "scikit-learn", "maven", "gradle", "webpack", "vite", "docker", "docker compose", "kubernetes",
    "terraform", "ansible", "nginx", "apache", "apache kafka", "kafka", "rabbitmq", "git", "github", "gitlab", "linux",
    "ubuntu", "debian", "fedora", "bsd", "cloudflare", "grafana", "prometheus", "graphql", "grpc", "rest", "opentelemetry",
    # databases and stores
    "postgresql", "postgres", "mysql", "mariadb", "sqlite", "mongodb", "cassandra", "redis", "elasticsearch", "dynamodb",
    "firestore", "snowflake", "bigquery", "clickhouse", "couchdb", "neo4j", "supabase", "pgvector", "oracle database",
    "sql server",
    # AI providers and models
    "openai", "anthropic", "gemini", "grok", "deepseek", "mistral", "chatgpt", "gpt", "llama", "xai", "cohere", "hugging face", "ollama",
    # formats and protocols
    "json", "yaml", "toml", "xml", "csv", "tsv", "parquet", "avro", "protobuf", "markdown", "latex", "pdf", "docx", "xlsx",
    "tcp", "udp", "http", "https", "tls", "ssh", "websocket", "oauth", "jwt",
}

# Also people's names or ordinary words: ignored only when something else in the text is clearly technical.
_ALSO_NAMES = {"claude", "julia", "ruby", "swift", "dart", "ada", "go", "jenkins", "avro", "cassandra",
               "kafka", "oracle", "spring", "express", "elm", "crystal", "hugo", "maven", "flask", "spark", "helm"}

_CONTEXT = re.compile(
    r"(?i)\b(?:api|sdk|code|coding|program(?:ming|me)?|script|compile|library|framework|database|query|server|deploy|install|"
    r"model|models|llm|token|tokens|prompt|pipeline|routing|container|cluster|schema|index|file|app|web|backend|frontend|"
    r"numerics|syntax|runtime|version)\b")

# Words the model glues onto a term at the start of a question.
_FILLER = {"compare", "explain", "use", "using", "install", "deploy", "debug", "convert", "parse", "write", "tune", "set",
           "call", "configure", "run", "validate", "what", "how", "why", "is", "does", "and", "or", "vs", "versus", "with",
           "to", "in", "on", "the", "a", "an", "for"}

_PHRASES = sorted((t for t in _TERMS if " " in t), key=len, reverse=True)


def _words(text: str) -> list[str]:
    text = re.sub(r"['’]s\b", "", text.lower())  # "Python's"
    text = re.sub(r"\s*(?:[=<>~!^]=|[@^~<>=])\s*v?\d[\w.*-]*", " ", text)  # version pins: "numpy==2.1.3", "node@22"
    for phrase in _PHRASES:
        text = text.replace(phrase, phrase.replace(" ", "_"))
    return [w.strip(".-_") for w in re.split(r"[\s,/&()\[\]:;?!\"'`]+", text) if w.strip(".-_")]


def _is_term(word: str) -> bool:
    return word.replace("_", " ") in _TERMS or word in _ALSO_NAMES


def is_technical_name(text: str, start: int, end: int) -> bool:
    """True when text[start:end], guessed to be a person, is only technology names."""
    words = [w for w in _words(text[start:end]) if w not in _FILLER]
    if not words or not all(_is_term(w) for w in words):
        return False
    if not any(w in _ALSO_NAMES for w in words):
        return True
    rest = f"{text[:start]} {text[end:]}"
    return bool(_CONTEXT.search(rest)) or any(w.replace("_", " ") in _TERMS - _ALSO_NAMES for w in _words(rest))
