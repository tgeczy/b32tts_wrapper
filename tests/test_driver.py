# One test per fixed defect. Usage: python test_driver.py <case>  (run_tests.py runs them all)
# Each must FAIL on the unhardened driver and pass on the hardened one.
import sys, os, struct, threading, time, json, shutil, subprocess
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import driver_harness as h

BITS = struct.calcsize("P") * 8
I, P, B, L, C = h.IndexCommand, h.PitchCommand, h.BreakCommand, h.LangChangeCommand, h.CharacterModeCommand
TEXT = "Hello there, this is a test."
DATED = "ger_200506" if "ger_200506" in h.bestspeech.languages else "ger"

def within(seconds, fn):
	"""Runs fn on a thread; returns (finished, exception)."""
	box = {}
	def run():
		try: fn()
		except BaseException as e: box["exc"] = e
	t = threading.Thread(target=run, daemon=True); t.start(); t.join(seconds)
	return (not t.is_alive()), box.get("exc")

def f01_ring_config():
	c = h.Check("1: language changed from the settings ring leaves stale values in config")
	drv = h.newDriver()
	h.ringSet(drv, "bstlanguage", "fre"); h.settle(drv)
	section = h.conf["speech"]["bestspeech"]
	c(section["volume"] == drv.volume == 100, "config volume follows the French profile", (section["volume"], drv.volume))
	drv.loadSettings()  # the Speech panel's Cancel, or a config profile switch
	c(drv.volume == 100 and drv.bstlanguage == "fre", "a settings reload keeps French's own values", (drv.bstlanguage, drv.volume))
	# The dialog must still be able to revert a language picked in it but not OK'd.
	h.dialogSet(drv, "bstlanguage", "ger"); h.settle(drv)
	c(drv.bstlanguage == "ger", "picking German in the dialog applies it live", drv.bstlanguage)
	c(section["bstlanguage"] == "fre", "but does not write it to config before OK", section["bstlanguage"])
	drv.loadSettings()  # Cancel
	c(drv.bstlanguage == "fre" and drv.volume == 100, "Cancel reverts to French with French's values", (drv.bstlanguage, drv.volume))
	drv.terminate(); c.exit()

def f02_nonansi_path():
	c = h.Check("2: add-on folder with characters outside the ANSI codepage (helper path)")
	drv = h.newDriver(bstlanguage="eng")
	r = h.say(drv, [TEXT], timeout=30)
	eng = drv._engines.get("eng")
	c(eng is not None and eng.helper is not None, "engine started through the helper", os.path.basename(os.path.dirname(h.STAGE)))
	c(r is not None and r[1] > 1000, "and speaks", r)
	drv.terminate(); c.exit()

def f03_start_failure():
	c = h.Check("3: a driver that cannot start must not load silently")
	restore = h.fakeHelper("die_start")
	t0 = time.time()
	try:
		drv = h.newDriver(); raised = None
	except Exception as e:
		drv = None; raised = e
	c(raised is not None, "constructing the driver raises when the engine cannot start (NVDA then falls back)", repr(raised)[:80])
	c(time.time() - t0 < 8, "within NVDA's watchdog allowance", "%.1fs" % (time.time() - t0))
	if drv is not None:
		drv.terminate()
	else:
		alive = [t for t in threading.enumerate() if "BgThread" in t.name]
		c(not alive, "no background thread left behind", alive)
	restore()
	# A slow (not failed) start must carry on as before rather than raise.
	restore = h.fakeHelper("hang_start")
	t0 = time.time()
	try:
		drv = h.newDriver(); raised = None
	except Exception as e:
		drv = None; raised = e
	c(raised is None and time.time() - t0 < 9, "an engine that is merely slow to start does not fail the load", (repr(raised)[:60], "%.1fs" % (time.time() - t0)))
	if drv is not None:
		done, exc = within(12, drv.terminate)
		c(done and exc is None, "and terminate returns while that helper is still stuck", (done, exc))
	restore()
	c.exit()

def f03_check():
	c = h.Check("3b: check() says no when the engine files are missing")
	c(h.bestspeech.SynthDriver.check() is False, "check() is False in a folder with no engine", h.bestspeech.SynthDriver.check())
	c.exit()

def _owed(c, drv, seq, want, what, timeout=25):
	h.reset()
	h.synthDoneSpeaking.event.clear()
	drv.speak(seq)
	got = h.synthDoneSpeaking.event.wait(timeout)
	time.sleep(0.2)
	c(got and h.events == want, what, h.events if got else "no done within %ss; got %s" % (timeout, h.events))

