# Latin script for the BestSpeech language dlls that can't read it. The Russian and
# Greek frontends have no tables for Latin letters and drop them without a sound: an
# English word, a brand name or a link in otherwise Russian text came out as silence
# (byte identical to an empty utterance), with only the odd symbol surviving, such as
# "+" read as "плюс". Rather than go quiet, Latin words are rewritten in the engine's
# own alphabet the way an English word sounds, which is how those languages borrow
# English words anyway: the word is heard with a Russian or Greek accent instead of
# not at all.
#
# * Common short English words come from a small table.
# * Acronyms, single letters and words with no vowel at all (NVDA, https, www) are
#   spelled out with the English letter names written in the target alphabet.
# * Anything else goes through English spelling rules: digraphs first (sh, ch, th,
#   oo, ee, igh, tion...), then single letters with a little context (c and g before
#   e/i/y, a silent final e that lengthens the vowel before it).
#
# It is an approximation and makes no claim to more; the point is that every word is
# heard. Text NVDA marks as English still goes to an English dll through automatic
# language switching; this only covers what is left on the Russian or Greek engine.
# Named with a _bst prefix for the same reason as _bst_numbers.

import re
import unicodedata

_LATIN = "A-Za-zÀ-ÖØ-öø-ɏ"  # without × and ÷
_wordRe = re.compile("[%s]+(?:['’][%s]+)*" % (_LATIN, _LATIN))
_VOWELS = set("aeiouy")


class _Rules:
	def __init__(self, names, words, multi, initialMulti, single, magic, post):
		self.names = names                # letter -> spelled letter name
		self.words = words                # whole word -> rendering
		self.multi = multi                # letter group -> rendering, longest tried first
		self.initialMulti = initialMulti  # letter groups only honored at the start of a word
		self.single = single              # letter -> rendering
		self.magic = magic                # vowel -> its long form before a silent final e
		self.post = post                  # fixes applied to the finished word
		self.maxMulti = max(len(k) for k in list(multi) + list(initialMulti))


def _rusPost(w):
	# A Russian "э" after a consonant is written "е"; the rules emit "э" for an English
	# e sound everywhere, so it is right at the start of a word and after a vowel only.
	return re.sub("(?<=[бвгджзклмнпрстфхцчшщ])э", "е", w)


def _grePost(w):
	return re.sub("σ$", "ς", w)


_RUS = _Rules(
	names={
		"a": "эй", "b": "би", "c": "си", "d": "ди", "e": "и", "f": "эф", "g": "джи", "h": "эйч",
		"i": "ай", "j": "джей", "k": "кей", "l": "эл", "m": "эм", "n": "эн", "o": "оу", "p": "пи",
		"q": "кью", "r": "ар", "s": "эс", "t": "ти", "u": "ю", "v": "ви", "w": "дабл ю", "x": "экс",
		"y": "уай", "z": "зед",
	},
	words={
		"a": "э", "i": "ай", "the": "зэ", "you": "ю", "your": "ёр", "and": "энд", "of": "ов",
		"to": "ту", "is": "из", "are": "ар", "for": "фор", "with": "уиз", "this": "зис",
		"that": "зэт", "on": "он", "in": "ин", "it": "ит", "be": "би", "by": "бай", "we": "уи",
		"he": "хи", "she": "ши", "they": "зэй", "or": "ор", "not": "нот", "new": "нью",
		"one": "уан", "two": "ту", "my": "май", "me": "ми", "what": "уот", "how": "хау",
		"who": "ху", "re": "ри", "com": "ком", "org": "орг", "net": "нет",
	},
	multi={
		"tion": "шн", "sion": "жн", "igh": "ай", "tch": "ч", "sch": "ск", "sh": "ш", "ch": "ч",
		"th": "т", "ph": "ф", "ck": "к", "qu": "кв", "wh": "у", "oo": "у", "ee": "и", "ea": "и",
		"ou": "ау", "ow": "оу", "ai": "эй", "ay": "эй", "ey": "эй", "oa": "оу", "oi": "ой",
		"oy": "ой", "au": "о", "aw": "о", "ew": "ью", "ie": "и", "ng": "нг", "gh": "",
	},
	initialMulti={"kn": "н", "wr": "р", "ps": "с"},
	single={
		"a": "а", "b": "б", "c": "к", "d": "д", "e": "э", "f": "ф", "g": "г", "h": "х", "i": "и",
		"j": "дж", "k": "к", "l": "л", "m": "м", "n": "н", "o": "о", "p": "п", "q": "к", "r": "р",
		"s": "с", "t": "т", "u": "у", "v": "в", "w": "у", "x": "кс", "y": "и", "z": "з",
		"c+": "с", "y-": "й",
	},
	magic={"a": "эй", "i": "ай", "o": "оу", "u": "ю", "e": "и"},
	post=_rusPost,
)

