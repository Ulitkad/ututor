"""Strict, lossless parsing of the three human-readable import formats."""
import re

from .stress import VOWELS, automatic_stress

CATEGORIES = {
    "stress": "Орфоэпия",
    "spelling": "Орфография",
    "grammar": "Грамматические нормы",
    "lexical": "Лексические нормы",
}

LEXICAL_WORD_RE = re.compile(r"[а-яА-ЯёЁa-zA-Z0-9]+(?:-[а-яА-ЯёЁa-zA-Z0-9]+)*")
LEXICAL_ADJ_RE = re.compile(r"[а-яА-ЯёЁa-zA-Z0-9-]")


class ParseError(ValueError):
    pass


def parse_stress(source):
    acute = None
    if "\u0301" in source:
        if source.count("\u0301") != 1:
            raise ParseError("Отметьте только одно ударение.")
        acute = source.index("\u0301") - 1
        source = source.replace("\u0301", "")
        if acute < 0 or source[acute].lower() not in VOWELS:
            raise ParseError("Знак ударения должен стоять после гласной.")
    if not re.fullmatch(r"[а-яА-ЯёЁ-]+", source):
        raise ParseError("Введите одно русское слово; ударная гласная — заглавная.")
    word = source.lower()
    vowels = [i for i, c in enumerate(word) if c in VOWELS]
    if not vowels:
        raise ParseError("В слове нет гласных.")
    marked = [i for i, c in enumerate(source) if c.lower() in VOWELS and c.isupper()]
    # Title case (Остановка) is ordinary input, not a first-vowel marker.
    # An acute accent resolves that ambiguity for initial stressed vowels.
    if len(marked) > 1:
        raise ParseError("Отметьте только одну ударную гласную.")
    title_case = source[0].isupper() and source[1:] == source[1:].lower()
    stress = acute if acute is not None else marked[0] if marked and not title_case else None
    if stress is None:
        stress = vowels[0] if len(vowels) == 1 else automatic_stress(word)
    return {"word": word, "stress": stress}, stress is None


def parse_gaps(source, category):
    parts = []
    end = 0
    for match in re.finditer(r"\(([^()]*)\)", source):
        text = source[end:match.start()]
        if "(" in text or ")" in text:
            raise ParseError("Проверьте парность скобок.")
        if text:
            parts.append({"text": text})
        inner = match.group(1)
        hint = ""
        if category == "grammar":
            if inner.count("|") != 1:
                raise ParseError("Укажите подсказку и варианты: (сберечь|сбережёт,сберегёт).")
            hint, inner = inner.split("|")
            hint = hint.strip()
            if not hint:
                raise ParseError("Начальная форма не может быть пустой.")
        elif "|" in inner:
            raise ParseError("Для орфографии используйте варианты через запятую без |.")
        options = [normalize_option(v) if category == "spelling" else v.strip() for v in inner.split(",")]
        if len(options) < 2:
            raise ParseError("Укажите верный ответ и хотя бы один ложный вариант.")
        if category == "grammar" and any(not o for o in options):
            raise ParseError("Словоформа не может быть пустой.")
        if len(set(options)) != len(options):
            raise ParseError("Варианты ответа не должны повторяться.")
        parts.append({"hint": hint, "options": options, "correct": options[0]})
        end = match.end()
    tail = source[end:]
    if "(" in tail or ")" in tail:
        raise ParseError("Проверьте парность скобок.")
    if tail:
        parts.append({"text": tail})
    if not any("options" in p for p in parts):
        raise ParseError("Добавьте хотя бы один пропуск с вариантами ответа.")
    if sum("options" in p for p in parts) > 100:
        raise ParseError("В задании может быть не более 100 пропусков.")
    return {"parts": parts}, False


def _tokenize_lexical_fragment(fragment):
    tokens = []
    pos = 0
    for match in LEXICAL_WORD_RE.finditer(fragment):
        if match.start() > pos:
            tokens.append({"text": fragment[pos:match.start()]})
        tokens.append({"word": match.group(0)})
        pos = match.end()
    if pos < len(fragment):
        tokens.append({"text": fragment[pos:]})
    return tokens


def parse_lexical(source):
    matches = list(re.finditer(r"\[([^\[\]]*)\]", source))
    remainder = re.sub(r"\[[^\[\]]*\]", "", source)
    if "[" in remainder or "]" in remainder:
        raise ParseError("Проверьте парность квадратных скобок; вложенные скобки не допускаются.")
    if not matches:
        raise ParseError("Выделите лишнее слово квадратными скобками, например: [Коренной] абориген.")
    if len(matches) > 1:
        raise ParseError("В одном предложении должно быть ровно одно лишнее слово в квадратных скобках.")
    match = matches[0]
    inner = match.group(1)
    if not inner.strip():
        raise ParseError("Лишнее слово в квадратных скобках не может быть пустым.")
    if inner != inner.strip() or re.search(r"\s", inner):
        raise ParseError("В квадратных скобках укажите одно лишнее слово без пробелов.")
    if not LEXICAL_WORD_RE.fullmatch(inner):
        raise ParseError("Знаки препинания выносите за квадратные скобки: [слово], а не [слово,].")
    if (match.start() > 0 and LEXICAL_ADJ_RE.match(source[match.start() - 1])) or (
        match.end() < len(source) and LEXICAL_ADJ_RE.match(source[match.end()])
    ):
        raise ParseError("Квадратными скобками нужно выделять целое слово, а не его часть.")
    prefix_tokens = _tokenize_lexical_fragment(source[:match.start()])
    target = sum(1 for t in prefix_tokens if "word" in t)
    tokens = prefix_tokens + [{"word": inner}] + _tokenize_lexical_fragment(source[match.end():])
    if sum(1 for t in tokens if "word" in t) < 2:
        raise ParseError("Предложение должно содержать минимум два слова.")
    return {"tokens": tokens, "target": target}, False


