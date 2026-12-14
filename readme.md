# b32_wrapper

## What is this?
In late 2024, someone who goes by rommix0 introduced the blind community to a windows x86 version of the ancient yet saught after Keynote Gold speech synthesis engine.

Unfortunately, this version of the synthesizer came with the one major flaw that it's only output method was via the Win32 WaveOut API. This means that you couldn't use this to, for example, synthesize speech to a wave file, add effects to the output etc.

This project negates the aformentioned issue by actually hooking the waveOut functions and capturing the audio output sent to them, building it into a single, easily accessible memory buffer.

Bestspeech outputs audio in 16 bit 11025hz mono pcm.

## Language support

In addition to the classic 1994 b32_tts.dll, the wrapper can load the stripped down 2006 "v2" builds of BeSTspeech which shipped with Lingvosoft Talking Dictionary products and were preserved by Rommix. These come as one dll per language (dll_eng.dll, dll_fre.dll, dll_ger.dll, dll_spa.dll, dll_ita.dll, dll_por.dll, dll_dut.dll, dll_pol.dll, dll_rus.dll, dll_gre.dll, dll_heb.dll, dll_ara.dll, dll_jpn.dll) and accept unicode text, which is what makes the non Latin scripts work. The wrapper detects which flavor of dll it was given from the dll's exports, so you simply pass a v2 dll path to bst_init where you'd normally pass b32_tts.dll.

A few things to be aware of with the v2 dlls:

* Text passed to the speak functions is interpreted as utf-8 for v2 dlls, unlike the classic engine which takes windows-1252 bytes verbatim.
* Most v2 dlls declare a 10000hz output format, which renders their voices audibly deep and chesty; playing them at the classic engine's 11025hz overshoots into chipmunk instead. The family's true rate is 10800hz: formant envelope alignment against the classic engine peaks there, and the Russian dll is the one build that actually declares it. The wrapper therefore plays all v2 output at 10800hz; bst_get_sample_rate, generated wav headers and the NVDA addon all follow.
* There is no parameter interface in these builds, but most of the language frontends still understand the inline tilde commands (~r rate, ~f pitch, ~g gain, ~u unvoiced gain and ~e excitation including whisper all work), which is how the wrapper and the NVDA addon apply settings to them. The ~v headsize and ~h inflection commands are ignored by all v2 dlls (verified empirically: any value produces byte identical audio), so the NVDA addon hides those two sliders while a v2 language is active.
* Three language builds are special, established by byte comparing and whisper-transcribing their output: Polish reads tilde commands aloud as text, Japanese vocalizes a short artifact per command while applying no effect, and Greek strips commands together with all other non-Greek text (it only speaks Greek script). For these three the NVDA addon sends plain text only, realizes the rate setting through the bundled sonic time stretcher and volume through the wrapper's soft-limited output gain (bst_set_output_gain), and hides the settings that can't work. Arabic's dll is a stub that only ever emits silence, so it isn't offered at all.
* The v2 dlls have a quirk where after synthesizing an utterance they blindly sleep for the audio's entire real time duration. The wrapper hooks Sleep and skips that nap on the synthesis thread, so speaking through them is just as instant as the classic engine.
* Every build has fixed internal text buffers and the sizes differ per language, so the wrapper chunks text with per-dll limits (see bst_v2_limits in b32_v2.cpp). Three failure shapes were measured: overflowing the ~256 byte text buffer crashes outright; a phrase-break-free stretch that overflows the phrase buffer is dropped entirely and silently, with plain-text ceilings ranging from Hebrew's ~41 chars (spaces don't reset its counter, only punctuation does) through Portuguese's ~115 up to Dutch's ~160; and some builds truncate instead of dropping - Russian caps any whitespace-free token near 48 chars (and skips long Latin tokens entirely no matter what), while Japanese stops synthesizing at roughly nine seconds of audio per call, which no punctuation resets, so it is chunked near 40 chars. The phrase buffers hold normalized text, so digits and URL symbols count several times their length. Not every phrase break empties the phrase buffer either: a line break does not on any build but Russian, and on the Greek builds a comma does not, so short lines joined by line breaks (an NVDA notification) or a long comma-separated Greek sentence went silent as a whole once together they passed the phrase limit. Both are still used as places to cut, since the engine flushes its buffer at the end of every call, but the chunker no longer counts them as resetting the limit. Russian additionally garbles whole utterances past ~235 chars when commas are dense, and Hebrew degrades past ~90 chars regardless of punctuation; their chunk limits are lowered to match.
* Each Say_TTS call is synthesized into a fixed audio buffer (~512kb, about 24 seconds for English) which WRAPS when the utterance outgrows it - the beginning of the audio silently vanishes and only the tail plays. Comma-delimited digit lists are dense enough in audio to hit this within the text limits, and slow ~r rates stretch anything toward it, so the chunker also budgets each chunk's predicted audio, scaled by the ~r value it finds in the chunk's command prefix.
* The engines reset every inline command at each Say_TTS call, so the chunker re-applies the leading command run (spaces between commands included) to every chunk, and also carries forward any command met part way through the text, such as NVDA's spelling mode or a capital's pitch change, so it survives the next cut. No cut lands inside a run of digits, since "2026" split in two is read as two numbers; the one exception is a number so long that its audio would not fit the buffer described above (about 33 digits at the neutral rate, fewer at slow rates), which is cut where it stands rather than lose its beginning.
* The v2 frontends convert wide text to narrow bytes through the system codepage and read them against DOS-era tables, so typographic punctuation is announced as letter names (a curly left quote becomes "O circumflex", a right one "O diaeresis"). The NVDA addon maps curly quotes, guillemets, ellipses and typographic hyphens to their plain ascii equivalents, which the engines handle silently.
* The Russian frontend, in every build, mishandles round and curly brackets. A closing ")" or "}" ends the utterance at that point, so the rest of it is never spoken, and also makes the engine ignore the inline commands of the next Say_TTS call, which is spoken at the engine's own default rate, pitch and gain before the call after it returns to normal. Navigating English interface text with Russian selected ("Russian (July 2006)") made speech keep dropping to default settings and coming back. The NVDA addon turns round and curly brackets into commas for Russian; square brackets are read correctly and are left alone.

