import json
import os
import struct
import subprocess
from collections import OrderedDict, namedtuple
from synthDriverHandler import SynthDriver, synthIndexReached, synthDoneSpeaking, VoiceInfo
from speech.commands import IndexCommand, PitchCommand, CharacterModeCommand, LangChangeCommand
try:
	from speech.commands import BreakCommand
except ImportError:
	BreakCommand = None
import ctypes
from ctypes import c_char_p, c_void_p, c_long, c_float, c_wchar_p, byref, POINTER, CFUNCTYPE
import nvwave
import config
import winUser
from autoSettingsUtils.driverSetting import DriverSetting, BooleanDriverSetting, NumericDriverSetting
from autoSettingsUtils.utils import StringParameterInfo
from . import _bst_numbers
from . import _bst_translit
import re
import unicodedata
import inspect
import time
import queue
import threading
from logHandler import log

minRate = 200
maxRate = -90
minPitch = 43
maxPitch = 413 # carefully chozen so that the range is within all custom voices while the default value of default voice is pitch 10 in the settings ring.
minInflection = -150
maxInflection = 150
minVolume = -68
maxVolume = 12

# Thanks Rommix for the custom voices.
voices = {
	"fred": {"headsize": "1", "excitation": "3", "inflection": 0, "unvoicedVolume": 0, "pitch": 80},
	"sara": {"headsize": "2", "excitation": "3", "inflection": -20, "unvoicedVolume": 0, "pitch": 175},
	"hary": {"headsize": "3", "excitation": "3", "inflection": 10, "unvoicedVolume": 0, "pitch": 65},
	"wendy": {"headsize": "2", "excitation": "1", "inflection": 50, "unvoicedVolume": 0, "pitch": 150},
	"dexter": {"headsize": "6", "excitation": "6", "inflection": 0, "unvoicedVolume": -25, "pitch": 90},
	"alien": {"headsize": "4", "excitation": "6", "inflection": -50, "unvoicedVolume": -20, "pitch": 115},
	"kit": {"headsize": "5", "excitation": "3", "inflection": 40, "unvoicedVolume": 0, "pitch": 230},
	"bruno": {"headsize": "3", "excitation": "3", "inflection": 50, "unvoicedVolume": 0, "pitch": 60},
	"ghost": {"headsize": "3", "excitation": "2", "inflection": 50, "unvoicedVolume": 0, "pitch": 60},
	"peeper": {"headsize": "2", "excitation": "2", "inflection": 0, "unvoicedVolume": 5, "pitch": 80},
	"dracula": {"headsize": "3", "excitation": "3", "inflection": 45, "unvoicedVolume": -5, "pitch": 47},
	"granny": {"headsize": "4", "excitation": "3", "inflection": -60, "unvoicedVolume": 0, "pitch": 350},
	"martha": {"headsize": "6", "excitation": "4", "inflection": 100, "unvoicedVolume": -5, "pitch": 300},
	"tim": {"headsize": "3", "excitation": "4", "inflection": -10, "unvoicedVolume": 0, "pitch": 60}
}

# Available engine languages. "classic" is the original 1994 b32_tts.dll this addon has
# always used; the rest are the 2006 "v2" language dlls (from the Lingvosoft era, preserved
# by Rommix) which take utf-8 text and vary in output sample rate. Each entry is:
# language id -> (display label, dll filename, NVDA language code, text encoding, command mode).
# Only languages whose dll actually exists in this directory are offered in the dialog.
#
# The command mode records what each build's text frontend does with inline tilde
# commands, established empirically (byte comparison plus whisper transcription of the
# outputs):
# * "classic": the 1994 engine, all commands work including ~v headsize and ~h inflection.
# * "tilde": commands work except ~v/~h which are silently ignored (most v2 dlls).
# * "none": commands must not be sent at all. Polish reads them aloud as text; Japanese
#   vocalizes a short artifact per command while applying no effect; Greek strips them
#   along with all other non-Greek text. For these, rate is applied through the sonic
#   time stretcher and volume through the audio player instead.
#
# Several builds of one language can sit side by side. The ids with a date suffix are
# the earlier "2005" builds (TTS_ENG.DLL and friends, also preserved by Rommix), renamed
# to dll_<language>_<year><month>.dll after their build date. They export the same three
# functions but take narrow text; the wrapper detects that and still wants utf-8 from
# us. Everything that depends on the language rather than the build (number words,
# decimal words, separators) is looked up through _baseLanguage. Each language's newest
# build comes first, so automatic language switching keeps landing on it. The command
# modes of the dated builds were measured the same way as the others, not inherited.
languages = OrderedDict([
	("classic", ("Classic English (1994)", "b32_tts.dll", "en", "windows-1252", "classic")),
	("eng", ("English", "dll_eng.dll", "en", "utf-8", "tilde")),
	("eng_200506", ("English", "dll_eng_200506.dll", "en", "utf-8", "tilde")),
	# Arabic (dll_ara.dll) is intentionally absent: that dll's synthesis core is a stub
	# which emits the same short buffer of digital silence (peak amplitude 0) no matter
	# what text it's given, in either Latin or Arabic script.
	("dut", ("Dutch", "dll_dut.dll", "nl", "utf-8", "tilde")),
	("fre", ("French", "dll_fre.dll", "fr", "utf-8", "tilde")),
	("fre_200603", ("French", "dll_fre_200603.dll", "fr", "utf-8", "tilde")),
	("ger", ("German", "dll_ger.dll", "de", "utf-8", "tilde")),
	("ger_200506", ("German", "dll_ger_200506.dll", "de", "utf-8", "tilde")),
	("gre", ("Greek", "dll_gre.dll", "el", "utf-8", "none")),
	("gre_200510", ("Greek", "dll_gre_200510.dll", "el", "utf-8", "none")),
	("gre_200507", ("Greek", "dll_gre_200507.dll", "el", "utf-8", "none")),
	("heb", ("Hebrew", "dll_heb.dll", "he", "utf-8", "tilde")),
	("ita", ("Italian", "dll_ita.dll", "it", "utf-8", "tilde")),
	("ita_200506", ("Italian", "dll_ita_200506.dll", "it", "utf-8", "tilde")),
	("jpn", ("Japanese", "dll_jpn.dll", "ja", "utf-8", "none")),
	("jpn_200512", ("Japanese", "dll_jpn_200512.dll", "ja", "utf-8", "none")),
	("pol", ("Polish", "dll_pol.dll", "pl", "utf-8", "none")),
	("por", ("Portuguese", "dll_por.dll", "pt", "utf-8", "tilde")),
	("por_200506", ("Portuguese", "dll_por_200506.dll", "pt", "utf-8", "tilde")),
	("rus", ("Russian", "dll_rus.dll", "ru", "utf-8", "tilde")),
	("rus_200509", ("Russian", "dll_rus_200509.dll", "ru", "utf-8", "tilde")),
	("rus_200508", ("Russian", "dll_rus_200508.dll", "ru", "utf-8", "tilde")),
	("spa", ("Spanish", "dll_spa.dll", "es", "utf-8", "tilde")),
	("spa_200506", ("Spanish", "dll_spa_200506.dll", "es", "utf-8", "tilde")),
])

# The NVDA language codes of the languages above whose own script is not Latin.
_nonLatinScripts = frozenset(("ru", "el", "he", "ja"))

def _baseLanguage(langId):
	# "eng_200506" -> "eng": the language a dated build speaks.
	return langId.partition("_")[0]

# A stretch of Latin text inside text in another script: one or more Latin words, each
# possibly carrying digits and the joiners of names, addresses and links ("mp3",
# "nvaccess.org", "https://example.com/a_b"), separated by spaces, with any closing
# punctuation. Numbers standing alone are not part of it; the surrounding language
# reads those.
# The letter range skips U+00D7 and U+00F7, the multiplication and division signs that
# sit among the accented letters: "5×3" is arithmetic, not a Latin word "×3".
_latinWord = r"[A-Za-zÀ-ÖØ-öø-ɏ][A-Za-zÀ-ÖØ-öø-ɏ0-9]*(?:[._\-@/:'&+]+[A-Za-zÀ-ÖØ-öø-ɏ0-9]+)*"
_latinStretch = re.compile(r"(?:%s)(?:[ \t]+(?:%s))*[.,;:!?)]*" % (_latinWord, _latinWord))

def _splitLatin(text):
	# Splits text into (isLatin, part) pieces in order. A Latin letter touching a letter
	# of another script (a Latin "c" typed into a Cyrillic word) is not a Latin
	# stretch; it stays where it is for the transliteration to deal with.
	parts = []
	pos = 0
	for m in _latinStretch.finditer(text):
		start, end = m.span()
		coreEnd = start + len(m.group(0).rstrip(".,;:!?)"))
		if (start > 0 and text[start - 1].isalpha()) or (coreEnd < len(text) and text[coreEnd].isalpha()):
			continue
		if start > pos:
			parts.append((False, text[pos:start]))
		parts.append((True, text[start:end]))
		pos = end
	if pos < len(text):
		parts.append((False, text[pos:]))
	return parts

_monthNames = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")

def _dllBuildDate(path):
	# The month and year the dll was linked, read from its PE header, e.g. "June 2005".
	# Shown after the language name so it is plain which build is being loaded; taken
	# from the file itself rather than a table, so the label can't drift from the dll.
	try:
		with open(path, "rb") as f:
			f.seek(0x3c)
			peOffset = struct.unpack("<I", f.read(4))[0]
			f.seek(peOffset)
			if f.read(4) != b"PE\0\0":
				return None
			f.seek(peOffset + 8)
			stamp = struct.unpack("<I", f.read(4))[0]
		built = time.gmtime(stamp)
		return "%s %d" % (_monthNames[built.tm_mon - 1], built.tm_year)
	except Exception:
		return None

def _languageLabel(langId, basePath):
	label, dllName = languages[langId][:2]
	if langId == "classic":
		return label
	built = _dllBuildDate(os.path.join(basePath, dllName))
	return "%s (%s)" % (label, built) if built else label

# Settings remembered separately for each language, snapshotted whenever the user
# switches language (and on NVDA exit) and restored when they switch back. Stored as
# a hand-editable json file in the NVDA user configuration directory so the profiles
# survive addon updates.
profileParams = ("voice", "rate", "rateBoost", "pitch", "inflection", "volume", "unvoicedVolume", "headsize", "excitation")
# Defaults applied the first time a language is selected, before the user has stored
# anything for it. The classic engine clips badly above 85 percent volume, while the
# v2 dlls are much quieter (Russian peaks below 20 percent of full scale) and want 100.
languageDefaults = {"classic": {"volume": 85}}
v2LanguageDefaults = {"volume": 100}
# The lowest total of gain and unvoiced gain commands sent to a v2 engine, and what one
# step of the gain command is worth in decibels (0.75 to 0.77 measured on English and
# German, against the 1 its documentation implies); see SynthDriver._engineGains.
_v2GainFloor = -24
_gainStepDb = 0.76

# The v2 frontends convert wide text to narrow bytes through the system codepage and
# then read those bytes against their DOS-era internal tables, so typographic
# punctuation comes out as spelled letter names: a curly left quote (cp1252 0x93,
# cp850 o-circumflex) is announced "O circumflex", a curly right quote "O diaeresis",
# a low-9 quote "A diaeresis". Their plain ascii equivalents are handled silently, so
# map the common typographic set down before text reaches a v2 engine. The right
# single quote U+2019 is deliberately absent: the possessive regex in _buildRun needs
# to see it, and the encode-time table already turns it into an apostrophe.
_v2PunctTable = str.maketrans({
	"“": '"', "”": '"', "„": '"', "‟": '"',
	"«": '"', "»": '"', "‹": "'", "›": "'",
	"‘": "'", "‚": "'", "‛": "'",
	"…": ", ",
	"‐": "-", "‑": "-", "‒": "-", "−": "-",
})

# The Russian frontend (every build, 2006 and 2005 alike) mishandles round and curly
# brackets. A closing ")" or "}" ends the utterance there, so everything after it is
# dropped ("слово) тест" is spoken as just "слово"), and it also makes the engine ignore
# the inline commands of the NEXT Say_TTS call: that call is spoken at the engine's
# defaults (its own rate, pitch and gain), and the one after it is normal again. While
# navigating English interface text with Russian selected, which is full of brackets
# ("Russian (July 2006)"), speech kept dropping to default settings and coming back.
# Opening brackets on their own do no harm, but the two go in pairs, and a bracketed
# aside is a pause either way, so both become commas. Square brackets do the same
# (measured: "слово слово] слово" is spoken as two words, on every Russian build), so
# they go the same way. Applied to text items only, never to the driver's own "~...]"
# commands. Measured with every Russian build: no truncation, and the call after is
# byte identical to one with no bracket before it.
#
# A backtick is worse: after any other text, the 2006 build and the 2005-09 one crash
# reading it (an access violation inside Say_TTS: "слово `" is enough), which killed
# the helper under 64-bit NVDA and faulted inside NVDA itself under 32-bit; with less
# before it the utterance came out silent. It is not a sound in Russian text, so it
# goes. (Every other build and the classic engine read it without trouble.)
_rusBracketRe = re.compile(r"\s*[(){}\[\]]+\s*")
_doubleCommaRe = re.compile(r",(?:\s*,)+")
_commaBeforeStopRe = re.compile(r",\s*(?=[.!?;:]|$)")