def f04_worker_fault():
	c = h.Check("4: a fault in the worker must not leave NVDA waiting for indexes")
	want = [("index", 1), ("index", 2), ("done",)]
	drv = h.newDriver(bstlanguage="eng")
	h.say(drv, [TEXT])
	h.WavePlayer.openRaises = True
	drv._players.clear()  # as after an output device loss: the next player cannot open
	_owed(c, drv, [I(1), TEXT, I(2)], want, "player cannot open: indexes and done still reported")
	h.WavePlayer.openRaises = False
	_owed(c, drv, [I(1), TEXT, I(2)], want, "and the next utterance works once the device is back")
	c(h.audio()[1] > 1000, "with audio", h.audio())
	drv.terminate()
	if BITS == 64:
		# Helper dies on an utterance and cannot be relaunched.
		restore = h.fakeHelper("die_on_speak")
		drv = h.newDriver(bstlanguage="eng")
		h.settle(drv)
		restore(); restore2 = h.fakeHelper("die_start")
		_owed(c, drv, [I(1), TEXT, I(2)], want, "helper died mid-utterance: indexes and done reported")
		_owed(c, drv, [I(1), TEXT, I(2)], want, "helper cannot be relaunched: indexes and done reported")
		restore2()
		_owed(c, drv, [I(1), TEXT, I(2)], want, "helper available again: the engine comes back by itself")
		c(h.audio()[1] > 1000, "with audio", h.audio())
		drv.terminate()
	c.exit()

def f05_old_feed():
	c = h.Check("5: NVDA versions with the old WavePlayer.feed(data, onDone) signature")
	h.nvwave.WavePlayer = h.OldWavePlayer
	drv = h.newDriver()
	for lang in ("classic", "eng", "pol"):
		drv.bstlanguage = lang
		_owed(c, drv, [I(1), TEXT, I(2)], [("index", 1), ("index", 2), ("done",)], lang + ": indexes and done")
		c(h.audio()[1] > 1000, lang + ": audio", h.audio())
	c(not h.log.errors, "no errors logged", h.log.errors[:1])
	drv.terminate(); c.exit()

def f07_break():
	c = h.Check("7: BreakCommand is a pause of its length")
	drv = h.newDriver()
	c(h.BreakCommand in drv.supportedCommands, "BreakCommand is declared supported")
	for lang in ("classic", "eng", "pol"):
		drv.bstlanguage = lang
		a = h.say(drv, ["a", "alfa"])
		b = h.say(drv, ["a", B(1000), "alfa"])
		ok = a and b and 0.9 <= b[0] - a[0] <= 1.6
		c(ok, lang + ": a one second break adds about one second", (a, b))
	_owed(c, drv, [I(1), "a", B(300), I(2), "alfa", I(3)], [("index", 1), ("index", 2), ("index", 3), ("done",)], "indexes around a break arrive in order, once")
	# A cancel during a long break ends it.
	drv.speak(["a", B(60000), "alfa"]); time.sleep(1.0)
	t0 = time.time(); drv.cancel()
	c(h.settle(drv, 5), "a cancel ends a long break at once", "%.1fs" % (time.time() - t0))
	drv.terminate(); c.exit()

def f08_profile_write():
	c = h.Check("8: the language profile file is saved whole or not at all, and not when NVDA must not write")
	drv = h.newDriver()
	drv.bstlanguage = "fre"; drv.rate = 70; drv.bstlanguage = "classic"; h.settle(drv)
	good = open(h.PROFILES, encoding="utf-8").read()
	c(json.loads(good)["fre"]["rate"] == 70, "profile saved", good[:40])
	realDump = h.bestspeech.json.dump
	def dyingDump(obj, f, **kw):
		f.write('{"fre": {"ra'); f.flush()
		raise OSError("model: power lost mid write")
	h.bestspeech.json.dump = dyingDump
	drv.bstlanguage = "fre"; h.settle(drv)
	h.bestspeech.json.dump = realDump
	now = open(h.PROFILES, encoding="utf-8").read()
	c(now == good, "an interrupted save leaves the previous file intact", now[:40])
	leftovers = [n for n in os.listdir(h.CONF) if n.startswith("bestspeechLanguageProfiles") and n != os.path.basename(h.PROFILES)]
	c(not leftovers, "and no stray temporary file", leftovers)
	h.writeAllowed = False; h.sys.modules["globalVars"].appArgs.secure = True
	before = os.stat(h.PROFILES).st_mtime_ns
	drv.rate = 20; drv.bstlanguage = "classic"; h.settle(drv); drv.terminate()
	c(open(h.PROFILES, encoding="utf-8").read() == good and os.stat(h.PROFILES).st_mtime_ns == before, "nothing is written on a secure screen")
	c.exit()

