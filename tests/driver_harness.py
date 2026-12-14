# Loads the REAL staged bestspeech driver against a model of the NVDA modules it uses and
# speaks through it. Under 64-bit Python the wrapper dll can't load, so the driver takes
# its helper path (as under 64-bit NVDA 2026); under 32-bit Python it synthesizes in
# process.
#
# The model follows the NVDA 2026.2 source where behaviour matters to the driver:
# * WavePlayer: a zero length feed only fires its callback while the stream is playing
#   (wasapi.cpp feed/sync), stop() forgets pending callbacks and stops the stream
#   (nvwave.py stop, wasapi.cpp completeStop), audio fed after a stop plays.
# * settings: initSettings/loadSettings/saveSettings as in autoSettings.py and
#   synthDriverHandler.py (first load saves defaults and never calls loadSettings).
# * the settings ring writes only the one key it changed (synthSettingsRing.py).
import sys, os, types, threading, ctypes, array, struct, time, json

SP = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.join(SP, "_work")
STAGE = os.environ.get("BST_STAGE") or os.path.join(WORK, "stage")
CONF = os.path.join(WORK, "nvdaconf")
os.makedirs(CONF, exist_ok=True)

def mod(name, **attrs):
	m = types.ModuleType(name)
	m.__dict__.update(attrs)
	sys.modules[name] = m
	return m

# Everything NVDA is told, in order: ("index", n) and ("done",).
events = []

class _Notifier:
	def __init__(self, name):
		self.name = name
		self.calls = []
		self.event = threading.Event()
	def notify(self, **kw):
		self.calls.append(kw)
		events.append((self.name, kw.get("index")) if self.name == "index" else (self.name,))
		self.event.set()

synthIndexReached = _Notifier("index")
synthDoneSpeaking = _Notifier("done")

class _AutoProp(type):
	def __init__(cls, name, bases, d):
		super().__init__(name, bases, d)
		names = set()
		for klass in cls.__mro__:
			for k in vars(klass):
				if k.startswith("_get_") or k.startswith("_set_"):
					names.add(k[5:])
		for n in names:
			hasSet = hasattr(cls, "_set_" + n)
			getter = (lambda self, n=n: getattr(self, "_get_" + n)())
			setter = (lambda self, v, n=n: getattr(self, "_set_" + n)(v)) if hasSet else None
			setattr(cls, n, property(getter, setter))

class DriverSetting:
	def __init__(self, id, displayNameWithAccelerator=None, availableInSettingsRing=False, defaultVal=None, useConfig=True, **kw):
		self.id = id
		self.displayNameWithAccelerator = displayNameWithAccelerator
		self.defaultVal = defaultVal
		self.useConfig = useConfig
class NumericDriverSetting(DriverSetting):
	def __init__(self, id, displayNameWithAccelerator=None, availableInSettingsRing=False, defaultVal=50, **kw):
		super().__init__(id, displayNameWithAccelerator, availableInSettingsRing, defaultVal, **kw)
class BooleanDriverSetting(DriverSetting):
	def __init__(self, id, displayNameWithAccelerator=None, availableInSettingsRing=False, defaultVal=False, **kw):
		super().__init__(id, displayNameWithAccelerator, availableInSettingsRing, defaultVal, **kw)

class StringParameterInfo:
	def __init__(self, id, displayName):
		self.id = id
		self.displayName = displayName

class VoiceInfo(StringParameterInfo):
	def __init__(self, id, displayName, language=None):
		super().__init__(id, displayName)
		self.language = language

# config.conf["speech"][<synth name>] is a plain dict here.
conf = {"speech": {"outputDevice": "default"}, "audio": {"outputDevice": "default"}}

class _Ring:
	"""globalVars.settingsRing: rebuilt from the synth's supported settings on demand."""
	def __init__(self):
		self.ids = None
		self.updates = 0
	def updateSupportedSettings(self, synth):
		self.ids = [s.id for s in synth.supportedSettings]
		self.updates += 1

