// Support for the "v2" language dlls (dll_eng.dll, dll_rus.dll etc), stripped down 2006
// builds of BeSTspeech that shipped with Lingvosoft Talking Dictionary products. Thanks to
// @rommix0 for preserving these and for the original Init_TTS/Say_TTS/DeInit_TTS definitions.
//
// These dlls differ from the classic 1994 b32_tts.dll in a few important ways:
// * They export only Init_TTS, DeInit_TTS and Say_TTS. There is no bstSetParams, so rate
//   and gain must be applied with inline tilde commands (which the text frontend still
//   parses) or by post-processing the captured audio.
// * Say_TTS takes wide character text, which is what makes the non English languages work.
// * Each utterance is synthesized into a single buffer, played via one waveOutWrite, after
//   which the dll blindly sleeps out the audio's real time duration before returning. The
//   wrapper's Sleep hook (see b32_wrapper.cpp) skips that nap so synthesis is instant.
// * Output is 16 bit mono like the classic engine. Most dlls declare 10000hz formats,
//   which renders them audibly deep; formant alignment against the classic engine and
//   the Russian dll's honest 10800 declaration both point to 10800hz as the family's
//   true rate, so the wrapper overrides all v2 output to 10800 (see waveOutOpenHook).
// This is released into the public domain.

#include <stdio.h>
#include <stdlib.h>
#include <windows.h>
#include "b32_state.h"

// Set the B32_DEBUG environment variable to trace chunking decisions on stderr.
static bool bst_v2_debug() {
	static int cached = -1;
	if (cached < 0) cached = getenv("B32_DEBUG")? 1 : 0;
	return cached == 1;
}

// Text limits vary per build; all were measured by length ladders against each dll
// (durations flatten at truncation, drop to zero at a whole-phrase drop, and the
// process dies past the hard buffer end around 256). Values here sit safely under the
// worst measured ceiling for each dll; everything is in the same expansion-weighted
// characters the chunker's scan counts.
// * phrase: most builds DROP a phrase-break-free stretch that overflows their phrase
//   buffer. Plain-text ceilings: por 113-117, ita 119-123, spa 125-129, fre/gre/pol
//   131-139, ger 141-149, dut 151-169, eng >=140 (content dependent; normalization
//   can shorten the effective room, hence the margins).
// * token: Russian resets its counter at spaces but truncates a single whitespace-free
//   token past ~48 chars (and silently skips long Latin tokens entirely, cut or not).
//   Hebrew's counter ignores spaces altogether - only punctuation resets it - and its
//   budget is a tiny ~41 chars.
// * chunk: Russian garbles the whole utterance past ~235 chars when commas are dense
//   (other builds hold to ~250); Hebrew produces partial output past ~90 regardless of
//   punctuation; Japanese truncates at ~9 SECONDS of synthesized audio, which no
//   punctuation resets, so its calls must stay near 40 chars (~8s at neutral rate).
//
// The filename's language code also picks the codepage the frontend reads its narrow
// text in. These are not guesses: each 2006 build pushes its codepage as a constant
// right before the WideCharToMultiByte call at the top of Say_TTS (1252 for the
// western European builds, 1250 Polish, 1251 Russian, 1253 Greek, 1255 Hebrew, 932
// Japanese). Only the name's first three letters after dll_ are read, so dated copies
// like dll_eng_200506.dll share their language's profile.
static void bst_v2_limits(bst_state* s) {
	s->v2_chunk_limit = 240;
	s->v2_phrase_limit = 112;
	s->v2_token_limit = 112;
	s->v2_comma_resets = true;
	s->v2_codepage = 1252;
	wchar_t path[MAX_PATH];
	if (!GetModuleFileNameW(s->dll, path, MAX_PATH)) return;
	wchar_t* base = wcsrchr(path, L'\\');
	base = base? base + 1 : path;
	_wcslwr(base);
	if (wcsncmp(base, L"dll_", 4) != 0) return;
	const wchar_t* lang = base + 4;
	if (!wcsncmp(lang, L"por", 3)) s->v2_phrase_limit = s->v2_token_limit = 94;
	else if (!wcsncmp(lang, L"ita", 3)) s->v2_phrase_limit = s->v2_token_limit = 100;
	else if (!wcsncmp(lang, L"spa", 3)) s->v2_phrase_limit = s->v2_token_limit = 104;
	else if (!wcsncmp(lang, L"fre", 3) || !wcsncmp(lang, L"gre", 3) || !wcsncmp(lang, L"pol", 3)) s->v2_phrase_limit = s->v2_token_limit = 108;
	else if (!wcsncmp(lang, L"rus", 3)) { s->v2_chunk_limit = 224; s->v2_token_limit = 40; }
	else if (!wcsncmp(lang, L"heb", 3)) { s->v2_chunk_limit = 88; s->v2_phrase_limit = 34; s->v2_token_limit = 34; }
	else if (!wcsncmp(lang, L"jpn", 3)) s->v2_chunk_limit = 40;
	if (!wcsncmp(lang, L"gre", 3)) s->v2_comma_resets = false;
	if (!wcsncmp(lang, L"pol", 3)) s->v2_codepage = 1250;
	else if (!wcsncmp(lang, L"rus", 3)) s->v2_codepage = 1251;
	else if (!wcsncmp(lang, L"gre", 3)) s->v2_codepage = 1253;
	else if (!wcsncmp(lang, L"heb", 3)) s->v2_codepage = 1255;
	else if (!wcsncmp(lang, L"jpn", 3)) s->v2_codepage = 932;
}

