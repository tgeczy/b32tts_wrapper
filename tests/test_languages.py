# Every language the staged add-on offers is selected and spoken through the real driver.
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import driver_harness as h
from texts import SHORT

B = h.bestspeech
c = h.Check("Every language speaks")
drv = h.newDriver()
offered = [(langId, info.displayName) for langId, info in drv.availableBstlanguages.items()]
c(len(offered) >= 1, "languages offered: %d" % len(offered))
for langId, label in offered:
	drv.bstlanguage = langId
	base = B._baseLanguage(langId)
	text = SHORT["eng"] if base == "classic" else SHORT[base]
	plain = h.say(drv, [h.IndexCommand(1), text, h.IndexCommand(2)])
	numbers = h.say(drv, [text + " 3.5, 1234567."])
	engine = drv._engines.get(langId)
	path = "no engine" if engine is None else ("helper" if engine.outOfProcess else "in process")
	ok = plain is not None and numbers is not None and plain[1] > 1000 and plain[0] > 1.0 and numbers[0] > plain[0]
	c(ok, "%s, %s, %s" % (langId, label, path), "plain %s, with numbers %s" % (plain, numbers))
	if langId != "classic":
		c("(" in label and label.rstrip(")")[-4:].isdigit(), "%s is labelled with its build date" % langId, label)
# Automatic language switching: a marked stretch goes to that language's engine, and
# text marked as the selected language's own stays on the selected build.
if "ger" in drv.availableBstlanguages and "classic" in drv.availableBstlanguages:
	drv.bstlanguage = "classic"
	r = h.say(drv, ["Hello.", h.LangChangeCommand("de"), "Guten Tag, wie geht es Ihnen?", h.LangChangeCommand("en_US"), "And back to English."])
	c(r is not None and r[1] > 1000 and "ger" in drv._engines, "a stretch marked as German is spoken by the German engine", r)
	c(drv._languageForNvdaLang("en_GB") == "classic", "text marked as English stays on the selected English engine", drv._languageForNvdaLang("en_GB"))
c(not h.log.errors, "no errors logged", h.log.errors[:1])
drv.terminate(); c.exit()