def f09_numbers():
	c = h.Check("9: number processing keeps leading zeros and survives enormous numbers")
	drv = h.newDriver(numberProcessing=True)
	t = drv._buildRun("eng", ["zip 02134 and 1234567"])[0]
	c("02134" in t.replace(" ", "") or "0 2 1 3 4" in t, "a zip code keeps its leading zero", t[-60:])
	c("1,234,567" in t, "ordinary numbers are still grouped", t[-60:])
	n = h.bestspeech._bst_numbers
	pl = n.localizeNumbers("007", "pol", True)
	c(len(pl.split()) == 3, "Polish reads 007 digit by digit", pl)
	c(n.localizeNumbers("7", "pol", True) == n.localizeNumbers("7", "pol", True) and len(n.localizeNumbers("120", "pol", True).split()) <= 2, "Polish still reads 120 as a number", n.localizeNumbers("120", "pol", True))
	huge = "9" * 5000
	try:
		drv._buildRun("eng", [huge]); exc = None
	except Exception as e:
		exc = e
	c(exc is None, "a 5000 digit run does not raise", repr(exc)[:80])
	drv.terminate(); c.exit()

def f10_stale_audio():
	c = h.Check("10: audio fed after NVDA's stop is stopped again by the worker")
	for lang in ("eng", "pol"):
		drv = h.newDriver(bstlanguage=lang)
		h.say(drv, [TEXT])
		for p in h.WavePlayer.instances: p.log = []
		fired = []
		def hook(player, data):
			# NVDA's cancel lands after the driver decided to feed this block.
			if data and not fired:
				fired.append(1)
				drv.cancel()
		h.WavePlayer.feedHook = hook
		drv.speak([TEXT + " " + TEXT]); h.settle(drv)
		h.WavePlayer.feedHook = None
		time.sleep(0.3)
		bad = []
		for p in h.WavePlayer.instances:
			kinds = [e[0] for e in p.log if e[0] in ("stop",) or (e[0] == "feed" and e[1] > 0)]
			if "feed" in kinds and kinds[-1] != "stop":
				bad.append(kinds[-4:])
		c(fired and not bad, lang + ": no audio is left playing after the cancel", bad)
		drv.terminate()
		h.WavePlayer.instances[:] = []
	c.exit()

def f11_no_audio():
	c = h.Check("11: an utterance that produces no audio still reports its indexes and done")
	restore = h.fakeHelper("silent")
	drv = h.newDriver(bstlanguage="eng")
	h.settle(drv)
	for p in h.WavePlayer.instances: p.stop()  # NVDA cancels before nearly every utterance
	_owed(c, drv, [I(1), TEXT, I(2)], [("index", 1), ("index", 2), ("done",)], "silent engine: indexes and done reported", timeout=8)
	_owed(c, drv, [I(5), TEXT], [("index", 5), ("done",)], "and again", timeout=8)
	restore(); drv.terminate(); c.exit()

def f12_hang():
	c = h.Check("12: a helper that hangs mid-utterance is timed out")
	if hasattr(h.bestspeech, "_helperReadTimeout"):
		h.bestspeech._helperReadTimeout = 3.0
	restore = h.fakeHelper("hang_on_speak")
	drv = h.newDriver(bstlanguage="eng")
	h.settle(drv)
	restore()
	t0 = time.time()
	_owed(c, drv, [I(1), TEXT, I(2)], [("index", 1), ("index", 2), ("done",)], "hung helper: the utterance is given up and reported", timeout=12)
	c(time.time() - t0 < 12, "within the timeout", "%.1fs" % (time.time() - t0))
	_owed(c, drv, [I(3), TEXT], [("index", 3), ("done",)], "the next utterance speaks on a fresh helper", timeout=20)
	c(h.audio()[1] > 1000, "with audio", h.audio())
	done, exc = within(12, drv.terminate)
	c(done and exc is None, "terminate returns", (done, exc))
	c.exit()