* Every setting of the NVDA addon is also in NVDA's synth settings ring, checkboxes included, and the voice settings panel lists them in the same order as the ring. NVDA builds a control only when its setting is first offered, and puts a control built later (a slider coming back on a language change, or "Language for Latin text" when its checkbox is ticked) at the end of the list and after all of NVDA's own voice options in the tab order. So the addon builds all of its controls when the panel opens, hidden where the language has no use for them; a language change or the checkbox then only shows and hides them, and they stay in ring order, also for tab.
* The Russian and Greek frontends have no tables for Latin letters and drop them without a sound (an English word reaches them as the same bytes as an empty utterance; only symbols such as "+", read as "плюс", survive). So that nothing goes silent, the NVDA addon deals with Latin text for them in one of two ways. By default it hands the Latin stretches to an English dll, so a program's name or a link inside a Russian sentence is spoken by the English voice: this is the "Read Latin text with another language's voice" setting, offered on these two languages only. Beside it, while it is ticked, "Language for Latin text" picks which voice that is: any Latin-script build present, the classic engine, the dated builds and Polish included, so Latin words can be read as German or French as well as English. It starts on the 2006 English build (the same sample rate as the other v2 dlls, so there is no gap at the change), or the classic engine if that build is absent, and returns to that choice if the chosen dll goes missing. Text NVDA marks as being in the chosen language goes to that same build, so there is one voice for it. The Latin stretches are spoken with that language's own settings, the ones it was left with when it was last the selected language (voice, rate, pitch, volume, unvoiced volume and the rest), so it sounds the way it was set up rather than taking on the Russian or Greek sliders; a language that has never been selected uses the current sliders instead. A capital Latin letter is raised from that voice's own pitch. With the setting off, or with no Latin-script dll present, it rewrites Latin words in the engine's own alphabet before sending them (nvda/synthDrivers/_bst_translit.py). That follows English spelling rules ("computer" becomes "компутер", "Microsoft" "микрософт"), spells out acronyms and vowel-less words such as NVDA and https with the English letter names, and reads single letters by their English names in character mode, switching the engine's own spelling mode off around them. Text NVDA marks as English still goes to an English dll through automatic language switching; Hebrew and Japanese read Latin letters themselves and are left alone.

The command line utility grew a matching -d switch to select the engine dll, for example ```b32_spk -dC:\path\to\dll_ger.dll -t"Guten Tag!" -fout.wav```

The NVDA addon exposes all of this as a Language combo box in the synthesizer settings dialog. Copy any v2 language dlls you have into the addon's synthDrivers folder (next to b32_tts.dll) and they will appear in the list alongside Classic English, which remains the default. Voices, rate boost and the other settings work on every language.

### The 2005 builds

Rommix's BeSTspeech repository also holds an earlier set of the language dlls, in its v2/2005 DLLs folder (TTS_ENG.DLL and friends, built between June 2005 and March 2006). They export the same three functions as the 2006 builds, but their Say_TTS takes narrow text in the language's Windows codepage where the 2006 builds take wide text; handed a wide string they speak its first letter and stop. The wrapper tells the two generations apart from the dll's own code (every 2006 Say_TTS refers to WideCharToMultiByte within its first few instructions, no 2005 one does) and converts each chunk to the codepage the 2006 build of that language uses internally: 1252 for the western European languages, 1250 Polish, 1251 Russian, 1253 Greek, 1255 Hebrew and 932 Japanese. Callers pass utf-8 either way, and chunking, limits and commands work the same.