# The engine parameters one run is spoken with (engine values, not percentages);
# see SynthDriver._runParams. own: the volume is the run's language's own setting.
_RunParams = namedtuple("_RunParams", "rate rateBoost pitch inflection volume unvoiced headsize excitation own")

# Every engine takes "~...]" anywhere in its text as a command, so a page or document
# containing "~r200]" or "~n1,1]" slowed or spelled the rest of the utterance, and a
# lone "~" garbled the classic engine's reading. Text is never a command: its tildes
# go, leaving the driver's own commands the only ones an engine sees. That includes
# the characters Windows' best-fit conversion (applied to the text on its way into
# every engine) turns into a tilde: fullwidth and operator tildes, the spacing small
# tilde on Polish, and a combining tilde left over once text is composed (an "n" and
# U+0303 compose to "ñ" first and keep it). NVDA already says "tilde" at the
# punctuation levels that read the symbol. Fullwidth brackets and backtick are folded
# to the plain ones the same conversion would make of them, so that the Russian
# handling (see _rusSafeBrackets) sees them too: "（пример）" cut Russian speech short
# and put the next utterance on the engine's default settings.
_plainTextTable = str.maketrans({
	"~": " ", "\uff5e": " ", "\u223c": " ", "\u02dc": " ", "\u0303": "",
	"\uff08": "(", "\uff09": ")", "\uff5b": "{", "\uff5d": "}", "\uff3b": "[", "\uff3d": "]", "\uff40": "`",
})

def _plainText(text):
	if "\u0303" in text:
		text = unicodedata.normalize("NFC", text)
	return text.translate(_plainTextTable)

# With "Allow engine commands in text" on, a well-formed command in the text reaches
# the engine as one: "~", a letter (or the second "~" of "~~", phrase prediction), its
# arguments and "]". Everything around it is still plain text, so a stray tilde (a
# lone "~" garbled the classic engine) is still dropped, Russian brackets are still
# made safe, and transliteration doesn't turn the command's Latin letters Cyrillic.
# NVDA's built-in speech dictionary breaks every letter-to-digit boundary with a space
# before a driver sees the text ("~r200]" arrives as "~r 200]"), so that one space is
# accepted, and taken out again before the command goes on.
_textCommandRe = re.compile(r"(~~?[^\s~\]]{1,16}(?:(?<=[^\W\d_]) (?=\d)[^\s~\]]{1,16})?\])")

def _rusSafeBrackets(text):
	if "`" in text:
		text = text.replace("`", " ")
	if not any(c in text for c in "(){}[]"):
		return text
	text = _rusBracketRe.sub(", ", text)
	text = _doubleCommaRe.sub(",", text)
	return _commaBeforeStopRe.sub("", text)

# Words whose apostrophe-s is a contraction of "is" or "has", which the v2 normalizer
# already expands correctly; see the possessive rewrite in _buildRun.
_isContractions = frozenset((
	"he", "she", "it", "that", "what", "who", "where", "there", "here", "how",
	"when", "why", "this", "everyone", "everything", "nobody", "nothing", "someone", "something",
))

# The Windows codepage each engine's frontend reads its text in. The classic engine is
# handed those bytes by us; the v2 dlls are handed utf-8 and convert for themselves (the
# 2006 builds inside Say_TTS, the 2005 builds in the wrapper), with Windows' best-fit
# mapping. Keyed by the language part of the id (the first three letters of "rus" or
# of a dated build such as "rus_200509"); 1252 for all the rest, classic included.
_engineCodepages = {"pol": 1250, "rus": 1251, "gre": 1253, "heb": 1255, "jpn": 932}

_fitCache = {}
_kernel32 = None

def _bestFit(ch, codepage):
	# The bytes Windows' best-fit conversion gives for one character, or None if the
	# codepage has nothing for it. This is the same conversion the v2 dlls apply.
	global _kernel32
	if _kernel32 is None:
		_kernel32 = ctypes.WinDLL("kernel32")
		_kernel32.WideCharToMultiByte.argtypes = (ctypes.c_uint, ctypes.c_uint, c_wchar_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, POINTER(ctypes.c_int))
		_kernel32.WideCharToMultiByte.restype = ctypes.c_int
	buf = ctypes.create_string_buffer(8)
	usedDefault = ctypes.c_int(0)
	n = _kernel32.WideCharToMultiByte(codepage, 0, ch, len(ch), buf, 8, None, byref(usedDefault))
	if n <= 0 or usedDefault.value:
		return None
	return buf.raw[:n]

def _fitChar(ch, codepage):
	# What to send an engine in place of one non-ascii character. A character its
	# codepage lacks reached the engine as "?", which it treats as the end of a
	# sentence: a typeset "fi" ligature, a zero-width space or a soft hyphen in the
	# middle of a word each cost a half second break and a questioning tone.
	# * Invisible format characters (zero-width space and joiners, soft hyphen, word
	#   joiner, direction marks) are dropped.
	# * A character the codepage can take, by itself or by Windows' best fit, is kept.
	# * Otherwise its compatibility form without accents is tried (the "fi" ligature
	#   becomes f and i).
	# * Failing all that it becomes a space, which is silent, not a question mark.
	if unicodedata.category(ch) == "Cf":
		return ""
	try:
		if _bestFit(ch, codepage) is not None:
			return ch
		flat = "".join(c for c in unicodedata.normalize("NFKD", ch) if not unicodedata.combining(c))
		if flat and flat != ch and all(_bestFit(c, codepage) is not None for c in flat):
			return flat
		return " "
	except Exception:
		return ch

def _fitText(text, langId):
	if text.isascii():
		return text
	codepage = _engineCodepages.get(langId.partition("_")[0], 1252)
	out = []
	for ch in text:
		if ch < "\x80":
			out.append(ch)
			continue
		fit = _fitCache.get((codepage, ch))
		if fit is None:
			if len(_fitCache) > 8192:
				_fitCache.clear()
			fit = _fitCache[(codepage, ch)] = _fitChar(ch, codepage)
		out.append(fit)
	return "".join(out)

def _encodeFor(engine, text):
	# The bytes to hand an engine. The classic engine takes its codepage directly, so
	# best-fit is applied here, the same way the v2 dlls apply it to themselves.
	text = _fitText(text, engine.langId)
	if engine.encoding == "utf-8":
		return text.encode("utf-8", "replace")
	try:
		return b"".join(c.encode("ascii") if c < "\x80" else (_bestFit(c, 1252) or b" ") for c in text)
	except Exception:
		return text.encode(engine.encoding, "replace")

def _profilePath():
	try:
		import globalVars
		return os.path.join(globalVars.appArgs.configPath, "bestspeechLanguageProfiles.json")
	except Exception:
		return os.path.join(os.path.dirname(__file__), "bestspeechLanguageProfiles.json")

def _mayWriteConfig():
	# NVDA itself never writes its configuration while running on a secure screen
	# (logon, UAC) or from the installer's launcher; this driver's profile file lives
	# in the same folder, so it keeps to the same rule.
	try:
		import NVDAState
		return bool(NVDAState.shouldWriteToDisk())
	except Exception:
		pass
	try:
		import globalVars
		return not (getattr(globalVars.appArgs, "secure", False) or getattr(globalVars.appArgs, "launcher", False))
	except Exception:
		return True

bst_async_callback = CFUNCTYPE(c_long, c_void_p, c_long, c_void_p)

def _patchVoicePanelLanguageRefresh():
	# NVDA's voice settings panel only refreshes its other controls when the *voice*
	# setting changes, so after a language switch the sliders would keep showing the
	# previous language's values (and our per-language supported settings wouldn't be
	# rebuilt). Patch StringDriverSettingChanger, for this driver's language setting
	# only, to trigger the same refresh a voice change does. Technique borrowed from
	# Tomi's TGSpeechBox addon, compatible with NVDA 2024.1 through 2026.1.
	try:
		import gui.settingsDialogs as sd
		changerCls = getattr(sd, "StringDriverSettingChanger", None)
		if changerCls is None or getattr(changerCls, "_bestspeechLanguageRefreshPatched", False):
			return
		origCall = changerCls.__call__
		def patchedCall(self, evt):
			driver = getattr(self, "driver", None)
			ours = getattr(getattr(self, "setting", None), "id", None) == "bstlanguage" and getattr(driver, "name", None) == "bestspeech"
			# Tell the driver this change comes from the dialog, which saves or
			# discards everything itself when it closes; see _set_bstlanguage.
			if ours:
				driver._dialogChange = True
			try:
				origCall(self, evt)
			finally:
				if ours:
					driver._dialogChange = False
			try:
				if not ours:
					return
				updateFn = getattr(getattr(self, "container", None), "updateDriverSettings", None)
				if callable(updateFn):
					updateFn(changedSetting="bstlanguage")
			except Exception:
				log.debug("bestspeech: could not refresh voice panel after language change", exc_info=True)
		changerCls.__call__ = patchedCall
		changerCls._bestspeechLanguageRefreshPatched = True
	except Exception:
		log.debug("bestspeech: failed to patch voice panel language refresh", exc_info=True)

def _patchVoicePanelLatinToggle():
	# The "Language for Latin text" combo box is only offered while the checkbox above
	# it is ticked, but NVDA's voice settings panel never rebuilds itself when a
	# checkbox changes, so the combo box would only appear or vanish after the dialog
	# was reopened. NVDA's own handler for the checkbox (bound in
	# _makeBooleanSettingControl) calls Skip and then stores the new value; for this
	# driver's checkbox only, bind a second handler that, once that has happened,
	# refreshes the panel the same way a language change does. The panel shows a
	# hidden control again when its setting comes back (_updateValueForControl).
	try:
		import wx
		import gui.settingsDialogs as sd
		mixin = getattr(sd, "AutoSettingsMixin", None)
		if mixin is None or getattr(mixin, "_bestspeechLatinTogglePatched", False):
			return
		origMake = mixin._makeBooleanSettingControl
		def patchedMake(self, setting, settingsStorage, *args, **kwargs):
			result = origMake(self, setting, settingsStorage, *args, **kwargs)
			try:
				if setting.id == "latinvoice" and getattr(settingsStorage, "name", None) == "bestspeech":
					checkbox = getattr(self, "latinvoiceCheckbox", None)
					updateFn = getattr(self, "updateDriverSettings", None)
					if checkbox is not None and callable(updateFn):
						def onToggle(evt):
							evt.Skip()
							wx.CallAfter(updateFn, changedSetting="latinvoice")
						checkbox.Bind(wx.EVT_CHECKBOX, onToggle)
			except Exception:
				log.debug("bestspeech: could not hook the Latin text checkbox", exc_info=True)
			return result
		mixin._makeBooleanSettingControl = patchedMake
		mixin._bestspeechLatinTogglePatched = True
	except Exception:
		log.debug("bestspeech: failed to patch the Latin text checkbox", exc_info=True)

def _sizerItemWindows(item):
	# Every window inside a settings sizer entry (a label and its control, or a lone
	# checkbox), in layout order.
	import wx
	if isinstance(item, wx.Window):
		return [item]
	windows = []
	for child in item.GetChildren():
		if child.IsWindow():
			windows.append(child.GetWindow())
		elif child.IsSizer():
			windows.extend(_sizerItemWindows(child.GetSizer()))
	return windows

