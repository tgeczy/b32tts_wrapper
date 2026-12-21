# Text from a page or document is only ever text to the engines: it can't switch their
# settings.
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import driver_harness as h

B = h.bestspeech
I = h.IndexCommand
BASE = "Hello there, this is a sentence of ordinary text to read aloud now."

c = h.Check("Text can't act as engine commands")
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
c(not h.log.errors, "no errors logged", h.log.errors[:1])
drv.terminate(); c.exit()