ring = _Ring()

def changeVoice(synth, voice):
	# synthDriverHandler.changeVoice: set the voice, then rebuild the settings ring.
	if voice:
		synth.voice = voice
	ring.updateSupportedSettings(synth)

class BaseSynthDriver(metaclass=_AutoProp):
	name = ""
	def __init__(self):
		pass
	@classmethod
	def VoiceSetting(cls): return DriverSetting("voice")
	@classmethod
	def RateSetting(cls): return NumericDriverSetting("rate")
	@classmethod
	def RateBoostSetting(cls): return BooleanDriverSetting("rateBoost")
	@classmethod
	def PitchSetting(cls): return NumericDriverSetting("pitch")
	@classmethod
	def InflectionSetting(cls): return NumericDriverSetting("inflection")
	@classmethod
	def VolumeSetting(cls): return NumericDriverSetting("volume", defaultVal=100)
	@classmethod
	def _percentToParam(cls, percent, min, max):
		return int(round(float(percent) / 100 * (max - min) + min))
	@classmethod
	def _paramToPercent(cls, current, min, max):
		return int(round(float(current - min) / (max - min) * 100))
	def _get_availableVoices(self):
		return self._getAvailableVoices()
	def isSupported(self, settingID):
		return any(s.id == settingID for s in self.supportedSettings)
	# synthDriverHandler.SynthDriver.initSettings
	def initSettings(self):
		firstLoad = self.name not in conf["speech"]
		if firstLoad:
			conf["speech"][self.name] = {}
		for setting in self.supportedSettings:
			if not hasattr(self, setting.id):
				setattr(self, setting.id, setting.defaultVal)
		if firstLoad:
			changeVoice(self, self.voice if self.isSupported("voice") else None)
			self.saveSettings()
		else:
			self.loadSettings()
	def saveSettings(self):
		section = conf["speech"][self.name]
		for setting in self.supportedSettings:
			if setting.useConfig:
				section[setting.id] = getattr(self, setting.id)
	def loadSettings(self, onlyChanged=False):
		# synthDriverHandler.SynthDriver.loadSettings: the voice first, through
		# changeVoice, then every other setting from a list taken once.
		section = conf["speech"][self.name]
		if self.isSupported("voice"):
			voice = section.get("voice")
			if not onlyChanged or self.voice != voice:
				changeVoice(self, voice)
		elif not onlyChanged:
			changeVoice(self, None)
		for setting in self.supportedSettings:
			if not setting.useConfig or setting.id == "voice" or section.get(setting.id) is None:
				continue
			val = section[setting.id]
			if onlyChanged and getattr(self, setting.id) == val:
				continue
			setattr(self, setting.id, val)
	def terminate(self):
		pass

def ringSet(drv, settingId, value):
	"""What NVDA's synth settings ring does when the user changes a value with it."""
	if settingId == "voice":
		drv.voice = value
		drv.saveSettings()
	else:
		setattr(drv, settingId, value)
		conf["speech"][drv.name][settingId] = value

class _Cmd:
	pass
class IndexCommand(_Cmd):
	def __init__(self, index): self.index = index
class PitchCommand(_Cmd):
	def __init__(self, offset=0, multiplier=1):
		self._offset = offset
		self._multiplier = multiplier
	@property
	def offset(self):
		return self._offset
	@property
	def multiplier(self):
		if self._multiplier != 1:
			return self._multiplier
		if self._offset == 0:
			return 1
		defaultVal = conf["speech"]["bestspeech"]["pitch"]
		return float(defaultVal + self._offset) / defaultVal
class CharacterModeCommand(_Cmd):
	def __init__(self, state): self.state = state
class LangChangeCommand(_Cmd):
	def __init__(self, lang): self.lang = lang
class BreakCommand(_Cmd):
	def __init__(self, time=0): self.time = time