def _orderDriverControls(panel, driver):
	# NVDA builds a control the first time its setting is supported and puts it after
	# every control built before it: on screen at the end of the synth's settings, and
	# in the tab order (which Windows takes from creation order) after all of the
	# panel's own options. A setting that comes back on a language switch, or the
	# Latin language box when its checkbox is ticked, would be reached last. Put the
	# synth's controls back in the order of the settings ring, on screen and for tab.
	import wx
	sizerDict = panel.sizerDict
	settingsSizer = panel.settingsSizer
	order = [s.id for s in driver._allSupportedSettings]
	ids = sorted(sizerDict, key=lambda i: order.index(i) if i in order else len(order))
	count = len(ids)
	children = list(settingsSizer.GetChildren())
	if len(children) < count:
		return
	def itemOf(child):
		return child.GetWindow() if child.IsWindow() else child.GetSizer()
	if [itemOf(c) for c in children[:count]] != [sizerDict[i] for i in ids]:
		for index, settingId in enumerate(ids):
			entry = sizerDict[settingId]
			settingsSizer.Detach(entry)
			settingsSizer.Insert(index, entry, border=10, flag=wx.BOTTOM)
		children = list(settingsSizer.GetChildren())
	ours = [w for i in ids for w in _sizerItemWindows(sizerDict[i])]
	if not ours:
		return
	parent = ours[0].GetParent()
	ours = [w for w in ours if w.GetParent() is parent]
	following = None
	for child in children[count:]:
		windows = _sizerItemWindows(itemOf(child)) if (child.IsWindow() or child.IsSizer()) else []
		windows = [w for w in windows if w.GetParent() is parent]
		if windows:
			following = windows[0]
			break
	if following is not None:
		# Chain backwards from the panel's first own option.
		ours[-1].MoveBeforeInTabOrder(following)
		for index in range(len(ours) - 2, -1, -1):
			ours[index].MoveBeforeInTabOrder(ours[index + 1])
	else:
		for index in range(1, len(ours)):
			ours[index].MoveAfterInTabOrder(ours[index - 1])

def _createMissingControls(panel, driver):
	# Build every one of the synth's controls when the panel opens, hidden where the
	# current language has no use for it, so that a language change or the Latin
	# checkbox only shows and hides controls that already exist: none is ever
	# created late, after the panel's own options. NVDA hides a control whose
	# setting is unsupported and shows it again when it comes back.
	storage = panel._getSettingsStorage()
	# Asked of the driver: NVDA's panel has no isSupported of its own.
	supported = {s.id for s in driver.supportedSettings}
	for setting in driver._allSupportedSettings:
		if setting.id in panel.sizerDict:
			continue
		try:
			panel._createNewControl(setting, storage)
		except Exception:
			log.debug(f"bestspeech: could not build the {setting.id} control", exc_info=True)
			continue
		entry = panel.sizerDict.get(setting.id)
		if entry is not None and setting.id not in supported:
			panel.settingsSizer.Hide(entry)

def _patchVoicePanelOrder():
	try:
		import gui.settingsDialogs as sd
		mixin = getattr(sd, "AutoSettingsMixin", None)
		if mixin is None or getattr(mixin, "_bestspeechOrderPatched", False):
			return
		origUpdate = mixin.updateDriverSettings
		def patchedUpdate(self, *args, **kwargs):
			result = origUpdate(self, *args, **kwargs)
			try:
				driver = self.getSettings()
				if getattr(driver, "name", None) == "bestspeech":
					# Each step on its own, so that one failing doesn't leave the
					# panel half done.
					for step in (_createMissingControls, _orderDriverControls):
						try:
							step(self, driver)
						except Exception:
							log.debug(f"bestspeech: voice panel {step.__name__} failed", exc_info=True)
					self.settingsSizer.Layout()
			except Exception:
				log.debug("bestspeech: could not order the voice panel controls", exc_info=True)
			return result
		mixin.updateDriverSettings = patchedUpdate
		mixin._bestspeechOrderPatched = True
	except Exception:
		log.debug("bestspeech: failed to patch the voice panel order", exc_info=True)

# The BGThread from espeak
class BgThread(threading.Thread):
	def __init__(self, tasks):
		super().__init__(name=f"{self.__class__.__module__}.{self.__class__.__qualname__}")
		self.daemon = True
		# Each driver instance's thread reads its own queue. The queue used to be one
		# module global that every new instance replaced; a thread already waiting on
		# the old object never saw the new one, so when two instances overlapped (NVDA
		# drops an instance whose settings fail to load without terminating it) the
		# stop marker went to the wrong thread and terminate joined one that nothing
		# would ever wake, freezing NVDA.
		self._tasks = tasks

	def run(self):
		tasks = self._tasks
		while True:
			func, args, kwargs = tasks.get()
			if not func:
				tasks.task_done()
				break
			try:
				func(*args, **kwargs)
			except:  # noqa: E722
				log.error("Error running function from queue", exc_info=True)
			tasks.task_done()

# How long a helper may leave a read waiting before it is taken for hung and ended.
# Synthesis runs many times faster than real time and the helper writes as it goes, so
# seconds of silence on the pipe mean something is wrong with it.
_helperReadTimeout = 15.0
# How long loading the driver waits to learn whether its engine started. Kept well under
# the ten seconds NVDA's watchdog allows its main thread.
_startWait = 5.0
# How long terminate waits for the speech thread before leaving it behind.
_shutdownWait = 8.0
# How long a language whose engine failed to start is left alone before trying again.
_engineRetrySeconds = 30.0

class _Engine:
	"""One initialized engine, driving a single language dll.

	Automatic language switching needs a different engine part way through an utterance,
	so an engine is kept alive for every language that gets spoken rather than being torn
	down and reloaded on each switch: a reload costs a dll load plus the warmup synthesis,
	which would be audible as a gap in the middle of a sentence. Engines run in process
	through b32_wrapper.dll where that is possible and out of process through the 32 bit
	b32_helper.exe otherwise (e.g. a 32 bit dll under 64 bit NVDA 2026+). Everything here
	runs on the background speech thread; see the note in SynthDriver.__init__ about why
	the classic engine must never be touched from NVDA's main thread.
	"""

	def __init__(self, basePath, langId, wrapperDll):
		label, dllName, nvdaLang, encoding, cmdMode = languages[langId]
		self.langId = langId
		self.encoding = encoding
		self.cmdMode = cmdMode
		self.sampleRate = None
		self.handle = None
		self.helper = None
		# Fixed once the engine is open: which path speaks it. Routing must not be
		# inferred from helper being None, since a failed helper restart leaves it None.
		self.outOfProcess = False
		self._basePath = basePath
		self._dllPath = os.path.join(basePath, dllName)
		self._dll = wrapperDll
		# The helper's stdin is written from both NVDA's main thread (cancel) and the
		# background speech thread (speak). Without a lock those writes can interleave
		# mid-command, corrupting the protocol framing, which surfaces as truncated
		# utterances and speech that queues instead of cancelling.
		self._lock = threading.Lock()
		# When the read in progress stops being reasonable; see _watch.
		self._readDeadline = None

	def open(self):
		"""Starts the engine, in process if b32_wrapper.dll is usable and through the
		helper otherwise. Returns True if it is ready to speak."""
		if self._dll is not None and self._openInProcess():
			return True
		self.outOfProcess = True
		self.sampleRate = self._startHelper()
		return self.sampleRate is not None

	def _openInProcess(self):
		try:
			self.handle = self._dll.bst_init_w(self._dllPath)
			if not self.handle:
				raise OSError(f"bst_init failed for {self._dllPath}")
			# Warmup utterance so the wrapper learns the engine's true output sample rate
			# (the v2 language dlls don't all share one; e.g. Russian is 10800 hz).
			size = c_long(0)
			buf = self._dll.bst_speak(self.handle, byref(size), b"a", -1, 0, c_float(1.0), 0, False)
			if buf: self._dll.bst_speech_free(buf)
			self.sampleRate = self._dll.bst_get_sample_rate(c_void_p(self.handle))
			return True
		except (OSError, AttributeError):
			log.debug("bestspeech: %s could not be started in process" % self._dllPath, exc_info=True)
			# The engine may already be up and only the warmup have failed; don't leave
			# it loaded, since open() falls through to the helper from here.
			if self.handle:
				self._dll.bst_free(c_void_p(self.handle))
			self.handle = None
			return False

	def _startHelper(self):
		# Returns the engine's output sample rate as reported by the helper's startup
		# handshake, or None if the helper could not be started.
		helperPath = os.path.join(self._basePath, 'b32_helper.exe')
		try:
			proc = subprocess.Popen(
				[helperPath, self._dllPath],
				stdin=subprocess.PIPE,
				stdout=subprocess.PIPE,
				stderr=subprocess.DEVNULL,
				creationflags=subprocess.CREATE_NO_WINDOW
			)
		except OSError:
			log.error("bestspeech: could not launch the helper for %s" % self._dllPath, exc_info=True)
			self.helper = None
			return None
		self.helper = proc
		threading.Thread(target=self._watch, args=(proc,), name="bestspeech helper watchdog", daemon=True).start()
		hdr = self.readExact(8)
		if hdr is None:
			log.error("bestspeech helper died during startup for %s" % self._dllPath)
			self._discardHelper()
			return None
		magic, sampleRate = struct.unpack('<II', hdr)
		if magic != 0xFFFFFFFE:
			log.error("bestspeech helper sent unexpected handshake %#x" % magic)
			self._discardHelper()
			return None
		return sampleRate

	def _watch(self, proc):
		# Ends a helper that has stopped answering. Reads from its pipe have no timeout
		# of their own, so a helper stuck inside an engine left the speech thread
		# waiting on it for good: no speech until NVDA was restarted, and a terminate
		# that could not join the thread. Killing it gives the waiting read its end of
		# file; the driver then reports the utterance and starts a fresh helper for the
		# next one. Only time spent waiting on the helper counts, never time spent
		# feeding the audio player (which blocks while paused).
		while self.helper is proc and proc.poll() is None:
			deadline = self._readDeadline
			if deadline is not None and time.monotonic() > deadline:
				log.error("bestspeech: the helper for %s stopped responding and was ended" % self._dllPath)
				try:
					proc.kill()
				except Exception:
					pass
				return
			time.sleep(0.25)

	@staticmethod
	def _closePipes(proc):
		# Closed by hand: left to the garbage collector, a pipe to a dead helper that
		# still holds unsent bytes complains into NVDA's log when it is collected.
		for pipe in (proc.stdin, proc.stdout):
			try:
				if pipe is not None:
					pipe.close()
			except Exception:
				pass

	def _discardHelper(self):
		proc, self.helper = self.helper, None
		if proc is None:
			return
		try:
			if proc.poll() is None:
				proc.kill()
		except Exception:
			pass
		self._closePipes(proc)

	def restartHelper(self):
		"""Brings the helper back after it died unexpectedly. The sample rate is that of
		the same dll as before, so the player it feeds stays valid."""
		self._discardHelper()
		return self._startHelper() is not None

	def sendSpeak(self, txt, rateMultiplier, gain=1.0):
		# SPEAK command: [uint32 text_len][float32 rate_mult][float32 gain][text bytes].
		# Sent as a single write under the lock so a concurrent cancel from the main
		# thread can never splice its bytes into the middle of this command.
		helper = self.helper
		if helper is None:
			return False
		# A zero length is the CANCEL command: an empty SPEAK would be read as one, and
		# its rate and gain then as the next command's length, leaving the helper
		# waiting for bytes that never come and the speech thread waiting on it.
		if not txt:
			return False
		try:
			with self._lock:
				helper.stdin.write(struct.pack('<Iff', len(txt), rateMultiplier, gain) + txt)
				helper.stdin.flush()
			return True
		except (OSError, ValueError):
			log.debug("BSTDBG speakBg stdin write failed")
			# The helper is gone or going (a watchdog kill is not reflected by poll()
			# straight away). Drop it, so the next utterance starts a fresh one rather
			# than failing its write too and being lost without a sound.
			if self.helper is helper:
				self._discardHelper()
			return False

	def readExact(self, n):
		helper = self.helper
		if helper is None:
			return None
		buf = b""
		self._readDeadline = time.monotonic() + _helperReadTimeout
		try:
			while len(buf) < n:
				try:
					chunk = helper.stdout.read(n - len(buf))
				except (OSError, ValueError):
					return None
				if not chunk:
					return None
				buf += chunk
			return buf
		finally:
			self._readDeadline = None

	def cancel(self):
		# Runs on NVDA's main thread while the background thread may be closing or
		# restarting this engine, so read the helper once and tolerate its pipe closing.
		helper = self.helper
		if helper is None:
			return
		# CANCEL command: text_len == 0.
		try:
			with self._lock:
				helper.stdin.write(struct.pack('<I', 0))
				helper.stdin.flush()
		except (OSError, ValueError):
			pass

	def kill(self):
		helper = self.helper
		if helper is not None:
			try:
				helper.kill()
			except Exception:
				pass

	def close(self):
		proc = self.helper
		if proc is not None:
			# QUIT command, then wait for a clean exit.
			if proc.poll() is None:
				try:
					with self._lock:
						proc.stdin.write(struct.pack('<I', 0xFFFFFFFF))
						proc.stdin.flush()
				except (OSError, ValueError):
					pass
				try:
					proc.wait(timeout=2)
				except subprocess.TimeoutExpired:
					pass
			self._discardHelper()
		elif self.handle:
			self._dll.bst_free(c_void_p(self.handle))
			self.handle = None

