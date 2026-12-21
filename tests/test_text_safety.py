# Text from a page or document is only ever text to the engines: it can't switch their
# settings, crash them or cut them short. And the numbers the driver writes out for
# Greek and Japanese are grammatical.
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import driver_harness as h

B = h.bestspeech
N = sys.modules["synthDrivers._bst_numbers"]
I = h.IndexCommand
BASE = "Hello there, this is a sentence of ordinary text to read aloud now."

c = h.Check("Text can't act as engine commands, crash Russian or cut it short")
drv = h.newDriver()
# Every engine reads "~...]" anywhere in its text as a command. Text tildes, and the
# characters Windows' best-fit conversion makes tildes of, must not reach it: with
# them "~r200]" slowed the rest of the sentence by half and "~n1,1]" spelled it.
for lang in [l for l in ("classic", "eng") if l in drv.availableBstlanguages]:
	drv.bstlanguage = lang; h.settle(drv)
	plain = h.say(drv, [BASE])[0]
	for cmd in ("~r200]", "\uff5er200]", "\u223cr200]", "~n1,1]", "\uff5en1,1]"):
		r = h.say(drv, [BASE.replace("sentence", "sentence " + cmd)])
		# Read as text, the leftover "r200]" adds a second or two; as a command it
		# added 4 (rate) or 8 (spelling) seconds.
		c(r is not None and r[0] < plain + 2.6, "%s: %r in the text is not a command" % (lang, cmd), "%.2fs against %.2fs" % (r[0] if r else -1, plain))
c(B._plainText("man\u0303ana ~x") == "ma\u00f1ana  x", "a combining tilde composes into its letter, a loose one goes", repr(B._plainText("man\u0303ana ~x")))
# Russian: a backtick after other text crashed the 2006 and 2005-09 builds inside
# Say_TTS, and a closing bracket of any kind dropped the rest of the utterance.
for lang in [l for l in ("rus", "rus_200509", "rus_200508") if l in drv.availableBstlanguages]:
	drv.bstlanguage = lang; h.settle(drv)
	plain = h.say(drv, ["слово слово слово"])[0]
	for text in ("слово ` слово слово", "слово \uff40 слово слово", "-7 `", "слово слово] слово", "слово \uff3bслово\uff3d слово", "слово (слово) слово"):
		h.log.errors.clear(); h.reset(); h.synthDoneSpeaking.event.clear()
		drv.speak([I(1), text, I(2)])
		got = h.synthDoneSpeaking.event.wait(30)
		a = h.audio()
		whole = a[0] >= plain * 0.95 if "слово" in text else a[0] > 0.5
		c(got and not h.log.errors and h.events == [("index", 1), ("index", 2), ("done",)] and whole,
			"%s: %r is spoken whole, without a fault" % (lang, text), "%.2fs against %.2fs, %s, %s" % (a[0], plain, h.events, h.log.errors[:1]))
c(not h.log.errors, "no errors logged", h.log.errors[:1])
drv.terminate()
# Greek: "χιλιάδες" is feminine, so the count before it is too. Japanese: 兆 doubles the
# consonant before it.
for n, words in ((3000, "τρεις χιλιάδες"), (4000, "τέσσερις χιλιάδες"), (21000, "είκοσι μία χιλιάδες"), (13000, "δεκατρείς χιλιάδες"),
		(200000, "διακόσιες χιλιάδες"), (1000, "χίλια"), (3000000, "τρία εκατομμύρια"), (3333333, "τρία εκατομμύρια τριακόσιες τριάντα τρεις χιλιάδες τριακόσια τριάντα τρία")):
	c(N._greek(n) == words, "Greek %d" % n, N._greek(n))
for n, words in ((10**12, "いっちょう"), (8 * 10**12, "はっちょう"), (10**13, "じゅっちょう"), (3 * 10**12, "さんちょう"), (10**4, "いちまん")):
	c(N._japanese(n) == words, "Japanese %d" % n, N._japanese(n))
c.exit()
