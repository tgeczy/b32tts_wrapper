# Latin text on the engines that have no Latin letters (Russian, Greek): routed to an
# English engine, or transliterated when that is off or impossible.
import sys, os, re, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import driver_harness as h

B = h.bestspeech
I, L, C = h.IndexCommand, h.LangChangeCommand, h.CharacterModeCommand
RU = "Я открыл Google Chrome и скачал NVDA с сайта nvaccess.org, потом запустил Microsoft Word (Excel) и написал 25 писем."
EL = "Καλημέρα, ανοίξτε το Google Chrome τώρα."
LATIN = re.compile("[A-Za-z]")

def runs(drv, seq):
	return [(lang, text) for lang, text, idx, gain in drv._buildBatch(seq)]

def body(text):
	# a run's text without the tilde commands in front of and inside it
	return re.sub(r"~[^\]\s]*\]", "", (text or "").replace(" ~|", "")).strip()

c = h.Check("Latin text on Russian and Greek goes to the English voice")
drv = h.newDriver(bstlanguage="rus")
c("latinvoice" in [s.id for s in drv.supportedSettings], "the option is offered on Russian")
r = runs(drv, [RU])
langs = [l for l, t in r]
c(langs == ["rus", "eng", "rus", "eng", "rus", "eng", "rus", "eng", "rus"], "the sentence alternates between the Russian and English engines", langs)
eng = [body(t) for l, t in r if l == "eng"]
c(eng == ["Google Chrome", "NVDA", "nvaccess.org,", "Microsoft Word (Excel)"], "Latin stretches go to English whole, brackets and all", eng)
rus = " ".join(body(t) for l, t in r if l == "rus")
c(not LATIN.search(rus) and "25" in rus, "no Latin is left for the Russian engine, and it keeps the number", rus[:70])
h.reset(); h.synthDoneSpeaking.event.clear()
drv.speak([I(1), RU, I(2)])
got = h.synthDoneSpeaking.event.wait(60); time.sleep(0.2)
c(got and h.events == [("index", 1), ("index", 2), ("done",)], "indexes and done arrive once, in order", h.events)
a = h.audio()
c(a[0] > 8 and a[1] > 3000, "and it speaks", a)
c("eng" in drv._engines and "rus" in drv._engines, "using the Russian and English 2006 engines", sorted(drv._engines))
c(len([p for p in h.WavePlayer.instances if p.pcm]) == 1, "through one audio player (same sample rate)")
# a Latin letter typed inside a Cyrillic word is not split off
mixed = "сoбака и кot"
r = runs(drv, [mixed])
c([l for l, t in r] == ["rus"], "a Latin letter inside a Cyrillic word stays with the Russian engine", [(l, body(t)) for l, t in r])
# spelling: a Latin letter is spoken by the English engine in spelling mode
r = [x for x in drv._buildBatch([C(True), "h", C(False)]) if x[1]]
c(len(r) == 1 and r[0][0] == "eng" and "~n1,1]" in r[0][1], "a spelled Latin letter goes to English in spelling mode", [(x[0], x[1][:60]) for x in r])
# the option off: one run, transliterated, as before this change
drv.latinvoice = False
r = runs(drv, [RU])
c([l for l, t in r] == ["rus"] and not LATIN.search(body(r[0][1])), "with the option off everything stays on Russian, transliterated", body(r[0][1])[:60])
drv.latinvoice = True
# The voices that can read Latin text are kept in drv._latinLanguages (since 2026.12.4 any
# Latin-script build can be chosen, not only an English one).
saved = drv._latinLanguages.copy()
# no Latin-script dll at all: falls back to transliteration
drv._latinLanguages.clear()
r = runs(drv, [RU])
c([l for l, t in r] == ["rus"] and not LATIN.search(body(r[0][1])), "with no Latin-script dll it falls back to transliteration", [l for l, t in r])
drv._latinLanguages.update(saved)
# no 2006 or 2005 English build: the classic engine reads the Latin
for k in [k for k in drv._latinLanguages if B.languages[k][2] == "en" and k != "classic"]:
	del drv._latinLanguages[k]
r = runs(drv, [RU])
c("classic" in [l for l, t in r] and "eng" not in [l for l, t in r], "with only Classic for English, Classic reads the Latin", sorted(set(l for l, t in r)))
# no English at all: the first Latin-script language there is
for k in [k for k in drv._latinLanguages if B.languages[k][2] == "en"]:
	del drv._latinLanguages[k]