_GRE = _Rules(
	names={
		"a": "έι", "b": "μπι", "c": "σι", "d": "ντι", "e": "ι", "f": "εφ", "g": "τζι", "h": "έιτς",
		"i": "άι", "j": "τζέι", "k": "κέι", "l": "ελ", "m": "εμ", "n": "εν", "o": "όου", "p": "πι",
		"q": "κιού", "r": "αρ", "s": "ες", "t": "τι", "u": "γιου", "v": "βι", "w": "ντάμπλιου",
		"x": "εξ", "y": "ουάι", "z": "ζεντ",
	},
	words={
		"a": "ε", "i": "άι", "the": "δε", "you": "γιου", "your": "γιορ", "and": "εντ", "of": "οβ",
		"to": "του", "is": "ιζ", "are": "αρ", "for": "φορ", "with": "ουίθ", "this": "δις",
		"that": "δατ", "on": "ον", "in": "ιν", "it": "ιτ", "be": "μπι", "by": "μπάι", "we": "ουί",
		"he": "χι", "she": "σι", "they": "δέι", "or": "ορ", "not": "νοτ", "new": "νιου",
		"one": "ουάν", "two": "του", "my": "μάι", "me": "μι", "what": "ουότ", "how": "χάου",
		"who": "χου", "re": "ρι", "com": "κομ", "org": "οργκ", "net": "νετ",
	},
	multi={
		"tion": "σιον", "sion": "ζιον", "igh": "άι", "tch": "τσ", "sch": "σκ", "sh": "σ", "ch": "τσ",
		"th": "θ", "ph": "φ", "ps": "ψ", "ts": "τσ", "ks": "ξ", "ck": "κ", "qu": "κου", "wh": "ου",
		"oo": "ου", "ee": "ι", "ea": "ι", "ou": "άου", "ow": "όου", "ai": "έι", "ay": "έι",
		"ey": "έι", "oa": "όου", "oi": "όι", "oy": "όι", "au": "ο", "aw": "ο", "ew": "ιου",
		"ie": "ι", "ng": "νγκ", "gh": "", "mb": "μπ", "nd": "ντ",
	},
	initialMulti={"kn": "ν", "wr": "ρ"},
	single={
		"a": "α", "b": "μπ", "c": "κ", "d": "ντ", "e": "ε", "f": "φ", "g": "γκ", "h": "χ", "i": "ι",
		"j": "τζ", "k": "κ", "l": "λ", "m": "μ", "n": "ν", "o": "ο", "p": "π", "q": "κ", "r": "ρ",
		"s": "σ", "t": "τ", "u": "ου", "v": "β", "w": "ου", "x": "ξ", "y": "ι", "z": "ζ",
		"c+": "σ", "y-": "γι",
	},
	magic={"a": "έι", "i": "άι", "o": "όου", "u": "ιού", "e": "ι"},
	post=_grePost,
)

_rules = {"rus": _RUS, "gre": _GRE}

# Accented and special Latin letters folded to plain ones before the rules see them.
_specialFold = {"ß": "ss", "æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE", "ø": "o", "Ø": "O", "đ": "d", "Đ": "D", "ł": "l", "Ł": "L", "ı": "i"}


def _fold(word):
	word = "".join(_specialFold.get(c, c) for c in word)
	return "".join(c for c in unicodedata.normalize("NFKD", word) if not unicodedata.combining(c))


def _spell(word, r):
	return " ".join(r.names.get(c, "") for c in word.lower() if c in r.names)


def _sound(w, r):
	# English spelling rules over one lowercase word of plain a-z.
	n = len(w)
	end = n
	magicVowel = None
	# A silent final e after vowel-consonant lengthens the vowel: make, time, home, use.
	if n >= 3 and w[-1] == "e" and w[-2] not in _VOWELS and w[-3] in "aiou" and (n == 3 or w[-4] not in _VOWELS):
		end = n - 1
		magicVowel = n - 3
	out = []
	i = 0
	while i < end:
		if i == magicVowel:
			out.append(r.magic[w[i]])
			i += 1
			continue
		done = False
		for size in range(min(r.maxMulti, end - i), 1, -1):
			seg = w[i:i + size]
			rep = r.initialMulti.get(seg) if i == 0 else None
			if rep is None:
				rep = r.multi.get(seg)
			if rep is not None:
				out.append(rep)
				i += size
				done = True
				break
		if done:
			continue
		c = w[i]
		nxt = w[i + 1] if i + 1 < end else ""
		if c == "c" and nxt in ("e", "i", "y"):
			out.append(r.single["c+"])
		elif c == "y" and nxt in _VOWELS and nxt != "y":
			out.append(r.single["y-"])
		else:
			out.append(r.single.get(c, ""))
		i += 1
	return r.post("".join(out))


def _render(word, r, spell):
	plain = _fold(word.replace("'", "").replace("’", ""))
	if not plain.isascii() or not plain.isalpha():
		plain = "".join(c for c in plain if c.isascii() and c.isalpha())
		if not plain:
			return " "
	# The part before an apostrophe decides whether this is an acronym: "NVDA's".
	head = re.split("['’]", word)[0]
	headPlain = _fold(head)
	lower = plain.lower()
	if spell or len(plain) == 1 and lower not in r.words:
		return _spell(plain, r)
	if (len(headPlain) >= 2 and headPlain.isupper() and len(headPlain) <= 6) or not (set(lower) & _VOWELS):
		return _spell(plain, r)
	if lower in r.words:
		return r.words[lower]
	return _sound(lower, r)


def hasRules(langId):
	return langId in _rules


def transliterate(text, langId, spell=False):
	# Returns the text with every Latin word rewritten for langId's alphabet, and whether
	# anything was changed. With spell set, words are spelled out letter by letter
	# (NVDA's character mode). Languages with no rules come back untouched.
	r = _rules.get(langId)
	if r is None:
		return text, False
	changed = [False]

	def sub(m):
		changed[0] = True
		return _render(m.group(0), r, spell)
	return _wordRe.sub(sub, text), changed[0]