class WavePlayer:
	instances = []
	stopRaises = False
	openRaises = False
	feedHook = None  # called as feedHook(player, data) before the data lands
	def __init__(self, channels, samplesPerSec, bitsPerSample, outputDevice=None, **kw):
		if WavePlayer.openRaises:
			raise OSError("model: device cannot be opened")
		self.rate = samplesPerSec
		self.pcm = bytearray()
		self.log = []      # ("feed", nbytes) / ("stop",) / ("idle",)
		self.playing = False
		self.pending = []  # callbacks waiting for the stream to play
		WavePlayer.instances.append(self)
	def _take(self, data, size):
		if isinstance(data, int):
			return ctypes.string_at(data, size) if size else b""
		data = bytes(data)
		return data if size is None else data[:size]
	def _feed(self, data, onDone):
		if WavePlayer.feedHook:
			WavePlayer.feedHook(self, data)
		if data:
			self.pcm += data
			self.playing = True
		self.log.append(("feed", len(data)))
		if onDone:
			self.pending.append(onDone)
		self._fire()
	def _fire(self):
		if self.playing:
			pending, self.pending = self.pending, []
			for cb in pending:
				cb()
	def feed(self, data, size=None, onDone=None):
		self._feed(self._take(data, size), onDone)
	def sync(self):
		self._fire()
	def idle(self):
		self.log.append(("idle",))
		self._fire()
	def stop(self):
		if WavePlayer.stopRaises:
			raise OSError("model: wasPlay_stop failed")
		self.log.append(("stop",))
		self.pending = []
		self.playing = False
	def pause(self, switch): pass
	def close(self):
		self.log.append(("close",))

class OldWavePlayer(WavePlayer):
	"""The pre-WASAPI signature: feed(data, onDone=None), bytes only."""
	def feed(self, data, onDone=None):
		if not isinstance(data, (bytes, bytearray)):
			raise TypeError("model: old feed takes bytes, got %r" % type(data))
		if onDone is not None and not callable(onDone):
			raise TypeError("model: onDone is not callable: %r" % (onDone,))
		self._feed(bytes(data), onDone)

class _Log:
	errors = []
	def debug(self, *a, **k): pass
	def info(self, *a, **k): pass
	def debugWarning(self, *a, **k): pass
	def warning(self, msg, *a, **k): self.errors.append(("warning", msg))
	def error(self, msg, *a, exc_info=False, **k):
		import traceback
		self.errors.append(("error", msg, traceback.format_exc() if exc_info else ""))

class _Changer:
	"""gui.settingsDialogs.StringDriverSettingChanger: a combo box change in the dialog."""
	def __init__(self, driver, setting, container):
		self.driver = driver
		self.setting = setting
		self.container = container
	def __call__(self, evt):
		setattr(self.driver, self.setting.id, evt)

class _Container:
	def __init__(self): self.refreshed = []
	def updateDriverSettings(self, changedSetting=None): self.refreshed.append(changedSetting)

def dialogSet(drv, settingId, value):
	"""The user picks a value in the voice settings panel (not yet OK'd)."""
	setting = [s for s in drv.supportedSettings if s.id == settingId][0]
	sys.modules["gui.settingsDialogs"].StringDriverSettingChanger(drv, setting, _Container())(value)

writeAllowed = True
log = _Log()
nvwave = mod("nvwave", WavePlayer=WavePlayer)
mod("synthDriverHandler", SynthDriver=BaseSynthDriver, synthIndexReached=synthIndexReached, synthDoneSpeaking=synthDoneSpeaking, VoiceInfo=VoiceInfo)
mod("speech")
mod("speech.commands", IndexCommand=IndexCommand, PitchCommand=PitchCommand, CharacterModeCommand=CharacterModeCommand, LangChangeCommand=LangChangeCommand, BreakCommand=BreakCommand)
mod("config", conf=conf)
mod("winUser")
mod("autoSettingsUtils")
mod("autoSettingsUtils.driverSetting", DriverSetting=DriverSetting, BooleanDriverSetting=BooleanDriverSetting, NumericDriverSetting=NumericDriverSetting)
mod("autoSettingsUtils.utils", StringParameterInfo=StringParameterInfo)
mod("logHandler", log=log)
mod("globalVars", appArgs=types.SimpleNamespace(configPath=CONF, secure=False, launcher=False), settingsRing=ring)
mod("NVDAState", shouldWriteToDisk=lambda: writeAllowed)
mod("gui")
mod("gui.settingsDialogs", StringDriverSettingChanger=_Changer)