// The 2005 builds (TTS_ENG.DLL and friends, mid 2005 to early 2006) export the same
// three names as the 2006 ones, but their Say_TTS takes NARROW text: handed a wide
// string they read its first byte, speak that one letter and stop at the zero that
// follows. The difference is visible in the code. Every 2006 Say_TTS converts its
// argument with WideCharToMultiByte within its first 70 bytes; every 2005 Say_TTS is
// a 28 byte stub that passes its argument straight through to the frontend. So: find
// the dll's import slot for WideCharToMultiByte and look for a reference to it at the
// top of Say_TTS. No reference means the dll wants narrow text. (The import itself
// proves nothing, since the C runtime inside every build pulls it in.)
static bool bst_v2_takes_narrow(bst_state* s) {
	const BYTE* base = (const BYTE*)s->dll;
	const IMAGE_DOS_HEADER* dos = (const IMAGE_DOS_HEADER*)base;
	if (dos->e_magic != IMAGE_DOS_SIGNATURE) return false;
	const IMAGE_NT_HEADERS* nt = (const IMAGE_NT_HEADERS*)(base + dos->e_lfanew);
	if (nt->Signature != IMAGE_NT_SIGNATURE) return false;
	const IMAGE_DATA_DIRECTORY& dir = nt->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_IMPORT];
	if (!dir.VirtualAddress) return false;
	const void* slot = nullptr;
	for (const IMAGE_IMPORT_DESCRIPTOR* imp = (const IMAGE_IMPORT_DESCRIPTOR*)(base + dir.VirtualAddress); imp->Name && !slot; imp++) {
		if (!imp->OriginalFirstThunk) continue; // Names are gone once bound; these builds all keep them.
		const IMAGE_THUNK_DATA* names = (const IMAGE_THUNK_DATA*)(base + imp->OriginalFirstThunk);
		const IMAGE_THUNK_DATA* slots = (const IMAGE_THUNK_DATA*)(base + imp->FirstThunk);
		for (int i = 0; names[i].u1.AddressOfData; i++) {
			if (IMAGE_SNAP_BY_ORDINAL(names[i].u1.Ordinal)) continue;
			const IMAGE_IMPORT_BY_NAME* name = (const IMAGE_IMPORT_BY_NAME*)(base + names[i].u1.AddressOfData);
			if (!strcmp((const char*)name->Name, "WideCharToMultiByte")) {
				slot = &slots[i];
				break;
			}
		}
	}
	if (!slot) return true; // Can't convert wide text without it.
	// Stay inside the image while scanning, however close to its end Say_TTS sits.
	const BYTE* code = (const BYTE*)s->v2_say;
	const BYTE* end = base + nt->OptionalHeader.SizeOfImage;
	if (code < base || code >= end) return false;
	size_t span = (size_t)(end - code) < 128? (size_t)(end - code) : 128;
	for (size_t i = 0; i + sizeof(slot) <= span; i++) {
		if (!memcmp(code + i, &slot, sizeof(slot))) return false;
	}
	return true;
}

