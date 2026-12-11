# -*- coding: UTF-8 -*-
# Minimal stand-ins for the NVDA and wx modules, so the add-on can be imported and its logic tested
# outside NVDA. Nothing here reproduces NVDA behavior beyond what the tests need.

import builtins
import itertools
import sys
import types

_constants = itertools.count(1)


class _WxModule(types.ModuleType):
	"""wx stand-in: CAPITAL names are ints, everything else is a subclassable class."""

	def __getattr__(self, name):
		if name.startswith("__"):
			raise AttributeError(name)
		if name.isupper():
			value = next(_constants)
		elif name.startswith("EVT_"):
			value = 0
		else:
			value = type(name, (object,), {"__init__": lambda self, *args, **kwargs: None})
		setattr(self, name, value)
		return value


def _module(name, **attributes):
	module = types.ModuleType(name)
	module.__dict__.update(attributes)
	sys.modules[name] = module
	return module


class FakeConf(dict):
	def __init__(self):
		super().__init__()
		self.spec = {}

	def __missing__(self, key):
		section = self[key] = {
			"interval": 60, "mode": "latest", "listed": "all", "nameFormat": "repo",
			"announce": "off", "markSeenOnClose": True, "showChange": False, "sort": "manual",
			"newRelease": "off", "releaseKinds": "all",
		}
		return section


class FakeAction:
	def __init__(self):
		self.handlers = []

	def register(self, handler):
		self.handlers.append(handler)

	def unregister(self, handler):
		self.handlers.remove(handler)


class FakeMainFrame:
	def __init__(self):
		self.calls = []

	def prePopup(self):
		self.calls.append("pre")

	def postPopup(self):
		self.calls.append("post")


def install(configPath="."):
	builtins._ = lambda text: text
	sys.modules["wx"] = _WxModule("wx")
	_module("addonHandler", initTranslation=lambda: None)

	class GlobalPlugin:
		scriptCategory = None

		def __init__(self):
			pass

		def terminate(self):
			pass

	_module("globalPluginHandler", GlobalPlugin=GlobalPlugin)

	def script(**metadata):
		def decorator(function):
			function.scriptMetadata = metadata
			return function
		return decorator

	repeats = types.SimpleNamespace(count=0)
	_module("scriptHandler", script=script, getLastScriptRepeatCount=lambda: repeats.count)
	messages = []
	beeps = []
	_module("ui", message=lambda text, *args, **kwargs: messages.append(text))
	_module("tones", beep=lambda hz, length, *args, **kwargs: beeps.append((hz, length)))
	_module(
		"queueHandler", eventQueue=object(),
		queueFunction=lambda queue, function, *args, **kwargs: function(*args, **kwargs),
	)
	conf = FakeConf()
	_module("config", conf=conf, post_configProfileSwitch=FakeAction())
	_module("globalVars", appArgs=types.SimpleNamespace(configPath=configPath))
	_module("api", copyToClip=lambda text, notify=False: True, getClipData=lambda: "")
	_module("logHandler", log=types.SimpleNamespace(
		error=lambda *a, **k: None, warning=lambda *a, **k: None,
		debugWarning=lambda *a, **k: None, info=lambda *a, **k: None,
	))

	class SettingsPanel:
		pass

	class NVDASettingsDialog:
		categoryClasses = []

	class BoxSizerHelper:
		def __init__(self, *args, **kwargs):
			pass

	settingsDialogs = _module(
		"gui.settingsDialogs", SettingsPanel=SettingsPanel, NVDASettingsDialog=NVDASettingsDialog,
	)
	guiHelper = _module("gui.guiHelper", BoxSizerHelper=BoxSizerHelper)
	mainFrame = FakeMainFrame()
	_module("gui", mainFrame=mainFrame, settingsDialogs=settingsDialogs, guiHelper=guiHelper)
	return types.SimpleNamespace(
		messages=messages, beeps=beeps, conf=conf, mainFrame=mainFrame, repeats=repeats,
	)