sys.path.insert(0, STAGE)
pkg = types.ModuleType("synthDrivers")
pkg.__path__ = [os.path.join(STAGE, "synthDrivers")]
sys.modules["synthDrivers"] = pkg
import importlib
bestspeech = importlib.import_module("synthDrivers.bestspeech")

PROFILES = os.path.join(CONF, "bestspeechLanguageProfiles.json")
# The config a user who has run the driver before would have: the default voice's values.
SAVED = {"bstlanguage": "classic", "voice": "fred", "rate": 50, "rateBoost": False, "pitch": 10, "inflection": 50, "volume": 85, "unvoicedVolume": 85, "headsize": "1", "excitation": "3", "numberProcessing": False, "abbreviations": True, "phrasePrediction": True}

def newDriver(freshProfiles=True, firstLoad=False, **saved):
	"""Loads the driver the way synthDriverHandler.getSynthInstance does."""
	if freshProfiles:
		try: os.remove(PROFILES)
		except OSError: pass
	if firstLoad:
		conf["speech"].pop("bestspeech", None)
	else:
		conf["speech"]["bestspeech"] = dict(SAVED, **saved)
	drv = bestspeech.SynthDriver()
	drv.initSettings()
	return drv

def reset():
	del events[:]
	del log.errors[:]
	synthIndexReached.calls[:] = []
	synthDoneSpeaking.calls[:] = []

def audio():
	"""(seconds, peak) of everything fed to the players since say() cleared them."""
	secs = 0.0
	peak = 0
	for p in WavePlayer.instances:
		a = array.array("h"); a.frombytes(bytes(p.pcm[:len(p.pcm) // 2 * 2]))
		secs += len(a) / p.rate
		if a:
			peak = max(peak, max(abs(x) for x in a))
	return secs, peak

def say(drv, seq, timeout=120):
	"""Speaks a sequence and returns (seconds, peak) once done fires, None on timeout."""
	for p in WavePlayer.instances:
		p.pcm = bytearray()
	synthDoneSpeaking.event.clear()
	drv.speak(seq)
	if not synthDoneSpeaking.event.wait(timeout):
		return None
	return audio()

def settle(drv, timeout=30):
	"""Waits until the driver's background queue is idle."""
	q = getattr(drv, "_bgQueue", None) or bestspeech.bgQueue
	end = time.time() + timeout
	while q.unfinished_tasks and time.time() < end:
		time.sleep(0.02)
	return not q.unfinished_tasks

def fakeHelper(mode):
	"""Makes the driver launch fake_helper.py in the given mode instead of b32_helper.exe."""
	real = bestspeech.subprocess.Popen
	def popen(args, **kw):
		return real([sys.executable, "-I", os.path.join(SP, "fake_helper.py"), mode], **kw)
	bestspeech.subprocess.Popen = popen
	return lambda: setattr(bestspeech.subprocess, "Popen", real)

class Check:
	def __init__(self, title):
		self.title = title
		self.failed = 0
		print("==", title, flush=True)
	def __call__(self, ok, what, detail=""):
		self.failed += not ok
		print(("  pass  " if ok else "  FAIL  ") + what + (("   [" + str(detail) + "]") if detail != "" else ""), flush=True)
	def exit(self):
		print("RESULT:", "ok" if not self.failed else "%d FAILED" % self.failed, flush=True)
		sys.stdout.flush()
		os._exit(1 if self.failed else 0)

if __name__ == "__main__":
	print("python bits:", struct.calcsize("P") * 8)