They are included in the bin folder beside the 2006 builds, renamed as below after their build dates and otherwise unchanged. The name is how the wrapper finds each one's language (the three letters after dll_) and how the NVDA addon lists it:

* TTS_ENG.DLL as dll_eng_200506.dll
* TTS_FRE.DLL as dll_fre_200603.dll
* TTS_GER.DLL as dll_ger_200506.dll
* TTS_GRE.DLL as dll_gre_200507.dll
* TTS_GRE_2.DLL as dll_gre_200510.dll
* TTS_ITA.DLL as dll_ita_200506.dll
* TTS_JARO.DLL (Japanese) as dll_jpn_200512.dll
* TTS_POR.DLL as dll_por_200506.dll
* TTS_RUS.DLL as dll_rus_200508.dll
* TTS_RUS_2.DLL as dll_rus_200509.dll
* TTS_SPA.DLL as dll_spa_200506.dll

In the NVDA addon each then appears as its own entry of the Language combo box, after that language's 2006 build. Every v2 entry is labelled with the month and year its dll was built, read from the file itself, for example "German (October 2006)" and "German (June 2005)", so it is plain which build is loaded. Automatic language switching keeps using the 2006 build of a language unless a dated build of it is the selected one.

Eight of the eleven produce audio identical, sample for sample, to their 2006 counterparts on every text tried, so the 2006 builds of those appear to be the same engine with a wide text entry point added. German of June 2005, Italian of June 2005 and Greek of July 2005 differ audibly from the later builds.

The addon also supports NVDA's automatic language switching. With it enabled in NVDA's speech settings, a stretch of text marked as being in another language is spoken by that language's dll and the rest of the sentence continues on the one you selected, so a French quotation in an English document is read in French. There is one dll per language, so dialects fall back to their base language (en-GB and en-US are both just English) and languages with no dll present stay on your selected language; NVDA reports those as unsupported if you have asked it to. Because the switch happens mid utterance, an engine is kept loaded for each language that gets spoken rather than being reloaded on every switch, and the classic engine's 11025hz output and the v2 dlls' 10800hz each get their own audio player. The v2 dlls are about 12db quieter than the classic engine, which is why they default to a higher volume; that same offset is applied to a switched-to stretch so the sentence doesn't change loudness half way through.

## How to build?
This project uses the SCons build system. If you have scons and a c++ compiler installed and on your path, you can just run scons -s in the root of this project to generate a .dll wrapper, a test program and a statically linked high level command line utility. Prebuilt binaries are provided on the releases page, or you can fork the repository and run the build action.

## How to use?

### Command line utility
If you just want to speak text out loud or to a file, you are likely going to be much more interested in the high level command line utility created from this wrapper instead of the wrapper's API itself. After downloading a binary release or building the project from source, you will see the file bin/b32_spk.exe. You can run b32_spk -h for the most up-to-date help on the program.

In short, the accepted switches are -v to select a voice, -t to set text to speak, -f to set an output filename and -r to set the speech rate.

For example,

```b32_spk -ftts.wav -vHary -t"Hi there, my name is Hary!"```

You can set the voice to a single questionmark (?) to list available voices. For example, ```b32_spk -v?```

## NVDA addon

This repository comes bundled with an NVDA addon that uses this wrapper. You can find a prebuilt version of the addon on this repository's releases page. To make it from source, build b32_wrapper.dll, then copy bin/b32_tts.dll and bin/b32_wrapper.dll to the nvda/synth_drivers folder, before zipping the nvda directory up into a .nvda-addon package and installing it. This addon gives control of many parameters from basic things like pitch and rate to fun things like head size, excitation and unvoiced volume. It also comes bundled with Rommix's voices like the wrapper itself does, though the custom voices are done in the addon instead of using the wrapper's functionality for the purposes of updating the NVDA parameter sliders in realtime as a new voice is selected.

### API
The main thing to note is that the dll generated by this project, b32_wrapper.dll, should be loaded and used in place of b32_tts.dll which this wrapper will handle internally.

The interface is only composed of a few functions, not all of which you will need:


```const char** bst_voices(int* count = nullptr);```

You can call this function to get a list of supported voice names. These are actually entirely defined by this wrapper as a bonus, using values provided by @rommix0's BST.h file. The result is a null terminated array of null terminated c strings.


```bst_state* bst_init(const char* module_path = "b32_tts.dll");```

