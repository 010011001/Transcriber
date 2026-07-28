// TTS Translator (Feature 2) API client.
import { api } from './api';

export interface TtsProcessResult {
  source_text: string;
  translated_text: string;
  source_language: string;
  source_language_code: string;
  target_language: string;
}

// Send a recorded/uploaded audio clip. Returns transcript + translation.
// Bills TTS_CAPTURE_CREDIT_COST (1) on success; 402 if no usable credits.
export async function processClip(
  blob: Blob,
  targetLanguageName: string,
  filename = 'clip.webm',
): Promise<TtsProcessResult> {
  const form = new FormData();
  form.append('file', blob, filename);
  form.append('target_language', targetLanguageName);
  const res = await api.post<TtsProcessResult>('/api/tts-translator/process', form);
  return res.data;
}

// Translate already-transcribed text (from the live WS) to the target language.
// Completes the capture — bills TTS_CAPTURE_CREDIT_COST (1) on success.
// sourceLanguageName (English name, e.g. "Spanish") is optional but worth
// sending when known — the backend uses it for a directed "from X to Y"
// prompt instead of an ambiguous one, same accuracy path processClip() gets
// for free from Whisper's own language detection.
export async function translateText(
  text: string,
  targetLanguageName: string,
  sourceLanguageName = '',
): Promise<string> {
  const res = await api.post<{ translated_text: string }>(
    '/api/tts-translator/translate-text',
    { text, target_language: targetLanguageName, source_lang: sourceLanguageName },
  );
  return res.data.translated_text;
}

// Synthesize the (English) translation. Charges TTS_PRESS_CREDIT_COST.
// Returns the raw WAV Blob so the caller can decode it via Web Audio (the
// reliable mobile path) instead of relying on an <audio> element.
export async function speak(text: string, voice?: string): Promise<Blob> {
  const res = await api.post('/api/tts-translator/speak', { text, voice }, {
    responseType: 'blob',
  });
  return new Blob([res.data as Blob], { type: 'audio/wav' });
}