// On top of the text-side limits, the engines synthesize each Say_TTS call into a
// fixed audio buffer (~512kb, about 24 seconds at 10800hz for English) and WRAP when
// the utterance's audio outgrows it: the single waveOutWrite then delivers only the
// remainder past the last wrap point, so the utterance's BEGINNING silently vanishes.
// Reproduced with a comma-delimited number list ("1, 2, 3, ... 34"): at ~r0 only the
// tail from "31" survives, at ~r55 it starts at "23", while at ~r-29 (faster, so
// under 24s of audio) it speaks completely. Digit lists are audio dense (~0.85s per
// "31, ") and slow rates stretch everything, which is how a chunk that respects every
// text limit can still overflow the ring. The chunker therefore also budgets each
// chunk's PREDICTED AUDIO, scaling by the engine's ~r rate parsed from the chunk
// prefix, using the same measured speed curve the NVDA driver uses for sonic.
static const struct { int r; float speed; } bst_v2_rate_curve[] = {
	{ 200, 0.371f }, { 100, 0.539f }, { 0, 1.0f }, { -45, 1.660f }, { -61, 2.113f }, { -90, 2.711f }
};

static float bst_v2_rate_speed(int r) {
	const int n = sizeof(bst_v2_rate_curve) / sizeof(bst_v2_rate_curve[0]);
	if (r >= bst_v2_rate_curve[0].r) return bst_v2_rate_curve[0].speed;
	if (r <= bst_v2_rate_curve[n - 1].r) return bst_v2_rate_curve[n - 1].speed;
	for (int i = 0; i < n - 1; i++) {
		int r1 = bst_v2_rate_curve[i].r, r2 = bst_v2_rate_curve[i + 1].r;
		if (r <= r1 && r >= r2) {
			float s1 = bst_v2_rate_curve[i].speed, s2 = bst_v2_rate_curve[i + 1].speed;
			return s1 + (s2 - s1) * (float)(r1 - r) / (float)(r1 - r2);
		}
	}
	return 1.0f;
}

// Weighted characters allowed per chunk before its audio risks the ring. 260 keeps
// plain prose at neutral rate (240-char chunks, ~20s) uncut, while digit-heavy text
// (weighted several times its raw length, like its audio) is cut far earlier, and a
// slow ~r shrinks the budget in proportion to how much longer it makes the audio.
#define V2_AUDIO_BUDGET_BASE 260
// What an honored phrase break adds to that weight: its pause (see the chunk scan).
#define V2_SENTENCE_PAUSE_WEIGHT 12
#define V2_COMMA_PAUSE_WEIGHT 5

// The last ~r in the prefix counts, as it does to the engine: a built-in voice brings
// its own "~r0]" ahead of the rate the caller asked for.
static int bst_v2_audio_budget(const wchar_t* prefix, int prefix_len) {
	int r = 0;
	for (int i = 0; i + 1 < prefix_len; i++) {
		if (prefix[i] != L'~' || prefix[i + 1] != L'r') continue;
		int j = i + 2, sign = 1, val = 0;
		if (j < prefix_len && prefix[j] == L'-') { sign = -1; j++; }
		bool digits = false;
		while (j < prefix_len && prefix[j] >= L'0' && prefix[j] <= L'9') { val = val * 10 + (prefix[j] - L'0'); j++; digits = true; }
		if (digits && j < prefix_len && prefix[j] == L']') r = sign * val;
	}
	int budget = (int)(V2_AUDIO_BUDGET_BASE * bst_v2_rate_speed(r));
	return budget < 48? 48 : budget;
}

