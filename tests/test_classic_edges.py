# The wrapper's edge smoothing of the classic engine's audio (declick in b32_wrapper.cpp).
#
# The classic engine cuts its sound to exact zeros and back with no fade, at the silence
# inside stop consonants and at the 66 sample holes it leaves at many joins; the wrapper
# fades the samples on either side of every run of 8 or more zeros and leaves the timing
# alone. These checks need nothing but the build under test: the silences are still
# there, none of them has a hard edge any more, and the processing is repeatable and
# survives a cancel. (When it was written, the wrapper's output was also compared sample
# for sample with a model applied to the previous build's raw output.)
import sys, os, array
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import driver_harness as h
from texts import LONG

DEMO = "application. application. The application quickly stopped checking the picture, and kept asking for a password."

def render(drv, text, rate=50, voice="fred", boost=False):
	drv.bstlanguage = "classic"
	drv.voice = voice; drv.rate = rate; drv.volume = 85; drv.rateBoost = boost
	for p in h.WavePlayer.instances: p.pcm = bytearray()
	h.say(drv, [text])
	a = array.array("h")
	a.frombytes(b"".join(bytes(p.pcm) for p in h.WavePlayer.instances))
	return a

def silences(a, shortest=8):
	"""(start, end) of every run of at least `shortest` exact zeros inside the audio."""
	out = []; start = None
	for i, x in enumerate(a):
		if x == 0:
			if start is None: start = i
		else:
			if start is not None and i - start >= shortest and start > 0:
				out.append((start, i))
			start = None
	return out

def hard_edges(a):
	"""Silences whose neighbouring sample is more than one percent of the peak."""
	peak = max(1, max(abs(x) for x in a))
	return sum(1 for s, e in silences(a) if abs(a[s - 1]) > 0.01 * peak or abs(a[e]) > 0.01 * peak)

c = h.Check("Classic engine: silences keep their place and lose their hard edges")
drv = h.newDriver()
demo = render(drv, DEMO)
gaps = silences(demo)
holes = [1 for s, e in gaps if 64 <= e - s <= 68]
c(len(gaps) >= 30 and len(holes) >= 20, "the engine's silences are still there, timing untouched", "%d silences, %d of them 6 ms holes" % (len(gaps), len(holes)))
c(hard_edges(demo) == 0, "none of them has a hard edge", hard_edges(demo))
for label, text, rate, voice in (("long text", LONG["eng"], 50, "fred"), ("fastest rate", LONG["eng"], 100, "fred"), ("slow, low voice", DEMO, 20, "dracula"), ("whispered voice", DEMO, 60, "alien")):
	a = render(drv, text, rate, voice)
	c(len(silences(a)) > 0 and hard_edges(a) == 0, "%s: no hard edges" % label, "%d of %d silences" % (hard_edges(a), len(silences(a))))
again = render(drv, DEMO)
c(again == demo, "a second render is identical")
fired = []
def hook(player, data):
	if data and not fired:
		fired.append(1); drv.cancel()
h.WavePlayer.feedHook = hook
drv.speak([LONG["eng"]]); h.settle(drv); h.WavePlayer.feedHook = None
c(fired and render(drv, DEMO) == demo, "after a cancelled utterance the next one is identical")
boosted = render(drv, DEMO, boost=True)
c(0.15 * len(demo) < len(boosted) < 0.4 * len(demo) and max(abs(x) for x in boosted) > 3000, "with rate boost it still speaks, about four times faster", "%d samples against %d" % (len(boosted), len(demo)))
# The newer engines have no such holes and are not processed.
if "eng" in drv.availableBstlanguages:
	drv.bstlanguage = "eng"; drv.voice = "fred"; drv.rate = 50; drv.volume = 100; drv.rateBoost = False
	for p in h.WavePlayer.instances: p.pcm = bytearray()
	h.say(drv, [DEMO])
	v2 = array.array("h"); v2.frombytes(b"".join(bytes(p.pcm) for p in h.WavePlayer.instances))
	c(not [1 for s, e in silences(v2) if 64 <= e - s <= 68], "the 2006 English engine has no 6 ms holes to begin with")
c(not h.log.errors, "no errors logged", h.log.errors[:1])
drv.terminate(); c.exit()