r = runs(drv, [RU])
others = sorted(set(l for l, t in r) - {"rus"})
c(len(others) == 1 and others[0] == next(iter(drv._latinLanguages)), "with no English at all, the first Latin-script language reads it", others)
drv._latinLanguages.clear(); drv._latinLanguages.update(saved)
# a chosen language reads the Latin; one that is missing falls back to English 2006
drv.latinlanguage = "ger"
r = runs(drv, [RU])
c(sorted(set(l for l, t in r)) == ["ger", "rus"], "choosing German for Latin text sends it to German", sorted(set(l for l, t in r)))
c(drv._languageForNvdaLang("de") == "ger" and drv._languageForNvdaLang("en_US") == "eng", "text NVDA marks as German goes to that same build, English-marked text to English 2006", (drv._languageForNvdaLang("de"), drv._languageForNvdaLang("en_US")))
del drv._latinLanguages["ger"]
r = runs(drv, [RU])
c(sorted(set(l for l, t in r)) == ["eng", "rus"] and drv._latinLanguage == "ger", "if the chosen dll goes missing English 2006 takes over and the choice is kept", (sorted(set(l for l, t in r)), drv._latinLanguage))
drv._latinLanguages.clear(); drv._latinLanguages.update(saved)
drv.latinlanguage = "eng"
# Greek
drv.bstlanguage = "gre"; h.settle(drv)
r = runs(drv, [EL])
c([l for l, t in r] == ["gre", "eng", "gre"] and body(r[1][1]) == "Google Chrome", "Greek does the same", [(l, body(t)[:20]) for l, t in r])
res = h.say(drv, [EL], timeout=60)
c(res is not None and res[1] > 3000, "and speaks", res)
# languages that read Latin themselves are untouched
for lang in ("eng", "ger", "heb", "classic"):
	drv.bstlanguage = lang; h.settle(drv)
	r = runs(drv, ["Hello Google Chrome 25."])
	c(len(r) == 1 and r[0][0] == lang and "latinvoice" not in [s.id for s in drv.supportedSettings], "%s is untouched and does not offer the option" % lang, [l for l, t in r])
# NVDA's own language switching still wins
drv.bstlanguage = "rus"; h.settle(drv)
r = runs(drv, ["Привет ", L("de"), "Guten Tag", L("ru"), " пока"])
c([l for l, t in r] == ["rus", "ger", "rus"], "a stretch NVDA marks as German still goes to German", [l for l, t in r])
c(drv._languageForNvdaLang("en_US") == "eng", "text NVDA marks as English uses the same English engine as the Latin stretches", drv._languageForNvdaLang("en_US"))
c(not h.log.errors, "no errors logged", h.log.errors[:1])
drv.terminate()
# The option must survive a restart: NVDA loads settings while the driver is still on
# its default language, where the option is not offered.
drv = h.newDriver(bstlanguage="rus", latinvoice=False)
c(drv.bstlanguage == "rus" and drv.latinvoice is False, "turned off, it is still off after NVDA restarts", (drv.bstlanguage, drv.latinvoice))
c([l for l, t in runs(drv, [RU])] == ["rus"], "and Latin is transliterated again", [l for l, t in runs(drv, [RU])])
drv.latinvoice = True; drv.saveSettings()
c(h.conf["speech"]["bestspeech"].get("latinvoice") is True, "turned on again, that is what gets saved", h.conf["speech"]["bestspeech"].get("latinvoice"))
# A value that comes back from the config file as text must not read as "on".
h.conf["speech"]["bestspeech"]["latinvoice"] = "False"
drv.loadSettings()
c(drv.latinvoice is False, "a stored 'False' read back as text still means off", drv.latinvoice)
# The multiplication and division signs sit among the accented Latin letters (U+00D7,
# U+00F7) but are arithmetic: "5×3" must stay with the Russian text, not go to English.
for text in ("5×3 равно 15", "8÷2 = 4"):
	c(B._splitLatin(text) == [(False, text)], "%r has no Latin in it" % text, B._splitLatin(text))
c(B._splitLatin("купил café") == [(False, "купил "), (True, "café")], "accented Latin letters still count", B._splitLatin("купил café"))
drv.terminate(); c.exit()