bool bst_v2_setup(bst_state* s) {
	s->v2_init = (v2InitFunc)GetProcAddress(s->dll, "Init_TTS");
	s->v2_deinit = (v2DeInitFunc)GetProcAddress(s->dll, "DeInit_TTS");
	s->v2_say = (v2SayFunc)GetProcAddress(s->dll, "Say_TTS");
	if (!s->v2_init || !s->v2_say) return false;
	s->is_v2 = true;
	// Every v2 rate the wrapper reports is 10800 (see waveOutOpenHook). Set it here as
	// well, not only when the dll opens audio, so a warmup that produces no sound (Greek
	// strips the Latin warmup text) can't leave callers configuring a 10000hz player.
	s->sample_rate = 10800;
	bst_v2_limits(s);
	s->v2_narrow = bst_v2_takes_narrow(s);
	if (bst_v2_debug()) fprintf(stderr, "[v2] text interface: %s, codepage %u\n", s->v2_narrow? "narrow (2005 build)" : "wide (2006 build)", s->v2_codepage);
	s->v2_init();
	return true;
}

// The v2 dlls have a fixed internal text buffer and crash outright on long input:
// measured limits are 252 characters for the European builds (a 256 byte buffer) and
// ~580 for Japanese. Text is therefore split into chunks below the smallest limit at
// sentence or word boundaries. Inline tilde commands reset on every Say_TTS call
// (verified: identical audio before and after a commanded utterance), so the leading
// command run is parsed off and re-applied to every chunk.
//
// They also have a fixed PHRASE buffer: the frontend accumulates text between
// punctuation marks to shape prosody, and a punctuation-free stretch that overflows it
// is dropped in its entirety without a sound (or truncated, on the builds that are
// merciful). Mastodon handles and other long unpunctuated runs hit this constantly,
// and a dot only counts as punctuation when whitespace follows it, so
// "user.example.com" does not reset the counter. Chunk cuts are therefore forced so
// that no chunk contains a run longer than the dll's limits (see bst_v2_limits); the
// engine flushes its phrase buffer at end of input, so a mid-sentence chunk end acts
// as a phrase break.

static bool bst_v2_is_break(wchar_t c) {
	return c == L'.' || c == L'!' || c == L'?' || c == L'\n' || c == 0x3002 || c == 0xFF01 || c == 0xFF1F;
}

static bool bst_v2_is_space(wchar_t c) {
	return c == L' ' || c == L'\t' || c == L'\n';
}

// A phrase break the engine actually honors: sentence punctuation or comma, but only
// when followed by whitespace or end of text. Every one of these is a good place to cut
// a chunk (the engine flushes its phrase buffer at the end of each call), but not every
// one empties the phrase buffer inside a call; see bst_v2_resets_phrase.
static bool bst_v2_phrase_break_at(const wchar_t* text, int len, int i) {
	wchar_t c = text[i];
	bool punct = bst_v2_is_break(c) || c == L',' || c == 0x3001 || c == 0xFF0C;
	if (!punct) return false;
	return i + 1 >= len || bst_v2_is_space(text[i + 1]);
}

