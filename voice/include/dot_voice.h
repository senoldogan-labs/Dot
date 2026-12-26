#pragma once
#include <stdbool.h>
#include <stddef.h>

/// A voice that is ready to speak. It may be used from any thread, for one text at a time.
typedef struct DotVoice DotVoice;

/// Gets 48 000 samples a second, one channel, from -1 to 1. Answers false when it has heard enough.
typedef bool (*DotVoiceTake)(const float *samples, size_t count, void *context);

/// Reads what the voice with this name needs from the folder that `voice/voices.sh` made. Null when that is not possible; then
/// `why` is a text for `dot_voice_forget`.
DotVoice *dot_voice_open(const char *folder, const char *name, size_t cores, char **why);

/// Says a text, calling `take` on this thread for every piece of sound as soon as it is there.
bool dot_voice_say(const DotVoice *voice, const char *text, DotVoiceTake take, void *context, char **why);

void dot_voice_forget(char *reason);
void dot_voice_close(DotVoice *voice);