def normalize_option(value):
    return " " if value and value.isspace() else value.strip()


def task_layout(source, data):
    """Presentation only: recover annotation positions, including for old items.

    Gap references never include answers, so this layout is safe for training.
    Keep it out of data: adding presentation must not invalidate saved progress
    or the answer snapshots of an already running session.
    """
    if "tokens" in data:
        layout = []
        word_index = 0
        for token in data["tokens"]:
            if "word" in token:
                layout.append({"token": word_index})
                word_index += 1
            else:
                layout.append({"text": token["text"]})
        return layout
    layout = []
    letter_index = gap_index = 0
    tokens = re.findall(r"\[[^\[\]]*\]|\((?:\[[^\[\]]*\]|[^()[\]])*\)|[^[(]+", source)
    for token in tokens:
        if token.startswith("["):
            layout.append({"explanation": token[1:-1]})
        elif token.startswith("(") and "parts" in data:
            layout.append({"gap": gap_index})
            gap_index += 1
            # An annotation within an answer belongs to that gap, not to the
            # beginning of the sentence. Do not expose the original options.
            layout.extend({"explanation": value} for value in re.findall(r"\[([^\[\]]*)\]", token))
        elif "word" in data:
            for char in token:
                if char == "\u0301":
                    continue
                if char.isspace():
                    layout.append({"text": char})
                else:
                    layout.append({"letter": letter_index})
                    letter_index += 1
        else:
            layout.append({"text": token})
    return layout


def parse_lines(raw, category):
    if category not in CATEGORIES:
        raise ParseError("Неизвестная категория.")
    if len(raw.encode("utf-8")) > 1024 * 1024:
        raise ParseError("Максимальный размер списка — 1 МБ.")
    lines = [(i, s.strip()) for i, s in enumerate(raw.lstrip("\ufeff").splitlines(), 1) if s.strip()]
    if not lines:
        raise ParseError("Добавьте хотя бы одно задание.")
    if len(lines) > 3000:
        raise ParseError("В одном списке может быть не более 3000 заданий.")
    result, errors = [], []
    for index, source in lines:
        try:
            if len(source) > 2000:
                raise ParseError("Строка слишком длинная (максимум 2000 символов).")
            if category == "lexical":
                data, review = parse_lexical(source)
            else:
                explanations = []

                def extract_explanation(match):
                    value = match[1].strip()
                    if not value:
                        raise ParseError("Пояснение в квадратных скобках не может быть пустым.")
                    explanations.append(value)
                    return ""

                body = re.sub(r"\[([^\[\]]*)\]", extract_explanation, source).strip()
                if "[" in body or "]" in body:
                    raise ParseError("Проверьте парность квадратных скобок; вложенные пояснения не допускаются.")
                data, review = parse_stress(body) if category == "stress" else parse_gaps(body, category)
                if explanations:
                    data["explanation"] = "; ".join(explanations)
            result.append({"source": source, "data": data, "needs_review": review,
                           "layout": task_layout(source, data)})
        except ParseError as exc:
            errors.append({"line": index, "message": str(exc)})
    if errors:
        raise ParseError("\n".join(f"Строка {e['line']}: {e['message']}" for e in errors[:20]))
    return result


def solution(data):
    if "word" in data:
        i = data["stress"]
        return data["word"] if i is None else data["word"][:i + 1] + "\u0301" + data["word"][i + 1:]
    if "tokens" in data:
        word_index = 0
        removed_first_upper = False
        kept = []
        for pos, token in enumerate(data["tokens"]):
            if "word" in token:
                if word_index == data["target"]:
                    if pos == 0 and token["word"] and token["word"][0].isupper():
                        removed_first_upper = True
                else:
                    kept.append(token["word"])
                word_index += 1
            else:
                kept.append(token["text"])
        text = "".join(kept)
        text = re.sub(r"[ \t]{2,}", " ", text)
        text = re.sub(r" +([,.;:!?»)])", r"\1", text)
        text = re.sub(r"([«(]) +", r"\1", text)
        text = text.strip()
        if removed_first_upper and text:
            text = text[0].upper() + text[1:]
        return text
    return "".join(p["text"] if "text" in p else p["correct"] for p in data["parts"])