class _Utterance:
	"""What NVDA is still owed for one utterance: each of its indexes once, in order, and
	then a single done.

	NVDA registers an utterance's indexes before it calls speak() and holds back all
	further speech until the last of them arrives, so an index that never comes leaves
	NVDA silent until the next key press. Every path out of an utterance therefore goes
	through this ledger: the normal one (reports arrive from the audio player as
	playback reaches them), the ones that make no audio (reported directly, since a
	player that isn't playing never calls back), and a fault part way (whatever is still
	owed is reported at once). Once the utterance is cancelled nothing more is reported,
	since NVDA has already forgotten it.
	"""

	def __init__(self, driver, gen, indexes):
		self._driver = driver
		self._gen = gen
		self._owed = list(indexes)
		self._finished = False
		# Reports come from the speech thread and from the audio player's own thread.
		self._lock = threading.Lock()

	def cancelled(self):
		return self._gen != self._driver._cancelGen

	def report(self, indexes):
		"""Reports these indexes, along with any owed ones that come before them."""
		with self._lock:
			for index in indexes:
				if self.cancelled() or index not in self._owed:
					continue
				upTo = self._owed.index(index) + 1
				due, self._owed = self._owed[:upTo], self._owed[upTo:]
				for i in due:
					synthIndexReached.notify(synth=self._driver, index=i)

	def finish(self):
		"""Reports everything still owed, then done. Safe to call more than once."""
		self.report(list(self._owed))
		with self._lock:
			if self._finished or self.cancelled():
				return
			self._finished = True
		log.debug("BSTDBG done")
		synthDoneSpeaking.notify(synth=self._driver)

	def settle(self):
		"""Reports everything still owed and done, cancelled or not. For an utterance the
		driver cut short by itself (a language change), which NVDA never cancelled and is
		still waiting on."""
		with self._lock:
			due, self._owed = self._owed, []
			for i in due:
				synthIndexReached.notify(synth=self._driver, index=i)
			if self._finished:
				return
			self._finished = True
		synthDoneSpeaking.notify(synth=self._driver)

