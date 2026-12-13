import re
from django.db.models import Q

_ARABIC_DIGITS_TRANS = str.maketrans('٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹', '01234567890123456789')
_TASHKEEL_TATWEEL_RE = re.compile(r'[\u064B-\u065F\u0670\u0640]')
_ARABIC_LETTER_RE = re.compile(r'[\u0600-\u06FF]')

_CHAR_EQUIVALENCE_CLASSES = {
    'ا': '[اأإآ]',
    'أ': '[اأإآ]',
    'إ': '[اأإآ]',
    'آ': '[اأإآ]',
    'ه': '[هة]',
    'ة': '[هة]',
    'ي': '[يىئ]',
    'ى': '[يىئ]',
    'ئ': '[يىئ]',
    'و': '[وؤ]',
    'ؤ': '[وؤ]',
}


def normalize_search_text(text):
    """توحيد الأرقام العربية/الفارسية وإزالة التشكيل وتوحيد الحروف العربية المتشابهة."""
    if not text:
        return ''
    cleaned = str(text).translate(_ARABIC_DIGITS_TRANS)
    cleaned = _TASHKEEL_TATWEEL_RE.sub('', cleaned)
    cleaned = (
        cleaned
        .replace('أ', 'ا')
        .replace('إ', 'ا')
        .replace('آ', 'ا')
        .replace('ة', 'ه')
        .replace('ى', 'ي')
        .replace('ؤ', 'و')
        .replace('ئ', 'ي')
    )
    return ' '.join(cleaned.lower().split())


def build_smart_token_regex(token):
    """بناء نمط تعبير نمطي يطابق متغيرات الحروف العربية للتوكن الواحد."""
    parts = []
    for ch in token:
        if ch in _CHAR_EQUIVALENCE_CLASSES:
            parts.append(_CHAR_EQUIVALENCE_CLASSES[ch])
        else:
            parts.append(re.escape(ch))
    return ''.join(parts)


def build_smart_search_q(query, fields):
    """
    بناء استعلام Django Q ذكي يبحث بكل الكلمات (بأي ترتيب) عبر الحقول المحددة،
    مع دعم توحيد الهمزات والتاء المربوطة والألف المقصورة والأرقام العربية/الإنجليزية.
    """
    if not query or not fields:
        return Q()

    normalized = str(query).translate(_ARABIC_DIGITS_TRANS)
    normalized = _TASHKEEL_TATWEEL_RE.sub('', normalized).strip()
    tokens = [t for t in normalized.split() if t]
    if not tokens:
        return Q()

    combined_q = Q()
    for token in tokens:
        token_q = Q()
        has_arabic = bool(_ARABIC_LETTER_RE.search(token))
        if has_arabic:
            pattern = build_smart_token_regex(token)
            for field in fields:
                token_q |= Q(**{f'{field}__iregex': pattern})
        else:
            for field in fields:
                token_q |= Q(**{f'{field}__icontains': token})
        combined_q &= token_q

    return combined_q
