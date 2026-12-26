# Text whose audio is mostly pauses, text with nothing left to say, and the C API's
# empty result.
#
# The 2006 engines keep an utterance's audio in a ring of about 24 seconds; an utterance
# that outgrows it loses its start, which at the scale of one Say_TTS call means almost
# all of it. The chunker keeps each call inside the ring by weighing what it sends, and
# a paragraph of short sentences once got through it whole: each sentence end was
# counted as one character while its pause costs the ring as much as 5 to 13. English
# went silent from 13 sentences on, Dutch and Portuguese from 12.
import sys, os, ctypes
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import driver_harness as h

B = h.bestspeech
I = h.IndexCommand
SENTENCE = {
	"eng": "He nodded", "ger": "Er nickte", "fre": "Il sourit", "spa": "Ella sonrió", "ita": "Lui annuì",
	"dut": "Hij knikte", "por": "Ele sorriu", "rus": "Он кивнул", "gre": "Εκείνος γέλασε", "pol": "On kiwnął",
	"heb": "הוא הנהן", "jpn": "彼はうなずいた",
}

c = h.Check("Pause-dense text keeps its audio; empty text is answered at once")
drv = h.newDriver()
offered = [l for l in drv.availableBstlanguages if B._baseLanguage(l) in SENTENCE]
for langId in offered:
	drv.bstlanguage = langId
	s = SENTENCE[B._baseLanguage(langId)]
	jpn = B._baseLanguage(langId) == "jpn"
	for kind, joiner in (("sentences", "。" if jpn else ". "), ("commas", "、" if jpn else ", ")):
		end = "。" if jpn else "."
		few = h.say(drv, [joiner.join([s] * 4) + end])
		many = [h.say(drv, [joiner.join([s] * n) + end]) for n in (16, 32)]
		per = few[0] / 4 if few else 0
		ok = per > 0.5 and all(r is not None and r[0] >= per * n * 0.8 for r, n in zip(many, (16, 32)))
		c(ok, "%s: 16 and 32 short %s take 4 and 8 times as long as 4" % (langId, kind),
			"4: %s, 16: %s, 32: %s" % (few, many[0], many[1]))
# A run that is only invisible format characters is left with no text at all. The
# helper protocol reads a zero length as CANCEL, so an empty SPEAK left the helper
# waiting for a command that never came, and the speech thread waiting 15 seconds on it.
for langId in [l for l in ("gre", "jpn", "pol") if l in drv.availableBstlanguages]:
	drv.bstlanguage = langId
	h.settle(drv)
	for invisible in ("\u200b", "\u200f\u00ad\u2060\ufeff"):
		h.reset(); h.synthDoneSpeaking.event.clear()
		drv.speak([I(1), invisible, I(2)])
		got = h.synthDoneSpeaking.event.wait(5)
		c(got and h.events == [("index", 1), ("index", 2), ("done",)], "%s: an utterance of only %r is reported at once" % (langId, invisible), h.events)
	r = h.say(drv, [SENTENCE[B._baseLanguage(langId)] + "."], timeout=8)
	c(r is not None and r[0] > 0.5, "%s: and the next utterance speaks" % langId, r)
# Headsize and excitation are string choices; anything outside them falls back to "1"
# as a string (an int matched no choice in the panel). A stored excitation 0 is the
# old mistake loadSettings maps to 3.
for value, headsize, excitation in (("3", "3", "3"), ("0", "1", "3"), (9, "1", "1"), ("x", "1", "1")):
	drv.headsize = value; drv.excitation = value
	c((drv.headsize, drv.excitation) == (headsize, excitation), "headsize and excitation set to %r" % (value,), (drv.headsize, drv.excitation))
# bst_speak with text that never reaches the engine (only an inline command, which the
# v2 chunker strips) wrote its wav header through a null pointer. In process only: the
# helper never asks for a header.
# English is selected first: the driver keeps only a few engines, and the languages above
# have pushed it out by now, which used to skip these checks without a word.
eng = None
if "eng" in drv.availableBstlanguages:
	drv.bstlanguage = "eng"; h.settle(drv)
	h.say(drv, ["Hello."])
	eng = drv._engines.get("eng")
	c(eng is not None, "the English engine is loaded for the checks below")
if eng is not None and not eng.outOfProcess:
	dll = eng._dll
	# No audio means no result at all, not an empty wav that plays nothing.
	for header in (True, False):
		size = ctypes.c_long(-1)
		buf = dll.bst_speak(eng.handle, ctypes.byref(size), b"~r0]", -1, 0, ctypes.c_float(1.0), 0, header)
		c(not buf and size.value == 0, "bst_speak on command-only text returns nothing (header %s)" % header, (buf, size.value))
		if buf: dll.bst_speech_free(buf)
	size = ctypes.c_long(-1)
	buf = dll.bst_speak(eng.handle, ctypes.byref(size), b"~r0] hi", -1, 0, ctypes.c_float(1.0), 0, True)
	head = ctypes.string_at(buf, 12) if buf else b""
	c(buf and size.value > 1000 and head[:4] == b"RIFF" and head[8:12] == b"WAVE", "and a word after the command still gives a wav", size.value)
	if buf: dll.bst_speech_free(buf)
# A built-in voice puts its own "~r0]" ahead of the caller's rate. The chunker sized its
# calls by that one, so slow dense text outgrew the ring and lost most of its audio.
if eng is not None and not eng.outOfProcess:
	numbers = ", ".join(str(n) for n in range(1, 35)).encode()
	for rate in (0, -100, -200):
		sizes = []
		for voice in (-1, 0):
			size = ctypes.c_long(-1)
			buf = dll.bst_speak(eng.handle, ctypes.byref(size), numbers, voice, rate, ctypes.c_float(1.0), 0, False)
			sizes.append(size.value)
			if buf: dll.bst_speech_free(buf)
		c(sizes[1] >= sizes[0] * 0.9, "a number list at rate %d is as long with a built-in voice as without" % rate, sizes)
c(not h.log.errors, "no errors logged", h.log.errors[:1])
drv.terminate(); c.exit()