class SynthDriver(SynthDriver):
	name = 'bestspeech'
	description = 'Bestspeech'
	_allSupportedSettings = (
		# Note: the id must be a single lowercase word; NVDA's settings dialog derives the
		# available-values attribute via id.capitalize(), which would mangle camelCase.
		DriverSetting("bstlanguage", "&Language", availableInSettingsRing=True),
		SynthDriver.VoiceSetting(),
		SynthDriver.RateSetting(),
		SynthDriver.RateBoostSetting(),
		SynthDriver.PitchSetting(),
		SynthDriver.InflectionSetting(),
		SynthDriver.VolumeSetting(),
		NumericDriverSetting("unvoicedVolume", "&Unvoiced Volume", defaultVal=0, availableInSettingsRing=True),
		DriverSetting("headsize", "&Headsize", defaultVal="1", availableInSettingsRing=True),
		DriverSetting("excitation", "&Excitation", defaultVal="3", availableInSettingsRing=True),
		BooleanDriverSetting("numberProcessing", "&Number Processing", availableInSettingsRing=True, defaultVal=False),
		BooleanDriverSetting("abbreviations", "&Abbreviations", availableInSettingsRing=True, defaultVal=True),
		BooleanDriverSetting("phrasePrediction", "&Phrase Prediction", availableInSettingsRing=True, defaultVal=True),
		# Off: every tilde in text is dropped, so a page can't change how it is read
		# (see _plainTextTable). On: commands written in the text are obeyed.
		BooleanDriverSetting("textCommands", "Allow engine &commands in text", availableInSettingsRing=False, defaultVal=False),
		# Only offered on the languages whose engine has no Latin letters (see
		# _get_supportedSettings and _latinEngineFor). The id is kept from when this
		# was always English, so saved choices carry over.
		BooleanDriverSetting("latinvoice", "Read Latin text &with another language's voice", availableInSettingsRing=True, defaultVal=True),
		# Which language that is; offered only while the checkbox above is ticked.
		# "auto" picks an English build, as before this setting existed.
		DriverSetting("latinlanguage", "Language &for Latin text", availableInSettingsRing=True, defaultVal="auto"),
	)
	# Settings that do nothing for a given command mode are hidden from the dialog and
	# the settings ring. For "none" languages, rate still works (via sonic), volume
	# still works (via the player), and rate boost and number processing are engine
	# independent; everything command-driven is dead.
	_deadSettingsByMode = {
		"classic": (),
		"tilde": ("headsize", "inflection"),
		"none": ("voice", "pitch", "inflection", "headsize", "excitation", "unvoicedVolume", "abbreviations", "phrasePrediction", "textCommands"),
	}

	def _currentCmdMode(self):
		return languages[getattr(self, "_bstLanguage", "classic")][4]

	def _get_supportedSettings(self):
		# While NVDA is loading settings into us, every setting counts as supported.
		# NVDA takes this list once, builds its config spec from it and loads from it,
		# and at startup it does so before the saved language is restored, while the
		# driver is still on its default one. A setting offered only on some languages
		# would otherwise get no spec and never be loaded: turned off, it would be on
		# again after every restart, and read back later as untyped text.
		if getattr(self, "_loadingSettings", False):
			return self._allSupportedSettings
		dead = self._deadSettingsByMode[self._currentCmdMode()]
		if not _bst_translit.hasRules(_baseLanguage(getattr(self, "_bstLanguage", "classic"))):
			dead = dead + ("latinvoice", "latinlanguage")
		elif not getattr(self, "_latinVoice", True) or len(getattr(self, "_latinLanguages", ())) < 2:
			# Off, or nothing to choose between.
			dead = dead + ("latinlanguage",)
		return tuple(s for s in self._allSupportedSettings if s.id not in dead)
	supportedNotifications = {synthIndexReached, synthDoneSpeaking}
	supportedCommands = {PitchCommand, CharacterModeCommand, IndexCommand, LangChangeCommand} | ({BreakCommand} if BreakCommand else set())

	@classmethod
	def check(cls):
		# Something to synthesize with, and something to run it: the wrapper dll (in
		# process) or the helper (64 bit NVDA).
		base = os.path.dirname(__file__)
		present = lambda name: os.path.isfile(os.path.join(base, name))
		return (present("b32_wrapper.dll") or present("b32_helper.exe")) and any(present(entry[1]) for entry in languages.values())

	def __init__(self):
		super().__init__()
		_patchVoicePanelLanguageRefresh()
		_patchVoicePanelLatinToggle()
		_patchVoicePanelOrder()
		self._basePath = os.path.dirname(__file__)
		self.dll = None
		self._wrapperLoadAttempted = False
		# Engines that have been used, most recently used last, and the languages whose
		# engine failed to start (so we don't try to load a broken dll on every utterance).
		self._engines = OrderedDict()
		# _engines is changed on the background thread (start, eviction) and read on
		# NVDA's main thread (cancel), so every access goes through this lock.
		self._enginesLock = threading.Lock()
		self._badLanguages = {}
		# The engine being started right now, which isn't in the cache yet; terminate
		# needs to reach its helper too.
		self._startingEngine = None
		self._engineStarted = threading.Event()
		self._engineStartOk = False
		# One player per engine sample rate; the classic engine is 11025 hz and the v2
		# dlls 10800, and automatic language switching can hit both in one utterance.
		self._players = {}
		# Only offer languages whose engine dll is actually present next to this driver.
		self._availableBstLanguages = OrderedDict()
		for langId, (label, dllName, nvdaLang, encoding, cmdMode) in languages.items():
			if os.path.isfile(os.path.join(self._basePath, dllName)):
				self._availableBstLanguages[langId] = StringParameterInfo(langId, _languageLabel(langId, self._basePath))
		if not self._availableBstLanguages:
			# Nothing found; keep the classic entry so init proceeds (and fails loudly) the same way older addon versions did.
			self._availableBstLanguages["classic"] = StringParameterInfo("classic", languages["classic"][0])
		self._bstLanguage = "classic" if "classic" in self._availableBstLanguages else next(iter(self._availableBstLanguages))
		# The languages that can speak the Latin text of a language that has no Latin
		# letters: every present build whose own script is Latin, labelled as in the
		# Language list. Hebrew and Japanese read Latin letters, but in their own
		# accent, and are no better a choice than transliteration, so they're left out.
		self._latinLanguages = OrderedDict(
			(langId, info) for langId, info in self._availableBstLanguages.items()
			if languages[langId][2] not in _nonLatinScripts
		)
		# Suppressed until loadSettings completes, so the profile of the previously used
		# language can't be clobbered with construction defaults during startup restore.
		self._suppressProfileSnapshot = True
		# Set while NVDA is loading settings into us, and while the settings dialog
		# is changing the language; see _set_bstlanguage.
		self._loadingSettings = False
		self._dialogChange = False
		# Set while NVDA reloads the saved settings over the current ones (Cancel in
		# the voice settings), as opposed to loading only what a configuration profile
		# switch changed; see _set_bstlanguage.
		self._discardingSettings = False
		self._languageProfiles = {}
		try:
			with open(_profilePath(), "r", encoding="utf-8") as f:
				loaded = json.load(f)
			# The file is hand-editable; keep only what has the shape this driver
			# reads (a profile per language), so an odd edit can't raise later from
			# the middle of a language switch or of terminate.
			if isinstance(loaded, dict):
				self._languageProfiles = {k: v for k, v in loaded.items() if isinstance(k, str) and isinstance(v, dict)}
		except FileNotFoundError:
			pass
		except Exception:
			log.error("Failed to load bestspeech language profiles", exc_info=True)
		self._bgQueue = queue.Queue()
		self.bgThread = BgThread(self._bgQueue)
		self.bgThread.start()
		# The engine must be initialized on the background speech thread, never here on
		# NVDA's main thread: in-process, the classic engine creates its buffer-release
		# message window on whichever thread first synthesizes (the init warmup), and if
		# that isn't the thread all later synthesis runs on, release messages get
		# dispatched cross-thread by NVDA's own message loop, corrupting engine state
		# and crashing NVDA (observed on 32-bit NVDA 2025.3). Speech requests queue up
		# behind this task, so ordering is preserved.
		self._queue(self._initEngine)
		self.rate = 90
		self.volume = self._paramToPercent(0, minVolume, maxVolume)
		self.voice = "fred" # This will automatically set all other parameters like pitch, inflection, excitation and more.
		self.numberProcessing = False
		self.abbreviations = True
		self._phrasePrediction = True
		self._textCommands = False
		self._latinVoice = True
		self._latinLanguage = "auto"
		self.table = str.maketrans("\u2019", "'")
		self.canceled = False
		# Counts cancels; see cancel and _Utterance.
		self._cancelGen = 0
		# Which signature this NVDA's WavePlayer.feed has; see _feed.
		self._feedTakesSize = None
		self.speaking = False
		# The utterance the speech thread is on, and the cancel counts whose
		# utterances the driver itself cut short; see _interruptSpeech.
		self._currentUtterance = None
		self._selfCancelled = set()
		self._awaitFirstEngine()

	def _queue(self, func, *args):
		# Runs func on the background speech thread, after whatever is queued there.
		self._bgQueue.put((func, args, {}))

	def _awaitFirstEngine(self):
		# A driver whose engine cannot start used to load anyway: NVDA believed it had
		# a synthesizer, said nothing from then on, and saved this one as the user's
		# choice, so the next start was silent as well. NVDA only falls back to another
		# synthesizer when loading raises, so wait for the first engine and raise if it
		# definitely failed (helper blocked or missing, dll missing or broken). The
		# start itself still runs on the speech thread, for the reason given above. A
		# start that is merely slow is not treated as a failure: after a bounded wait
		# loading carries on as it always did.
		if not self._engineStarted.wait(_startWait) or self._engineStartOk:
			return
		self._shutdown()
		raise RuntimeError("bestspeech: the speech engine could not be started; see the errors logged above")

	# How many engines stay loaded at once. Automatic language switching only juggles a
	# couple of languages in practice, and each one held open costs a loaded dll or a
	# helper process, so the least recently used engine beyond this is dropped.
	_maxLoadedEngines = 4

	def _initEngine(self):
		# Warms up the engine and player for the currently selected language so the
		# first utterance isn't delayed by them.
		engine = None
		try:
			engine = self._getEngine(self._bstLanguage)
			if engine is not None:
				self._getPlayer(engine.sampleRate)
		finally:
			# Whether the first engine came up, for _awaitFirstEngine. The player is
			# not part of the verdict: a device that won't open now may well later.
			if not self._engineStarted.is_set():
				self._engineStartOk = engine is not None
				self._engineStarted.set()

	def _loadWrapper(self):
		# Loads b32_wrapper.dll for in process synthesis, once. Called from _getEngine
		# rather than only from the queued _initEngine task: a cancel can empty the
		# queue before that task runs, which would leave every engine on the helper.
		if not self._wrapperLoadAttempted:
			self._wrapperLoadAttempted = True
			wrapper_path = os.path.join(self._basePath, 'b32_wrapper.dll')
			try:
				self.dll = ctypes.cdll[wrapper_path]
				self.dll.bst_init_w.argtypes = (ctypes.c_wchar_p,)
				self.dll.bst_init_w.restype = c_void_p
				self.dll.bst_free.argtypes = (c_void_p,)
				self.dll.bst_speak_async.argtypes = (c_void_p, bst_async_callback, c_void_p, c_char_p, c_long, c_long, c_float, c_long)
				self.dll.bst_speak_async.restype = c_void_p
				self.dll.bst_speak.argtypes = (c_void_p, POINTER(c_long), c_char_p, c_long, c_long, c_float, c_long, ctypes.c_bool)
				self.dll.bst_speak.restype = c_void_p
				self.dll.bst_speech_free.argtypes = (c_void_p,)
				self.dll.bst_get_sample_rate.argtypes = (c_void_p,)
				self.dll.bst_set_output_gain.argtypes = (c_void_p, c_float)
			except (OSError, AttributeError):
				# b32_wrapper.dll could not be loaded in-process (e.g. 32-bit DLL in
				# 64-bit NVDA 2026+, or DLL simply absent). Every engine falls back to
				# the out-of-process 32-bit helper.
				self.dll = None

	def _getEngine(self, langId):
		# Returns a ready engine for langId, starting one if this language hasn't been
		# spoken yet, or None if it can't be started. Background speech thread only.
		self._loadWrapper()
		with self._enginesLock:
			engine = self._engines.get(langId)
			if engine is not None:
				self._engines.move_to_end(langId)
				return engine
		# A language whose engine failed to start is left alone for a while, so a
		# broken dll isn't reloaded for every utterance, but not for the whole
		# session: the cause is often passing (an antivirus scan of the helper).
		failedAt = self._badLanguages.get(langId)
		if failedAt is not None and time.monotonic() - failedAt < _engineRetrySeconds:
			return None
		engine = _Engine(self._basePath, langId, self.dll)
		self._startingEngine = engine
		try:
			started = engine.open()
		finally:
			self._startingEngine = None
		if not started:
			engine.close()
			self._badLanguages[langId] = time.monotonic()
			log.error("bestspeech: could not start the %s engine" % langId)
			return None
		self._badLanguages.pop(langId, None)
		evicted = []
		with self._enginesLock:
			self._engines[langId] = engine
			# Evict down to the cap, never the selected language or the one just started.
			while len(self._engines) > self._maxLoadedEngines:
				for victim in list(self._engines):
					if victim != langId and victim != self._bstLanguage:
						evicted.append(self._engines.pop(victim))
						break
				else:
					break
		# Closing can wait on a helper's exit; do it outside the lock so cancel never stalls.
		for victim in evicted:
			victim.close()
		return engine

	def _loadedEngines(self):
		with self._enginesLock:
			return list(self._engines.values())

	def _getPlayer(self, sampleRate):
		rate = sampleRate or 11025
		player = self._players.get(rate)
		if player is None:
			try:
				currentSoundcardOutput = config.conf['speech']['outputDevice']
			except:
				currentSoundcardOutput = config.conf["audio"]["outputDevice"]
			player = nvwave.WavePlayer(1, rate, 16, outputDevice=currentSoundcardOutput)
			self._players[rate] = player
		return player

	def _runParams(self, langId):
		# The engine parameters a run on langId is spoken with. Normally those are the
		# selected language's, the ones the sliders show. The language chosen to read
		# the Latin text of Russian or Greek is the exception: it is a voice of its own
		# that the user has set up while it was selected (voice, rate, unvoiced volume
		# and all), so its stretches are spoken with the settings remembered for it in
		# its profile. A setting its profile lacks (never selected, or an odd hand
		# edit) comes from the selected language as before.
		p = _RunParams(self._rate, self._rateBoost, self._pitch, self._inflection, self._volume, self._unvoicedVolume, self._headsize, self._excitation, False)
		if langId == self._bstLanguage or langId != self._latinEngineFor(self._bstLanguage):
			return p
		profile = self._languageProfiles.get(langId)
		if not isinstance(profile, dict):
			return p
		def param(key, lo, hi, current):
			try:
				return self._percentToParam(max(0, min(100, int(profile[key]))), lo, hi)
			except (KeyError, TypeError, ValueError):
				return current
		def choice(key, top, current):
			try:
				n = int(profile[key])
			except (KeyError, TypeError, ValueError):
				return current
			# Excitation 0 is a value older versions stored by mistake; see loadSettings.
			if key == "excitation" and n == 0:
				n = 3
			return str(n) if 0 <= n <= top else current
		boost = profile.get("rateBoost", p.rateBoost)
		return _RunParams(
			rate=param("rate", minRate, maxRate, p.rate),
			rateBoost=boost if isinstance(boost, bool) else p.rateBoost,
			pitch=param("pitch", minPitch, maxPitch, p.pitch),
			inflection=param("inflection", minInflection, maxInflection, p.inflection),
			volume=param("volume", minVolume, maxVolume, p.volume),
			unvoiced=param("unvoicedVolume", minVolume, maxVolume, p.unvoiced),
			headsize=choice("headsize", 6, p.headsize),
			excitation=choice("excitation", 7, p.excitation),
			# Its volume is its own, set for its own engine, so no loudness offset.
			own="volume" in profile,
		)

	def _volumeParam(self, langId, params=None):
		# The v2 dlls are far quieter than the classic engine (Russian peaks below 20
		# percent of full scale), which is why their default volume is 100 against the
		# classic engine's 85: twelve db apart in this driver's parameter space. When
		# automatic language switching drops a stretch of text on the other engine
		# family, apply that offset so the sentence doesn't change loudness half way.
		# Not to a run with a volume of its own (see _runParams), which was set by ear
		# for that very engine.
		params = params or self._runParams(langId)
		volume = params.volume
		if not params.own and (langId == "classic") != (self._bstLanguage == "classic"):
			volume += -12 if langId == "classic" else 12
		return max(minVolume, min(maxVolume, volume))

	def _engineGains(self, langId, params=None):
		# How the volume and unvoiced volume settings reach one engine: the value for
		# its ~g gain command, the value for its ~u unvoiced gain command, and the
		# linear software gain the wrapper applies to its output on top (in C, soft
		# limited near full scale so a boost can't hard clip).
		#
		# For "none" command mode languages the commands can't be used at all, so the
		# whole volume setting is software gain, following the curve the gain command
		# would (the volume parameter spans -68 to +12). The classic engine takes both
		# commands as they are.
		#
		# The v2 engines take them too, but only down to a point: once gain and
		# unvoiced gain add up to too little, their output breaks into bursts of
		# full-scale static, louder than anything at full volume. Mapped on a long text
		# per build: English, Hebrew and Russian break from a total of -40, German and
		# French from -44, the rest from -48. At the default unvoiced volume that was
		# a volume slider of 35 percent and below; at volume 0 a third of the audio
		# was static. The floor sits well clear of that: at -24 and -28 every build
		# was free of bursts over ten minutes and more of text, with four voices and
		# three rates, and English also with every excitation. So the engine's gain is
		# never sent lower than keeps the total at _v2GainFloor, and what is left of
		# the volume setting is taken off afterwards as software gain, at the measured
		# worth of one gain step.
		# The slider still goes all the way down, the balance between voiced and
		# unvoiced sound stays as set, and only when gain is already at its top is
		# the unvoiced gain itself held up.
		#
		# How loud a v2 engine should be, in decibels over its own output at gain 0:
		# at the top of the slider +12, falling by the worth of one gain step for each
		# step below. The +12 is what puts it level with the classic engine at its
		# default: at the same gain command the v2 builds put out a quarter of the
		# classic engine's amplitude (12.0 dB less, measured at three gains on the same
		# text), which is why their default volume is 100 against 85, twelve steps
		# apart. But twelve of the engine's own steps are worth 9.1 dB, not 12, and its
		# gain command does nothing above +12, so v2 at 100 used to sit 3 dB under
		# classic at 85 with no way up. The software gain makes up that difference.
		# The "none" languages already got a full 12 dB at the top, so they were 3 dB
		# louder than the others there and their slider fell faster (1 dB a step);
		# every v2 language now follows this one curve.
		mode = languages[langId][4]
		params = params or self._runParams(langId)
		volume = self._volumeParam(langId, params)
		unvoiced = params.unvoiced
		if mode == "classic":
			return volume, unvoiced, 1.0
		level = maxVolume - (maxVolume - volume) * _gainStepDb
		if mode == "none":
			return volume, unvoiced, 10.0 ** (level / 20.0)
		gain = min(maxVolume, max(volume, _v2GainFloor - unvoiced))
		unvoiced = max(unvoiced, _v2GainFloor - gain)
		return gain, unvoiced, 10.0 ** ((level - gain * _gainStepDb) / 20.0)

	def _volumeGainFactor(self, langId):
		# The software gain for a language at the current settings; see _engineGains.
		return self._engineGains(langId)[2]

	def initSettings(self):
		# On the very first load of this driver NVDA saves the defaults and never calls
		# loadSettings, so profile snapshots stayed suppressed for that whole session
		# and nothing set per language was remembered. Lift the suppression here too.
		self._loadingSettings = True
		try:
			super().initSettings()
		finally:
			self._loadingSettings = False
			self._suppressProfileSnapshot = False
		self._refreshSettingsRing()

	def _refreshSettingsRing(self):
		# Rebuilds NVDA's synth settings ring from the settings the current language
		# really has. Needed after a language change, and after NVDA has loaded
		# settings: it rebuilds the ring itself during the load, at a moment when the
		# driver is reporting every setting (see _get_supportedSettings).
		if self._loadingSettings:
			return
		try:
			import globalVars
			ring = getattr(globalVars, "settingsRing", None)
			if ring is not None:
				ring.updateSupportedSettings(self)
		except Exception:
			log.debug("bestspeech: could not refresh synth settings ring", exc_info=True)

	def loadSettings(self, onlyChanged = False):
		# We can probably remove this in a bit, we override this to make sure people's excitation setting doesn't break across addon versions.
		self._loadingSettings = True
		self._discardingSettings = not onlyChanged
		try:
			super().loadSettings(onlyChanged)
		finally:
			self._loadingSettings = False
			self._discardingSettings = False
		self._refreshSettingsRing()
		if self.excitation == "0": self.excitation = "3"
		self._suppressProfileSnapshot = False

	def _snapshotProfile(self):
		# Remember the current parameters under the current language.
		profile = {}
		for p in profileParams:
			try:
				profile[p] = getattr(self, p)
			except Exception:
				pass
		self._languageProfiles[self._bstLanguage] = profile
		if not _mayWriteConfig():
			return
		# Written beside the real file and moved over it in one step, so a crash or
		# power loss mid-write can't leave a truncated file (which would read as "no
		# profiles" next time and silently reset every language).
		path = _profilePath()
		tmp = path + ".tmp"
		try:
			with open(tmp, "w", encoding="utf-8") as f:
				json.dump(self._languageProfiles, f, indent="\t")
			os.replace(tmp, path)
		except Exception:
			log.error("Failed to save bestspeech language profiles", exc_info=True)
			try:
				os.remove(tmp)
			except OSError:
				pass

	def _applyProfile(self, langId):
		profile = self._languageProfiles.get(langId)
		if profile is None:
			# First time this language is used; apply just its defaults and keep everything else as is.
			profile = languageDefaults.get(langId, v2LanguageDefaults)
		# Voice first, since setting it resets pitch, inflection and friends.
		if "voice" in profile:
			try:
				self.voice = profile["voice"]
			except Exception:
				pass
		for p in profileParams:
			if p == "voice" or p not in profile:
				continue
			try:
				setattr(self, p, profile[p])
			except Exception:
				pass

	def _set_rate(self, vl):
		self._rate = self._percentToParam(vl,minRate,maxRate)

	def _get_rate(self):
		return self._paramToPercent(self._rate, minRate, maxRate)

	def _set_rateBoost(self, enable):
		self._rateBoost = enable

	def _get_rateBoost(self):
		return self._rateBoost

	def _set_pitch(self, vl):
		self._pitch = self._percentToParam(vl,minPitch,maxPitch)

	def _get_pitch(self):
		return self._paramToPercent(self._pitch, minPitch, maxPitch)

	def _set_volume(self, vl):
		self._volume = self._percentToParam(vl,minVolume,maxVolume)

	def _get_volume(self):
		return self._paramToPercent(self._volume, minVolume, maxVolume)

	def _set_unvoicedVolume(self, vl):
		self._unvoicedVolume = self._percentToParam(vl,minVolume,maxVolume)

	def _get_unvoicedVolume(self):
		return self._paramToPercent(self._unvoicedVolume, minVolume, maxVolume)

	def _set_inflection(self, vl):
		self._inflection = self._percentToParam(vl,minInflection,maxInflection)

	def _get_inflection(self):
		return self._paramToPercent(self._inflection, minInflection, maxInflection)

	@staticmethod
	def _choice(vl, low, high):
		# Headsize and excitation are string choices ("1" to "6", "1" to "7"). Anything
		# outside the offered list (a hand-edited config, an older value) falls back to
		# "1", as a string: an int there didn't match any choice in the settings panel.
		try:
			n = int(vl)
		except (TypeError, ValueError):
			return "1"
		return str(n) if low <= n <= high else "1"

	def _set_headsize(self, vl):
		self._headsize = self._choice(vl, 1, 6)

	def _get_headsize(self):
		return self._headsize

	def _get_availableHeadsizes(self):
		return { str(i): StringParameterInfo(str(i), str(i)) for i in range(1, 7)}

	def _set_excitation(self, vl):
		# Excitation 0 is a value older versions stored by mistake; see loadSettings.
		self._excitation = "3" if str(vl) == "0" else self._choice(vl, 1, 7)

	def _get_excitation(self):
		return self._excitation

	def _get_availableExcitations(self):
		return { str(i): StringParameterInfo(str(i), str(i)) for i in range(1,8)}

	def _set_numberProcessing(self, val):
		self._numberProcessing = bool(val)

	def _get_numberProcessing(self):
		return self._numberProcessing

	def _set_abbreviations(self, val):
		self._abbreviations = bool(val)

	def _get_abbreviations(self):
		return self._abbreviations

	def _set_phrasePrediction(self, val):
		self._phrasePrediction = bool(val)

	def _get_phrasePrediction(self):
		return self._phrasePrediction

	def _set_textCommands(self, val):
		self._textCommands = bool(val)

	def _get_textCommands(self):
		return self._textCommands

	def _set_latinvoice(self, val):
		# Tolerates a value that arrives as text from a config file.
		if isinstance(val, str):
			val = val.strip().lower() not in ("", "false", "0", "no", "off")
		val = bool(val)
		changed = val != self._latinVoice
		self._latinVoice = val
		# The language combo box comes and goes with this; the settings ring has to
		# be told (the dialog is refreshed by _patchVoicePanelLatinToggle).
		if changed:
			self._refreshSettingsRing()

	def _get_latinvoice(self):
		return self._latinVoice

	def _set_latinlanguage(self, vl):
		# Kept as given even when that build isn't present right now, so a dll that is
		# missing for a while doesn't lose the choice; _resolvedLatinLanguage falls back.
		self._latinLanguage = vl if isinstance(vl, str) and vl else "auto"

	def _get_latinlanguage(self):
		# The language really in use, so the combo box always shows a real entry.
		return self._resolvedLatinLanguage() or "auto"

	def _get_availableLatinlanguages(self):
		return self._latinLanguages

	def _resolvedLatinLanguage(self):
		# The language chosen for Latin text, or if that one isn't present (or nothing
		# was chosen), an English build as always: a v2 one before the classic engine,
		# since it shares the other v2 engines' sample rate, so the words flow through
		# one audio player with no wait at each change of engine. Failing English, the
		# first Latin-script language there is.
		if self._latinLanguage in self._latinLanguages:
			return self._latinLanguage
		english = [l for l in self._latinLanguages if languages[l][2] == "en"]
		for l in english:
			if l != "classic":
				return l
		if english:
			return english[0]
		return next(iter(self._latinLanguages), None)

	def _latinEngineFor(self, langId):
		# The language whose engine speaks the Latin stretches of text for langId, or
		# None if langId reads Latin itself, the user turned this off, or there is no
		# Latin-script dll to do it.
		if not self._latinVoice or not _bst_translit.hasRules(_baseLanguage(langId)):
			return None
		return self._resolvedLatinLanguage()

	def _set_bstlanguage(self, vl):
		if vl not in self._availableBstLanguages or vl == self._bstLanguage:
			return
		self._interruptSpeech()
		# The language being left has its current values remembered as its profile,
		# except when it is Cancel in the voice settings that moves us: NVDA then
		# reloads the saved settings over the current ones, so the values being left
		# are the very ones being thrown away. A language tried out in the dialog,
		# with a slider moved and then cancelled, used to come back with the cancelled
		# value. A configuration profile switch also arrives through NVDA's settings
		# loading, but what was set on the language being left there is real, and is
		# kept.
		if not self._suppressProfileSnapshot and not self._discardingSettings:
			self._snapshotProfile()
		self._bstLanguage = vl
		self._applyProfile(vl)
		# Applying a profile changes voice, rate, pitch, volume and more, but NVDA's
		# settings ring writes only the one key it changed (the language) to config.
		# The other language's values stayed there, and the next thing to reload
		# settings (Cancel in the Speech settings, any configuration profile switch)
		# put them onto this language, from where they were saved as its profile.
		# NVDA handles the same problem for voice by saving everything after a voice
		# change made from the ring; do likewise. Not while NVDA is loading settings
		# into us (config is the source then), and not for a change made in the
		# settings dialog, which must stay undoable by its Cancel button and saves
		# everything itself on OK.
		if not (self._loadingSettings or self._dialogChange or self._suppressProfileSnapshot):
			try:
				self.saveSettings()
			except Exception:
				log.debug("bestspeech: could not save settings after language change", exc_info=True)
		# The synth settings ring builds its list of settings once per synth load, so
		# without a poke it keeps offering settings the new language just hid (e.g.
		# headsize on a v2 language). The dialog reads supportedSettings fresh and is
		# refreshed by our StringDriverSettingChanger patch; the ring needs this.
		self._refreshSettingsRing()
		# Warming up the new language's engine runs on the background thread, where all
		# other engine access happens, so we can never load a dll under an in-progress
		# utterance. The engine we were using stays loaded and is reused if the user (or
		# automatic language switching) comes back to it.
		self._queue(self._initEngine)

	def _get_bstlanguage(self):
		return self._bstLanguage

	def _get_availableBstlanguages(self):
		return self._availableBstLanguages

	def _get_language(self):
		return languages[self._bstLanguage][2]

	def _get_availableLanguages(self):
		# NVDA asks the synthesizer which languages it can speak to decide whether a
		# stretch of text needs the "not supported" report. Without this the base
		# implementation collects the language of each VoiceInfo, which this driver
		# leaves unset (voices are speaker characters, not languages), so every
		# language came back unsupported and nothing ever switched.
		return {languages[langId][2] for langId in self._availableBstLanguages}

	def _languageForNvdaLang(self, lang):
		# Maps the language code NVDA reports for a stretch of text onto one of the
		# engine languages we have a dll for. There is one dll per language, so dialects
		# are matched on their base code (en_GB and en_US are both just English), and
		# anything we can't speak stays on the selected language.
		if not lang:
			return self._bstLanguage
		base = lang.replace("-", "_").split("_")[0].lower()
		# Stay put when the selected language already speaks it, so an English stretch in
		# a French document doesn't jump off whichever English engine the user chose.
		if languages[self._bstLanguage][2] == base:
			return self._bstLanguage
		# Where Latin stretches already go to an engine of the language NVDA marks this
		# stretch as (the English build chosen for Latin text, say), the stretch goes to
		# that same build, so there is one voice for that language, not two.
		latinLang = self._latinEngineFor(self._bstLanguage)
		if latinLang is not None:
			if languages[latinLang][2] == base:
				return latinLang
			# Another language was chosen for Latin text; English text still prefers a
			# 2006 build over the classic engine here, as it did before that choice
			# existed (see _resolvedLatinLanguage).
			if base == "en":
				english = [l for l in self._availableBstLanguages if languages[l][2] == "en" and l != "classic"]
				if english:
					return english[0]
		for langId in self._availableBstLanguages:
			if languages[langId][2] == base:
				return langId
		return self._bstLanguage

	def _set_voice(self, vl):
		if not vl in voices: return
		self._voice = vl
		# set voice parameters
		for p in voices[vl]:
			if not hasattr(self, p): continue
			try:
				minimum = globals()[f"min{p.title()}"] if not "Volume" in p else globals()["minVolume"]
				maximum = globals()[f"max{p.title()}"] if not "Volume" in p else globals()["maxVolume"]
				setattr(self, p, self._paramToPercent(voices[vl][p], minimum, maximum))
			except KeyError:
				setattr(self, p, voices[vl][p])

	def _get_voice(self):
		return self._voice

	def _getAvailableVoices(self):
		return {v: VoiceInfo(v, v) for v in voices}

	# Thousands separator used by number processing, per language. The classic/English
	# frontends read comma groups naturally; European frontends treat the comma as a
	# decimal mark, so they get the dot (or space) their locale groups with instead.
	_numberSeparators = {"ger": ".", "dut": ".", "ita": ".", "spa": ".", "por": ".", "gre": ".", "fre": " ", "pol": " ", "rus": " "}

	# Spoken word for the decimal point, per language. The engines treat a dot between
	# digits as sentence punctuation ("7.1" becomes "seven. <pause> one"), so decimals
	# are rewritten as words before any other processing. Also covers version strings
	# and IP addresses, which read as "2026 point 1 point 4" style.
	_decimalWords = {
		"classic": "point", "eng": "point", "spa": "punto", "fre": "virgule",
		"ger": "Komma", "ita": "virgola", "por": "vírgula", "dut": "komma",
		"pol": "przecinek", "rus": "запятая",
		"gre": "κόμμα", "heb": "נקודה",
		"jpn": "てん",
	}

	# Spoken word for a dash between two numbers ("pages 10–20"), per language.
	_rangeWords = {
		"eng": "to", "spa": "a", "fre": "à", "ger": "bis", "ita": "a", "por": "a",
		"dut": "tot", "pol": "do", "rus": "до", "gre": "έως", "heb": "עד", "jpn": "から",
	}

	# Dots between digits. Not all are decimal points: a date is written day.month.year,
	# and some languages group thousands with a dot ("1.250.000"). Those are matched
	# whole, ahead of the single dot, so that their dots are never seen on their own.
	_digitDotsRe = re.compile(
		r"(?<!\w)(?<!\d[.,])(?P<date>(?:0?[1-9]|[12]\d|3[01])\.(?:0?[1-9]|1[0-2])\.\d{4})(?!\w|\.\d)"
		r"|(?<!\w)(?<!\d[.,])(?P<groups>[1-9]\d{0,2}(?:\.\d{3})+)(?!\w|\.\d)"
		r"|(?<=\d)\.(?=\d)")

	def _normalizeDecimals(self, text, langId):
		base = _baseLanguage(langId)
		word = f" {self._decimalWords.get(base, 'point')} "
		dates = base not in ("classic", "eng")
		grouped = self._numberSeparators.get(base) == "."
		# The engines read dates and thousands groups properly as they are written. Where
		# digits are turned into words here instead (see _bst_numbers), the dots have to
		# go, or each group would be read as a number of its own.
		inWords = languages[langId][4] == "none"
		def repl(m):
			found = m.group(0)
			if m.group("date") and dates:
				return found.replace(".", " ") if inWords else found
			if m.group("groups") and grouped:
				# "192.168.100.200" is an IP address, "1.250.000.000" is not.
				parts = found.split(".")
				if len(parts) != 4 or any(int(p) > 255 or (len(p) > 1 and p[0] == "0") for p in parts):
					return found.replace(".", "") if inWords else found
			return found.replace(".", word)
		return self._digitDotsRe.sub(repl, text)

	def _formatNumbers(self, text, langId):
		sep = self._numberSeparators.get(_baseLanguage(langId), ",")
		def replace_num(m):
			digits = m.group(0)
			# A number written with a leading zero is a code, not a quantity (a zip
			# code, a part number), and grouping it through int() dropped the zeros:
			# "02134" was sent as "2,134". Past 16 digits it is not a quantity anyone
			# reads as one either (it is a post or status id in a link), and the
			# classic engine can't take it grouped: from 17 digits up a grouped number
			# makes it drop the whole rest of the utterance, so "re: <link to a
			# status>" was read as just "re". Ungrouped it reads fine. Past 4300
			# int() would also refuse the string outright. Both are left as written.
			if digits[0] == "0" or len(digits) > 16:
				return digits
			grouped = format(int(digits), ",")
			return grouped if sep == "," else grouped.replace(",", sep)
		return re.sub(r"\b\d{5,}\b", replace_num, text)

	def _pitchValue(self, multiplier=1.0, pitch=None):
		# The deeper character of the v2 voices was a misdeclared sample rate, which the
		# wrapper corrects by playing them at 10800hz; at that rate their pitch matches
		# the classic engine, so pitch values pass through unscaled here.
		return int((self._pitch if pitch is None else pitch) * multiplier)

	def _commandPitchValue(self, item, pitch=None):
		# The pitch a PitchCommand (NVDA's raised pitch for capitals) asks for, as an
		# engine value. NVDA works the multiplier out by dividing by the configured
		# pitch, so at pitch 0 percent reading it raises ZeroDivisionError (and the
		# misspelled except clause that used to sit here turned that into a NameError
		# out of speak() for every capital letter); the command's offset in percent
		# is used instead then. The result is held inside the range the pitch setting
		# itself covers: the multiplier applies to the raw engine value, and on the
		# low voices it asked for pitches several times past the top of that range
		# (dracula at its default: ~f1457 against a maximum of 413). pitch is the base
		# pitch of the run it lands in (see _runParams), which the rise is relative to.
		base = self._pitch if pitch is None else pitch
		try:
			value = self._pitchValue(item.multiplier, base)
		except Exception:
			percent = max(0, min(100, self._paramToPercent(base, minPitch, maxPitch) + getattr(item, "offset", 0)))
			value = self._percentToParam(percent, minPitch, maxPitch)
		return max(minPitch, min(maxPitch, value))

	def speak(self, speechSequence):
		# Stamped with the cancel count as of now, on NVDA's thread: a cancel that
		# arrives any time after this line cancels this utterance, even if the speech
		# thread has already picked it up (see cancel).
		gen = self._cancelGen
		try:
			batch = self._buildBatch(speechSequence)
		except Exception:
			# NVDA has already registered this utterance's indexes and is waiting for
			# them, so whatever went wrong preparing the text, they still get reported.
			log.error("bestspeech: could not prepare an utterance", exc_info=True)
			batch = [(self._bstLanguage, None, [item.index for item in speechSequence if isinstance(item, IndexCommand)], 1.0)]
		self._queue(self._speakBg, batch, gen)

	def _buildBatch(self, speechSequence):
		# Automatic language switching hands us LangChangeCommands part way through the
		# sequence. Split it into runs of a single engine language; each run is built and
		# synthesized on its own engine, in order, by the background thread.
		#
		# The Russian and Greek engines have no Latin letters at all. Unless that is
		# turned off, the Latin stretches of their text are split off the same way and
		# go to an English engine (see _latinEngineFor), so a program's name or a link
		# inside a Russian sentence is spoken by the English voice at the same rate
		# and pitch. Whatever Latin still reaches such an engine is transliterated in
		# _buildRun, as before.
		runs = []
		langId = self._bstLanguage   # the language NVDA's commands have selected
		runLang = langId             # the engine the run being collected goes to
		latinLang = self._latinEngineFor(langId)
		items = []
		# A pitch change (NVDA's raised pitch for a capital) comes just before the text it
		# is for. Where Latin stretches are split off, that text may go to another engine
		# than the run being collected, and the change used to stay behind on the old
		# run: a capital Latin letter in Russian text was read at the plain pitch. It is
		# held here and goes with the next text, wherever that goes; anything else that
		# comes first puts it back where it was.
		heldPitch = []
		for item in speechSequence:
			if latinLang is not None and isinstance(item, PitchCommand):
				heldPitch.append(item)
				continue
			if heldPitch and not (latinLang is not None and isinstance(item, str)):
				items.extend(heldPitch)
				heldPitch = []
			if isinstance(item, LangChangeCommand):
				langId = self._languageForNvdaLang(item.lang)
				latinLang = self._latinEngineFor(langId)
				if langId != runLang:
					if items:
						runs.append((runLang, items))
						items = []
					runLang = langId
				continue
			if latinLang is not None and isinstance(item, str):
				joined = False
				for isLatin, part in _splitLatin(item):
					# Spaces and punctuation alone stay with the engine in use, so
					# "Word (Excel)" is one English run, not three.
					target = latinLang if isLatin else (langId if any(ch.isalnum() for ch in part) else runLang)
					if target != runLang:
						if items:
							runs.append((runLang, items))
							items = []
						runLang = target
						joined = False
					if heldPitch:
						items.extend(heldPitch)
						heldPitch = []
						joined = False
					# Pieces of this one string that stay on one engine are put back
					# together as they were written.
					if joined:
						items[-1] += part
					else:
						items.append(part)
						joined = True
				continue
			if BreakCommand is not None and isinstance(item, BreakCommand):
				# A pause of a given length, e.g. the wait NVDA puts between a
				# character and its delayed description ("a", one second, "alfa"). The
				# engines have no command for it, so the text is split here and the
				# speech thread plays silence between the two halves. It used to be
				# dropped, which ran the two together.
				if items:
					runs.append((runLang, items))
					items = []
				runs.append((None, item.time))
				continue
			items.append(item)
		items.extend(heldPitch)
		if items or not runs:
			runs.append((runLang, items))
		batch = []
		charMode = False
		for runLang, runItems in runs:
			if runLang is None:
				# A pause; its "text" is the length in milliseconds.
				batch.append((None, runItems, [], 1.0))
				continue
			text, idx, charMode, outputGain = self._buildRun(runLang, runItems, charMode)
			batch.append((runLang, text, idx, outputGain))
		return batch

	def _buildRun(self, langId, items, charMode=False):
		# Turns one single-language run of a speech sequence into the text to hand that
		# language's engine, plus the indexes it contains. Character mode is carried in
		# and out because a language change can land in the middle of spelled text.
		# A run with nothing to say (a lone index, or a language change NVDA reports but
		# never puts text in) comes back with text None, so it can't cost an engine load.
		cmdMode = languages[langId][4]
		useCommands = cmdMode != "none"
		# The settings this run is spoken with; see _runParams.
		params = self._runParams(langId)
		lst = ["~n10,0]" if self._abbreviations else "~n10,1]", "~~1,0]" if self._phrasePrediction else "~~1,1]"] if useCommands else []
		if charMode and useCommands: lst.append("~n1,1]")
		idx = []
		spoken = False
		char_mode_on = charMode
		pitch_modified = False
		# Russian and Greek drop Latin letters silently; their text is rewritten in the
		# engine's own alphabet (see _bst_translit). Done per text item, before the
		# commands are joined in, since the commands are Latin letters too.
		translitLang = _baseLanguage(langId) if _bst_translit.hasRules(_baseLanguage(langId)) else None
		rusBrackets = _baseLanguage(langId) == "rus"
		textCommands = useCommands and self._textCommands
		for item in items:
			if isinstance(item, str):
				# Odd parts are commands the text carries (see _textCommandRe), passed on
				# as they are; even parts are text.
				parts = _textCommandRe.split(item) if textCommands else (item,)
				for n, part in enumerate(parts):
					if n % 2:
						lst.append(part.replace(" ", ""))
						continue
					part = _plainText(part)
					# See _rusSafeBrackets: a ")" would cut this utterance short and put the
					# next one on the engine's default settings.
					if rusBrackets:
						part = _rusSafeBrackets(part)
					spoken = spoken or bool(part.strip())
					if translitLang:
						part, changed = _bst_translit.transliterate(part, translitLang, spell=char_mode_on)
						# A spelled Latin letter arrives as its letter name ("эйч" for h),
						# which the engine's spelling mode would spell again letter by letter.
						if changed and char_mode_on and useCommands:
							lst.append("~n1,0]")
					lst.append(part)
				if char_mode_on:
					if useCommands: lst.append("~n1,0]")
					char_mode_on = False
				if pitch_modified:
					if useCommands: lst.append(f"~f{self._pitchValue(pitch=params.pitch)}]")
					pitch_modified = False
			elif isinstance(item, IndexCommand):
				idx.append(item.index)
			elif isinstance(item,CharacterModeCommand):
				char_mode_on = bool(item.state)
				if useCommands: lst.append("~n1,1]" if char_mode_on else "~n1,0]")
			elif isinstance(item,PitchCommand):
				if useCommands: lst.append(f"~f{self._commandPitchValue(item, params.pitch)}]")
		text = " ".join(lst)
		# Collapse whitespace runs: layout padding counts toward the v2 dlls' 128 byte
		# phrase buffer, needlessly forcing mid-sentence chunk cuts (and their pauses).
		text = re.sub(r"\s{2,}", " ", text)
		text = self._normalizeDecimals(text, langId)
		if cmdMode != "classic":
			# Two v2 frontend quirks. Its normalizer expands apostrophe-s into "is",
			# so possessives read as "Ivan is"; dropping just the apostrophe gives the
			# identical-sounding plain form (Ivans, lets). Where apostrophe-s really
			# is "is" (he's, that's, it's) the expansion is right, so those words keep
			# it. And dashes are vocalized as a stray "oo": a dash between numbers is a
			# range and is read as the language's word for "to", anywhere else a comma
			# is what a dash means in prose. NVDA still announces the symbol name at
			# higher punctuation levels before text ever reaches us.
			text = re.sub(r"\b(\w+)['’]s\b", lambda m: m.group(0) if m.group(1).lower() in _isContractions else m.group(1) + "s", text)
			text = re.sub(r"(?<=\d)\s*[–—]\s*(?=\d)", f" {self._rangeWords.get(_baseLanguage(langId), 'to')} ", text)
			text = re.sub(r"\s*[–—―]+\s*", ", ", text)
			# Typographic quotes and friends; see _v2PunctTable for why these must
			# not reach a v2 engine ("O diaeresis" announcements).
			text = text.translate(_v2PunctTable)
		if cmdMode == "none":
			# These languages' frontends can't read digits (Japanese and Greek drop them
			# entirely, Polish only spells them); convert numbers to words in Python.
			# With number processing off, digits are still made audible, just read out
			# individually rather than as full numbers.
			text = _bst_numbers.localizeNumbers(text, _baseLanguage(langId), self._numberProcessing)
		elif self._numberProcessing:
			text = self._formatNumbers(text, langId)
		# The gain commands and the software gain that completes them are worked out
		# together, here, and travel with the run: the two only add up to the volume
		# setting as a pair, and the run is spoken later, on another thread.
		volume, unvoiced, outputGain = self._engineGains(langId, params)
		if cmdMode == "classic":
			text = f"~r{params.rate}]~e{params.excitation}]~v{params.headsize}]~f{params.pitch}]~g{volume}]~u{unvoiced}]~h{params.inflection}]{text} ~|"
		elif cmdMode == "tilde":
			# These dlls ignore ~v (headsize) and ~h (inflection); don't send them at all,
			# so values lingering in nvda.ini from classic sessions can never leak in here.
			text = f"~r{params.rate}]~e{params.excitation}]~f{self._pitchValue(pitch=params.pitch)}]~g{volume}]~u{unvoiced}]{text} ~|"
		# "none" mode: plain text only. Rate is applied via sonic in the speak path and
		# volume via the player; anything else would be read aloud or vocalized as junk.
		return (text if spoken else None), idx, char_mode_on, outputGain

	# The engine's measured ~r response (speed factor relative to ~r0), identical within
	# a few percent on the classic and v2 builds. The documented "percentage of normal
	# speed" only holds for slow rates; at the fast end the engine compresses hard
	# (~r-90 is 2.7x, nowhere near the 10x a naive 100/(100+r) mapping suggests), so
	# "none" command mode languages must follow this curve or they run absurdly fast.
	_rateCurve = ((200, 0.371), (100, 0.539), (0, 1.0), (-45, 1.660), (-61, 2.113), (-90, 2.711))

	def _rateMultiplier(self, langId):
		# Rate boost quadruples speed via sonic on every engine. For "none" command mode
		# languages the engine's own ~r rate command can't be used either, so the whole
		# rate setting is realized through sonic, following the engine's own curve. A
		# multiplier of ~1 is returned as exactly 1.0 so sonic stays fully bypassed at
		# the neutral rate (bare, unprocessed engine output).
		params = self._runParams(langId)
		mult = 4.0 if params.rateBoost else 1.0
		if languages[langId][4] == "none":
			r = params.rate
			pts = self._rateCurve
			if r >= pts[0][0]:
				speed = pts[0][1]
			elif r <= pts[-1][0]:
				speed = pts[-1][1]
			else:
				for (r1, s1), (r2, s2) in zip(pts, pts[1:]):
					if r2 <= r <= r1:
						speed = s1 + (s2 - s1) * (r1 - r) / (r1 - r2)
						break
			if abs(speed - 1.0) < 0.02:
				speed = 1.0
			mult *= speed
		return max(0.3, min(8.0, mult))

	def _speakBg(self, batch, gen=None):
		if gen is None:
			gen = self._cancelGen
		utt = _Utterance(self, gen, [index for run in batch for index in run[2]])
		if utt.cancelled():
			if gen in self._selfCancelled:
				utt.settle()
			return
		self.speaking = True
		self._currentUtterance = utt
		try:
			self._speakUtterance(batch, utt)
		except Exception:
			# A player that can't open, an engine fault, a helper gone for good: say so
			# in the log and settle up with NVDA, or it waits for these indexes forever.
			log.error("bestspeech: utterance failed part way", exc_info=True)
			utt.finish()
		finally:
			if utt.cancelled():
				# NVDA stopped the players on its own thread, but a block this thread
				# had already decided to feed may have landed after that stop; audio
				# fed to a stopped player plays. Stop again from here, after our last
				# feed, so no scrap of a cancelled utterance is left to be heard.
				self._stopPlayers()
				if gen in self._selfCancelled:
					utt.settle()
			self._currentUtterance = None

	def _speakUtterance(self, batch, utt):
		# Speaks the runs of one utterance back to back. Runs can land on engines with
		# different sample rates (the classic engine is 11025 hz, the v2 dlls 10800), so
		# each rate has its own player and the previous one is drained before the next
		# starts, or the two halves of the sentence would play over each other.
		# As a dirty hack to make indent nav beeps mostly work, indicate that we've reached the first index immedietly.
		if sum(len(run[2]) for run in batch) > 1:
			for langId, text, idx, outputGain in batch:
				if idx:
					utt.report(idx[:1])
					break
		player = None
		# Whether this utterance has put audio on the current player. A report is only
		# handed to a player that has: one that isn't playing never calls back.
		fed = False
		pendingIdx = []
		for langId, text, idx, outputGain in batch:
			if utt.cancelled(): return
			if langId is None:
				# A pause. One before any speech goes on the selected language's player.
				if player is None:
					engine = self._getEngine(self._bstLanguage)
					if engine is not None:
						player = self._getPlayer(engine.sampleRate)
				if player is not None and self._feedSilence(player, text, utt):
					fed = True
				continue
			pendingIdx.extend(idx)
			if text is None: continue
			engine = self._getEngine(langId)
			if engine is None: continue
			# Starting an engine can take long enough for a cancel to land during it.
			if utt.cancelled(): return
			nextPlayer = self._getPlayer(engine.sampleRate)
			if player is not None and nextPlayer is not player:
				player.idle()
				# So can waiting out the previous player.
				if utt.cancelled(): return
				fed = False
			player = nextPlayer
			if self._speakRun(engine, text, player, utt, outputGain):
				fed = True
			if utt.cancelled(): return
			if pendingIdx:
				self._whenPlayed(player, fed, lambda idx=pendingIdx: utt.report(idx))
				pendingIdx = []
		if player is None:
			# Nothing could be synthesized, but NVDA still has to hear that we're done.
			utt.finish()
			return
		self._whenPlayed(player, fed, utt.finish)
		player.idle()
		log.debug("BSTDBG speakBg idle done")

	def _whenPlayed(self, player, fed, callback):
		# Calls back when playback reaches this point: through the player if this
		# utterance has audio on it, directly if it has none. A zero length feed to a
		# player that isn't playing only parks the callback (NVDA's wasapi.cpp fires
		# them from a playing stream alone), and almost every utterance starts on a
		# stopped one, so an utterance that produced no audio would never report.
		if fed:
			self._feed(player, b"", 0, onDone=callback)
		else:
			callback()

	def _feedSilence(self, player, ms, utt):
		# Plays a pause of the given length. Fed a tenth of a second at a time, since
		# feed blocks while the player's buffer is full and a cancel should cut a long
		# pause short. Returns True if any was fed.
		rate = next((r for r, p in self._players.items() if p is player), 11025)
		try:
			remaining = int(rate * max(0, int(ms)) / 1000) * 2
		except (TypeError, ValueError):
			return False
		piece = bytes(rate // 10 * 2)
		fed = False
		while remaining > 0 and not utt.cancelled():
			block = piece if remaining >= len(piece) else piece[:remaining]
			self._feed(player, block, len(block))
			remaining -= len(block)
			fed = True
		return fed

	def _feed(self, player, data, size, onDone=None):
		# WavePlayer.feed has had two shapes. Current NVDA takes (data, size, onDone)
		# and accepts a pointer as data; older releases this addon's manifest still
		# admits (2021.1 for one) took (data, onDone) and bytes only. Called the new
		# way there, the size landed in onDone and a callback given by keyword raised
		# TypeError, so nothing was ever spoken. Ask the player which it is, once.
		if self._feedTakesSize is None:
			try:
				self._feedTakesSize = "size" in inspect.signature(player.feed).parameters
			except (TypeError, ValueError):
				self._feedTakesSize = True
		if self._feedTakesSize:
			if onDone is not None:
				player.feed(data, size, onDone=onDone)
			else:
				player.feed(data, size)
			return
		if not isinstance(data, (bytes, bytearray)):
			data = ctypes.string_at(data, size)
		if onDone is not None:
			player.feed(data, onDone=onDone)
		else:
			player.feed(data)

	def _speakRun(self, engine, text, player, utt, outputGain):
		# Synthesizes one run on its engine and feeds the player. Returns True if any
		# audio was fed.
		if engine.outOfProcess:
			return self._speakRun_helper(engine, text, player, utt, outputGain)
		return self._speakRun_dll(engine, text, player, utt, outputGain)

	def _speakRun_dll(self, engine, text, player, utt, outputGain):
		fed = [False]
		fault = []
		@bst_async_callback
		def on_audio(data, size, user):
			if utt.cancelled(): return False
			# An exception can't cross the engine's stack; carry it out by hand.
			try:
				if size > 0:
					self._feed(player, data, size)
					fed[0] = True
			except Exception as e:
				fault.append(e)
				return False
			return True
		txt = _encodeFor(engine, text.translate(self.table))
		self.dll.bst_set_output_gain(c_void_p(engine.handle), c_float(outputGain))
		self.dll.bst_speak_async(engine.handle, on_audio, None, txt, -1, 0, c_float(self._rateMultiplier(engine.langId)), 0)
		if fault:
			raise fault[0]
		return fed[0]

	def _speakRun_helper(self, engine, text, player, utt, outputGain):
		# Restart the helper if it died unexpectedly, or if an earlier restart failed
		# and left none (that engine stays silent until a restart succeeds).
		helper = engine.helper
		if (helper is None or helper.poll() is not None) and not engine.restartHelper():
			return False
		txt = _encodeFor(engine, text.translate(self.table))
		if not txt:
			# Nothing left to say (the run was only invisible format characters, which
			# the text fitting drops). The helper can't be sent an empty SPEAK.
			return False
		rate_mult = self._rateMultiplier(engine.langId)
		gain = outputGain
		log.debug(f"BSTDBG speakBg start lang={engine.langId} len={len(txt)} mult={rate_mult}")
		if not engine.sendSpeak(txt, rate_mult, gain):
			return False
		# Read audio chunks until end-of-utterance sentinel (chunk_len == 0).
		fed = discarded = 0
		fault = None
		eof = False
		helper = engine.helper
		while True:
			hdr = engine.readExact(4)
			if hdr is None:
				log.debug("BSTDBG speakBg helper eof mid-utterance")
				eof = True
				break
			chunk_len = struct.unpack('<I', hdr)[0]
			if chunk_len == 0:
				break
			chunk = engine.readExact(chunk_len)
			if chunk is None:
				log.debug("BSTDBG speakBg helper eof mid-chunk")
				eof = True
				break
			if fault is None and not utt.cancelled():
				# If the player fails, keep reading to the sentinel regardless: audio
				# left in the pipe would be taken for the next utterance's.
				try:
					self._feed(player, chunk, len(chunk))
					fed += len(chunk)
				except Exception as e:
					fault = e
					engine.cancel()
			else:
				discarded += len(chunk)
		log.debug(f"BSTDBG speakBg sentinel fed={fed} discarded={discarded} cancelled={utt.cancelled()}")
		if eof and engine.helper is helper:
			# The helper died or was ended by the watchdog part way. Its exit may not
			# show in poll() yet, so don't leave the next utterance to find out from a
			# failed write: drop it now and the next one starts a fresh helper.
			engine._discardHelper()
		if fault is not None:
			raise fault
		return fed > 0

	def terminate(self):
		# NVDA calls terminate with no guard around it when switching synthesizers, so
		# an exception from here aborts the switch. Nothing below may raise.
		# Remember this language's parameters for next session before shutting down.
		try:
			if not self._suppressProfileSnapshot:
				self._snapshotProfile()
		except Exception:
			log.error("bestspeech: could not save the language profile", exc_info=True)
		try:
			self.cancel()
		except Exception:
			log.error("bestspeech: cancel failed during terminate", exc_info=True)
		self._shutdown()

	def _shutdown(self):
		# Ends the speech thread, the engines and the players.
		self._cancelGen += 1
		self._bgQueue.put((None, None, None))
		# Kill the helpers before joining the background thread: if an engine ever hangs
		# mid-utterance, the background thread is blocked reading that helper's stdout,
		# and joining it first would deadlock NVDA (observed as a lockup when switching
		# synthesizers). Killing the helper gives that read EOF. That includes a helper
		# still starting up, which is not in the cache yet.
		engines = self._loadedEngines()
		if self._startingEngine is not None:
			engines.append(self._startingEngine)
		for engine in engines:
			engine.kill()
		# Bounded all the same: better to leave a stuck thread behind than to freeze.
		self.bgThread.join(_shutdownWait)
		stuck = self.bgThread.is_alive()
		if stuck:
			log.error("bestspeech: the speech thread did not end; leaving it behind")
		# Whatever the thread started while it wound down is in the cache by now.
		with self._enginesLock:
			engines.extend(e for e in self._engines.values() if e not in engines)
			self._engines.clear()
		for engine in engines:
			# An in-process engine can't be freed under a thread still inside it.
			if stuck and not engine.outOfProcess:
				continue
			try:
				engine.close()
			except Exception:
				log.debug("bestspeech: error closing an engine", exc_info=True)
		for player in list(self._players.values()):
			try:
				player.close()
			except Exception:
				pass
		self._players.clear()

	def _stopPlayers(self):
		for player in list(self._players.values()):
			try:
				player.stop()
			except Exception:
				# NVDA's stop raises when the audio device refuses; that must not turn
				# a cancel (or the terminate that calls it) into an exception.
				log.debug("bestspeech: could not stop a player", exc_info=True)

	def cancel(self):
		log.debug("BSTDBG cancel")
		self._dropSpeech()

	def _interruptSpeech(self):
		# A cancel the driver starts by itself, to change language under speech in
		# progress. NVDA knows nothing of it and still waits for the indexes of every
		# utterance it handed over (a say all whose configuration profile switches
		# language would stall there), so each one cut short is settled: the one
		# being spoken, the ones still queued, and through _selfCancelled one the
		# speech thread has taken off the queue but not yet begun.
		gen = self._cancelGen
		self._selfCancelled.add(gen)
		if len(self._selfCancelled) > 32:
			self._selfCancelled = {gen}
		current = self._currentUtterance
		dropped = self._dropSpeech()
		if current is not None:
			current.settle()
		for func, args, kwargs in dropped:
			_Utterance(self, gen, [index for run in args[0] for index in run[2]]).settle()

	def _dropSpeech(self):
		# Cancels the utterance in progress and those queued; returns the queued ones.
		# Cancels are counted, and every utterance carries the count from when NVDA
		# handed it over. With a plain flag, an utterance the speech thread had taken
		# off the queue but not yet started would set the flag back and be spoken in
		# full after the very cancel meant for it.
		self._cancelGen += 1
		self.speaking = False
		# Drop the utterances still queued. Anything else waiting there (an engine
		# warmup after a language switch) is put back.
		kept = []
		dropped = []
		while True:
			try:
				item = self._bgQueue.get_nowait()
			except queue.Empty:
				break
			self._bgQueue.task_done()
			(dropped if item[0] == self._speakBg else kept).append(item)
		for item in kept:
			self._bgQueue.put(item)
		self._stopPlayers()
		# Any loaded engine could be the one mid-utterance; the cancel is cheap and a
		# no-op for the idle ones.
		for engine in self._loadedEngines():
			engine.cancel()
		return dropped

	def pause(self, switch):
		for player in list(self._players.values()):
			player.pause(switch)