// Whether a phrase break inside one call also empties the engine's phrase buffer, so
// the phrase limit starts counting again after it. Measured with "word word<p> "
// ladders against every dll: a line break does not, on any build but Russian, so a
// few short lines joined by line breaks (an NVDA notification, a list) went silent as
// a whole once together they passed the phrase limit (130 to 207 chars, by build). On
// the Greek builds a comma does not either (silent from 154). Sentence punctuation
// does on all of them.
static bool bst_v2_resets_phrase(const bst_state* s, wchar_t c) {
	if (c == L'\n') return false;
	if (c == L',' || c == 0x3001 || c == 0xFF0C) return s->v2_comma_resets;
	return true;
}

static bool bst_v2_is_digit(wchar_t c) {
	return c >= L'0' && c <= L'9';
}

// Every chunk, its re-applied command prefix included, stays under the European builds'
// ~252 char text buffer, past which the process dies outright.
#define V2_HARD_TEXT_LIMIT 248
// Inline commands are short ("~n10,0]", "~f175]", "~~1,0]"); anything longer, or with
// whitespace in it, is text that happens to contain a tilde (and "~|" has no bracket).
#define V2_CMD_MAX 24
// Mid-text commands remembered across chunk cuts (spelling mode, pitch, ...).
#define V2_MAX_CARRY 6

// Length of the ~...] command starting at text[i], or 0 if none starts there.
static int bst_v2_command_len(const wchar_t* text, int len, int i) {
	if (text[i] != L'~') return 0;
	for (int j = i + 1; j < len && j - i < V2_CMD_MAX; j++) {
		wchar_t c = text[j];
		if (c == L']') return j - i + 1;
		if (bst_v2_is_space(c) || (c == L'~' && j != i + 1)) return 0;
	}
	return 0;
}

// The part of a command naming which setting it changes, so a later command for the
// same setting replaces an earlier one: up to the first comma for the two-argument
// commands ("~n1," is spelling mode, "~n10," abbreviations, "~~1," phrase prediction),
// otherwise the command letters before the value ("~f" for "~f175]").
static int bst_v2_command_key_len(const wchar_t* cmd, int len) {
	for (int k = 1; k < len; k++) if (cmd[k] == L',') return k + 1;
	int k = 1;
	while (k < len && !bst_v2_is_digit(cmd[k]) && cmd[k] != L'-' && cmd[k] != L']') k++;
	return k;
}

// The engines reset every command at each Say_TTS call, so a mode switched on part way
// through the text (NVDA's spelling mode, a capital's pitch change) would silently end
// at the next chunk cut. Commands seen in already-spoken chunks are kept here, one per
// setting, and re-applied after the leading prefix on every following chunk.
struct bst_v2_carry {
	wchar_t cmd[V2_MAX_CARRY][V2_CMD_MAX + 1];
	int len[V2_MAX_CARRY];
	int count;
	int total; // Sum of len[], the room the carried commands take in a chunk.
};

static void bst_v2_carry_add(bst_v2_carry* carry, const wchar_t* cmd, int len) {
	int key = bst_v2_command_key_len(cmd, len);
	for (int k = 0; k < carry->count; k++) {
		if (carry->len[k] >= key && !wcsncmp(carry->cmd[k], cmd, key)) {
			// Same setting: drop the old value so the newest lands last and wins.
			carry->total -= carry->len[k];
			for (int m = k + 1; m < carry->count; m++) {
				memcpy(carry->cmd[m - 1], carry->cmd[m], sizeof(carry->cmd[m]));
				carry->len[m - 1] = carry->len[m];
			}
			carry->count--;
			break;
		}
	}
	if (carry->count == V2_MAX_CARRY) {
		carry->total -= carry->len[0];
		for (int m = 1; m < carry->count; m++) {
			memcpy(carry->cmd[m - 1], carry->cmd[m], sizeof(carry->cmd[m]));
			carry->len[m - 1] = carry->len[m];
		}
		carry->count--;
	}
	memcpy(carry->cmd[carry->count], cmd, len * sizeof(wchar_t));
	carry->len[carry->count] = len;
	carry->count++;
	carry->total += len;
}