def f13_chars():
	c = h.Check("13: characters outside the engine's codepage do not break the sentence")
	drv = h.newDriver()
	pairs = [("the ﬁle is here now", "the file is here now"), ("one​two three four", "onetwo three four"), ("soft­ware up⁠date ready", "software update ready")]
	for lang in ("classic", "eng", DATED, "pol"):
		drv.bstlanguage = lang
		for odd, plain in pairs:
			a = h.say(drv, [odd]); b = h.say(drv, [plain])
			c(a and b and abs(a[0] - b[0]) < 0.05, "%s: %s sounds like %r" % (lang, odd.encode("ascii", "backslashreplace").decode(), plain), (a, b))
	drv.bstlanguage = "classic"
	a = h.say(drv, ["Győző said hello"]); b = h.say(drv, ["Gyozo said hello"])
	c(a and b and abs(a[0] - b[0]) < 0.05, "classic: letters outside cp1252 fall back to their base letter", (a, b))
	drv.bstlanguage = "rus"
	ru = "Привет, как дела"
	a = h.say(drv, [ru[:3] + "​" + ru[3:]]); b = h.say(drv, [ru])
	c(a and b and abs(a[0] - b[0]) < 0.05 and b[1] > 1000, "rus: a zero-width space inside a Russian word is ignored", (a, b))
	fit = h.bestspeech._fitText
	c(fit("café Łódź", "eng") == "café Łódź", "characters Windows can best-fit are left for the engine as before", fit("café Łódź", "eng").encode("ascii", "backslashreplace"))
	c(fit("Привет", "rus") == "Привет" and fit("こんにちは日本", "jpn") == "こんにちは日本", "native scripts pass untouched")
	drv.terminate(); c.exit()

def f14_cancel_race():
	c = h.Check("14: a cancel that lands just as the worker picks the utterance up still cancels it")
	drv = h.newDriver(bstlanguage="eng")
	h.say(drv, [TEXT])
	real = drv._speakBg
	def late(*a, **k):
		drv.cancel()  # NVDA's cancel, between the dequeue and the job's first line
		return real(*a, **k)
	drv._speakBg = late
	for p in h.WavePlayer.instances: p.pcm = bytearray()
	h.reset()
	drv.speak([I(1), TEXT, I(2)]); h.settle(drv); time.sleep(0.3)
	c(h.audio()[0] == 0, "nothing is spoken", h.audio())
	c(h.events == [], "and nothing is reported for the cancelled utterance", h.events)
	drv._speakBg = real
	_owed(c, drv, [I(3), TEXT], [("index", 3), ("done",)], "the next utterance is unaffected")
	drv.terminate(); c.exit()