```bst_state* bst_init_w(const wchar_t* module_path = L"b32_tts.dll");```

Call this function to initialize an instance of the tts engine and associated wrapper. The module_path argument can be set to any valid relative or absolute path to b32_tts.dll, which will be internally loaded upon a call to this function.


```void bst_free(bst_state* s);```

Call this function when you are done using the engine.


```char* bst_speak(bst_state* s, long* size, const char* text, int voice = 0, int rate = 0, int gain = 0, bool pcm_header = true);```

The main attraction as it were, this function converts a string of text to a byte array of pcm audio data using the bestspeech engine. The size argument should point to an integer that will be filled with the number of bytes returned. The voice argument can be >=0 to use a builtin voice (call bst_voices for a list), or a negative value to pass the text string to the synthesizer verbatim. Rate can be >0 to speed up, <0 to slow down. I believe gain is in db. If pcm_header is set to false, the 44 byte RIFF header will be omited from the output. Free return values with bst_speech_free.


```void bst_speak_async(bst_state* s, bst_async_callback callback, void* callback_user, const char* text, int voice = 0, int rate = 0, int gain = 0);```

This version of the speak function allows your application to receive audio data as it is being synthesized, both for faster response times and for fewer memory management headaches. The callbacks take the signature ```bool bst_async_callback(char* text, long size, void* user)``` and only follow a couple of rules. Most importantly, you must process the provided data block BEFORE! the callback function returns, or else it's state in memory is undefined. Copy it if you need to. The callback can return false to abort synthesis, true to continue. The size argument is in bytes. This version of the function does not support PCM headers as it is designed for situations where it's output is meant to be streamed directly to an audio interface.


```void bst_speech_free(char* data);```

Call this to free any data returned by bst_speak. Do not use this within the context of bst_speak_async.


```int bst_get_sample_rate(bst_state* s);```

Returns the engine's output sample rate in hz: 11025 for the classic engine, 10800 for the v2 language dlls (by deliberate override of the misdeclared 10000hz formats most of them report; see the language support section).


```bool bst_is_v2(bst_state* s);```

Returns true if the loaded dll is a 2006 v2 language dll rather than the classic engine.


```void bst_set_output_gain(bst_state* s, float gain);```

Applies a linear software gain to all audio the engine produces from then on (1 leaves it untouched). Peaks past about three quarters of full scale are bent smoothly toward full scale rather than hard clipped. Meant for engines whose ~g gain command can't be used; the NVDA addon's helper protocol carries it as a float after the rate multiplier.


## About the bundled engine dlls

The code of this project is released into the public domain, and anyone may redistribute it. That does not extend to the speech engine it wraps, which is not ours. b32_tts.dll and the dll_*.dll language builds in the bin folder are original, unmodified BeSTspeech binaries by Berkeley Speech Technologies (the 2005 builds are renamed, as listed above, and otherwise untouched). They were preserved and published by third parties (the language builds of both generations come from Rommix's BeSTspeech repository) and are vendored here only so that the wrapper and the NVDA addon work out of the box. We claim no rights to them, and nothing here is sold.

If you hold rights to these files and want them removed, open an issue on this repository or use GitHub's copyright removal form, and they will be taken out.

## Notes
* This has not been tested in a multithreaded conntext. It's probably best to create a new bst_state for each thread.
* The classic engine's audio is not passed on quite as the engine makes it. The engine switches its sound off and on with no fade: wherever it goes silent it writes exact zeros from one sample to the next, mid-wave, and it comes back at full strength the same way. That happens at the silence inside every stop consonant and at a 66 sample (6 ms) hole it leaves at many of the joins between sounds (four inside the word "application", about 150 in a minute of text, at every rate, voice and bit depth), and each hard edge is a small click: the crackle the classic voice has always had. The wrapper fades the 24 samples before any run of at least 8 exact zeros and the 16 samples after it, leaving the timing untouched. To do that it holds the engine's last 32 samples back until it knows what follows, so audio reaches the callback 3 ms behind the engine and the held samples arrive when the utterance ends. The v2 dlls have no such holes and are not processed.
* If you want to build the wrapper statically, make sure to define b32w_export to an empty value on the compiler command line so that the dllexport attribute won't be applied to the wrapper's functions, and make sure to link with bin/MinHook.lib in that case.
* I did try to be careful here and make sure that the waveout hooks won't interfear with any other genuine usage of waveout in programs that use this wrapper. This is acomplished with a thread_local HWAVEOUT comparison check that should passthrough any hooked waveout calls on threads other than the one invoking the tts engine, or even calls on the same thread but that belong to a different HWAVEOUT handle than our fake one. This at least works to the extent that NVDA's WaveOut support does work with the bestspeech addon.