void bst_v2_speak(bst_state* s, const char* utf8_text) {
	int wlen = MultiByteToWideChar(CP_UTF8, 0, utf8_text, -1, nullptr, 0);
	if (wlen <= 0) return;
	wchar_t* wtext = (wchar_t*)malloc(wlen * sizeof(wchar_t));
	if (!wtext) return;
	MultiByteToWideChar(CP_UTF8, 0, utf8_text, -1, wtext, wlen);
	int total = wlen - 1; // sans terminator
	// Parse the leading run of ~...] commands; it becomes each chunk's prefix. The NVDA
	// driver joins its commands with spaces ("~n10,0] ~~1,0] ~n1,1] text"), so
	// whitespace between commands belongs to the run rather than ending it.
	int prefix_len = 0;
	for (int i = 0;;) {
		while (i < total && bst_v2_is_space(wtext[i])) i++;
		int cl = i < total? bst_v2_command_len(wtext, total, i) : 0;
		if (!cl) break;
		i = prefix_len = i + cl;
	}
	wchar_t* content = wtext + prefix_len;
	int content_len = total - prefix_len;
	int window = s->v2_chunk_limit - prefix_len;
	// Degenerate prefix; better to risk a long chunk than emit confetti. Small-chunk
	// builds (Japanese) get a lower floor so a command prefix can't defeat their limit.
	int window_floor = s->v2_chunk_limit < 80? 24 : 40;
	if (window < window_floor) window = window_floor;
	// Note: no short-text fast path here. Even an utterance under the chunk limit must
	// go through the loop so the phrase-limit scan below can split it; a 130-240 char
	// stretch without honored punctuation (a URL glued to surrounding words, say)
	// would otherwise reach the engine whole and get its first phrase silently dropped.
	int chunk_cap = prefix_len + V2_MAX_CARRY * V2_CMD_MAX + window + 1;
	wchar_t* chunk = (wchar_t*)malloc(chunk_cap * sizeof(wchar_t));
	// The narrow builds get each finished chunk converted to their codepage, so all the
	// chunking above and below works on the same wide text for both generations. Two
	// bytes per character covers the widest codepage here (Japanese, cp932).
	int narrow_size = chunk_cap * 2;
	char* narrow = s->v2_narrow? (char*)malloc(narrow_size) : nullptr;
	if (!chunk || (s->v2_narrow && !narrow)) {
		free(chunk);
		free(narrow);
		free(wtext);
		return;
	}
	bst_v2_carry carry;
	carry.count = carry.total = 0;
	int audio_budget = bst_v2_audio_budget(wtext, prefix_len);
	// How much of a number that opens a chunk may go to the engine in one piece. Such a
	// number is exempt from the phrase and token limits (see the scan below), but not
	// from the audio ring: a long digit run let through whole wrapped it and lost its
	// beginning, e.g. 60 digits at the neutral rate played 3 seconds of their 32, and
	// at the slowest rate 20 digits were enough. A digit's audio runs a little under
	// its weight of 10, hence the allowance over the plain budget: about 33 digits at
	// the neutral rate, 12 at the slowest, each well inside the ring.
	int number_budget = audio_budget + audio_budget * 3 / 10;
	int pos = 0;
	while (pos < content_len && !s->async_stop_speaking) {
		int remain = content_len - pos;
		// The window can only shrink here: whatever the floor above allowed, the whole
		// chunk (prefix and carried commands included) must fit the hard text buffer.
		int chunk_window = window;
		int room = V2_HARD_TEXT_LIMIT - prefix_len - carry.total;
		if (chunk_window > room) chunk_window = room < 16? 16 : room;
		int take = remain <= chunk_window? remain : chunk_window;
		// First pass: force a cut before any punctuation-free run can overflow the
		// engine's phrase buffer. The buffer holds NORMALIZED text, so characters are
		// weighted by their expansion: a digit becomes a number word ("9" -> "nine",
		// six digits of "973520" -> ~60 chars) and URL-ish symbols become words like
		// "slash". Two counters cover the builds' two behaviors: "run" resets only at
		// honored phrase breaks (the drop-the-whole-phrase buffer most builds have),
		// "token" also resets at whitespace (the per-word counter Russian truncates
		// on). A phrase cut lands at the last space or URL separator inside the
		// overlong run; a token by definition has none, so it's cut where it stands.
		//
		// Two refinements keep the cuts from damaging what they split. Inline commands
		// are instructions, not spoken text, so they cost nothing. And no limit may cut
		// INSIDE a digit run: the engine reads "2026" as one number, while "202" + "6"
		// becomes two. A cut that would land mid-number moves to the number's start; a
		// number that opens the chunk is let through whole (normalized, it becomes words
		// with spaces between them, so the engine's own counters reset inside it).
		{
			int run = 0, token = 0, total = 0, run_space = -1, last_break = -1, forced = -1, digit_start = -1;
			for (int i = 0; i < take; i++) {
				wchar_t c = content[pos + i];
				int cl = bst_v2_command_len(content + pos, remain, i);
				if (cl) {
					digit_start = -1;
					i += cl - 1;
					continue;
				}
				if (bst_v2_is_digit(c)) {
					if (digit_start < 0) digit_start = i;
				} else digit_start = -1;
				// A cut just before c splits a number if c continues one. Returns where
				// to cut instead, or -1 to keep scanning (the number opens the chunk).
				auto safe_cut = [&](int at) -> int {
					if (at != i || digit_start < 0 || digit_start >= i) return at;
					return digit_start > 0? digit_start : -1;
				};
				if (bst_v2_phrase_break_at(content + pos, remain, i) && bst_v2_resets_phrase(s, c)) {
					run = 0;
					token = 0;
					run_space = -1;
					last_break = i;
					// A pause is audio too. Measured at ~r55] against "w w. w w. ..."
					// ladders, a sentence end costs as much ring as 5-13 characters of
					// speech (English 9, Russian 13) and a comma 2-5. Counted as one
					// character each, a paragraph of short sentences filled the ~24s ring
					// inside one chunk and lost its whole audio (English at 13 sentences).
					total += bst_v2_is_break(c)? V2_SENTENCE_PAUSE_WEIGHT : V2_COMMA_PAUSE_WEIGHT;
					if (total >= audio_budget) {
						forced = i + 1;
						break;
					}
					continue;
				}
				if (bst_v2_is_space(c)) token = 0;
				if (bst_v2_is_space(c) || c == L'/' || c == L'-' || c == L'_') run_space = i;
				int w;
				if (c >= L'0' && c <= L'9') w = 10;
				else if (c == L'/' || c == L'-' || c == L'_' || c == L':' || c == L'@' || c == L'%' || c == L'#' || c == L'&' || c == L'+' || c == L'=' || c == L'.') w = 6;
				else w = 1;
				run += w;
				total += w;
				if (!bst_v2_is_space(c)) token += w;
				int at = -1;
				if (run >= s->v2_phrase_limit) at = safe_cut(run_space > 0? run_space + 1 : i);
				if (at < 0 && token >= s->v2_token_limit) at = safe_cut(i);
				// Audio-budget overflow prefers a cut right after the last honored
				// break (a comma boundary sounds intended), then the last space.
				if (at < 0 && total >= audio_budget) at = safe_cut(last_break >= 0? last_break + 1 : (run_space > 0? run_space + 1 : i));
				// The one limit a number can't be let through whole is the audio ring. A
				// number opening the chunk that outgrows it is cut where it stands: split
				// digits are still spoken, digits past the ring are not.
				if (at < 0 && digit_start == 0 && total >= number_budget) at = i;
				if (at >= 0) {
					forced = at;
					break;
				}
			}
			if (forced > 0 && forced < take) take = forced;
		}
		if (take < remain) {
			// Prefer to break after sentence punctuation the engine honors (dot inside
			// a URL or filename doesn't count), then after an honored comma (a pause
			// there sounds intended), else at whitespace.
			int cut = -1;
			for (int i = take - 1; i > take / 4; i--) {
				if (bst_v2_is_break(content[pos + i]) && bst_v2_phrase_break_at(content + pos, remain, i)) { cut = i + 1; break; }
			}
			if (cut < 0) {
				for (int i = take - 1; i > take / 4; i--) {
					wchar_t c = content[pos + i];
					if ((c == L',' || c == 0x3001 || c == 0xFF0C) && bst_v2_phrase_break_at(content + pos, remain, i)) { cut = i + 1; break; }
				}
			}
			if (cut < 0) {
				for (int i = take - 1; i > take / 4; i--) {
					wchar_t c = content[pos + i];
					if (c == L' ' || c == L'\t') { cut = i + 1; break; }
				}
			}
			if (cut > 0) take = cut;
			else {
				// Hard cut: never split inside a mid-text ~...] command.
				int last_tilde = -1, last_bracket = -1;
				for (int i = 0; i < take; i++) {
					if (content[pos + i] == L'~') last_tilde = i;
					else if (content[pos + i] == L']') last_bracket = i;
				}
				if (last_tilde > last_bracket && last_tilde > 0) take = last_tilde;
				// Nor inside a number: back off to its start, or if the number opens
				// the chunk, extend to its end (bounded by the window, and by how much
				// of a number fits the audio ring; see number_budget).
				if (take < remain && bst_v2_is_digit(content[pos + take - 1]) && bst_v2_is_digit(content[pos + take])) {
					int b = take;
					while (b > 0 && bst_v2_is_digit(content[pos + b - 1])) b--;
					if (b > 0) take = b;
					else {
						int e = take;
						while (e < remain && e < chunk_window && e * 10 < number_budget && bst_v2_is_digit(content[pos + e])) e++;
						take = e;
					}
				}
			}
		}
		memcpy(chunk, wtext, prefix_len * sizeof(wchar_t));
		int head = prefix_len;
		for (int k = 0; k < carry.count; k++) {
			memcpy(chunk + head, carry.cmd[k], carry.len[k] * sizeof(wchar_t));
			head += carry.len[k];
		}
		memcpy(chunk + head, content + pos, take * sizeof(wchar_t));
		chunk[head + take] = 0;
		// Tighten the joins: strip dead air from chunk edges that face another chunk.
		s->v2_trim_lead = pos > 0;
		s->v2_trim_trail = pos + take < content_len;
		if (bst_v2_debug()) fwprintf(stderr, L"[v2chunk] pos=%d take=%d carry=%d stop=%d text=%.64s\n", pos, take, carry.count, (int)s->async_stop_speaking, chunk + prefix_len);
		if (s->v2_narrow) {
			// Characters the codepage can't hold become its default character, as they
			// do inside the 2006 builds' own conversion.
			int n = WideCharToMultiByte(s->v2_codepage, 0, chunk, -1, narrow, narrow_size, nullptr, nullptr);
			if (n <= 0) narrow[0] = 0;
			narrow[narrow_size - 1] = 0;
			((v2SayNarrowFunc)s->v2_say)(narrow);
		} else s->v2_say(chunk);
		if (bst_v2_debug()) fwprintf(stderr, L"[v2chunk] said, stop=%d\n", (int)s->async_stop_speaking);
		// Remember the commands this chunk changed, for the chunks after it.
		for (int i = 0; i < take; i++) {
			int cl = bst_v2_command_len(content + pos, take, i);
			if (cl) {
				bst_v2_carry_add(&carry, content + pos + i, cl);
				i += cl - 1;
			}
		}
		pos += take;
	}
	free(chunk);
	free(narrow);
	free(wtext);
}

void bst_v2_close(bst_state* s) {
	if (s->v2_deinit) s->v2_deinit();
}