def f14_helper_cancel():
	c = h.Check("14b: helper: a cancel sent right behind a speak is not lost")
	helper = os.path.join(h.STAGE, "synthDrivers", "b32_helper.exe")
	text = (TEXT + " ") * 8
	lost = 0
	for dll in ("b32_tts.dll", "dll_eng.dll"):
		proc = subprocess.Popen([helper, os.path.join(h.STAGE, "synthDrivers", dll)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
		proc.stdout.read(8)
		for i in range(25):
			data = text.encode("ascii")
			proc.stdin.write(struct.pack("<Iff", len(data), 1.0, 1.0) + data + struct.pack("<I", 0)); proc.stdin.flush()
			total = 0
			while True:
				n = struct.unpack("<I", proc.stdout.read(4))[0]
				if n == 0: break
				total += len(proc.stdout.read(n))
			# 8 sentences are well over 10 seconds of audio; a cancelled one is a fraction.
			if total > 2 * 11025 * 6:
				lost += 1
		# and a cancel BEFORE a speak must not cancel that speak
		data = TEXT.encode("ascii")
		proc.stdin.write(struct.pack("<I", 0) + struct.pack("<Iff", len(data), 1.0, 1.0) + data); proc.stdin.flush()
		total = 0
		while True:
			n = struct.unpack("<I", proc.stdout.read(4))[0]
			if n == 0: break
			total += len(proc.stdout.read(n))
		c(total > 11025, dll + ": a speak sent after a cancel is spoken in full", total)
		proc.kill()
	c(lost == 0, "speak immediately followed by cancel is cancelled every time", "%d of 50 spoke in full" % lost)
	c.exit()

def f15_zerodiv():
	c = h.Check("15: PitchCommand whose multiplier divides by zero (pitch at 0 percent)")
	drv = h.newDriver(pitch=0)
	try:
		r = h.say(drv, ["a ", P(offset=30), "B", P(), " c"], timeout=20); exc = None
	except Exception as e:
		r = None; exc = e
	c(exc is None, "speak does not raise", repr(exc)[:80])
	c(r is not None and r[1] > 1000, "and speaks", r)
	drv.terminate(); c.exit()

def f16_pitch_clamp():
	c = h.Check("16: capital pitch stays inside the engine's pitch range")
	import re
	drv = h.newDriver(voice="dracula", pitch=1)
	t = drv._buildRun("classic", ["a ", P(offset=30), "B", P(), " c"])[0]
	vals = [int(v) for v in re.findall(r"~f(-?\d+)\]", t)]
	c(vals and max(vals) <= h.bestspeech.maxPitch and min(vals) >= h.bestspeech.minPitch, "all ~f values within %d..%d" % (h.bestspeech.minPitch, h.bestspeech.maxPitch), vals)
	drv2 = h.newDriver()
	t = drv2._buildRun("classic", ["a ", P(offset=30), "B", P(), " c"])[0]
	vals = [int(v) for v in re.findall(r"~f(-?\d+)\]", t)]
	c(320 in vals, "the default voice's capital pitch is unchanged (320)", vals)
	drv.terminate(); drv2.terminate(); c.exit()

def f17_cancel_raises():
	c = h.Check("17: cancel and terminate never raise")
	drv = h.newDriver(bstlanguage="eng")
	h.say(drv, [TEXT])
	helpers = [e.helper for e in drv._engines.values() if e.helper is not None]
	h.WavePlayer.stopRaises = True
	try: drv.cancel(); exc = None
	except Exception as e: exc = e
	c(exc is None, "cancel does not raise when the player's stop fails", repr(exc)[:80])
	done, exc = within(12, drv.terminate)
	c(done and exc is None, "terminate does not raise either", (done, repr(exc)[:80]))
	time.sleep(0.5)
	c(not drv.bgThread.is_alive(), "its background thread has ended")
	c(all(p.poll() is not None for p in helpers), "its helper processes have ended", [p.poll() for p in helpers])
	h.WavePlayer.stopRaises = False
	# A hand edited profile file of the wrong shape.
	for bad in ("[1, 2]", '{"fre": 5, "classic": "x"}', "not json"):
		open(h.PROFILES, "w", encoding="utf-8").write(bad)
		try:
			drv = h.newDriver(freshProfiles=False)
			drv.bstlanguage = "fre"; drv.bstlanguage = "classic"; h.settle(drv)
			done, exc = within(12, drv.terminate)
		except Exception as e:
			done, exc = True, e
		c(done and exc is None, "a profile file containing %r is survived" % bad, repr(exc)[:80])
	c.exit()

def f18_first_load():
	c = h.Check("18: per-language settings are remembered in the very first session")
	drv = h.newDriver(firstLoad=True)
	h.ringSet(drv, "bstlanguage", "fre"); h.ringSet(drv, "rate", 70)
	h.ringSet(drv, "bstlanguage", "classic"); h.settle(drv)
	try: saved = json.load(open(h.PROFILES, encoding="utf-8"))
	except Exception as e: saved = repr(e)
	c(isinstance(saved, dict) and saved.get("fre", {}).get("rate") == 70, "French's rate was saved when leaving French", str(saved)[:80])
	h.ringSet(drv, "bstlanguage", "fre"); h.settle(drv)
	c(drv.rate == 70, "and comes back on returning to French", drv.rate)
	drv.terminate(); c.exit()

def f19_own_cancel():
	c = h.Check("19: a language change mid-utterance (the driver's own cancel) still settles with NVDA")
	want = [("index", 1), ("index", 2), ("done",)]
	long = (TEXT + " ") * 6
	# (a) while the utterance is being spoken; a config profile switch does this.
	drv = h.newDriver(bstlanguage="eng")
	h.say(drv, [TEXT]); h.reset()
	fired = []
	def hook(player, data):
		if data and not fired:
			fired.append(1)
			drv.bstlanguage = "fre"
	h.WavePlayer.feedHook = hook
	h.synthDoneSpeaking.event.clear()
	drv.speak([I(1), long, I(2)])
	got = h.synthDoneSpeaking.event.wait(15); h.settle(drv); time.sleep(0.3)
	h.WavePlayer.feedHook = None
	c(got and h.events == want, "interrupted while speaking: indexes and done reported, once", h.events)
	# (b) taken off the queue but not yet started
	h.reset()
	real = drv._speakBg
	def late(*a, **k):
		drv.bstlanguage = "eng"
		return real(*a, **k)
	drv._speakBg = late
	h.synthDoneSpeaking.event.clear()
	drv.speak([I(1), long, I(2)])
	got = h.synthDoneSpeaking.event.wait(15); h.settle(drv); time.sleep(0.3)
	drv._speakBg = real
	c(got and h.events == want, "interrupted just before starting: indexes and done reported, once", h.events)
	# (c) still waiting in the queue behind another utterance
	h.reset()
	gate = threading.Event()
	def hold(player, data):
		if data and not gate.is_set():
			gate.wait(5)
	h.WavePlayer.feedHook = hold
	drv.speak([I(1), long, I(2)]); drv.speak([I(3), TEXT, I(4)])
	time.sleep(0.5)
	drv.bstlanguage = "fre"; gate.set(); h.settle(drv); time.sleep(0.3)
	h.WavePlayer.feedHook = None
	idx = [e[1] for e in h.events if e[0] == "index"]
	c(idx == [1, 2, 3, 4] and h.events.count(("done",)) == 2, "one speaking and one queued: all four indexes and both dones", h.events)
	_owed(c, drv, [I(7), TEXT, I(8)], [("index", 7), ("index", 8), ("done",)], "and speech carries on in the new language")
	c(h.audio()[1] > 1000, "with audio", h.audio())
	drv.terminate(); c.exit()

def f20_static():
	c = h.Check("20: low volume on the 2006 and 2005 engines is quiet, not static")
	import array, math
	from texts import LONG
	B = h.bestspeech
	def render(drv, text):
		h.say(drv, [text])
		pcm = b"".join(bytes(p.pcm) for p in h.WavePlayer.instances)
		a = array.array("h"); a.frombytes(pcm[:len(pcm) // 2 * 2])
		return [math.sqrt(sum(x * x for x in a[i:i + 540]) / 540) for i in range(0, len(a) - 539, 540)]
	def level(w):
		return math.sqrt(sum(x * x for x in w) / len(w))
	drv = h.newDriver()
	for lang in ("eng", "ger", DATED):
		drv.bstlanguage = lang
		text = LONG[B._baseLanguage(lang)]
		drv.unvoicedVolume = 85
		drv.volume = 100
		refMax = max(render(drv, text))
		ladder = []
		for vol in (100, 80, 60, 50, 40, 30, 20, 10, 0):
			drv.volume = vol
			w = render(drv, text)
			ladder.append((vol, level(w), max(w)))
		shown = [(v, round(a), round(m)) for v, a, m in ladder]
		c(all(m <= refMax * 1.05 for v, a, m in ladder), "%s: at no volume is any 50 ms louder than the loudest at volume 100" % lang, shown)
		c(all(ladder[i][1] > ladder[i + 1][1] for i in range(len(ladder) - 1)), "%s: loudness falls at every step down the volume slider" % lang, shown)
		# One slider point is 0.8 gain steps of about 0.76 dB: no jump where the engine's
		# own gain hands over to the software gain.
		steps = []
		for (v1, a1, m1), (v2, a2, m2) in zip(ladder, ladder[1:]):
			if v2 < 10: continue
			want = (v1 - v2) * 0.8 * 0.76
			got = 20 * math.log10(a1 / a2)
			steps.append((v1, v2, round(got, 1), round(want, 1), abs(got - want) <= max(2.5, 0.3 * want)))
		c(all(ok for v1, v2, got, want, ok in steps), "%s: each step is about the size the slider says (dB got, dB expected)" % lang, [(v1, v2, g, w) for v1, v2, g, w, ok in steps])
		for vol, unv in ((60, 30), (40, 50), (100, 0), (20, 100)):
			drv.volume = vol; drv.unvoicedVolume = unv
			w = render(drv, text)
			c(max(w) <= refMax * 1.05, "%s: volume %d with unvoiced volume %d has no burst" % (lang, vol, unv), round(max(w)))
	# Settings in the safe zone reach the engine exactly as before.
	drv.bstlanguage = "eng"; drv.volume = 100; drv.unvoicedVolume = 85
	t = drv._buildRun("eng", ["x"])[0]
	c("~g12]~u0]" in t, "default settings send the same gain commands as before", t[:60])
	drv.bstlanguage = "classic"; drv.volume = 10; drv.unvoicedVolume = 10
	t = drv._buildRun("classic", ["x"])[0]
	c("~g-60]~u-60]" in t, "the classic engine's commands are untouched", t[:70])
	drv.terminate(); c.exit()

def f21_volume_match():
	c = h.Check("21: the 2006 and 2005 engines at volume 100 are as loud as Classic at its default 85")
	import array, math
	from texts import LONG, SHORT
	def samples():
		pcm = b"".join(bytes(p.pcm) for p in h.WavePlayer.instances)
		a = array.array("h"); a.frombytes(pcm[:len(pcm) // 2 * 2])
		return a
	def active(a):
		# level of the louder half of 50 ms windows: speech, not the pauses
		w = sorted(math.sqrt(sum(x * x for x in a[i:i + 540]) / 540) for i in range(0, len(a) - 539, 540))
		top = w[len(w) // 2:]
		return math.sqrt(sum(x * x for x in top) / len(top))
	def db(a, b):
		return 20 * math.log10(a / b)
	ENG = LONG["eng"]
	drv = h.newDriver()
	drv.volume = 85
	h.say(drv, [ENG]); classic = active(samples())
	for lang in ("eng", DATED if DATED != "ger" else "eng"):
		drv.bstlanguage = lang; drv.volume = 100; drv.unvoicedVolume = 85
		text = ENG if lang == "eng" else LONG["ger"]
		h.say(drv, [text]); a = samples(); lvl = active(a)
		limit = 0.7 if lang == "eng" else 2.0
		c(abs(db(lvl, classic)) <= limit, "%s at 100 is within %.1f dB of Classic at 85" % (lang, limit), "%.1f dB" % db(lvl, classic))
		c(sum(1 for x in a if abs(x) >= 32767) == 0, "%s at 100 has no hard-clipped samples" % lang)
	# One law for every 2006 and 2005 engine, command taking or not: the slider is worth
	# the same wherever it stands.
	for lang, text in (("eng", ENG), ("pol", (SHORT["pol"] + " ") * 6)):
		drv.bstlanguage = lang
		lv = {}
		for vol in (100, 60):
			drv.volume = vol
			h.say(drv, [text]); lv[vol] = active(samples())
		want = 40 * 0.8 * 0.76
		c(abs(db(lv[100], lv[60]) - want) <= 1.5, "%s: forty slider points are worth about %.0f dB" % (lang, want), "%.1f dB" % db(lv[100], lv[60]))
	# Automatic language switching out of Classic lands at Classic's loudness.
	drv.bstlanguage = "classic"; drv.volume = 85
	h.say(drv, [h.LangChangeCommand("de"), LONG["ger"]]); switched = active(samples())
	c(abs(db(switched, classic)) <= 2.0, "a German stretch inside Classic speech is within 2 dB of it", "%.1f dB" % db(switched, classic))
	# Classic itself is untouched.
	drv.volume = 85
	h.say(drv, [ENG])
	c(abs(db(active(samples()), classic)) < 0.01, "Classic is unchanged")
	drv.terminate(); c.exit()

def f23_cancel_leak():
	c = h.Check("23: an engine tried in the voice dialog and cancelled does not remember the cancelled values")
	import json
	drv = h.newDriver(bstlanguage="ger", pitch=30)
	# French has never been used: try it, move a slider, cancel.
	h.dialogSet(drv, "bstlanguage", "fre"); h.settle(drv)
	drv.pitch = 40
	drv.loadSettings()  # Cancel
	c(drv.bstlanguage == "ger" and drv.pitch == 30, "Cancel puts German back as it was", (drv.bstlanguage, drv.pitch))
	h.dialogSet(drv, "bstlanguage", "fre"); h.settle(drv)
	c(drv.pitch != 40, "French does not come back with the cancelled pitch", drv.pitch)
	drv.loadSettings()
	# French with a profile of its own: set it up properly, then try and cancel a change.
	h.dialogSet(drv, "bstlanguage", "fre"); h.settle(drv)
	drv.pitch = 20; drv.saveSettings()                       # OK
	h.dialogSet(drv, "bstlanguage", "ger"); h.settle(drv); drv.saveSettings()   # back to German, OK
	h.dialogSet(drv, "bstlanguage", "fre"); h.settle(drv)
	c(drv.pitch == 20, "French remembers what was confirmed", drv.pitch)
	drv.pitch = 55
	drv.loadSettings()  # Cancel
	h.dialogSet(drv, "bstlanguage", "fre"); h.settle(drv)
	c(drv.pitch == 20, "and not the change that was cancelled", drv.pitch)
	drv.loadSettings()
	# Real switches still save: ring to English, change, ring away and back.
	h.ringSet(drv, "bstlanguage", "eng"); h.ringSet(drv, "pitch", 45)
	h.ringSet(drv, "bstlanguage", "ger"); h.ringSet(drv, "bstlanguage", "eng"); h.settle(drv)
	c(drv.pitch == 45, "a real switch still remembers the language being left", drv.pitch)
	# A configuration profile switch is not a Cancel: what was set on the language being
	# left is real and must be kept.
	h.ringSet(drv, "bstlanguage", "rus"); h.ringSet(drv, "rate", 40)
	h.ringSet(drv, "bstlanguage", "eng"); h.ringSet(drv, "bstlanguage", "rus"); h.settle(drv)
	c(drv.rate == 40, "Russian has a remembered rate of its own", drv.rate)
	h.ringSet(drv, "rate", 70)
	# the other configuration profile has its own language and rate
	h.conf["speech"]["bestspeech"]["bstlanguage"] = "ger"; h.conf["speech"]["bestspeech"]["rate"] = 55
	drv.loadSettings(onlyChanged=True); h.settle(drv)
	c(drv.bstlanguage == "ger", "a configuration profile switch changes the language", drv.bstlanguage)
	h.ringSet(drv, "bstlanguage", "rus"); h.settle(drv)
	c(drv.rate == 70, "and Russian's rate from before the switch is still there", drv.rate)
	drv.terminate(); c.exit()

def f24_ring():
	c = h.Check("24: the settings ring only ever lists settings the current engine has")
	def check(drv, when):
		want = [s.id for s in drv.supportedSettings]
		c(h.ring.ids == want, "%s: the ring matches the engine's settings" % when, [i for i in (h.ring.ids or []) if i not in want] or (h.ring.ids is None and "ring never built"))
	drv = h.newDriver(bstlanguage="eng")
	c("headsize" not in [s.id for s in drv.supportedSettings], "English 2006 has no headsize setting")
	check(drv, "after NVDA starts on English 2006")
	drv.loadSettings()
	check(drv, "after Cancel in the voice settings")
	drv.loadSettings(onlyChanged=True)
	check(drv, "after a configuration profile switch")
	h.ringSet(drv, "bstlanguage", "rus"); h.settle(drv)
	check(drv, "after switching to Russian")
	c("latinvoice" in [s.id for s in drv.supportedSettings], "Russian offers the Latin text setting")
	h.ringSet(drv, "bstlanguage", "pol"); h.settle(drv)
	check(drv, "after switching to Polish")
	drv.terminate()
	drv = h.newDriver(firstLoad=True)
	check(drv, "after the very first load")
	drv.terminate()
	drv = h.newDriver(bstlanguage="pol")
	check(drv, "after NVDA starts on Polish")
	drv.terminate(); c.exit()

def ledger():
	c = h.Check("ledger: every index once, in order, one done per utterance, nothing after a cancel")
	drv = h.newDriver()
	seqs = [
		([I(1), TEXT, I(2)], [1, 2]),
		([I(3)], [3]),
		([I(4), "   ", I(5)], [4, 5]),
		([I(6), "Hello.", L("de"), "Guten Tag.", I(7), L("fr"), "Bonjour.", I(8), L(None), "Back.", I(9)], [6, 7, 8, 9]),
		([C(True), "a", I(10), C(False), "word", I(11)], [10, 11]),
		([TEXT], []),
	]
	for lang in ("classic", "eng", "pol", DATED):
		drv.bstlanguage = lang
		for seq, idx in seqs:
			_owed(c, drv, seq, [("index", i) for i in idx] + [("done",)], "%s %s" % (lang, idx))
	# cancel mid utterance: nothing further may arrive
	drv.bstlanguage = "eng"
	h.reset()
	fired = []
	def hook(player, data):
		# NVDA's cancel arrives while the first block of audio is on its way in.
		if data and not fired:
			fired.append(1)
			drv.cancel()
	h.WavePlayer.feedHook = hook
	drv.speak([I(20), (TEXT + " ") * 6, I(21)]); h.settle(drv); time.sleep(0.5)
	h.WavePlayer.feedHook = None
	late = [e for e in h.events if e in (("index", 21), ("done",))]
	c(fired and not late, "after a cancel no index or done arrives late", h.events)
	_owed(c, drv, [I(30), TEXT, I(31)], [("index", 30), ("index", 31), ("done",)], "and the next utterance is whole")
	c(not h.log.errors, "no errors logged", h.log.errors[:1])
	drv.terminate(); c.exit()

def f25_dotted_numbers():
	c = h.Check("25: dots in thousands groups and dates are not decimal points")
	drv = h.newDriver()
	for processing in (False, True):
		drv.numberProcessing = processing
		run = lambda lang, text: drv._buildRun(lang, [text])[0]
		for lang in ("ger", "dut", "ita", "spa", "por"):
			t = run(lang, "a 1.000 b 1.250.000 c 1.250,50 d 24.12.2026.")
			c("a 1.000 b 1.250.000 c 1.250,50 d 24.12.2026." in t, "%s: groups and dates reach the engine as written" % lang, t[-70:])
		word = drv._decimalWords["ger"]
		t = run("ger", "7.1 und 0.500 und 192.168.100.200 und 2026.1.4")
		want = " und ".join(x.replace(".", " %s " % word) for x in ("7.1", "0.500", "192.168.100.200", "2026.1.4"))
		c(want in t, "decimals, addresses and versions are still read with the decimal word", t[-110:])
		for lang in ("fre", "rus"):
			t = run(lang, "24.12.2026 1.000")
			c("24.12.2026 1 %s 000" % drv._decimalWords[lang] in t, "%s: dates are kept, a dot is still a decimal point" % lang, t[-50:])
		for lang in ("classic", "eng"):
			t = run(lang, "1.000")
			c("1 point 000" in t, "%s is unchanged" % lang, t[-30:])
		c(run("gre", "1.250") == run("gre", "1250"), "Greek reads a grouped number as one number", run("gre", "1.250"))
		c(run("pol", "24.12.2026") == run("pol", "24 12 2026"), "Polish reads a date as three numbers", run("pol", "24.12.2026"))
	drv.terminate(); c.exit()

if __name__ == "__main__":
	globals()[sys.argv[1]]()
